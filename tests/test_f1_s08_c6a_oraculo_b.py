# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a parte B: projeto travado, dialogos (recuperacao, D2, D6 orfao) e alteracoes nao salvas (*)."""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import ifcopenshell
from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, divergencia as DIV, obim_zip, pastas_projeto
from openbim_app.trava import TravaProjeto
from test_f1_s08_c5_oraculo_a import _criar_ifc
from test_f1_s08_c6a_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _janela_isolada,
    _patch_abrir_projeto,
    _responder_dialogo,
)


def _preparar_par_com_pasta(pasta: Path, base: Path, nome_pasta: str, nome_ifc: str = "Casa.ifc") -> tuple[Path, Path, dict]:
    ifc, meta, _ = _criar_ifc_com_parede(pasta, nome_ifc)
    pr = A.abrir_projeto(ifc, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, nome_pasta)
        pr.autosave.gravar_normal_somente_obim()
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()
    return ifc, ifc.with_suffix(".obim"), meta


def _texto_completo(info: dict) -> str:
    return f"{info['titulo']} {info['texto']} {info['detalhe']}".strip()


def test_06_erro_na_thread_vira_aviso_sem_trava_presa(tmp_path, monkeypatch):
    # Spec §4: erro na thread de abertura vira aviso na barra/dialogo, nao derruba a UI e nao deixa trava presa.
    casa, meta = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)

    def fake_abrir(*_args, **_kwargs):
        raise DIV.LateralRecusado("Casa.obim corrompido ou ilegivel")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        w.show_error_dialogs = False
        avisos: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
        _patch_abrir_projeto(monkeypatch, fake_abrir)

        w.abrir_projeto_ui(str(casa))
        assert _aguardar(
            lambda: bool(avisos)
            or bool(w.last_error)
            or "corrompido" in w.statusBar().currentMessage().casefold(),
            timeout=2.0,
        )
        msg_total = " ".join(avisos + [w.last_error or "", w.statusBar().currentMessage()]).casefold()
        assert "corrompido" in msg_total or "ilegivel" in msg_total or "obim" in msg_total

        trava = TravaProjeto.adquirir(pasta_proj, ifc_caminho=casa)
        trava.soltar()


def test_07_projeto_travado_oferece_somente_leitura_sem_tocar_diario(tmp_path, monkeypatch):
    # Spec §3: projeto travado oferece "Abrir somente leitura" (sem diario/autosave) ou Cancelar sem tocar arquivos da outra janela.
    casa, meta = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    sentinela_diario = pasta_proj / "diario" / "diario.obimlog"
    sentinela_tmp = pasta_proj / "autosave" / "parcial.tmp"
    sentinela_diario.parent.mkdir(parents=True, exist_ok=True)
    sentinela_tmp.parent.mkdir(parents=True, exist_ok=True)
    sentinela_diario.write_bytes(b"DIARIO-OUTRA-JANELA")
    sentinela_tmp.write_bytes(b"TMP-OUTRA-JANELA")

    trava_externa = TravaProjeto.adquirir(pasta_proj, ifc_caminho=casa)
    try:
        # 1) Cancelar nao abre o projeto e nao toca nos arquivos
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            assert hasattr(w, "abrir_projeto_ui")
            with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos:
                w.abrir_projeto_ui(str(casa))
                assert _aguardar(lambda: len(vistos) >= 1, timeout=3.0)
                _aguardar(lambda: False, timeout=0.1)
            assert "já aberto em outra janela" in _texto_completo(vistos[0]).casefold()
            assert getattr(w, "projeto", None) is None
            assert sentinela_diario.read_bytes() == b"DIARIO-OUTRA-JANELA"
            assert sentinela_tmp.read_bytes() == b"TMP-OUTRA-JANELA"

        # 2) Abrir somente leitura abre sem diario e sem autosave, preservando arquivos da outra janela
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "somente leitura")) as vistos:
                w.abrir_projeto_ui(str(casa))
                assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=3.0)
            assert len(vistos) >= 1
            assert "já aberto em outra janela" in _texto_completo(vistos[0]).casefold()
            assert w.projeto.somente_leitura is True
            assert w.projeto.diario is None
            assert w.projeto.autosave is None
            assert sentinela_diario.read_bytes() == b"DIARIO-OUTRA-JANELA"
            assert sentinela_tmp.read_bytes() == b"TMP-OUTRA-JANELA"
    finally:
        trava_externa.soltar()


