# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C3a (Opus; só o Opus edita): reconhecer parede editável R1-R17 (spec F2-S04 §3.2; ficha 2026-12-13 §2).
Hoje cada caso falha com AttributeError (`reconhecer_editavel` e `Reconhecimento` não existem).
API fixada (nome da spec §3.2, não "reconhecer"):
  Reconhecimento = namedtuple("Reconhecimento", "estado motivo")  em `openbim_app.paredes`.
  reconhecer_editavel(arquivo, guid) -> Reconhecimento  estado "editavel" (motivo None) ou "travada" (motivo, código exato):
      partes corpo perfil camadas material abertura inclinada orientacao eixo linha sem_nivel grade.
      R7 fixado aqui: 2+ camadas iguais às do tipo = editável (S04b); sem tipo ou diferentes do tipo = "camadas"; usage fora de AXIS2, camada (no usage OU no tipo) ≠ largura do perfil
      (> 0,5 mm), IfcMaterialLayerSet ou IfcMaterialList direto na parede, ou 2 materiais = "material".
      guid inexistente ou que não é parede (IfcWall e subtipos, IfcCurtainWall): ParedeInvalida. IfcCurtainWall e
      IfcWallElementedCase: travada/partes. Não muda o arquivo. Tolerâncias: 0,5 mm (na unidade do arquivo) e 1e-3 rad.
  ler(arquivo, guid) -> Geo  SE E SÓ SE editavel; travada: ParedeInvalida com o código do motivo na mensagem (nunca
      IndexError/StopIteration/KeyError/AttributeError/ValueError); Geo sempre finito. Valores do `ler`: c3b.
  Forma estranha em parede nossa (pedido do líder, 13/12: RefDirection nula, sem posição, z local = y do mundo, posição
  singular, extrusão para baixo, Location 2D, offset fora das linhas): reconhecer dá travada (qualquer motivo) OU
  ParedeInvalida; ler dá ParedeInvalida. Divisão: c3a = R1, R3, R4, R6-R8, R13, R14, estranhas; c3b = o resto e `ler`.
