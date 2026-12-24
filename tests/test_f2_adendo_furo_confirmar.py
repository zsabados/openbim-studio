# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adendo do PO (S05-25): furo de piso/forro se desenha e se confirma com os mesmos botões do contorno."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import forros, pisos
from test_f2_s05_m2a_oraculo import _niveis
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (fixture)
from test_f2_s07b_forro_oraculo_ui import _barra, _ferramenta, app  # noqa: F401

FURO = ((1.0, 1.0), (2.0, 1.0), (2.0, 2.0))


def _cena_furo(novo):  # noqa: F811
    x = novo(casa())
    n0 = _niveis(x.f)[0].GlobalId
    b = _barra(x, n0)
    ferr, _ = _ferramenta(x, n0, b)
    ret = ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0))
    g = forros.criar(x.s, x.h, forros.GeoForro(n0, (pisos.Regiao(ret, ()),), 2.6, None), fabrica=forros.TIPOS_FABRICA[0])
    return x, g, ferr, b


def test_furo_confirma_e_cancela_pelos_botoes(app, novo):  # noqa: F811
    x, g, ferr, b = _cena_furo(novo)
    visivel = lambda: b._btn_confirmar.isVisibleTo(b) and b._btn_cancelar.isVisibleTo(b)
    ferr.iniciar_furo(g)
    assert b.forma() == "comodo" and visivel() and not b._btn_confirmar.isEnabled()
    for p in FURO:
        ferr._adicionar_ponto(p)
    assert b._btn_confirmar.isEnabled()
    ferr.confirmar_contorno()
    assert len(forros.ler(x.f, g).regioes[0].furos) == 1 and not visivel()
    ferr.iniciar_furo(g)
    ferr._adicionar_ponto(FURO[0])
    ferr.cancelar_contorno()
    assert not visivel() and ferr._modo() == "comodo" and len(forros.ler(x.f, g).regioes[0].furos) == 1
