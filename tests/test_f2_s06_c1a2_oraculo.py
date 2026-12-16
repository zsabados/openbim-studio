# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C1a (parte 2): validação de entrada única antes da transação (spec §3, T4), limites aceitos e ler_* inválido."""
import math

import ifcopenshell.guid
import numpy
import pytest
import s05_conteudo_aux as R
from openbim_app import vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _sem_edit_placement, casa_ok, geop, geov  # noqa: F401

NAN, INF, M, OVF = float("nan"), float("inf"), 1e6, 10**400
RUINS = ["", "   ", None, 5, "x" * 256, "A\x00B", "A\nB", "A\x7fB", "A\u2028B", "A\ud800B", "A\udfffB"]


def _recusa(m, fn, antes_tx=False):
    E, antes, passos = _es(), m.foto(), len(m.h._lh)
    with pytest.MonkeyPatch.context() as mp:
        if antes_tx:
            mp.setattr(m.h, "transacao", lambda *a, **k: pytest.fail("recusa deve vir antes da transação"))
        with pytest.raises(E.EstruturaInvalida) as e:
            fn()
    assert R.diferencas(antes, m.foto()) == [] and len(m.h._lh) == passos and not m.h._quebrado
    return e.value


PILAR_RUINS = {
    "pt_1": dict(ponto=(1.,)), "pt_3": dict(ponto=(1., 2., 0.)), "pt_txt": dict(ponto=("a", 2.)), "pt_nan": dict(ponto=(NAN, 0.)),
    "pt_inf": dict(ponto=(0., INF)), "pt_none": dict(ponto=None), "pt_bool": dict(ponto=(True, 0.)), "pt_max": dict(ponto=(M + 1, 0.)),
    "pt_min": dict(ponto=(0., -M - 1)), "pt_1e306": dict(ponto=(1e306, 0.)), "base_nan": dict(base=NAN), "base_inf": dict(base=-INF),
    "base_ovf": dict(base=OVF), "base_none": dict(base=None), "base_bool": dict(base=False), "base_txt": dict(base="0"), "base_hi": dict(base=1000.5),
    "base_lo": dict(base=-1001.), "alt_0": dict(altura=0.), "alt_neg": dict(altura=-1.), "alt_101": dict(altura=101.), "alt_nan": dict(altura=NAN),
    "alt_inf": dict(altura=INF), "alt_bool": dict(altura=True), "alt_txt": dict(altura="2.8"), "forma_oval": dict(forma="oval"),
    "forma_none": dict(forma=None), "ret_diam": dict(forma="retangular", diametro=0.2), "ret_none": dict(forma="retangular", largura=None),
    "circ_larg": dict(forma="circular", largura=0.2), "circ_none": dict(forma="circular", diametro=None), "larg_pq": dict(largura=0.049),
    "larg_gd": dict(largura=5.01), "prof_0": dict(profundidade=0.), "diam_neg": dict(forma="circular", diametro=-0.2), "diam_gd": dict(forma="circular", diametro=5.01),
    "larg_nan": dict(largura=NAN), "larg_bool": dict(largura=True), "larg_txt": dict(largura="0.25"), "rot_nan": dict(rotacao=NAN),
    "rot_inf": dict(rotacao=INF), "rot_bool": dict(rotacao=False), "rot_txt": dict(rotacao="0"), "rot_hi": dict(rotacao=M + 1), "rot_lo": dict(rotacao=-M - 1),
    "estr_int": dict(estrutural=1), "estr_txt": dict(estrutural="sim"), "estr_none": dict(estrutural=None), "fab_curta": dict(fabrica=("A",)),
    "fab_int": dict(fabrica=5), "sem_fab": dict(fabrica=None), "nivel_0": dict(nivel="0" * 22), "tipo_0": dict(tipo="0" * 22)}
PILAR_RUINS |= {f"fn_{i}": dict(fabrica=(x, "Concreto")) for i, x in enumerate(RUINS)} | {f"fm_{i}": dict(fabrica=("Pilar", x)) for i, x in enumerate(RUINS)}

