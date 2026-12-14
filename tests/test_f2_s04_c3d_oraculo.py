# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C3d (Opus): nível cuja cadeia de posição (ObjectPlacement.PlacementRelTo) tem IfcGridPlacement.
(1) parede nesse nível: reconhecer_editavel = travada/"grade" (a cadeia da PAREDE passa pela grade, como R14_grade_na_cadeia
do c3a; não "sem_nivel"); `ler` = ParedeInvalida; arquivo não muda. Nunca AttributeError.
(2) `criar` nesse nível: ParedeInvalida ANTES da transação, arquivo intacto, sem passo de Desfazer, histórico não quebrado
(mesmas garantias do nível estranho do c1d). IFC4 mm e IFC2X3 m."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, geo
from test_f2_s04_c1d_oraculo import FAB, _recusa
from test_f2_s04_c3a_oraculo import ESQ, confere, params, poli


def _grade(f, k, n):  # nível relativo a um cruzamento de grade
    ax = [f.createIfcGridAxis(t, poli(f, k, xy), True) for t, xy in (("A", [(0, -9), (0, 9)]), ("1", [(-9, 0), (9, 0)]))]
    n.ObjectPlacement.PlacementRelTo = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection(ax, [0.0, 0.0, 0.0]), None)


CASOS = {"nivel_na_grade": (lambda m, w, k: _grade(m.f, k, nivel(m.f, "Cobertura")), "grade", "eixo", False)}


@pytest.mark.parametrize("caso,esquema,unidade", params(CASOS))
def test_reconhecer_e_ler(novo, caso, esquema, unidade):
    confere(novo, caso, esquema, unidade, CASOS)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_criar_recusa(novo, monkeypatch, esquema, unidade):
    k = 1000 if unidade == "MILLIMETRE" else 1
    f = casa(esquema, unidade)
    _grade(f, k, nivel(f, "Térreo"))
    m = novo(f, k)
    _recusa(m, lambda: _pa().criar(m.s, m.h, geo(m), fabrica=FAB), True, monkeypatch)
