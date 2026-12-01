# SPDX-License-Identifier: AGPL-3.0-or-later
"""Malha de um IFC pelo iterador do IfcOpenShell, sem threads.

A geometria do IfcOpenShell mora em `obim_geometria` (ADR-004 3C, regra 9 da trava): o pacote do app nao
pode conter o texto proibido. `Malha` vem do viewport do app (Python puro, sem Qt)."""
from __future__ import annotations

import numpy as np

from openbim_app.viewport.viewport_qrhi.selecao import Malha


def malha_de_ifc(caminho) -> Malha:
    """Constroi a malha de um IFC pelo iterador do IfcOpenShell (um objeto por produto, sem threads)."""
    import ifcopenshell
    import ifcopenshell.geom

    f = ifcopenshell.open(str(caminho))
    cfg = ifcopenshell.geom.settings()
    cfg.set("use-world-coords", True)
    it = ifcopenshell.geom.iterator(cfg, f, 1)
    objetos = []
    if it.initialize():
        while True:
            s = it.get()
            g = s.geometry
            objetos.append((s.guid, np.array(g.verts, dtype=np.float32), np.array(g.faces, dtype=np.int64)))
            if not it.next():
                break
    return Malha(objetos)
