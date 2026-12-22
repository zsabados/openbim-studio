# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07b rodape C2 (acompanhar): portas, paredes, dividir, tirar trecho, desfazer. Mede a geometria gerada."""
import math

import pytest
import s05_conteudo_aux as R
from openbim_app import edicao, esquadrias as ES, paredes as PA
from shapely.geometry import Polygon, box
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s07b_rodape_oraculo import E, H, RETO, _anel, _casa_2_comodos, _comodo, _desfazer, _forma, _manchas, _porta, _janela, _ro, _volume


def _xs(f, g):
    """Intervalos em x da peca, arredondados a 0,01 mm."""
    return [(round(m[0], 5), round(m[2], 5)) for m in _manchas(f, g)]


def _confere(x, g, esperado):
    assert _xs(x.f, g) == [pytest.approx(i, abs=2e-5) for i in esperado]


def _um_passo(x, antes):
    valido(x.f)
    assert _desfazer(x) and R.diferencas(x.foto(), antes) == []


INTEIRO = [(0.075, 2.925)]


def test_porta_nasce_anda_muda_e_sai(novo):
    RO, x, n0, ws, p = _comodo(novo)
    g = p[ws[0]]
    fora = RO.criar(x.s, x.h, (RO.face_da_parede(x.f, ws[0], (1.0, -1.0)),), fabrica=RETO)[0]
    antes = x.foto()
    po = _porta(x, ws[0], 1.5)
    _confere(x, g, [(0.075, 1.1), (1.9, 2.925)])
    assert len(_manchas(x.f, fora)) == 2  # a outra face da mesma parede tambem abre
    _um_passo(x, antes)
    po = _porta(x, ws[0], 1.5)
    antes = x.foto()
    ES.deslizar(x.s, x.h, po, 2.0)
    _confere(x, g, [(0.075, 1.6), (2.4, 2.925)])
    _um_passo(x, antes)
    edicao.mover(x.s, x.h, [po], (0.3, 0.0, 0.0))
    _confere(x, g, [(0.075, 1.4), (2.2, 2.925)])
    _um_passo(x, antes)
    ES.mudar(x.s, x.h, po, pos_m=1.0)
    _confere(x, g, [(0.075, 0.6), (1.4, 2.925)])
    _um_passo(x, antes)
    ES.editar_tipo(x.s, x.h, ES.ler(x.f, po).tipo, largura=1.0)
    _confere(x, g, [(0.075, 1.0), (2.0, 2.925)])
    _um_passo(x, antes)
    edicao.copiar(x.s, x.h, [po], (3.0, 0.0, 0.0))
    _confere(x, g, [(0.075, 1.1), (1.9, 2.925)])
    assert len(_manchas(x.f, fora)) == 3
    _um_passo(x, antes)
    edicao.apagar(x.s, x.h, [po])
    _confere(x, g, INTEIRO)  # sem porta, fecha
    _um_passo(x, antes)


def test_peitoril_decide_se_a_janela_corta(novo):
    RO, x, n0, ws, p = _comodo(novo)
    j = _janela(x, ws[0], 1.5, 1.0)
    _confere(x, p[ws[0]], INTEIRO)
    ES.mudar(x.s, x.h, j, peitoril=0.0)
    _confere(x, p[ws[0]], [(0.075, 1.2), (1.8, 2.925)])
    ES.mudar(x.s, x.h, j, peitoril=0.07)  # encosta no topo do rodape de 7 cm: nao corta
    _confere(x, p[ws[0]], INTEIRO)


def test_porta_maior_que_o_trecho_esconde_e_devolve(novo):
    RO = _ro()
    x, n0, tp, ws = _casa_2_comodos(novo)
    PA.criar(x.s, x.h, PA.Geo(n0, (0.9, 0.0), (0.9, 3.0), 0.0, 2.8, 0.15, "eixo", tp))
    [g] = RO.criar(x.s, x.h, (RO.face_da_parede(x.f, ws[0], (0.4, 0.5)),), fabrica=RETO)
    _confere(x, g, [(0.075, 0.825)])
    po = _porta(x, ws[0], 0.47, larg=0.9)
    assert RO.ler(x.f, g).trechos == () and x.f.by_guid(g).Representation is None
    valido(x.f)
    edicao.apagar(x.s, x.h, [po])
    _confere(x, g, [(0.075, 0.825)])


