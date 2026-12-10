# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b2: acoes Salvar/Salvar como, Salvar como (ordem, copia atomica, SideId, manifesto, extras, rebind, diario antigo).

Contrato sincrono (M1):
- `MainWindow.salvar_projeto()` e `MainWindow.salvar_projeto_como()` sao SINCRONOS:
  voltam somente depois de gravar, conferir ou desistir (dialogos usam `exec()`).

API esperada (spec §2, §5, §6 e decisoes C6b):
- `MainWindow.action_save` (Ctrl+S), `MainWindow.action_save_as` (Ctrl+Shift+S exato)
- `MainWindow.salvar_projeto()`, `MainWindow.salvar_projeto_como()` (usa `QFileDialog.getSaveFileName`)
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QFileDialog

from openbim_app import diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.lateral import Lateral
from openbim_app.trava import ProjetoJaAberto, TravaProjeto
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _criar_ifc_com_parede, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta, _trava_esta_livre
from test_f1_s08_c6a3_oraculo import _texto_completo
from test_f1_s08_c6b1_oraculo import (
    _abrir_e_esperar,
    _casas_decimais_ok,
    _janela_c6b,
    _limpar_barra,
    _sem_dialogo,
    _texto_barra,
)


def test_01_acoes_salvar_e_salvar_como_ctrl_s_grava_so_obim_sem_tocar_ifc(tmp_path, monkeypatch):
    # Spec §2.2, §5.1, §6 + M2/M3/M4/M5/L4: action_save/action_save_as (Ctrl+Shift+S exato), trigger grava so .obim e avisa.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    ifc_bytes_antes = casa.read_bytes()
    ifc_mtime_antes = os.stat(casa).st_mtime_ns
    obim = casa.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "action_save"), "MainWindow deve expor action_save"
        assert hasattr(w, "action_save_as"), "MainWindow deve expor action_save_as"
        assert hasattr(w, "salvar_projeto"), "MainWindow deve expor salvar_projeto (spec §6)"
        assert hasattr(w, "salvar_projeto_como"), "MainWindow deve expor salvar_projeto_como (spec §6)"
        assert w.action_save.shortcut() == QKeySequence(QKeySequence.StandardKey.Save)
        assert w.action_save_as.shortcut() == QKeySequence("Ctrl+Shift+S")

        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaSalva")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        _limpar_barra(w, avisos_bar)

        with _sem_dialogo():
            w.action_save.trigger()
        assert obim.exists() and "*" not in w.windowTitle()
        assert casa.read_bytes() == ifc_bytes_antes and os.stat(casa).st_mtime_ns == ifc_mtime_antes
        assert not casa.with_name(casa.name + ".tmp").exists()
        assert not casa.with_name(casa.name + ".bak").exists()

        lido = obim_zip.ler(obim)
        assert [p.nome for p in pastas_projeto.carregar_pastas(lido.lateral)] == ["PastaSalva"]
        cam_json = lido.lateral.obter("camera", "atual")
        assert cam_json is not None and "proporcao" not in cam_json
        for campo in ("distancia", "azimute", "elevacao", "fov"):
            assert _casas_decimais_ok(float(cam_json[campo])), f"camera.{campo} passou de 6 casas: {cam_json[campo]}"
        for coord in cam_json["alvo"]:
            assert _casas_decimais_ok(float(coord)), f"camera.alvo passou de 6 casas: {coord}"
        assert _texto_barra(w, avisos_bar).strip() != ""


