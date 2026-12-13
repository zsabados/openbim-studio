# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C5a (parte 1 de 3): unidades.ler_comprimento(texto, simbolo) -> float, número NA unidade `simbolo` (sem converter).
Aceita "3,5", "3.5", "+3,50", "-1,2", espaços nas pontas e o próprio símbolo no fim. ValueError: vazio, "abc", "1,2,3" e símbolo de outra unidade."""
import pytest

from openbim_app import unidades


@pytest.mark.parametrize("txt,simb,esperado", [("3,5", "m", 3.5), ("3.5", "m", 3.5), ("+3,50", "m", 3.5), ("-1,2", "m", -1.2),
                                              ("3,5 m", "m", 3.5), (" 350 cm ", "cm", 350.0)])
def test_06_ler_comprimento_aceita(txt, simb, esperado):
    assert unidades.ler_comprimento(txt, simb) == pytest.approx(esperado)


@pytest.mark.parametrize("txt", ["abc", "3,5 cm", "3,5 mm", "", "   ", "1,2,3"])
def test_06_ler_comprimento_recusa(txt):
    with pytest.raises(ValueError):
        unidades.ler_comprimento(txt, "m")
