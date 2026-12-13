# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C1e (Opus): 2 achados restantes da 4ª revisão do motor de parede.
(1) `criar` com nível cujo ObjectPlacement é IfcGridPlacement: ParedeInvalida, arquivo intacto, sem passo de Desfazer,
histórico não quebrado. (2) `ler` em parede nossa cuja posição ganhou Location 2D: ParedeInvalida (nunca ValueError).
Endurecimento geral de `ler` (offset fora das linhas, nível IfcBuilding etc.) é do C3, fora daqui."""
import ifcopenshell.guid
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, criar, geo
from test_f2_s04_c1b_oraculo import _intacto
from openbim_app import vistas_ifc as V

FAB = ("Parede 15 cm", "Alvenaria")


def test_nivel_grid_placement(novo):
    P, f = _pa(), casa()
    n = nivel(f, "Térreo")
    g = f.create_entity("IfcGrid", GlobalId=ifcopenshell.guid.new(), **V._kw(f))
    ax = lambda t, p: f.createIfcGridAxis(t, f.createIfcPolyline([f.createIfcCartesianPoint((0., 0.)), f.createIfcCartesianPoint(p)]), True)
    g.UAxes, g.VAxes = [ax("A", (10000., 0.))], [ax("1", (0., 10000.))]
    g.ObjectPlacement = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0., 0., 0.))))
    n.ObjectPlacement = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection([g.UAxes[0], g.VAxes[0]], (0., 0., 0.)), None)
    m = novo(f, 1000)
    antes = m.foto()
    with pytest.raises(P.ParedeInvalida):
        P.criar(m.s, m.h, geo(m), fabrica=FAB)
    _intacto(m, antes)


@pytest.mark.parametrize("loc2d", [False, True], ids=["controle", "location_2d"])
def test_ler_location_2d(novo, loc2d):
    P, m = _pa(), novo(casa(), 1000)
    w = criar(m, linha="direita")
    assert P.ler(m.f, w.GlobalId).linha == "direita"  # controle: criar e ler normais
    if not loc2d:
        return
    with m.s.escrever(espera=0.2) as esc, m.h.transacao(esc, rotulo="estragar"):
        w.ObjectPlacement.RelativePlacement.Location = m.f.createIfcCartesianPoint((1000., 2000.))
    antes, passos = m.foto(), len(m.h._lh)
    with pytest.raises(P.ParedeInvalida):
        P.ler(m.f, w.GlobalId)
    assert R.diferencas(antes, m.foto()) == [] and len(m.h._lh) == passos and not m.h._quebrado
