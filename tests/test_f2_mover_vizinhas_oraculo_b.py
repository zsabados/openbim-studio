# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2 mover vizinhas, parte 2 (Opus; só o Opus edita): várias movidas, travada, portas, piso, o que não muda e tela. Regra na parte 1.
No fim, os casos da revisão do PR 245."""
import math

import ifcopenshell.util.placement as U
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import edicao as ED
from openbim_app import esquadrias as ES
from openbim_app import forros as FO
from openbim_app import pisos as PI
from test_f2_mover_vizinhas_oraculo import AMBOS, C, S, _ed, _recusa
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_alcas import _porta, _travar
from test_f2_s04c_oraculo import A, B, ESQ, _abrir, _corpo, _eixo, _hist, _igual, _rels, _sao, _w
from test_f2_s05_m2a_oraculo import LAJE, _caixa, _casa_2_comodos, _niveis
from test_f2_v2d_c10b_oraculo import cena, eixo, erros, esperar, parede, passos  # noqa: F401  (cena, erros = fixtures)


def _mundo(x, g):  # origem da peça no mundo, em metros
    return tuple(U.get_local_placement(x.f.by_guid(g).ObjectPlacement)[:2, 3] / x.k)


# --- várias movidas juntas ---
@AMBOS
def test_varias_movidas_a_do_meio_leva_as_duas_pontas(novo, mover):  # noqa: F811
    x = _abrir(novo)
    cantos = [(0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)]
    sul, leste, norte, oeste = (_w(x, (cantos[i], cantos[(i + 1) % 4])) for i in range(4))
    meio = _w(x, ((2.0, 0.0), (2.0, 3.0)))
    rels = _rels(x)
    mover(x, [sul, norte], (0.0, 1.0))  # vizinhas entre duas movidas: andam inteiras
    _eixo(x, leste, (4, 1), (4, 4))
    _eixo(x, oeste, (0, 4), (0, 1))
    _eixo(x, meio, (2, 1), (2, 4))
    assert _rels(x) == rels
    mover(x, [sul, leste], (1.0, -1.0))  # movida não estica: só a que ficou, uma vez por ponta
    _eixo(x, sul, (1, 0), (5, 0))
    _eixo(x, leste, (5, 0), (5, 3))
    _eixo(x, norte, (5, 3), (0, 4))
    _eixo(x, oeste, (0, 4), (1, 0))
    _eixo(x, meio, (2, 0), (2, 4))  # T no sul, que andou; a ponta de cima fica
    _sao(x)


# --- travada ---
@AMBOS
def test_vizinha_travada_fica_e_as_outras_seguem(novo, mover):  # noqa: F811
    x = _abrir(novo)
    a, b, c = _w(x, A), _w(x, B), _w(x, C)
    _travar(x.s, x.h, b)
    antes = _corpo(x, b)
    assert mover(x, [a], (0.0, 1.0)) is not None
    _igual(_corpo(x, b), antes)
    _eixo(x, c, (0, -3), (0, 1))


@AMBOS
def test_movida_travada_anda_como_hoje(novo, mover):  # noqa: F811  GUARDA
    x = _abrir(novo)
    a = _w(x, A)
    _travar(x.s, x.h, a)
    p = _mundo(x, a)
    assert mover(x, [a], (0.0, 1.0)) is not None
    assert _mundo(x, a) == pytest.approx((p[0], p[1] + 1), abs=1e-6)


# --- portas e janelas ---
@pytest.mark.parametrize("esq,un,k", [ESQ[0], ESQ[3]])
@AMBOS
def test_porta_da_vizinha_fica_no_lugar_e_a_da_movida_vai_junto(novo, mover, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b, c = _w(x, A), _w(x, B), _w(x, C)
    pa, pb, pc = _porta(x, a, 2.0), _porta(x, b, 1.5), _porta(x, c, 1.5)  # em b mexe p1; em c, p2
    antes = {p: _mundo(x, p) for p in (pa, pb, pc)}
    mover(x, [a], (0.0, 1.0))
    _eixo(x, b, (4, 1), (4, -3))
    assert _mundo(x, pb) == pytest.approx(antes[pb], abs=1e-6)
    assert _mundo(x, pc) == pytest.approx(antes[pc], abs=1e-6)
    assert _mundo(x, pa) == pytest.approx((antes[pa][0], antes[pa][1] + 1), abs=1e-6)
    assert ES.ler(x.f, pb).pos_m == pytest.approx(2.5, abs=1e-6) and ES.ler(x.f, pc).pos_m == pytest.approx(1.5, abs=1e-6)
    _sao(x)


@AMBOS
def test_porta_que_nao_cabe_na_vizinha_recusa_tudo(novo, mover):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    _porta(x, b, 1.0)
    _recusa(x, mover, [a], (0.0, -1.0), "porta ou janela")


def test_porta_da_vizinha_escolhida_junto_desliza(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    p = _porta(x, b, 1.5)
    x0, y0 = _mundo(x, p)
    _ed(x, [a, p], (0.0, 1.0))
    _eixo(x, b, (4, 1), (4, -3))
    assert _mundo(x, p) == pytest.approx((x0, y0 + 1), abs=1e-6)
    _sao(x)


# --- piso e forro ---
@pytest.mark.parametrize("esq,un", [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")])
@AMBOS
def test_piso_e_forro_dos_dois_comodos_acompanham(novo, mover, esq, un):  # noqa: F811
    x, n0, _tp, ws = _casa_2_comodos(novo, esq, un)
    tl = PI.criar_tipo(x.s, x.h, "Laje", [LAJE])
    pecas = []
    for px in (1.5, 4.5):
        reg, lig = PI.regiao_por_paredes(x.f, n0, (px, 1.5), "face_interna")
        vin = PI.Vinculo("face_interna", lig, ())
        pecas.append((PI, PI.criar(x.s, x.h, PI.GeoPiso(n0, (reg,), 0.0, tl, False), vinculo=vin)))
        pecas.append((FO, FO.criar(x.s, x.h, FO.GeoForro(n0, (reg,), 2.6, None), vinculo=vin,
                                   fabrica=(f"Gesso {px}", (("Gesso", 0.0125, "acabamento"),)))))
    antes = x.foto()

    def caixas():
        assert not any(M.solto(x.h, g) for M, g in pecas), "piso ou forro soltou"
        return [_caixa(M.ler(x.f, g).regioes[0].contorno) for M, g in pecas]

    mover(x, [ws[0]], (0.0, -0.5))  # sul para fora: estica leste, oeste e a do meio (T)
    esq_, dir_ = (0.075, -0.425, 2.925, 2.925), (3.075, -0.425, 5.925, 2.925)
    for c, e in zip(caixas(), (esq_, esq_, dir_, dir_)):
        assert c == pytest.approx(e, abs=1e-6)
    assert _hist(x) and R.diferencas(x.foto(), antes) == []
    mover(x, [ws[1]], (0.5, 0.0))  # leste para fora
    assert caixas()[2] == pytest.approx((3.075, 0.075, 6.425, 2.925), abs=1e-6)


# --- o que não muda ---
def test_copiar_e_girar_nao_esticam(novo):  # noqa: F811  GUARDA
    x = _abrir(novo)
    a, b, s = _w(x, A), _w(x, B), _w(x, S)
    ED.copiar(x.s, x.h, [a], (0.0, 1.0, 0.0))
    _eixo(x, b, *B)
    _eixo(x, s, *S)
    ED.girar(x.s, x.h, [a], (0.0, 0.0), 30.0)
    _eixo(x, b, *B)
    _eixo(x, s, *S)


# --- tela: MM ---
def test_tela_mm_estica_e_avisa_da_travada(cena, erros):  # noqa: F811
    t = cena
    e, g = parede(t, (4.0, 0.0), (4.0, 3.0)), parede(t, (0.0, 0.0), (0.0, 3.0))
    n0 = passos(t)
    t.w._mover_paredes((t.A,), (0.0, -1.0, 0.0))
    assert passos(t) == n0 + 1
    assert [math.dist(p, q) for p, q in zip(eixo(t, e), ((4, -1), (4, 3)))] == pytest.approx([0, 0], abs=1e-6)
    assert not any("travada" in m for m in t.avisos)
    assert t.w.aguardar_3d(15.0)
    esperar(t, t.lig)
    _travar(t.w.projeto.sessao, t.w.projeto.historico, e)
    t.avisos.clear()
    t.w._mover_paredes((t.A,), (0.0, -1.0, 0.0))
    assert [math.dist(p, q) for p, q in zip(eixo(t, g), ((0, -2), (0, 3)))] == pytest.approx([0, 0], abs=1e-6)
    assert any("travada" in m for m in t.avisos)
    t.avisos.clear()
    t.w._mover_paredes((t.A,), (0.0, -1.0, 0.0), desconectar=True)  # pediu para soltar: sem aviso
    assert not any("travada" in m for m in t.avisos)


# --- casos da revisão do PR 245 ---
@pytest.mark.parametrize("alt", [3.0, 6.0])  # com 3 m, andar o dobro já não cabe na parede
@pytest.mark.parametrize("px", [4.0, 2.0])  # ligada às duas movidas por canto ou por T
def test_porta_escolhida_entre_duas_movidas_anda_so_v(novo, px, alt):  # noqa: F811
    x = _abrir(novo)
    sul, norte = _w(x, A), _w(x, ((0.0, alt), (4.0, alt)))
    m = _w(x, ((px, 0.0), (px, alt)))
    p = _porta(x, m, 2.0)
    x0, y0 = _mundo(x, p)
    _ed(x, [sul, norte, p], (0.0, 1.0))
    _eixo(x, m, (px, 1), (px, alt + 1))
    assert _mundo(x, p) == pytest.approx((x0, y0 + 1), abs=1e-6)
    assert ES.ler(x.f, p).pos_m == pytest.approx(2.0, abs=1e-6)
    _sao(x)


def test_porta_desliza_quando_a_vizinha_gira_e_fica_do_mesmo_tamanho(novo):  # noqa: F811
    x = _abrir(novo)
    m = _w(x, ((0.0, 5.0), (-4.0, 5.0)))
    b = _w(x, ((0.0, 5.0), (0.0, 0.0)))
    p = _porta(x, b, 2.5)
    _ed(x, [m, p], (3.0, -1.0))
    _eixo(x, b, (3, 4), (0, 0))  # 3-4-5: continua com 5 m
    assert ES.ler(x.f, p).pos_m == pytest.approx(3.5, abs=1e-6)  # a parte de v ao longo da parede é 1 m


def test_porta_que_desliza_sobre_outra_recusa_tudo(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    _porta(x, b, 0.6)  # fica: centro em y = -0,6
    p = _porta(x, b, 2.0)  # escolhida: iria a y = -1,0; os vãos de 0,80 se cruzam
    _recusa(x, _ed, [a, p], (0.0, 1.0), "porta ou janela")


def test_canto_vence_T_na_mesma_ponta(novo):  # noqa: F811
    x = _abrir(novo)
    m = _w(x, ((0.0, 0.0), (2.0, 0.0)))  # canto com s em (2, 0)
    d = _w(x, ((1.0, 1.0), (3.0, -1.0)))  # passa por (2, 0): s chega nela em T
    s = _w(x, S)
    _ed(x, [m, d], (0.5, 1.0))
    _eixo(x, s, (2, -3), (2.5, 1))  # pelo T seria (2; 1,5), sem inclinar


def test_piso_ligado_so_a_parede_esticada_acompanha(novo):  # noqa: F811
    x = _abrir(novo)
    n0 = _niveis(x.f)[0].GlobalId
    leste = _w(x, ((6.0, 0.0), (6.0, 5.0)))  # passa do cômodo, que acaba em y = 3
    for seg in (((0.0, 0.0), (6.0, 0.0)), ((6.0, 3.0), (0.0, 3.0)), ((0.0, 3.0), (0.0, 0.0))):
        _w(x, seg)
    m = _w(x, ((6.0, 5.0), (9.0, 5.0)))  # só toca a leste, fora do cômodo
    reg, lig = PI.regiao_por_paredes(x.f, n0, (3.0, 1.5), "face_interna")
    assert leste in lig and m not in lig
    tl = PI.criar_tipo(x.s, x.h, "Laje", [LAJE])
    p = PI.criar(x.s, x.h, PI.GeoPiso(n0, (reg,), 0.0, tl, False), vinculo=PI.Vinculo("face_interna", lig, ()))
    _ed(x, [m], (0.1, 0.0))  # a leste inclina: 0,1 em 5 m
    _eixo(x, leste, (6, 0), (6.1, 5))
    assert not PI.solto(x.h, p)
    dir_ = 6 + 0.02 * 2.925 - 0.075 * math.hypot(1, 0.02)  # face interna da leste em y = 2,925
    assert _caixa(PI.ler(x.f, p).regioes[0].contorno) == pytest.approx((0.075, 0.075, dir_, 2.925), abs=1e-6)
