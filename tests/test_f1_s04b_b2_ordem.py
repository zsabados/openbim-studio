# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S04b-B2: oraculo da ordem dos grupos, linhas repetidas e grupos recolhidos (escrito pelo lider).

Decisoes do PO (04/12): ordem fixa Identificacao, Posicao, Dimensoes, Identity Data, Other, depois o resto
(na ordem do arquivo); linha repetida (texto igual ao de uma linha ja mostrada acima) fica escondida, a primeira
fica; grupos fora da lista fixa nascem recolhidos.
"""
import ifcopenshell.api as api
import ifcopenshell.guid
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.propriedades_modelo import (Ficha, Grupo, Linha, combinar_fichas, ficha_propriedades,
                                             grupo_prioritario)
from openbim_app.propriedades_painel import _PAPEL_NOME_GRUPO, PainelPropriedades
from test_f1_s04_n1_ficha import _modelo


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _pset(f, elem, nome, **props):
    """props: nome -> (classe IFC do valor, valor). Ordem de insercao = ordem no arquivo."""
    hp = [f.create_entity("IfcPropertySingleValue", Name=n, NominalValue=f.create_entity(c, v))
          for n, (c, v) in props.items()]
    ps = f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name=nome, HasProperties=hp)
    f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[elem],
                    RelatingPropertyDefinition=ps)


def _parede_revit(nome="W", versao="IFC4"):
    """Parede estilo Revit: grupos fora de ordem, com nomes repetidos entre eles."""
    f, st = _modelo(versao)
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name=nome)
    api.run("spatial.assign_container", f, products=[w], relating_structure=st)
    _pset(f, w, "Construction", Function=("IfcIdentifier", "Exterior"), Width=("IfcLengthMeasure", 0.27))
    _pset(f, w, "Graphics", Cor=("IfcInteger", 5921370))
    _pset(f, w, "Other", Category=("IfcLabel", "Walls"), Type=("IfcLabel", "Generico 200"),
          Family=("IfcLabel", "Basic Wall"))
    _pset(f, w, "Identity Data", **{"Type Name": ("IfcText", "Generico 200"), "Workset": ("IfcIdentifier", "W1")})
    _pset(f, w, "Dimensions", Area=("IfcAreaMeasure", 5.6), Length=("IfcLengthMeasure", 3.4))
    _pset(f, w, "Constraints", **{"Base Offset": ("IfcLengthMeasure", 0.0), "Top Offset": ("IfcLengthMeasure", 0.0)})
    return f, w


def _nomes(ficha):
    return [g.nome for g in ficha.grupos]


def _linhas(ficha, grupo):
    g = next(g for g in ficha.grupos if g.nome == grupo)
    return {l.nome: l for l in g.linhas}


# ---- ordem ----

def test_ordem_fixa_no_topo_e_resto_na_ordem_do_arquivo():
    f, w = _parede_revit()
    nomes = _nomes(ficha_propriedades(f, w.GlobalId))
    assert nomes[:5] == ["Identificação", "Posição", "Dimensions", "Identity Data", "Other"]
    resto = nomes[5:]
    assert set(resto) == {"Construction", "Graphics", "Constraints"}
    assert resto.index("Construction") < resto.index("Graphics") < resto.index("Constraints")


def test_dimensoes_em_portugues_tambem_entra_na_ordem():
    ficha = Ficha("g", "n", "IfcWall", "Paredes", (
        Grupo("Zeta", (Linha("a", "1"),), "pset"),
        Grupo("Dimensões", (Linha("Área", "2"),), "pset"),
        Grupo("Identificação", (Linha("Nome", "n"),), "identificacao"),
    ))
    from openbim_app.propriedades_modelo import ordenar_grupos
    assert [g.nome for g in ordenar_grupos(ficha.grupos)] == ["Identificação", "Dimensões", "Zeta"]


def test_sem_posicao_quando_nao_ha_pavimento():
    f, w = _parede_revit()
    # sem a API: o _dono() dos testes antigos deixa um get_user global que quebra o unassign na suite toda
    for rel in f.by_type("IfcRelContainedInSpatialStructure"):
        f.remove(rel)
    assert "Posição" not in _nomes(ficha_propriedades(f, w.GlobalId))


# ---- repetidas ----

def test_texto_repetido_some_e_a_primeira_fica():
    f, w = _parede_revit()
    ficha = ficha_propriedades(f, w.GlobalId)
    # Identity Data vem antes de Other: "Type Name" fica, "Type" (mesmo texto) some
    assert "Type Name" in _linhas(ficha, "Identity Data")
    assert "Type" not in _linhas(ficha, "Other")
    assert {"Category", "Family"} <= set(_linhas(ficha, "Other"))


def test_numero_zero_traco_e_sim_nao_nunca_contam_como_repetidos():
    f, w = _parede_revit()
    ficha = ficha_propriedades(f, w.GlobalId)
    c = _linhas(ficha, "Constraints")
    assert "Base Offset" in c and "Top Offset" in c  # dois zeros iguais ficam
    g = Grupo("A", (Linha("x", "-"), Linha("y", "Sim"), Linha("z", "Não")), "pset")
    g2 = Grupo("B", (Linha("x2", "-"), Linha("y2", "Sim"), Linha("z2", "Não")), "pset")
    from openbim_app.propriedades_modelo import ordenar_grupos, remover_repetidas
    out = remover_repetidas(ordenar_grupos((g, g2)))
    assert [len(x.linhas) for x in out] == [3, 3]


def test_espacos_nao_contam_na_comparacao():
    from openbim_app.propriedades_modelo import remover_repetidas
    a = Grupo("Other", (Linha("Family and Type", "Basic Wall: Composta - 27 cm"),), "pset")
    b = Grupo("Tipo", (Linha("Nome", "Basic Wall:Composta - 27 cm"), Linha("Classe", "IfcWallType")), "tipo")
    out = remover_repetidas((a, b))
    assert [l.nome for l in out[1].linhas] == ["Classe"]


def test_grupo_que_fica_vazio_some():
    from openbim_app.propriedades_modelo import remover_repetidas
    a = Grupo("Identity Data", (Linha("Type Name", "Generico"),), "pset")
    b = Grupo("Other", (Linha("Type", "Generico"),), "pset")
    out = remover_repetidas((a, b))
    assert [g.nome for g in out] == ["Identity Data"]


def test_valor_diferente_nunca_some():
    from openbim_app.propriedades_modelo import remover_repetidas
    a = Grupo("Identity Data", (Linha("Type Name", "Generico 200"),), "pset")
    b = Grupo("Other", (Linha("Type", "Generico 300"),), "pset")
    assert [g.nome for g in remover_repetidas((a, b))] == ["Identity Data", "Other"]


# ---- selecao multipla ----

def test_selecao_multipla_continua_combinando_com_a_nova_ordem():
    f, w1 = _parede_revit("A")
    w2 = api.run("root.create_entity", f, ifc_class="IfcWall", name="B")
    api.run("spatial.assign_container", f, products=[w2], relating_structure=f.by_type("IfcBuildingStorey")[0])
    _pset(f, w2, "Dimensions", Area=("IfcAreaMeasure", 9.0), Length=("IfcLengthMeasure", 3.4))
    comb = combinar_fichas([ficha_propriedades(f, w1.GlobalId), ficha_propriedades(f, w2.GlobalId)])
    assert _nomes(comb)[:3] == ["Identificação", "Posição", "Dimensions"]
    d = _linhas(comb, "Dimensions")
    assert d["Area"].valor == "Vários valores" and d["Length"].valor == "3,4"


# ---- recolhidos por padrao (painel) ----

def test_prioritarios_nao_sao_recolhidos():
    assert grupo_prioritario(Grupo("Identificação", (), "identificacao"))
    assert grupo_prioritario(Grupo("Identity Data", (), "pset"))
    assert grupo_prioritario(Grupo("OTHER", (), "pset"))
    assert not grupo_prioritario(Grupo("Construction", (), "pset"))
    assert not grupo_prioritario(Grupo("Graphics", (), "pset"))


def _aberto(p, nome):
    m = p.arvore_view.model()
    for r in range(m.rowCount()):
        idx = m.index(r, 0)
        if idx.data(_PAPEL_NOME_GRUPO) == nome:
            return p.arvore_view.isExpanded(idx)
    raise AssertionError(f"grupo {nome} nao achado")


def test_painel_nasce_com_prioritarios_abertos_e_resto_recolhido(qapp):
    f, w = _parede_revit()
    p = PainelPropriedades()
    p.resize(300, 600)
    p.show()
    p.definir_ficha(ficha_propriedades(f, w.GlobalId))
    assert _aberto(p, "Identificação") and _aberto(p, "Dimensions") and _aberto(p, "Identity Data")
    assert not _aberto(p, "Construction") and not _aberto(p, "Graphics")


def test_busca_abre_o_recolhido_com_achado_e_o_usuario_pode_abrir(qapp):
    f, w = _parede_revit()
    p = PainelPropriedades()
    p.resize(300, 600)
    p.show()
    p.definir_ficha(ficha_propriedades(f, w.GlobalId))
    p.campo_busca.setText("Exterior")
    assert _aberto(p, "Construction")
    p.campo_busca.setText("")
    m = p.arvore_view.model()
    idx = next(m.index(r, 0) for r in range(m.rowCount()) if str(m.index(r, 0).data()).startswith("Graphics"))
    p.arvore_view.expand(idx)
    p.definir_ficha(ficha_propriedades(f, w.GlobalId))  # outro elemento: a escolha do usuario vale
    assert _aberto(p, "Graphics")
