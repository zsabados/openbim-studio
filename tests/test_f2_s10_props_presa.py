# SPDX-License-Identifier: AGPL-3.0-or-later
"""Parede presa que ganha porta depois continua presa (`paredes._presa` recusaria a parede com porta)."""
import pytest

from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s10_props_oraculo import A, _abrir, _limpa, _w, esquadria, geo, ler, mudar, um_passo  # noqa: F401


def test_presa_com_porta(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    PA.mudar(x.s, x.h, a, topo_preso=True)
    topo = geo(x, a).altura
    esquadria(x, a, 2.0)
    assert not ler(x, a)["altura"].editavel and ler(x, a)["altura"].motivo
    antes = x.foto()
    mudar(x, a, deslocamento=0.2)
    assert geo(x, a).altura == pytest.approx(topo - 0.2)
    um_passo(x, antes)
