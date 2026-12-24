# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S11-C1 (Opus; só o autor do oráculo edita): criar e ler linha de detalhe e área no IFC (spec F2-S11 §3, §4 e §6 C1).
API `openbim_app.desenho2d` (sem Qt). Pontos (u, v) em METROS, no plano local do ObjectPlacement da vista (planta, forro e corte iguais). [P] = escolha do oráculo.
  `criar_linha(sessao, historico, vista, pontos, tipo) -> GlobalId`; rótulo do passo "Criar linha". [P]
  `criar_area(sessao, historico, vista, pontos, preenchimento, contorno) -> GlobalId`; rótulo "Criar área". [P]
  `ler_desenhos(arquivo, vista) -> [Desenho]`, na ordem de criação; só lê. `Desenho(guid, classe, pontos, tipo, contorno)`: classe "linha" ou "area";
     pontos = tupla de (u, v), ordem clicada, área SEM repetir o 1º; tipo = tipo da linha ou preenchimento; contorno None na linha. [P]
  LINHAS: fina, media, grossa, tracejada. PREENCHIMENTOS: solido, linhas_45, alvenaria, concreto, madeira, isolante, solo, mascara. Contorno: uma LINHA ou "sem". [P]
  `DesenhoInvalido(ValueError)`: geometria ou tipo recusado. Vista inexistente (ou GlobalId que não é vista): `vistas_ifc.VistaInexistente`.
  Repetido: na linha, ponto igual ao anterior (linha fechada ou que se cruza vale); na área, qualquer par, inclusive último = primeiro. [P]
IFC: 1 IfcAnnotation, ObjectType LINEWORK ou FILL_AREA (nomes do Bonsai, conferidos na fonte pública v0.8.0, module/drawing/data.py); 4X3: PredefinedType USERDEFINED.
  ObjectPlacement relativo ao da vista, sem giro nem deslocamento; IfcPolyline 2D na unidade do arquivo, sozinha ou como OuterBoundary (fechada) de IfcAnnotationFillArea.
  Pset `OBIM_Drawing2D`: `Type` e, na área, `Outline` (as chaves acima). [P] É ele que diz que o desenho é nosso; anotação sem ele não é lida.
  Chave desconhecida na leitura: linha "media"; preenchimento "sem"; contorno "media"; preenchimento desconhecido com contorno "sem": contorno "media" (não some). [P]
  Entra na relação que já existe do grupo DRAWING da vista e na do pavimento dela (se houver); nenhuma relação dessas é criada.
