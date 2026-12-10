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
