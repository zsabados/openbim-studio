# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B2P: os atalhos de velocidade do corte dao exatamente a mesma saida (bit a bit)."""
from types import SimpleNamespace

import numpy as np
import pytest
from openbim_app.planta2d import corte2d, leve
from openbim_app.planta2d import corte_ligacao as CL
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b2_oraculo import C30, S30, cx, quadro, rodar, solido


def cena(semente):
    """Caixas soltas (dentro, fora e atravessando o volume), paredes com vao, malha aberta e triangulos sem solda."""
    sorte = np.random.default_rng(semente)
    pecas = {}
    for i in range(60):
        x, y, z = np.round(sorte.uniform((-16, -6, -8), (14, 9, 10)), 2)
        dx, dy, dz = np.round(sorte.uniform(.05, 3, 3), 2)
        pecas[f"c{i}"] = cx(x, x + dx, y, y + dy, z, z + dz)
    pecas["porta"] = solido((0, 1, 2, 4), (-.1, .1), (0, 2.1, 2.8), {(1, 0, 0)})
    v, t = solido((1, 1.15), (-1, -.5, .5, 3), (0, 1, 2.1, 2.8), {(0, 1, 1)})
    pecas["janela sem solda"] = v[t].reshape(-1, 3).astype(np.float32), np.arange(t.size).reshape(-1, 3)
    pecas["aberta"] = (np.array([(2, -1, 0), (2, 1, 0), (2, 1, 2), (2, -1, 2)], float), np.array([(0, 1, 2), (0, 2, 3)]))
    return pecas


def quadros():
    return quadro(), quadro(u=(C30, S30, 0.), w=(S30, -C30, 0.), origem=(.5, -.3, .2), janela=(-4., 5., -1., 3.), prof=2.5)


def igual(a, b):
    assert a.keys() == b.keys()
    for g, x in a.items():
        y = b[g]
        assert (x is None) == (y is None), g
        if x is None:
            continue
        for k, valor in x.items():
            if k in ("segs", "ar", "hachura") and valor is not None:
                assert np.array_equal(valor, y[k]), (g, k)
            elif k in ("aneis", "aneis_vista"):
                assert len(valor) == len(y[k]) and all(map(np.array_equal, valor, y[k])), (g, k)
            else:
                assert valor == y[k], (g, k)


def test_solda_igual_ao_unique():
    v = np.random.default_rng(1).integers(-3, 3, (500, 3)) * leve._GRADE_SOLDA
    v[::7] *= -0.0  # -0.0 e 0.0 sao o mesmo ponto
    _, prim, inv = np.unique(np.round(v / leve._GRADE_SOLDA), axis=0, return_index=True, return_inverse=True)
    p, i = corte2d._soldar(v)
    assert np.array_equal(p, prim) and np.array_equal(i, inv.reshape(-1))


def test_linhas_igual_ao_laco():
    import shapely
    g = shapely.from_wkt("GEOMETRYCOLLECTION (POINT (0 0), LINESTRING (0 0, 1 0, 1 1), LINESTRING EMPTY, "
                         "LINEARRING (0 0, 1 0, 1 1, 0 0), LINESTRING (5 5, 5 5.00001), LINESTRING (2 2, 3 2))")
    assert np.array_equal(corte2d._linhas(g), [(0, 0, 1, 0), (1, 0, 1, 1), (2, 2, 3, 2)])
    assert corte2d._linhas(shapely.MultiLineString()).shape == (0, 4)


@pytest.mark.parametrize("semente", range(3))
def test_pular_pela_caixa_e_threads_nao_mudam_nada(semente, monkeypatch):
    for q in quadros():
        pecas = cena(semente)
        rapido = rodar(pecas, q)
        assert any(d for d in rapido.values())
        with monkeypatch.context() as m:
            m.setattr(corte2d, "_fora", lambda *a: False)
            m.setattr(corte2d, "ThreadPoolExecutor", lambda n: __import__("concurrent.futures").futures.ThreadPoolExecutor(1))
            igual(rapido, rodar(pecas, q))


def test_silhueta_que_falha_so_tira_a_propria_peca(monkeypatch):
    real = corte2d._silhueta

    def falha(tri, caixa_so):
        if tri[..., 0].min() > 5:
            raise ValueError("de proposito")
        return real(tri, caixa_so)
    monkeypatch.setattr(corte2d, "_silhueta", falha)
    r = rodar({"ruim": cx(6, 7, 1, 2, 0, 1), "boa": cx(0, 1, 1, 2, 0, 1)})
    assert r["ruim"] is None and r["boa"]["aneis_vista"]


@pytest.mark.parametrize("texto,calado", [("cannot schedule new futures after interpreter shutdown", True), ("outro", False)])
def test_programa_fechando_no_meio_do_corte(monkeypatch, texto, calado):
    """So o erro de encerramento vira "sem resultado"; outro RuntimeError continua subindo."""
    def calcular(*a, **k):
        raise RuntimeError(texto)

    def ocupado(**k):
        raise CL.ModeloOcupado
    monkeypatch.setattr(CL, "calcular", calcular)
    fila = []
    lig = SimpleNamespace(_gl=0, _rev=0, _q=None, _escala=100.0, _f1=None, _rev_peca={"g": 0}, _calculado=None,
                          _pr=SimpleNamespace(sessao=SimpleNamespace(ler=ocupado)), _submeter=lambda fn, *a, **k: fila.append(fn))
    CL.LigacaoCorte._calculo(lig, 1, {"g": (np.zeros((3, 3)), np.zeros((1, 3), int), None)})
    if calado:
        assert fila[0]() is None
    else:
        with pytest.raises(RuntimeError, match=texto):
            fila[0]()
