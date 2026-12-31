# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reconferencia do corte na prancha: cache velho descartado e peca com duas formas Body desenhada inteira."""
import pytest

import test_f2_desemp_corte_corpo_e_tapa as C
import test_f2_desemp_o2_6_corte_prancha_oraculo as T
from openbim_app.desenho import cache


def test_cache_de_desenho_anterior_ao_conserto_e_descartado():
    assert int(cache.VERSAO_MODULO) >= 3  # ate "2" o disco pode guardar corte sem a parede


@pytest.mark.parametrize("corpo_primeiro", [True, False])
@pytest.mark.parametrize("vao", [True, False])
def test_peca_com_duas_formas_body_sai_inteira(vao, corpo_primeiro):
    f, _pav, par = C._cena(1.0, vao)
    corpo = par.Representation.Representations[0]
    rep = f.create_entity("IfcShapeRepresentation", ContextOfItems=corpo.ContextOfItems, RepresentationIdentifier="Body",
                          RepresentationType="SweptSolid", Items=[T._solid_box(f, 0.2, -0.6, 0.0, 0.6, 0.5, 0.4)])
    par.Representation.Representations = [corpo, rep] if corpo_primeiro else [rep, corpo]
    ys = [y for _x, y in C._pontos(f, T._criar_vista_direcao(f, "+Y", origem=(2.5, 0.0, 1.4)))]
    assert max(ys) - min(ys) == pytest.approx(2.8, abs=1e-3)
