# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04c, cartão B (Opus; só o Opus edita): gatilhos e "não juntar". API e regras: docstring de test_f2_s04c_oraculo."""
import math

import numpy as np
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import edicao as ED
from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, H, L_15, X_SEG, _abrir, _corpo, _eixo, _hist, _igual, _rels, _ret, _sao, _une, _w


def _ju():
    import openbim_app.juncoes as J  # hoje: ModuleNotFoundError
    return J


@pytest.mark.parametrize("qual,ponta", [("b", "inicio"), ("a", "fim")])
def test_caso17_nao_juntar_numa_ponta_volta_as_duas_ao_desenhado(novo, qual, ponta):  # noqa: F811
    J, x = _ju(), _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    f1, g = x.foto(), {"a": a, "b": b}[qual]
    assert J.nao_juntar(x.s, x.h, g, ponta) is not None
    _igual(_corpo(x, a), _ret(*A))
    _igual(_corpo(x, b), _ret(*B))
    assert _rels(x) == set() and J.pares_unidos(x.f) == set()  # e não vira T
    assert J.bloqueios(x.h._lat, g) == {"inicio": ponta == "inicio", "fim": ponta == "fim", "meio": False}
    f2 = x.foto()
    assert J.nao_juntar(x.s, x.h, g, ponta) is None and R.diferencas(x.foto(), f2) == []
    _sao(x)
    assert _hist(x) and R.diferencas(x.foto(), f1) == []  # um passo só
    assert _hist(x, refazer=True)
    ED.mover(x.s, x.h, [b], (0.02, 0.0, 0.0))  # a marca vale depois de mexer
    assert _rels(x) == set()
    J.nao_juntar(x.s, x.h, g, ponta, bloquear=False)
    assert _rels(x) == {(a, "ATEND", b, "ATSTART")}
    assert J.bloqueios(x.h._lat, g) == {"inicio": False, "fim": False, "meio": False}


def test_nao_juntar_vale_so_naquela_ponta(novo):  # noqa: F811
    J, x = _ju(), _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    J.nao_juntar(x.s, x.h, a, "fim")
    c = _w(x, ((0.0, 0.0), (0.0, -3.0)))
    t = _w(x, ((2.0, -3.0), (2.0, 0.0)))  # chega no meio de `a`
    assert _rels(x) == {(a, "ATSTART", c, "ATSTART"), (a, "ATPATH", t, "ATEND")}
    _igual(_corpo(x, b), _ret(*B))


def test_caixa_desligada_nao_junta_nem_depois_de_mover(novo):  # noqa: F811
    J, x = _ju(), _abrir(novo)
    a = _w(x, A)
    b = _w(x, B, juntar=False)
    cruz = _w(x, ((2.0, 1.0), (2.0, -1.0)), juntar=False)
    assert J.bloqueios(x.h._lat, b) == {"inicio": True, "fim": True, "meio": True}
    ED.mover(x.s, x.h, [b, cruz], (0.02, 0.0, 0.0))
    assert _rels(x) == set()
    _igual(_corpo(x, a), _ret(*A))
    c = _w(x, ((0.0, 0.0), (0.0, -3.0)))  # controle: a ligada segue juntando
    assert _rels(x) == {(a, "ATSTART", c, "ATSTART")}


def _mover_pa(x, g, v):
    return PA.mover(x.s, x.h, [g], v)


def _mover_ed(x, g, v):
    return ED.mover(x.s, x.h, [g], v)


@pytest.mark.parametrize("mover", [_mover_pa, _mover_ed])
def test_caso18_mover_desfaz_a_junta_e_voltar_refaz(novo, mover):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    f1 = x.foto()
    mover(x, b, (0.6, 0.0, 0.0))
    _igual(_corpo(x, a), _ret(*A), "a 1ª volta à ponta desenhada")
    _igual(_corpo(x, b), _ret((4.6, 0), (4.6, -3)))
    assert _rels(x) == set()
    _sao(x)
    assert _hist(x) and R.diferencas(x.foto(), f1) == []
    assert _hist(x, refazer=True)
    mover(x, b, (-0.6, 0.0, 0.0))
    _une(x, (a, b), L_15)
    assert _rels(x) == {(a, "ATEND", b, "ATSTART")}


