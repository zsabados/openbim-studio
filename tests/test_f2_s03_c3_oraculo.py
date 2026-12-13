# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C3 (Opus; só o Opus edita): apagar nível, movendo as peças ou apagando junto. Regras: spec F2-S03 §2.5 e
§2.6; cartão F2-S03-C3 critérios 1 a 7; PO: peças movidas FICAM NO MESMO LUGAR no mundo. Hoje: AttributeError (sem Apagar).
API fixada (além da do C1, C2 e C2b):
  niveis.Apagar = namedtuple("Apagar", "nivel destino")  nivel e destino: GlobalId ou chave ("novo", i); destino None = junto.
      Entra no plano de aplicar/previa em sequência com as outras operações. NivelInvalido (previa e aplicar; nada muda, sem
      passo): nivel ou destino que não é nível existente naquele ponto do plano, destino == nivel, nível que foi destino e é
      apagado depois, último nível do edifício, junto quando sobra peça em IfcGridPlacement nos eixos de IfcGrid que sairia.
  Com destino: as relações diretas do nível (contém, agrega) passam ao destino (peça de outro nível que preenche vão daqui
      fica no nível dela); todo IfcProduct que sobra fica no mesmo lugar no mundo (1e-6 m); o que era relativo à posição do
      nível passa a ser relativo à do destino; a IfcLocalPlacement do nível sai; posição dividida com quem fica não é editada
      no lugar; destino com Elevation = cota (§2.1). Junto: dependentes (§2.2) saem pela cascata do edicao.apagar (vão,
      preenchimento, partes, IfcSpace e o que ele contém, IfcGrid e eixos); quem sobra fica no lugar.
  Sempre: o nível e as plantas dele saem; nenhuma relação com atributo obrigatório vazio (inclusive a referência espacial
      ao nível); validate 0 erros; um passo de Ctrl+Z para o plano inteiro.
  Previa = namedtuple("Previa", "movidos transferidos apagados")  {GlobalId de nível que já existia: n}: transferidos (com
      destino) e apagados (junto) = dependentes do nível menos as plantas dele (só planta: 0); movidos (MudarCota) soma o
      que Apagar anteriores do plano mandaram ao nível.
  edicao.apagar igual por fora (oráculos F2-S01-C1, C1b, C1c), com a cascata numa função interna sem transação."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c1_oraculo import DEP_N1, montar, valido
from test_f2_s03_c2_oraculo import aplicar, casa, mover, nivel, novo, plantas  # noqa: F401  (novo: fixture)
from test_f2_s03_c2b_oraculo import _recusa

DEP3 = DEP_N1 | {"O2", "P2", "G", "A1"}  # dependentes de N1 no montar3


def _nv():
    import openbim_app.niveis as N
    return N


def _api(f):
    import ifcopenshell.api
    return lambda uso, **kw: ifcopenshell.api.run(uso, f, **kw)


def obj(f, nome):
    return next(e for e in f.by_type("IfcRoot") if e.Name == nome)


def guids(f):
    return {e.Name: e.GlobalId for e in f.by_type("IfcRoot") if e.Name}


def montar3(k):  # montar do C1 e: vão O2 na W (N1) com a porta P2 contida no N2; grade G no N1; A1 (N1) e B0 (N0) dividem posição
    f = montar(k)
    run, e = _api(f), {x.Name: x for x in f.by_type("IfcRoot") if x.Name}
    for c, n in (("IfcOpeningElement", "O2"), ("IfcDoor", "P2"), ("IfcGrid", "G"), ("IfcWall", "A1"), ("IfcWall", "B0")):
        e[n] = run("root.create_entity", ifc_class=c, name=n)
    for nv, ps in (("N2", ("P2",)), ("N1", ("G", "A1")), ("N0", ("B0",))):
        run("spatial.assign_container", products=[e[p] for p in ps], relating_structure=e[nv])
    run("feature.add_feature", feature=e["O2"], element=e["W"])
    run("feature.add_filling", opening=e["O2"], element=e["P2"])
    pl = lambda rel, x, z: f.createIfcLocalPlacement(rel, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((x * k, 0.0, z * k))))  # noqa: E731
    e["O2"].ObjectPlacement, e["P2"].ObjectPlacement = pl(e["W"].ObjectPlacement, 0.3, 0.0), pl(None, 1.0, 6.5)
    e["G"].ObjectPlacement = pl(e["N1"].ObjectPlacement, 0.0, 0.0)
    eixo = lambda n, p: f.createIfcGridAxis(n, f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint(p)]), True)  # noqa: E731
    e["G"].UAxes, e["G"].VAxes = [eixo("A", (10.0 * k, 0.0))], [eixo("1", (0.0, 10.0 * k))]
    e["A1"].ObjectPlacement = e["B0"].ObjectPlacement = pl(None, 5.0, 3.5)
    return f


