# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C4 (Opus; só o Opus edita): eixos no IFC (`IfcGrid`), motor sem Qt, e árvore sem `IfcGrid`.
Regras: spec F2-S03 §2.7 e §3.3; cartão F2-S03-C4 critérios 1 a 7. IFC4 e IFC2X3.
API de `app/openbim_app/eixos.py` (fixada aqui):
  GradeInvalida(ValueError).
  nome_seguinte(nomes, direcao) -> str  direcao "u" (letras A..Z, AA, AB.. AZ, BA..) ou "v" (números "1", "2"..).
      Devolve o PRIMEIRO nome da sequência que não está em `nomes` (buraco é preenchido: ["A","C"] -> "B").
  Eixo = namedtuple("Eixo", "nome posicao")  posicao em METROS no sistema da grade (U: y da linha; V: x da linha).
  Grade (dataclass ou namedtuple): guid (GlobalId do IfcGrid), eixos_u, eixos_v (tuplas de Eixo, na ordem do
      UAxes/VAxes), editavel (bool). ler_grade(arquivo) -> Grade | None: o primeiro IfcGrid do arquivo; None sem grade.
      editavel falso: algum eixo sem IfcPolyline de 2 pontos, U não paralelo ao x, V não paralelo ao y, ou WAxes.
      Com editavel falso a posicao pode ser None.
  aplicar_grade(sessao, historico, eixos_u, eixos_v) -> resumo da transação. eixos_*: sequências de (nome, posicao).
      Recusa com GradeInvalida, ANTES de abrir passo (nada muda): direção vazia (UAxes/VAxes são [1:?]), nome repetido
      nas duas direções juntas, grade existente com editavel falso. Sem grade: cria ("Criar grade"); com grade: regrava a
      primeira ("Editar grade"), mesmo GlobalId, sem curva ou IfcGridAxis sobrando. Um passo (historico.transacao) por chamada.
      IfcGrid contido no IfcBuilding; ObjectPlacement criado ANTES dos eixos, relativo ao do edifício (absoluto se ele
      não tem), na origem dele; PredefinedType RECTANGULAR (IFC2X3 não tem). IFC2X3: OwnerHistory em todo IfcRoot novo
      (padrão vistas_ifc._kw). Eixo: grid.create_grid_axis (AxisTag = nome, SameSense True) + grid.create_axis_curve:
      polilinha 2D de 2 pontos do menor ao maior eixo da outra direção, 1,00 m além de cada lado, ponto inicial no menor.
  segmentos(arquivo) -> list[(nome, p1, p2)]  p1, p2 = (x, y, z) em metros no mundo; TODAS as IfcGrid; um segmento
      por par de pontos seguidos da polilinha. Grade contida num IfcBuilding: repetida em cada IfcBuildingStorey do
      edifício, com z = z no mundo da ObjectPlacement do nível (não o Elevation). Outro contêiner (nível ou nenhum): uma
      vez, na z no mundo da própria grade. Ordem livre.