def test_07_salvar_como_ordem_copia_atomica_sideid_manifesto_rebind_e_extras(tmp_path, monkeypatch):
    # Spec §2.3 + B5/B6/M4/M8/B2: trava nova -> copia IFC atomica -> grava .obim -> abre diario novo -> fecha diario antigo; extras, SideId novo e rebind.
    base = tmp_path / "rec"
    casa, obim_orig, meta = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaOrigem")
    lido_orig = obim_zip.ler(obim_orig)
    obim_zip.escrever(obim_orig, lido_orig.lateral, lido_orig.manifesto, extras={"anexos/nota.txt": b"nota-original"})
    ifc_orig_bytes = casa.read_bytes()
    obim_orig_bytes = obim_orig.read_bytes()
    sha_orig = hashlib.sha256(ifc_orig_bytes).hexdigest()
    side_id_orig = lido_orig.manifesto["SideId"]
    pasta_antiga = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)

    destino_ifc = tmp_path / "copia" / "NovaCasa.ifc"
    destino_ifc.parent.mkdir(parents=True, exist_ok=True)
    destino_obim = destino_ifc.with_suffix(".obim")
    # Destino ja tem .obim com SideId velho: Salvar como ainda deve gerar SideId NOVO (M8)
    obim_zip.escrever(destino_obim, Lateral(), {**lido_orig.manifesto, "SideId": "side-destino-velho", "ifc_name": "NovaCasa.ifc"})
    pasta_nova = D.pasta_projeto(D.chave_local(destino_ifc, meta["ifc_project_globalid"]), pasta_base=base)

    ordem: list[str] = []
    copia_ok_no_gravar = [False]

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "action_save_as") and hasattr(w, "salvar_projeto_como")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaCopia")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        diario_antigo = w.projeto.diario
        orig_fechar = diario_antigo.fechar
        orig_soltar = w.projeto.trava.soltar
        diario_antigo.fechar = lambda: (ordem.append("fechar_diario_antigo"), orig_fechar())[1]
        w.projeto.trava.soltar = lambda: (ordem.append("soltar_trava_antiga"), orig_soltar())[1]

        orig_adquirir = TravaProjeto.adquirir
        orig_gravar = GP.gravar_somente_obim
        orig_abrir_diario = D.Diario.abrir

        def spy_adquirir(pasta, *a, **kw):
            if Path(pasta).resolve() == pasta_nova.resolve():
                ordem.append("trava_nova")
            return orig_adquirir(pasta, *a, **kw)

        def spy_gravar(ifc_cam, *a, **kw):
            if Path(ifc_cam).resolve() == destino_ifc.resolve():
                copia_ok_no_gravar[0] = destino_ifc.exists() and destino_ifc.read_bytes() == ifc_orig_bytes
                ordem.append("gravar_obim")
            return orig_gravar(ifc_cam, *a, **kw)

        def spy_abrir_diario(lado_id, ifc_cam, *a, **kw):
            if Path(ifc_cam).resolve() == destino_ifc.resolve():
                ordem.append("abrir_diario_novo")
            return orig_abrir_diario(lado_id, ifc_cam, *a, **kw)

        monkeypatch.setattr(TravaProjeto, "adquirir", staticmethod(spy_adquirir))
        monkeypatch.setattr(GP, "gravar_somente_obim", spy_gravar)
        monkeypatch.setattr(D.Diario, "abrir", classmethod(lambda cls, *a, **kw: spy_abrir_diario(*a, **kw)))
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(destino_ifc), "*.ifc"))
        _limpar_barra(w, avisos_bar)

        with _sem_dialogo():
            w.action_save_as.trigger()

        assert Path(w.projeto.caminho).resolve() == destino_ifc.resolve() and "*" not in w.windowTitle()
        # Ordem total B6/B2: trava nova < copia IFC + gravar .obim < abrir diario novo < fechar diario antigo
        for etapa in ("trava_nova", "gravar_obim", "abrir_diario_novo", "fechar_diario_antigo"):
            assert etapa in ordem, f"etapa ausente na ordem do Salvar como: {etapa} ({ordem})"
        assert copia_ok_no_gravar[0], "IFC deve estar copiado antes de gravar_somente_obim no destino"
        assert ordem.index("trava_nova") < ordem.index("gravar_obim")
        assert ordem.index("gravar_obim") < ordem.index("abrir_diario_novo")
        assert ordem.index("abrir_diario_novo") < ordem.index("fechar_diario_antigo")
        assert not destino_ifc.with_name(destino_ifc.name + ".tmp").exists()

        # Travas e manifesto do destino (B5) + SideId novo e extras preservados (M8)
        assert _trava_esta_livre(pasta_antiga, casa)
        with pytest.raises(ProjetoJaAberto):
            TravaProjeto.adquirir(pasta_nova, ifc_caminho=destino_ifc)
        assert w.projeto.diario is not None and w.projeto.diario is not diario_antigo
        assert destino_ifc.exists() and destino_ifc.read_bytes() == ifc_orig_bytes and destino_obim.exists()
        lido_novo = obim_zip.ler(destino_obim)
        side_id_novo = lido_novo.manifesto["SideId"]
        assert side_id_novo not in (side_id_orig, "side-destino-velho"), "Salvar como deve gerar SideId novo"
        assert lido_novo.manifesto["ifc_name"] == "NovaCasa.ifc"
        assert lido_novo.manifesto["ifc_sha256"] == sha_orig and lido_novo.manifesto["ifc_size"] == len(ifc_orig_bytes)
        assert lido_novo.manifesto["ifc_project_globalid"] == meta["ifc_project_globalid"]
        assert lido_novo.extras.get("anexos/nota.txt") == b"nota-original", "extras do original devem ir para o novo .obim"
        assert [p.nome for p in pastas_projeto.carregar_pastas(lido_novo.lateral)] == ["PastaOrigem", "PastaCopia"]
        assert casa.read_bytes() == ifc_orig_bytes and obim_orig.read_bytes() == obim_orig_bytes
        assert _texto_barra(w, avisos_bar).strip() != ""

        # Rebind (B5): nova edicao + Ctrl+S grava NovaCasa.obim com mesmo SideId novo, diario na pasta nova, original intocado
        diario_antigo_arq = pasta_antiga / "diario" / "diario.obimlog"
        tam_antigo_antes = diario_antigo_arq.stat().st_size if diario_antigo_arq.exists() else 0
        w.painel_modelo.sessao_pastas.criar("PastaPosRebind")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        regs_novo, _ = D.ler_diario(pasta_nova / "diario" / "diario.obimlog")
        assert len(regs_novo) >= 2, "edicao apos Salvar como deve entrar no diario da pasta nova"
        assert (diario_antigo_arq.stat().st_size if diario_antigo_arq.exists() else 0) == tam_antigo_antes
        with _sem_dialogo():
            w.salvar_projeto()
        lido_pos = obim_zip.ler(destino_obim)
        assert lido_pos.manifesto["SideId"] == side_id_novo
        assert [p.nome for p in pastas_projeto.carregar_pastas(lido_pos.lateral)] == ["PastaOrigem", "PastaCopia", "PastaPosRebind"]
        assert obim_orig.read_bytes() == obim_orig_bytes