VIGA_RUINS = {
    "p1_1": dict(p1=(1.,)), "p2_3": dict(p2=(4., 6., 0.)), "p2_txt": dict(p2="ab"), "p1_nan": dict(p1=(NAN, 2.)), "p2_inf": dict(p2=(4., -INF)),
    "p1_none": dict(p1=None), "p2_bool": dict(p2=(False, 6.)), "p2_max": dict(p2=(M + 1, 0.)), "p1_min": dict(p1=(0., -M - 1)),
    "hypot_inf": dict(p1=(-1e308, 0.), p2=(1e308, 0.)), "L_0": dict(p2=(1., 2.)), "L_5mm": dict(p2=(1.005, 2.)), "desl_nan": dict(deslocamento=NAN),
    "desl_inf": dict(deslocamento=INF), "desl_ovf": dict(deslocamento=OVF), "desl_bool": dict(deslocamento=True), "desl_txt": dict(deslocamento="0"),
    "desl_hi": dict(deslocamento=1000.5), "desl_lo": dict(deslocamento=-1001.), "larg_pq": dict(largura=0.049), "larg_gd": dict(largura=5.01),
    "alt_pq": dict(altura=0.049), "alt_gd": dict(altura=5.01), "alt_nan": dict(altura=NAN), "alt_bool": dict(altura=False), "alt_txt": dict(altura="0.4"),
    "fab_curta": dict(fabrica=("V",)), "sem_fab": dict(fabrica=None), "nivel_0": dict(nivel="0" * 22), "tipo_0": dict(tipo="0" * 22)}
VIGA_RUINS |= {f"fn_{i}": dict(fabrica=(x, "Concreto")) for i, x in enumerate(RUINS)} | {f"fm_{i}": dict(fabrica=("Viga", x)) for i, x in enumerate(RUINS)}


@pytest.mark.parametrize("caso", list(PILAR_RUINS))
@pytest.mark.parametrize("k,un", [(1000, "MILLIMETRE"), (1, "METRE")])
def test_pilar_recusas_antes_transacao(novo, k, un, caso):
    E, m, kw = _es(), novo(casa_ok("IFC4", un), k), PILAR_RUINS[caso]
    _recusa(m, lambda: E.criar_pilar(m.s, m.h, geop(m, **{kk: vv for kk, vv in kw.items() if kk != "fabrica"}), fabrica=kw.get("fabrica", ("Pilar", "Concreto"))), True)


@pytest.mark.parametrize("caso", list(VIGA_RUINS))
@pytest.mark.parametrize("k,un", [(1000, "MILLIMETRE"), (1, "METRE")])
def test_viga_recusas_antes_transacao(novo, k, un, caso):
    E, m, kw = _es(), novo(casa_ok("IFC4", un), k), VIGA_RUINS[caso]
    _recusa(m, lambda: E.criar_viga(m.s, m.h, geov(m, **{kk: vv for kk, vv in kw.items() if kk != "fabrica"}), fabrica=kw.get("fabrica", ("Viga", "Concreto"))), True)


def test_tipo_incompativel_e_viga_circular(novo):
    E, f = _es(), casa_ok("IFC4", "MILLIMETRE")
    bt = f.create_entity("IfcBeamType", GlobalId=ifcopenshell.guid.new(), Name="V_Circ", PredefinedType="NOTDEFINED")
    pr = f.createIfcCircleProfileDef("AREA", "VC", f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0., 0.))), 150.)
    mps = f.createIfcMaterialProfileSet("VC", None, [f.createIfcMaterialProfile("VC", None, f.by_type("IfcMaterial")[0], pr, None, None)], None)
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[bt], RelatingMaterial=mps)
    m = novo(f, 1000)
    tp = E.criar_tipo_pilar(m.s, m.h, "P25", "retangular", "Concreto", largura=0.25, profundidade=0.40)
    tv = E.criar_tipo_viga(m.s, m.h, "V20", 0.20, 0.40, "Concreto")
    for fn in (lambda: E.criar_pilar(m.s, m.h, geop(m, tipo=tv)), lambda: E.criar_pilar(m.s, m.h, geop(m, tipo=tp, largura=0.30)),
               lambda: E.criar_pilar(m.s, m.h, geop(m, forma="circular", tipo=tp)), lambda: E.criar_viga(m.s, m.h, geov(m, tipo=tp)),
               lambda: E.criar_viga(m.s, m.h, geov(m, tipo=tv, largura=0.30)), lambda: E.criar_viga(m.s, m.h, geov(m, tipo=bt.GlobalId))):
        _recusa(m, fn, True)


