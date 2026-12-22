# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C3: snaps 2D, motor puro `openbim_app.planta2d.snaps2d` (spec 7.1 e 8).
Coordenadas em metros do mundo (x, y); o cursor tambem; `metros_por_px` converte o raio de 10 px.
API fixada em docs/state/reports/F2-V2D/C3-api-oraculo.md. Implementador: nao editar este arquivo."""
import numpy as np
import pytest

TOL = 1e-6
MPP = 0.01  # raio = 10 px = 0,10 m


def _m():
    from openbim_app.planta2d import snaps2d
    return snaps2d


def _peca(aneis=(), arestas=(), eixo=None, outro=False):
    from openbim_app.planta2d.leve import Peca
    ar = np.asarray(arestas, float).reshape(-1, 4)
    return Peca("N0", np.empty((0, 4)), tuple(np.asarray(a, float) for a in aneis), ar,
                (-9.0, -9.0, 9.0, 9.0), outro, False, None if eixo is None else np.asarray(eixo, float))


def _seg(*s):
    return {f"g{i}": _peca(arestas=[x]) for i, x in enumerate(s)}


def _sn(pecas, **kw):
    return _m().SnapsPlanta(pecas, **kw)


def _res(pecas, cursor, mpp=MPP, letra=None, **kw):
    s = _sn(pecas)
    if letra:
        assert s.definir_letra(letra)
    return s.resolver(cursor, mpp, **kw)


def _ap(p, q):
    return p == pytest.approx(q, abs=TOL)


L = _seg((0, 0, 4, 0), (0, 0, 0, 3))  # duas paredes em L, canto em (0, 0)
X = _seg((-1, 0, 3, 0), (0, -1, 0, 3))  # em X, cruzam em (0, 0); meios em (1, 0) e (0, 1)


def test_constantes_e_letras():
    m = _m()
    assert m.RAIO_CAPTURA_PX == 10
    assert m.LETRAS == {"E": "final", "M": "meio", "I": "intersecao", "P": "perpendicular", "C": "centro", "L": "paralelo"}


def test_canto_do_L_a_4px_e_ponto_final_exato():
    r = _res(L, (0.024, 0.032))  # 4 px
    assert r.snap.tipo == "final" and not r.bloqueado
    assert _ap(r.snap.ponto, (0.0, 0.0)) and _ap(r.ponto, (0.0, 0.0))
    assert r.snap.dist_px == pytest.approx(4.0, abs=1e-6)


def test_meio_do_lado_a_4px():
    r = _res(L, (2.0, 0.04))
    assert r.snap.tipo == "meio" and _ap(r.ponto, (2.0, 0.0))


def test_cruzamento_em_X_da_intersecao():
    r = _res(X, (0.03, 0.02))
    assert r.snap.tipo == "intersecao" and _ap(r.ponto, (0.0, 0.0))


def test_extremidade_comum_nao_e_intersecao():
    assert _res(L, (0.0, 0.0), letra="I").bloqueado


def test_sem_snap_ponto_e_o_cursor():
    r = _res(L, (2.0, 1.0))
    assert r.snap is None and not r.bloqueado and _ap(r.ponto, (2.0, 1.0))


def test_aneis_de_corte_e_eixo_sao_fonte():
    anel = [(0, 0), (4, 0), (4, 0.2), (0, 0.2)]  # sem repetir o 1o ponto
    p = {"w": _peca(aneis=[anel], eixo=[(0, 0.1), (4, 0.1)])}
    assert _ap(_res(p, (4.02, 0.2)).ponto, (4.0, 0.2))  # canto do anel
    r = _res(p, (2.0, 0.04), letra="M")  # meio do lado de baixo (2,0) a 4 px; meio do eixo (2,0.1) a 6 px
    assert r.snap.tipo == "meio" and _ap(r.ponto, (2.0, 0.0))
    assert _ap(_res(p, (4.0, 0.1), letra="E").ponto, (4.0, 0.1))  # fim do eixo
    assert _res(p, (2.0, 0.2), letra="E").bloqueado  # meio do lado de cima nao vira ponto final (sem vertice falso)


def test_perpendicular_pe_da_perpendicular():
    p = _seg((-2, 0, 8, 0))
    r = _res(p, (2.0, 0.02), inicio=(0.0, 5.0), letra="P")  # cursor longe do pe, perto da parede
    assert r.snap.tipo == "perpendicular" and _ap(r.ponto, (0.0, 0.0))
    r = _res(p, (2.0, 0.02), inicio=(0.0, 5.0))  # sem letra: pe a 2 m do cursor nao puxa (PO, 22/12/2026)
    assert r.snap is None and not r.bloqueado and _ap(r.ponto, (2.0, 0.02))


@pytest.mark.parametrize("ativos", [None, {"final", "intersecao", "meio", "perpendicular"}, {"perpendicular"}])
@pytest.mark.parametrize("mpp,cursor,puxa", [
    (0.01, (0.05, 0.02), True),    # pe a 5,4 px
    (0.01, (0.099, 0.0), True),    # 9,9 px
    (0.01, (0.101, 0.0), False),   # 10,1 px, em cima da parede
    (0.01, (0.08, 0.08), False),   # parede a 8 px, pe a 11,3 px
    (0.02, (0.15, 0.0), True),     # 7,5 px (zoom afastado)
    (0.005, (0.08, 0.0), False),   # 16 px (zoom perto)
])
def test_perpendicular_sem_letra_so_com_o_pe_no_raio(ativos, mpp, cursor, puxa):
    """PO, 22/12/2026: vale o raio de captura ate o pe. Ligar so a perpendicular na barra nao e digitar P."""
    s = _sn(_seg((-2, 0, 8, 0)), ativos=ativos)
    r = s.resolver(cursor, mpp, inicio=(0.0, 5.0))
    assert not r.bloqueado
    if puxa:
        assert r.snap.tipo == "perpendicular" and _ap(r.ponto, (0.0, 0.0))
        assert r.snap.dist_px == pytest.approx(np.hypot(*cursor) / mpp, abs=1e-6)
    else:
        assert r.snap is None and _ap(r.ponto, cursor)
    assert s.definir_letra("P")  # com P o pe vale a qualquer distancia, com o cursor na parede
    assert _ap(s.clique(s.resolver(cursor, mpp, inicio=(0.0, 5.0))), (0.0, 0.0))
    r = s.resolver(cursor, mpp, inicio=(0.0, 5.0))  # P gasto no clique: volta a regra do raio
    assert (r.snap is not None) is puxa


def test_perpendicular_longe_nao_esconde_o_paralelo():
    p = _seg((-2, 0, 8, 0), (10, 5, 12, 0))  # 2o segmento paralelo a (0, 5)-(2, 0)
    r = _res(p, (2.0, 0.02), inicio=(0.0, 5.0))
    assert r.snap.tipo == "paralelo" and np.hypot(r.ponto[0] - 2.0, r.ponto[1] - 0.02) < 0.1


def test_medir_perpendicular_segue_a_mesma_regra():
    from openbim_app.planta2d.ferramentas import SnapsMedir2D
    s = SnapsMedir2D(_seg((-2, 0, 8, 0)))
    assert _ap(s.resolver((2.0, 0.02), MPP, inicio=(0.0, 5.0)).ponto, (2.0, 0.02))
    assert _ap(s.resolver((0.05, 0.02), MPP, inicio=(0.0, 5.0)).ponto, (0.0, 0.0))
    assert s.definir_letra("P") and _ap(s.resolver((2.0, 0.02), MPP, inicio=(0.0, 5.0)).ponto, (0.0, 0.0))


def test_perpendicular_sem_inicio_nao_existe():
    p = _seg((-2, 0, 8, 0))
    assert _res(p, (2.0, 0.02)).snap is None
    assert _res(p, (2.0, 0.02), letra="P").bloqueado


def test_perpendicular_pe_fora_do_segmento_nao_vale():
    assert _res(_seg((-2, 0, 8, 0)), (2.0, 0.02), inicio=(20.0, 5.0), letra="P").bloqueado


def test_perpendicular_exige_cursor_perto_do_segmento():
    assert _res(_seg((-2, 0, 8, 0)), (2.0, 0.5), inicio=(0.0, 5.0), letra="P").bloqueado


def test_prioridade_final_depois_interseccao_depois_meio_depois_perpendicular():
    curto = _seg((0, 0, 0.1, 0))  # vertices a 4 e 6 px, meio a 1 px do cursor
    r = _res(curto, (0.04, 0.0))
    assert r.snap.tipo == "final" and _ap(r.ponto, (0.0, 0.0))
    cruz = _seg((-1, 0, 1, 0), (0, -1, 0, 1))  # meios coincidem com o cruzamento
    assert _res(cruz, (0.0, 0.01)).snap.tipo == "intersecao"
    r = _res(_seg((-2, 0, 2, 0)), (0.0, 0.03), inicio=(0.0, 5.0))  # pe coincide com o meio
    assert r.snap.tipo == "meio" and _ap(r.ponto, (0.0, 0.0))


def test_mesmo_tipo_escolhe_o_mais_perto():
    r = _res(_seg((0, 0, 0.1, 0)), (0.07, 0.0))
    assert _ap(r.ponto, (0.1, 0.0))


def test_candidatos_ordenados_por_prioridade_e_distancia():
    c = _m().candidatos(_seg((0, 0, 0.1, 0)), (0.04, 0.0), MPP)
    assert [(x.tipo, tuple(round(v, 6) for v in x.ponto)) for x in c] == [
        ("final", (0.0, 0.0)), ("final", (0.1, 0.0)), ("meio", (0.05, 0.0))]
    assert _m().candidatos({}, (0.0, 0.0), MPP) == []


def test_letra_M_com_canto_e_meio_perto_da_meio():
    curto = _seg((0, 0, 0.1, 0))
    r = _res(curto, (0.04, 0.0), letra="M")
    assert r.snap.tipo == "meio" and _ap(r.ponto, (0.05, 0.0))
    assert _ap(_res(curto, (0.04, 0.0), letra="m").ponto, (0.05, 0.0))  # minuscula vale


def test_letra_I_sem_interseccao_bloqueia():
    r = _res(L, (0.0, 0.0), letra="I")
    assert r.bloqueado and r.snap is None and r.ponto is None


def test_letra_E_perto_so_do_meio_bloqueia():
    assert _res(L, (2.0, 0.0), letra="E").bloqueado


def test_letra_invalida_recusada():
    s = _sn(L)
    assert s.definir_letra("Z") is False and s.letra is None


def test_letra_some_depois_do_clique_valido_e_fica_se_bloqueado():
    s = _sn(L)
    s.definir_letra("M")
    assert s.letra == "M"
    r = s.resolver((0.0, 0.0), MPP)  # perto so do canto
    assert r.bloqueado and s.clique(r) is None and s.letra == "M"  # clique nao acontece, letra fica
    r = s.resolver((2.0, 0.03), MPP)
    assert _ap(s.clique(r), (2.0, 0.0)) and s.letra is None
    r = s.resolver((0.01, 0.01), MPP)  # sem letra: volta ao padrao (final)
    assert r.snap.tipo == "final"


def test_esc_limpa_a_letra():
    s = _sn(L)
    s.definir_letra("E")
    s.limpar_letra()
    assert s.letra is None


def test_clique_sem_letra_devolve_o_ponto_resolvido():
    s = _sn(L)
    assert _ap(s.clique(s.resolver((2.0, 1.0), MPP)), (2.0, 1.0))


def test_shift_trava_horizontal_e_vertical():
    assert _ap(_res({}, (5.0, 0.3), inicio=(0.0, 0.0), shift=True).ponto, (5.0, 0.0))
    assert _ap(_res({}, (0.2, 4.0), inicio=(0.0, 0.0), shift=True).ponto, (0.0, 4.0))
    assert _ap(_res({}, (-3.0, 1.0), inicio=(1.0, 2.0), shift=True).ponto, (-3.0, 2.0))  # inicio fora da origem
    assert _ap(_res({}, (2.0, 2.0), inicio=(0.0, 0.0), shift=True).ponto, (2.0, 0.0))  # empate: horizontal


def test_shift_sem_inicio_nao_trava():
    assert _ap(_res({}, (5.0, 0.3), shift=True).ponto, (5.0, 0.3))


def test_shift_com_snap_projeta_na_reta_travada():
    p = _seg((5.03, 0.08, 5.03, 3.0))  # canto em (5.03, 0.08), cursor a 5 px dele
    r = _res(p, (5.0, 0.04), inicio=(0.0, 0.0), shift=True)
    assert r.snap.tipo == "final" and _ap(r.snap.ponto, (5.03, 0.08))  # o snap em si nao e movido
    assert _ap(r.ponto, (5.03, 0.0))  # ponto projetado na horizontal do inicio
    p = _seg((0.08, 4.03, 3.0, 4.03))
    assert _ap(_res(p, (0.04, 4.0), inicio=(0.0, 0.0), shift=True).ponto, (0.0, 4.03))


def test_shift_com_letra_bloqueada_continua_bloqueado():
    assert _res(L, (2.0, 1.0), letra="I", inicio=(0.0, 0.0), shift=True).bloqueado


def test_peca_esmaecida_de_outro_nivel_da_snap():
    p = {"g": _peca(arestas=[(0, 0, 4, 0)], outro=True)}
    assert _ap(_res(p, (0.03, 0.02)).ponto, (0.0, 0.0)) and _res(p, (0.03, 0.02)).snap.tipo == "final"


def test_peca_oculta_nao_da_snap_e_volta_ao_reexibir():
    s = _sn(L, ocultos={"g0", "g1"})
    r = s.resolver((0.03, 0.02), MPP)
    assert r.snap is None and _ap(r.ponto, (0.03, 0.02))
    s.ocultos = {"g1"}  # atributo publico, editavel
    r = s.resolver((2.0, 0.03), MPP)  # g0 (horizontal) volta
    assert r.snap.tipo == "meio"
    assert s.resolver((0.0, 1.5), MPP).snap is None  # g1 (vertical) segue oculta, nem meio


def test_oculta_nao_participa_da_interseccao():
    assert _res(X, (0.0, 0.0), letra="I").snap.tipo == "intersecao"
    s = _sn(X, ocultos={"g1"})
    s.definir_letra("I")
    assert s.resolver((0.0, 0.0), MPP).bloqueado


@pytest.mark.parametrize("mpp,cursor,esperado", [
    (0.01, (0.08, 0.0), True),   # 8 px
    (0.01, (0.15, 0.0), False),  # 15 px
    (0.02, (0.15, 0.0), True),   # 7,5 px (zoom afastado)
    (0.02, (0.30, 0.0), False),  # 15 px
    (0.005, (0.04, 0.0), True),  # 8 px (zoom perto)
    (0.005, (0.08, 0.0), False),  # 16 px
])
def test_raio_de_10px_depende_do_zoom(mpp, cursor, esperado):
    r = _res(_seg((0, 0, 40, 0)), cursor, mpp=mpp)  # so o vertice (0,0) esta ao alcance
    assert (r.snap is not None) is esperado
    if esperado:
        assert _ap(r.ponto, (0.0, 0.0)) and r.snap.dist_px == pytest.approx(cursor[0] / mpp, abs=1e-6)

