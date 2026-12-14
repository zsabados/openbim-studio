# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C2a (R1..R10 + disco; spec F2-S06 §1, §2, §3, §4, §7 T5, §8 C2a).
API fixada em `openbim_app.estrutura`:
  Reconhecimento = namedtuple("Reconhecimento", "estado motivo")  # "editavel"|"travada", None|str
  reconhecer_editavel_pilar(arquivo, guid) -> Reconhecimento  (nunca altera o arquivo, nunca exceção crua)
  ler_pilar(arquivo, guid) -> GeoPilar  (chama reconhecer_editavel_pilar; se travada, EstruturaInvalida com motivo)
Escolhas mínimas fixadas onde a spec permite variação:
  (1) R3: guid inexistente/inválido (None, int) ou classe fora de IfcColumn/IfcColumnStandardCase ->
      Reconhecimento("travada", "classe"); ler_pilar -> EstruturaInvalida com "classe" na mensagem.
  (2) R15 x R14: nível cuja cadeia tem IfcGridPlacement -> "grade" (cadeia do pilar passa pela grade, como S04 C3d).
  (3) ObjectPlacement=None: aceita "travada" com qualquer motivo não vazio ("*").
  (4) IfcArbitraryClosedProfileDef em ler_pilar: validado pela equivalência geométrica com create_shape no mundo.
  (5) R11..R16 e valores completos de ler_pilar importado: test_f2_s06_c2a2_oraculo.py."""
import math

import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.util.element as UE
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _girar_cobertura, casa_ok, geop, valido

from openbim_app import vistas_ifc as V

ESQ, S4, W, D, H = [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")], "IFC4", 0.25, 0.40, 2.80
CT = (("IfcRelContainedInSpatialStructure", "RelatedElements"), ("IfcRelDefinesByType", "RelatedObjects"),
      ("IfcRelAssociatesMaterial", "RelatedObjects"))
raiz = lambda f, cls, **kw: f.create_entity(cls, GlobalId=ifcopenshell.guid.new(), **V._kw(f), **kw)  # noqa: E731
pt = lambda f, *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
poli = lambda f, k, pts: f.createIfcPolyline([pt(f, *(v * k for v in q)) for q in pts])  # noqa: E731
ret = lambda x0, x1, y0, y1: [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]  # noqa: E731
rep = lambda e, ident: next(r for r in e.Representation.Representations if r.RepresentationIdentifier == ident)  # noqa: E731
corpo = lambda e: rep(e, "Body").Items[0]  # noqa: E731
tipo_de = lambda f, e: next((r.RelatingType for r in f.by_type("IfcRelDefinesByType") if e in r.RelatedObjects), None)  # noqa: E731


def tira(f, e, cls, attr):
    for r in list(f.by_type(cls)):
        if e in getattr(r, attr):
            resto = tuple(o for o in getattr(r, attr) if o != e)
            setattr(r, attr, resto) if resto else f.remove(r)


def tira_rep(f, e, ident):
    velhas = [r for r in e.Representation.Representations if r.RepresentationIdentifier == ident]
    e.Representation.Representations = tuple(r for r in e.Representation.Representations if r.RepresentationIdentifier != ident)
    for r in velhas:
        if f.get_total_inverses(r) == 0:
            UE.remove_deep2(f, r)


def sem_material(f, e):
    tp, rm = tipo_de(f, e), []
    for alvo in (e, tp):
        if alvo is not None:
            rm.extend(r.RelatingMaterial for r in alvo.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
            tira(f, alvo, *CT[2])
    for obj in rm:
        if obj.is_a("IfcMaterialProfileSetUsage") and f.get_total_inverses(obj) == 0:
            f.remove(obj)
    for obj in rm:
        if obj.is_a("IfcMaterialProfileSet") and f.get_total_inverses(obj) == 0:
            [f.remove(mp) for mp in list(obj.MaterialProfiles)]
            f.remove(obj)


def clone_col(f, col, cls, com_tipo=True):
    c = raiz(f, cls, Name=col.Name, ObjectPlacement=col.ObjectPlacement, Representation=col.Representation)
    for cl, at in (*[x for x in CT if com_tipo or x[0] != "IfcRelDefinesByType"], ("IfcRelDefinesByProperties", "RelatedObjects")):
        for r in f.by_type(cl):
            if col in getattr(r, at):
                setattr(r, at, (*getattr(r, at), c))
    return c


def _r4_r7(m, col, k, qual):
    f, ex, bd = m.f, corpo(col), rep(col, "Body")
    seg = lambda: f.createIfcExtrudedAreaSolid(ex.SweptArea, f.createIfcAxis2Placement3D(pt(f, 0, 0, H * k)), ex.ExtrudedDirection, 0.2 * k)  # noqa: E731
    if qual == "partes":
        raiz(f, "IfcRelAggregates", RelatingObject=col, RelatedObjects=[raiz(f, "IfcBuildingElementPart", Name="parte")])
    elif qual in ("abertura", "projecao"):
        cls, rel, kw = ("IfcOpeningElement", "IfcRelVoidsElement", ("RelatingBuildingElement", "RelatedOpeningElement")) if qual == "abertura" else (
            "IfcProjectionElement", "IfcRelProjectsElement", ("RelatingElement", "RelatedFeatureElement"))
        feat = raiz(f, cls, Name=qual, ObjectPlacement=f.createIfcLocalPlacement(col.ObjectPlacement, f.createIfcAxis2Placement3D(pt(f, 0, 0, k))))
        raiz(f, rel, **{kw[0]: col, kw[1]: feat})
    elif qual == "mapeado":
        mp = f.createIfcRepresentationMap(f.createIfcAxis2Placement3D(pt(f, 0, 0, 0)), f.createIfcShapeRepresentation(bd.ContextOfItems, "Body", "SweptSolid", [ex]))
        bd.Items, bd.RepresentationType = [f.createIfcMappedItem(mp, f.createIfcCartesianTransformationOperator3D(None, None, pt(f, 0, 0, 0), None))], "MappedRepresentation"
    elif qual == "sem_rep":
        velha, col.Representation = col.Representation, None
        UE.remove_deep2(f, velha)
    elif qual == "sem_body":
        tira_rep(f, col, "Body")
    elif qual == "dois_body":
        col.Representation.Representations = (*col.Representation.Representations, f.createIfcShapeRepresentation(bd.ContextOfItems, "Body", "SweptSolid", [seg()]))
    elif qual == "dois_itens":
        bd.Items = [ex, seg()]
    elif qual == "Clipping":
        hs = f.createIfcHalfSpaceSolid(f.createIfcPlane(f.createIfcAxis2Placement3D(pt(f, 0, 0, 2 * k))), False)
        bd.Items, bd.RepresentationType = [f.createIfcBooleanClippingResult("DIFFERENCE", ex, hs)], "Clipping"
    elif qual in ("Brep", "SurfaceModel"):
        face = f.createIfcFace([f.createIfcFaceOuterBound(f.createIfcPolyLoop([pt(f, 0, 0, 0), pt(f, W * k, 0, 0), pt(f, W * k, D * k, 0)]), True)])
        it = f.createIfcFacetedBrep(f.createIfcClosedShell([face])) if qual == "Brep" else f.createIfcFaceBasedSurfaceModel([f.createIfcConnectedFaceSet([face])])
        bd.Items, bd.RepresentationType = [it], qual
    elif qual == "CSG":
        bd.Items, bd.RepresentationType = [f.createIfcBooleanResult("UNION", ex, seg())], "CSG"
    elif qual == "Tessellation":
        pl = f.createIfcCartesianPointList3D([[0., 0., 0.], [W * k, 0., 0.], [W * k, D * k, 0.]])
        bd.Items, bd.RepresentationType = [f.create_entity("IfcTriangulatedFaceSet", Coordinates=pl, CoordIndex=[[1, 2, 3]])], "Tessellation"
    elif qual == "rep_type_errado":
        bd.RepresentationType = "Brep"
    else:
        ex.Depth = 0.0 if qual == "depth_zero" else -H * k


def _r8(m, col, k, qual):
    f, ex = m.f, corpo(col)
    sem_material(f, col)
    p0 = f.createIfcAxis2Placement2D(pt(f, 0, 0))
    if qual == "ret_pos_desloc_girado":
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(
            pt(f, 0.10 * k, -0.05 * k), f.createIfcDirection((math.cos(0.4), math.sin(0.4)))), W * k, D * k)
    elif qual == "ret_sem_pos":
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, None, W * k, D * k)
    elif qual in ("circ_pos_desloc", "circ_sem_pos"):
        ex.SweptArea = f.createIfcCircleProfileDef("AREA", None, None if qual == "circ_sem_pos" else f.createIfcAxis2Placement2D(pt(f, 0.12 * k, 0.08 * k)), 0.15 * k)
    elif qual in ("arb_polyline", "arb_girado_desloc", "arb_5_verts", "arb_trapezio", "arb_degen"):
        ca, sa = math.cos(0.5), math.sin(0.5)
        pts = {"arb_polyline": ret(-W / 2, W / 2, -D / 2, D / 2),
               "arb_girado_desloc": [(0.15 + x * ca - y * sa, -0.10 + x * sa + y * ca) for x, y in ret(-W / 2, W / 2, -D / 2, D / 2)],
               "arb_5_verts": [(-0.1, -0.1), (0.1, -0.1), (0.15, 0.), (0.1, 0.1), (-0.1, 0.1), (-0.1, -0.1)],
               "arb_trapezio": [(-0.15, -0.2), (0.15, -0.2), (0.10, 0.2), (-0.15, 0.2), (-0.15, -0.2)],
               "arb_degen": [(0, 0), (0.2, 0), (0.2, 0), (0, 0), (0, 0)]}[qual]
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, poli(f, k, pts))
    elif qual in ("arb_idx_sem_seg", "arb_idx_lineindex", "arb_arco"):
        pl = f.createIfcCartesianPointList2D([[x * k, y * k] for x, y in ret(-W / 2, W / 2, -D / 2, D / 2)])
        seg = None if qual == "arb_idx_sem_seg" else ([f.createIfcLineIndex((1, 2, 3, 4, 5))] if qual == "arb_idx_lineindex" else [
            f.createIfcArcIndex((1, 2, 3)), f.createIfcLineIndex((3, 4, 5))])
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcIndexedPolyCurve(pl, seg, False))
    elif qual == "arb_furo":
        ex.SweptArea = f.createIfcArbitraryProfileDefWithVoids("AREA", None, poli(f, k, ret(-W / 2, W / 2, -D / 2, D / 2)), [poli(f, k, ret(-0.04, 0.04, -0.04, 0.04))])
    elif qual == "arb_circulo":
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcCircle(p0, 0.15 * k))
    elif qual in ("xdim_zero", "radius_neg"):
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, p0, 0.0, D * k) if qual == "xdim_zero" else f.createIfcCircleProfileDef("AREA", None, p0, -0.15 * k)
    else:
        spec = {"ret_hollow": ("IfcRectangleHollowProfileDef", dict(XDim=W * k, YDim=D * k, WallThickness=0.02 * k)),
                "ret_rounded": ("IfcRoundedRectangleProfileDef", dict(XDim=W * k, YDim=D * k, RoundingRadius=0.02 * k)),
                "circ_hollow": ("IfcCircleHollowProfileDef", dict(Radius=0.15 * k, WallThickness=0.02 * k)),
                "ishape": ("IfcIShapeProfileDef", dict(OverallWidth=0.2 * k, OverallDepth=0.3 * k, WebThickness=0.01 * k, FlangeThickness=0.02 * k))}[qual]
        ex.SweptArea = f.create_entity(spec[0], ProfileType="AREA", Position=p0, **spec[1])


def _r9_r10(m, col, k, qual):
    f, ex, d = m.f, corpo(col), m.f.createIfcDirection
    if qual in ("ext_5e-4", "obliqua_2e-3"):
        a = 5e-4 if qual == "ext_5e-4" else 2e-3
        ex.ExtrudedDirection = d((0.0, math.sin(a), math.cos(a)))
    elif qual == "ext_baixo":
        col.ObjectPlacement.RelativePlacement.Location = pt(f, *col.ObjectPlacement.RelativePlacement.Location.Coordinates[:2], (0.2 + H) * k)
        ex.ExtrudedDirection, rep(col, "Axis").Items = d((0.0, 0.0, -1.0)), [poli(f, k, [(0, 0, 0), (0, 0, -H)])]
    elif qual == "obliqua_comp":
        ex.Position = f.createIfcAxis2Placement3D(pt(f, 0, 0, 0), d((0.0, math.sin(0.05), math.cos(0.05))), d((1.0, 0.0, 0.0)))
        ex.ExtrudedDirection = d((0.0, -math.sin(0.05), math.cos(0.05)))
    elif qual == "ext_nula":
        ex.ExtrudedDirection = d((0.0, 0.0, 0.0))
    elif qual in ("pl_singular", "refdir_nula"):
        rp = col.ObjectPlacement.RelativePlacement
        setattr(rp, "Axis" if qual == "pl_singular" else "RefDirection", d(rp.RefDirection.DirectionRatios if qual == "pl_singular" else (0.0, 0.0, 0.0)))
    elif qual in ("solid_singular", "incl_solid_2e-3"):
        z = (0.0, 0.0, 1.0) if qual == "solid_singular" else (0.0, math.sin(2e-3), math.cos(2e-3))
        x = (0.0, 0.0, 1.0) if qual == "solid_singular" else (1.0, 0.0, 0.0)
        ex.Position = f.createIfcAxis2Placement3D(pt(f, 0, 0, 0), d(z), d(x))
    else:
        a = {"incl_5e-4": 5e-4, "incl_pl_2e-3": 2e-3, "incl_02rad": 0.2}[qual]
        rp = col.ObjectPlacement.RelativePlacement
        x = rp.RefDirection.DirectionRatios
        rp.Axis = d((-x[1] * math.sin(a), x[0] * math.sin(a), math.cos(a)))


c = lambda fn, *a: (lambda m, col, k: fn(m, col, k, *a))  # noqa: E731
CASOS = {
    "R1_retangular": (lambda m, col, k: None, None, "retangular", False),
    "R1_circular": (lambda m, col, k: None, None, "circular", False),
    "R2_standardcase_ret": (lambda m, col, k: clone_col(m.f, col, "IfcColumnStandardCase"), None, "retangular", S4),
    "R2_standardcase_circ_sem_tipo": (lambda m, col, k: clone_col(m.f, col, "IfcColumnStandardCase", False), None, "circular", S4),
    **{f"R{n}_{q}": (c(_r4_r7, q), mt, "retangular", False) for n, q, mt in (
        (4, "partes", "partes"), (5, "abertura", "abertura"), (5, "projecao", "abertura"), (6, "mapeado", "mapeado"))},
    **{f"R7_{q}": (c(_r4_r7, q), "corpo", "retangular", S4 if q == "Tessellation" else False)
       for q in ("sem_rep", "sem_body", "dois_body", "dois_itens", "Clipping", "Brep", "CSG", "SurfaceModel",
                 "Tessellation", "rep_type_errado", "depth_zero", "depth_neg")},
    **{f"R8_{q}": (c(_r8, q), None, "circular" if q.startswith("circ") else "retangular",
                   S4 if q in ("ret_sem_pos", "circ_sem_pos", "arb_idx_sem_seg", "arb_idx_lineindex") else False)
       for q in ("ret_pos_desloc_girado", "ret_sem_pos", "circ_pos_desloc", "circ_sem_pos",
                 "arb_polyline", "arb_girado_desloc", "arb_idx_sem_seg", "arb_idx_lineindex")},
    **{f"R8_{q}": (c(_r8, q), "perfil", "retangular", S4 if q == "arb_arco" else False)
       for q in ("ret_hollow", "ret_rounded", "circ_hollow", "ishape", "arb_furo", "arb_5_verts",
                 "arb_trapezio", "arb_arco", "arb_circulo", "arb_degen", "xdim_zero", "radius_neg")},
    "R9_ext_5e-4_passa": (c(_r9_r10, "ext_5e-4"), None, "retangular", False),
    "R9_ext_baixo": (c(_r9_r10, "ext_baixo"), None, "retangular", False),
    **{f"R9_{q}": (c(_r9_r10, q), "extrusao", "retangular", False)
       for q in ("obliqua_2e-3", "obliqua_comp", "ext_nula", "pl_singular", "refdir_nula", "solid_singular")},
    "R10_incl_5e-4_passa": (c(_r9_r10, "incl_5e-4"), None, "retangular", False),
    **{f"R10_{q}": (c(_r9_r10, q), "inclinado", "retangular", False) for q in ("incl_pl_2e-3", "incl_solid_2e-3", "incl_02rad")},
}
VALIDAR = {"R1_retangular", "R2_standardcase_ret", "R4_partes", "R5_projecao", "R6_mapeado", "R7_Clipping",
           "R7_sem_rep", "R8_arb_girado_desloc", "R8_ret_hollow", "R8_arb_furo", "R9_ext_baixo", "R10_incl_02rad"}


def params(casos):
    return [pytest.param(nm, e, u, id=f"{nm}-{e}") for nm in casos for e, u in ESQ if casos[nm][3] in (False, e, u)]


def montar(novo, caso, esquema, unidade, casos=CASOS):
    muda, motivo, forma, _ = casos[caso]
    k, f = (1000 if unidade == "MILLIMETRE" else 1), casa_ok(esquema, unidade)
    _girar_cobertura(f, k)
    m, E = novo(f, k), _es()
    g = geop(m, "Cobertura", forma=forma, altura=H, rotacao=0.7 if forma == "retangular" else 0.0)
    col = f.by_guid(E.criar_pilar(m.s, m.h, g, fabrica=("Pilar Base", "Concreto")))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        alvo = muda(m, col, k) or col
    return m, alvo, motivo


def confere(novo, caso, esquema, unidade, casos=CASOS, validar=VALIDAR):
    E = _es()
    m, alvo, motivo = montar(novo, caso, esquema, unidade, casos)
    if caso in validar:
        valido(m.f)
    antes = R.foto(m.f)
    r = E.reconhecer_editavel_pilar(m.f, alvo.GlobalId)
    assert isinstance(r, E.Reconhecimento) and r._fields == ("estado", "motivo")
    if motivo is None:
        assert r == ("editavel", None), r
        g = E.ler_pilar(m.f, alvo.GlobalId)
        assert isinstance(g, E.GeoPilar) and all(math.isfinite(v) for v in (*g.ponto, g.base, g.altura, g.rotacao)), g
    else:
        assert r.estado == "travada" and isinstance(r.motivo, str) and r.motivo and (motivo == "*" or r.motivo == motivo), r
        with pytest.raises(E.EstruturaInvalida) as exc:
            E.ler_pilar(m.f, alvo.GlobalId)
        assert r.motivo in str(exc.value), exc.value
    assert R.diferencas(antes, R.foto(m.f)) == [], "reconhecer e ler não podem alterar o arquivo"


@pytest.mark.parametrize("caso,esquema,unidade", params(CASOS))
def test_regra_pilar(novo, caso, esquema, unidade):
    confere(novo, caso, esquema, unidade, CASOS)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_r3_guid_ou_classe_invalida(novo, esquema, unidade):
    E = _es()
    m, col, _ = montar(novo, "R1_retangular", esquema, unidade)
    viga = m.f.by_guid(E.criar_viga(m.s, m.h, E.GeoViga(nivel(m.f, "Cobertura").GlobalId, (0., 0.), (3., 0.), 0., 0.2, 0.4, None),
                                    fabrica=("V20x40", "Concreto")))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="parede"):
        parede = raiz(m.f, "IfcWall", Name="W")
    antes = R.foto(m.f)
    for g in ("0" * 22, None, 5, viga.GlobalId, parede.GlobalId, nivel(m.f, "Cobertura").GlobalId, tipo_de(m.f, col).GlobalId):
        r = E.reconhecer_editavel_pilar(m.f, g)
        assert isinstance(r, E.Reconhecimento) and r == ("travada", "classe"), (g, r)
        with pytest.raises(E.EstruturaInvalida) as exc:
            E.ler_pilar(m.f, g)
        assert "classe" in str(exc.value)
    assert R.diferencas(antes, R.foto(m.f)) == []


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_importado_disco_tmp_path(novo, tmp_path, esquema, unidade):
    E = _es()
    m, col, _ = montar(novo, "R8_arb_polyline", esquema, unidade)
    arq = tmp_path / f"pilar_{esquema}_{unidade}.ifc"
    m.f.write(str(arq))
    f2 = ifcopenshell.open(str(arq))
    valido(f2)
    antes = R.foto(f2)
    assert E.reconhecer_editavel_pilar(f2, col.GlobalId) == ("editavel", None)
    g = E.ler_pilar(f2, col.GlobalId)
    assert g.forma == "retangular" and g.ponto == pytest.approx((1.0, 2.0), abs=1e-5) and g.altura == pytest.approx(H, abs=1e-5)
    assert R.diferencas(antes, R.foto(f2)) == []