@pytest.mark.parametrize("como", ["paredes", "edicao", "desconectar"])
def test_parede_do_meio_anda_e_os_dois_comodos_acompanham(novo, como):
    RO, x, n0, ws, p = _comodo(novo)
    d = {RO.ler(x.f, g).parede: g for g in RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, (4.5, 1.5)), fabrica=RETO)}
    antes = x.foto()
    if como == "paredes":
        PA.mover(x.s, x.h, [ws[4]], (0.5, 0.0, 0.0))
    else:  # desconectar solta piso e forro, mas o rodape e da parede
        edicao.mover(x.s, x.h, [ws[4]], (0.5, 0.0, 0.0), desconectar=como == "desconectar")
    _confere(x, p[ws[4]], [(3.41, 3.425)])
    _confere(x, d[ws[4]], [(3.575, 3.59)])
    for w in (ws[0], ws[2]):  # paredes que nao andaram, com o canto novo
        _confere(x, p[w], [(0.075, 3.425)])
        _confere(x, d[w], [(3.575, 5.925)])
    assert len(x.f.by_type("IfcCovering")) == 8
    assert _volume(x.f, p.values()) == pytest.approx(_anel(box(0.075, 0.075, 3.425, 2.925).exterior.coords) * H, rel=1e-4)
    _um_passo(x, antes)


def test_parede_do_meio_passa_do_centro_do_comodo_vizinho(novo):
    RO, x, n0, ws, p = _comodo(novo)
    [d] = RO.criar(x.s, x.h, (RO.face_da_parede(x.f, ws[0], (5.0, 1.0)),), fabrica=RETO)
    PA.mover(x.s, x.h, [ws[4]], (2.0, 0.0, 0.0))  # o canto e da parede vizinha, nao de um ponto guardado
    _confere(x, p[ws[0]], [(0.075, 4.925)])
    _confere(x, d, [(5.075, 5.925)])


@pytest.mark.parametrize("com_rodape", [False, True])
@pytest.mark.parametrize("op", ["mover", "girar", "espelhar"])
def test_casa_inteira_leva_o_rodape(novo, op, com_rodape):
    RO, x, n0, ws, p = _comodo(novo)
    _porta(x, ws[0], 1.0)
    vol = _volume(x.f, p.values())
    antes = x.foto()
    sel = [*ws, *(p.values() if com_rodape else ())]  # selecionar o rodape junto nao recusa nem anda em dobro
    quarto = box(0.075, 0.075, 2.925, 2.925)
    if op == "mover":
        edicao.mover(x.s, x.h, sel, (1.0, 2.0, 0.0))
        fn = lambda a, b: (a + 1.0, b + 2.0)  # noqa: E731
    elif op == "girar":
        edicao.girar(x.s, x.h, sel, (0.0, 0.0), math.radians(30))
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        fn = lambda a, b: (a * c - b * s, a * s + b * c)  # noqa: E731
    else:  # espelhar troca esquerda e direita da parede: o rodape continua no mesmo comodo
        edicao.espelhar(x.s, x.h, sel, (0.0, 0.0), (0.0, 1.0))
        fn = lambda a, b: (-a, b)  # noqa: E731
    novo_quarto = Polygon([fn(*q) for q in quarto.exterior.coords]).buffer(1e-5)
    for g in p.values():
        assert all(novo_quarto.covers(Polygon([v, (v[0] + 1e-9, v[1]), (v[0], v[1] + 1e-9)])) for v in _forma(x.f, g)[0][:, :2])
    assert _volume(x.f, p.values()) == pytest.approx(vol, rel=1e-4) and len(x.f.by_type("IfcCovering")) == 4
    _um_passo(x, antes)


def test_rodape_sozinho_nao_se_move(novo):
    RO, x, n0, ws, p = _comodo(novo)
    antes = x.foto()
    for gs in ([p[ws[0]]], [p[ws[0]], ws[4]]):
        with pytest.raises(edicao.MoverInvalido, match="acompanha a parede"):
            edicao.mover(x.s, x.h, gs, (0.2, 0.0, 0.0))
    assert R.diferencas(x.foto(), antes) == []


