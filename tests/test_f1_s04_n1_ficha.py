# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S04-N1: oraculo do motor da ficha de propriedades (escrito pelo lider)."""
import ifcopenshell.api as api
import pytest

from openbim_app.propriedades_modelo import combinar_fichas, ficha_propriedades


def _dono(f):
    """IFC2X3 exige OwnerHistory: cria usuario e aplicacao minimos."""
    import ifcopenshell.api.owner.settings as cfg
    pessoa = f.create_entity("IfcPerson", Id="t")
    org = f.create_entity("IfcOrganization", Name="t")
    cfg.get_user = lambda ifc: f.create_entity("IfcPersonAndOrganization", ThePerson=pessoa, TheOrganization=org)
    cfg.get_application = lambda ifc: f.create_entity(
        "IfcApplication", ApplicationDeveloper=org, Version="1", ApplicationFullName="t", ApplicationIdentifier="t")


def _modelo(versao="IFC4"):
    f = api.run("project.create_file", version=versao)
    if versao == "IFC2X3":
        _dono(f)
    p = api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    api.run("unit.assign_unit", f)
    s = api.run("root.create_entity", f, ifc_class="IfcSite", name="S")
    b = api.run("root.create_entity", f, ifc_class="IfcBuilding", name="B")
    st = api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Terreo")
    api.run("aggregate.assign_object", f, products=[s], relating_object=p)
    api.run("aggregate.assign_object", f, products=[b], relating_object=s)
    api.run("aggregate.assign_object", f, products=[st], relating_object=b)
    return f, st


def _parede(f, st, nome, comprimento=5.0, tipo=None):
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name=nome)
    api.run("spatial.assign_container", f, products=[w], relating_structure=st)
    ps = api.run("pset.add_pset", f, product=w, name="Pset_WallCommon")
    api.run("pset.edit_pset", f, pset=ps, properties={"IsExternal": True, "FireRating": "2HR", "ThermalTransmittance": 0.35})
    q = api.run("pset.add_qto", f, product=w, name="Qto_WallBaseQuantities")
    api.run("pset.edit_qto", f, qto=q, properties={"Length": comprimento, "Height": 3.0})
    if tipo is not None:
        api.run("type.assign_type", f, related_objects=[w], relating_type=tipo)
    return w


def _grupos(ficha):
    return {g.nome: g for g in ficha.grupos}


def _linhas(grupo):
    return {l.nome: l for l in grupo.linhas}


@pytest.fixture
def cenario():
    f, st = _modelo()
    tipo = api.run("root.create_entity", f, ifc_class="IfcWallType", name="Tipo A")
    ps = api.run("pset.add_pset", f, product=tipo, name="Pset_WallCommon")
    api.run("pset.edit_pset", f, pset=ps, properties={"Reference": "REF-A", "FireRating": "1HR"})
    mat = api.run("material.add_material", f, name="Tijolo")
    api.run("material.assign_material", f, products=[tipo], material=mat)
    w = _parede(f, st, "Parede 1", tipo=tipo)
    return f, w, tipo


def test_guid_inexistente_devolve_none(cenario):
    f, _, _ = cenario
    assert ficha_propriedades(f, "0000000000000000000000") is None


def test_cabecalho_e_ordem_dos_grupos(cenario):
    f, w, _ = cenario
    fi = ficha_propriedades(f, w.GlobalId)
    assert (fi.guid, fi.nome, fi.classe, fi.classe_pt) == (w.GlobalId, "Parede 1", "IfcWall", "Paredes")
    cats = [g.categoria for g in fi.grupos]
    ordem = ["identificacao", "posicao", "tipo", "pset", "qto", "material"]  # F1-S04b-B2: Posicao logo apos Identificacao
    assert cats == sorted(cats, key=ordem.index)
    assert set(cats) == set(ordem)


def test_identificacao(cenario):
    f, w, _ = cenario
    g = _linhas(_grupos(ficha_propriedades(f, w.GlobalId))["Identificação"])
    assert g["Nome"].valor == "Parede 1"
    assert g["GlobalId"].valor == w.GlobalId
    assert g["Classe IFC"].valor == "IfcWall"
    assert g["Descrição"].valor == "-"  # vazio vira traco


