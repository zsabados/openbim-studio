# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C7: espessura de camada, Unit propria da propriedade."""
import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.guid

from openbim_app.propriedades_modelo import ficha_propriedades


def _parede():
    f = ifcopenshell.file(schema="IFC4")
    api.run("root.create_entity", f, ifc_class="IfcProject")
    api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "MILLIMETERS"})
    w = api.run("root.create_entity", f, ifc_class="IfcWall")
    gesso = f.create_entity("IfcMaterial", Name="Gesso")
    camadas = [f.create_entity("IfcMaterialLayer", Material=gesso, LayerThickness=e) for e in (10.0, 12.5)]
    conjunto = f.create_entity("IfcMaterialLayerSet", MaterialLayers=camadas)
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w],
                    RelatingMaterial=conjunto)
    cm = f.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Prefix="CENTI", Name="METRE")
    prop = f.create_entity("IfcPropertySingleValue", Name="Vao", Unit=cm,
                           NominalValue=f.create_entity("IfcLengthMeasure", 250.0))
    comprimento = f.create_entity("IfcQuantityLength", Name="Length", LengthValue=4000.0)
    for definicao in (
        f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name="P", HasProperties=[prop]),
        f.create_entity("IfcElementQuantity", GlobalId=ifcopenshell.guid.new(), Name="Q", Quantities=[comprimento]),
    ):
        f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w],
                        RelatingPropertyDefinition=definicao)
    return f, w.GlobalId


def _linhas(ficha):
    return {(g.nome, l.nome): (l.valor, l.unidade) for g in ficha.grupos for l in g.linhas}


def test_camada_e_unit_propria_na_unidade_escolhida():
    linhas = _linhas(ficha_propriedades(*_parede(), unidade=("m", 1.0)))
    # as duas camadas arredondam para 0,01 m e continuam as duas
    assert linhas["Material", "Camada 1"] == ("Gesso, 0,01", "m")
    assert linhas["Material", "Camada 2"] == ("Gesso, 0,01", "m")
    assert linhas["P", "Vao"] == ("2,50", "m")  # 250 cm, nao 250 mm do projeto


def test_sem_unidade_como_antes():
    linhas = _linhas(ficha_propriedades(*_parede()))
    assert linhas["Material", "Camada 1"] == ("Gesso, 10", "")
