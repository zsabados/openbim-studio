# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07b rodape G (acompanhar): quina de fora, parede de 25 cm com vizinha de 10 cm (ao mexer na vizinha). Mede a geometria gerada."""
import math

import pytest
from openbim_app import edicao, paredes as PA
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s07b_rodape_oraculo import E, RETO, _forma, _niveis, _ro


def _parede(x, n0, a, b, esp):
    tp = PA.criar_tipo(x.s, x.h, f"Alv {round(esp * 100)}", esp, "Alvenaria")
    return PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, esp, "eixo", tp), juntar=True)


def _ponta(graus):  # fim da vizinha de 3 m que sai de (3, 0)
    r = math.radians(graus)
    return 3.0 + 3.0 * math.cos(r), 3.0 * math.sin(r)


def _confere_quina(f, g, graus):
    """Costas e frente do rodape acabam no encontro com as costas e a frente do rodape da vizinha."""
    r, v = math.radians(graus), _forma(f, g)[0]
    for q in (0.0, E):
        y, afast = -(0.125 + q), 0.05 + q
        certo = 3.0 + math.sin(r) * afast + (y + math.cos(r) * afast) / math.tan(r)
        xs = v[abs(v[:, 1] - y) < 1e-5][:, 0]
        assert (xs.min(), xs.max()) == pytest.approx((0.0, certo), abs=2e-5)


@pytest.mark.parametrize("antes,depois", [(120.0, 90.0), (90.0, 30.0)])
def test_acompanha_por_fora_com_vizinha_fina(novo, antes, depois):
    RO = _ro()
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    a = _parede(x, n0, (0.0, 0.0), (3.0, 0.0), 0.25)
    b = _parede(x, n0, (3.0, 0.0), _ponta(antes), 0.10)
    [g] = RO.criar(x.s, x.h, (RO.face_da_parede(f, a, (1.0, -1.0)),), fabrica=RETO)
    edicao.mover_pontas(x.s, x.h, b, (3.0, 0.0), _ponta(depois))
    _confere_quina(f, g, depois)