Montagem: cada caso parte de uma parede do C1 (`criar`, nível Cobertura z=3 m, p1 (1,2), p2 (4,6), L 5 m, t 0,15 m) e
muda UMA coisa, para que só uma regra falhe. Casos "*": só exige travada (usage incoerente com o corpo; ficha §1)."""
import math

import ifcopenshell.guid
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, criar, rep, usage

from openbim_app import vistas_ifc as V

L, T, A = 5.0, 0.15, -0.075  # comprimento, espessura, y da face de baixo (linha eixo)
ESQ = [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")]
CT = (("IfcRelContainedInSpatialStructure", "RelatedElements"), ("IfcRelDefinesByType", "RelatedObjects"),
      ("IfcRelAssociatesMaterial", "RelatedObjects"))


def raiz(f, cls, **kw):
    return f.create_entity(cls, GlobalId=ifcopenshell.guid.new(), **V._kw(f), **kw)


def pt(f, *c):
    return f.createIfcCartesianPoint([float(v) for v in c])


def poli(f, k, xy):
    return f.createIfcPolyline([pt(f, x * k, y * k) for x, y in xy])


def ret(x0, x1, y0, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def corpo(w):
    return rep(w, "Body").Items[0]


def perfil(xy):  # caso: troca a curva do perfil por esta polilinha (m, sistema da parede)
    return lambda m, w, k: setattr(corpo(w).SweptArea, "OuterCurve", poli(m.f, k, xy))


def troca(w, item, tipo):  # caso R4: outro item no Body
    b = rep(w, "Body")
    b.Items, b.RepresentationType = [item], tipo


def tira(f, w, cls, attr):  # tira w das relações cls; relação que fica vazia sai
    for r in list(f.by_type(cls)):
        if w in getattr(r, attr):
            resto = tuple(o for o in getattr(r, attr) if o != w)
            setattr(r, attr, resto) if resto else f.remove(r)


def tira_eixo(w):
    w.Representation.Representations = tuple(r for r in w.Representation.Representations if r.RepresentationIdentifier != "Axis")


def tipo_de(f, w):
    return next(r.RelatingType for r in f.by_type("IfcRelDefinesByType") if w in r.RelatedObjects)


def sem_material(f, w):  # nem usage na parede, nem material no tipo (tipo de 0 camada, §2.2)
    tira(f, tipo_de(f, w), *CT[2])
    tira(f, w, *CT[2])


def clone(f, w, cls, com_tipo=True):  # outra classe com a mesma posição, forma, nível, tipo e material
    c = raiz(f, cls, Name=w.Name, ObjectPlacement=w.ObjectPlacement, Representation=w.Representation)
    for cl, at in [x for x in CT if com_tipo or x[0] != "IfcRelDefinesByType"]:
        for r in f.by_type(cl):
            if w in getattr(r, at):
                setattr(r, at, (*getattr(r, at), c))
    return c


def segundo(m, w, k):  # outro sólido em cima do primeiro
    ex = corpo(w)
    return m.f.createIfcExtrudedAreaSolid(ex.SweptArea, m.f.createIfcAxis2Placement3D(pt(m.f, 0, 0, 2.8 * k)), ex.ExtrudedDirection, 0.2 * k)


def _r4(m, w, k, qual):
    f, ex = m.f, corpo(w)
    if qual == "Clipping":
        hs = f.createIfcHalfSpaceSolid(f.createIfcPlane(f.createIfcAxis2Placement3D(pt(f, 0, 0, 2 * k))), False)
        return troca(w, f.createIfcBooleanClippingResult("DIFFERENCE", ex, hs), qual)
    if qual == "Brep":
        lp = f.createIfcPolyLoop([pt(f, 0, 0, 0), pt(f, L * k, 0, 0), pt(f, L * k, 0, 2.8 * k)])
        return troca(w, f.createIfcFacetedBrep(f.createIfcClosedShell([f.createIfcFace([f.createIfcFaceOuterBound(lp, True)])])), qual)
    if qual == "Tessellation":
        pl = f.createIfcCartesianPointList3D([[0.0, 0.0, 0.0], [L * k, 0.0, 0.0], [L * k, 0.0, 2.8 * k]])
        return troca(w, f.create_entity("IfcTriangulatedFaceSet", Coordinates=pl, CoordIndex=[[1, 2, 3]]), qual)
    if qual == "MappedRepresentation":
        mp = f.createIfcRepresentationMap(f.createIfcAxis2Placement3D(pt(f, 0, 0, 0)), f.createIfcShapeRepresentation(
            rep(w, "Body").ContextOfItems, "Body", "SweptSolid", [ex]))
        return troca(w, f.createIfcMappedItem(mp, f.createIfcCartesianTransformationOperator3D(None, None, pt(f, 0, 0, 0), None)), qual)
    if qual == "CSG":
        return troca(w, f.createIfcBooleanResult("UNION", ex, segundo(m, w, k)), qual)
    if qual == "2 sólidos":
        rep(w, "Body").Items = [ex, segundo(m, w, k)]
    else:  # 2 Body
        w.Representation.Representations = (*w.Representation.Representations, f.createIfcShapeRepresentation(
            rep(w, "Body").ContextOfItems, "Body", "SweptSolid", [segundo(m, w, k)]))


def _r6(m, w, k, qual):
    f, sa = m.f, corpo(w).SweptArea
    if qual == "furo":
        corpo(w).SweptArea = f.createIfcArbitraryProfileDefWithVoids("AREA", None, sa.OuterCurve, [poli(f, k, ret(1, 2, -0.02, 0.02))])
    elif qual == "circulo":
        corpo(w).SweptArea = f.createIfcCircleProfileDef("AREA", None, f.createIfcAxis2Placement2D(pt(f, 0, 0)), 1.0 * k)
    else:  # arco: os pontos são os do retângulo, mas um segmento é arco
        pl = f.createIfcCartesianPointList2D([[x * k, y * k] for x, y in ret(0, L, A, -A)])
        sa.OuterCurve = f.createIfcIndexedPolyCurve(pl, [f.createIfcArcIndex((1, 2, 3)), f.createIfcLineIndex((3, 4, 5))], False)


def _r7(n, esp, direcao="AXIS2", sem_tipo=False):
    def fn(m, w, k):
        u = usage(w)
        u.LayerSetDirection = direcao
        mat = u.ForLayerSet.MaterialLayers[0].Material
        if sem_tipo:
            tira(m.f, w, *CT[1])
        u.ForLayerSet.MaterialLayers = [m.f.createIfcMaterialLayer(mat, esp / n * k) for _ in range(n)]
    return fn


def _mat(m, w, k, qual):  # material que não é nenhum, IfcMaterial nem usage; ou camada só no tipo
    f, ls = m.f, usage(w).ForLayerSet
    if qual != "duas":
        tira(f, w, *CT[2])
    if qual == "tipo_1mm_maior":
        ls.MaterialLayers[0].LayerThickness = (T + 0.001) * k
    elif qual != "tipo_igual":
        rm = {"layerset": ls, "lista": f.createIfcMaterialList([ls.MaterialLayers[0].Material])}.get(qual, f.by_type("IfcMaterial")[0])
        raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[w], RelatingMaterial=rm)


def _r13_r14(m, w, k, qual):
    f = m.f
    if qual in ("solta", "edificio"):
        tira(f, w, *CT[0])
        if qual == "edificio":
            raiz(f, "IfcRelContainedInSpatialStructure", RelatedElements=[w], RelatingStructure=f.by_type("IfcBuilding")[0])
        return
    ax = [f.createIfcGridAxis(n, poli(f, k, xy), True) for n, xy in (("A", [(0, -9), (0, 9)]), ("1", [(-9, 0), (9, 0)]))]
    g = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection(ax, [0.0, 0.0, 0.0]), None)
    if qual == "grade":
        w.ObjectPlacement = g
    else:  # grade dois degraus acima
        w.ObjectPlacement.PlacementRelTo = f.createIfcLocalPlacement(g, f.createIfcAxis2Placement3D(pt(f, 0, 0, 0)))


def _outros(m, w, k, qual):
    f = m.f
    if qual == "partes":
        raiz(f, "IfcRelAggregates", RelatingObject=w, RelatedObjects=[raiz(f, "IfcBuildingElementPart", Name="parte")])
    else:
        op = raiz(f, "IfcOpeningElement", Name="vão", ObjectPlacement=f.createIfcLocalPlacement(
            w.ObjectPlacement, f.createIfcAxis2Placement3D(pt(f, 1 * k, 0, 0))))
        raiz(f, "IfcRelVoidsElement", RelatingBuildingElement=w, RelatedOpeningElement=op)


def _estranha(m, w, k, qual):  # pedido do líder (13/12): forma estranha em parede nossa
    f, rp = m.f, w.ObjectPlacement.RelativePlacement
    d = f.createIfcDirection
    if qual == "refdir_nula":
        rp.RefDirection = d((0.0, 0.0, 0.0))
    elif qual == "sem_posicao":
        w.ObjectPlacement = None
    elif qual == "z_local_y_mundo":
        rp.Axis, rp.RefDirection = d((0.0, 1.0, 0.0)), d((1.0, 0.0, 0.0))
    elif qual == "singular":
        rp.Axis = d(rp.RefDirection.DirectionRatios)
    elif qual == "extrusao_para_baixo":
        corpo(w).ExtrudedDirection = d((0.0, 0.0, -1.0))
    elif qual == "location_2d":
        rp.Location = pt(f, *rp.Location.Coordinates[:2])
    elif qual == "offset_-52,5mm":
        usage(w).OffsetFromReferenceLine = -0.0525 * k
    else:  # offset -0,07 m num IFC2X3 de fora (corpo continua -0,075)
        usage(w).OffsetFromReferenceLine = -0.07 * k


def c(fn, *a):
    return lambda m, w, k: fn(m, w, k, *a)


S4, LN = "IFC4", ("eixo", "direita", "esquerda")  # S4: caso só no IFC4 (entidade ou forma que o 2X3 não tem)
# nome: (muda(m, w, k) -> alvo ou None, motivo, linha da parede base, só_ifc4). motivo: None = editavel; "*" = travada com
# qualquer motivo; "?" = travada com qualquer motivo OU ParedeInvalida no reconhecer (forma estranha)
CASOS = {
    **{f"R1_{ln}": (lambda m, w, k: None, None, ln, False) for ln in LN},
    "R3_cortina": (lambda m, w, k: clone(m.f, w, "IfcCurtainWall", com_tipo=False), "partes", "eixo", False),
    "R3_elementada": (lambda m, w, k: clone(m.f, w, "IfcWallElementedCase"), "partes", "eixo", S4),
    "R3_partes": (c(_outros, "partes"), "partes", "eixo", False),
    **{f"R4_{q}": (c(_r4, q), "corpo", "eixo", S4 if q == "Tessellation" else False)
       for q in ("Clipping", "CSG", "Brep", "Tessellation", "MappedRepresentation", "2 sólidos", "2 Body")},
    "R6_vertice_colinear_no_fecho": (perfil([*ret(0, L, A, -A)[:4], (0, 0), (0, A)]), "perfil", "eixo", False),
    "R6_L": (perfil([(0, A), (L, A), (L, -A), (1, -A), (1, 1), (0, 1), (0, A)]), "perfil", "eixo", False),
    "R6_recorte": (perfil([(0, A), (2, A), (2, -0.02), (3, -0.02), (3, A), *ret(0, L, A, -A)[1:]]), "perfil", "eixo", False),
    "R6_trapezio": (perfil([(0, A), (L, A), (L - 0.1, -A), (0, -A), (0, A)]), "perfil", "eixo", False),
    "R6_com_furo": (c(_r6, "furo"), "perfil", "eixo", False),
    "R6_circulo": (c(_r6, "circulo"), "perfil", "eixo", False),
    "R6_arco": (c(_r6, "arco"), "perfil", "eixo", S4),
    "R7_duas_camadas": (_r7(2, T), None, "eixo", False),
    "R7_duas_camadas_sem_tipo": (_r7(2, T, sem_tipo=True), "camadas", "eixo", False),
    "R7_axis3": (_r7(1, T, "AXIS3"), "material", "eixo", False),
    "R7_camada_1mm_maior": (_r7(1, T + 0.001), "material", "eixo", False),
    "R7_sem_usage_tipo_1mm_maior": (c(_mat, "tipo_1mm_maior"), "material", "eixo", False),
    "R7_sem_usage_tipo_igual_passa": (c(_mat, "tipo_igual"), None, "eixo", False),
    **{f"R7_{q}_na_parede": (c(_mat, q), "material", "eixo", False) for q in ("layerset", "lista", "duas")},
    "R8_abertura": (c(_outros, "abertura"), "abertura", "eixo", False),
    "R13_solta": (c(_r13_r14, "solta"), "sem_nivel", "eixo", False),
    "R13_no_edificio": (c(_r13_r14, "edificio"), "sem_nivel", "eixo", False),
    "R14_grade_direta": (c(_r13_r14, "grade"), "grade", "eixo", False),
    "R14_grade_na_cadeia": (c(_r13_r14, "cadeia"), "grade", "eixo", False),
    **{f"estranha_{q}": (c(_estranha, q), "?", "eixo", False) for q in (
        "refdir_nula", "sem_posicao", "z_local_y_mundo", "singular", "extrusao_para_baixo", "location_2d", "offset_-52,5mm")},
    "estranha_offset_-0,07m": (c(_estranha, "2x3"), "?", "eixo", "IFC2X3"),
}


def params(casos):
    return [pytest.param(c, e, u, id=f"{c}-{e}") for c in casos for e, u in ESQ if casos[c][3] in (False, e)]


def montar(novo, caso, esquema, unidade, casos=CASOS):
    muda, motivo, linha, _ = casos[caso]
    k = 1000 if unidade == "MILLIMETRE" else 1
    m = novo(casa(esquema, unidade), k)
    w = criar(m, nome="Cobertura", linha=linha)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):  # a sessão só aceita edição em transação
        alvo = muda(m, w, k) or w
    return m, alvo, motivo


def confere(novo, caso, esquema, unidade, casos):
    P = _pa()
    m, alvo, motivo = montar(novo, caso, esquema, unidade, casos)
    antes = R.foto(m.f)
    try:
        r = P.reconhecer_editavel(m.f, alvo.GlobalId)
    except P.ParedeInvalida:
        assert motivo == "?", "só forma estranha pode recusar no reconhecer"
        r = None
    if r is not None:
        assert isinstance(r, P.Reconhecimento) and r._fields == ("estado", "motivo")
    if motivo is None:
        assert r == ("editavel", None), r
        g = P.ler(m.f, alvo.GlobalId)
        assert isinstance(g, P.Geo) and all(math.isfinite(v) for v in (*g.p1, *g.p2, g.base, g.altura, g.espessura)), g
    else:
        assert r is None or (r.estado == "travada" and isinstance(r.motivo, str) and r.motivo), r
        assert motivo in "*?" or r.motivo == motivo, r
        with pytest.raises(P.ParedeInvalida) as e:
            P.ler(m.f, alvo.GlobalId)
        assert r is None or r.motivo in str(e.value), "ler recusa com o motivo (§3.1)"
    assert R.diferencas(antes, R.foto(m.f)) == [], "reconhecer e ler não mudam o arquivo"


@pytest.mark.parametrize("caso,esquema,unidade", params(CASOS))
def test_regra(novo, caso, esquema, unidade):
    confere(novo, caso, esquema, unidade, CASOS)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_nao_parede(novo, esquema, unidade):
    P = _pa()
    m, w, _ = montar(novo, "R1_eixo", esquema, unidade)
    for g in ("0" * 22, nivel(m.f, "Cobertura").GlobalId, m.f.by_type("IfcWallType")[0].GlobalId, None, 5):
        for fn in (P.reconhecer_editavel, P.ler):
            with pytest.raises(P.ParedeInvalida):
                fn(m.f, g)
