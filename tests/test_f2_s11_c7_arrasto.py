# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C7, fora do oráculo: arrastar por dentro de área (PO, 24/12), Esc e o painel ao trocar de desenho para peça."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from test_f2_s11_c7_oraculo import (  # noqa: F401  (fixtures)
    _limpa, _pastas_isoladas, abrir, arrastar, apertar, caixa, clicar, com_cena, criar, erros, janela8, marcados,
    no_mundo, novo, passos, so_desenhos, so_pecas, soltar, t)

COBRE = ((-8.5, 19.), (-6.5, 19.), (-6.5, 21.), (-8.5, 21.))  # por cima da parede A


def test_arrastar_dentro_de_area_sobre_parede_e_esc(t, erros):  # noqa: F811
    g = criar(t, COBRE, "solido")
    n = passos(t)
    apertar(t.lig, -7.5, 20)  # área não marcada, em cima da parede: abre caixa, não move
    arrastar(t.lig, -5, 22)
    assert t.lig.widget.caixa_ativa() is not None
    soltar(t.lig, -5, 22)
    assert passos(t) == n
    so_desenhos(t, g, em=(-7.5, 20.6))
    apertar(t.lig, -7.5, 20)
    arrastar(t.lig, -6.5, 20)
    QTest.keyClick(t.lig.widget, Qt.Key_Escape)
    soltar(t.lig, -6.5, 20)
    assert marcados(t) == {g} and passos(t) == n  # Esc não vira caixa
    antes = no_mundo(t, g)
    caixa(t, (-7.5, 20), (-6.5, 20))  # em cima da parede: move a área
    assert passos(t) == n + 1 and abs(no_mundo(t, g)[0][0] - antes[0][0] - 1.0) < 0.05 and erros == []


def test_marcar_peca_depois_de_desenho_deixa_o_painel_na_peca(t):  # noqa: F811
    criar(t, ((-9., 22.), (-7., 22.)))
    clicar(t, -8, 22)
    assert t.w._ctrl_propriedades._guids == ()
    so_pecas(t, t.A, em=(-8, 20))
    assert t.w._ctrl_propriedades._guids == (t.A,)
