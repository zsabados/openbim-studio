# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13: pés paralelos idênticos não passam um a um pela grade (mediana do snap em planta grande)."""
import numpy as np

from openbim_app.planta2d import snaps2d


def test_pe_paralelo_repetido_nao_chega_a_grade(monkeypatch):
    chamadas = []
    orig = snaps2d._Grade2D.aceitar
    monkeypatch.setattr(snaps2d._Grade2D, "aceitar", lambda self, x, y: chamadas.append(1) or orig(self, x, y))
    seg = np.array([(float(i), 0.0, i + 1.0, 0.0) for i in range(500)])  # todos dão o mesmo pé
    out = snaps2d._paralelos(seg, np.array((2.0, 0.01)), (1.0, 0.0), 0.1)
    assert out == [((2.0, 0.0), (0.0, 0.0, 1.0, 0.0))] and len(chamadas) == 1
