# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C2b parte 2 (R12..R16, ler_viga importado, 60 casos geométricos aleatórios e 4 pares).
Reusa helpers de c2b/c2a/c2a2. Confere valores de GeoViga (float nativo Python, finitos), equivalência
geométrica com create_shape no mundo e todos os 4 pares esquema/unidade."""
import math
import random

import ifcopenshell
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import ESQ as ESQ4, _es, _girar_cobertura, _verts, casa_ok
from test_f2_s06_c2a2_oraculo import _r14_r15 as _r14_c2a
from test_f2_s06_c2a_oraculo import (CT, S4, c, corpo, poli, pt, raiz, rep, ret, sem_material, tipo_de, tira, tira_rep)
from test_f2_s06_c2b_oraculo import (BH, BL, BW, CASOS, confere_viga, conv_a, montar_viga, params_v)

PARES_EXTRA, _BASE_CACHE = [("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE")], {}


def _r12(m, beam, k, qual):
    f, ax = m.f, rep(beam, "Axis")
    if qual == "sem_eixo":
        tira_rep(f, beam, "Axis")
    elif qual in ("04mm", "06mm_maior", "06mm_menor"):
        dL = {"04mm": 0.0004, "06mm_maior": 0.0006, "06mm_menor": -0.0006}[qual]
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, BL + dL)])]
    elif qual in ("5e-4_rad", "nao_par_2e-3"):
        a = 5e-4 if qual == "5e-4_rad" else 2e-3
        ax.Items = [poli(f, k, [(0, 0, 0), (0, BL * math.sin(a), BL * math.cos(a))])]
    elif qual in ("idx_sem_seg", "idx_line", "idx_3pts", "idx_arco"):
        pts = [(0, 0, 0), (0, 0, BL)] if qual in ("idx_sem_seg", "idx_line") else [(0, 0, 0), (0, 0.02 if qual == "idx_arco" else 0, BL / 2), (0, 0, BL)]
        pl = f.createIfcCartesianPointList3D([[v * k for v in q] for q in pts])
        seg = None if qual in ("idx_sem_seg", "idx_3pts") else ([f.createIfcLineIndex((1, 2))] if qual == "idx_line" else [f.createIfcArcIndex((1, 2, 3))])
        ax.Items = [f.createIfcIndexedPolyCurve(pl, seg, False)]
    elif qual == "conv_a_eixo_errado":
        conv_a(f, beam, k, com_eixo=True)
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, BL)])]
    elif qual == "dois_eixos_rep":
        beam.Representation.Representations = (*beam.Representation.Representations, f.createIfcShapeRepresentation(
            ax.ContextOfItems, "Axis", "Curve3D", [poli(f, k, [(0, 0, 0), (0, 0, BL)])]))
    elif qual == "dois_itens":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, BL)]), poli(f, k, [(0, 0, 0), (0, 0, BL)])]
    elif qual == "tres_pts":
        ax.Items = [poli(f, k, [(0, 0, 0), (0, 0, BL / 2), (0, 0, BL)])]
    elif qual == "curvo":
        circ = f.createIfcCircle(f.createIfcAxis2Placement3D(pt(f, 0, -5 * k, BL / 2 * k), f.createIfcDirection((1, 0, 0)), f.createIfcDirection((0, 1, 0))),
                                 math.hypot(BL / 2, 5.0) * k)
        ax.Items = [f.createIfcTrimmedCurve(circ, [pt(f, 0, 0, 0)], [pt(f, 0, 0, BL * k)], True, "CARTESIAN")]


def _r13(m, beam, k, qual):
    f, ex, p0 = m.f, corpo(beam), m.f.createIfcAxis2Placement2D(pt(m.f, 0, 0))
    if qual == "sem_mat":
        sem_material(f, beam)
    elif qual == "mat_simples":
        sem_material(f, beam)
        raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[beam], RelatingMaterial=f.by_type("IfcMaterial")[0])
    elif qual == "sem_tipo":
        tira(f, beam, *CT[1])
    elif qual == "sem_pset":
        tira(f, beam, "IfcRelDefinesByProperties", "RelatedObjects")
    elif qual in ("tipo_04mm", "tipo_06mm"):
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, p0, (BW + (0.0004 if qual == "tipo_04mm" else 0.0006)) * k, BH * k)
    elif qual == "tipo_ret_body_arb":
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, poli(f, k, ret(-BW / 2, BW / 2, -BH / 2, BH / 2)))
    elif qual in ("mps_2", "mps_vazio", "tipo_circ"):
        mps = next(r.RelatingMaterial for r in tipo_de(f, beam).HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        mp0 = mps.MaterialProfiles[0]
        if qual == "mps_2":
            mps.MaterialProfiles = [mp0, f.createIfcMaterialProfile("Extra", None, mp0.Material, mp0.Profile, None, None)]
        elif qual == "mps_vazio":
            mps.MaterialProfiles = []
        else:
            mp0.Profile = f.createIfcCircleProfileDef("AREA", None, p0, 0.15 * k)
    elif qual == "tapering":
        mps = next(r.RelatingMaterial for r in tipo_de(f, beam).HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        usg = next(r.RelatingMaterial for r in beam.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        tira(f, beam, *CT[2])
        if f.get_total_inverses(usg) == 0:
            f.remove(usg)
        raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[beam], RelatingMaterial=f.createIfcMaterialProfileSetUsageTapering(mps, 8, None, mps, 8))
    elif qual == "usage_div_sem_tipo":
        tira(f, beam, *CT[1])
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, p0, (BW + 0.002) * k, BH * k)
    elif qual == "tipo_coltype":
        tc = raiz(f, "IfcColumnType", Name="P20x40", PredefinedType="NOTDEFINED")
        next(r for r in f.by_type("IfcRelDefinesByType") if beam in r.RelatedObjects).RelatingType = tc
    elif qual == "dois_tipos":
        raiz(f, "IfcRelDefinesByType", RelatedObjects=[beam], RelatingType=raiz(f, "IfcBeamType", Name="V2", PredefinedType="NOTDEFINED"))


def _r14_v(m, beam, k, qual):
    if qual != "pl_interm":
        return _r14_c2a(m, beam, k, qual)
    f, d, M, velho = m.f, m.f.createIfcDirection, U.get_local_placement(beam.ObjectPlacement), beam.ObjectPlacement
    pai = f.createIfcLocalPlacement(velho.PlacementRelTo, f.createIfcAxis2Placement3D(
        pt(f, 0.5 * k, -0.5 * k, 0.1 * k), d((0, 0, 1)), d((math.cos(0.4), math.sin(0.4), 0))))
    raiz(f, "IfcBuildingElementProxy", Name="Pai", ObjectPlacement=pai)
    rel = numpy.linalg.inv(U.get_local_placement(pai)) @ M
    beam.ObjectPlacement = f.createIfcLocalPlacement(pai, f.createIfcAxis2Placement3D(
        pt(f, *rel[:3, 3]), d(tuple(float(v) for v in rel[:3, 2])), d(tuple(float(v) for v in rel[:3, 0]))))
    if f.get_total_inverses(velho) == 0:
        UE.remove_deep2(f, velho)


def _r16(m, beam, k, qual):
    f, ex = m.f, corpo(beam)
    sem_material(f, beam)
    if qual in ("sec_005", "sec_500", "sec_004", "sec_505"):
        l, a = {"sec_005": (0.05, 0.05), "sec_500": (5.00, 5.00), "sec_004": (0.04, 0.40), "sec_505": (0.20, 5.05)}[qual]
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(pt(f, 0, 0)), l * k, a * k)
    elif qual in ("comp_001", "comp_0009", "comp_1e-7"):
        L = {"comp_001": 0.01, "comp_0009": 0.009, "comp_1e-7": 1e-7}[qual]
        ex.Depth, rep(beam, "Axis").Items = L * k, [poli(f, k, [(0, 0, 0), (0, 0, L)])]
    elif qual in ("desl_neg1000", "desl_pos1000", "desl_1001", "desl_neg1001"):
        z = {"desl_neg1000": -1000.0, "desl_pos1000": 1000.0, "desl_1001": 1001.0, "desl_neg1001": -1001.0}[qual]
        cc = beam.ObjectPlacement.RelativePlacement.Location.Coordinates
        beam.ObjectPlacement.RelativePlacement.Location = pt(f, cc[0], cc[1], z * k)
    else:
        ox = {"pt_perto_1e6": 9.99e5, "pt_p1_absurdo": 1.01e6, "pt_p2_absurdo": 1e6 - 1.0}[qual]
        beam.ObjectPlacement = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
            pt(f, ox * k, 0.0, 2.9 * k), f.createIfcDirection((1.0, 0.0, 0.0)), f.createIfcDirection((0.0, 1.0, 0.0))))


def _pos_z_offset(m, beam, k):
    tira_rep(m.f, beam, "Axis")
    corpo(beam).Position = m.f.createIfcAxis2Placement3D(pt(m.f, 0.15 * k, -0.25 * k, 0.60 * k))


CASOS_B = {
    **{f"R12_{q}": (c(_r12, q), None, S4 if q.startswith("idx_") else False) for q in ("sem_eixo", "04mm", "5e-4_rad", "idx_sem_seg", "idx_line")},
    **{f"R12_{q}": (c(_r12, q), "eixo", S4 if q.startswith("idx_") else False)
       for q in ("conv_a_eixo_errado", "dois_eixos_rep", "dois_itens", "tres_pts", "curvo", "idx_3pts", "idx_arco", "nao_par_2e-3", "06mm_maior", "06mm_menor")},
    **{f"R13_{q}": (c(_r13, q), None, S4 if q.startswith("tipo_") else False) for q in ("sem_mat", "mat_simples", "sem_tipo", "sem_pset", "tipo_04mm", "tipo_ret_body_arb")},
    **{f"R13_{q}": (c(_r13, q), "material", S4) for q in ("mps_2", "mps_vazio", "tipo_circ", "tipo_06mm", "tapering", "usage_div_sem_tipo")},
    "R13_tipo_coltype": (c(_r13, "tipo_coltype"), "tipo", False), "R13_dois_tipos": (c(_r13, "dois_tipos"), "tipo", False),
    "R14_pl_absoluto": (c(_r14_v, "pl_abs"), None, False), "R14_pl_intermediario": (c(_r14_v, "pl_interm"), None, False),
    **{f"R14_{q}": (c(_r14_v, q), "sem_nivel", False) for q in ("solto", "dois_niveis", "edificio", "nivel_sem_pos", "nivel_singular", "nivel_inclinado")},
    **{f"R15_{q}": (c(_r14_v, q), "grade", False) for q in ("grade_direta", "grade_cadeia", "nivel_grade", "loc_2d")},
    "estranha_sem_placement": (c(_r14_v, "sem_placement"), "*", False),
    **{f"R16_{q}": (c(_r16, q), None, False) for q in ("sec_005", "sec_500", "comp_001", "desl_neg1000", "desl_pos1000", "pt_perto_1e6")},
    **{f"R16_{q}": (c(_r16, q), "dimensao", "METRE" if q == "comp_1e-7" else False)
       for q in ("sec_004", "sec_505", "comp_0009", "comp_1e-7", "desl_1001", "desl_neg1001", "pt_p1_absurdo", "pt_p2_absurdo")},
    "geo_pos_z_offset": (_pos_z_offset, None, False),
}
VALIDAR_B = {"R12_sem_eixo", "R12_idx_line", "R12_curvo", "R13_sem_mat", "R13_mat_simples", "R13_mps_2", "R13_tapering",
             "R14_pl_absoluto", "R14_pl_intermediario", "R14_solto", "R15_grade_direta", "R16_sec_005"}
TODOS = {**CASOS, **CASOS_B}
LER_CASOS = ["R1_retangular", "R2_standardcase", "R2_standardcase_sem_tipo", "R8_ret_pos_desloc_90", "R8_arb_polyline",
             "R8_arb_desloc", "R8_arb_idx_lineindex", "R9_ext_neg_z", "R10_conv_a", "R10_conv_a_sem_eixo", "R11_roll_90",
             "R11_roll_solid_180", "R12_sem_eixo", "R13_sem_tipo", "R13_sem_pset", "R14_pl_absoluto", "R14_pl_intermediario", "geo_pos_z_offset"]


def checar_caixa_viga(alvo, g, z_nivel, tol=2e-3):
    L = math.hypot(g.p2[0] - g.p1[0], g.p2[1] - g.p1[1])
    ux, uy = (g.p2[0] - g.p1[0]) / L, (g.p2[1] - g.p1[1]) / L
    loc = (_verts(alvo) - (g.p1[0], g.p1[1], z_nivel + g.deslocamento)) @ numpy.array([[ux, uy, 0], [-uy, ux, 0], [0, 0, 1]]).T
    assert (loc[:, 0].min(), loc[:, 0].max()) == pytest.approx((0.0, L), abs=tol)
    assert (loc[:, 1].min(), loc[:, 1].max()) == pytest.approx((-g.largura / 2.0, g.largura / 2.0), abs=tol)
    assert (loc[:, 2].min(), loc[:, 2].max()) == pytest.approx((-g.altura, 0.0), abs=tol)


@pytest.mark.parametrize("caso,esquema,unidade", params_v(CASOS_B))
def test_regra_viga_parte2(novo, caso, esquema, unidade):
    confere_viga(novo, caso, esquema, unidade, CASOS_B, VALIDAR_B)


@pytest.mark.parametrize("caso,esquema,unidade", params_v({q: TODOS[q] for q in LER_CASOS}))
def test_ler_viga_importada(novo, caso, esquema, unidade):
    E = _es()
    m, alvo, _ = montar_viga(novo, caso, esquema, unidade, TODOS)
    assert E.reconhecer_editavel_viga(m.f, alvo.GlobalId) == ("editavel", None)
    g = E.ler_viga(m.f, alvo.GlobalId)
    assert all(type(v) is float and math.isfinite(v) for v in (*g.p1, *g.p2, g.deslocamento, g.largura, g.altura))
    assert g.nivel == nivel(m.f, "Cobertura").GlobalId and g.tipo == (None if caso in ("R2_standardcase_sem_tipo", "R13_sem_tipo") else tipo_de(m.f, alvo).GlobalId)
    checar_caixa_viga(alvo, g, 3.0)


@pytest.mark.parametrize("seed", range(60))
def test_geometria_viga_aleatoria(seed):
    E, rng, (esquema, unidade) = _es(), random.Random(20260602 + seed), ESQ4[seed % 4]
    k = 1000.0 if unidade == "MILLIMETRE" else 1.0
    if (esquema, unidade) not in _BASE_CACHE:
        f0 = casa_ok(esquema, unidade)
        _girar_cobertura(f0, k)
        _BASE_CACHE[(esquema, unidade)] = f0.to_string()
    f = ifcopenshell.file.from_string(_BASE_CACHE[(esquema, unidade)])
    n, d = nivel(f, "Cobertura"), f.createIfcDirection
    w, h, L, theta = rng.uniform(0.10, 0.80), rng.uniform(0.15, 1.20), rng.uniform(0.50, 12.0), rng.uniform(0, 2 * math.pi)
    ux, uy, r_s = math.cos(theta), math.sin(theta), rng.choice([0, 1, 2, 3]) * (math.pi / 2)
    z_w, x_w = numpy.array([ux, uy, 0.0]), numpy.array([-uy * math.cos(r_s), ux * math.cos(r_s), math.sin(r_s)])
    R_sol = numpy.array([[0., 0., 1.], [1., 0., 0.], [0., 1., 0.]]) if seed % 2 == 0 else numpy.eye(3)
    M_bm = numpy.eye(4)
    M_bm[:3, :3] = numpy.column_stack([x_w, numpy.cross(z_w, x_w), z_w]) @ R_sol.T
    M_bm[:3, 3] = [rng.uniform(-20, 20) * k, rng.uniform(-20, 20) * k, (3.0 + rng.uniform(-3, 3)) * k]
    pai = None if seed % 5 == 0 else n.ObjectPlacement
    for _ in range(seed % 3):
        a, b = rng.uniform(0, 6.28), rng.uniform(-1.0, 1.0)
        z_p = numpy.array([math.cos(b) * math.cos(a), math.cos(b) * math.sin(a), math.sin(b)])
        x_p = numpy.cross(z_p, [0, 0, 1] if abs(z_p[2]) < 0.9 else [1, 0, 0])
        pai = f.createIfcLocalPlacement(pai, f.createIfcAxis2Placement3D(
            pt(f, rng.uniform(-5, 5) * k, rng.uniform(-5, 5) * k, rng.uniform(-2, 2) * k), d(z_p.tolist()), d((x_p / numpy.linalg.norm(x_p)).tolist())))
    M_rel = (numpy.linalg.inv(U.get_local_placement(pai)) @ M_bm) if pai else M_bm
    pl = f.createIfcLocalPlacement(pai, f.createIfcAxis2Placement3D(pt(f, *M_rel[:3, 3]), d(M_rel[:3, 2].tolist()), d(M_rel[:3, 0].tolist())))
    pos_sol = f.createIfcAxis2Placement3D(pt(f, rng.uniform(-0.3, 0.3) * k, rng.uniform(-0.3, 0.3) * k, rng.choice([-0.8, -0.25, 0.45, 1.1]) * k),
                                          d(R_sol[:, 2].tolist()), d(R_sol[:, 0].tolist()))
    px, py, p_ang = rng.uniform(-0.2, 0.2), rng.uniform(-0.2, 0.2), rng.choice([0, 1, 2, 3]) * (math.pi / 2)
    ca, sa = math.cos(p_ang), math.sin(p_ang)
    if seed % 3 == 0:
        pts_r = [(px + x * ca - y * sa, py + x * sa + y * ca) for x, y in ret(-w / 2, w / 2, -h / 2, h / 2)]
        curva = f.createIfcIndexedPolyCurve(f.createIfcCartesianPointList2D([[x * k, y * k] for x, y in pts_r]),
                                            [f.createIfcLineIndex((1, 2, 3, 4, 5))], False) if (esquema == "IFC4" and seed % 6 == 0) else poli(f, k, pts_r)
        pr = f.createIfcArbitraryClosedProfileDef("AREA", None, curva)
    else:
        pr = f.createIfcRectangleProfileDef("AREA", None, None if (esquema == "IFC4" and seed % 4 == 1) else f.createIfcAxis2Placement2D(pt(f, px * k, py * k), d((ca, sa))), w * k, h * k)
    sol = f.createIfcExtrudedAreaSolid(pr, pos_sol, d((0.0, 0.0, -1.0 if seed % 4 == 3 else 1.0)), L * k)
    ctx = next(x for x in f.by_type("IfcGeometricRepresentationContext") if x.ContextType == "Model")
    beam = raiz(f, "IfcBeam", Name=f"V{seed}", ObjectPlacement=pl,
                Representation=f.createIfcProductDefinitionShape(None, None, [f.createIfcShapeRepresentation(ctx, "Body", "SweptSolid", [sol])]))
    raiz(f, "IfcRelContainedInSpatialStructure", RelatedElements=[beam], RelatingStructure=n)
    assert E.reconhecer_editavel_viga(f, beam.GlobalId) == ("editavel", None)
    g = E.ler_viga(f, beam.GlobalId)
    assert all(type(v) is float and math.isfinite(v) for v in (*g.p1, *g.p2, g.deslocamento, g.largura, g.altura))
    checar_caixa_viga(beam, g, 3.0, tol=1e-4)


@pytest.mark.parametrize("esquema,unidade", PARES_EXTRA)
def test_pares_esquema_unidade_restantes_viga(novo, esquema, unidade):
    chave = ["R1_retangular", "R6_mapeado", "R8_circular", "R8_ret_pos_desloc_90", "R8_arb_desloc", "R8_ret_hollow",
             "R8_gap_rtol_06mm", "R8_poly_3d_rampa", "R9_ext_neg_z", "R9_obliqua_comp", "R10_conv_a", "R10_incl_pl_2e-3",
             "R11_roll_90", "R11_roll_2e-3", "R12_04mm", "R12_06mm_maior", "R13_tipo_coltype", "R14_pl_intermediario",
             "R15_nivel_grade", "R16_sec_005", "R16_pt_p1_absurdo"]
    if esquema == "IFC4":
        chave += ["R2_standardcase", "R8_arb_idx_lineindex", "R8_arb_arco", "R8_idx_desconectado", "R8_idx_3d",
                  "R12_idx_line", "R13_tipo_04mm", "R13_tipo_06mm", "R13_tapering", "R16_comp_1e-7"]
    for nm in chave:
        confere_viga(novo, nm, esquema, unidade, CASOS if nm in CASOS else CASOS_B, VALIDAR_B if nm in VALIDAR_B else set())