def test_mover_as_duas_juntas_mantem_a_mesma_relacao(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    [r] = [r.GlobalId for r in x.f.by_type("IfcRelConnectsPathElements")]
    ED.mover(x.s, x.h, [a, b], (1.0, 2.0, 0.0))
    _une(x, (a, b), [(px + 1, py + 2) for px, py in L_15])
    assert [q.GlobalId for q in x.f.by_type("IfcRelConnectsPathElements")] == [r]


def test_alca_estica_e_o_canto_segue_junto(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    f1 = x.foto()
    ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (5.0, 0.0))  # `b` acompanha: (5, 0) a (4, -3)
    u = np.array((-1.0, -3.0)) / math.sqrt(10)
    n = np.array((-u[1], u[0])) * H  # face de fora (+x)
    corte = lambda p, y: (p[0] + u[0] * (y - p[1]) / u[1], y)  # noqa: E731
    p, q = np.array((5.0, 0.0)), np.array((4.0, -3.0))
    _une(x, (a, b), [(0, H), corte(p + n, H), q + n, q - n, corte(p - n, -H), (0, -H)])
    _eixo(x, b, (5.0, 0.0), (4.0, -3.0))
    _sao(x)
    assert _hist(x) and R.diferencas(x.foto(), f1) == []


def test_alca_leva_a_ponta_ate_outra_parede_e_junta(novo):  # noqa: F811
    x = _abrir(novo)
    c, a = _w(x, ((0.0, 0.0), (6.0, 0.0))), _w(x, ((3.0, -3.0), (3.0, -1.0)))
    assert _rels(x) == set()
    ED.mover_pontas(x.s, x.h, a, (3.0, -3.0), (3.0, -0.12))
    assert _rels(x) == {(c, "ATPATH", a, "ATEND")}
    assert _corpo(x, a).bounds == pytest.approx((3 - H, -3, 3 + H, -H), abs=1e-6)


@pytest.mark.parametrize("caso", ["L", "T", "X", "tres"])
def test_apagar_devolve_as_outras_ao_desenhado(novo, caso):  # noqa: F811
    x = _abrir(novo)
    segs, sai = {"L": ((A, B), 0), "T": ((((0.0, 0.0), (6.0, 0.0)), ((3.0, -3.0), (3.0, 0.0))), 0), "X": (X_SEG, 0),
                 "tres": ((((0.0, 0.0), (3.0, 0.0)), ((3.0, 0.0), (6.0, 0.0)), ((3.0, 0.0), (3.0, -3.0))), 2)}[caso]
    gs = [_w(x, s) for s in segs]
    n, f1 = len(_rels(x)), x.foto()
    assert n == (3 if caso == "tres" else 1)
    ED.apagar(x.s, x.h, [gs[sai]])
    assert len(_rels(x)) == (1 if caso == "tres" else 0)
    for i, (g, s) in enumerate(zip(gs, segs)):
        if i != sai:
            _igual(_corpo(x, g), _ret(*s))
    _sao(x)
    assert _hist(x) and R.diferencas(x.foto(), f1) == []


def test_apagar_leva_a_marca_de_nao_juntar(novo):  # noqa: F811
    J, x = _ju(), _abrir(novo)
    a = _w(x, A)
    J.nao_juntar(x.s, x.h, a, "fim")
    assert x.h._lat.ids("juncoes")
    ED.apagar(x.s, x.h, [a])
    assert not x.h._lat.ids("juncoes")


def test_edicoes_de_uma_parede_junta_refazem_a_junta(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    t25 = PA.criar_tipo(x.s, x.h, "Parede 25", 0.25, "Alvenaria")
    PA.mudar(x.s, x.h, b, tipo=t25)  # vira o caso 3
    _une(x, (a, b), [(0, H), (4.125, H), (4.125, -3), (3.875, -3), (3.875, -H), (0, -H)])
    assert _rels(x) == {(b, "ATSTART", a, "ATEND")}
    PA.editar_tipo(x.s, x.h, t25, "Parede 25", 0.15, "Alvenaria")  # volta ao caso 1
    _une(x, (a, b), L_15)
    assert _rels(x) == {(a, "ATEND", b, "ATSTART")}
    PA.mudar(x.s, x.h, a, altura=2.5)
    _une(x, (a, b), L_15)
    ED.redimensionar_parede(x.s, x.h, a, 3.0)  # a ponta sai do canto
    assert _rels(x) == set()
    _igual(_corpo(x, b), _ret(*B))
    ED.aparar_estender(x.s, x.h, a, (1.0, 0.0), b, (4.0, -2.0))
    _une(x, (a, b), L_15)
    _sao(x)


def test_copiar_e_girar_levam_a_junta(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    antes = {a, b}
    ED.copiar(x.s, x.h, [a, b], (0.0, 10.0, 0.0))
    novas = [w.GlobalId for w in x.f.by_type("IfcWall") if w.GlobalId not in antes]
    _une(x, novas, [(px, py + 10) for px, py in L_15])
    assert len(_rels(x)) == 2 and len({r.GlobalId for r in x.f.by_type("IfcRelConnectsPathElements")}) == 2
    ED.girar(x.s, x.h, [a, b], (0.0, 0.0), math.pi / 2)
    _une(x, (a, b), [(-py, px) for px, py in L_15])
    _sao(x)


def test_espelhar_leva_a_junta(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    ED.espelhar(x.s, x.h, [a, b], (0.0, 0.0), (0.0, 1.0))
    _une(x, (a, b), [(-px, py) for px, py in L_15])
    assert len(_rels(x)) == 1
    _sao(x)


def test_alinhar_desfaz_e_refaz_a_junta(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    ED.alinhar(x.s, x.h, b, ((5.0, -1.0), (5.0, 1.0)))
    assert _rels(x) == set()
    _igual(_corpo(x, a), _ret(*A))
    ED.alinhar(x.s, x.h, b, ((4.0, -1.0), (4.0, 1.0)))
    assert _rels(x) == {(a, "ATEND", b, "ATSTART")}
    _une(x, (a, b), L_15)


@pytest.mark.parametrize("como", ["copiar", "espelhar"])
def test_copia_leva_a_marca_de_nao_juntar(novo, como):  # noqa: F811
    J, x = _ju(), _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    J.nao_juntar(x.s, x.h, b, "inicio")
    if como == "copiar":
        ED.copiar(x.s, x.h, [a, b], (0.0, 10.0, 0.0))
    else:
        ED.espelhar(x.s, x.h, [a, b], (0.0, 10.0), (1.0, 10.0), copiar=True)
    novas = [w.GlobalId for w in x.f.by_type("IfcWall") if w.GlobalId not in (a, b)]
    assert len(novas) == 2 and _rels(x) == set()
    livre = {"inicio": False, "fim": False, "meio": False}
    assert [J.bloqueios(x.h._lat, g) for g in novas if J.bloqueios(x.h._lat, g) != livre] == [{**livre, "inicio": True}]