@pytest.mark.parametrize("ruim", RUINS)
def test_criar_tipo_recusa_texto(novo, ruim):
    E, m = _es(), novo(casa_ok(), 1000)
    for fn in (lambda: E.criar_tipo_pilar(m.s, m.h, ruim, "retangular", "Concreto", largura=0.2, profundidade=0.2),
               lambda: E.criar_tipo_pilar(m.s, m.h, "Ok", "retangular", ruim, largura=0.2, profundidade=0.2),
               lambda: E.criar_tipo_viga(m.s, m.h, ruim, 0.2, 0.4, "Concreto"), lambda: E.criar_tipo_viga(m.s, m.h, "OkV", 0.2, 0.4, ruim)):
        _recusa(m, fn, True)


def test_criar_tipo_recusa_args_e_c6(novo):
    E, m = _es(), novo(casa_ok(), 1000)
    E.criar_tipo_pilar(m.s, m.h, "Dup", "retangular", "Concreto", largura=0.25, profundidade=0.40)
    E.criar_tipo_viga(m.s, m.h, "DupV", 0.20, 0.40, "Concreto")
    for fn in (lambda: E.criar_tipo_pilar(m.s, m.h, " Dup ", "circular", "Concreto", diametro=0.3), lambda: E.criar_tipo_pilar(m.s, m.h, "X", "oval", "Concreto", largura=0.2, profundidade=0.2),
               lambda: E.criar_tipo_pilar(m.s, m.h, "X", "retangular", "Concreto", largura=0.2, profundidade=0.2, diametro=0.2), lambda: E.criar_tipo_pilar(m.s, m.h, "X", "circular", "Concreto", diametro=0.04),
               lambda: E.criar_tipo_viga(m.s, m.h, " DupV ", 0.25, 0.40, "Concreto"), lambda: E.criar_tipo_viga(m.s, m.h, "XV", 0.04, 0.40, "Concreto"), lambda: E.criar_tipo_viga(m.s, m.h, "XV", 0.20, 5.01, "Concreto")):
        _recusa(m, fn, True)
    # C6 entrou: topo_preso/vincular_nivel válidos passam (oráculo c6); topo preso sem nível acima continua recusado antes da transação
    _recusa(m, lambda: E.criar_pilar(m.s, m.h, geop(m, "Cobertura"), topo_preso=True), True)


def test_fabrica_nome_ocupado_msg_propria(novo):
    E, m = _es(), novo(casa_ok(), 1000)
    E.criar_tipo_pilar(m.s, m.h, "OcupP", "retangular", "Concreto", largura=0.20, profundidade=0.20)
    E.criar_tipo_viga(m.s, m.h, "OcupV", 0.15, 0.30, "Concreto")
    ep = _recusa(m, lambda: E.criar_pilar(m.s, m.h, geop(m), fabrica=(" OcupP ", "Concreto")), True)
    sp = _recusa(m, lambda: E.criar_pilar(m.s, m.h, geop(m), fabrica=None), True)
    ev = _recusa(m, lambda: E.criar_viga(m.s, m.h, geov(m), fabrica=(" OcupV ", "Concreto")), True)
    sv = _recusa(m, lambda: E.criar_viga(m.s, m.h, geov(m), fabrica=None), True)
    assert str(ep) != str(sp) and str(ev) != str(sv)


@pytest.mark.parametrize("caso", ["edificio", "sem_posicao", "singular", "inclinado", "espelhado", "grid_placement"])
def test_niveis_invalidos(novo, monkeypatch, caso):
    import ifcopenshell.util.placement as U
    E, f = _es(), casa_ok()
    n = nivel(f, "Térreo")
    a2p = lambda z, x: f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0., 0., 0.)), f.createIfcDirection(z), f.createIfcDirection(x))
    if caso == "sem_posicao":
        n.ObjectPlacement = None
    elif caso in ("singular", "inclinado"):
        n.ObjectPlacement.RelativePlacement = a2p((0., 0., 1.) if caso == "singular" else (0., 1., 0.), (0., 0., 1.) if caso == "singular" else (1., 0., 0.))
    elif caso == "espelhado":
        monkeypatch.setattr(U, "get_local_placement", lambda p: numpy.diag([1., -1., 1., 1.]))
    elif caso == "grid_placement":
        gr = f.create_entity("IfcGrid", GlobalId=ifcopenshell.guid.new(), **V._kw(f))
        ax = lambda t, p: f.createIfcGridAxis(t, f.createIfcPolyline([f.createIfcCartesianPoint((0., 0.)), f.createIfcCartesianPoint(p)]), True)
        gr.UAxes, gr.VAxes = [ax("A", (1e4, 0.))], [ax("1", (0., 1e4))]
        gr.ObjectPlacement = f.createIfcLocalPlacement(None, a2p((0., 0., 1.), (1., 0., 0.)))
        n.ObjectPlacement = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection([gr.UAxes[0], gr.VAxes[0]], (0., 0., 0.)), None)
    m, nid = novo(f, 1000), (f.by_type("IfcBuilding")[0].GlobalId if caso == "edificio" else n.GlobalId)
    _recusa(m, lambda: E.criar_pilar(m.s, m.h, geop(m, nivel=nid), fabrica=("P", "Concreto")), True)
    _recusa(m, lambda: E.criar_viga(m.s, m.h, geov(m, nivel=nid), fabrica=("V", "Concreto")), True)