def casa3(esquema="IFC4", unidade="MILLIMETRE"):  # casa do C2 e, no Térreo: parede Wt contida e IfcSpace Sp agregado (dividem o eixo)
    import ifcopenshell.guid
    f, k = casa(esquema, unidade), 1000 if unidade == "MILLIMETRE" else 1
    t, kw = nivel(f, "Térreo"), {"OwnerHistory": f.by_type("IfcOwnerHistory")[0]} if esquema == "IFC2X3" else {}
    eixo = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((1.0 * k, 2.0 * k, 0.0)))
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Wt", ObjectPlacement=f.createIfcLocalPlacement(t.ObjectPlacement, eixo), **kw)
    sp = f.create_entity("IfcSpace", GlobalId=ifcopenshell.guid.new(), Name="Sp", CompositionType="ELEMENT", ObjectPlacement=f.createIfcLocalPlacement(
        t.ObjectPlacement, eixo), **kw, **({"InteriorOrExteriorSpace": "INTERNAL"} if esquema == "IFC2X3" else {}))
    rel = t.ContainsElements[0]
    rel.RelatedElements = (*rel.RelatedElements, w)
    f.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=t, RelatedObjects=[sp], **kw)
    return f, k


def mundo(f):  # só cadeias em IfcLocalPlacement (a coluna em grade é conferida à parte)
    import ifcopenshell.util.placement as U
    return {e.GlobalId: U.get_local_placement(e.ObjectPlacement) for e in f.by_type("IfcProduct")
            if e.ObjectPlacement and e.ObjectPlacement.is_a("IfcLocalPlacement")}


def no_lugar(f, antes, sumiram, k, sobem=(), dz=0.0):  # quem sumiu saiu do arquivo; o resto igual no mundo (sobem: +dz em z)
    import numpy
    depois = mundo(f)
    for g, a in antes.items():
        if g in sumiram:
            with pytest.raises(RuntimeError):
                f.by_guid(g)
            continue
        d, nome = depois[g], f.by_guid(g).Name
        a = a.copy()
        a[2, 3] += dz if g in sobem else 0.0
        assert numpy.allclose(d[:3, :3], a[:3, :3], rtol=0, atol=1e-9), f"{nome}: rotação mudou"
        assert numpy.allclose(d[:3, 3], a[:3, 3], rtol=0, atol=1e-6 * k), f"{nome}: saiu do lugar"


def limpo(f):  # critério 5: validate e nenhuma relação com atributo obrigatório nulo ou lista vazia
    import ifcopenshell.ifcopenshell_wrapper as W
    valido(f)
    s = W.schema_by_name(f.schema_identifier)
    for rel in f.by_type("IfcRelationship"):
        at = s.declaration_by_name(rel.is_a()).all_attributes()
        assert not any(rel[i] in (None, ()) and not a.optional() for i, a in enumerate(at)), f"relação quebrada: {rel}"


def contem(f, nome):
    return [r.RelatingStructure.Name for r in obj(f, nome).ContainedInStructure]