def test_07b_salvar_como_trava_destino_ocupada_falha_cedo_e_preserva_sessao(tmp_path, monkeypatch):
    # B6: se a pasta nova ja estiver travada por outra janela, falha cedo: nada copiado, nada gravado, sessao antiga intacta.
    base = tmp_path / "rec"
    casa, obim_orig, meta = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaOrigem")
    pasta_antiga = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    destino_ifc = tmp_path / "copia" / "Ocupada.ifc"
    destino_ifc.parent.mkdir(parents=True, exist_ok=True)
    destino_obim = destino_ifc.with_suffix(".obim")
    pasta_nova = D.pasta_projeto(D.chave_local(destino_ifc, meta["ifc_project_globalid"]), pasta_base=base)

    trava_destino = TravaProjeto.adquirir(pasta_nova, ifc_caminho=destino_ifc)
    try:
        with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
            assert hasattr(w, "salvar_projeto_como")
            _abrir_e_esperar(w, casa)
            w.painel_modelo.sessao_pastas.criar("PastaIntacta")
            assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
            diario_antes = w.projeto.diario
            monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(destino_ifc), "*.ifc"))
            _limpar_barra(w, avisos_bar)

            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "ok", "fechar", "cancelar")) as vistos:
                w.salvar_projeto_como()
                _app().processEvents()

            assert not destino_ifc.exists() and not destino_obim.exists()
            assert Path(w.projeto.caminho).resolve() == casa.resolve()
            assert w.projeto.diario is diario_antes and "*" in w.windowTitle()
            assert not _trava_esta_livre(pasta_antiga, casa)
            msg = (_texto_barra(w, avisos_bar) + " " + " ".join(_texto_completo(v) for v in vistos)).strip()
            assert msg != "", "falha por trava ocupada no destino deve avisar o usuario"
    finally:
        trava_destino.soltar()


def test_07c_salvar_como_cancelado_nao_muda_nada(tmp_path, monkeypatch):
    # Decisao 2 + L3: cancelar o seletor de Salvar como ('', '') nao muda caminho, trava, diario nem '*'.
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=tmp_path / "rec")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "salvar_projeto_como")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaCanc")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        diario_antes = w.projeto.diario
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))

        with _sem_dialogo():
            w.salvar_projeto_como()
        assert Path(w.projeto.caminho).resolve() == casa.resolve()
        assert w.projeto.diario is diario_antes and "*" in w.windowTitle()
        assert not casa.with_suffix(".obim").exists() and not _trava_esta_livre(pasta_proj, casa)


def test_07d_salvar_como_zera_diario_antigo_reabrir_original_nao_pergunta_recuperar(tmp_path, monkeypatch):
    # M9: depois do Salvar como, diario da pasta antiga fica fechado e zerado; reabrir Casa.ifc NAO pergunta 'Recuperar'.
    base = tmp_path / "rec"
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "origem")
    pasta_antiga = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    destino_ifc = tmp_path / "copia" / "NovaCasa.ifc"
    destino_ifc.parent.mkdir(parents=True, exist_ok=True)

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "salvar_projeto_como")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaMovida")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(destino_ifc), "*.ifc"))
        with _sem_dialogo():
            w.salvar_projeto_como()
        assert Path(w.projeto.caminho).resolve() == destino_ifc.resolve()

    diario_antigo_arq = pasta_antiga / "diario" / "diario.obimlog"
    if diario_antigo_arq.exists():
        regs, _ = D.ler_diario(diario_antigo_arq)
        assert len(regs) <= 1, f"diario antigo deveria estar zerado apos Salvar como: {regs}"

    with _janela_c6b(tmp_path, monkeypatch) as (w2, _):
        with _sem_dialogo():
            _abrir_e_esperar(w2, casa)
