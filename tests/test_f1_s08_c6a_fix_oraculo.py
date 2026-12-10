# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a-fix: bloqueantes B1/B2 e medios M1/M2 do lote Opus 112.

Cobertura:
- B1: troca A -> B so inicia 3D de B apos thread/dialogo aceito (normal e recuperacao):
  visibilidade salva de B aparece, menu responde, nada e gravado no Lateral/diario de A.
- B2: "Salvar" no dialogo de alteracoes nao salvas nao altera bytes de Casa.ifc
  (intacto ou editado por fora); avisa em pt-BR sem jargao e nao perde nada.
- M1: avisos reais D3, D4 e D5 chegam a barra de status sem injecao manual.
- M2: abertura nao chama ifcopenshell.open na thread da tela (espiao registra a thread).
"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import numpy as np
import pytest

from openbim_app import autosave as A, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.lateral import Lateral
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c6a2_oraculo_a import _aguardar


def _concluir_carga_3d(w, guid_wall: str) -> None:
    w.viewport_3d._caixas[guid_wall] = (np.array([0.0, 0.0, 0.0]), np.array([2.0, 2.0, 2.0]))
    w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))
    assert _aguardar(lambda: w._vp_pronto and w._arvore_pronta and w._modelo_ifc is not None, timeout=10.0)


def _abrir_projeto_pronto(w, casa: Path, guid_wall: str, monkeypatch) -> None:
    vp_ok, orig_vp = threading.Event(), w.viewport_3d.abrir_ifc
    monkeypatch.setattr(w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_ok.set(), orig_vp(cam, resumo=resumo)))
    w.abrir_projeto_ui(str(casa))
    assert _aguardar(
        lambda: getattr(w, "projeto", None) is not None
        and Path(w.projeto.caminho).resolve() == casa.resolve()
        and vp_ok.is_set(),
        timeout=10.0,
    )
    _concluir_carga_3d(w, guid_wall)
    assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
    monkeypatch.setattr(w.viewport_3d, "abrir_ifc", orig_vp)
