# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04b C2: canto com 2+ acabamentos, linha entre camadas iguais e varredura de formas com tipos misturados."""
import numpy as np
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import M, _tipo, _wc
from test_f2_s04b_camadas_oraculo_c import FORMAS, _junto, _planta, _polis, _tr
from test_f2_s04c_oraculo import A, B, _abrir, _corpo, _igual, _w

# 2 acabamentos de cada lado do bloco: 2 e 3 cm à direita, 1 e 4 cm à esquerda
D = (("Fora", 0.02, "acabamento"), ("Meio", 0.03, "acabamento"), ("Bloco", 0.10, "estrutura"),
     ("Massa", 0.01, "acabamento"), ("Ceramica", 0.04, "acabamento"))


@pytest.mark.parametrize("inv", (False, True))
@pytest.mark.parametrize("fim", ((4.0, -3.0), (2.0, -3.4641), (6.0, -3.4641)))
def test_camada_de_fora_dobra_a_esquina(novo, fim, inv):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x, D)
    gs = [_wc(x, s, tp, inv=inv) for s in (A, ((4.0, 0.0), fim))]
    regioes, _ = _planta(x, gs)
    fora = 0 if inv else 4  # a camada de fora do lado de fora do canto (A anda em +x e desce)
    faixa = _junto(_polis(regioes, gs, indice=fora))
    assert faixa.geom_type == "Polygon", "camada de fora interrompida"
    largura = D[fora][1]
    assert faixa.area == pytest.approx(faixa.length / 2 * largura, rel=0.03), "largura constante"
    u = _junto([_corpo(x, g) for g in gs])
    d = np.subtract(fim, (4.0, 0.0)) / np.hypot(fim[0] - 4.0, fim[1])
    quina = max((q for q in u.exterior.coords if abs(q[1] - 0.1) < 1e-4), key=lambda q: q[0])
    for q in ((2.0, 0.1), quina, (4.0, 0.0) + 1.5 * d + 0.1 * np.array((-d[1], d[0]))):
        assert faixa.distance(Point(q)) < 1e-4, f"a face de fora é dela: falta {q}"


def test_linha_entre_camadas_iguais_da_mesma_parede_fica(novo):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x, (("Bloco", 0.09, "estrutura"), ("Bloco", 0.09, "estrutura")))
    a, b = _wc(x, A, tp), _wc(x, B, tp)
    for gs in ((a,), (a, b)):
        _, tracos = _planta(x, gs)
        meio = LineString([(0.1, 0), (3.8, 0)])
        assert meio.difference(_tr(tracos).buffer(2e-4)).length < 2e-3, f"some a linha com {len(gs)} parede(s)"


SALA = [((0.0, 0.0), (4.0, 0.0)), ((4.0, 0.0), (4.0, 3.0)), ((4.0, 3.0), (0.0, 3.0)), ((0.0, 3.0), (0.0, 0.0))]
VARRE = {**FORMAS, "L": (A, B), "linha": (((0.0, 0.0), (3.0, 0.0)), ((3.0, 0.0), (6.0, 0.0))), "sala": SALA}


@pytest.mark.parametrize("nome", VARRE)
def test_camadas_ladrilham_os_corpos(novo, nome):  # noqa: F811
    x = _abrir(novo)
    tipos = [_tipo(x, D), _tipo(x, M, "M19"), _tipo(x, D[1:], "D18")]
    segs = VARRE[nome]
    gs = [_wc(x, s, tipos[n % 3], inv=n % 2 == 1) for n, s in enumerate(segs[:-1])] + [_w(x, segs[-1])]
    regioes, _ = _planta(x, gs)
    u = unary_union([_corpo(x, g) for g in gs])
    ps = _polis(regioes, gs)
    assert sum(p.area for p in ps) == pytest.approx(u.area, abs=1e-4), "sobreposição ou fresta"
    assert _junto(ps).symmetric_difference(u).area < 1e-4


def test_vizinha_nao_puxa_a_camada_de_dentro_para_a_face(novo):  # noqa: F811  T: cada pedaço fica na faixa dele
    x = _abrir(novo)
    a, b = _wc(x, ((0.0, 0.0), (6.0, 0.0)), _tipo(x, D)), _w(x, ((3.0, -3.0), (3.0, 0.0)))
    regioes, _ = _planta(x, (a, b))
    for i, (y0, y1) in enumerate(((-0.10, -0.08), (-0.08, -0.05))):
        _igual(_junto(_polis(regioes, [a], indice=i)), unary_union([box(0, y0, 2.925, y1), box(3.075, y0, 6, y1)]), f"camada {i}")


GROSSA = {"L": (A, B), "no": (((0.0, 0.0), (4.0, 0.0)), ((4.0, 0.0), (4.0, -3.0)), ((4.0, 0.0), (7.0, 0.0)))}


@pytest.mark.parametrize("camadas", (D, M), ids=("D", "M"))
@pytest.mark.parametrize("nome", GROSSA)
def test_parede_simples_grossa_passa_sem_fresta(novo, nome, camadas):  # noqa: F811
    x = _abrir(novo)
    tp = _tipo(x, camadas)
    segs = GROSSA[nome]
    gs = [_w(x, segs[0], 0.25)] + [_wc(x, s, tp) for s in segs[1:]]
    regioes, _ = _planta(x, gs)
    u = unary_union([_corpo(x, g) for g in gs])
    ps = _polis(regioes, gs)
    assert sum(p.area for p in ps) == pytest.approx(u.area, abs=1e-4), "sobreposição ou fresta"
    assert _junto(ps).symmetric_difference(u).area < 1e-4
