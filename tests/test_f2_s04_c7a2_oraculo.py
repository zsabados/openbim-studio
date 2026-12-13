# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo extra F2-S04-C7a2: consertos da revisao de `DesenhoParede`.

Contrato novo:
- Ponto com coordenada nao finita (NaN, inf) e IGNORADO em `clicar` e `mover`: sem inicio, sem pedido,
  fantasma e cursor inalterados.
- Texto digitado enorme (resultado nao finito ou estouro, ex.: "1e305" km, "1e400"): `texto_invalido` True,
  `enter` nao gera pedido.
- `simbolo` fora da tabela de unidades levanta ValueError no `__init__` (falha cedo).
- Comportamentos normais seguem (controles).
"""
import math

import pytest
from test_f2_s04_c7a_oraculo import _novo, _pronto

RUIM = [float("nan"), float("inf"), float("-inf")]


@pytest.mark.parametrize("v", RUIM)
@pytest.mark.parametrize("i", [0, 1])
def test_clicar_ponto_nao_finito_ignorado(v, i):
    p = [1.0, 1.0, 0.0]
    p[i] = v
    d = _novo()
    d.clicar(tuple(p))
    assert d._inicio is None  # nao virou inicio
    d = _pronto()
    d.mover((2.0, 0.0, 0.0))
    d.clicar(tuple(p))
    assert d.paredes_pedidas == [] and d._inicio == (0, 0, 0)
    assert d.fantasma()[1] == (2.0, 0.0, 0.0)


@pytest.mark.parametrize("v", RUIM)
def test_mover_nao_finito_ignorado_e_enter_sem_nan(v):
    d = _pronto()
    d.mover((v, 1.0, 0.0))
    assert d.fantasma() is None  # sem cursor valido
    d.digitar("3")
    d.enter()
    assert d.paredes_pedidas == []
    d.mover((4.0, 0.0, 0.0))
    d.mover((1.0, v, 0.0))
    assert d.fantasma()[1] == (4.0, 0.0, 0.0)  # cursor anterior mantido


@pytest.mark.parametrize("texto,simbolo", [("1e305", "km"), ("1e400", "m"), ("1e308", "km")])
def test_numero_enorme_recusado(texto, simbolo):
    d = _pronto(simbolo=simbolo)
    d.mover((1.0, 0.0, 0.0))
    d.digitar(texto)
    assert d.texto_invalido is True
    d.enter()
    assert d.paredes_pedidas == []
    assert all(math.isfinite(c) for c in d.fantasma()[1])


def test_simbolo_desconhecido_falha_cedo():
    with pytest.raises(ValueError):
        _novo(simbolo="xx")


def test_controles_comportamento_normal():
    d = _pronto()
    d.mover((0.0, 10.0, 0.0))
    d.digitar("3,5")
    d.enter()
    assert d.paredes_pedidas[0][1] == pytest.approx((0.0, 3.5, 0.0))
    d = _pronto(simbolo="cm")
    d.mover((9.0, 0.0, 0.0))
    d.digitar("350")
    d.enter()
    assert d.paredes_pedidas[0][1] == pytest.approx((3.5, 0.0, 0.0))
    d.clicar((3.5, 2.0, 0.0))  # encadeia
    assert len(d.paredes_pedidas) == 2
