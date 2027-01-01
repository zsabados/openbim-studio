# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-AJ: a caixa que cruza (direita para esquerda) pega o traco desenhado, nao o retangulo envolvente."""
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from openbim_app.planta2d import selecao2d
from openbim_app.planta2d.desenho2d_estilo import Desenho
from openbim_app.planta2d.leve import CamadaLeve, Malha
from test_f2_v2d_c6_oraculo import _q, criar, qapp  # noqa: F401


def _prisma(pontos, z1=3.0):
    """So as faces laterais: basta para o corte."""
    n = len(pontos)
    v = np.array([(x, y, z) for z in (0.0, z1) for x, y in pontos], float)
    t = [f for i in range(n) for j in [(i + 1) % n] for f in ((i, j, j + n), (i, j + n, i + n))]
    return Malha(v, np.array(t), "N1")


def _parede(graus, comp=4.0, esp=0.2):
    c, s = np.cos(np.radians(graus)), np.sin(np.radians(graus))
    return _prisma([(a * c - b * s, a * s + b * c) for a, b in ((0, 0), (comp, 0), (comp, esp), (0, esp))])


L = [(0, 0), (4, 0), (4, 0.2), (0.2, 0.2), (0.2, 4), (0, 4)]
U = [(0, 0), (4, 0), (4, 4), (3.8, 4), (3.8, 0.2), (0.2, 0.2), (0.2, 4), (0, 4)]


def _cruza(peca, x0, y0, x1, y1):
    cam = CamadaLeve("N1", 1.2, (0.0, 3.0))
    cam.adicionar({"p": peca})
    return selecao2d.caixa(cam, (x1, y1), (x0, y0)) == ("p",)  # da direita para a esquerda


@pytest.mark.parametrize("peca,vazio,encosta", [
    (_parede(45), (2.0, 0.3, 2.7, 0.9), (1.0, 0.8, 1.5, 1.3)),
    (_parede(30), (2.0, 0.2, 3.0, 0.7), (1.5, 0.7, 2.0, 1.2)),
    (_prisma(L), (1.0, 1.0, 3.0, 3.0), (3.0, 0.1, 3.5, 1.0)),
    (_prisma(U), (1.0, 1.0, 3.0, 4.5), (3.5, 1.0, 3.9, 2.0)),
], ids=["45", "30", "L", "U"])
def test_vazio_dentro_do_envolvente_nao_pega(peca, vazio, encosta):
    assert not _cruza(peca, *vazio)
    assert _cruza(peca, *encosta)


def test_caixa_inteira_dentro_da_peca_segue_o_clique():
    dentro = (1.0, 1.0, 1.2, 1.2)
    grossa = [(0, 0), (3, 0), (3, 3), (0, 3)]
    assert _cruza(_prisma(grossa), *dentro)  # cortada: o clique por dentro pega
    cubo = _prisma(grossa, z1=1.0)  # abaixo do corte, so vista: o clique por dentro nao pega
    cam = CamadaLeve("N1", 1.2, (0.0, 3.0))
    v = cubo.verts
    cam.adicionar({"p": Malha(v, np.vstack([cubo.tris, [[4, 5, 6], [4, 6, 7]]]), "N1")})
    assert not selecao2d.candidatos(cam, 1.1, 1.1, 0.01)
    assert selecao2d.caixa(cam, (1.2, 1.2), (1.0, 1.0)) == ()


def test_desenho_inclinado():
    d = selecao2d.Desenhos([Desenho("l", "linha", ((0.0, 0.0), (4.0, 4.0)), None),
                            Desenho("a", "area", ((5.0, 0.0), (9.0, 0.0), (9.0, 4.0)), None)])
    assert d.na_caixa((3.5, 1.5), (2.5, 0.5)) == ()
    assert d.na_caixa((2.5, 2.5), (1.5, 1.5)) == ("l",)
    assert d.na_caixa((6.0, 3.5), (5.0, 2.5)) == ()  # fora do triangulo, dentro do envolvente
    assert d.na_caixa((8.5, 1.0), (8.0, 0.5)) == ("a",)  # inteira dentro da area, como o clique


@pytest.mark.parametrize("corte", [False, True])
def test_pelo_mouse_parede_inclinada(criar, corte):
    from test_f2_aj_sel import _arrastar, _realce
    cam = CamadaLeve("N1", 1.2, (0.0, 3.0))
    cam.adicionar({"p": _parede(45)})
    v = criar(cam)
    v.corte = corte
    for de, para, espera in (((2.7, 0.9), (2.0, 0.3), ()), ((1.5, 1.3), (1.0, 0.8), ("p",))):
        v.definir_selecao(())
        _arrastar(v, de, para)
        assert _realce(v)[0] == set(espera)
        QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, *para))
        assert _realce(v) == (set(), set(espera))
