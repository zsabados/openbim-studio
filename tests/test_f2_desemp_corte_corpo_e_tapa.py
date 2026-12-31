# SPDX-License-Identifier: AGPL-3.0-or-later
"""Corte na prancha híbrido: vale o corpo da peça com mais de uma representação, e a parede encostada no plano esconde o que está atrás."""
import math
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


def _linhas_do_pilar(f, gid, hibrido):
    """Soma das linhas entre as cotas do pilar (0,5 a 1,5 m; 2,9 a 3,9 no papel)."""
    svg = CO.gerar_corte(f, gid, motor_visivel=True, motor_aberturas=hibrido).svg
    total = 0.0
    for d in re.findall(r'\bd="([^"]+)"', svg):
        pts = [tuple(map(float, p)) for p in re.findall(r"([-\d.e]+),([-\d.e]+)", d)]
        total += sum(math.dist(a, b) for a, b in zip(pts, pts[1:]) if all(2.899 < p[1] < 3.901 for p in (a, b)))
    return total


@pytest.mark.parametrize("hibrido", [True, False])
@pytest.mark.parametrize("peca,x,visivel", [("parede", 2.0, 0.0), ("parede", 3.1, 1.8), ("parede", 3.6, 3.6), ("obliqua", 2.0, 0.0),
                                            ("obliqua", 3.6, 3.6), ("porta", 1.6, 0.0), ("janela", 1.6, 0.0)])
def test_peca_com_face_no_plano_esconde_e_o_vao_deixa_ver(peca, x, visivel, hibrido):
    if peca in ("parede", "obliqua"):
        f, pav, _par = _cena(0.0, True)
    else:
        f, (pav,) = X.estrutura("IFC4", off=(0, 0), n_pav=1)
        ctx = f.by_type("IfcGeometricRepresentationContext")[0]
        X.conter(f, pav, T._add_porta_multisolido(f, ctx, 1.0, 0.0, 0.04, largura=2.0) if peca == "porta" else
                 T._add_janela_mapped(f, ctx, "J", 1.0, 0.0, 0.0, 2.0, 2.0, 0.0, 0.02))  # batente dos dois lados do plano
    X.conter(f, pav, X.caixa(f, "IfcColumn", "M", x, 1.0, 0.5, 0.8, 0.6, 1.0))
    direcao, origem = "+Y", (2.5, 0.0, 1.4)
    if peca == "obliqua":
        c, s = math.cos(math.radians(30.0)), math.sin(math.radians(30.0))
        for e in f.by_type("IfcWall") + f.by_type("IfcOpeningElement") + f.by_type("IfcColumn"):
            p = e.ObjectPlacement.RelativePlacement
            px, py, pz = p.Location.Coordinates
            p.Location = X._pt(f, c * px - s * py, s * px + c * py, pz)
            p.Axis = f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
            p.RefDirection = f.create_entity("IfcDirection", DirectionRatios=(c, s, 0.0))
        direcao, origem = "30", (2.5 * c, 2.5 * s, 1.4)
    gid = T._criar_vista_direcao(f, direcao, origem=origem)
    assert _linhas_do_pilar(f, gid, hibrido) == pytest.approx(visivel, abs=1e-3)