def um_passo(m, foto):  # critério 5: Ctrl+Z volta tudo num passo, Ctrl+Y refaz
    depois = m.foto()
    assert m.h.rotulo_desfazer == "Editar níveis"
    assert mover(m, True) is not None and not m.h.pode_desfazer, "o plano deve ser UM passo"
    assert R.diferencas(foto, m.foto()) == [], "Ctrl+Z não voltou tudo"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"


@pytest.mark.parametrize("dest", ["N0", "N2"])  # N0: outra cota, sem giro (N1 é girado); N2: Elevation errado
@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
def test_mover_fica_no_mesmo_lugar(novo, k, dest):  # critérios 1, 5, 6
    N, f = _nv(), montar3(k)
    m, g = novo(f, k), guids(f)
    op, pl_n1, b0 = N.Apagar(g["N1"], g[dest]), obj(f, "N1").ObjectPlacement.id(), obj(f, "B0").ObjectPlacement
    b0_antes = (b0.id(), b0.RelativePlacement.id(), b0.RelativePlacement.Location.Coordinates)
    antes, foto = mundo(f), m.foto()
    assert N.previa(f, [op]) == N.Previa(movidos={}, transferidos={g["N1"]: len(DEP3)}, apagados={})
    assert R.diferencas(foto, m.foto()) == [], "previa mudou o arquivo"
    assert aplicar(m, op) is not None
    no_lugar(f, antes, {g["N1"]}, k)
    d = obj(f, dest)
    with pytest.raises(RuntimeError):
        f.by_id(pl_n1)
    assert [n.nome for n in N.ler_niveis(f)] == ["N0", "N2"]
    assert all(contem(f, n) == [dest] for n in ("W", "WA", "G", "A1")) and [r.RelatingObject.Name for r in obj(f, "Sala").Decomposes] == [dest]
    assert (contem(f, "M"), contem(f, "P2"), contem(f, "Ref"), contem(f, "B0")) == (["Sala"], ["N2"], ["N0"], ["N0"])
    assert all(obj(f, n).ObjectPlacement.PlacementRelTo == d.ObjectPlacement for n in ("W", "Sala", "G")), "relativo ao destino"
    assert obj(f, "Vao").VoidsElements[0].RelatingBuildingElement.Name == "WA" and obj(f, "O2").VoidsElements[0].RelatingBuildingElement.Name == "W"
    b0 = obj(f, "B0").ObjectPlacement
    assert (b0.id(), b0.RelativePlacement.id(), b0.RelativePlacement.Location.Coordinates) == b0_antes, "posição dividida editada"
    assert d.Elevation == pytest.approx({"N0": 0.0, "N2": 6.0}[dest] * k, abs=1e-6 * k)
    limpo(f)
    um_passo(m, foto)


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
def test_apagar_junto(novo, k):  # critérios 2, 5, 6; P2 (contida no N2) preenche vão de N1: sai na cascata
    N, f = _nv(), montar3(k)
    m, g = novo(f, k), guids(f)
    op = N.Apagar(g["N1"], None)
    assert N.previa(f, [op]) == N.Previa(movidos={}, transferidos={}, apagados={g["N1"]: len(DEP3)})
    antes, foto = mundo(f), m.foto()
    aplicar(m, op)
    no_lugar(f, antes, {g[n] for n in ("N1", *DEP3)}, k)
    assert not f.by_type("IfcGridAxis") and not f.by_type("IfcOpeningElement") and not f.by_type("IfcRelFillsElement")
    assert [n.nome for n in N.ler_niveis(f)] == ["N0", "N2"] and contem(f, "C") == ["N2"] and contem(f, "Ref") == ["N0"]
    assert obj(f, "B0").ObjectPlacement.RelativePlacement.Location.Coordinates == (5.0 * k, 0.0, 3.5 * k)
    limpo(f)
    um_passo(m, foto)


