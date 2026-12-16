# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C6 parte e (Opus, rodada 4 depois da revisão REV13; só o Opus edita): pilar importado com aspecto de
forma (IfcShapeAspect com representação própria, PartOfProductDefinitionShape = corpo do pilar). Regras: spec F2-S06 §6;
contrato do c6/c6d (importa de lá); LOTE_OPUS_REV13 item 1 e baixo 2.
Contrato (metros na API), pelo recálculo dos níveis e por mudar_pilar (altura, rotação), IFC4 mm e IFC2X3 m:
  E1 Aspecto + camada (Body e Axis) + cor: validate 0 erros; nenhuma IfcShapeRepresentation sem dono; a camada segue
     uma só e só com o Body e o Axis atuais; um IfcStyledItem só, no sólido atual do Body; geometria na posição nova;
     Ctrl+Z/Ctrl+Y em 1 passo. O aspecto pode sair ou ficar (sair é o aceito desde C2/C3), mas nada dele fica solto.
  E2 Aspecto + cor, sem camada: nenhum IfcExtrudedAreaSolid fora de representação com dono, nenhum IfcStyledItem fora
     do sólido atual (o número de sólidos é o do Body mais o dos aspectos que ficaram; antes da edição era o mesmo).
  E3 Guarda: pilar sem aspecto, com camada, cor e Box, sai com as mesmas contagens de antes (c6d D1/D2).
Hoje falha: E1 (representação órfã presa na camada, validate reprova), E2 (sólido e estilo velhos soltos)."""
import math

import pytest
import ifcopenshell.util.element as UE
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s04_c4a_oraculo import aplicar, novo, um_passo  # noqa: F401
from test_f2_s06_c6_oraculo import ESQ2, _nv, abrir, gid, pil
from test_f2_s06_c6d_oraculo import CONTA, _conferir, _cores, _importar, _reps, _vaos
from test_f2_s06_c1a_oraculo import _es, valido


def _aspecto(m, g, camada):  # como vem de outro programa: aspecto com rep própria; cor no Body; camada em E1
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="importado"):
        r = _reps(m, g)
        if camada:
            m.f.createIfcPresentationLayerAssignment("S-ESTR", None, [r["Body"], r["Axis"]], None)
        ss = m.f.createIfcSurfaceStyle("Vermelho", "BOTH", [m.f.createIfcSurfaceStyleShading(m.f.createIfcColourRgb(None, 1., 0., 0.))])
        m.f.createIfcStyledItem(r["Body"].Items[0], [ss] if m.f.schema == "IFC4" else [m.f.createIfcPresentationStyleAssignment([ss])], None)
        ar = m.f.createIfcShapeRepresentation(r["Body"].ContextOfItems, "Body", "SweptSolid", [UE.copy_deep(m.f, r["Body"].Items[0])])
        m.f.createIfcShapeAspect([ar], "nucleo", None, True, m.f.by_guid(g).Representation)
    valido(m.f)  # nasce válido: o vermelho é só da edição


def _editar(m, g, via):
    if via == "nivel":
        aplicar(m, _nv().MudarCota(gid(m, "Cobertura"), 3.5 * m.k, False))
        return "Editar níveis", 3.5
    _es().mudar_pilar(m.s, m.h, g, **({"altura": 3.2} if via == "altura" else {"rotacao": math.pi / 2}))
    return "Editar pilar", 3.4 if via == "altura" else 0.2 + 2.81234567


@pytest.mark.parametrize("camada", [True, False], ids=["camada", "sem_camada"])
@pytest.mark.parametrize("via", ["nivel", "altura", "rotacao"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_aspecto_regravar(novo, esquema, unidade, via, camada):  # E1 e E2
    m = abrir(novo, esquema, unidade)
    g = pil(m, preso=via == "nivel")  # base 0,2
    _aspecto(m, g, camada)
    vao0, antes = _vaos(m, g)[0], m.foto()
    rot, topo = _editar(m, g, via)
    valido(m.f)
    assert not [r for r in m.f.by_type("IfcShapeRepresentation")
                if not r.OfProductRepresentation and not r.RepresentationMap and not r.OfShapeAspect], "representação sem dono"
    r = _reps(m, g)
    sol = r["Body"].Items[0]
    asp = [x for a in m.f.by_type("IfcShapeAspect") for x in a.ShapeRepresentations]
    assert all(a.PartOfProductDefinitionShape == m.f.by_guid(g).Representation for a in m.f.by_type("IfcShapeAspect")), "aspecto solto"
    assert len(m.f.by_type("IfcExtrudedAreaSolid")) == len(r["Body"].Items) + sum(len(x.Items) for x in asp), "sólido solto"
    assert [s.Item for s in m.f.by_type("IfcStyledItem")] == [sol] and _cores(sol) == ["Vermelho"], "estilo solto ou perdido"
    lay = m.f.by_type("IfcPresentationLayerAssignment")
    if camada:
        assert len(lay) == 1 and set(lay[0].AssignedItems) == {r["Body"], r["Axis"]}, "camada não segue o Body e o Axis atuais"
    else:
        assert not lay
    vao, lo, hi = _vaos(m, g)
    assert lo[2] == pytest.approx(0.2, abs=1e-6) and hi[2] == pytest.approx(topo, abs=1e-6), (lo[2], hi[2])
    if via == "rotacao":
        assert vao[0] == pytest.approx(vao0[1], abs=1e-6) and vao[1] == pytest.approx(vao0[0], abs=1e-6), "não girou"
    um_passo(m, antes, rot)


@pytest.mark.parametrize("via", ["nivel", "altura"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_sem_aspecto_igual(novo, esquema, unidade, via):  # E3 guarda
    m = abrir(novo, esquema, unidade)
    g = pil(m, preso=via == "nivel")
    _importar(m, g, "tudo")
    cont = {c: len(m.f.by_type(c)) for c in CONTA}
    _editar(m, g, via)
    _conferir(m, g, "tudo", cont)
