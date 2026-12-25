# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP mover: a prova de "barrada" olha o pavimento todo quando o passo apaga."""
import ifcopenshell

from openbim_app.desenho.planta import _a_provar


def test_quando_provar_o_pavimento_inteiro():
    f = ifcopenshell.file()
    parede, movel = (f.create_entity(c, GlobalId=ifcopenshell.guid.new()) for c in ("IfcWall", "IfcFurniture"))
    todos = (parede.id(), movel.id())
    assert _a_provar(f, {movel.GlobalId}, (movel.id(),), todos) == (movel.id(),)
    assert _a_provar(f, {parede.GlobalId}, (parede.id(),), todos) == (parede.id(),)
    assert _a_provar(f, {ifcopenshell.guid.new()}, (), todos) == todos  # apagada
