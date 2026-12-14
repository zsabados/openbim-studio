# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C2a parte 3 (STEP malformado/ciclos, R8 fechado/rtol, overflow, IfcLogical, tipo, 4 pares).
Complementa c2a e c2a2 sem alterá-los. Escolhas mínimas fixadas (coerentes com c2a):
  (1) IFC malformado (`$` em atributos obrigatórios ou ciclo em PlacementRelTo) nunca dá exceção crua nem loop
      infinito e não altera o arquivo; reconhecer -> Reconhecimento("travada", motivo), ler_pilar -> EstruturaInvalida:
      - IfcRelAssociatesMaterial com RelatingMaterial=$ (instância ou tipo) -> "material" (R13);
      - IfcProductDefinitionShape com Representations=$ -> "corpo" (R7);
      - IfcRelContainedInSpatialStructure com RelatingStructure=$ -> "sem_nivel" (R14);
      - IfcCartesianPoint($) em ObjectPlacement -> "grade" (R15); Axis -> "eixo" (R12); OuterCurve -> "perfil" (R8);
      - Ciclo em PlacementRelTo do pilar (A->A, A->B->A) -> "grade" (R15); do nível -> "sem_nivel" (R14).
  (2) R8: polilinha aberta de 4 pontos (3 lados em U), IfcIndexedPolyCurve aberta/desconectada/IfcLineIndex <2
      índices ou fechamento com folga > 0.5 mm (sem rtol herdado de allclose) -> "perfil".
  (3) Overflow (Location 1e308 encadeada em nível, placement, solid.Position ou profile.Position): nunca retorna
      editavel com inf/nan em m, wb ou base; travada com motivo não vazio ("*") e ler_pilar EstruturaInvalida.
  (4) Pset_ColumnCommon.LoadBearing com IfcLogical: .U. ('UNKNOWN') -> False, .T. -> True, .F. -> False (bool).
  (5) IfcRelDefinesByType apontando para tipo fora de IfcColumnType (ex. IfcBeamType) -> ("travada", "tipo").
  (6) Todos os 4 pares (IFC4/IFC2X3 x MILLIMETRE/METRE) cobertos nos defeitos e em casos chave de c2a/c2a2."""
import math
import signal
import threading

import ifcopenshell
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import ESQ as ESQ4, _es, casa_ok, geop
from test_f2_s06_c2a2_oraculo import CASOS_B, VALIDAR_B
from test_f2_s06_c2a_oraculo import (CASOS, D, W, confere, corpo, poli, pt, raiz, rep, ret, sem_material, tipo_de,
                                     tira_rep)

ESQ_IFC4, PARES_EXTRA = [("IFC4", "MILLIMETRE"), ("IFC4", "METRE")], [("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE")]
_ULT_CIFRAO = lambda l: l[: l.rfind(",")] + ",$);"  # noqa: E731


class _TempoEsgotado(BaseException):
    """BaseException para não ser engolida por `except Exception:` no motor."""


def _com_limite(fn, seg=1.0):
    if hasattr(signal, "SIGALRM") and threading.current_thread() is threading.main_thread():
        ant = signal.signal(signal.SIGALRM, lambda _s, _f: (_ for _ in ()).throw(_TempoEsgotado("timeout: loop infinito")))
        signal.setitimer(signal.ITIMER_REAL, seg)
        try:
            return fn()
        except _TempoEsgotado as e:
            pytest.fail(str(e))
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            signal.signal(signal.SIGALRM, ant)
    res, err = [], []
    def _run():
        try:
            res.append(fn())
        except BaseException as e:
            err.append(e)
    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(seg)
    if t.is_alive():
        pytest.fail("timeout: loop infinito")
    if err:
        raise err[0]
    return res[0]


def _troca_linha(f, eid, nova):
    pref = f"#{eid}="
    return ifcopenshell.file.from_string("\n".join(nova(l) if l.startswith(pref) else l for l in f.to_string().splitlines()))


def _base(novo, esquema, unidade, **kw):
    E, k = _es(), (1000 if unidade == "MILLIMETRE" else 1)
    m = novo(casa_ok(esquema, unidade), k)
    gid = E.criar_pilar(m.s, m.h, geop(m, "Cobertura", **kw), fabrica=("P1", "Concreto"))
    return E, k, m, gid, m.f.by_guid(gid)


def _checar_travada(f, gid, motivo):
    E, antes = _es(), f.to_string()
    r = _com_limite(lambda: E.reconhecer_editavel_pilar(f, gid))
    assert isinstance(r, E.Reconhecimento) and r._fields == ("estado", "motivo")
    assert r.estado == "travada" and isinstance(r.motivo, str) and r.motivo and (motivo == "*" or r.motivo == motivo), r
    with pytest.raises(E.EstruturaInvalida) as exc:
        _com_limite(lambda: E.ler_pilar(f, gid))
    assert r.motivo in str(exc.value) and f.to_string() == antes


def _checar_editavel(f, gid):
    E, antes = _es(), f.to_string()
    assert _com_limite(lambda: E.reconhecer_editavel_pilar(f, gid)) == ("editavel", None)
    g = _com_limite(lambda: E.ler_pilar(f, gid))
    assert isinstance(g, E.GeoPilar) and all(math.isfinite(v) for v in (*g.ponto, g.base, g.altura, g.rotacao)), g
    assert f.to_string() == antes
    return g


# 1. ALTA: IFC malformado ($) e ciclos em PlacementRelTo
@pytest.mark.parametrize("caso,motivo", [
    ("rel_mat_inst_none", "material"), ("rel_mat_tipo_none", "material"),
    ("pds_reps_none", "corpo"), ("rel_cont_struct_none", "sem_nivel"),
    ("pt_pl_none", "grade"), ("pt_axis_none", "eixo"), ("pt_outer_none", "perfil"),
    ("ciclo_pl_auto", "grade"), ("ciclo_pl_dois", "grade"), ("ciclo_nivel", "sem_nivel"),
])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_malformado_step_e_ciclos(novo, esquema, unidade, caso, motivo):
    _, k, m, gid, col = _base(novo, esquema, unidade)
    f = m.f
    if caso == "rel_mat_inst_none":
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="malformar"):
            sem_material(f, col)
            rid = raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[col], RelatingMaterial=f.by_type("IfcMaterial")[0]).id()
        f2 = _troca_linha(f, rid, _ULT_CIFRAO)
    elif caso == "rel_mat_tipo_none":
        rid = next(r for r in tipo_de(f, col).HasAssociations if r.is_a("IfcRelAssociatesMaterial")).id()
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="tira mat col"):
            [f.remove(r) for r in list(col.HasAssociations) if r.is_a("IfcRelAssociatesMaterial")]
        f2 = _troca_linha(f, rid, _ULT_CIFRAO)
    elif caso == "pds_reps_none":
        pid = col.Representation.id()
        f2 = _troca_linha(f, pid, lambda _l: f"#{pid}=IFCPRODUCTDEFINITIONSHAPE($,$,$);")
    elif caso == "rel_cont_struct_none":
        f2 = _troca_linha(f, col.ContainedInStructure[0].id(), _ULT_CIFRAO)
    elif caso in ("pt_pl_none", "pt_axis_none", "pt_outer_none"):
        if caso == "pt_outer_none":
            with m.s.escrever() as esc, m.h.transacao(esc, rotulo="arb"):
                sem_material(f, col)
                corpo(col).SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, poli(f, k, ret(-W / 2, W / 2, -D / 2, D / 2)))
            pid = corpo(col).SweptArea.OuterCurve.Points[0].id()
        else:
            pid = (col.ObjectPlacement.RelativePlacement.Location if caso == "pt_pl_none" else rep(col, "Axis").Items[0].Points[0]).id()
        f2 = _troca_linha(f, pid, lambda _l: f"#{pid}=IFCCARTESIANPOINT($);")
    elif caso == "ciclo_pl_auto":
        pl, rp = col.ObjectPlacement.id(), col.ObjectPlacement.RelativePlacement.id()
        f2 = _troca_linha(f, pl, lambda _l: f"#{pl}=IFCLOCALPLACEMENT(#{pl},#{rp});")
    elif caso == "ciclo_pl_dois":
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="pai"):
            pai = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(pt(f, 0, 0, 0)))
            col.ObjectPlacement.PlacementRelTo = pai
        pl, pai_id, pai_rp = col.ObjectPlacement.id(), pai.id(), pai.RelativePlacement.id()
        f2 = _troca_linha(f, pai_id, lambda _l: f"#{pai_id}=IFCLOCALPLACEMENT(#{pl},#{pai_rp});")
    else:  # ciclo_nivel: pilar com placement absoluto, mas nível tem ciclo
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="abs"):
            col.ObjectPlacement.PlacementRelTo = None
        np = nivel(f, "Cobertura").ObjectPlacement
        nid, nrp = np.id(), np.RelativePlacement.id()
        f2 = _troca_linha(f, nid, lambda _l: f"#{nid}=IFCLOCALPLACEMENT(#{nid},#{nrp});")
    _checar_travada(f2, gid, motivo)


# 2. ALTA: R8 polilinha aberta, folga rtol, IfcIndexedPolyCurve desconectada / <2 índices
@pytest.mark.parametrize("caso,motivo", [("aberta_4pts", "perfil"), ("gap_rtol_06mm", "perfil"), ("fechada_longe_ok", None)])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_r8_polilinha_aberta_e_rtol(novo, esquema, unidade, caso, motivo):
    _, k, m, gid, col = _base(novo, esquema, unidade)
    f, ex = m.f, corpo(col)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo=caso):
        sem_material(f, col)
        tira_rep(f, col, "Axis")
        if caso == "aberta_4pts":
            pts = [(-W / 2, -D / 2), (W / 2, -D / 2), (W / 2, D / 2), (-W / 2, D / 2)]
        else:
            ox = 200.0  # rtol=1e-5 * 200m = 2.0mm > 0.6mm (pega allclose sem rtol=0)
            ex.Position = f.createIfcAxis2Placement3D(pt(f, -ox * k, 0.0, 0.0))
            pts = [(ox + x, y) for x, y in ret(-W / 2, W / 2, -D / 2, D / 2)]
            if caso == "gap_rtol_06mm":
                pts[-1] = (pts[-1][0] + 0.0006, pts[-1][1])
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, poli(f, k, pts))
    _checar_editavel(f, gid) if motivo is None else _checar_travada(f, gid, motivo)


@pytest.mark.parametrize("caso,motivo", [
    ("idx_aberta_4pts", "perfil"), ("idx_desconectado", "perfil"), ("idx_desconectado_fecha", "perfil"),
    ("idx_seg_1_indice", "perfil"), ("idx_todos_1_indice", "perfil"), ("idx_4_segs_conectados_ok", None),
])
@pytest.mark.parametrize("esquema,unidade", ESQ_IFC4)
def test_r8_indexed_polycurve_conectividade(novo, esquema, unidade, caso, motivo):
    _, k, m, gid, col = _base(novo, esquema, unidade)
    f, ex = m.f, corpo(col)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo=caso):
        sem_material(f, col)
        pts4 = [[-W / 2 * k, -D / 2 * k], [W / 2 * k, -D / 2 * k], [W / 2 * k, D / 2 * k], [-W / 2 * k, D / 2 * k]]
        pl, li = f.createIfcCartesianPointList2D(pts4), f.createIfcLineIndex
        segs = {"idx_aberta_4pts": None, "idx_desconectado": [li((1, 2)), li((3, 4))],
                "idx_desconectado_fecha": [li((1, 2)), li((3, 4)), li((4, 1))],
                "idx_seg_1_indice": [li((1, 2, 3, 4, 1)), li((1,))],
                "idx_todos_1_indice": [li((1,)), li((2,)), li((3,)), li((4,)), li((1,))],
                "idx_4_segs_conectados_ok": [li((1, 2)), li((2, 3)), li((3, 4)), li((4, 1))]}[caso]
        ex.SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcIndexedPolyCurve(pl, segs, False))
    _checar_editavel(f, gid) if motivo is None else _checar_travada(f, gid, motivo)


# 3. MÉDIA: Overflow (Location 1e308 encadeada) -> sem inf/nan em m, wb, base
@pytest.mark.parametrize("caso", ["cadeia_completa_nan", "overflow_m_x", "overflow_wb_perfil"])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_overflow_coordenadas_grandes(novo, esquema, unidade, caso):
    _, k, m, gid, col = _base(novo, esquema, unidade)
    f, ex, a3 = m.f, corpo(col), m.f.createIfcAxis2Placement3D
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo=caso):
        sem_material(f, col)
        tira_rep(f, col, "Axis")
        if caso == "cadeia_completa_nan":
            n = nivel(f, "Cobertura")
            pn = f.createIfcLocalPlacement(None, a3(pt(f, 1e308, 0.0, 1e308)))
            n.ObjectPlacement = f.createIfcLocalPlacement(pn, a3(pt(f, 1e308, 0.0, 1e308)))
            col.ObjectPlacement = f.createIfcLocalPlacement(None, a3(pt(f, 1e308, 0.0, 1e308)))
            ex.Position = a3(pt(f, 1e308, 0.0, 1e308))
        elif caso == "overflow_m_x":
            col.ObjectPlacement = f.createIfcLocalPlacement(None, a3(pt(f, 1e308, 0.0, 3.0 * k)))
            ex.Position = a3(pt(f, 1e308, 0.0, 0.0))
        else:
            col.ObjectPlacement = f.createIfcLocalPlacement(None, a3(pt(f, 1e308, 0.0, 3.0 * k)))
            ex.Position = a3(pt(f, 0.0, 0.0, 0.0))
            ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(pt(f, 1e308, 0.0)), W * k, D * k)
    _checar_travada(f, gid, "*")


# 4. MÉDIA: IfcLogical em LoadBearing | 5. MÉDIA: tipo != IfcColumnType | 6. BAIXA: 4 pares esquema/unidade
@pytest.mark.parametrize("val_ifc,esperado", [("UNKNOWN", False), (True, True), (False, False)])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_loadbearing_ifclogical(novo, esquema, unidade, val_ifc, esperado):
    _, _, m, gid, col = _base(novo, esquema, unidade, estrutural=True)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="logical"):
        next(r for r in col.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")).RelatingPropertyDefinition.HasProperties[0].NominalValue = m.f.createIfcLogical(val_ifc)
    g = _checar_editavel(m.f, gid)
    assert type(g.estrutural) is bool and g.estrutural is esperado


@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_tipo_classe_errada_beamtype(novo, esquema, unidade):
    E, _, m, gid, col = _base(novo, esquema, unidade)
    tv = E.criar_tipo_viga(m.s, m.h, "V25x40", W, D, "Concreto")
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="trocar por beamtype"):
        for r in list(m.f.by_type("IfcRelDefinesByType")):
            if col in r.RelatedObjects:
                r.RelatingType = m.f.by_guid(tv)
    _checar_travada(m.f, gid, "tipo")


@pytest.mark.parametrize("esquema,unidade", PARES_EXTRA)
def test_pares_esquema_unidade_restantes(novo, esquema, unidade):
    chave = ["R1_retangular", "R1_circular", "R6_mapeado", "R8_ret_pos_desloc_girado", "R8_arb_girado_desloc",
             "R8_ret_hollow", "R9_ext_baixo", "R9_obliqua_comp", "R10_incl_pl_2e-3", "R11_pilar_rotacao_planta_livre",
             "R12_04mm", "R12_06mm_maior", "R14_pl_intermediario", "R15_nivel_grade", "R16_ret_005", "R16_ret_004"]
    if esquema == "IFC4":
        chave += ["R2_standardcase_ret", "R8_arb_idx_lineindex", "R8_arb_arco", "R12_idx_line",
                  "R13_tipo_04mm", "R13_tipo_06mm", "R13_tapering", "R16_alt_1e-7"]
    for nm in chave:
        confere(novo, nm, esquema, unidade, CASOS if nm in CASOS else CASOS_B, VALIDAR_B if nm in VALIDAR_B else set())
