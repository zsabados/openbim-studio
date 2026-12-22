# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S05 M2b: C5b (ganchos paredes/edicao/niveis, D2), C6a (mover/edicao.mover) e C6b (juntar/dividir)."""
import ifcopenshell.util.placement as U
import pytest
import s05_conteudo_aux as R
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import LAJE, _caixa, _casa_2_comodos, _niveis, _pa, _pi


def test_c5b_ganchos_paredes_edicao_d2_e_niveis(novo):
    P, PA = _pi(), _pa()
    from openbim_app import edicao, niveis
    x, n0, tp_w, ws = _casa_2_comodos(novo)
    t_laje = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    reg1, lig1 = P.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    reg_e, lig_e = P.regiao_por_paredes(x.f, n0, (1.5, 1.5), "eixo")
    g_fi = P.criar(x.s, x.h, P.GeoPiso(n0, (reg1,), 0.0, t_laje, False), vinculo=P.Vinculo("face_interna", lig1, ()))
    g_ex = P.criar(x.s, x.h, P.GeoPiso(n0, (reg_e,), 0.0, t_laje, False), vinculo=P.Vinculo("eixo", lig_e, ()))
    # paredes.editar_tipo (espessura 0.15 -> 0.25): face_interna encolhe 5 cm por lado, eixo fica parado
    PA.editar_tipo(x.s, x.h, tp_w, "Alv 25", 0.25, "Alvenaria")
    assert _caixa(P.ler(x.f, g_fi).regioes[0].contorno) == pytest.approx((0.125, 0.125, 2.875, 2.875), abs=1e-6)
    assert _caixa(P.ler(x.f, g_ex).regioes[0].contorno) == pytest.approx((0.0, 0.0, 3.0, 3.0), abs=1e-6)
    # D2: apagar parede ligada congela forma, marca solto=True e retorna em res.soltos; Ctrl+Z restaura
    foto_antes_ap = x.foto()
    antes_c = P.ler(x.f, g_fi).regioes[0].contorno
    res = edicao.apagar(x.s, x.h, [ws[3]])
    assert set(res.soltos) == {g_fi, g_ex}
    assert P.solto(x.h, g_fi) and P.solto(x.h, g_ex)
    assert P.ler(x.f, g_fi).regioes[0].contorno == antes_c
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto_antes_ap) == []
    assert not P.solto(x.h, g_fi)
    # apagar piso remove registro e nao coloca em soltos
    res_p = edicao.apagar(x.s, x.h, [g_ex])
    assert g_ex not in res_p.soltos and P.ler_vinculo(x.h, g_ex) is None
    # niveis.aplicar mudar cota: piso acompanha pelo IFC e vinculo segue intacto
    n1 = _niveis(x.f)[1].GlobalId
    cota1 = U.get_local_placement(x.f.by_guid(n1).ObjectPlacement)[2, 3]
    niveis.aplicar(x.s, x.h, [niveis.MudarCota(n1, cota1 + 200.0, False)])
    assert not P.solto(x.h, g_fi)
    valido(x.f)


