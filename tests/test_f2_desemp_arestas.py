# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP C2: a planta leve calcula so as arestas, iguais as de `analisar`."""
import numpy as np
import pytest

from openbim_app.viewport import captura_geometria as cg


def _caixa():
    v = np.array([(x, y, z) for z in (0, 3) for y in (0, 1) for x in (0, 2)], float)
    q = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return v, np.array([t for a, b, c, d in q for t in ((a, b, c), (a, c, d))])


def _cilindro(n=24):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    anel = np.c_[np.cos(a), np.sin(a)]
    v = np.vstack([np.c_[anel, np.zeros(n)], np.c_[anel, np.ones(n)], (0, 0, 0), (0, 0, 1)])
    t = []
    for i in range(n):
        j = (i + 1) % n
        t += [(i, j, j + n), (i, j + n, i + n), (2 * n, j, i), (2 * n + 1, i + n, j + n)]
    return v, np.array(t)


def _ruim():  # malha aberta com triangulo degenerado, NaN e indice fora
    v, t = _caixa()
    v = np.vstack([v, (np.nan, 0, 0)])
    return v, np.vstack([t[:7], (0, 0, 1), (0, 1, 8), (0, 1, 99)])


VAZIA = (np.empty((0, 3)), np.empty((0, 3), int))


@pytest.mark.parametrize("malha", [_caixa(), _cilindro(), _ruim(), VAZIA], ids=["caixa", "cilindro", "ruim", "vazia"])
def test_mesmas_arestas_de_analisar_sem_arcos_nem_faces(malha, monkeypatch):
    esperado = cg.analisar(*malha).arestas
    for nome in ("_extrair_vertices_captura", "_detectar_arcos", "_agrupar_faces"):
        monkeypatch.setattr(cg, nome, lambda *a: pytest.fail("a planta leve nao precisa disto"))
    obtido = cg.arestas_de_malha(*malha)
    assert obtido.shape == esperado.shape and obtido.dtype == esperado.dtype
    assert np.array_equal(obtido, esperado)


def test_caixa_tem_12_arestas_e_acima_do_limite_nao_tem_nenhuma(monkeypatch):
    assert cg.arestas_de_malha(*_caixa()).shape == (12, 2, 3)
    monkeypatch.setattr(cg, "MAX_TRIANGULOS_CAPTURA", 11)
    assert cg.arestas_de_malha(*_caixa()).shape == (0, 2, 3)
    assert cg.analisar(*_caixa()).grande_demais
