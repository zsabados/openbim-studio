# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S11-C8b (Opus; só o autor do oráculo edita): puxar o canto onde a linha fecha não a abre.
Linha fechada = 1º e último pontos no mesmo lugar. `mover_vertice` no índice 0 ou n-1 leva os dois, em 1 passo; os demais vértices
seguem sozinhos. A prévia do arrasto já mostra a linha fechada. A área (fecho implícito) já se comporta assim: vale de controle na tela."""
import numpy as np
import pytest
import s06_t04_aux as A
from test_f2_s11_c1_oraculo import erros as erros_ifc, igual, linha, montar
from test_f2_s11_c2_oraculo import QUAD, faz, fechado, iguais, lidos, passo
from test_f2_s11_c7_oraculo import (  # noqa: F401  (fixtures)
    QUADRO, _limpa, _pastas_isoladas, abrir, apertar, arrastar, clicar, com_cena, criar, erros, janela8, no_mundo,
    novo, passos, soltar, t)

FECHADA, NOVO = (*QUAD, QUAD[0]), (-1., -0.5)


@pytest.mark.parametrize("i", [0, 4], ids=["primeiro", "ultimo"])
@pytest.mark.parametrize("esquema,k", [(e, 1000) for e in A.ESQUEMAS] + [("IFC4", 1)])
def test_canto_do_fecho_move_os_dois_pontos_em_1_passo(novo, esquema, k, i):  # noqa: F811
    c = montar(novo, esquema, k)
    g, viz = linha(c, c.p1, FECHADA), linha(c, c.p1, FECHADA)
    base, n = c.m.foto(), len(c.f.by_type("IfcCartesianPoint"))
    r = faz(c, "mover_vertice", g, i, NOVO)
    assert r.criados == () == r.apagados and r.alterados == (g,), r
    igual(lidos(c, c.p1)[g].pontos, (NOVO, *QUAD[1:], NOVO))
    igual(lidos(c, c.p1)[viz].pontos, FECHADA)
    fechado(c, g)
    assert erros_ifc(c.f) == []
    passo(c, base, "Mover vértice")
    faz(c, "mover_vertice", g, i, QUAD[0])
    igual(lidos(c, c.p1)[g].pontos, FECHADA)
    assert len(c.f.by_type("IfcCartesianPoint")) <= n, "ponto velho sobrou"  # o fecho pode ser 1 ponto dividido ou 2 iguais


def test_vertice_do_meio_move_so_ele_e_mesmo_lugar_nao_grava(novo):  # noqa: F811
    c = montar(novo)
    g = linha(c, c.p1, FECHADA)
    antes = c.m.foto()
    assert faz(c, "mover_vertice", g, 0, QUAD[0]) is None and faz(c, "mover_vertice", g, 4, QUAD[0]) is None
    iguais(antes, c.m.foto())
    faz(c, "mover_vertice", g, 2, (3., 3.))
    igual(lidos(c, c.p1)[g].pontos, (*QUAD[:2], (3., 3.), QUAD[3], QUAD[0]))


@pytest.mark.parametrize("i", [0, 3], ids=["primeiro", "ultimo"])
def test_ponta_de_linha_aberta_move_so_ela(novo, i):  # noqa: F811
    c = montar(novo)
    g = linha(c, c.p1, QUAD)
    base = c.m.foto()
    faz(c, "mover_vertice", g, i, NOVO)
    igual(lidos(c, c.p1)[g].pontos, [NOVO if j == i else p for j, p in enumerate(QUAD)])
    passo(c, base, "Mover vértice")


@pytest.mark.parametrize("tipo", [None, "solido"], ids=["linha", "area"])
def test_puxar_o_canto_na_planta_mantem_fechado(t, erros, tipo):  # noqa: F811
    g = criar(t, QUADRO if tipo else (*QUADRO, QUADRO[0]), tipo)
    clicar(t, -4.5, 20.5)
    n, antes, destino = passos(t), no_mundo(t, g), (-5.5, 20.2)
    apertar(t.lig, *QUADRO[0])
    arrastar(t.lig, *destino)
    [(_, segs)] = t.lig.ferramenta.comandos()
    previa = (segs[0][:2], segs[-1][2:])
    soltar(t.lig, *destino)
    depois = no_mundo(t, g)
    assert passos(t) == n + 1 and np.allclose(depois[1:4], antes[1:4])
    assert np.allclose(depois[[0, 4]] - antes[0], (-0.5, -0.3), atol=0.02) and np.allclose(depois[0], depois[4])
    assert np.allclose(previa, destino, atol=0.02), "a prévia mostra a linha aberta"
    t.w.desfazer_global()
    assert np.allclose(no_mundo(t, g), antes)
    t.w.desfazer_global(refazer=True)
    assert np.allclose(no_mundo(t, g), depois) and erros == []