def test_altura_minuscula_e_geo_invalido(novo):
    E, m = _es(), novo(casa_ok("IFC4", "METRE"), 1)
    _recusa(m, lambda: E.criar_pilar(m.s, m.h, geop(m, altura=1e-7), fabrica=("P", "Concreto")), True)
    for g in (None, ("a",), {"nivel": 1}, object(), geov(m)):
        _recusa(m, lambda g=g: E.criar_pilar(m.s, m.h, g, fabrica=("P", "Concreto")), True)
    for g in (None, ("a",), {"nivel": 1}, object(), geop(m)):
        _recusa(m, lambda g=g: E.criar_viga(m.s, m.h, g, fabrica=("V", "Concreto")), True)
    assert E.ler_pilar(m.f, E.criar_pilar(m.s, m.h, geop(m, altura=0.01), fabrica=("P", "Concreto"))).altura == pytest.approx(0.01)


@pytest.mark.parametrize("k,un", [(1000, "MILLIMETRE"), (1, "METRE")])
def test_limites_aceitos(novo, k, un):
    E, m = _es(), novo(casa_ok("IFC4", un), k)
    p = E.ler_pilar(m.f, E.criar_pilar(m.s, m.h, geop(m, ponto=(-M, M), base=-1000., altura=100., largura=0.05, profundidade=5., rotacao=-math.pi / 2),
                                        fabrica=(" " + "Á" * 255 + " ", "Cerâmica ç")))
    assert p.ponto == pytest.approx((-M, M)) and p.rotacao == pytest.approx(1.5 * math.pi, abs=1e-6)
    p2 = E.ler_pilar(m.f, E.criar_pilar(m.s, m.h, geop(m, forma="circular", diametro=5., base=1000., rotacao=2 * math.pi), fabrica=("C", "y" * 255)))
    p3 = E.ler_pilar(m.f, E.criar_pilar(m.s, m.h, geop(m, rotacao=2 * math.pi - 1e-13), fabrica=("C2", "Aço")))
    assert p2.diametro == pytest.approx(5.0) and p2.rotacao == 0.0 and p3.rotacao == 0.0
    v = E.ler_viga(m.f, E.criar_viga(m.s, m.h, geov(m, p1=(0., -M), p2=(0.01, -M), deslocamento=1000., largura=0.05, altura=5.), fabrica=("Viga ç", "Aço")))
    assert v.p2[0] == pytest.approx(0.01) and v.deslocamento == pytest.approx(1000.0) and not m.h._quebrado


def test_ler_recusa_invalido_sem_alterar(novo):
    E, f = _es(), casa_ok()
    solto = f.create_entity("IfcColumn", GlobalId=ifcopenshell.guid.new())
    m = novo(f, 1000)
    col, beam = f.by_guid(E.criar_pilar(m.s, m.h, geop(m), fabrica=("P", "Concreto"))), f.by_guid(E.criar_viga(m.s, m.h, geov(m), fabrica=("V", "Concreto")))
    for gid in ("0" * 22, nivel(f, "Térreo").GlobalId, solto.GlobalId, beam.GlobalId):
        _recusa(m, lambda g=gid: E.ler_pilar(m.f, g))
    for gid in ("0" * 22, nivel(f, "Térreo").GlobalId, solto.GlobalId, col.GlobalId):
        _recusa(m, lambda g=gid: E.ler_viga(m.f, g))
    with m.s.escrever(espera=0.2) as esc, m.h.transacao(esc, rotulo="estragar"):
        col.Representation.Representations = [r for r in col.Representation.Representations if r.RepresentationIdentifier != "Body"]
        beam.ObjectPlacement.RelativePlacement.Location = m.f.createIfcCartesianPoint((1000., 2000.))
    _recusa(m, lambda: E.ler_pilar(m.f, col.GlobalId))
    _recusa(m, lambda: E.ler_viga(m.f, beam.GlobalId))
