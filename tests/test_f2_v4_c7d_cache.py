# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C7d: a hachura do completo e calculada uma vez por peca (fundo ou tela) e so de novo se o material mudar."""
import numpy as np

from openbim_app.planta2d import completo, vista


def test_reaproveita_e_recalcula_so_o_que_mudou(monkeypatch):
    anel = np.array([[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]])
    grupos = {g: completo.Grupo(g, "IfcWall", (anel,), (), (), (0.0, 0.0, 2.0, 2.0)) for g in ("A", "B")}
    mats = {"A": ("Tijolo", None), "B": ("Tijolo", None)}
    pronto = vista.calcular_hachuras(grupos, mats, 50.0)
    feitas, original = [], vista._hachura_do_grupo
    monkeypatch.setattr(vista, "_hachura_do_grupo", lambda g, m, e: feitas.append(g.guid) or original(g, m, e))
    assert vista.calcular_hachuras(grupos, mats, 50.0, pronto) == pronto and feitas == []
    vista.calcular_hachuras(grupos, {**mats, "B": ("Madeira", None)}, 50.0, pronto)
    assert feitas == ["B"]
