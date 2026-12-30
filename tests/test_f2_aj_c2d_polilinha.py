# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-AJ-C2D: só a polilinha dividida (IFC de fora), caso que o oráculo não cobre."""
from collections import Counter

import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_aj_c2d_oraculo import (
    A0, ACOES, CLASSES, MUNDO, _confere_2d, _confere_parado, _desenhar, _estilos, f)  # noqa: F401
from test_f2_s13_v02_oraculo import _abrir, _ida_e_volta, _passo
from test_f2_s13_v07_oraculo import _criar, _erros, _soltos


def _dividir_polilinha(f, d1, d2):
    a, b = (f.by_guid(d).Representation.Representations[0] for d in (d1, d2))
    if b.Items[0].is_a("IfcAnnotationFillArea"):
        velha, b.Items[0].OuterBoundary, nova = b.Items[0].OuterBoundary, a.Items[0].OuterBoundary, None
    else:
        velha, b.Items = b.Items[0], [a.Items[0]]
    for s in [i for i in f.get_inverse(velha) if i.is_a("IfcStyledItem")]:
        f.remove(s)
    pontos = velha.Points
    f.remove(velha)
    for p in set(pontos):
        f.remove(p)


@pytest.mark.parametrize("classe", CLASSES)
@pytest.mark.parametrize("acao", ["mover", "inverter"])
def test_polilinha_dividida_com_outro_corte(f, acao, classe):
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    c = _abrir(f)
    da, db = (_desenhar(c, g, classe) for g in (a, b))
    _passo(c, _dividir_polilinha, da, db)
    estilos, soltos, erros = _estilos(f, da), _soltos(f), _erros(f)
    n_areas = len(f.by_type("IfcAnnotationFillArea"))
    fn, xs, mundo, *_ = ACOES[acao]
    _ida_e_volta(c, lambda: _passo(c, fn, b))
    _confere_2d(f, b, db, xs["norte"], mundo["norte"], classe)
    _confere_parado(f, a, da, classe)
    assert _estilos(f, da) == estilos and all(s for _, s in _estilos(f, db))
    assert len(f.by_type("IfcAnnotationFillArea")) == n_areas, "área antiga ficou solta"
    assert _soltos(f) <= soltos, "ficou entidade solta"
    assert _erros(f) - erros == Counter(), "erro novo no validador"


@pytest.mark.parametrize("acao", ["mover", "inverter"])
def test_area_de_fora_sem_estilo(f, acao):
    a, b = _criar(f), _criar(f, titulo="Corte BB")
    c = _abrir(f)
    da, db = (_desenhar(c, g, "area") for g in (a, b))
    _passo(c, _dividir_polilinha, da, db)

    def sem_estilo(f):
        area = f.by_guid(db).Representation.Representations[0].Items[0]
        for s in [i for i in f.get_inverse(area) if i.is_a("IfcStyledItem")]:
            f.remove(s)

    _passo(c, sem_estilo)
    soltos, n_areas = _soltos(f), len(f.by_type("IfcAnnotationFillArea"))
    fn, xs, mundo, *_ = ACOES[acao]
    _ida_e_volta(c, lambda: _passo(c, fn, b))
    _confere_2d(f, b, db, xs["norte"], mundo["norte"], "area")
    _confere_parado(f, a, da, "area")
    assert len(f.by_type("IfcAnnotationFillArea")) == n_areas
    assert _soltos(f) <= soltos
