# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C7b (parte B): casos complementares e defeitos conhecidos.

Complementa `test_f2_v4_c7b_oraculo_a.py` sem repetir testes.
Fora do escopo: suporte a IfcMaterialConstituentSet, IfcMaterialList,
IfcRelAggregates e IfcMaterialLayerWithOffsets.

Comportamentos simples assumidos quando nao detalhados no oraculo_a:
- Camada com Material=None: nome `""`, espessura em metros, nao quebra.
- Associacao nula ou nao suportada: ignorada; busca proxima associacao
  interpretavel na instancia e depois no tipo.
- Nome fallback sem LayerSetName: usa o 1o material na ordem original do
  IfcMaterialLayerSet, independente de DirectionSense.
"""
import ifcopenshell.guid
import pytest

from test_f2_v4_c7b_oraculo_a import (
    _kw,
    _mat,
    _mod,
    _novo_ifc,
    _parede_3_camadas,
    _parede_programa,
    _pilar_perfil_ifc4,
)


def _associar(f, oh, ent, rel_mat):
    return f.create_entity(
        "IfcRelAssociatesMaterial",
        GlobalId=ifcopenshell.guid.new(),
        RelatedObjects=[ent],
        RelatingMaterial=rel_mat,
        **_kw(oh),
    )


def test_deslocamento_escala_milimetros():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "MILLIMETRE")
    w = _parede_programa(f, oh, 0.15, linha_off=-0.05)
    _nome, _cat, camadas, desl = M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId]
    assert camadas[0][1] == pytest.approx(0.15)
    assert desl == pytest.approx(-0.05)


def test_inversao_espessuras_assimetricas():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    defs = [("Ext", 0.01, "plaster"), ("Nucleo", 0.14, "masonry"), ("Int", 0.03, "plaster")]
    layers = [
        f.create_entity("IfcMaterialLayer", Material=_mat(f, n, c), LayerThickness=e)
        for n, e, c in defs
    ]
    ls = f.create_entity("IfcMaterialLayerSet", MaterialLayers=layers, LayerSetName="Assimetrica")
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="W", **_kw(oh))
    u = f.create_entity(
        "IfcMaterialLayerSetUsage",
        ForLayerSet=ls,
        LayerSetDirection="AXIS2",
        DirectionSense="NEGATIVE",
        OffsetFromReferenceLine=-0.09,
    )
    _associar(f, oh, w, u)
    nome, cat, camadas, desl = M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId]
    assert nome == "Assimetrica"
    assert cat == "masonry"
    assert [c[0] for c in camadas] == ["Int", "Nucleo", "Ext"]
    assert [c[1] for c in camadas] == pytest.approx([0.03, 0.14, 0.01])
    assert desl == pytest.approx(-0.09)


def test_guids_none_valores_corretos():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w1 = _parede_programa(f, oh, 0.15, material="Alvenaria", nome_tipo="P15", categoria="masonry")
    w2 = _parede_3_camadas(f, oh, sentido="POSITIVE", offset=-0.09, nome_tipo="P3C")
    w3 = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="SemMat", **_kw(oh))
    res = M.materiais_das_pecas(f, None)
    assert res[w1.GlobalId] == ("P15", "masonry", [("Alvenaria", pytest.approx(0.15))], pytest.approx(-0.075))
    assert res[w2.GlobalId] == (
        "P3C",
        None,
        [("RebocoExt", pytest.approx(0.02)), ("Bloco", pytest.approx(0.14)), ("RebocoInt", pytest.approx(0.02))],
        pytest.approx(-0.09),
    )
    assert w3.GlobalId in res and res[w3.GlobalId] is None


def test_ifc_material_isolado_completo():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Iso", **_kw(oh))
    _associar(f, oh, w, _mat(f, "Concreto", "concrete"))
    assert M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId] == (
        "Concreto",
        "concrete",
        [("Concreto", None)],
        None,
    )


def test_layerset_direto_sem_usage():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    layers = [
        f.create_entity("IfcMaterialLayer", Material=_mat(f, "A", "plaster"), LayerThickness=0.02),
        f.create_entity("IfcMaterialLayer", Material=_mat(f, "B", "masonry"), LayerThickness=0.14),
    ]
    ls = f.create_entity("IfcMaterialLayerSet", MaterialLayers=layers, LayerSetName="LS")
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="W", **_kw(oh))
    _associar(f, oh, w, ls)
    assert M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId] == (
        "LS",
        "masonry",
        [("A", pytest.approx(0.02)), ("B", pytest.approx(0.14))],
        None,
    )


def test_profileset_direto_sem_usage():
    M = _mod()
    f, col = _pilar_perfil_ifc4()
    ps = f.by_type("IfcMaterialProfileSet")[0]
    col2 = f.create_entity("IfcColumn", GlobalId=ifcopenshell.guid.new(), Name="P2")
    _associar(f, None, col2, ps)
    res = M.materiais_das_pecas(f, [col.GlobalId, col2.GlobalId])
    assert res[col2.GlobalId] == ("Perfil30x30", "steel", [("Aco", None)], None)


def test_camada_material_none_nao_quebra():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    layers = [
        f.create_entity("IfcMaterialLayer", Material=None, LayerThickness=0.05),
        f.create_entity("IfcMaterialLayer", Material=_mat(f, "Bloco", "masonry"), LayerThickness=0.14),
    ]
    ls = f.create_entity("IfcMaterialLayerSet", MaterialLayers=layers, LayerSetName="ComVazio")
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="W", **_kw(oh))
    _associar(f, oh, w, ls)
    assert M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId] == (
        "ComVazio",
        "masonry",
        [("", pytest.approx(0.05)), ("Bloco", pytest.approx(0.14))],
        None,
    )


def test_nome_fallback_layerset_e_profileset():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    ls = f.create_entity(
        "IfcMaterialLayerSet",
        MaterialLayers=[f.create_entity("IfcMaterialLayer", Material=_mat(f, "Tijolo", "masonry"), LayerThickness=0.14)],
        LayerSetName=None,
    )
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="W", **_kw(oh))
    _associar(f, oh, w, ls)

    prof = f.create_entity("IfcRectangleProfileDef", ProfileType="AREA", XDim=0.2, YDim=0.2)
    mp = f.create_entity("IfcMaterialProfile", Name="Secao", Material=_mat(f, "Aco", "steel"), Profile=prof)
    ps = f.create_entity("IfcMaterialProfileSet", Name=None, MaterialProfiles=[mp])
    col = f.create_entity("IfcColumn", GlobalId=ifcopenshell.guid.new(), Name="P")
    _associar(f, oh, col, ps)

    res = M.materiais_das_pecas(f, [w.GlobalId, col.GlobalId])
    assert res[w.GlobalId][0] == "Tijolo"
    assert res[col.GlobalId][0] == "Aco"


def test_usage_sem_offset_retorna_none():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    ls = f.create_entity(
        "IfcMaterialLayerSet",
        MaterialLayers=[f.create_entity("IfcMaterialLayer", Material=_mat(f, "Alvenaria"), LayerThickness=0.15)],
        LayerSetName="SemOff",
    )
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="W", **_kw(oh))
    u = f.create_entity(
        "IfcMaterialLayerSetUsage",
        ForLayerSet=ls,
        LayerSetDirection="AXIS2",
        DirectionSense="POSITIVE",
        OffsetFromReferenceLine=None,
    )
    _associar(f, oh, w, u)
    nome, _cat, camadas, desl = M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId]
    assert nome == "SemOff"
    assert camadas == [("Alvenaria", pytest.approx(0.15))]
    assert desl is None


def test_defeito1_varias_associacoes_ignora_nula_e_nao_suportada():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Multi", **_kw(oh))
    # Placeholder de tipo nao suportado; nao testa suporte a IfcMaterialList.
    nao_sup = f.create_entity("IfcMaterialList", Materials=[_mat(f, "Ignorado")])
    _associar(f, oh, w, None)
    _associar(f, oh, w, nao_sup)
    _associar(f, oh, w, _mat(f, "Concreto", "concrete"))
    assert M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId] == (
        "Concreto",
        "concrete",
        [("Concreto", None)],
        None,
    )


def test_defeito1_instancia_nao_suportada_usa_tipo_valido():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    ls = f.create_entity(
        "IfcMaterialLayerSet",
        MaterialLayers=[f.create_entity("IfcMaterialLayer", Material=_mat(f, "Bloco", "masonry"), LayerThickness=0.14)],
        LayerSetName="TipoValido",
    )
    tp = f.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(), Name="TP", PredefinedType="NOTDEFINED", **_kw(oh))
    _associar(f, oh, tp, ls)
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Inst", **_kw(oh))
    f.create_entity("IfcRelDefinesByType", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w], RelatingType=tp, **_kw(oh))
    # Placeholder de tipo nao suportado; nao testa suporte a IfcMaterialList.
    nao_sup = f.create_entity("IfcMaterialList", Materials=[_mat(f, "Ignorado")])
    _associar(f, oh, w, nao_sup)
    assert M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId] == (
        "TipoValido",
        "masonry",
        [("Bloco", pytest.approx(0.14))],
        None,
    )


def test_defeito4_nome_fallback_ordem_original_com_negative():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    layers = [
        f.create_entity("IfcMaterialLayer", Material=_mat(f, "RebocoExt"), LayerThickness=0.02),
        f.create_entity("IfcMaterialLayer", Material=_mat(f, "Bloco"), LayerThickness=0.14),
        f.create_entity("IfcMaterialLayer", Material=_mat(f, "RebocoInt"), LayerThickness=0.02),
    ]
    ls = f.create_entity("IfcMaterialLayerSet", MaterialLayers=layers, LayerSetName=None)
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="W", **_kw(oh))
    u = f.create_entity(
        "IfcMaterialLayerSetUsage",
        ForLayerSet=ls,
        LayerSetDirection="AXIS2",
        DirectionSense="NEGATIVE",
        OffsetFromReferenceLine=-0.09,
    )
    _associar(f, oh, w, u)
    nome, _cat, camadas, desl = M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId]
    assert nome == "RebocoExt"
    assert [c[0] for c in camadas] == ["RebocoInt", "Bloco", "RebocoExt"]
    assert desl == pytest.approx(-0.09)