@pytest.mark.parametrize("dest", ["Cobertura", None])
@pytest.mark.parametrize("esquema,unidade", [("IFC4", "MILLIMETRE"), ("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE")])
def test_planta_sai_sempre_e_esquemas(novo, esquema, unidade, dest):  # critérios 1, 2, 5, 6; Cobertura sem agregação antes
    from openbim_app import vistas_ifc as V
    N, (f, k) = _nv(), casa3(esquema, unidade)
    m, g, t = novo(f, k), guids(f), nivel(f, "Térreo")
    [pt], op = plantas(f, t), N.Apagar(t.GlobalId, dest and g[dest])
    conta = {t.GlobalId: 2}  # Wt e Sp; a planta não conta
    assert N.previa(f, [op]) == N.Previa(movidos={}, transferidos=conta if dest else {}, apagados={} if dest else conta)
    antes, foto, sai = mundo(f), m.foto(), {t.GlobalId, pt.GlobalId} | (set() if dest else {g["Wt"], g["Sp"]})
    aplicar(m, op)
    no_lugar(f, antes, sai, k)
    assert [v["nome"] for v in V.listar_vistas(f)] == ["Planta Cobertura"] and [n.nome for n in N.ler_niveis(f)] == ["Cobertura"]
    if dest:
        assert contem(f, "Wt") == ["Cobertura"] and [r.RelatingObject.Name for r in obj(f, "Sp").Decomposes] == ["Cobertura"]
    limpo(f)
    um_passo(m, foto)


@pytest.mark.parametrize("dest", ["Térreo", None])
def test_nivel_so_com_planta(novo, dest):  # critério 3
    from openbim_app import vistas_ifc as V
    N, m = _nv(), novo(casa())
    c = nivel(m.f, "Cobertura")
    [pc], gc = plantas(m.f, c), c.GlobalId
    op = N.Apagar(gc, dest and nivel(m.f, dest).GlobalId)
    assert N.previa(m.f, [op]) == N.Previa(movidos={}, transferidos={gc: 0} if dest else {}, apagados={} if dest else {gc: 0})
    antes = mundo(m.f)
    aplicar(m, op)
    no_lugar(m.f, antes, {gc, pc.GlobalId}, 1000)
    assert [n.nome for n in N.ler_niveis(m.f)] == ["Térreo"] and [v["nome"] for v in V.listar_vistas(m.f)] == ["Planta Térreo"]
    limpo(m.f)


@pytest.mark.parametrize("plano", [
    "ultimo", "destino_apagado_depois", "destino_apagado_antes", "destino_ele_mesmo", "destino_inexistente", "destino_nao_e_nivel",
    "nivel_inexistente", "nivel_nao_e_nivel", "duas_vezes", "cota_do_apagado", "renomear_apagado", "inserir_junto_ao_apagado",
    "novo_destino_apagado", "chave_fora"])
def test_recusas_nada_muda(novo, plano):  # critério 4 e plano validado inteiro antes (§2.6)
    N, m = _nv(), novo(casa())
    t, c, A, z = nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId, _nv().Apagar, "0" * 22
    [pt] = plantas(m.f, nivel(m.f, "Térreo"))
    _recusa(m, {"ultimo": [A(t, None), A(c, None)], "destino_apagado_depois": [A(t, c), A(c, None)],
                "destino_apagado_antes": [A(c, None), A(t, c)], "destino_ele_mesmo": [A(t, t)], "destino_inexistente": [A(t, z)],
                "destino_nao_e_nivel": [A(t, pt.GlobalId)], "nivel_inexistente": [A(z, None)], "nivel_nao_e_nivel": [A(pt.GlobalId, None)],
                "duas_vezes": [A(t, None), A(t, c)], "cota_do_apagado": [A(t, c), N.MudarCota(t, 500.0, False)],
                "renomear_apagado": [A(t, None), N.Renomear(t, "X")], "inserir_junto_ao_apagado": [A(t, None), N.Inserir(t, True, "X", 1500.0)],
                "novo_destino_apagado": [N.Inserir(t, True, "X", 1500.0), A(t, ("novo", 0)), A(("novo", 0), None)],
                "chave_fora": [A(t, ("novo", 0))]}[plano])


