# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a3: dialogos (travado, recuperacao, D2, D6, Salvar/Descartar/Cancelar, Esc) e avisos.

Contrato dos falsos (M11):
- Os testes que interceptam a abertura chamam `_patch_abrir_projeto`: a tela deve chamar
  `autosave.abrir_projeto` via atributo do modulo (`A.abrir_projeto`) ou pelo nome
  importado em `openbim_app.main_window`.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import ifcopenshell
from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, obim_zip, pastas_projeto
from openbim_app.trava import TravaProjeto
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _janela_isolada, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta


def _texto_completo(info: dict) -> str:
    return f"{info['titulo']} {info['texto']} {info['detalhe']}".strip()


def test_10_dialogo_d6_orfao_localizar_ifc_abre_par(tmp_path, monkeypatch):
    # Spec §4 + L4: .obim orfao abre D6 com "Localizar o arquivo IFC...", chama seletor e abre o par.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "origem", tmp_path / "rec", "PastaOrfao")
    outra = tmp_path / "movido"
    outra.mkdir()
    ifc_movido = outra / casa.name
    shutil.move(str(casa), str(ifc_movido))

    seletor_chamado: list[str] = []

    def fake_seletor(*args, **kwargs):
        filtro = args[3] if len(args) > 3 else kwargs.get("filter", "")
        seletor_chamado.append(str(filtro))
        return (str(ifc_movido), str(filtro))

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_seletor)
        with _responder_dialogo(lambda _box, btns: _botao_contendo(btns, "localizar")) as vistos:
            w.abrir_projeto_ui(str(obim))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)

        assert len(vistos) >= 1
        assert "Casa.ifc" in _texto_completo(vistos[0]) and "Casa.obim" in _texto_completo(vistos[0])
        assert len(seletor_chamado) == 1 and Path(w.projeto.caminho).resolve() == ifc_movido.resolve()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaOrfao"]


def test_10b_abrir_obim_com_ifc_ao_lado_carrega_par(tmp_path, monkeypatch):
    # M9 (D6-par-ok): abrir Casa.obim com Casa.ifc ao lado abre o par com estado sem dialogo.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", tmp_path / "rec", "PastaParOk")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        with _responder_dialogo(lambda _box, btns: btns[0] if btns else None) as vistos:
            w.abrir_projeto_ui(str(obim))
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == casa.resolve(), timeout=10.0)
        assert vistos == [] and [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaParOk"]
