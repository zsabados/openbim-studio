# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04b, cartão C (Opus; só o Opus edita): encontro das camadas em planta. Decisões 4 (mesma função se une, por
prioridade) e 5 (vão corta reto) do PO.
  openbim_app.camadas_parede.planta(f, guids, altura_corte) -> (regioes, tracos); pura leitura, metros, mundo, sem Qt
    regioes = {guid: [Regiao(indice, funcao, material, poligonos)]}   indice = posição no tipo; poligonos = [(n,2)]
    tracos  = {guid: (m,4)}: linhas a desenhar; some a linha entre paredes juntas com mesma função E mesmo material
    só entram paredes legíveis cortadas pelo plano. O Body não muda: continua o da S04c.
Regra: as estruturas se juntam como se fossem paredes simples (S04c); o acabamento é o resto do contorno unido.
Polígonos escritos à mão; `test_gabarito_fecha` confere que eles ladrilham o contorno e JÁ PASSA hoje."""
import ifcopenshell.util.placement as U
import numpy as np
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from shapely.geometry import MultiLineString, Polygon, box
from shapely.ops import unary_union

from openbim_app import esquadrias as ES
from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import M, _tipo, _wc
from test_f2_s04c_oraculo import A, B, ESQ, _abrir, _corpo, _igual, _w
from test_f2_s04c_oraculo_c import _mesmas
from test_f2_s07_m1_oraculo import _n0

REB = tuple(("Reboco" if f == "acabamento" else m, e, f) for m, e, f in M)  # mesmo reboco dos dois lados
CONT, CHEGA = ((0.0, 0.0), (6.0, 0.0)), ((3.0, -3.0), (3.0, 0.0))
# M na linha do eixo: a 1ª camada (2 cm) à direita. L: B desce, os 2 cm ficam por dentro do canto e os 3 cm por fora
L_FORA = Polygon([(0, .095), (4.095, .095), (4.095, -3), (3.905, -3), (3.905, -.095), (0, -.095)])
L_NUC = Polygon([(0, .065), (4.065, .065), (4.065, -3), (3.925, -3), (3.925, -.075), (0, -.075)])
L_ACAB = [Polygon([(0, .095), (4.095, .095), (4.095, -3), (4.065, -3), (4.065, .065), (0, .065)]),
          Polygon([(0, -.095), (3.905, -.095), (3.905, -3), (3.925, -3), (3.925, -.075), (0, -.075)])]
# T: a estrutura de quem chega fura os 2 cm da contínua e encosta na estrutura dela
T_FORA = Polygon([(0, .095), (6, .095), (6, -.095), (3.095, -.095), (3.095, -3), (2.905, -3), (2.905, -.095), (0, -.095)])
T_NUC = Polygon([(0, .065), (6, .065), (6, -.075), (3.075, -.075), (3.075, -3), (2.935, -3), (2.935, -.075), (0, -.075)])
T_ACAB = [box(0, .065, 6, .095),
          Polygon([(0, -.075), (2.935, -.075), (2.935, -3), (2.905, -3), (2.905, -.095), (0, -.095)]),
          Polygon([(6, -.075), (3.075, -.075), (3.075, -3), (3.095, -3), (3.095, -.095), (6, -.095)])]
CASOS = {"L": ((A, B), L_FORA, L_NUC, L_ACAB), "T": ((CONT, CHEGA), T_FORA, T_NUC, T_ACAB)}


def _planta(x, guids, h=1.2):
    from openbim_app import camadas_parede as CP  # hoje: ImportError
    z = U.get_local_placement(x.f.by_guid(_n0(x.f)).ObjectPlacement)[2, 3] / x.k
    with x.s.ler() as f:
        antes = R.foto(f)
        r = CP.planta(f, guids, z + h)
        assert R.diferencas(R.foto(f), antes) == [], "só leitura"
    return r


def _polis(regioes, guids, funcao=None, indice=None):
    return [Polygon(p) for g in guids for r in regioes[g] for p in r.poligonos
            if funcao in (None, r.funcao) and indice in (None, r.indice)]


def _junto(ps):  # união fechando fresta de arredondamento
    return unary_union([p.buffer(1e-6, join_style="mitre") for p in ps]).buffer(-1e-6, join_style="mitre")


def _confere(regioes, guids, fora, nucleo):
    ps = _polis(regioes, guids)
    assert all(p.is_valid and p.area > 1e-8 for p in ps), "pedaço degenerado"
    assert sum(p.area for p in ps) == pytest.approx(fora.area, abs=1e-5), "camadas sobrepostas ou com fresta"
    _igual(_junto(ps), fora, "contorno")
    _igual(_junto(_polis(regioes, guids, "estrutura")), nucleo, "estrutura")
    _igual(_junto(_polis(regioes, guids, "acabamento")), fora.difference(nucleo), "acabamento")


def _tr(tracos):
    return unary_union([MultiLineString([((s[0], s[1]), (s[2], s[3])) for s in t]) for t in tracos.values() if len(t)])


def _bordas(*ps):
    return unary_union([p.boundary for p in ps])


@pytest.mark.parametrize("nome", CASOS)
def test_gabarito_fecha(nome):  # GUARDA do próprio oráculo (já passa)
    _segs, fora, nucleo, acab = CASOS[nome]
    assert nucleo.area + sum(p.area for p in acab) == pytest.approx(fora.area, abs=1e-9)
    _igual(unary_union([nucleo, *acab]), fora)


@pytest.mark.parametrize("esq,un,k", ESQ)
@pytest.mark.parametrize("nome", CASOS)
def test_mesma_funcao_se_une(novo, nome, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    segs, fora, nucleo, acab = CASOS[nome]
    tp = _tipo(x, REB)
    gs = [_wc(x, s, tp) for s in segs]
    _igual(_junto([_corpo(x, g) for g in gs]), fora, "o corpo continua o da S04c")
    regioes, tracos = _planta(x, gs)
    _confere(regioes, gs, fora, nucleo)
    _mesmas(_tr(tracos), _bordas(nucleo, *acab), nome)
    for g in gs:
        assert [(r.indice, r.funcao, r.material) for r in regioes[g]] == [(i, c[2], c[0]) for i, c in enumerate(REB)]


def test_T_invertida_vira_so_as_camadas_dela(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    a, b = _wc(x, CONT, tp, inv=True), _wc(x, CHEGA, tp)
    regioes, _ = _planta(x, (a, b))  # os 3 cm da contínua agora ficam embaixo: -0.095 a -0.065
    _igual(_junto(_polis(regioes, [a], indice=1)), box(0, -.065, 6, .075), "núcleo da contínua inteiro")
    _igual(_junto(_polis(regioes, [b], indice=1)), box(2.935, -3, 3.075, -.065), "fura os 3 cm")
    _igual(_junto(_polis(regioes, [a], indice=2)), unary_union([box(0, -.095, 2.935, -.065), box(3.075, -.095, 6, -.065)]), "3 cm aberto")
    _igual(_junto(_polis(regioes, [b], indice=0)), box(3.075, -3, 3.095, -.095), "acabamento para na face")


def test_material_diferente_junta_mas_a_linha_fica(novo):  # noqa: F811  como na S04c
    x = _abrir(novo)
    a, b = _wc(x, CONT, _tipo(x, REB)), _wc(x, CHEGA, _tipo(x, (REB[0], ("Concreto", 0.14, "estrutura"), REB[2]), "C"))
    regioes, tracos = _planta(x, (a, b))
    _confere(regioes, (a, b), T_FORA, T_NUC)
    _mesmas(_tr(tracos), _bordas(T_NUC, *T_ACAB, box(0, -.075, 6, .065)), "linha entre Bloco e Concreto")


def test_parede_simples_chega_na_de_camadas(novo):  # noqa: F811  a simples é toda estrutura
    x = _abrir(novo)
    a, b = _wc(x, CONT, _tipo(x)), _w(x, CHEGA)
    regioes, _ = _planta(x, (a, b))
    _igual(_junto(_polis(regioes, [b])), box(2.925, -3, 3.075, -.075), "fura o acabamento")
    _igual(_junto(_polis(regioes, [a], indice=0)), unary_union([box(0, -.095, 2.925, -.075), box(3.075, -.095, 6, -.075)]))


def test_canto_com_parede_simples(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _wc(x, A, _tipo(x)), _w(x, B)  # simples: x de 3,925 a 4,075; a de 19 cm passa
    regioes, _ = _planta(x, (a, b))
    fora = Polygon([(0, .095), (4.075, .095), (4.075, -3), (3.925, -3), (3.925, -.095), (0, -.095)])
    nucleo = Polygon([(0, .065), (4.075, .065), (4.075, -3), (3.925, -3), (3.925, -.075), (0, -.075)])
    _confere(regioes, (a, b), fora, nucleo)
    _igual(_junto(_polis(regioes, [a], indice=1)), box(0, -.075, 4.075, .065), "o canto é de quem passa")


ANG = np.radians(120)
Y = [((2 * np.cos(ANG * n), 2 * np.sin(ANG * n)), (0.0, 0.0)) for n in range(3)]
FORMAS = {"X": (((0.0, 0.0), (6.0, 0.0)), ((3.0, -3.0), (3.0, 3.0))), "L_60": (((0.0, 0.0), (4.0, 0.0)), ((4.0, 0.0), (2.0, -3.4641))),
          "T_60": (CONT, ((1.5, -2.598), (3.0, 0.0))), "no_120": Y,
          "tres": (((0.0, 0.0), (3.0, 0.0)), ((3.0, 0.0), (6.0, 0.0)), ((3.0, 0.0), (3.0, -3.0)))}


@pytest.mark.parametrize("nome", FORMAS)
def test_estrutura_junta_como_parede_simples_da_mesma_largura(novo, nome):  # noqa: F811
    """Tipo simétrico: a união das estruturas é a dos corpos de um modelo gêmeo só com paredes simples de 14 cm."""
    x, y = _abrir(novo), _abrir(novo)
    tp = _tipo(x, (("R", 0.025, "acabamento"), ("B", 0.14, "estrutura"), ("R", 0.025, "acabamento")), "Sim")
    gs, hs = [_wc(x, s, tp) for s in FORMAS[nome]], [_w(y, s, 0.14) for s in FORMAS[nome]]
    regioes, _ = _planta(x, gs)
    _confere(regioes, gs, _junto([_corpo(x, g) for g in gs]), _junto([_corpo(y, h) for h in hs]))


def test_nao_juntar_corta_reto_na_ponta(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    a, b = _wc(x, A, tp), _wc(x, B, tp, juntar=False)
    regioes, tracos = _planta(x, (a, b))
    faixas = [box(0, -.095, 4, -.075), box(0, -.075, 4, .065), box(0, .065, 4, .095)]
    for i, q in enumerate(faixas):
        _igual(_junto(_polis(regioes, [a], indice=i)), q, f"camada {i}")
    _mesmas(_tr({a: tracos[a]}), _bordas(*faixas), "linhas da parede solta")


def test_vao_corta_reto_todas_as_camadas(novo):  # noqa: F811  decisão 5
    x = _abrir(novo)
    a = _wc(x, A, _tipo(x))
    ES.criar(x.s, x.h, ES.GeoEsquadria("porta", a, 1.5, 0.80, 2.10, 0.0, True, True, None), fabrica=("Porta 80x210", "Madeira"))
    ES.criar(x.s, x.h, ES.GeoEsquadria("janela", a, 3.0, 0.60, 0.60, 1.50, True, True, None), fabrica=("Janela 60x60", "Madeira"))
    ys = [(-.095, -.075), (-.075, .065), (.065, .095)]
    for h, vaos in ((1.2, [(0, 1.1), (1.9, 4)]), (1.8, [(0, 1.1), (1.9, 2.7), (3.3, 4)]), (2.5, [(0, 4)])):
        regioes, tracos = _planta(x, [a], h)
        quer = [box(p, y0, q, y1) for y0, y1 in ys for p, q in vaos]
        for i, (y0, y1) in enumerate(ys):
            _igual(_junto(_polis(regioes, [a], indice=i)), unary_union([box(p, y0, q, y1) for p, q in vaos]), f"camada {i} a {h} m")
        _mesmas(_tr(tracos), _bordas(*quer), f"linhas a {h} m")


def test_so_paredes_cortadas_e_alturas_diferentes(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    a, m = _wc(x, A, tp), _wc(x, B, tp, alt=1.0)
    regioes, tracos = _planta(x, (a, m))
    assert set(regioes) == set(tracos) == {a}, "mureta abaixo do corte não mostra camada"
    _igual(_junto(_polis(regioes, [a])), _corpo(x, a), "sem parceira no plano, fica no próprio corpo")


def test_mover_a_vizinha_e_desfazer_refazem_o_encontro(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x)
    a, b = _wc(x, A, tp), _wc(x, B, tp)
    _confere(_planta(x, (a, b))[0], (a, b), L_FORA, L_NUC)
    PA.mover(x.s, x.h, [a], (0.0, 1.0, 0.0))
    sobe = lambda p: Polygon([(q[0], q[1] + (1 if q[1] > -1 else 0)) for q in p.exterior.coords])  # noqa: E731
    _confere(_planta(x, (a, b))[0], (a, b), sobe(L_FORA), sobe(L_NUC))
    with x.s.escrever() as esc:
        x.h.desfazer(esc)
    _confere(_planta(x, (a, b))[0], (a, b), L_FORA, L_NUC)
