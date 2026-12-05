# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S04b-B1: oraculo das unidades em propriedades comuns (escrito pelo lider).

O Revit grava area, volume e comprimento como propriedade comum (IfcPropertySingleValue
com IfcAreaMeasure etc.), nao como Qto. A ficha precisa mostrar a unidade do projeto.
"""
import ifcopenshell.api as api
import pytest

from openbim_app.propriedades_modelo import ficha_propriedades
from test_f1_s04_n1_ficha import _modelo


@pytest.fixture(autouse=True)
def _restaura_owner():
    """O _dono() do teste N1 troca get_user/get_application do ifcopenshell para sempre; devolve ao fim de cada teste."""
    import ifcopenshell.api.owner.settings as cfg
    gu, ga = cfg.get_user, cfg.get_application
    yield
    cfg.get_user, cfg.get_application = gu, ga


def _pset_medidas(f, elem, nome="Dimensions", **medidas):
    """medidas: nome -> (classe do valor IFC, numero ou texto)."""
    props = [
        f.create_entity("IfcPropertySingleValue", Name=n, NominalValue=f.create_entity(cls, v))
        for n, (cls, v) in medidas.items()
    ]
    pset = f.create_entity("IfcPropertySet", GlobalId=ifc_guid(), Name=nome, HasProperties=props)
    f.create_entity("IfcRelDefinesByProperties", GlobalId=ifc_guid(), RelatedObjects=[elem],
                    RelatingPropertyDefinition=pset)


def ifc_guid():
    import ifcopenshell.guid
    return ifcopenshell.guid.new()


def _linhas(ficha, grupo):
    g = next(g for g in ficha.grupos if g.nome == grupo)
    return {l.nome: l for l in g.linhas}


def _ficha(versao="IFC4", comprimento_mm=False):
    f, st = _modelo(versao)
    # o assign_unit padrao do _modelo usa milimetros; aqui fixamos a unidade de comprimento de forma explicita
    api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "MILLIMETERS" if comprimento_mm else "METERS"})
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name="W")
    api.run("spatial.assign_container", f, products=[w], relating_structure=st)
    _pset_medidas(f, w, Area=("IfcAreaMeasure", 5.6), Volume=("IfcVolumeMeasure", 1.51),
                  Length=("IfcLengthMeasure", 3.41), Nota=("IfcLabel", "abc"),
                  Contagem=("IfcInteger", 4), Giro=("IfcPlaneAngleMeasure", 90.0))
    return ficha_propriedades(f, w.GlobalId)


@pytest.mark.parametrize("versao", ["IFC4", "IFC2X3"])
def test_area_volume_comprimento_levam_unidade_do_projeto(versao):
    l = _linhas(_ficha(versao), "Dimensions")
    assert (l["Area"].valor, l["Area"].unidade) == ("5,6", "m²")
    assert (l["Volume"].valor, l["Volume"].unidade) == ("1,51", "m³")
    assert (l["Length"].valor, l["Length"].unidade) == ("3,41", "m")


def test_texto_e_inteiro_sem_unidade():
    l = _linhas(_ficha(), "Dimensions")
    assert l["Nota"].unidade == ""
    assert l["Contagem"].unidade == ""


def test_projeto_em_milimetros_usa_mm_no_comprimento_e_mantem_valor():
    l = _linhas(_ficha(comprimento_mm=True), "Dimensions")
    assert l["Length"].unidade == "mm"
    assert l["Length"].valor == "3,41"  # valor cru do arquivo, nao convertido
    assert l["Area"].unidade == "m²"  # a unidade de area do projeto continua metro quadrado


def test_unidade_desconhecida_fica_vazia_nunca_inventada():
    l = _linhas(_ficha(), "Dimensions")
    assert l["Giro"].unidade in ("", "°", "deg", "grau", "graus")  # so aceita se o projeto define; nunca "m"
    assert l["Giro"].unidade != "m"


def test_painel_mostra_valor_com_unidade():
    from openbim_app.propriedades_painel import _formatar_linha
    l = _linhas(_ficha(), "Dimensions")
    assert _formatar_linha(l["Area"])[1] == "5,6 m²"
