# SPDX-License-Identifier: AGPL-3.0-or-later
"""Forro importado com CEILING so no tipo (peca sem PredefinedType) continua sendo forro editavel."""
import pytest

from openbim_app import forros, pisos
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import _niveis


@pytest.mark.parametrize("predef", [None, "NOTDEFINED"])
def test_ceiling_so_no_tipo(novo, predef):  # noqa: F811
    f = casa()
    x = novo(f)
    ret = ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0))
    geo = forros.GeoForro(_niveis(f)[0].GlobalId, (pisos.Regiao(ret, ()),), 2.6, None)
    g = forros.criar(x.s, x.h, geo, fabrica=forros.TIPOS_FABRICA[0])
    with x.s.escrever(espera=0.2) as esc, x.h.transacao(esc, rotulo="predefinido so no tipo"):
        f.by_guid(g).PredefinedType = predef
    assert forros.reconhecer_editavel(f, g).estado == "editavel"
    assert forros.ler(f, g).altura == pytest.approx(2.6)
    assert pisos._eh(f.by_guid(g), pisos.FORRO)
