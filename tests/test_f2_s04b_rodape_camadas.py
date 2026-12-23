# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04b + S07b: o rodapé nasce na face de uma parede com camadas e acompanha quando ela anda."""
import pytest
from openbim_app import edicao as ED

from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import T, _tipo, _wc
from test_f2_s04c_oraculo import _abrir
from test_f2_s07b_rodape_oraculo import E, RETO, _manchas, _ro


def test_rodape_acompanha_parede_com_camadas(novo):  # noqa: F811
    x, ro = _abrir(novo), _ro()
    w = _wc(x, ((0, 0), (4, 0)), _tipo(x))
    [g] = ro.criar(x.s, x.h, (ro.face_da_parede(x.f, w, (2.0, 1.0)),), fabrica=RETO)
    for dy in (0.0, 1.0):
        if dy:
            ED.mover(x.s, x.h, [w], (0.0, dy, 0.0))
        [(_x0, y0, _x1, y1)] = _manchas(x.f, g)
        assert (y0, y1) == pytest.approx((T / 2 + dy, T / 2 + E + dy), abs=1e-6)
