# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C7b (parte A): funcao pura `materiais_das_pecas(ifc, guids)`.

Contrato esperado em `app/openbim_app/planta2d/materiais.py`:
  materiais_das_pecas(ifc, guids) -> dict[str, tuple[str, str | None, list[tuple[str, float | None]], float | None] | None]
  - `ifc`: arquivo ifcopenshell aberto (IFC4 ou IFC2X3).
  - `guids`: iteravel de GlobalIds; guid invalido ou inexistente e ignorado (estilo `niveis_das_pecas`).
  - `camadas`: lista de `(nome_material, espessura)` na ordem de `DirectionSense`
    (`POSITIVE` mantem ordem do `IfcMaterialLayerSet`; `NEGATIVE` inverte).
  - Material pode estar na instancia ou no tipo (`IfcRelDefinesByType`).
  - Suporta `IfcMaterial`, `IfcMaterialLayerSet`, `IfcMaterialLayerSetUsage` (IFC4 e IFC2X3)
    e `IfcMaterialProfileSetUsage` (IFC4).
  - Em IFC2X3, `IfcMaterial` nao possui atributo `Category`: nao pode quebrar.
  - Peca sem material: chave presente com valor `None`.

Decisoes do lider (PO delegou o tecnico, 2026-12-18): valor = (nome, categoria_ifc, camadas, deslocamento);
  nome = LayerSetName/Name do conjunto se houver, senao Name do material; categoria_ifc = Category do material da camada
  mais espessa (None se nao houver, ex. IFC2X3); espessuras em metros; deslocamento = OffsetFromReferenceLine em metros
  (None sem usage), sem inverter pelo DirectionSense; peca sem material = chave presente com None; guid invalido omitido;
  guids=None varre todos os IfcProduct; perfil: camadas = [(material, None)] por perfil.
