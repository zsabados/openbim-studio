# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo extra F2-S04-C1b (Opus): consertos da revisão do C1. Valida entrada ANTES da transação (nunca HistoricoQuebrado):
(1) criar recusa p1/p2/base não finitos ou base fora de [-1000, 1000] m; (2) criar_tipo e fabrica recusam material None, vazio,
só espaços ou não-texto, e nome não-texto; sempre ParedeInvalida, arquivo intacto, sem passo."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, criar

NAN, INF = float("nan"), float("inf")
MAT = [None, "", "   ", 5, b"x"]


def _intacto(m, antes):
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer and not m.h._quebrado


@pytest.mark.parametrize("kw", [dict(p2=(NAN, 2.0)), dict(p2=(INF, 2.0)), dict(p1=(-INF, 2.0)), dict(p1=(1.0, NAN)), dict(base=NAN),
                                dict(base=INF), dict(base=-INF), dict(base=1000.5), dict(base=-1001.0)])
def test_criar_recusa_nao_finito(novo, kw):
    m = novo(casa(), 1000)
    antes = m.foto()
    with pytest.raises(_pa().ParedeInvalida):
        criar(m, **kw)
    _intacto(m, antes)


@pytest.mark.parametrize("mat", MAT)
def test_material_invalido(novo, mat):
    P, m = _pa(), novo(casa(), 1000)
    antes = m.foto()
    with pytest.raises(P.ParedeInvalida):
        P.criar_tipo(m.s, m.h, "Tipo A", 0.1, mat)
    _intacto(m, antes)
    with pytest.raises(P.ParedeInvalida):
        criar(m, fabrica=("Parede 15 cm", mat))
    _intacto(m, antes)


def test_nome_nao_texto(novo):
    P, m = _pa(), novo(casa(), 1000)
    antes = m.foto()
    with pytest.raises(P.ParedeInvalida):
        P.criar_tipo(m.s, m.h, 5, 0.1, "Alvenaria")
    _intacto(m, antes)


def test_controles_verdes(novo):
    P, m = _pa(), novo(casa(), 1000)
    P.criar_tipo(m.s, m.h, "Tipo A", 0.1, "Alvenaria")
    assert criar(m, base=-1000.0, p2=(4.0, 6.0)) and m.h.pode_desfazer and not m.h._quebrado
