# SPDX-License-Identifier: AGPL-3.0-or-later
"""Corte na prancha híbrido: vale o corpo da peça com mais de uma representação, e a parede encostada no plano esconde o que está atrás."""
import re

import ifcopenshell.guid
import pytest

import s06_t07_aux as X
import test_f2_desemp_o2_6_corte_prancha_oraculo as T
from openbim_app.desenho import corte as CO


def _pontos(f, gid):
    svg = CO.gerar_corte(f, gid, motor_visivel=True, motor_aberturas=True).svg
    return [tuple(map(float, p)) for d in re.findall(r'\bd="([^"]+)"', svg) for p in re.findall(r"[ML]\s*([-\d.e]+),([-\d.e]+)", d)]


def _cena(y, vao):
    f, (pav,) = X.estrutura("IFC4", off=(0, 0), n_pav=1)
    par = X.caixa(f, "IfcWall", "P", 0, y, 0, 5, 0.15, 2.8)
    X.conter(f, pav, par)
    if vao:
        v = X.caixa(f, "IfcOpeningElement", "V", 3.5, y - 0.1, 0.0, 1.0, 0.4, 2.1)
        f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=par,
                        RelatedOpeningElement=v, **X.kw(f))
    return f, pav, par


@pytest.mark.parametrize("corpo_primeiro", [True, False])
@pytest.mark.parametrize("extra", ["Clearance", "FootPrint"])
def test_parede_com_vao_e_outra_representacao_nao_some(extra, corpo_primeiro):
    f, _pav, par = _cena(1.0, True)
    corpo = par.Representation.Representations[0]
    if extra == "Clearance":
        item, tipo = T._solid_box(f, 0.2, -0.6, 0.0, 0.6, 0.5, 0.4), "SweptSolid"
    else:
        pts = [f.create_entity("IfcCartesianPoint", Coordinates=c) for c in ((0., 0.), (1., 0.), (1., .1), (0., .1), (0., 0.))]
        item, tipo = f.create_entity("IfcAnnotationFillArea", OuterBoundary=f.create_entity("IfcPolyline", Points=pts)), "Annotation2D"
    rep = f.create_entity("IfcShapeRepresentation", ContextOfItems=corpo.ContextOfItems, RepresentationIdentifier=extra,
                          RepresentationType=tipo, Items=[item])
    par.Representation.Representations = [corpo, rep] if corpo_primeiro else [rep, corpo]
    ys = [y for _x, y in _pontos(f, T._criar_vista_direcao(f, "+Y", origem=(2.5, 0.0, 1.4)))]
    assert max(ys) - min(ys) == pytest.approx(2.8, abs=1e-3)


def test_parede_encostada_no_plano_esconde_o_que_esta_atras():
    f, pav, _par = _cena(0.0, False)
    X.conter(f, pav, X.caixa(f, "IfcColumn", "M", 2, 1.0, 0.5, 0.8, 0.6, 1.0))
    xs = {round(x, 2) for x, _y in _pontos(f, T._criar_vista_direcao(f, "+Y", origem=(2.5, 0.0, 1.4)))}
    assert not xs & {4.5, 5.3}, "o pilar atrás da parede apareceu"
