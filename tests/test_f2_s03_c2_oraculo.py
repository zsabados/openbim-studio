# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C2 (Opus; só o Opus edita): inserir e renomear nível, com a planta. Regras: spec F2-S03 §2.5 e §2.6;
cartão F2-S03-C2 critérios 1 a 6. Hoje cada caso falha com AttributeError/ImportError (API nova não existe).
API fixada (além da do C1, docstring de test_f2_s03_c1_oraculo):
  niveis.Inserir = namedtuple("Inserir", "vizinho acima nome cota")  vizinho: GlobalId; acima: bool; cota na unidade do arquivo.
      Válido só se o nome (sem espaços nas pontas) não é vazio nem repetido e a cota fica do lado pedido do vizinho, sem passar
      nem empatar com o próximo nível desse lado. Cria IfcBuildingStorey agregado ao mesmo pai do vizinho, ObjectPlacement com o
      mesmo PlacementRelTo e a mesma orientação do vizinho, z pela cota, Elevation = cota. Planta: §2.5 (só se o arquivo já tem
      vista PLANTA; escala e tamanho da planta do vizinho; nome = nome da planta do vizinho com o final trocado, se termina com o
      nome do vizinho, senão o nome do nível); contida no nível novo. IFC2X3: reusa o IfcOwnerHistory do arquivo (o app não
      configura ifcopenshell.api.owner.settings; aqui ele só vale durante o construir).
  niveis.Renomear = namedtuple("Renomear", "nivel nome")  mesmo teste de nome; nome igual ao atual: sem mudança.
  aplicar/previa aceitam as três operações em sequência (cada uma vê o efeito das anteriores, inclusive o nível inserido, que
      MudarCota com acima=True arrasta); inválido: NivelInvalido, nada muda. Previa.movidos só tem níveis que já existiam.
  niveis.sugerir_cota(niveis, vizinho, acima, por_metro) -> float  (niveis = ler_niveis; por_metro = unidades do arquivo por m)
      meio entre o vizinho e o próximo do lado; nas pontas: vizinho ± o último intervalo daquele lado; um só nível: ± 3 m.
  vistas_ifc.renomear_vista(ifc, gid, nome)  anotação, grupo DRAWING e IfcDocumentInformation.Name; Location igual;
      gid que não é vista: VistaInexistente.
  edicao.renomear sobre IfcBuildingStorey: a mesma regra da planta, no mesmo passo.
