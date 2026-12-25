# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S11-C2 (Opus; só o autor do oráculo edita): editar desenho 2D no IFC (spec F2-S11 §3 e §6 C2; revisao-opus-c1, item 1).
API nova em `openbim_app.desenho2d` (sem Qt). Metros, nos eixos (u, v) da vista de cada desenho. [P] = escolha do oráculo.
  `mover_desenhos(sessao, historico, guids, vetor) -> Resumo | None`          rótulo "Mover desenho" [P]
  `copiar_desenhos(sessao, historico, guids, vetor) -> tuple[GlobalId]`       rótulo "Copiar desenho"; cópias na ordem de guids, na mesma vista [P]
  `apagar_desenhos(sessao, historico, guids) -> Resumo | None`                rótulo "Apagar desenho" [P]
  `mover_vertice(sessao, historico, guid, indice, ponto) -> Resumo | None`    rótulo "Mover vértice"; ponto = posição final; indice de 0 a n-1 [P]
  `trocar_linha(sessao, historico, guids, tipo) -> Resumo | None`             rótulo "Trocar tipo" [P]
  `trocar_area(sessao, historico, guids, preenchimento=None, contorno=None)`  idem; None = manter [P]
Sem passo nem escrita (None; na cópia, ()): lista vazia, vetor nulo, vértice no mesmo lugar, tipo igual ao atual.
Recusa tudo com `DesenhoInvalido`, sem escrever: id que não é desenho nosso ou não se lê; vetor, índice ou ponto ruim; resultado que `criar_*` recusaria
  (limite de 1e6 m, ponto repetido, contorno cruzado, área zero); tipo desconhecido; linha em `trocar_area` e área em `trocar_linha`.
GlobalId repetido na lista vale um. Mover muda os PONTOS; o ObjectPlacement continua sem deslocamento em relação à vista (C1).
O pset OBIM_Drawing2D é editado no lugar (GlobalId dele não muda) e o estilo IFC acompanha o tipo, sem sobra. [P]
Arquivo de terceiros pode dividir ponto, estilo ou pset entre desenhos: editar um não muda o outro.
`ler_desenhos`: desenho nosso com geometria que não se lê é pulado, com aviso no registro (logger "openbim...", WARNING, com o GlobalId [P]); os outros da
  vista continuam lidos.
