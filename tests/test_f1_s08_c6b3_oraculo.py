# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b3: dialogos do Ctrl+S (pos-D2 com .bak, erros de escrita, IfcAlteradoNaSessao) e closeEvent/Ctrl+Q.

Contrato sincrono (M1):
- `MainWindow.salvar_projeto()` e `MainWindow.salvar_projeto_como()` sao SINCRONOS:
  voltam somente depois de gravar, conferir ou desistir (dialogos usam `exec()`).

API nova esperada (B4 e spec §4, §5, §6):
- `Autosave.aceitar_ifc_atual()`: recalcula sha256, tamanho e mtime_ns do IFC atual e permite gravar.
- `MainWindow.salvar_projeto()`, `MainWindow.salvar_projeto_como()`.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.gravacao_atomica import FalhaGravacao
from test_f1_s08_c5_oraculo_a import _app, _criar_ifc
from test_f1_s08_c6a2_oraculo_b import _trava_esta_livre
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _janela_c6b, _sem_dialogo


def test_10_close_event_sem_asterisco_fecha_direto_e_libera_recursos(tmp_path, monkeypatch):
    # Spec §2.5, §5.4 + M3: closeEvent sem '*' fecha direto sem dialogo e libera autosave, diario, historico e trava.
    base = tmp_path / "rec"
    casa, meta = _criar_ifc(tmp_path / "obra")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    parou, fechou, encerrou = threading.Event(), threading.Event(), threading.Event()

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        assert "*" not in w.windowTitle()
        orig_p, orig_f, orig_e = w.projeto.autosave.parar, w.projeto.diario.fechar, w.projeto.historico.encerrar
        w.projeto.autosave.parar = lambda: (parou.set(), orig_p())[1]
        w.projeto.diario.fechar = lambda: (fechou.set(), orig_f())[1]
        w.projeto.historico.encerrar = lambda: (encerrou.set(), orig_e())[1]

        with _sem_dialogo():
            w.show()
            _app().processEvents()
            w.close()
            _app().processEvents()
        assert not w.isVisible() and parou.is_set() and fechou.is_set() and encerrou.is_set()
        assert _trava_esta_livre(pasta_proj, casa)
