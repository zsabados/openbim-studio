# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b1: Salvar basico (action_save, regra 'confere', camera, D2 'Usar', disco atual, somente leitura, '*', apos_gravacao_normal).

Contrato sincrono (M1):
- `MainWindow.salvar_projeto()` e `MainWindow.salvar_projeto_como()` sao SINCRONOS:
  voltam somente depois de gravar, conferir ou desistir (dialogos usam `exec()`).

API esperada (spec §2, §3, §4, §6 e decisoes C6b):
- `MainWindow.action_save` (Ctrl+S), `MainWindow.salvar_projeto()`
- `MainWindow.abrir_projeto_ui(caminho)`, `MainWindow.projeto` (contrato C6a)
- `autosave.py` entra nos arquivos permitidos do C6b (M10: `apos_gravacao_normal` e `aceitar_ifc_atual`).
"""
from __future__ import annotations

import hashlib
import os
import threading
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import numpy as np
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.camera_3d import EstadoCamera
from openbim_app.lateral import Lateral
from openbim_app.trava import TravaProjeto
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _descartar_ao_fechar, _janela_isolada, _responder_dialogo


@contextmanager
def _janela_c6b(tmp_path: Path, monkeypatch):
    """MainWindow isolada com falso padrao de getSaveFileName (M3) e teardown com Descartar."""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _aberturas):
        avisos_bar: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos_bar.append(msg))
        try:
            yield w, avisos_bar
        finally:
            if w.isVisible() or getattr(w, "projeto", None) is not None:
                with _descartar_ao_fechar():
                    w.close()
                    _app().processEvents()


def _abrir_e_esperar(w, caminho: Path) -> None:
    assert hasattr(w, "abrir_projeto_ui"), "MainWindow deve expor abrir_projeto_ui (contrato C6a)"
    w.abrir_projeto_ui(str(caminho))
    assert _aguardar(
        lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == caminho.resolve(),
        timeout=10.0,
    ), f"projeto nao abriu: {caminho}"


@contextmanager
def _sem_dialogo():
    """Garante que nenhum QMessageBox abriu durante a operacao (M3)."""
    with _responder_dialogo(lambda _b, btns: btns[0] if btns else None) as vistos:
        yield vistos
    assert vistos == [], f"dialogo inesperado: {vistos}"