def test_tipo_da_parede_mais_grosso_empurra_o_rodape(novo):
    RO, x, n0, ws, p = _comodo(novo)
    PA.editar_tipo(x.s, x.h, PA.ler(x.f, ws[0]).tipo, "Alv 25", 0.25, "Alvenaria")
    assert _manchas(x.f, p[ws[0]]) == [pytest.approx((0.125, 0.125, 2.875, 0.14), abs=2e-5)]


def test_apagar_parede_leva_o_rodape_dela_e_une_os_vizinhos(novo):
    RO, x, n0, ws, p = _comodo(novo)
    d = {RO.ler(x.f, g).parede: g for g in RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, (4.5, 1.5)), fabrica=RETO)}
    antes = x.foto()
    assert edicao.previa_apagar(x.s, [ws[4]])[0].get("IfcCovering") == 2  # a previa ja conta os rodapes
    edicao.apagar(x.s, x.h, [ws[4]])
    assert len(x.f.by_type("IfcCovering")) == 6
    assert _volume(x.f, [p[ws[0]], d[ws[0]]]) == pytest.approx((5.85 - E) * E * H, rel=1e-4)  # sem buraco nem sobreposicao
    a, b = _manchas(x.f, p[ws[0]]), _manchas(x.f, d[ws[0]])
    assert a[0][2] == pytest.approx(b[0][0], abs=2e-5) and (a[0][0], b[0][2]) == pytest.approx((0.075, 5.925), abs=2e-5)
    _um_passo(x, antes)


def test_parede_nova_corta_o_rodape(novo):
    RO, x, n0, ws, p = _comodo(novo)
    antes = x.foto()
    PA.criar(x.s, x.h, PA.Geo(n0, (1.5, 0.0), (1.5, 3.0), 0.0, 2.8, 0.15, "eixo", PA.ler(x.f, ws[0]).tipo))
    _confere(x, p[ws[0]], [(0.075, 1.425), (1.575, 2.925)])
    _um_passo(x, antes)


def test_dividir_tirar_e_completar(novo):
    RO, x, n0, ws, p = _comodo(novo)
    g = p[ws[0]]
    vol, antes = _volume(x.f, [g]), x.foto()
    g2 = RO.dividir(x.s, x.h, g, (1.5, 0.4))  # o ponto e projetado na parede
    _confere(x, g, [(0.075, 1.5)])
    _confere(x, g2, [(1.5, 2.925)])
    assert _volume(x.f, [g, g2]) == pytest.approx(vol, rel=1e-4)  # corte reto no meio, cantos iguais
    assert RO.ler(x.f, g2).tipo == RO.ler(x.f, g).tipo and RO.ler(x.f, g2).parede == ws[0]
    _um_passo(x, antes)
    g2 = RO.dividir(x.s, x.h, g, (1.5, 0.4))
    PA.mover(x.s, x.h, [ws[4]], (0.5, 0.0, 0.0))
    _confere(x, g, [(0.075, 1.5)])  # a divisao fica parada, o canto acompanha
    _confere(x, g2, [(1.5, 3.425)])
    _porta(x, ws[0], 1.5)
    _confere(x, g, [(0.075, 1.1)])
    _confere(x, g2, [(1.9, 3.425)])
    for ruim in ((0.075, 0.0), (9.0, 0.0), (float("nan"), 0.0)):
        with pytest.raises(RO.RodapeInvalido):
            RO.dividir(x.s, x.h, g, ruim)
    antes = x.foto()
    edicao.apagar(x.s, x.h, [g2])  # tirar o trecho = apagar a peca
    _confere(x, g, [(0.075, 1.1)])
    PA.mover(x.s, x.h, [ws[4]], (-0.5, 0.0, 0.0))
    assert len(x.f.by_type("IfcCovering")) == 4  # o trecho tirado nao volta sozinho
    [g3] = RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, (1.5, 1.5)), fabrica=RETO)  # so o que falta
    _confere(x, g3, [(1.9, 2.925)])
    assert _desfazer(x) and _desfazer(x)
    _um_passo(x, antes)
