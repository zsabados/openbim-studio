# SPDX-License-Identifier: AGPL-3.0-or-later
"""Revisão F2-V2D-B6a2 (Opus): repasse de opções num eixo só e erro inesperado nos lados."""
import pytest

from openbim_app import edicao as ED, esquadrias as ES, pisos as PI
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s10_props_oraculo import _limpa, esquadria, mudar, pe, pilar  # noqa: F401
from test_f2_v2d_b6a2_oraculo import A, J120, _abrir, _comodo, _intacto, _w, mover


@pytest.mark.parametrize("v", [(0.0, 0.0, 0.65), (0.0, 0.4, 0.65)], ids=["so_altura", "atravessada"])
def test_continuar_chega_quando_so_a_altura_anda(novo, v):  # noqa: F811
    x = _abrir(novo)
    j = esquadria(x, _w(x, A), 2.0, J120, 1.0)
    _intacto(x, lambda: mover(x, j, v), pe().PrecisaContinuar)
    assert mover(x, j, v, continuar=True) is not None
    assert ES.ler(x.f, j).peitoril == pytest.approx(1.6, abs=1e-6)


def test_desconectar_vale_sem_altura(novo):  # noqa: F811
    x, _n1, ws, s = _comodo(novo)
    mover(x, ws[0], (0.0, -0.5, 0.0), desconectar=True)
    assert PI.solto(x.h, s)


def test_erro_inesperado_nos_lados_vira_recusa_e_nao_grava(novo, monkeypatch):  # noqa: F811
    x = _abrir(novo)
    c = pilar(x)

    def falha(*_a):
        raise RuntimeError("x")
    monkeypatch.setattr("openbim_app.niveis._mover", falha)
    _intacto(x, lambda: mover(x, c, (0.5, 0.4, 0.3)), ED.MoverInvalido)


def test_limite_da_altura_na_diagonal(novo):  # noqa: F811
    x = _abrir(novo)
    c = pilar(x)
    mudar(x, c, deslocamento=-50.0)
    with pytest.raises(pe().PropriedadeInvalida, match="distância fora da faixa"):
        mover(x, c, (0.5, 0.4, 1000.5))
