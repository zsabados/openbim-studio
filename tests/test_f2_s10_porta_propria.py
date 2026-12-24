# SPDX-License-Identifier: AGPL-3.0-or-later
"""Porta com desenho próprio que divide a posição com a parede (arquivo de fora): só ela anda."""
import numpy as np

from openbim_app import esquadrias as ES
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, _abrir, _w
from test_f2_s10_porta_propria_oraculo import _mundo, _propria
from test_f2_s10_props_oraculo import _limpa, esquadria, mudar  # noqa: F401


def test_posicao_dividida_com_a_parede(novo):  # noqa: F811
    x = _abrir(novo)
    p, q = _propria(x, a := _w(x, A), 1.0), esquadria(x, a, 3.0)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="dividida"):
        esc.arquivo.by_guid(p).ObjectPlacement = esc.arquivo.by_guid(a).ObjectPlacement
    for agir, anda in ((lambda: ES.mudar(x.s, x.h, p, pos_m=1.5), (0.5, 0.0, 0.0)),
                       (lambda: mudar(x, a, deslocamento=0.4), (0.0, 0.0, 0.4))):
        antes = {g: _mundo(x, g)[:3, 3] for g in (p, q, a)}
        assert agir() is not None
        np.testing.assert_allclose(_mundo(x, p)[:3, 3] - antes[p], anda, atol=1e-6)
        dz = (0.0, 0.0, anda[2])
        for g in (q, a):
            np.testing.assert_allclose(_mundo(x, g)[:3, 3] - antes[g], dz, atol=1e-6)