"""
import ifcopenshell
import ifcopenshell.guid
import pytest


def _mod():
    import openbim_app.planta2d.materiais as M
    return M


def _novo_ifc(esquema="IFC4", unidade="METRE"):
    f = ifcopenshell.file(schema=esquema)
    oh = None
    if esquema == "IFC2X3":
        pessoa = f.create_entity("IfcPerson")
        org = f.create_entity("IfcOrganization", Name="OpenBIM")
        po = f.create_entity("IfcPersonAndOrganization", ThePerson=pessoa, TheOrganization=org)
        app = f.create_entity("IfcApplication", ApplicationDeveloper=org, Version="0", ApplicationFullName="T", ApplicationIdentifier="T")
        oh = f.create_entity("IfcOwnerHistory", OwningUser=po, OwningApplication=app, ChangeAction="ADDED", CreationDate=0)
    prefixo = "MILLI" if unidade == "MILLIMETRE" else None
    lu = f.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Prefix=prefixo, Name="METRE")
    ua = f.create_entity("IfcUnitAssignment", Units=[lu])
    proj = f.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="Teste", UnitsInContext=ua,
                           **({"OwnerHistory": oh} if oh else {}))
    return f, oh, proj


def _kw(oh):
    return {"OwnerHistory": oh} if oh else {}


def _mat(f, nome, categoria=None):
    if f.schema == "IFC2X3" or categoria is None:
        return f.create_entity("IfcMaterial", Name=nome)
    return f.create_entity("IfcMaterial", Name=nome, Category=categoria)


def _parede_programa(f, oh, esp, material="Alvenaria", nome_tipo="Parede 15 cm", linha_off=None, categoria=None):
    """Replica o grafo criado por `app/openbim_app/paredes.py` (1 camada no tipo + usage na parede)."""
    k = 1000.0 if any(u.is_a("IfcSIUnit") and u.UnitType == "LENGTHUNIT" and u.Prefix == "MILLI"
                      for u in f.by_type("IfcSIUnit")) else 1.0
    mat = _mat(f, material, categoria)
    ls = f.create_entity("IfcMaterialLayerSet", MaterialLayers=[f.create_entity("IfcMaterialLayer", Material=mat, LayerThickness=esp * k)],
                         LayerSetName=nome_tipo)
    tp = f.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(), Name=nome_tipo, PredefinedType="NOTDEFINED", **_kw(oh))
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[tp], RelatingMaterial=ls, **_kw(oh))
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name=nome_tipo, **_kw(oh))
    f.create_entity("IfcRelDefinesByType", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w], RelatingType=tp, **_kw(oh))
    off = (-0.5 * esp * k) if linha_off is None else (linha_off * k)
    u = f.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=ls, LayerSetDirection="AXIS2",
                        DirectionSense="POSITIVE", OffsetFromReferenceLine=off)
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w], RelatingMaterial=u, **_kw(oh))
    return w


def _parede_3_camadas(f, oh, sentido="POSITIVE", offset=0.0, nome_tipo="Parede 3C", categoria_ext=None):
    camadas_def = [("RebocoExt", 0.02, categoria_ext), ("Bloco", 0.14, None), ("RebocoInt", 0.02, None)]
    layers = [f.create_entity("IfcMaterialLayer", Material=_mat(f, n, c), LayerThickness=e) for n, e, c in camadas_def]
    ls = f.create_entity("IfcMaterialLayerSet", MaterialLayers=layers, LayerSetName=nome_tipo)
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name=nome_tipo, **_kw(oh))
    u = f.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=ls, LayerSetDirection="AXIS2",
                        DirectionSense=sentido, OffsetFromReferenceLine=offset)
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w], RelatingMaterial=u, **_kw(oh))
    return w


def _parede_material_so_no_tipo(f, oh, nome_mat="Concreto", categoria=None):
    mat = _mat(f, nome_mat, categoria)
    tp = f.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(), Name="TipoConcreto", PredefinedType="NOTDEFINED", **_kw(oh))
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[tp], RelatingMaterial=mat, **_kw(oh))
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="ParedeTipo", **_kw(oh))
    f.create_entity("IfcRelDefinesByType", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w], RelatingType=tp, **_kw(oh))
    return w


def _pilar_perfil_ifc4():
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    mat = _mat(f, "Aco", "steel")
    prof = f.create_entity("IfcRectangleProfileDef", ProfileType="AREA", XDim=0.3, YDim=0.3)
    mp = f.create_entity("IfcMaterialProfile", Name="Alma", Material=mat, Profile=prof)
    ps = f.create_entity("IfcMaterialProfileSet", Name="Perfil30x30", MaterialProfiles=[mp])
    psu = f.create_entity("IfcMaterialProfileSetUsage", ForProfileSet=ps)
    col = f.create_entity("IfcColumn", GlobalId=ifcopenshell.guid.new(), Name="P1")
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[col], RelatingMaterial=psu)
    return f, col


def test_guid_invalido_ignorado():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4")
    w = _parede_programa(f, oh, 0.15)
    res = M.materiais_das_pecas(f, ["nao-existe", "", w.GlobalId])
    assert "nao-existe" not in res
    assert "" not in res
    assert w.GlobalId in res


@pytest.mark.parametrize("esquema", ["IFC4", "IFC2X3"])
def test_parede_do_programa_uma_camada(esquema):
    M = _mod()
    f, oh, _ = _novo_ifc(esquema, "METRE")
    w = _parede_programa(f, oh, 0.15, material="Alvenaria", nome_tipo="Parede 15 cm")
    res = M.materiais_das_pecas(f, [w.GlobalId])
    assert w.GlobalId in res and res[w.GlobalId] is not None
    nome, cat, camadas, desl = res[w.GlobalId]
    assert isinstance(nome, str) and nome
    assert len(camadas) == 1
    assert camadas[0][0] == "Alvenaria"
    assert camadas[0][1] == pytest.approx(0.15)


@pytest.mark.parametrize("esquema", ["IFC4", "IFC2X3"])
def test_material_so_no_tipo(esquema):
    M = _mod()
    f, oh, _ = _novo_ifc(esquema, "METRE")
    w = _parede_material_so_no_tipo(f, oh, nome_mat="Concreto", categoria="concrete" if esquema == "IFC4" else None)
    assert not list(getattr(w, "HasAssociations", ()) or ())
    res = M.materiais_das_pecas(f, [w.GlobalId])
    assert w.GlobalId in res and res[w.GlobalId] is not None
    nome, _cat, _camadas, _d = res[w.GlobalId]
    assert nome == "Concreto"


@pytest.mark.parametrize("esquema", ["IFC4", "IFC2X3"])
@pytest.mark.parametrize("sentido,esperado", [
    ("POSITIVE", ["RebocoExt", "Bloco", "RebocoInt"]),
    ("NEGATIVE", ["RebocoInt", "Bloco", "RebocoExt"]),
])
def test_parede_3_camadas_ordem_direction_sense(esquema, sentido, esperado):
    M = _mod()
    f, oh, _ = _novo_ifc(esquema, "METRE")
    w = _parede_3_camadas(f, oh, sentido=sentido, offset=-0.09, categoria_ext="plaster" if esquema == "IFC4" else None)
    res = M.materiais_das_pecas(f, [w.GlobalId])
    assert w.GlobalId in res and res[w.GlobalId] is not None
    _nome, cat, camadas, desl = res[w.GlobalId]
    assert [c[0] for c in camadas] == esperado
    assert [c[1] for c in camadas] == pytest.approx([0.02, 0.14, 0.02] if sentido == "POSITIVE" else [0.02, 0.14, 0.02])
    assert desl == pytest.approx(-0.09)
    assert cat is None, "categoria vem da camada mais espessa (Bloco), nao da primeira"
    assert nome == "Parede 3C"


def test_ifc2x3_sem_category_nao_quebra():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC2X3", "METRE")
    w = _parede_3_camadas(f, oh, sentido="POSITIVE")
    mat0 = f.by_type("IfcMaterial")[0]
    assert not hasattr(mat0, "Category")
    res = M.materiais_das_pecas(f, [w.GlobalId])
    assert w.GlobalId in res and res[w.GlobalId] is not None
    _nome, cat, camadas, desl = res[w.GlobalId]
    assert cat is None
    assert len(camadas) == 3


def test_pilar_com_perfil_ifc4():
    M = _mod()
    f, col = _pilar_perfil_ifc4()
    res = M.materiais_das_pecas(f, [col.GlobalId])
    assert col.GlobalId in res and res[col.GlobalId] is not None
    nome, cat, camadas, desl = res[col.GlobalId]
    assert nome == "Perfil30x30" and cat == "steel" and camadas == [("Aco", None)] and desl is None


def test_peca_sem_material_retorna_none():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="SemMat", **_kw(oh))
    res = M.materiais_das_pecas(f, [w.GlobalId])
    assert w.GlobalId in res and res[w.GlobalId] is None


# --- Decisoes de contrato do lider ---


def test_contrato_deslocamento_linha_referencia():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w = _parede_3_camadas(f, oh, sentido="POSITIVE", offset=-0.05)
    res = M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId]
    assert res[3] == pytest.approx(-0.05)


def test_contrato_nome_conjunto_vs_material():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w = _parede_programa(f, oh, 0.15, material="Alvenaria", nome_tipo="Parede 15 cm")
    nome, _cat, _camadas, _d = M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId]
    assert nome == "Parede 15 cm"


def test_contrato_categoria_ifc_formato():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w = _parede_programa(f, oh, 0.15, material="Alvenaria", categoria="masonry")
    _nome, cat, _camadas, _d = M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId]
    assert cat == "masonry"


def test_contrato_espessura_em_metros():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "MILLIMETRE")
    w = _parede_programa(f, oh, 0.15, material="Alvenaria")
    _nome, _cat, camadas, _d = M.materiais_das_pecas(f, [w.GlobalId])[w.GlobalId]
    assert camadas[0][1] == pytest.approx(0.15)


def test_contrato_peca_sem_material_chave_presente_none():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="SemMat", **_kw(oh))
    res = M.materiais_das_pecas(f, [w.GlobalId])
    assert w.GlobalId in res and res[w.GlobalId] is None


def test_contrato_pilar_perfil_camadas():
    M = _mod()
    f, col = _pilar_perfil_ifc4()
    _nome, _cat, camadas, _d = M.materiais_das_pecas(f, [col.GlobalId])[col.GlobalId]
    assert camadas == [("Aco", None)]


def test_contrato_guids_none_lista_todos():
    M = _mod()
    f, oh, _ = _novo_ifc("IFC4", "METRE")
    w = _parede_programa(f, oh, 0.15)
    res = M.materiais_das_pecas(f, None)
    assert w.GlobalId in res