Planta "contida no nível" = achada por desenho.selecao._resolver_pavimento. Origem da planta nova: não fixada (pergunta aberta)."""
import dataclasses
from types import SimpleNamespace

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c1_oraculo import montar, mundo, valido


def _nv():
    import openbim_app.niveis as N
    return N


@pytest.fixture
def novo():  # sessão e Historico reais, sem proibir funções da API (o C2 não herda a proibição do C1)
    R.exigir()
    abertos = []

    def abrir(f, k=1000):
        from openbim_app.lateral import Lateral
        from openbim_app.sessao_modelo import SessaoModelo
        from openbim_app.transacao import Historico
        s, lat = SessaoModelo(f), Lateral()
        abertos.append(SimpleNamespace(f=f, s=s, h=Historico(s, lat), k=k, foto=lambda: R.foto(f, lat)))
        return abertos[-1]
    yield abrir
    for x in abertos:
        x.h.encerrar()


def casa(esquema="IFC4", unidade="MILLIMETRE", modelo="brasil", idioma="pt_BR"):
    from openbim_app import novo_projeto as NP
    mod = dataclasses.replace(NP.ler_modelo(NP.PASTA_MODELOS / f"{modelo}.json"), schema=esquema, length_unit=unidade)
    if esquema != "IFC2X3":
        return NP.construir(mod, "Casa", idioma)
    import ifcopenshell.api.owner.settings as S
    with pytest.MonkeyPatch.context() as mp:  # só para nascer; desfeito antes de aplicar
        mp.setattr(S, "get_user", lambda f: (f.by_type("IfcPersonAndOrganization") or [f.createIfcPersonAndOrganization(
            f.createIfcPerson(Id="u"), f.createIfcOrganization(Name="o"))])[0])
        mp.setattr(S, "get_application", lambda f: (f.by_type("IfcApplication") or [f.createIfcApplication(
            f.by_type("IfcOrganization")[0], "1", "t", "t")])[0])
        return NP.construir(dataclasses.replace(mod, materials=()), "Casa", idioma)  # IfcMaterial.Category não existe no 2X3


def nivel(f, nome):
    return next(s for s in f.by_type("IfcBuildingStorey") if s.Name == nome)


def plantas(f, n):
    from openbim_app.desenho.selecao import _resolver_pavimento
    return [a for a in f.by_type("IfcAnnotation") if a.ObjectType == "DRAWING" and _resolver_pavimento(f, a, None) == n]


def nomes(f, a):  # (anotação, grupo da vista, documento, Location)
    grupo = next(r.RelatingGroup for r in a.HasAssignments if r.is_a("IfcRelAssignsToGroup") and r.RelatingGroup.ObjectType == "DRAWING")
    ref = next(r.RelatingDocument for r in a.HasAssociations if r.is_a("IfcRelAssociatesDocument"))
    doc = ref.ReferenceToDocument[0] if f.schema == "IFC2X3" else ref.ReferencedDocument
    return a.Name, grupo.Name, doc.Name, ref.Location


def aplicar(m, *ops):
    return _nv().aplicar(m.s, m.h, list(ops))


def mover(m, desfazer):
    with m.s.escrever() as esc:
        return (m.h.desfazer if desfazer else m.h.refazer)(esc)


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
def test_sugerir_cota(k):  # critério 1; topo = vizinho + último intervalo (spec §2.5), não sempre 3 m
    N = _nv()
    t, c, x, y = N.Nivel("t", "Térreo", 0.0), N.Nivel("c", "Cobertura", 3.0 * k), N.Nivel("x", "X", 2.8 * k), N.Nivel("y", "Y", 7.0 * k)
    s = lambda ns, g, acima: N.sugerir_cota(ns, g, acima, k)  # noqa: E731
    assert s([t, c], "t", True) == pytest.approx(1.5 * k) and s([t, c], "c", False) == pytest.approx(1.5 * k)
    assert s([t, c], "c", True) == pytest.approx(6.0 * k) and s([t, c], "t", False) == pytest.approx(-3.0 * k)
    assert s([t, x, y], "y", True) == pytest.approx(11.2 * k) and s([t, x, y], "t", False) == pytest.approx(-2.8 * k)
    assert s([t, x, y], "x", True) == pytest.approx(4.9 * k)
    assert s([x], "x", True) == pytest.approx(5.8 * k) and s([x], "x", False) == pytest.approx(-0.2 * k)
    with pytest.raises(N.NivelInvalido):
        s([t, c], "nada", True)


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
def test_inserir_posicao_ordem_e_sem_planta(novo, k):  # critérios 2, 3 (sem planta nossa), 6; N1 girado, edifício em z 0,5 m
    import numpy
    N, f = _nv(), montar(k)
    m, n0, n1 = novo(f, k), nivel(f, "N0"), nivel(f, "N1")
    r = aplicar(m, N.Inserir(n1.GlobalId, True, "N1b", 4.5 * k), N.Inserir(n0.GlobalId, False, "Sub", -3.0 * k))
    assert [(n.nome, n.cota) for n in N.ler_niveis(f)] == [
        ("Sub", pytest.approx(-3.0 * k)), ("N0", 0.0), ("N1", pytest.approx(3.0 * k)), ("N1b", pytest.approx(4.5 * k)), ("N2", pytest.approx(6.0 * k))]
    w, ed = mundo(f), f.by_type("IfcBuilding")[0]
    for nome, viz, cota in (("N1b", n1, 4.5), ("Sub", n0, -3.0)):
        n = nivel(f, nome)
        assert n.GlobalId in r.criados and [x.RelatingObject for x in n.Decomposes] == [ed], f"{nome}: fora do edifício"
        assert n.Elevation == pytest.approx(cota * k, abs=1e-6 * k)
        assert n.ObjectPlacement.PlacementRelTo == viz.ObjectPlacement.PlacementRelTo, f"{nome}: posição relativa a outro"
        a, b = w[n.GlobalId], w[viz.GlobalId]
        assert numpy.allclose(a[:3, :3], b[:3, :3], atol=1e-9) and numpy.allclose(a[:2, 3], b[:2, 3], atol=1e-6 * k), nome
        assert a[2, 3] == pytest.approx((0.5 + cota) * k, abs=1e-6 * k)
    assert not f.by_type("IfcAnnotation"), "arquivo sem planta nossa: nenhuma planta"
    valido(f)


@pytest.mark.parametrize("plano", [
    "nome_repetido", "nome_vazio", "empata_com_o_de_cima", "passa_do_de_cima", "lado_errado", "lado_errado_no_topo",
    "vizinho_inexistente", "mudar_cota_empata_com_o_inserido", "dois_inseridos_mesmo_nome", "renomear_repetido", "renomear_vazio"])
def test_recusas_nada_muda(novo, plano):  # critério 2 (nome repetido) e o plano inteiro validado antes (§2.6)
    N = _nv()
    m = novo(casa())
    t, c = nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId
    ops = {"nome_repetido": [N.Inserir(t, True, "Cobertura", 1500.0)], "nome_vazio": [N.Inserir(t, True, "  ", 1500.0)],
           "empata_com_o_de_cima": [N.Inserir(t, True, "X", 3000.0)], "passa_do_de_cima": [N.Inserir(t, True, "X", 4000.0)],
           "lado_errado": [N.Inserir(t, True, "X", -1000.0)], "lado_errado_no_topo": [N.Inserir(c, True, "X", 2000.0)],
           "vizinho_inexistente": [N.Inserir("0000000000000000000000", True, "X", 1500.0)],
           "mudar_cota_empata_com_o_inserido": [N.Inserir(t, True, "X", 1500.0), N.MudarCota(c, 1500.0, False)],
           "dois_inseridos_mesmo_nome": [N.Inserir(t, True, "X", 1000.0), N.Inserir(c, False, "X", 2000.0)],
           "renomear_repetido": [N.Renomear(t, "Cobertura")], "renomear_vazio": [N.Renomear(t, " ")]}[plano]
    antes = m.foto()
    with pytest.raises(N.NivelInvalido):
        N.previa(m.f, ops)
    with pytest.raises(N.NivelInvalido):
        aplicar(m, *ops)
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer


@pytest.mark.parametrize("esquema,unidade", [("IFC4", "MILLIMETRE"), ("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE")])
def test_inserir_cria_planta_como_a_do_vizinho(novo, esquema, unidade):  # critérios 3, 6
    from openbim_app import vistas_ifc as V
    N, k = _nv(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa(esquema, unidade)
    c = nivel(f, "Cobertura")
    [pc] = plantas(f, c)  # a planta do vizinho fica diferente das outras: escala 1:25 e o dobro em x
    pc.Representation.Representations[0].Items[0].TreeRootExpression.XLength *= 2
    for p in (p for r in pc.IsDefinedBy if r.is_a("IfcRelDefinesByProperties") for p in r.RelatingPropertyDefinition.HasProperties):
        p.NominalValue.wrappedValue = {"Scale": "1/25", "HumanScale": "1:25"}.get(p.Name, p.NominalValue.wrappedValue)
    m = novo(f, k)
    r = aplicar(m, N.Inserir(c.GlobalId, False, "Mezanino", 1.5 * k))
    [a] = plantas(m.f, nivel(m.f, "Mezanino"))
    v = V.ler_vista(m.f, a.GlobalId)
    assert (v["tipo"], v["escala"], v["tamanho"]) == ("PLANTA", "1:25", pytest.approx((20.0 * k, 10.0 * k, 3.0 * k)))
    assert nomes(m.f, a)[:3] == ("Planta Mezanino",) * 3 and a.GlobalId in r.criados
    assert len(V.listar_vistas(m.f)) == 3
    valido(m.f)


def test_planta_que_nao_termina_com_o_nome(novo):  # critérios 3 e 4 (segunda metade): "Level 1 plan" não termina com "Level 1"
    from openbim_app import edicao as E
    N, m = _nv(), novo(casa(modelo="generico", idioma="en"))
    l0, l1 = nivel(m.f, "Level 0"), nivel(m.f, "Level 1")
    aplicar(m, N.Inserir(l1.GlobalId, True, "Roof", 6000.0), N.Renomear(l0.GlobalId, "Ground"))
    [a] = plantas(m.f, nivel(m.f, "Roof"))
    assert nomes(m.f, a)[:3] == ("Roof",) * 3, "nome da planta do vizinho não termina com o dele: usa o nome do nível"
    [p0], [p1] = plantas(m.f, l0), plantas(m.f, l1)
    E.renomear(m.s, m.h, l1.GlobalId, "First")
    assert l0.Name == "Ground" and nomes(m.f, p0)[:3] == ("Level 0 plan",) * 3
    assert l1.Name == "First" and nomes(m.f, p1)[:3] == ("Level 1 plan",) * 3
    valido(m.f)


def test_renomear_vista():  # §2.5: anotação, grupo e documento; Location igual
    from openbim_app import vistas_ifc as V
    R.exigir()
    f = casa()
    t, c = nivel(f, "Térreo"), nivel(f, "Cobertura")
    [a], [b] = plantas(f, t), plantas(f, c)
    loc, outra = nomes(f, a)[3], nomes(f, b)
    V.renomear_vista(f, a.GlobalId, "Planta X")
    assert nomes(f, a) == ("Planta X", "Planta X", "Planta X", loc) and nomes(f, b) == outra
    with pytest.raises(V.VistaInexistente):
        V.renomear_vista(f, t.GlobalId, "Y")
    valido(f)


@pytest.mark.parametrize("por", ["plano", "edicao"])
def test_renomear_nivel_leva_a_planta(novo, por):  # critério 4
    from openbim_app import edicao as E
    N, m = _nv(), novo(casa())
    t = nivel(m.f, "Térreo")
    [a], [b] = plantas(m.f, t), plantas(m.f, nivel(m.f, "Cobertura"))
    loc, outra, antes = nomes(m.f, a)[3], nomes(m.f, b), m.foto()
    assert aplicar(m, N.Renomear(t.GlobalId, "Térreo")) is None and not m.h.pode_desfazer, "nome igual: sem passo"
    r = aplicar(m, N.Renomear(t.GlobalId, "Pavimento 1")) if por == "plano" else E.renomear(m.s, m.h, t.GlobalId, "Pavimento 1")
    assert t.Name == "Pavimento 1" and nomes(m.f, a) == ("Planta Pavimento 1",) * 3 + (loc,) and nomes(m.f, b) == outra
    assert {t.GlobalId, a.GlobalId} <= set(r.alterados), "o resumo inclui a planta"
    valido(m.f)
    assert mover(m, True) is not None and not m.h.pode_desfazer, "um passo só"
    assert R.diferencas(antes, m.foto()) == []


@pytest.mark.parametrize("esquema,unidade", [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")])
def test_plano_completo_um_passo(novo, esquema, unidade):  # critérios 5, 6
    from openbim_app import vistas_ifc as V
    N, k = _nv(), 1000 if unidade == "MILLIMETRE" else 1
    m = novo(casa(esquema, unidade), k)
    t, c = nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId
    # na ordem: o Mezanino inserido é arrastado pelo "e os de cima"; a prévia só conta níveis que já existem
    plano = [N.Inserir(t, True, "Mezanino", 1.5 * k), N.MudarCota(t, 0.5 * k, True), N.Renomear(t, "Pavimento 1")]
    antes = m.foto()
    assert N.previa(m.f, plano).movidos == {t: 1, c: 1} and R.diferencas(antes, m.foto()) == []
    aplicar(m, *plano)
    assert m.h.rotulo_desfazer == "Editar níveis"
    assert [(n.nome, n.cota) for n in N.ler_niveis(m.f)] == [
        ("Pavimento 1", pytest.approx(0.5 * k)), ("Mezanino", pytest.approx(2.0 * k)), ("Cobertura", pytest.approx(3.5 * k))]
    assert sorted(v["nome"] for v in V.listar_vistas(m.f)) == ["Planta Cobertura", "Planta Mezanino", "Planta Pavimento 1"]
    valido(m.f)
    depois = m.foto()
    assert mover(m, True) is not None and not m.h.pode_desfazer, "o plano deve ser UM passo"
    assert R.diferencas(antes, m.foto()) == [], "Ctrl+Z não voltou tudo (inclusive a planta nova)"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == []
    valido(m.f)