def test_c6a_mover_piso_sozinho_e_misto_com_paredes(novo):
    P, PA = _pi(), _pa()
    from openbim_app import edicao
    x, n0, tp_w, ws = _casa_2_comodos(novo)
    t_laje = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    reg1, lig1 = P.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    g1 = P.criar(x.s, x.h, P.GeoPiso(n0, (reg1,), 0.0, t_laje, False), vinculo=P.Vinculo("face_interna", lig1, ()))
    # dz != 0 recusa antes da transacao
    with pytest.raises(P.PisoInvalido):
        P.mover(x.s, x.h, [g1], (1.0, 0.0, 0.5))
    # Mover piso + todas as paredes ligadas: mantem vinculo e desloca sementes sem chamar _regravar
    orig_reg = P.ler(x.f, g1).regioes[0].contorno
    regravou = []
    real_regravar = P._regravar
    P._regravar = lambda *a, **kw: (regravou.append(1), real_regravar(*a, **kw))[1]
    try:
        edicao.mover(x.s, x.h, [g1, *lig1], (2.0, 0.0, 0.0))
    finally:
        P._regravar = real_regravar
    assert regravou == []
    assert P.ler_vinculo(x.h, g1) is not None and not P.solto(x.h, g1)
    cx = _caixa(P.ler(x.f, g1).regioes[0].contorno)
    assert cx[0] == pytest.approx(_caixa(orig_reg)[0] + 2.0, abs=1e-6)
    # Mover piso sozinho solta vinculo
    P.mover(x.s, x.h, [g1], (1.0, 0.0, 0.0))
    assert P.ler_vinculo(x.h, g1) is None
    assert _caixa(P.ler(x.f, g1).regioes[0].contorno)[0] == pytest.approx(_caixa(orig_reg)[0] + 3.0, abs=1e-6)
    valido(x.f)


def test_c6b_juntar_e_dividir(novo):
    P = _pi()
    x, n0, tp_w, ws = _casa_2_comodos(novo)
    t1 = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    t2 = P.criar_tipo(x.s, x.h, "Laje 15", [("Concreto", 0.15, "estrutura")])
    # Juntar 2 comodos face_interna (separados -> 2 regioes, mantem vinculo)
    r1, l1 = P.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
    r2, l2 = P.regiao_por_paredes(x.f, n0, (4.5, 1.5), "face_interna")
    g1 = P.criar(x.s, x.h, P.GeoPiso(n0, (r1,), 0.0, t1, False), vinculo=P.Vinculo("face_interna", l1, ()))
    g2 = P.criar(x.s, x.h, P.GeoPiso(n0, (r2,), 0.0, t1, False), vinculo=P.Vinculo("face_interna", l2, ()))
    g_outro = P.criar(x.s, x.h, P.GeoPiso(n0, (P.Regiao(((10, 0), (12, 0), (12, 2), (10, 2)), ()),), 0.0, t2, False))
    with pytest.raises(P.PisoInvalido, match="diferentes"):
        P.juntar(x.s, x.h, [g1, g_outro])
    surv = P.juntar(x.s, x.h, [g1, g2])
    assert surv == g1 and len(P.ler(x.f, surv).regioes) == 2
    assert P.ler_vinculo(x.h, surv) is not None and not P.solto(x.h, surv)
    with pytest.raises(RuntimeError):
        x.f.by_guid(g2)
    # Dividir retangulo 5x4 em x=2 -> 3x4 mantem GlobalId, ambos desenhados
    g_div = P.criar(x.s, x.h, P.GeoPiso(n0, (P.Regiao(((20, 0), (25, 0), (25, 4), (20, 4)), ()),), 0.0, t1, False),
                    vinculo=P.Vinculo("eixo", l1, ()))
    with pytest.raises(P.PisoInvalido, match="nao_divide"):
        P.dividir(x.s, x.h, g_div, (21, 1), (24, 1))
    partes = P.dividir(x.s, x.h, g_div, (22, -1), (22, 5))
    assert len(partes) == 2 and partes[0] == g_div
    assert P.ler_vinculo(x.h, partes[0]) is None and P.ler_vinculo(x.h, partes[1]) is None
    assert _caixa(P.ler(x.f, partes[0]).regioes[0].contorno) == pytest.approx((22, 0, 25, 4), abs=1e-6)
    assert _caixa(P.ler(x.f, partes[1]).regioes[0].contorno) == pytest.approx((20, 0, 22, 4), abs=1e-6)
    valido(x.f)