def test_pset_elemento_vale_sobre_o_tipo_e_origem(cenario):
    f, w, _ = cenario
    g = _linhas(_grupos(ficha_propriedades(f, w.GlobalId))["Pset_WallCommon"])
    assert g["FireRating"].valor == "2HR" and g["FireRating"].origem == "elemento"
    assert g["Reference"].valor == "REF-A" and g["Reference"].origem == "tipo"
    assert g["IsExternal"].valor == "Sim"
    assert g["ThermalTransmittance"].valor == "0,35"


def test_quantidades_com_unidade(cenario):
    f, w, _ = cenario
    g = _linhas(_grupos(ficha_propriedades(f, w.GlobalId))["Qto_WallBaseQuantities"])
    assert (g["Length"].valor, g["Length"].unidade) == ("5", "m")
    assert (g["Height"].valor, g["Height"].unidade) == ("3", "m")


def test_tipo_material_e_posicao(cenario):
    f, w, _ = cenario
    gs = _grupos(ficha_propriedades(f, w.GlobalId))
    assert _linhas(gs["Tipo"])["Nome"].valor == "Tipo A"
    assert _linhas(gs["Material"])["Nome"].valor == "Tijolo"  # herdado do tipo
    assert _linhas(gs["Posição"])["Pavimento"].valor == "Terreo"


def test_elemento_sem_tipo_nem_material_nao_tem_esses_grupos():
    f, st = _modelo()
    w = _parede(f, st, "Solta")
    cats = {g.categoria for g in ficha_propriedades(f, w.GlobalId).grupos}
    assert "tipo" not in cats and "material" not in cats


def test_modelo_nao_e_alterado(cenario):
    f, w, _ = cenario
    antes = f.to_string()
    ficha_propriedades(f, w.GlobalId)
    assert f.to_string() == antes


def test_ifc2x3(monkeypatch):
    import ifcopenshell.api.owner.settings as cfg
    monkeypatch.setattr(cfg, "get_user", cfg.get_user)  # restaurados no fim; _dono troca os dois
    monkeypatch.setattr(cfg, "get_application", cfg.get_application)
    f, st = _modelo("IFC2X3")
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name="Velha")
    api.run("spatial.assign_container", f, products=[w], relating_structure=st)
    ps = api.run("pset.add_pset", f, product=w, name="Pset_WallCommon")
    api.run("pset.edit_pset", f, pset=ps, properties={"IsExternal": False})
    fi = ficha_propriedades(f, w.GlobalId)
    assert _linhas(_grupos(fi)["Pset_WallCommon"])["IsExternal"].valor == "Não"


def test_combinar_valores_iguais_e_diferentes(cenario):
    f, w1, tipo = cenario
    w2 = _parede(f, f.by_type("IfcBuildingStorey")[0], "Parede 2", comprimento=4.0, tipo=tipo)
    c = combinar_fichas([ficha_propriedades(f, w1.GlobalId), ficha_propriedades(f, w2.GlobalId)])
    gs = _grupos(c)
    assert _linhas(gs["Qto_WallBaseQuantities"])["Length"].valor == "Vários valores"
    assert _linhas(gs["Qto_WallBaseQuantities"])["Height"].valor == "3"
    assert _linhas(gs["Identificação"])["Nome"].valor == "Vários valores"
    assert c.classe_pt == "Paredes"


def test_combinar_mantem_so_linhas_em_todas(cenario):
    f, w1, _ = cenario
    w2 = _parede(f, f.by_type("IfcBuildingStorey")[0], "Sem tipo")
    c = combinar_fichas([ficha_propriedades(f, w1.GlobalId), ficha_propriedades(f, w2.GlobalId)])
    assert "Reference" not in _linhas(_grupos(c)["Pset_WallCommon"])  # so no tipo da primeira
    assert "Tipo" not in _grupos(c)
