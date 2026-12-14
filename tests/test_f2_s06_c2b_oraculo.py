# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C2b (R1..R11 da viga + disco; spec F2-S06 §1, §2, §3, §4, §7 T5, §8 C2b).
API fixada em `openbim_app.estrutura`:
  Reconhecimento = namedtuple("Reconhecimento", "estado motivo")  # "editavel"|"travada", None|str
  reconhecer_editavel_viga(arquivo, guid) -> Reconhecimento  (nunca altera o arquivo, nunca exceção crua)
  ler_viga(arquivo, guid) -> GeoViga  (chama reconhecer_editavel_viga; se travada, EstruturaInvalida com motivo)
Escolhas mínimas fixadas (coerentes com C2a):
  (1) Rede no limite de confiança: Exception inesperada na análise -> ("travada", "ilegivel") e EstruturaInvalida("ilegivel").
  (2) R3: guid inexistente/inválido (None, int) ou classe fora de IfcBeam/IfcBeamStandardCase -> ("travada", "classe").
  (3) R8: viga circular (IfcCircleProfileDef) -> ("travada", "perfil"); aberta, desconectada, <2 índices, OuterCurve 3D
      ou fechamento > 0.5 mm (sem rtol herdado) -> ("travada", "perfil").
  (4) R10/R11: Convenção A e B aceitas; inclinação > 1e-3 rad -> "inclinada"; roll (nenhum eixo vertical <= 1e-3 rad)
      -> "torcao"; perfil girado 90°/180°/270° aceito (altura = eixo vertical, largura = horizontal).
  (5) R13/tipo: tipo ligado fora de IfcBeamType (ex. IfcColumnType) ou >1 tipo -> ("travada", "tipo").
  (6) R15 x R14: nível com IfcGridPlacement -> "grade"; ObjectPlacement=None -> ("travada", "*").
  (7) R16 pontos/limites: |x| ou |y| > 1e6 m em p1/p2 -> ("travada", "dimensao") (spec §3); L < 0.01 m ou
      round(L*k, 6) <= 0, |deslocamento| > 1000 m, seção fora de [0.05, 5.00] m -> "dimensao"; overflow 1e308 -> "*".
  (8) Pset_BeamCommon opcional: IfcLogical UNKNOWN/True/False em LoadBearing mantém viga editável; Psets malformados
      ou cíclicos nunca lançam exceção nem travam em loop (aceito "editavel" ou ("travada", "ilegivel"))."""
import math

import ifcopenshell
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _girar_cobertura, casa_ok, geop, geov, valido
from test_f2_s06_c2a_oraculo import (ESQ, S4, _r4_r7, _r8 as _r8_c2a, c, clone_col, corpo, poli, pt, raiz, rep, ret,
                                     sem_material, tipo_de, tira_rep)

BW, BH, BL, P1, P2, DESL = 0.20, 0.40, 5.0, (1.0, 2.0), (4.0, 6.0), -0.10


def conv_a(f, beam, k, com_eixo=True):
    n, ex, d = nivel(f, "Cobertura"), corpo(beam), f.createIfcDirection
    mn = U.get_local_placement(n.ObjectPlacement)
    inv = numpy.linalg.inv(mn)
    o = inv @ (P1[0] * k, P1[1] * k, mn[2, 3] + DESL * k, 1.0)
    x_loc = inv[:3, :3] @ ((P2[0] - P1[0]) / BL, (P2[1] - P1[1]) / BL, 0.0)
    velho = beam.ObjectPlacement
    beam.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
        pt(f, *o[:3]), d((0.0, 0.0, 1.0)), d([float(v) for v in x_loc])))
    if f.get_total_inverses(velho) == 0:
        UE.remove_deep2(f, velho)
    ex.Position = f.createIfcAxis2Placement3D(pt(f, 0.0, 0.0, -BH * k / 2.0), d((1.0, 0.0, 0.0)), d((0.0, 1.0, 0.0)))
    if com_eixo:
        rep(beam, "Axis").Items = [poli(f, k, [(0.0, 0.0, 0.0), (BL, 0.0, 0.0)])]
    else:
        tira_rep(f, beam, "Axis")


def _r8_v(m, beam, k, qual):
    f, ex, li = m.f, corpo(beam), m.f.createIfcLineIndex
    sem_material(f, beam)
    p0 = f.createIfcAxis2Placement2D(pt(f, 0, 0))
    if qual == "ret_pos_desloc_90":
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(pt(f, 0.10 * k, -0.05 * k), f.createIfcDirection((0.0, 1.0))), BW * k, BH * k)
    elif qual == "circular":
        ex.SweptArea = f.createIfcCircleProfileDef("AREA", None, p0, 0.15 * k)
    elif qual == "arb_desloc":
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, poli(f, k, [(0.15 + x, -0.10 + y) for x, y in ret(-BW / 2, BW / 2, -BH / 2, BH / 2)]))
    elif qual == "ydim_neg":
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, p0, BW * k, -BH * k)
    elif qual in ("aberta_4pts", "gap_rtol_06mm", "fechada_longe_ok", "poly_3d_rampa", "poly_3d_plana"):
        tira_rep(f, beam, "Axis")
        if qual == "aberta_4pts":
            pts = [(-BW / 2, -BH / 2), (BW / 2, -BH / 2), (BW / 2, BH / 2), (-BW / 2, BH / 2)]
        elif qual in ("gap_rtol_06mm", "fechada_longe_ok"):
            ex.Position = f.createIfcAxis2Placement3D(pt(f, -200.0 * k, -BH / 2 * k, 0.0))
            pts = [(200.0 + x, y) for x, y in ret(-BW / 2, BW / 2, -BH / 2, BH / 2)]
            if qual == "gap_rtol_06mm":
                pts[-1] = (pts[-1][0] + 0.0006, pts[-1][1])
        else:
            pts = [(x, y, z) for (x, y), z in zip(ret(-BW / 2, BW / 2, -BH / 2, BH / 2), (0., 0., 0., 0., 0.) if qual == "poly_3d_plana" else (0., 0.5, 1., 0.5, 0.))]
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, poli(f, k, pts))
    elif qual.startswith("idx_"):
        pl = f.createIfcCartesianPointList3D([[x * k, y * k, 0.] for x, y in ret(-BW / 2, BW / 2, -BH / 2, BH / 2)]) if qual.startswith("idx_3d") else (
            f.createIfcCartesianPointList2D([[-BW / 2 * k, -BH / 2 * k], [BW / 2 * k, -BH / 2 * k], [BW / 2 * k, BH / 2 * k], [-BW / 2 * k, BH / 2 * k]]))
        segs = {"idx_3d": None, "idx_3d_segs": [li((1, 2, 3, 4, 5))], "idx_aberta_4pts": None, "idx_desconectado": [li((1, 2)), li((3, 4))],
                "idx_desconectado_fecha": [li((1, 2)), li((3, 4)), li((4, 1))], "idx_seg_1_indice": [li((1, 2, 3, 4, 1)), li((1,))],
                "idx_todos_1_indice": [li((1,)), li((2,)), li((3,)), li((4,)), li((1,))], "idx_4_segs_conectados_ok": [li((1, 2)), li((2, 3)), li((3, 4)), li((4, 1))]}[qual]
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcIndexedPolyCurve(pl, segs, False))
    else:
        _r8_c2a(m, beam, k, qual)


def _r9_r11(m, beam, k, qual):
    f, ex, d, rp = m.f, corpo(beam), m.f.createIfcDirection, beam.ObjectPlacement.RelativePlacement
    if qual in ("ext_5e-4", "obliqua_2e-3"):
        a = 5e-4 if qual == "ext_5e-4" else 2e-3
        ex.ExtrudedDirection = d((0.0, math.sin(a), math.cos(a)))
    elif qual == "ext_neg_z":
        mn = U.get_local_placement(nivel(f, "Cobertura").ObjectPlacement)
        rp.Location = pt(f, *(numpy.linalg.inv(mn) @ (P2[0] * k, P2[1] * k, mn[2, 3] + DESL * k, 1.0))[:3])
        ex.ExtrudedDirection, rep(beam, "Axis").Items = d((0.0, 0.0, -1.0)), [poli(f, k, [(0, 0, 0), (0, 0, -BL)])]
    elif qual == "obliqua_comp":
        ex.Position = f.createIfcAxis2Placement3D(pt(f, 0, -BH * k / 2, 0), d((0.0, math.sin(0.05), math.cos(0.05))), d((1.0, 0.0, 0.0)))
        ex.ExtrudedDirection = d((0.0, -math.sin(0.05), math.cos(0.05)))
    elif qual == "ext_nula":
        ex.ExtrudedDirection = d((0.0, 0.0, 0.0))
    elif qual in ("pl_singular", "refdir_nula"):
        setattr(rp, "Axis" if qual == "pl_singular" else "RefDirection", d(rp.RefDirection.DirectionRatios if qual == "pl_singular" else (0.0, 0.0, 0.0)))
    elif qual in ("solid_singular", "incl_solid_2e-3"):
        tira_rep(f, beam, "Axis")
        z, x = ((0, 0, 1), (0, 0, 1)) if qual == "solid_singular" else ((0.0, math.sin(2e-3), math.cos(2e-3)), (1.0, 0.0, 0.0))
        ex.Position = f.createIfcAxis2Placement3D(pt(f, 0, -BH * k / 2, 0), d(z), d(x))
    elif qual in ("conv_a", "conv_a_sem_eixo"):
        conv_a(f, beam, k, com_eixo=(qual == "conv_a"))
    elif qual in ("incl_5e-4", "incl_pl_2e-3", "incl_02rad"):
        a = {"incl_5e-4": 5e-4, "incl_pl_2e-3": 2e-3, "incl_02rad": 0.2}[qual]
        z = numpy.array(rp.Axis.DirectionRatios, float); z = z / numpy.linalg.norm(z)  # noqa: E702
        rp.Axis = d([float(v) for v in (math.cos(a) * z + numpy.array([0.0, 0.0, math.sin(a)]))])
    elif qual == "incl_conv_a":
        conv_a(f, beam, k, com_eixo=False)
        rp2 = beam.ObjectPlacement.RelativePlacement
        x = numpy.array(rp2.RefDirection.DirectionRatios, float); x = x / numpy.linalg.norm(x)  # noqa: E702
        rp2.Axis = d([float(v) for v in (-math.sin(0.05) * x + numpy.array([0.0, 0.0, math.cos(0.05)]))])
        rp2.RefDirection = d([float(v) for v in (math.cos(0.05) * x + numpy.array([0.0, 0.0, math.sin(0.05)]))])
    elif qual in ("roll_5e-4", "roll_90", "roll_2e-3", "roll_02rad", "roll_45"):
        a = {"roll_5e-4": 5e-4, "roll_90": math.pi / 2, "roll_2e-3": 2e-3, "roll_02rad": 0.2, "roll_45": math.pi / 4}[qual]
        x = numpy.array(rp.RefDirection.DirectionRatios, float); x = x / numpy.linalg.norm(x)  # noqa: E702
        rp.RefDirection = d([float(v) for v in (math.cos(a) * x + numpy.array([0.0, 0.0, math.sin(a)]))])
    elif qual in ("roll_solid_180", "roll_solid_2e-3"):
        a = math.pi if qual == "roll_solid_180" else 2e-3
        ex.Position = f.createIfcAxis2Placement3D(pt(f, 0, -BH * k / 2, 0), d((0, 0, 1)), d((math.cos(a), math.sin(a), 0)))
    elif qual in ("roll_prof_2e-3", "roll_prof_03rad"):
        sem_material(f, beam)
        a = 2e-3 if qual == "roll_prof_2e-3" else 0.3
        ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(pt(f, 0, 0), d((math.cos(a), math.sin(a)))), BW * k, BH * k)


CASOS = {
    "R1_retangular": (lambda m, b, k: None, None, False),
    "R2_standardcase": (lambda m, b, k: clone_col(m.f, b, "IfcBeamStandardCase"), None, S4),
    "R2_standardcase_sem_tipo": (lambda m, b, k: clone_col(m.f, b, "IfcBeamStandardCase", False), None, S4),
    **{f"R{n}_{q}": (c(_r4_r7, q), mt, False) for n, q, mt in (
        (4, "partes", "partes"), (5, "abertura", "abertura"), (5, "projecao", "abertura"), (6, "mapeado", "mapeado"))},
    **{f"R7_{q}": (c(_r4_r7, q), "corpo", S4 if q == "Tessellation" else False)
       for q in ("sem_rep", "sem_body", "dois_body", "dois_itens", "Clipping", "Brep", "CSG", "SurfaceModel",
                 "Tessellation", "rep_type_errado", "depth_zero", "depth_neg")},
    **{f"R8_{q}": (c(_r8_v, q), None, S4 if q in ("ret_sem_pos", "arb_idx_sem_seg", "arb_idx_lineindex", "idx_4_segs_conectados_ok") else False)
       for q in ("ret_pos_desloc_90", "ret_sem_pos", "arb_polyline", "arb_desloc", "arb_idx_sem_seg", "arb_idx_lineindex",
                 "fechada_longe_ok", "idx_4_segs_conectados_ok")},
    **{f"R8_{q}": (c(_r8_v, q), "perfil", S4 if (q == "arb_arco" or q.startswith("idx_")) else False)
       for q in ("circular", "ret_hollow", "ret_rounded", "circ_hollow", "ishape", "arb_furo", "arb_5_verts",
                 "arb_trapezio", "arb_arco", "arb_circulo", "arb_degen", "xdim_zero", "ydim_neg", "aberta_4pts",
                 "gap_rtol_06mm", "poly_3d_rampa", "poly_3d_plana", "idx_aberta_4pts", "idx_desconectado",
                 "idx_desconectado_fecha", "idx_seg_1_indice", "idx_todos_1_indice", "idx_3d", "idx_3d_segs")},
    **{f"R9_{q}": (c(_r9_r11, q), None, False) for q in ("ext_5e-4", "ext_neg_z")},
    **{f"R9_{q}": (c(_r9_r11, q), "extrusao", False) for q in ("obliqua_2e-3", "obliqua_comp", "ext_nula", "pl_singular", "refdir_nula", "solid_singular")},
    **{f"R10_{q}": (c(_r9_r11, q), None, False) for q in ("conv_a", "conv_a_sem_eixo", "incl_5e-4")},
    **{f"R10_{q}": (c(_r9_r11, q), "inclinada", False) for q in ("incl_pl_2e-3", "incl_solid_2e-3", "incl_02rad", "incl_conv_a")},
    **{f"R11_{q}": (c(_r9_r11, q), None, False) for q in ("roll_5e-4", "roll_90", "roll_solid_180")},
    **{f"R11_{q}": (c(_r9_r11, q), "torcao", False) for q in ("roll_2e-3", "roll_02rad", "roll_45", "roll_solid_2e-3", "roll_prof_2e-3", "roll_prof_03rad")},
}
VALIDAR = {"R1_retangular", "R2_standardcase", "R4_partes", "R5_projecao", "R6_mapeado", "R7_Clipping",
           "R7_sem_rep", "R8_arb_desloc", "R8_circular", "R8_ret_hollow", "R9_ext_neg_z", "R10_conv_a", "R11_roll_45"}


def params_v(casos):
    return [pytest.param(nm, e, u, id=f"{nm}-{e}") for nm in casos for e, u in ESQ if casos[nm][2] in (False, e, u)]


def montar_viga(novo, caso, esquema, unidade, casos=CASOS):
    muda, motivo, _ = casos[caso]
    k, f = (1000 if unidade == "MILLIMETRE" else 1), casa_ok(esquema, unidade)
    _girar_cobertura(f, k)
    m, E = novo(f, k), _es()
    beam = f.by_guid(E.criar_viga(m.s, m.h, geov(m, "Cobertura", p1=P1, p2=P2, deslocamento=DESL, largura=BW, altura=BH), fabrica=("Viga Base", "Concreto")))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        alvo = muda(m, beam, k) or beam
    return m, alvo, motivo


def confere_viga(novo, caso, esquema, unidade, casos=CASOS, validar=VALIDAR):
    E = _es()
    m, alvo, motivo = montar_viga(novo, caso, esquema, unidade, casos)
    if caso in validar:
        valido(m.f)
    antes = R.foto(m.f)
    r = E.reconhecer_editavel_viga(m.f, alvo.GlobalId)
    assert isinstance(r, E.Reconhecimento) and r._fields == ("estado", "motivo")
    if motivo is None:
        assert r == ("editavel", None), r
        g = E.ler_viga(m.f, alvo.GlobalId)
        assert isinstance(g, E.GeoViga) and all(math.isfinite(v) for v in (*g.p1, *g.p2, g.deslocamento, g.largura, g.altura)), g
    else:
        assert r.estado == "travada" and isinstance(r.motivo, str) and r.motivo and (motivo == "*" or r.motivo == motivo), r
        with pytest.raises(E.EstruturaInvalida) as exc:
            E.ler_viga(m.f, alvo.GlobalId)
        assert r.motivo in str(exc.value), exc.value
    assert R.diferencas(antes, R.foto(m.f)) == [], "reconhecer e ler não podem alterar o arquivo"


@pytest.mark.parametrize("caso,esquema,unidade", params_v(CASOS))
def test_regra_viga(novo, caso, esquema, unidade):
    confere_viga(novo, caso, esquema, unidade, CASOS)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_r3_guid_ou_classe_invalida_viga(novo, esquema, unidade):
    E = _es()
    m, beam, _ = montar_viga(novo, "R1_retangular", esquema, unidade)
    col = m.f.by_guid(E.criar_pilar(m.s, m.h, geop(m, "Cobertura"), fabrica=("P25x40", "Concreto")))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="parede"):
        parede = raiz(m.f, "IfcWall", Name="W")
    antes = R.foto(m.f)
    for g in ("0" * 22, None, 5, col.GlobalId, parede.GlobalId, nivel(m.f, "Cobertura").GlobalId, tipo_de(m.f, beam).GlobalId):
        r = E.reconhecer_editavel_viga(m.f, g)
        assert isinstance(r, E.Reconhecimento) and r == ("travada", "classe"), (g, r)
        with pytest.raises(E.EstruturaInvalida) as exc:
            E.ler_viga(m.f, g)
        assert "classe" in str(exc.value)
    assert R.diferencas(antes, R.foto(m.f)) == []


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_importado_disco_tmp_path_viga(novo, tmp_path, esquema, unidade):
    E = _es()
    m, beam, _ = montar_viga(novo, "R10_conv_a", esquema, unidade)
    arq = tmp_path / f"viga_{esquema}_{unidade}.ifc"
    m.f.write(str(arq))
    f2 = ifcopenshell.open(str(arq))
    valido(f2)
    antes = R.foto(f2)
    assert E.reconhecer_editavel_viga(f2, beam.GlobalId) == ("editavel", None)
    g = E.ler_viga(f2, beam.GlobalId)
    assert g.p1 == pytest.approx(P1, abs=1e-5) and g.p2 == pytest.approx(P2, abs=1e-5)
    assert (g.deslocamento, g.largura, g.altura) == pytest.approx((DESL, BW, BH), abs=1e-5)
    assert R.diferencas(antes, R.foto(f2)) == []
