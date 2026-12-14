# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C2a parte 2 (R11..R16 e ler_pilar de pilares importados; spec §1, §3, §4, §7 T5).
Reusa helpers e `confere` de test_f2_s06_c2a_oraculo. Confere valores de GeoPilar (todos float nativo Python,
estrutural bool, rotacao em [0, 2*pi)) e equivalência geométrica com create_shape no mundo."""
import math

import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _verts
from test_f2_s06_c2a_oraculo import (CASOS, CT, S4, D, H, W, c, confere, corpo, montar, params, poli, pt, raiz, rep,
                                     ret, sem_material, tipo_de, tira, tira_rep)


def _r11(m, col, k):  # rotação em planta composta (placement 0.7 + solid 0.3 + profile 0.25) e deslocamentos
    f, ex, d = m.f, corpo(col), m.f.createIfcDirection
    sem_material(f, col)
    tira_rep(f, col, "Axis")
    ex.Position = f.createIfcAxis2Placement3D(pt(f, 0.20 * k, -0.10 * k, 0.30 * k), d((0, 0, 1)), d((math.cos(0.3), math.sin(0.3), 0)))
    ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(
        pt(f, 0.05 * k, 0.04 * k), d((math.cos(0.25), math.sin(0.25)))), W * k, D * k)


def _r12(m, col, k, qual):
    f, ax = m.f, rep(col, "Axis")
    if qual == "sem_eixo":
        tira_rep(f, col, "Axis")
    elif qual == "04mm":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, H + 0.0004)])]
    elif qual == "5e-4_rad":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, H * math.sin(5e-4), H * math.cos(5e-4))])]
    elif qual in ("idx_sem_seg", "idx_line", "idx_3pts", "idx_arco"):
        pts = [(0, 0, 0), (0, 0, H)] if qual in ("idx_sem_seg", "idx_line") else [(0, 0, 0), (0, 0.02 if qual == "idx_arco" else 0, H / 2), (0, 0, H)]
        pl = f.createIfcCartesianPointList3D([[v * k for v in q] for q in pts])
        seg = None if qual in ("idx_sem_seg", "idx_3pts") else ([f.createIfcLineIndex((1, 2))] if qual == "idx_line" else [f.createIfcArcIndex((1, 2, 3))])
        ax.Items = [f.createIfcIndexedPolyCurve(pl, seg, False)]
    elif qual == "dois_eixos_rep":
        col.Representation.Representations = (*col.Representation.Representations, f.createIfcShapeRepresentation(
            ax.ContextOfItems, "Axis", "Curve3D", [poli(f, k, [(0, 0, 0), (0, 0, H)])]))
    elif qual == "dois_itens":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, H)]), poli(f, k, [(0, 0, 0), (0, 0, H)])]
    elif qual == "tres_pts":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, H / 2), (0, 0, H)])]
    elif qual == "curvo":
        circ = f.createIfcCircle(f.createIfcAxis2Placement3D(pt(f, 0, -5 * k, H / 2 * k), f.createIfcDirection((1, 0, 0)), f.createIfcDirection((0, 1, 0))),
                                 math.hypot(H / 2, 5.0) * k)
        ax.Items = [f.createIfcTrimmedCurve(circ, [pt(f, 0, 0, 0)], [pt(f, 0, 0, H * k)], True, "CARTESIAN")]
    elif qual == "nao_par_2e-3":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, H * math.sin(2e-3), H * math.cos(2e-3))])]
    elif qual == "06mm_maior":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, H + 0.0006)])]
    elif qual == "06mm_menor":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, H - 0.0006)])]


def _r13(m, col, k, qual):
    f, ex = m.f, corpo(col)
    p0 = f.createIfcAxis2Placement2D(pt(f, 0, 0))
    if qual == "sem_mat":
        sem_material(f, col)
    elif qual == "mat_simples":
        sem_material(f, col)
        raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[col], RelatingMaterial=f.by_type("IfcMaterial")[0])
    elif qual == "sem_tipo":
        tira(f, col, *CT[1])
    elif qual == "sem_pset":
        tira(f, col, "IfcRelDefinesByProperties", "RelatedObjects")
    elif qual == "tipo_04mm":
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, p0, (W + 0.0004) * k, D * k)
    elif qual == "tipo_ret_body_arb":
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, poli(f, k, ret(-W / 2, W / 2, -D / 2, D / 2)))
    elif qual == "mps_2":
        mps = next(r.RelatingMaterial for r in tipo_de(f, col).HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        mp0 = mps.MaterialProfiles[0]
        mps.MaterialProfiles = [mp0, f.createIfcMaterialProfile("Extra", None, mp0.Material, mp0.Profile, None, None)]
    elif qual == "mps_vazio":
        mps = next(r.RelatingMaterial for r in tipo_de(f, col).HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        mps.MaterialProfiles = []
    elif qual == "tipo_06mm":
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, p0, (W + 0.0006) * k, D * k)
    elif qual == "forma_dif":
        ex.SweptArea = f.createIfcCircleProfileDef("AREA", None, p0, 0.15 * k)
    elif qual == "tapering":
        mps = next(r.RelatingMaterial for r in tipo_de(f, col).HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        usg = next(r.RelatingMaterial for r in col.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        tira(f, col, *CT[2])
        if f.get_total_inverses(usg) == 0:
            f.remove(usg)
        raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[col],
             RelatingMaterial=f.createIfcMaterialProfileSetUsageTapering(mps, 5, None, mps, 5))
    elif qual == "usage_div_sem_tipo":
        tira(f, col, *CT[1])
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, p0, (W + 0.002) * k, D * k)


def _r14_r15(m, col, k, qual):
    import ifcopenshell.util.element as UE
    import ifcopenshell.util.placement as U
    f, d = m.f, m.f.createIfcDirection
    if qual == "pl_abs":
        M, velho = U.get_local_placement(col.ObjectPlacement), col.ObjectPlacement
        col.ObjectPlacement = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
            pt(f, *M[:3, 3]), d(tuple(float(v) for v in M[:3, 2])), d(tuple(float(v) for v in M[:3, 0]))))
        if f.get_total_inverses(velho) == 0:
            UE.remove_deep2(f, velho)
    elif qual == "pl_interm":
        velho = col.ObjectPlacement
        pai = f.createIfcLocalPlacement(velho.PlacementRelTo, f.createIfcAxis2Placement3D(pt(f, 0.5 * k, -0.5 * k, 0.1 * k)))
        rp = velho.RelativePlacement
        cc = rp.Location.Coordinates
        col.ObjectPlacement = f.createIfcLocalPlacement(pai, f.createIfcAxis2Placement3D(
            pt(f, cc[0] - 0.5 * k, cc[1] + 0.5 * k, cc[2] - 0.1 * k), rp.Axis, rp.RefDirection))
        if f.get_total_inverses(velho) == 0:
            UE.remove_deep2(f, velho)
    elif qual == "solto":
        tira(f, col, *CT[0])
    elif qual == "dois_niveis":
        raiz(f, "IfcRelContainedInSpatialStructure", RelatedElements=[col], RelatingStructure=nivel(f, "Térreo"))
    elif qual == "edificio":
        tira(f, col, *CT[0])
        raiz(f, "IfcRelContainedInSpatialStructure", RelatedElements=[col], RelatingStructure=f.by_type("IfcBuilding")[0])
    elif qual in ("nivel_sem_pos", "nivel_singular", "nivel_inclinado"):
        _r14_r15(m, col, k, "pl_abs")
        n = nivel(f, "Cobertura")
        if qual == "nivel_sem_pos":
            n.ObjectPlacement = None
        elif qual == "nivel_singular":
            n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(pt(f, 0, 0, 0), d((0, 0, 1)), d((0, 0, 1)))
        else:
            n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(pt(f, 0, 0, 0), d((0, 1, 0)), d((1, 0, 0)))
    elif qual in ("grade_direta", "grade_cadeia", "nivel_grade"):
        ax = [f.createIfcGridAxis(nm, poli(f, k, xy), True) for nm, xy in (("A", [(0, -9), (0, 9)]), ("1", [(-9, 0), (9, 0)]))]
        raiz(f, "IfcGrid", Name="G", ObjectPlacement=f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(pt(f, 0, 0, 0))),
             UAxes=[ax[0]], VAxes=[ax[1]])
        gp = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection(ax, [0.0, 0.0, 0.0]), None)
        if qual == "grade_direta":
            velho = col.ObjectPlacement
            col.ObjectPlacement = gp
            if f.get_total_inverses(velho) == 0:
                UE.remove_deep2(f, velho)
        elif qual == "grade_cadeia":
            col.ObjectPlacement.PlacementRelTo = f.createIfcLocalPlacement(gp, f.createIfcAxis2Placement3D(pt(f, 0, 0, 0)))
        else:
            nivel(f, "Cobertura").ObjectPlacement.PlacementRelTo = gp
    elif qual == "loc_2d":
        rp = col.ObjectPlacement.RelativePlacement
        rp.Location = pt(f, *rp.Location.Coordinates[:2])
    elif qual == "sem_placement":
        col.ObjectPlacement = None


def _r16(m, col, k, qual):
    f, ex = m.f, corpo(col)
    sem_material(f, col)
    p0 = f.createIfcAxis2Placement2D(pt(f, 0, 0))
    if qual in ("ret_005", "ret_500", "ret_004", "ret_505"):
        l, p = {"ret_005": (0.05, 0.05), "ret_500": (5.00, 5.00), "ret_004": (0.04, 0.40), "ret_505": (0.25, 5.05)}[qual]
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, p0, l * k, p * k)
    elif qual in ("circ_005", "circ_500", "circ_004", "circ_510"):
        dm = {"circ_005": 0.05, "circ_500": 5.00, "circ_004": 0.04, "circ_510": 5.10}[qual]
        ex.SweptArea = f.createIfcCircleProfileDef("AREA", None, p0, (dm / 2.0) * k)
    elif qual in ("alt_100", "alt_100_5", "alt_1e-7"):
        h = {"alt_100": 100.0, "alt_100_5": 100.5, "alt_1e-7": 1e-7}[qual]
        ex.Depth = h * k
        rep(col, "Axis").Items = [poli(f, k, [(0, 0, 0), (0, 0, h)])]
    else:
        b = {"base_neg1000": -1000.0, "base_pos1000": 1000.0, "base_1001": 1001.0, "base_neg1001": -1001.0}[qual]
        cc = col.ObjectPlacement.RelativePlacement.Location.Coordinates
        col.ObjectPlacement.RelativePlacement.Location = pt(f, cc[0], cc[1], b * k)


CASOS_B = {
    "R11_pilar_rotacao_planta_livre": (_r11, None, "retangular", False),
    **{f"R12_{q}": (c(_r12, q), None, "retangular", S4 if q.startswith("idx_") else False)
       for q in ("sem_eixo", "04mm", "5e-4_rad", "idx_sem_seg", "idx_line")},
    **{f"R12_{q}": (c(_r12, q), "eixo", "retangular", S4 if q.startswith("idx_") else False)
       for q in ("dois_eixos_rep", "dois_itens", "tres_pts", "curvo", "idx_3pts", "idx_arco", "nao_par_2e-3", "06mm_maior", "06mm_menor")},
    **{f"R13_{q}": (c(_r13, q), None, "retangular", S4 if q.startswith("tipo_") else False)
       for q in ("sem_mat", "mat_simples", "sem_tipo", "sem_pset", "tipo_04mm", "tipo_ret_body_arb")},
    **{f"R13_{q}": (c(_r13, q), "material", "retangular", S4)
       for q in ("mps_2", "mps_vazio", "tipo_06mm", "forma_dif", "tapering", "usage_div_sem_tipo")},
    "R14_pl_absoluto": (c(_r14_r15, "pl_abs"), None, "retangular", False),
    "R14_pl_intermediario": (c(_r14_r15, "pl_interm"), None, "retangular", False),
    **{f"R14_{q}": (c(_r14_r15, q), "sem_nivel", "retangular", False)
       for q in ("solto", "dois_niveis", "edificio", "nivel_sem_pos", "nivel_singular", "nivel_inclinado")},
    **{f"R15_{q}": (c(_r14_r15, q), "grade", "retangular", False)
       for q in ("grade_direta", "grade_cadeia", "nivel_grade", "loc_2d")},
    "estranha_sem_placement": (c(_r14_r15, "sem_placement"), "*", "retangular", False),
    **{f"R16_{q}": (c(_r16, q), None, "circular" if q.startswith("circ") else "retangular", False)
       for q in ("ret_005", "ret_500", "circ_005", "circ_500", "alt_100", "base_neg1000", "base_pos1000")},
    **{f"R16_{q}": (c(_r16, q), "dimensao", "circular" if q.startswith("circ") else "retangular", "METRE" if q == "alt_1e-7" else False)
       for q in ("ret_004", "ret_505", "circ_004", "circ_510", "alt_100_5", "alt_1e-7", "base_1001", "base_neg1001")},
}
VALIDAR_B = {"R11_pilar_rotacao_planta_livre", "R12_sem_eixo", "R12_idx_line", "R12_curvo", "R13_sem_mat",
             "R13_mat_simples", "R13_mps_2", "R13_tapering", "R14_pl_absoluto", "R14_solto", "R15_grade_direta", "R16_ret_005"}
TODOS = {**CASOS, **CASOS_B}
LER_CASOS = {
    "R1_retangular": ("retangular", 0.2, 0.7, True, True),
    "R1_circular": ("circular", 0.2, 0.0, True, True),
    "R2_standardcase_ret": ("retangular", 0.2, 0.7, True, True),
    "R2_standardcase_circ_sem_tipo": ("circular", 0.2, 0.0, False, True),
    "R8_ret_pos_desloc_girado": ("retangular", 0.2, 1.1, True, True),
    "R8_circ_pos_desloc": ("circular", 0.2, 0.0, True, True),
    "R8_arb_polyline": ("retangular", 0.2, None, True, True),
    "R8_arb_girado_desloc": ("retangular", 0.2, None, True, True),
    "R8_arb_idx_lineindex": ("retangular", 0.2, None, True, True),
    "R9_ext_baixo": ("retangular", 0.2, 0.7, True, True),
    "R11_pilar_rotacao_planta_livre": ("retangular", 0.5, 1.25, True, True),
    "R12_sem_eixo": ("retangular", 0.2, 0.7, True, True),
    "R13_sem_tipo": ("retangular", 0.2, 0.7, False, True),
    "R13_sem_pset": ("retangular", 0.2, 0.7, True, False),
    "R14_pl_absoluto": ("retangular", 0.2, 0.7, True, True),
    "R14_pl_intermediario": ("retangular", 0.2, 0.7, True, True),
}


@pytest.mark.parametrize("caso,esquema,unidade", params(CASOS_B))
def test_regra_pilar_parte2(novo, caso, esquema, unidade):
    confere(novo, caso, esquema, unidade, CASOS_B, VALIDAR_B)


@pytest.mark.parametrize("caso,esquema,unidade", params({q: TODOS[q] for q in LER_CASOS}))
def test_ler_pilar_importado(novo, caso, esquema, unidade):
    E = _es()
    m, alvo, _ = montar(novo, caso, esquema, unidade, TODOS)
    forma, base_esp, rot_esp, tem_tipo, estr_esp = LER_CASOS[caso]
    assert E.reconhecer_editavel_pilar(m.f, alvo.GlobalId) == ("editavel", None)
    g = E.ler_pilar(m.f, alvo.GlobalId)
    nums = (*g.ponto, g.base, g.altura, g.rotacao) + ((g.largura, g.profundidade) if forma == "retangular" else (g.diametro,))
    assert all(type(v) is float and math.isfinite(v) for v in nums), [type(v).__name__ for v in nums]
    assert type(g.estrutural) is bool and g.estrutural is estr_esp and 0.0 <= g.rotacao < 2.0 * math.pi
    assert (g.nivel, g.forma) == (nivel(m.f, "Cobertura").GlobalId, forma)
    assert g.tipo == (tipo_de(m.f, alvo).GlobalId if tem_tipo else None)
    assert (g.base, g.altura) == pytest.approx((base_esp, H), abs=1e-5)
    if rot_esp is not None:
        assert g.rotacao == pytest.approx(rot_esp, abs=1e-5)
    if forma == "retangular":
        assert g.diametro is None and sorted((g.largura, g.profundidade)) == pytest.approx([W, D], abs=1e-5)
        hx, hy = g.largura / 2.0, g.profundidade / 2.0
    else:
        assert g.largura is None and g.profundidade is None and g.diametro == pytest.approx(0.30, abs=1e-5)
        hx = hy = g.diametro / 2.0
    ca, sa = math.cos(g.rotacao), math.sin(g.rotacao)
    loc = (_verts(alvo) - (g.ponto[0], g.ponto[1], 3.0 + g.base)) @ numpy.array([[ca, sa, 0], [-sa, ca, 0], [0, 0, 1]]).T
    assert (loc[:, 0].min(), loc[:, 0].max()) == pytest.approx((-hx, hx), abs=2e-3)
    assert (loc[:, 1].min(), loc[:, 1].max()) == pytest.approx((-hy, hy), abs=2e-3)
    assert (loc[:, 2].min(), loc[:, 2].max()) == pytest.approx((0.0, g.altura), abs=1e-4)