Não fixado (perguntas ao líder): vista importada sem grupo ou sem ObjectPlacement; espaçamento da hachura no IFC."""
import math
from types import SimpleNamespace

import pytest
import s05_conteudo_aux as R
import s06_t04_aux as A
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover, novo  # noqa: F401  (fixture)

LINHAS = ("fina", "media", "grossa", "tracejada")
HACHURAS = ("linhas_45", "alvenaria", "concreto", "madeira", "isolante", "solo")
QUAD = ((0., 0.), (1., 0.), (1., 1.), (0., 1.))
ELE = ((0., 0.), (3., 0.), (3., 1.), (1., 1.), (1., 2.5), (0., 2.5))
C30, S30 = math.cos(math.radians(30)), 0.5


def _d():
    import openbim_app.desenho2d as D
    return D


def girar(f, a, k, origem, eixo, ref):  # vista importada: placement com giro
    a.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint([float(x * k) for x in origem]), f.createIfcDirection(eixo), f.createIfcDirection(ref))


def montar(novo, esquema="IFC4", k=1000):  # noqa: F811
    """Térreo (z 0) com 2 plantas de MESMO nome, Cobertura (z 3) com planta reta e planta girada 90°, corte a 30° sem pavimento."""
    R.exigir()
    import ifcopenshell.guid
    import openbim_app.vistas_ifc as V
    f = A.novo_arquivo(esquema)
    next(u for u in f.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT").Prefix = "MILLI" if k == 1000 else None
    if k == 1:  # ângulo em graus; no de milímetros fica o padrão (radiano)
        A.api("unit.assign_unit", f, units=[A.api("unit.add_conversion_based_unit", f, name="degree")])
    kw = {"OwnerHistory": f.by_type("IfcOwnerHistory")[0]} if esquema == "IFC2X3" else {}
    niveis = []
    for nome, z in (("Térreo", 0.), ("Cobertura", 3. * k)):
        pl = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0., 0., z))))
        niveis.append(f.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name=nome, ObjectPlacement=pl,
                                      CompositionType="ELEMENT", Elevation=z, **kw))
    f.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=f.by_type("IfcProject")[0], RelatedObjects=niveis, **kw)
    p1, p2 = (V.criar_planta_do_pavimento(f, niveis[0], "Planta") for _ in range(2))
    cob, gir = (V.criar_planta_do_pavimento(f, niveis[1], n) for n in ("Cobertura", "Girada"))
    girar(f, f.by_guid(gir), k, (5, 3, 3), (0., 0., 1.), (0., 1., 0.))
    corte = V.criar_vista(f, "Corte", "CORTE", tamanho=(10. * k, 3. * k, 5. * k))
    girar(f, f.by_guid(corte), k, (1, 2, 0), (S30, -C30, 0.), (C30, S30, 0.))
    [rel] = f.by_guid(p1).HasAssignments  # outro grupo, que não é o da vista, também contém a 1ª planta, e vem antes do dela
    outro = f.create_entity("IfcGroup", GlobalId=ifcopenshell.guid.new(), Name="Planta", **kw)
    f.create_entity("IfcRelAssignsToGroup", GlobalId=ifcopenshell.guid.new(), RelatedObjects=rel.RelatedObjects, RelatingGroup=rel.RelatingGroup, **kw)
    rel.RelatingGroup = outro
    m = novo(f, k)
    return SimpleNamespace(m=m, f=f, k=k, niveis=niveis, p1=p1, p2=p2, cob=cob, gir=gir, corte=corte)


def linha(c, vista, pts=((0., 0.), (2., 0.), (2., 1.)), tipo="fina"):
    return _d().criar_linha(c.m.s, c.m.h, vista, pts, tipo)


def area(c, vista, pts=QUAD, preenchimento="solido", contorno="fina"):
    return _d().criar_area(c.m.s, c.m.h, vista, pts, preenchimento, contorno)


def erros(f):
    import ifcopenshell.validate
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log, express_rules=True)
    return [x for x in log.statements if x.get("level") != "info"]


def forma(f, gid):  # (anotação, polilinha, IfcAnnotationFillArea ou None), lida crua
    d = f.by_guid(gid)
    [rep] = d.Representation.Representations
    assert rep.RepresentationIdentifier == "Annotation" and rep.RepresentationType in ("Curve2D", "Annotation2D")
    fa = {e for i in rep.Items for e in f.traverse(i) if e.is_a("IfcAnnotationFillArea")}
    if fa:
        [fa] = fa
        assert not fa.InnerBoundaries and fa.OuterBoundary.is_a("IfcPolyline")
        return d, fa.OuterBoundary, fa
    [pl] = rep.Items
    assert pl.is_a("IfcPolyline")
    return d, pl, None


def estilos(f, gid):  # estilos ligados direto aos itens do desenho (a linha interna da hachura não entra)
    itens = {e for i in f.by_guid(gid).Representation.Representations[0].Items for e in f.traverse(i)}
    itens |= {i for e in itens for i in f.get_inverse(e) if i.is_a("IfcStyledItem")}
    achados = [s for i in itens if i.is_a("IfcStyledItem") for s in i.Styles]
    return [x for s in achados for x in (s.Styles if s.is_a("IfcPresentationStyleAssignment") else (s,))]


def curva(f, gid):
    [e] = {s for s in estilos(f, gid) if s.is_a("IfcCurveStyle")}
    assert e.CurveColour is not None
    return e


def mundo(f, gid, i, k):  # ponto i no mundo, em metros, sem passar pelo módulo
    import ifcopenshell.util.placement as U
    d, pl, _ = forma(f, gid)
    p = pl.Points[i].Coordinates
    assert len(p) == 2
    return tuple(float(x) / k for x in (U.get_local_placement(d.ObjectPlacement) @ (p[0], p[1], 0., 1.))[:3])


def igual(lido, pts):
    assert len(lido) == len(pts) and all(tuple(a) == pytest.approx(b, abs=1e-6) for a, b in zip(lido, pts)), lido


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_grava_todos_os_tipos_valida_e_reabre(novo, tmp_path, esquema, k):  # noqa: F811
    import ifcopenshell
    import ifcopenshell.util.element as UE
    import ifcopenshell.util.unit as UU
    c = montar(novo, esquema, k)
    f = c.f
    assert erros(f) == [], "a base do teste nasce limpa"
    donos = len(f.by_type("IfcOwnerHistory"))
    ls = {t: linha(c, c.cob, tipo=t) for t in LINHAS}
    hs = {t: area(c, c.cob, ELE, t, "media") for t in ("solido", *HACHURAS)}
    hs["mascara"] = area(c, c.cob, QUAD, "mascara", "sem")
    assert erros(f) == [] and len(f.by_type("IfcOwnerHistory")) == donos
    for t, g in (*ls.items(), *hs.items()):
        d, pl, fa = forma(f, g)
        assert d.is_a() == "IfcAnnotation" and d.ObjectType == ("LINEWORK" if t in ls else "FILL_AREA") and (fa is None) == (t in ls)
        assert not esquema.startswith("IFC4X3") or d.PredefinedType == "USERDEFINED"
        ps = {n: x for n, x in UE.get_psets(d)["OBIM_Drawing2D"].items() if n != "id"}
        assert ps == ({"Type": t} if t in ls else {"Type": t, "Outline": "sem" if t == "mascara" else "media"})
        if t in hs:
            ini, fim = pl.Points[0].Coordinates, pl.Points[-1].Coordinates
            assert ini == fim and len(pl.Points) == (5 if t == "mascara" else 7), "contorno fechado"
    assert [p.Coordinates for p in forma(f, hs["mascara"])[1].Points][2] == pytest.approx((k, k), abs=1e-6 * k), "1 m na unidade do arquivo"
    for t, mm in (("fina", .13), ("media", .25), ("grossa", .50), ("tracejada", .25)):  # papel, na unidade do arquivo
        e = curva(f, ls[t])
        assert e.CurveWidth.wrappedValue == pytest.approx(mm * k / 1000) and (e.CurveFont is not None) == (t == "tracejada")
    [traco] = [e for e in f.traverse(curva(f, ls["tracejada"])) if e.is_a("IfcCurveStyleFontPattern")]
    assert traco.VisibleSegmentLength > 0 and traco.VisibleSegmentLength == pytest.approx(2 * traco.InvisibleSegmentLength)  # 3 e 1,5
    assert curva(f, hs["solido"]).CurveWidth.wrappedValue == pytest.approx(.25 * k / 1000)
    assert not [s for s in estilos(f, hs["mascara"]) if s.is_a("IfcCurveStyle")], "sem contorno"
    cheios = {}
    for t, g in hs.items():
        [s] = {s for s in estilos(f, g) if s.is_a("IfcFillAreaStyle")}
        cheios[t] = s.FillStyles
    rgb = {t: next((x.Red, x.Green, x.Blue) for x in cheios[t] if x.is_a("IfcColourRgb")) for t in ("solido", "mascara")}
    assert rgb["mascara"] == (1., 1., 1.) and len(set(rgb["solido"])) == 1 and 0.2 <= rgb["solido"][0] <= 0.9, "cinza, nem preto nem branco"
    assert all(any(x.is_a("IfcFillAreaStyleHatching") for x in cheios[t]) for t in HACHURAS)
    ang = [x.HatchLineAngle * UU.calculate_unit_scale(f, "PLANEANGLEUNIT") for x in cheios["linhas_45"] if x.is_a("IfcFillAreaStyleHatching")]
    assert ang and [a % math.pi for a in ang] == pytest.approx([math.pi / 4]), "ângulo na unidade do arquivo"
    foto, lidos = R.foto(f), _d().ler_desenhos(f, c.cob)
    assert R.diferencas(foto, R.foto(f)) == [], "ler não escreve"
    assert [(x.guid, x.classe, x.tipo, x.contorno) for x in lidos] == [
        *((g, "linha", t, None) for t, g in ls.items()), *((g, "area", t, "sem" if t == "mascara" else "media") for t, g in hs.items())]
    igual(lidos[0].pontos, ((0., 0.), (2., 0.), (2., 1.)))
    igual(lidos[4].pontos, ELE)
    igual(lidos[-1].pontos, QUAD)
    f.write(str(tmp_path / "Casa.ifc"))
    assert _d().ler_desenhos(ifcopenshell.open(str(tmp_path / "Casa.ifc")), c.cob) == lidos


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
@pytest.mark.parametrize("esquema", A.ESQUEMAS)
@pytest.mark.parametrize("vista,ponto,esperado", [
    ("cob", (2., 1.), (2., 1., 3.)),  # nível elevado
    ("gir", (2., 1.), (4., 5., 3.)),  # 90°: u = +y, v = -x, a partir de (5, 3, 3)
    ("corte", (2., 1.5), (2.7320508, 3., 1.5))])  # 30°: u = (cos 30, sen 30, 0), v = z, a partir de (1, 2, 0)
def test_ponto_no_mundo(novo, esquema, k, vista, ponto, esperado):  # noqa: F811
    import numpy
    import ifcopenshell.util.placement as U
    c = montar(novo, esquema, k)
    v = getattr(c, vista)
    pts = ((0., 0.), ponto, (-1., 2.))
    for g in (linha(c, v, pts), area(c, v, pts)):
        assert mundo(c.f, g, 1, k) == pytest.approx(esperado, abs=1e-6)
        pl = c.f.by_guid(g).ObjectPlacement
        assert pl.PlacementRelTo == c.f.by_guid(v).ObjectPlacement
        assert numpy.allclose(U.get_axis2placement(pl.RelativePlacement), numpy.eye(4)), "sem giro nem deslocamento"
    for d in _d().ler_desenhos(c.f, v):
        igual(d.pontos, pts)


@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_so_na_vista_dona_resumo_e_relacoes(novo, esquema):  # noqa: F811
    import openbim_app.vistas_ifc as V
    c = montar(novo, esquema)
    f, D = c.f, _d()
    vistas = V.listar_vistas(f)
    conta = lambda: [len(f.by_type(x)) for x in ("IfcRelAssignsToGroup", "IfcRelContainedInSpatialStructure", "IfcGroup")]  # noqa: E731
    rels, feitos = conta(), []
    for v, faz in ((c.p1, area), (c.p2, linha), (c.p1, linha), (c.corte, area), (c.p1, area), (c.p2, area)):
        g = faz(c, v)
        r = c.m.h.ultimo_resumo
        assert r.criados == (g,) and r.apagados == () and not any(r[3:])
        assert not {*(n.GlobalId for n in c.niveis), *(x["gid"] for x in vistas), *(x for _, x in feitos)} & set(r.alterados), r.alterados
        feitos.append((v, g))
    assert conta() == rels, "amplia as relações da vista, não cria outra"
    assert V.listar_vistas(f) == vistas and [V.ler_vista(f, x["gid"]) for x in vistas] == vistas
    for v in (c.p1, c.p2, c.cob, c.gir, c.corte):
        assert [d.guid for d in D.ler_desenhos(f, v)] == [g for x, g in feitos if x == v]
    for v, g in feitos:
        d, a = f.by_guid(g), f.by_guid(v)
        assert [x.RelatingStructure for x in d.ContainedInStructure] == [x.RelatingStructure for x in a.ContainedInStructure]
        [gr] = [x.RelatingGroup for x in d.HasAssignments]
        assert gr.ObjectType == "DRAWING" and gr in [x.RelatingGroup for x in a.HasAssignments]
    assert len(f.by_guid(feitos[0][1]).ContainedInStructure) == 1 and not f.by_guid(feitos[3][1]).ContainedInStructure


@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_desfazer_e_refazer(novo, esquema):  # noqa: F811
    c = montar(novo, esquema)
    m, fotos, passos = c.m, [c.m.foto()], []
    for faz, rotulo in ((area, "Criar área"), (linha, "Criar linha"), (area, "Criar área")):
        passos.append(faz(c, c.p1))
        assert m.h.rotulo_desfazer == rotulo
        fotos.append(m.foto())
    for i in (2, 1, 0):
        assert mover(m, True).apagados == (passos[i],) and R.diferencas(fotos[i], m.foto()) == []
        assert [d.guid for d in _d().ler_desenhos(c.f, c.p1)] == passos[:i]
    assert not m.h.pode_desfazer, "um passo por desenho"
    for i in (1, 2, 3):
        assert mover(m, False).criados == (passos[i - 1],) and R.diferencas(fotos[i], m.foto()) == []
    assert [d.guid for d in _d().ler_desenhos(c.f, c.p1)] == passos


NAN, INF = math.nan, math.inf
RUINS = {
    "linha vazia": (linha, ()), "linha de 1 ponto": (linha, ((0., 0.),)), "área de 2 pontos": (area, ((0., 0.), (1., 0.))),
    "linha repetida": (linha, ((0., 0.), (1., 0.), (1., 0.), (2., 0.))), "área repetida": (area, ((0., 0.), (1., 0.), (1., 0.), (1., 1.))),
    "área que já vem fechada": (area, (*QUAD, QUAD[0])), "área que passa 2 vezes no ponto": (area, ((0., 0.), (2., 0.), (1., 1.), (2., 2.), (0., 2.), (1., 1.))),
    "contorno cruzado": (area, ((0., 0.), (2., 2.), (2., 0.), (0., 1.))), "contorno que volta sobre si": (area, ((0., 0.), (2., 0.), (1., 0.), (1., 1.))),
    "área zero": (area, ((0., 0.), (1., 1.), (3., 3.))),
    "linha nan": (linha, ((0., 0.), (NAN, 1.))), "linha inf": (linha, ((0., 0.), (1., -INF))), "área nan": (area, ((0., 0.), (1., 0.), (1., NAN))),
    "área inf": (area, ((0., 0.), (INF, 0.), (1., 1.))),
}


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
def test_recusa_sem_gravar(novo, k):  # noqa: F811
    from openbim_app.vistas_ifc import VistaInexistente
    c, D = montar(novo, "IFC4", k), _d()
    assert issubclass(D.DesenhoInvalido, ValueError)
    feito = linha(c, c.p1)
    antes = c.m.foto()

    def recusa(exc, fn, *a, **kw):
        with pytest.raises(exc):
            fn(*a, **kw)
        assert R.diferencas(antes, c.m.foto()) == [], (fn.__name__, a, kw)
    for faz, pts in RUINS.values():
        recusa(D.DesenhoInvalido, faz, c, c.p1, pts)
    recusa(D.DesenhoInvalido, linha, c, c.p1, tipo="sem")
    recusa(D.DesenhoInvalido, linha, c, c.p1, tipo="solido")
    recusa(D.DesenhoInvalido, area, c, c.p1, preenchimento="fina")
    recusa(D.DesenhoInvalido, area, c, c.p1, preenchimento="sem")
    recusa(D.DesenhoInvalido, area, c, c.p1, contorno="solido")
    for v in ("naoexiste", c.niveis[0].GlobalId, feito):  # inexistente, pavimento e o próprio desenho
        recusa(VistaInexistente, linha, c, v)
        recusa(VistaInexistente, area, c, v)
        recusa(VistaInexistente, D.ler_desenhos, c.f, v)
    assert mover(c.m, True).apagados == (feito,) and not c.m.h.pode_desfazer, "recusa não vira passo"


def test_aceita_formas_validas(novo):  # noqa: F811
    c = montar(novo)
    casos = [(area, ELE), (area, ELE[::-1]), (area, ((0., 0.), (1., 0.), (2., 0.), (2., 1.))),  # L nos dois sentidos; ponto no meio do lado
             (linha, ((0., 0.), (2., 2.), (2., 0.), (0., 1.))), (linha, (*QUAD, QUAD[0])),  # cruza a si mesma; fechada
             (linha, ((-1234.567, 0.001), (5000., 0.002)))]
    for faz, pts in casos:
        faz(c, c.p1, pts)
    for d, (_, pts) in zip(_d().ler_desenhos(c.f, c.p1), casos, strict=True):
        igual(d.pontos, pts)


def test_chave_desconhecida_e_anotacao_de_terceiros(novo):  # noqa: F811
    c = montar(novo)
    f, D = c.f, _d()
    g1, g2, g3, g4 = linha(c, c.p1), area(c, c.p1), area(c, c.p1, contorno="grossa"), area(c, c.p1, contorno="sem")

    def trocar(gid, nome, valor):
        [p] = [p for r in f.by_guid(gid).IsDefinedBy for p in r.RelatingPropertyDefinition.HasProperties if p.Name == nome]
        p.NominalValue = f.createIfcLabel(valor)
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        for g, nome in ((g1, "Type"), (g2, "Outline"), (g3, "Type"), (g4, "Type")):
            trocar(g, nome, "zigue-zague")
        ext = A.annotation(f, "Externa", "LINEWORK")  # de outro programa: no grupo da vista, sem o nosso pset
        [rel] = [r for r in f.by_guid(c.p1).HasAssignments if r.RelatingGroup.ObjectType == "DRAWING"]
        rel.RelatedObjects = (*rel.RelatedObjects, ext)
    antes = c.m.foto()
    assert [(d.guid, d.classe, d.tipo, d.contorno) for d in D.ler_desenhos(f, c.p1)] == [
        (g1, "linha", "media", None), (g2, "area", "solido", "media"), (g3, "area", "sem", "grossa"), (g4, "area", "sem", "media")]
    assert R.diferencas(antes, c.m.foto()) == [] and D.ler_desenhos(f, c.p2) == []