Não fixado: lista com desenhos de vistas diferentes; apagar desenho ilegível por `apagar_desenhos`."""
import math

import pytest
import s05_conteudo_aux as R
import s06_t04_aux as A
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover as andar, novo  # noqa: F401  (novo: fixture)
from test_f2_s11_c1_oraculo import ELE, QUAD, area, erros, estilos, forma, igual, linha, montar, mundo

TRACO = ((0., 0.), (2., 0.), (2., 1.))


def _d():
    import openbim_app.desenho2d as D
    return D


def faz(c, nome, *a, **kw):
    return getattr(_d(), nome)(c.m.s, c.m.h, *a, **kw)


def lidos(c, vista):
    return {d.guid: d for d in _d().ler_desenhos(c.f, vista)}


def soma(pts, v):
    return [(x + v[0], y + v[1]) for x, y in pts]


def visual(c, gid):  # estilo IFC cru, por conteúdo
    return sorted(repr(s.get_info(recursive=True, include_identifier=False)) for s in estilos(c.f, gid))


def iguais(a, b):
    assert R.diferencas(a, b) == []


def passo(c, antes, rotulo):  # exatamente 1 passo: desfazer volta, refazer repete
    depois = c.m.foto()
    assert c.m.h.rotulo_desfazer == rotulo
    andar(c.m, True)
    iguais(antes, c.m.foto())
    andar(c.m, False)
    iguais(depois, c.m.foto())


def fechado(c, gid):
    pl = forma(c.f, gid)[1]
    assert pl.Points[0].Coordinates == pl.Points[-1].Coordinates, "contorno aberto no IFC"


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_mover_tres_ida_e_volta(novo, esquema, k):  # noqa: F811
    c = montar(novo, esquema, k)
    a, b, d, fora = linha(c, c.cob, TRACO), area(c, c.cob, QUAD), area(c, c.cob, ELE, "solo", "sem"), linha(c, c.cob, TRACO)
    base, v = c.m.foto(), (1.25, -0.5)
    r = faz(c, "mover_desenhos", [a, b, a, d], v)  # repetido não anda duas vezes
    assert r.criados == () == r.apagados and set(r.alterados) == {a, b, d}, r
    x = lidos(c, c.cob)
    assert list(x) == [a, b, d, fora], "a ordem de criação não muda"
    for g, pts in ((a, soma(TRACO, v)), (b, soma(QUAD, v)), (d, soma(ELE, v)), (fora, TRACO)):
        igual(x[g].pontos, pts)
    assert mundo(c.f, a, 1, k) == pytest.approx((3.25, -0.5, 3.), abs=1e-6)
    fechado(c, b)
    fechado(c, d)
    assert erros(c.f) == []
    passo(c, base, "Mover desenho")
    faz(c, "mover_desenhos", (a, b, d), (-v[0], -v[1]))
    x = lidos(c, c.cob)
    for g, pts in ((a, TRACO), (b, QUAD), (d, ELE)):
        igual(x[g].pontos, pts)


@pytest.mark.parametrize("vista,esperado", [("gir", (5 - 1.5, 3 + 1., 3.)), ("corte", (1 + math.cos(math.radians(30)), 2.5, 1.5))])
def test_mover_nos_eixos_da_vista(novo, vista, esperado):  # noqa: F811  girada: u = +y, v = -x; corte: v = altura
    c = montar(novo)
    v = getattr(c, vista)
    g = linha(c, v, TRACO)
    [n] = faz(c, "copiar_desenhos", [g], (1., 1.5))
    faz(c, "mover_desenhos", [g], (1., 1.5))
    for x in (g, n):
        assert mundo(c.f, x, 0, 1000) == pytest.approx(esperado, abs=1e-6)
        igual(lidos(c, v)[x].pontos, soma(TRACO, (1., 1.5)))


@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_copiar_e_independencia(novo, esquema):  # noqa: F811
    c = montar(novo, esquema)
    f = c.f
    a, b = linha(c, c.p1, TRACO, "tracejada"), area(c, c.p1, ELE, "madeira", "grossa")
    conta = lambda: [len(f.by_type(x)) for x in ("IfcRelAssignsToGroup", "IfcRelContainedInSpatialStructure", "IfcGroup", "IfcOwnerHistory")]  # noqa: E731
    rels, base, vis = conta(), c.m.foto(), {g: visual(c, g) for g in (a, b)}
    n = faz(c, "copiar_desenhos", [b, a], (0., 3.))
    r = c.m.h.ultimo_resumo
    assert isinstance(n, tuple) and len(n) == 2 and not {*n} & {a, b}
    assert set(r.criados) == set(n) and r.apagados == () and not {*r.alterados} & {c.p1, *(x.GlobalId for x in c.niveis)}, r
    nb, na = n
    x = lidos(c, c.p1)
    assert set(x) == {a, b, na, nb} and conta() == rels, "entra nas relações que a vista já tem"
    assert (x[na].classe, x[na].tipo, x[na].contorno) == ("linha", "tracejada", None) and (x[nb].classe, x[nb].tipo, x[nb].contorno) == ("area", "madeira", "grossa")
    igual(x[na].pontos, soma(TRACO, (0., 3.)))
    igual(x[nb].pontos, soma(ELE, (0., 3.)))
    fechado(c, nb)
    assert visual(c, na) == vis[a] and visual(c, nb) == vis[b]
    for g, o in ((na, a), (nb, b)):
        assert [y.RelatingStructure for y in f.by_guid(g).ContainedInStructure] == [y.RelatingStructure for y in f.by_guid(o).ContainedInStructure]
        assert f.by_guid(g).ObjectType == f.by_guid(o).ObjectType and f.by_guid(g).ObjectPlacement.PlacementRelTo == f.by_guid(c.p1).ObjectPlacement
    assert erros(f) == [] and lidos(c, c.p2) == {}
    passo(c, base, "Copiar desenho")
    faz(c, "mover_desenhos", n, (5., 5.))  # mexer na cópia não muda o original
    faz(c, "mover_vertice", nb, 0, (-9., -9.))
    faz(c, "trocar_linha", [na], "grossa")
    faz(c, "trocar_area", [nb], "solido", "sem")
    faz(c, "apagar_desenhos", n)
    iguais(base, c.m.foto())


def test_copiar_sem_deslocamento_nem_lista(novo):  # noqa: F811
    c = montar(novo)
    g = linha(c, c.p1)
    antes = c.m.foto()
    assert faz(c, "copiar_desenhos", [g], (0., 0.)) == () == faz(c, "copiar_desenhos", [], (1., 0.))
    for r in (faz(c, "mover_desenhos", [g], (0., 0.)), faz(c, "mover_desenhos", [], (1., 0.)), faz(c, "apagar_desenhos", []), faz(c, "trocar_linha", [], "fina"),
              faz(c, "trocar_area", [], "solido"), faz(c, "trocar_linha", [g], "fina"), faz(c, "mover_vertice", g, 1, (2., 0.))):
        assert r is None
    iguais(antes, c.m.foto())
    a = area(c, c.p1)
    antes = c.m.foto()
    assert faz(c, "trocar_area", [a]) is None and faz(c, "trocar_area", [a], "solido", "fina") is None and faz(c, "mover_vertice", a, 0, (0., 0.)) is None
    iguais(antes, c.m.foto())
    assert andar(c.m, True).apagados == (a,) and andar(c.m, True).apagados == (g,) and not c.m.h.pode_desfazer, "nada disso vira passo"


@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_apagar_sem_sobra(novo, esquema):  # noqa: F811
    import openbim_app.vistas_ifc as V
    c = montar(novo, esquema)
    vazio, vistas = c.m.foto(), V.listar_vistas(c.f)
    a, b = linha(c, c.p1), area(c, c.p1, ELE, "solo", "media")
    dois = c.m.foto()
    for cria, kw in ((linha, {"tipo": "tracejada"}), (area, {"preenchimento": "concreto", "contorno": "tracejada"}), (area, {"preenchimento": "mascara", "contorno": "sem"})):
        g = cria(c, c.p1, **kw)
        tres = c.m.foto()
        r = faz(c, "apagar_desenhos", [g, g])
        assert r.apagados == (g,) and r.criados == () and not {*r.alterados} & {a, b, c.p1, *(x.GlobalId for x in c.niveis)}, r
        iguais(dois, c.m.foto())  # nem ponto, nem estilo, nem pset; os outros dois iguais
        passo(c, tres, "Apagar desenho")
    faz(c, "apagar_desenhos", [b, a])
    iguais(vazio, c.m.foto())
    assert V.listar_vistas(c.f) == vistas and lidos(c, c.p1) == {}, "apagar o último preserva a vista e o grupo"
    assert linha(c, c.p1) in lidos(c, c.p1), "dá para desenhar de novo"


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
@pytest.mark.parametrize("i,novo_pt", [(0, (-1., -2.)), (2, (4., 1.5)), (5, (-0.5, 3.))])
def test_vertice_da_area(novo, k, i, novo_pt):  # noqa: F811
    c = montar(novo, "IFC4", k)
    g, viz = area(c, c.p1, ELE), area(c, c.p1, ELE)
    base = c.m.foto()
    r = faz(c, "mover_vertice", g, i, novo_pt)
    assert r.criados == () == r.apagados and r.alterados == (g,), r
    igual(lidos(c, c.p1)[g].pontos, [novo_pt if j == i else p for j, p in enumerate(ELE)])
    igual(lidos(c, c.p1)[viz].pontos, ELE)
    fechado(c, g)
    passo(c, base, "Mover vértice")


def test_vertice_da_linha_e_contorno_com_dois_pontos_de_fecho(novo):  # noqa: F811
    c = montar(novo)
    g, a, v = linha(c, c.corte, TRACO), area(c, c.p1), linha(c, c.p1, (*QUAD, QUAD[0]))
    faz(c, "mover_vertice", g, 2, (0., 0.))  # linha pode fechar
    igual(lidos(c, c.corte)[g].pontos, (*TRACO[:2], (0., 0.)))
    faz(c, "mover_vertice", v, 0, (-1., -1.))  # linha fechada: o último vai junto (regra nova do C8b)
    igual(lidos(c, c.p1)[v].pontos, ((-1., -1.), *QUAD[1:], (-1., -1.)))
    with c.m.s.escrever() as e, c.m.h.transacao(e):  # outro programa regravou o fecho como ponto separado
        pl = forma(c.f, a)[1]
        pl.Points = (*pl.Points[:-1], c.f.createIfcCartesianPoint(pl.Points[0].Coordinates))
    faz(c, "mover_vertice", a, 0, (-1., -1.))
    fechado(c, a)
    faz(c, "mover_desenhos", [a], (1., 1.))
    fechado(c, a)
    igual(lidos(c, c.p1)[a].pontos, ((0., 0.), (2., 1.), (2., 2.), (1., 2.)))


@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_trocar_tipo(novo, esquema):  # noqa: F811
    c = montar(novo, esquema)
    ls = [linha(c, c.p1, tipo=t) for t in ("fina", "grossa")]
    hs = [area(c, c.p1, ELE, "solido", "fina"), area(c, c.p1, QUAD, "mascara", "sem")]
    modelo = {("l", t): visual(c, linha(c, c.p2, tipo=t)) for t in ("fina", "grossa", "tracejada")}
    modelo |= {("a", *t): visual(c, area(c, c.p2, ELE, *t)) for t in (("solo", "fina"), ("solo", "sem"), ("solo", "tracejada"), ("mascara", "tracejada"))}
    base, pts = c.m.foto(), {g: d.pontos for g, d in lidos(c, c.p1).items()}

    def confere(gs, chave, tipo, contorno):
        x = lidos(c, c.p1)
        assert {g: d.pontos for g, d in x.items()} == pts, "os pontos não mudam"
        for g in gs:
            assert (x[g].tipo, x[g].contorno) == (tipo, contorno) and visual(c, g) == modelo[chave], (g, chave)
    r = faz(c, "trocar_linha", ls, "tracejada")
    assert set(r.alterados) == set(ls) and r.criados == () == r.apagados, r
    confere(ls, ("l", "tracejada"), "tracejada", None)
    passo(c, base, "Trocar tipo")
    r = faz(c, "trocar_area", hs[:1], "solo")  # contorno mantido
    assert r.alterados == (hs[0],), r
    confere(hs[:1], ("a", "solo", "fina"), "solo", "fina")
    faz(c, "trocar_area", hs[:1], contorno="sem")  # preenchimento mantido
    confere(hs[:1], ("a", "solo", "sem"), "solo", "sem")
    faz(c, "trocar_area", hs[1:], contorno="tracejada")  # de "sem" para com contorno
    confere(hs[1:], ("a", "mascara", "tracejada"), "mascara", "tracejada")
    faz(c, "trocar_area", hs, "solo", "tracejada")
    confere(hs, ("a", "solo", "tracejada"), "solo", "tracejada")
    assert erros(c.f) == []
    faz(c, "trocar_linha", ls[:1], "fina")  # volta tudo: igual ao começo, sem estilo solto
    faz(c, "trocar_linha", ls[1:], "grossa")
    faz(c, "trocar_area", hs[:1], "solido", "fina")
    faz(c, "trocar_area", hs[1:], "mascara", "sem")
    iguais(base, c.m.foto())


NAN, INF = math.nan, math.inf


def test_recusa_tudo_e_nao_grava(novo):  # noqa: F811
    c = montar(novo)
    f, D = c.f, _d()
    a, b = linha(c, c.p1, TRACO), area(c, c.p1, QUAD)
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        ext = A.annotation(f, "Externa", "LINEWORK")  # sem o nosso pset
        parede = f.create_entity("IfcWall", GlobalId=A.ifcopenshell.guid.new(), Name="P")
    antes = c.m.foto()

    def recusa(nome, *x, **kw):
        with pytest.raises(D.DesenhoInvalido):
            faz(c, nome, *x, **kw)
        assert R.diferencas(antes, c.m.foto()) == [], (nome, x, kw)
    for ruim in ("naoexiste", c.p1, c.niveis[0].GlobalId, ext.GlobalId, parede.GlobalId):
        for lista in ([a, ruim], [ruim, a]):
            recusa("mover_desenhos", lista, (1., 0.))
            recusa("copiar_desenhos", lista, (1., 0.))
            recusa("apagar_desenhos", lista)
            recusa("trocar_linha", lista, "grossa")
        recusa("trocar_area", [b, ruim], "solo")
        recusa("mover_vertice", ruim, 0, (1., 1.))
    recusa("trocar_linha", [a, b], "grossa")
    recusa("trocar_area", [b, a], "solo")
    for t in ("solido", "sem", "zigue", None):
        recusa("trocar_linha", [a], t)
    for kw in ({"preenchimento": "fina"}, {"preenchimento": "sem"}, {"contorno": "solido"}, {"preenchimento": "solo", "contorno": "zigue"}):
        recusa("trocar_area", [b], **kw)
    for v in ((NAN, 0.), (0., INF), (1.,), (1., 2., 3.), ("x", 1.), None, (1e6, 0.)):  # o último passa do limite: 2 + 1e6
        recusa("mover_desenhos", [a], v)
        recusa("copiar_desenhos", [a], v)
        recusa("mover_vertice", a, 1, v if v != (1e6, 0.) else (1.1e6, 0.))
    for i in (-1, 3, 1.0, True, None, "0"):
        recusa("mover_vertice", a, i, (5., 5.))
    recusa("mover_vertice", b, 4, (5., 5.))  # o ponto de fecho não é vértice
    recusa("mover_vertice", a, 1, (0., 0.))  # repetido com o anterior
    recusa("mover_vertice", a, 1, (2., 1.))  # e com o seguinte
    recusa("mover_vertice", b, 2, (0., 0.))  # repetido com outro qualquer
    recusa("mover_vertice", b, 0, (2., 0.5))  # cruza
    tri = area(c, c.p1, ((0., 0.), (2., 0.), (1., 1.)))
    antes = c.m.foto()
    recusa("mover_vertice", tri, 2, (1., 0.))  # área zero
    assert andar(c.m, True).apagados == (tri,), "recusa não vira passo"


def test_ponto_estilo_e_pset_divididos(novo):  # noqa: F811
    c = montar(novo)
    f = c.f
    a, b = area(c, c.p1, QUAD, "solo", "media"), area(c, c.p1, QUAD, "solo", "media")
    with c.m.s.escrever() as e, c.m.h.transacao(e):  # arquivo "otimizado" por outro programa
        (da, pa, fa), (db, pb, fb) = forma(f, a), forma(f, b)
        pb.Points = pa.Points
        for x, y in ((pa, pb), (fa, fb)):
            sx, sy = (next(i for i in f.get_inverse(z) if i.is_a("IfcStyledItem")) for z in (x, y))
            sy.Styles = sx.Styles
        [ra], [rb] = da.IsDefinedBy, db.IsDefinedBy
        f.remove(rb)
        ra.RelatedObjects = (da, db)
    antes, vis = lidos(c, c.p1)[b], visual(c, b)
    for nome, x in (("mover_desenhos", ([a], (1., 1.))), ("mover_vertice", (a, 0, (-1., -1.))), ("trocar_area", ([a], "madeira", "grossa")),
                    ("trocar_area", ([a], None, "sem")), ("apagar_desenhos", ([a],))):
        foto = c.m.foto()
        faz(c, nome, *x)
        assert lidos(c, c.p1)[b] == antes and visual(c, b) == vis, f"{nome} em um mudou o outro"
        andar(c.m, True)
        iguais(foto, c.m.foto())


def estragar(c, gid, como):  # geometria que outro programa regravou, com o nosso pset ainda lá
    f = c.f
    d, pl, fa = forma(f, gid)
    rep = d.Representation.Representations[0]
    if como == "indexada":
        nova = f.createIfcIndexedPolyCurve(f.createIfcCartesianPointList2D([p.Coordinates for p in pl.Points]))
        if fa:
            fa.OuterBoundary = nova
        else:
            rep.Items = [nova]
    elif como == "conjunto":
        rep.Items = [f.createIfcGeometricCurveSet([pl])]
    elif como == "sem_item":
        rep.Items = ()
    else:
        d.Representation.Representations = ()


@pytest.mark.parametrize("cria", [linha, area])
@pytest.mark.parametrize("como", ["indexada", "conjunto", "sem_item", "sem_representacao"])
def test_ilegivel_nao_impede_ler_os_outros(novo, caplog, cria, como):  # noqa: F811
    c = montar(novo)
    a, ruim, b = linha(c, c.p1), cria(c, c.p1), area(c, c.p1)
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        estragar(c, ruim, como)
    antes = c.m.foto()
    with caplog.at_level("WARNING"):
        x = lidos(c, c.p1)
    assert list(x) == [a, b]
    igual(x[a].pontos, TRACO)
    assert any(ruim in r.getMessage() and r.name.startswith("openbim") for r in caplog.records), "sem aviso no registro"
    iguais(antes, c.m.foto())
    with pytest.raises(_d().DesenhoInvalido):
        faz(c, "mover_desenhos", [a, ruim], (1., 0.))
    iguais(antes, c.m.foto())
