# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8c, parte c (so o autor do oraculo edita): emenda do C8b pedida pelo LOTE_OPUS_V2D1 (recomendacao 6)
antes do C8c. Casos curtos de `completo.ler` que fecham as lacunas X1 a X7 do revisor (regras ja escritas no
C8b-api-oraculo.md, regras 3 e 5). O codigo do C8b ja faz o certo: estes testes PASSAM hoje; cada um mata um mutante.
  X1 fechado exige >= 4 pontos (triangulo degenerado de 3 pontos com fim = inicio e aberto -> vista)
  X2 fichas de <g> acima da peca nao contam
  X3 transform do proprio <path> entra (depois dos ancestrais)
  X4 projection/boundary ganha de cut
  X5 hatch/hachura ganha de projection
  X6 tolerancia de fechado 1e-9 (quase fechado a 1e-6 e aberto)
  X7 grupo espacial dentro de peca: o caminho dele nao e da peca de fora"""
import numpy as np
import pytest

NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:ifc="http://www.ifcopenshell.org/ns"'
QUADRADO = "M0,0 L2,0 L2,-1 L0,-1 L0,0"  # fechado; mundo y = 0..1


def _ler(corpo, desl=(0.0, 0.0)):
    from openbim_app.planta2d import completo
    return completo.ler(f"<svg {NS}>{corpo}</svg>", desl)


def _g(guid, corpo, cls="IfcWall", extra=""):
    return f'<g class="{cls}" ifc:guid="{guid}"{extra}>{corpo}</g>'


def _p(d, cls=None, extra=""):
    return f'<path d="{d}"' + (f' class="{cls}"' if cls else "") + extra + "/>"


def _so(grupo, alvo):
    """Confere que o grupo tem polilinhas so em `alvo` (corte, vista ou hachura) e devolve elas."""
    outros = {"corte", "vista", "hachura"} - {alvo}
    assert all(len(getattr(grupo, o)) == 0 for o in outros), {o: len(getattr(grupo, o)) for o in outros}
    assert len(getattr(grupo, alvo)) == 1
    return getattr(grupo, alvo)


def test_x1_tres_pontos_com_fim_no_inicio_e_vista():
    g = _ler(_g("A", _p("M0,0 L1,0 L0,0"))).grupos["A"]
    _so(g, "vista")


def test_x2_classe_de_g_acima_da_peca_nao_conta():
    g = _ler('<g class="projection hatch">' + _g("A", _p(QUADRADO)) + "</g>").grupos["A"]
    _so(g, "corte")


@pytest.mark.parametrize("desl", [(0.0, 0.0), (10.0, -20.0)])
def test_x3_transform_do_proprio_caminho_depois_dos_ancestrais(desl):
    corpo = _g("A", _p("M1,1 L2,1", extra=' transform="translate(5,0) scale(2,3)"'), extra=' transform="translate(10,0)"')
    (poli,) = _so(_ler(corpo, desl).grupos["A"], "vista")
    # ancestral(proprio(p)): x = 10 + 5 + 2x ; y_svg = 3y ; cena = (X, -Y) - desl
    esperado = np.array([(17.0, -3.0), (19.0, -3.0)]) - np.array(desl)
    assert np.allclose(poli, esperado, atol=1e-12, rtol=0), poli.tolist()


def test_x4_projection_ganha_de_cut():
    g = _ler(_g("A", _p(QUADRADO, cls="projection"), cls="IfcWall cut")).grupos["A"]
    _so(g, "vista")
    g = _ler(_g("A", _p(QUADRADO, cls="boundary cut"))).grupos["A"]
    _so(g, "vista")


def test_x5_hatch_ganha_de_projection():
    g = _ler(_g("A", _p(QUADRADO, cls="hatch projection"))).grupos["A"]
    _so(g, "hachura")
    assert g.caixa is None, "so hachura: sem caixa"
    g = _ler(_g("A", _p(QUADRADO, cls="hachura"), cls="IfcWall projection")).grupos["A"]
    _so(g, "hachura")


def test_x6_quase_fechado_a_1e_6_e_aberto():
    g = _ler(_g("A", _p("M0,0 L2,0 L2,-1 L0,-1 L0,-0.000001"))).grupos["A"]
    _so(g, "vista")
    g = _ler(_g("A", _p("M0,0 L2,0 L2,-1 L0,-1 L0,-0.0000000001"))).grupos["A"]
    _so(g, "corte")


def test_x7_espacial_dentro_de_peca_nao_e_da_peca():
    corpo = _g("A", _p(QUADRADO) + _g("S", _p("M5,5 L6,5 L6,4 L5,4 L5,5"), cls="IfcBuildingStorey"))
    grupos = _ler(corpo).grupos
    assert set(grupos) == {"A"}
    (poli,) = _so(grupos["A"], "corte")
    assert np.allclose(grupos["A"].caixa, (0.0, 0.0, 2.0, 1.0)), "o caminho do espacial nao entra na peca de fora"
