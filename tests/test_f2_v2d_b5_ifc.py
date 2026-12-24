# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B5: os 3 riscos de IFC importado da revisão do B1 (bloco partilhado, Position girada)."""
import pytest

from openbim_app import vistas_ifc as V
from test_f2_v2d_b1_oraculo import arquivo, bloco, criar


def _solido(f, g):
    return f.by_guid(g).Representation.Representations[0].Items[0]


@pytest.mark.parametrize("nivel", ("bloco", "solido", "definicao"))
@pytest.mark.parametrize("esquema", ("IFC2X3", "IFC4"))
def test_volume_partilhado_nao_arrasta_o_vizinho(esquema, nivel):
    f, _ = arquivo(esquema)
    a, b = criar(f), criar(f)
    if nivel == "bloco":
        _solido(f, b).TreeRootExpression = bloco(f, a)
    elif nivel == "solido":
        f.by_guid(b).Representation.Representations[0].Items = [_solido(f, a)]
    else:
        f.by_guid(b).Representation = f.by_guid(a).Representation
    antes = V.ler_quadro(f, b)
    V.mudar_profundidade(f, a, 7.5)
    assert V.ler_quadro(f, a).profundidade == pytest.approx(7.5)
    assert V.ler_quadro(f, b) == antes
    assert bloco(f, a).Position.Location.Coordinates[2] == pytest.approx(-bloco(f, a).ZLength)


@pytest.mark.parametrize("eixos", (((0., 0., 1.), (0., 1., 0.)), ((0., 0., -1.), (1., 0., 0.))))
def test_position_girada_so_para_ver(eixos):
    f, _ = arquivo("IFC4")
    g = criar(f)
    assert V.ler_quadro(f, g).vertical
    posicao = bloco(f, g).Position
    posicao.Axis, posicao.RefDirection = (f.create_entity("IfcDirection", DirectionRatios=d) for d in eixos)
    assert not V.ler_quadro(f, g).vertical
    n = len(list(f))
    with pytest.raises(ValueError):
        V.mudar_profundidade(f, g, 2.)
    assert len(list(f)) == n


def test_camada_e_estilo_nao_contam_como_partilha():
    import ifcopenshell.validate

    def erros(f):
        log = ifcopenshell.validate.json_logger()
        ifcopenshell.validate.validate(f, log)
        return len(log.statements)

    f, _ = arquivo("IFC4")
    g = criar(f)
    solido = _solido(f, g)
    forma = f.by_guid(g).Representation.Representations[0]
    f.create_entity("IfcPresentationLayerAssignment", Name="Corte", AssignedItems=[forma])
    estilo = f.create_entity("IfcSurfaceStyle", Side="BOTH", Styles=[f.create_entity(
        "IfcSurfaceStyleShading", SurfaceColour=f.create_entity("IfcColourRgb", Red=1., Green=0., Blue=0.))])
    f.create_entity("IfcStyledItem", Item=solido, Styles=[estilo])
    antes, n = erros(f), len(list(f))
    V.mudar_profundidade(f, g, 7.5)
    assert _solido(f, g) == solido and f.by_guid(g).Representation.Representations[0] == forma
    assert erros(f) == antes and len(list(f)) == n