@pytest.mark.parametrize("div_x", [3.0, 4.0])
def test_reg_juntar_eixo_mantem_sementes_e_dois_comodos(novo, div_x):
    P, PA = _pi(), _pa()
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    n0 = _niveis(f)[0].GlobalId
    tp_w = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    segs = [
        ((0.0, 0.0), (6.0, 0.0)),
        ((6.0, 0.0), (6.0, 3.0)),
        ((6.0, 3.0), (0.0, 3.0)),
        ((0.0, 3.0), (0.0, 0.0)),
        ((div_x, 0.0), (div_x, 3.0)),
    ]
    ws = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp_w)) for a, b in segs]
    t1 = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    r1, l1 = P.regiao_por_paredes(x.f, n0, (div_x / 2.0, 1.5), "eixo")
    r2, l2 = P.regiao_por_paredes(x.f, n0, ((div_x + 6.0) / 2.0, 1.5), "eixo")
    g1 = P.criar(x.s, x.h, P.GeoPiso(n0, (r1,), 0.0, t1, False), vinculo=P.Vinculo("eixo", l1, ()))
    g2 = P.criar(x.s, x.h, P.GeoPiso(n0, (r2,), 0.0, t1, False), vinculo=P.Vinculo("eixo", l2, ()))
    surv = P.juntar(x.s, x.h, [g1, g2])
    assert len(P.ler_vinculo(x.h, surv).sementes) == 2
    PA.mover(x.s, x.h, [ws[4]], (-0.2, 0.0, 0.0))
    PA.mover(x.s, x.h, [ws[4]], (-0.2, 0.0, 0.0))
    assert not P.solto(x.h, surv)
    assert _caixa(P.ler(x.f, surv).regioes[0].contorno) == pytest.approx((0.0, 0.0, 6.0, 3.0), abs=1e-6)
    valido(x.f)


def test_reg_dividir_multi_regiao_linha_fora_recusa(novo):
    P = _pi()
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    n0 = _niveis(f)[0].GlobalId
    t1 = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    ra = P.Regiao(((0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)), ())
    rb = P.Regiao(((5.0, 0.0), (7.0, 0.0), (7.0, 2.0), (5.0, 2.0)), ())
    g = P.criar(x.s, x.h, P.GeoPiso(n0, (ra, rb), 0.0, t1, False))
    with pytest.raises(P.PisoInvalido, match="nao_divide"):
        P.dividir(x.s, x.h, g, (100.0, -1.0), (100.0, 5.0))
    assert len(P.ler(x.f, g).regioes) == 2


def test_reg_seguir_paredes_preserva_patio_interiors(novo):
    P, PA = _pi(), _pa()
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    n0 = _niveis(f)[0].GlobalId
    tp_w = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    segs = [
        # anel 3x3 em grade (pátio no centro [3,6]x[3,6])
        ((0, 0), (9, 0)), ((9, 0), (9, 9)), ((9, 9), (0, 9)), ((0, 9), (0, 0)),
        ((0, 3), (9, 3)), ((0, 6), (9, 6)),
        ((3, 0), (3, 9)), ((6, 0), (6, 9)),
    ]
    ws = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp_w)) for a, b in segs]
    t1 = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    pts = [(1.5, 1.5), (4.5, 1.5), (7.5, 1.5), (1.5, 4.5), (7.5, 4.5), (1.5, 7.5), (4.5, 7.5), (7.5, 7.5)]
    gs = []
    for pt in pts:
        rg, lig = P.regiao_por_paredes(x.f, n0, pt, "eixo")
        gs.append(P.criar(x.s, x.h, P.GeoPiso(n0, (rg,), 0.0, t1, False), vinculo=P.Vinculo("eixo", lig, ())))
    surv = P.juntar(x.s, x.h, gs)
    assert len(P.ler(x.f, surv).regioes) == 1 and len(P.ler(x.f, surv).regioes[0].furos) == 1
    PA.mover(x.s, x.h, [ws[6]], (0.5, 0.0, 0.0))
    assert not P.solto(x.h, surv)
    assert len(P.ler(x.f, surv).regioes) == 1 and len(P.ler(x.f, surv).regioes[0].furos) == 1
    valido(x.f)