arvore_modelo.construir_arvore: IfcGrid não aparece (nem em "Sem pavimento")."""
from types import SimpleNamespace

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

ESQUEMAS = ("IFC4", "IFC2X3")
U = [("A", 0.0), ("B", 4.0), ("C", 8.0)]
V = [("1", 0.0), ("2", 3.5), ("3", 7.0), ("4", 10.5)]
OFS = (5.0, 2.0, 10.0)  # posição do edifício (m); níveis relativos a ele em 0 e 3 m (Elevation 0 e 3000 mm)


def _ex():
    import openbim_app.eixos as E  # hoje: ModuleNotFoundError em cada caso
    return E


def montar(esquema, desl=OFS):
    """Projeto em mm: terreno > edifício em `desl` > Térreo (0) e Cobertura (3 m), posições relativas ao edifício."""
    R.exigir()
    import numpy as np
    import ifcopenshell
    import ifcopenshell.api as A
    f = ifcopenshell.file(schema=esquema)
    if esquema == "IFC2X3":  # usuário no arquivo: a api cria OwnerHistory sozinha (sem mexer em owner.settings)
        org = f.createIfcOrganization(None, "O")
        f.createIfcOwnerHistory(f.createIfcPersonAndOrganization(f.createIfcPerson(None, "P", None), org),
                                f.createIfcApplication(org, "1", "App", "App"), None, "ADDED", None, None, None, 0)
    run = lambda u, **k: A.run(u, f, **k)  # noqa: E731
    cria = lambda c, n: run("root.create_entity", ifc_class=c, name=n)  # noqa: E731
    proj = cria("IfcProject", "P")
    run("unit.assign_unit", length={"is_metric": True, "raw": "MILLIMETERS"})
    run("context.add_context", context_type="Model")
    sit, ed = cria("IfcSite", "Terreno"), cria("IfcBuilding", "Edificio")
    run("aggregate.assign_object", products=[sit], relating_object=proj)
    run("aggregate.assign_object", products=[ed], relating_object=sit)
    m = np.eye(4)
    m[:3, 3] = desl
    run("geometry.edit_object_placement", product=ed, matrix=m)
    for n, z in (("Terreo", 0.0), ("Cobertura", 3.0)):
        s = cria("IfcBuildingStorey", n)
        s.Elevation = z * 1000
        run("aggregate.assign_object", products=[s], relating_object=ed)
        m[2, 3] = desl[2] + z
        run("geometry.edit_object_placement", product=s, matrix=m)
    return f


def sessao(f):
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    s, lat = SessaoModelo(f), Lateral()
    return SimpleNamespace(f=f, s=s, h=Historico(s, lat), lat=lat)


def desfazer(x):
    with x.s.escrever() as esc:
        x.h.desfazer(esc)


def erros(f):
    import ifcopenshell.validate as V_
    log = V_.json_logger()
    V_.validate(f, log)
    return [str(e.get("message"))[:160] for e in log.statements if e.get("level") != "info"]


def pontos(eixo):
    return [tuple(p.Coordinates) for p in eixo.AxisCurve.Points]


def grade(f):
    (g,) = f.by_type("IfcGrid")
    return g


def lido(g):  # (nomes e posições por direção) de ler_grade
    return [(e.nome, pytest.approx(e.posicao)) for e in g.eixos_u], [(e.nome, pytest.approx(e.posicao)) for e in g.eixos_v]


def segs(f):
    return sorted((n, tuple(round(c, 6) for c in a), tuple(round(c, 6) for c in b)) for n, a, b in _ex().segmentos(f))


def test_nome_seguinte():
    E = _ex()
    assert [E.nome_seguinte([], "u"), E.nome_seguinte([], "v")] == ["A", "1"]
    assert E.nome_seguinte(["A", "B", "C"], "u") == "D" and E.nome_seguinte(["1", "2", "3"], "v") == "4"
    assert E.nome_seguinte(["A", "C"], "u") == "B" and E.nome_seguinte(["1", "3"], "v") == "2"
    az = [chr(65 + i) for i in range(26)]
    assert E.nome_seguinte(az, "u") == "AA" and E.nome_seguinte(az + ["AA"], "u") == "AB"
    assert E.nome_seguinte(az + ["A" + c for c in az], "u") == "BA"
    assert E.nome_seguinte(["1", "A"], "u") == "B"  # nomes das duas direções juntos não colidem


def test_criar_no_projeto_novo_mm():  # critério 1, IFC4 do `construir`
    from openbim_app import novo_projeto as N
    E = _ex()
    x = sessao(N.construir(N.ler_modelo(N.PASTA_MODELOS / "brasil.json"), "Casa", "pt-BR"))
    poli0 = len(x.f.by_type("IfcPolyline"))
    assert E.ler_grade(x.f) is None
    assert E.aplicar_grade(x.s, x.h, U, V) is not None
    g, ed = grade(x.f), x.f.by_type("IfcBuilding")[0]
    assert [r.RelatingStructure for r in g.ContainedInStructure] == [ed]
    assert g.ObjectPlacement is not None and g.PredefinedType == "RECTANGULAR"
    assert [a.AxisTag for a in g.UAxes] == ["A", "B", "C"] and [a.AxisTag for a in g.VAxes] == ["1", "2", "3", "4"]
    assert all(a.SameSense is True for a in g.UAxes + g.VAxes)
    assert [pontos(a) for a in g.UAxes] == [[pytest.approx((-1000, y)), pytest.approx((11500, y))] for y in (0, 4000, 8000)]
    assert [pontos(a) for a in g.VAxes] == [[pytest.approx((x_, -1000)), pytest.approx((x_, 9000))] for x_ in (0, 3500, 7000, 10500)]
    assert len(x.f.by_type("IfcPolyline")) == poli0 + 7
    assert x.h.rotulo_desfazer == "Criar grade" and not erros(x.f)
    lg = E.ler_grade(x.f)
    assert lg.editavel is True and lg.guid == g.GlobalId and lido(lg) == (U, V)
    # critério 6, edifício em z 0: cada eixo em cada nível (Térreo 0, Cobertura 3 m)
    s = segs(x.f)
    assert len(s) == 14 and {a[2] for _, a, _ in s} == {0.0, 3.0} and {b[2] for _, _, b in s} == {0.0, 3.0}
    assert ("A", (-1.0, 0.0, 3.0), (11.5, 0.0, 3.0)) in s and ("4", (10.5, -1.0, 0.0), (10.5, 9.0, 0.0)) in s


@pytest.fixture(params=ESQUEMAS)
def criada(request):
    x = sessao(montar(request.param))
    x.foto0 = R.foto(x.f, x.lat)
    _ex().aplicar_grade(x.s, x.h, U, V)
    return x


def test_edificio_deslocado_placement_e_validate(criada):  # critérios 1, 2 e 6
    f, g = criada.f, grade(criada.f)
    assert g.ObjectPlacement.PlacementRelTo == f.by_type("IfcBuilding")[0].ObjectPlacement
    assert not erros(f), "validate com 0 erros"
    if f.schema == "IFC4":
        assert g.PredefinedType == "RECTANGULAR"
    # curva local (mm) mesmo com edifício fora da origem: placement criado antes dos eixos
    assert pontos(g.UAxes[1]) == [pytest.approx((-1000, 4000)), pytest.approx((11500, 4000))]
    assert lido(_ex().ler_grade(f)) == (U, V)
    s = segs(f)  # mundo = edifício + local; z dos níveis no mundo (10 e 13 m), não o Elevation (0 e 3 m)
    assert len(s) == 14 and {a[2] for _, a, _ in s} == {10.0, 13.0}
    assert ("B", (4.0, 6.0, 13.0), (16.5, 6.0, 13.0)) in s and ("1", (5.0, 1.0, 10.0), (5.0, 11.0, 10.0)) in s


def test_editar_desfazer(criada):  # critérios 3 e 4
    E, f = _ex(), criada.f
    guid, foto1 = grade(f).GlobalId, R.foto(f, criada.lat)
    u2 = [("A", 0.0), ("B", 5.0), ("C", 8.0), (E.nome_seguinte([n for n, _ in U + V], "u"), 12.0)]
    v2 = [("1", 0.0), ("3", 7.0)]  # apaga 2 e 4
    E.aplicar_grade(criada.s, criada.h, u2, v2)
    g = grade(f)
    assert g.GlobalId == guid and criada.h.rotulo_desfazer == "Editar grade"
    assert lido(E.ler_grade(f)) == (u2, v2) and u2[3][0] == "D"
    assert [pontos(a) for a in g.UAxes] == [[pytest.approx((-1000, y)), pytest.approx((8000, y))] for y in (0, 5000, 8000, 12000)]
    assert [pontos(a) for a in g.VAxes] == [[pytest.approx((x_, -1000)), pytest.approx((x_, 13000))] for x_ in (0, 7000)]
    assert len(f.by_type("IfcGridAxis")) == 6 and len(f.by_type("IfcPolyline")) == 6
    assert not erros(f)
    desfazer(criada)  # um passo volta a grade de antes
    assert R.diferencas(foto1, R.foto(f, criada.lat)) == [] and criada.h.rotulo_desfazer == "Criar grade"
    desfazer(criada)
    assert R.diferencas(criada.foto0, R.foto(f, criada.lat)) == [] and E.ler_grade(f) is None


@pytest.mark.parametrize("u, v", [
    ([("A", 0.0), ("1", 4.0)], [("1", 0.0)]),  # repetido entre direções
    ([("A", 0.0), ("A", 4.0)], [("1", 0.0)]),  # repetido na mesma
    ([], [("1", 0.0)]),  # direção vazia
])
def test_recusa_nada_muda(criada, u, v):  # critério 3
    E, antes = _ex(), R.foto(criada.f, criada.lat)
    with pytest.raises(E.GradeInvalida):
        E.aplicar_grade(criada.s, criada.h, u, v)
    assert R.diferencas(antes, R.foto(criada.f, criada.lat)) == [] and criada.h.rotulo_desfazer == "Criar grade"


def de_fora(esquema):
    """Grade de outro programa na Cobertura: eixo A polilinha de 3 pontos, eixo 1 de 2 (mm, relativos à Cobertura)."""
    import ifcopenshell.guid
    f = montar(esquema)
    cob = [s for s in f.by_type("IfcBuildingStorey") if s.Name == "Cobertura"][0]
    oh = f.by_type("IfcOwnerHistory")[0] if esquema == "IFC2X3" else None
    pol = lambda *ps: f.createIfcPolyline([f.createIfcCartesianPoint(p) for p in ps])  # noqa: E731
    g = f.createIfcGrid(ifcopenshell.guid.new(), oh, "Fora", None, None,
                        f.createIfcLocalPlacement(cob.ObjectPlacement, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)))),
                        None, [f.createIfcGridAxis("A", pol((0.0, 0.0), (5000.0, 0.0), (10000.0, 0.0)), True)],
                        [f.createIfcGridAxis("1", pol((0.0, 0.0), (0.0, 8000.0)), True)])
    f.createIfcRelContainedInSpatialStructure(ifcopenshell.guid.new(), oh, None, None, [g], cob)
    return f


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_grade_de_fora(esquema):  # critério 5
    E, x = _ex(), sessao(de_fora(esquema))
    assert E.ler_grade(x.f).editavel is False
    antes = R.foto(x.f, x.lat)
    with pytest.raises(E.GradeInvalida):
        E.aplicar_grade(x.s, x.h, U, V)
    assert R.diferencas(antes, R.foto(x.f, x.lat)) == [] and not x.h.pode_desfazer
    assert segs(x.f) == [("1", (5.0, 2.0, 13.0), (5.0, 10.0, 13.0)),  # só na Cobertura (13 m no mundo)
                         ("A", (5.0, 2.0, 13.0), (10.0, 2.0, 13.0)), ("A", (10.0, 2.0, 13.0), (15.0, 2.0, 13.0))]


@pytest.mark.parametrize("caso", ["inclinado", "triangular"])
def test_grade_nao_retangular(caso):  # §2.7: não retangular é de fora (2 pontos cada, sem o caso dos 3 pontos)
    E, f = _ex(), de_fora("IFC4")
    g = grade(f)
    eixo = lambda n, a, b: f.createIfcGridAxis(n, f.createIfcPolyline([f.createIfcCartesianPoint(a), f.createIfcCartesianPoint(b)]), True)  # noqa: E731
    g.UAxes = [eixo("A", (0.0, 0.0), (10000.0, 2000.0) if caso == "inclinado" else (10000.0, 0.0))]
    if caso == "triangular":
        g.WAxes = [eixo("X", (0.0, 0.0), (8000.0, 8000.0))]
    x = sessao(f)
    assert E.ler_grade(f).editavel is False
    antes = R.foto(f, x.lat)
    with pytest.raises(E.GradeInvalida):
        E.aplicar_grade(x.s, x.h, U, V)
    assert R.diferencas(antes, R.foto(f, x.lat)) == []


def _nos(no):
    yield no
    for f in no.filhos:
        yield from _nos(f)


@pytest.mark.parametrize("fonte", ["edificio", "nivel"])
def test_arvore_sem_grade(fonte):  # critério 7 (grade montada sem `eixos`: falha hoje pela árvore)
    import ifcopenshell.guid
    from openbim_app.arvore_modelo import construir_arvore
    f = de_fora("IFC4")
    if fonte == "edificio":
        (rel,) = f.by_type("IfcRelContainedInSpatialStructure")
        rel.RelatingStructure = f.by_type("IfcBuilding")[0]
    f.createIfcWall(ifcopenshell.guid.new(), None, "Parede", None, None, None, None, None, None)  # solta: Sem pavimento continua
    nos = list(_nos(construir_arvore(f)))
    assert not any(n.classe == "IfcGrid" or n.guid == f.by_type("IfcGrid")[0].GlobalId for n in nos)
    sem = [n for n in nos if n.tipo == "sem_pavimento"]
    assert len(sem) == 1 and sem[0].contagem == 1