def test_08_dialogo_recuperacao_sim_restaura_sem_gravar_disco(tmp_path, monkeypatch):
    # Spec §3: dialogo "Recuperar o trabalho de HH:MM?"; "Sim" restaura em memoria, marca * e nunca grava Casa.obim/Casa.ifc.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    base = tmp_path / "rec"
    # Simula sessao com alteracao no diario que caiu sem salvar .obim
    pr = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "PastaRecuperada")
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()

    ifc_bytes_antes = casa.read_bytes()
    ifc_mtime_antes = os.stat(casa).st_mtime_ns
    obim_path = casa.with_suffix(".obim")
    assert not obim_path.exists()

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "sim", "yes")) as vistos:
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=3.0)

        assert len(vistos) >= 1
        assert re.search(r"Recuperar o trabalho de \d{2}:\d{2}\?", _texto_completo(vistos[0]))
        assert w.projeto.recuperado is True
        nomes = [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
        assert "PastaRecuperada" in nomes
        assert "*" in w.windowTitle()
        assert not obim_path.exists(), "recuperacao nunca grava Casa.obim sozinha"
        assert casa.read_bytes() == ifc_bytes_antes
        assert os.stat(casa).st_mtime_ns == ifc_mtime_antes


def test_09_dialogo_d2_usar_obim_e_abrir_sem_obim(tmp_path, monkeypatch):
    # Spec §4: dialogo D2 exibe aviso e dados do IFC; "Usar .obim" carrega estado e "Abrir sem .obim" abre vazio sem apagar .obim.
    base = tmp_path / "rec"
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", base, "PastaDoObim")
    obim_bytes = obim.read_bytes()

    # Altera o IFC mantendo o mesmo IfcProject.GlobalId (gera D2)
    arq = ifcopenshell.open(str(casa))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Nova Externa")
    arq.write(str(casa))

    # 1) Escolher "Usar o .obim antigo"
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "usar", "antigo")) as vistos:
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=3.0)
        assert len(vistos) >= 1
        txt = _texto_completo(vistos[0])
        assert "alterado" in txt.casefold() and "Casa.ifc" in txt
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaDoObim"]

    # 2) Escolher "Abrir sem o .obim"
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "sem")) as vistos:
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=3.0)
        assert len(vistos) >= 1
        assert w.projeto.lateral.ids("pastas") == []
        assert obim.read_bytes() == obim_bytes, "Abrir sem .obim deve manter Casa.obim intacto no disco"


def test_10_dialogo_d6_orfao_localizar_ifc_abre_par(tmp_path, monkeypatch):
    # Spec §4: abrir .obim orfao abre dialogo D6 com "Localizar o arquivo IFC...", chama seletor e abre o par.
    base = tmp_path / "rec"
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaOrfao")
    outra = tmp_path / "movido"
    outra.mkdir()
    ifc_movido = outra / casa.name
    shutil.move(str(casa), str(ifc_movido))
    assert not casa.exists() and obim.exists()

    seletor_chamado: list[str] = []

    def fake_seletor(_parent, _caption, _dir, filtro):
        seletor_chamado.append(filtro)
        return (str(ifc_movido), filtro)

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_seletor)
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "localizar")) as vistos:
            w.abrir_projeto_ui(str(obim))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=3.0)

        assert len(vistos) >= 1
        txt = _texto_completo(vistos[0])
        assert "Casa.ifc" in txt and "Casa.obim" in txt
        assert len(seletor_chamado) == 1
        assert Path(w.projeto.caminho).resolve() == ifc_movido.resolve()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaOrfao"]


def test_11_alteracoes_nao_salvas_pergunta_salvar_descartar_cancelar(tmp_path, monkeypatch):
    # Spec §2: com alteracoes nao salvas (*), abrir outro projeto pergunta Salvar / Descartar / Cancelar.
    casa_a, _ = _criar_ifc(tmp_path / "obra_a", "A.ifc")
    casa_b, _ = _criar_ifc(tmp_path / "obra_b", "B.ifc")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        w.abrir_projeto_ui(str(casa_a))
        assert _aguardar(
            lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == casa_a.resolve(),
            timeout=3.0,
        )

        # Faz alteracao nao salva em A -> marca *
        w.painel_modelo.sessao_pastas.criar("NaoSalvaA")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=1.0)

        # 1) Cancelar: mantem A aberto e nao grava A.obim
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos:
            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(lambda: len(vistos) >= 1, timeout=2.0)
            _aguardar(lambda: False, timeout=0.1)
        botoes_txt = " ".join(vistos[0]["botoes"]).casefold()
        assert "salvar" in botoes_txt and "descartar" in botoes_txt and "cancelar" in botoes_txt
        assert Path(w.projeto.caminho).resolve() == casa_a.resolve()
        assert not casa_a.with_suffix(".obim").exists()

        # 2) Descartar: abre B sem gravar A.obim
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "descartar", "discard")) as vistos:
            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(lambda: Path(w.projeto.caminho).resolve() == casa_b.resolve(), timeout=3.0)
        assert len(vistos) >= 1
        assert not casa_a.with_suffix(".obim").exists()

        # 3) Salvar: cria pasta em B, tenta abrir A, clica Salvar -> grava B.obim e abre A
        w.painel_modelo.sessao_pastas.criar("SalvaB")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=1.0)
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "salvar", "save")) as vistos:
            w.abrir_projeto_ui(str(casa_a))
            assert _aguardar(lambda: Path(w.projeto.caminho).resolve() == casa_a.resolve(), timeout=3.0)
        assert len(vistos) >= 1
        obim_b = casa_b.with_suffix(".obim")
        assert obim_b.exists()
        lido_b = obim_zip.ler(obim_b)
        assert [p.nome for p in pastas_projeto.carregar_pastas(lido_b.lateral)] == ["SalvaB"]