def test_ultimo_nivel_do_arquivo(novo):  # critério 4, arquivo com um nível só
    import ifcopenshell.api.root
    from openbim_app import vistas_ifc as V
    f = casa()
    c = nivel(f, "Cobertura")
    [pc] = plantas(f, c)
    V.apagar_vista(f, pc.GlobalId)
    ifcopenshell.api.root.remove_product(f, product=c)
    _recusa(novo(f), [_nv().Apagar(nivel(f, "Térreo").GlobalId, None)])


@pytest.mark.parametrize("dest", ["N0", None])
def test_grade_do_nivel(novo, dest):  # coluna de N0 em IfcGridPlacement nos eixos da G (contida no N1)
    N, f = _nv(), montar3(1000)
    col = _api(f)("root.create_entity", ifc_class="IfcColumn", name="Cg")
    _api(f)("spatial.assign_container", products=[col], relating_structure=obj(f, "N0"))
    gr = obj(f, "G")
    col.ObjectPlacement = gp = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection([gr.UAxes[0], gr.VAxes[0]], (0.0, 0.0, 0.0)), None)
    m, g = novo(f), guids(f)
    if dest is None:  # junto deixaria a coluna que fica sem os eixos
        return _recusa(m, [N.Apagar(g["N1"], None)])
    antes = mundo(f)
    aplicar(m, N.Apagar(g["N1"], g[dest]))
    no_lugar(f, antes, {g["N1"]}, 1000)
    assert contem(f, "G") == ["N0"] and col.ObjectPlacement == gp and len(f.by_type("IfcGridAxis")) == 2
    assert gp.PlacementLocation.IntersectingAxes == (gr.UAxes[0], gr.VAxes[0])
    limpo(f)


def test_plano_misto_um_passo(novo):  # §2.6: Apagar, depois MudarCota do destino (arrasta o que chegou) e Renomear
    N, f = _nv(), montar3(1000)
    m, g = novo(f), guids(f)
    plano = [N.Apagar(g["N1"], g["N2"]), N.MudarCota(g["N2"], 7000.0, False), N.Renomear(g["N0"], "Térreo")]
    chegam = {g[n] for n in DEP3 | {"C", "N2"}}  # P2 já era do N2
    assert N.previa(f, plano) == N.Previa(movidos={g["N2"]: len(chegam) - 1}, transferidos={g["N1"]: len(DEP3)}, apagados={})
    antes, foto = mundo(f), m.foto()
    aplicar(m, *plano)
    no_lugar(f, antes, {g["N1"]}, 1000, sobem=chegam, dz=1000.0)
    assert [(n.nome, n.cota) for n in N.ler_niveis(f)] == [("Térreo", 0.0), ("N2", pytest.approx(7000.0))]
    limpo(f)
    um_passo(m, foto)


def test_destino_inserido_no_mesmo_plano(novo):  # chave ("novo", i) como destino; a MudarCota só vale porque o Térreo saiu
    N, (f, k) = _nv(), casa3()
    m, g, t = novo(f), guids(f), nivel(f, "Térreo").GlobalId
    plano = [N.Inserir(t, True, "Mezanino", 1500.0), N.Apagar(t, ("novo", 0)), N.MudarCota(("novo", 0), -1000.0, False)]
    assert N.previa(f, plano) == N.Previa(movidos={}, transferidos={t: 2}, apagados={})
    from openbim_app import vistas_ifc as V
    antes, [pt] = mundo(f), plantas(f, nivel(f, "Térreo"))
    aplicar(m, *plano)
    no_lugar(f, antes, {t, pt.GlobalId}, k, sobem={g["Wt"], g["Sp"]}, dz=-2500.0)  # chegam ao Mezanino (1500), que desce a -1000
    assert [(n.nome, n.cota) for n in N.ler_niveis(f)] == [("Mezanino", pytest.approx(-1000.0)), ("Cobertura", pytest.approx(3000.0))]
    assert contem(f, "Wt") == ["Mezanino"] and sorted(v["nome"] for v in V.listar_vistas(f)) == ["Planta Cobertura", "Planta Mezanino"]
    limpo(f)
