# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S05-C1a2: criar, gravar (_gravar/_regravar), ler (forma própria) e normalização de piso.
Decisões em docs/state/reports/F2-S05-C1a2-decisoes.md. Unidades da API: metros e coordenadas do mundo."""
import math
import sys

import ifcopenshell.geom
import ifcopenshell.guid
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, mover, nivel, novo  # noqa: F401

ESQ = [("IFC4", "MILLIMETRE"), ("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE"), ("IFC2X3", "METRE")]
LAJE = ("Concreto", 0.10, "estrutura")
PISO = [LAJE, ("Argamassa", 0.03, "acabamento"), ("Ceramica", 0.01, "acabamento")]
E_PISO = 0.14
RET = ((1.0, 2.0), (5.0, 2.0), (5.0, 5.0), (1.0, 5.0))  # 4x3 = 12 m²
QUAD = ((1.0, 1.0), (5.0, 1.0), (5.0, 5.0), (1.0, 5.0))


def _pi():
    import openbim_app.pisos as P
    return P


@pytest.fixture(autouse=True)
def _sem_edit_placement(monkeypatch):
    R.exigir()
    import ifcopenshell.api.geometry as G
    orig = G.edit_object_placement

    def vigia(*a, **kw):
        q = sys._getframe(1)
        while q:
            assert q.f_globals.get("__name__") != "openbim_app.pisos", "pisos não usa edit_object_placement"
            q = q.f_back
        return orig(*a, **kw)
    monkeypatch.setattr(G, "edit_object_placement", vigia)
    monkeypatch.setattr(sys.modules["ifcopenshell.api.geometry.edit_object_placement"], "edit_object_placement", vigia)


def _body(slab):
    [r] = [r for r in slab.Representation.Representations if r.RepresentationIdentifier == "Body"]
    assert r.RepresentationType == "SweptSolid"
    return r


def _mat(e):  # usage do piso ou layer set do tipo
    [u] = [r.RelatingMaterial for r in e.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    return u


def _tipo(f, slab):
    [t] = [r.RelatingType for r in f.by_type("IfcRelDefinesByType") if slab in r.RelatedObjects]
    return t


def _area_s(pts):  # área assinada com origem no 1º vértice (sem cancelamento em coordenadas grandes)
    (ox, oy), n = pts[0], len(pts)
    return 0.5 * math.fsum((pts[i][0] - ox) * (pts[(i + 1) % n][1] - oy) - (pts[(i + 1) % n][0] - ox) * (pts[i][1] - oy) for i in range(n))


def _pts_mundo(slab, ex, c, k):
    m = U.get_local_placement(slab.ObjectPlacement) @ (U.get_axis2placement(ex.Position) if ex.Position else numpy.eye(4))
    return numpy.array([(m @ (p.Coordinates[0], p.Coordinates[1], 0.0, 1.0))[:2] / k for p in c.Points[:-1]])


def _confere_ifc_geo(slab, k, esperadas):
    assert numpy.allclose(U.get_local_placement(slab.ObjectPlacement)[:2, 3] / k, esperadas[0].contorno[0], atol=1e-6)
    itens = _body(slab).Items
    assert len(itens) == len(esperadas)
    for ex, rg in zip(itens, esperadas):
        pr, inner = ex.SweptArea, getattr(ex.SweptArea, "InnerCurves", ()) or ()
        assert pr.is_a() == ("IfcArbitraryProfileDefWithVoids" if rg.furos else "IfcArbitraryClosedProfileDef")
        assert len(inner) == len(rg.furos)
        for c, esp, sinal in [(pr.OuterCurve, rg.contorno, 1), *[(ic, fe, -1) for ic, fe in zip(inner, rg.furos)]]:
            assert c.is_a("IfcPolyline") and len(c.Points) == len(esp) + 1
            assert c.Points[0].Coordinates == c.Points[-1].Coordinates
            pts = _pts_mundo(slab, ex, c, k)
            assert _area_s(pts) * sinal > 0 and numpy.allclose(pts, esp, atol=1e-6)


def _confere_faixas_z(f, slab, k, zn, disl, esperada):
    u, esp_tot = _mat(slab), math.fsum(e for _, e, _ in esperada)
    assert u.is_a("IfcMaterialLayerSetUsage") and (u.LayerSetDirection, u.DirectionSense) == ("AXIS3", "POSITIVE")
    assert u.OffsetFromReferenceLine == -round(esp_tot * k, 6) and (f.schema != "IFC4" or u.ReferenceExtent is None)
    z_ref = U.get_local_placement(slab.ObjectPlacement)[2, 3] / k
    assert z_ref == pytest.approx(zn + disl, abs=1e-6)
    z, z0, lys = z_ref + u.OffsetFromReferenceLine / k, zn + disl - esp_tot, u.ForLayerSet.MaterialLayers
    assert len(lys) == len(esperada)
    for ly, (m_esp, e_esp, _) in zip(lys, esperada):
        dz = float(ly.LayerThickness) / k
        assert ly.Material.Name == m_esp  # mata: camadas invertidas no IFC
        assert z == pytest.approx(z0, abs=1e-6) and z + dz == pytest.approx(z0 + e_esp, abs=1e-6)
        z, z0 = z + dz, z0 + e_esp
    assert z0 == pytest.approx(zn + disl, abs=1e-6)


def _confere_shape(slab, zn, disl, esp_tot, area, regioes):
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    g = ifcopenshell.geom.create_shape(s, slab).geometry
    v = numpy.array(g.verts).reshape(-1, 3)
    p = v[numpy.array(g.faces).reshape(-1, 3)]
    vol = abs(float(numpy.sum(numpy.einsum("ij,ij->i", p[:, 0], numpy.cross(p[:, 1], p[:, 2])))) / 6.0)
    xs, ys = [p[0] for r in regioes for p in r.contorno], [p[1] for r in regioes for p in r.contorno]
    for col, mn, mx in ((0, min(xs), max(xs)), (1, min(ys), max(ys)), (2, zn + disl - esp_tot, zn + disl)):
        assert v[:, col].min() == pytest.approx(mn, abs=1e-6) and v[:, col].max() == pytest.approx(mx, abs=1e-6)
    assert vol == pytest.approx(area * esp_tot, abs=1e-6)


def _confere_regioes(lidas, esperadas):
    assert isinstance(lidas, tuple) and len(lidas) == len(esperadas)
    for rl, re_ in zip(lidas, esperadas):
        assert isinstance(rl.contorno, tuple) and isinstance(rl.furos, tuple)
        assert numpy.allclose(rl.contorno, re_.contorno, atol=1e-6) and len(rl.furos) == len(re_.furos)
        for fl, fe in zip(rl.furos, re_.furos):
            assert numpy.allclose(fl, fe, atol=1e-6)


def _ciclo(m, antes, depois, passos=1, vazio=False):  # Desfazer volta ao antes (histórico vazio se pedido), Refazer ao depois
    assert all(mover(m, True) for _ in range(passos)) and R.diferencas(antes, m.foto()) == []
    assert not (vazio and m.h.pode_desfazer)
    assert all(mover(m, False) for _ in range(passos)) and R.diferencas(depois, m.foto()) == []


@pytest.mark.parametrize("solo", [False, True])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_matriz_esquema_unidade_solo_nivel_girado(novo, esquema, unidade, solo):
    P, k = _pi(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa(esquema, unidade)
    n = nivel(f, "Cobertura")  # girado 90° e fora da origem
    n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint((2.0 * k, -1.0 * k, 3.0 * k)), f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection((0.0, 1.0, 0.0)))
    m, rels = novo(f, k), len(f.by_type("IfcRelContainedInSpatialStructure"))
    antes, disl, reg = m.foto(), (0.20 if solo else -0.05), P.Regiao(RET, ())
    gid = P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (reg,), disl, None, solo), fabrica=("Piso ceramico", PISO))
    assert m.h.rotulo_desfazer == "Criar piso"
    s, tp = f.by_guid(gid), _tipo(f, f.by_guid(gid))
    assert s.is_a() == "IfcSlab" and s.Name == tp.Name == "Piso ceramico" and s.PredefinedType == ("BASESLAB" if solo else "FLOOR")
    assert [r.RelatingStructure for r in s.ContainedInStructure] == [n]
    assert len(f.by_type("IfcRelContainedInSpatialStructure")) == rels and s.ObjectPlacement.PlacementRelTo == n.ObjectPlacement
    mw = U.get_local_placement(s.ObjectPlacement)
    assert numpy.allclose(mw[:3, 3], (1.0 * k, 2.0 * k, (3.0 + disl) * k), atol=1e-6 * k)
    assert numpy.allclose(mw[:3, :3], numpy.eye(3), atol=1e-9)  # mata: x sem inv(mn)
    assert s.ObjectPlacement.RelativePlacement.Location.Coordinates[2] == pytest.approx(disl * k, abs=1e-9 * k)
    [ex], e_u = _body(s).Items, round(E_PISO * k, 6)
    assert ex.is_a("IfcExtrudedAreaSolid") and tuple(ex.ExtrudedDirection.DirectionRatios) == (0.0, 0.0, 1.0)
    assert ex.Depth == e_u and numpy.allclose(ex.Position.Location.Coordinates, (0.0, 0.0, -e_u), atol=1e-9 * k)
    _confere_ifc_geo(s, k, (reg,))
    assert _mat(s).ForLayerSet == _mat(tp)
    _confere_faixas_z(f, s, k, 3.0, disl, PISO)
    _confere_shape(s, 3.0, disl, E_PISO, 12.0, (reg,))
    lido = P.ler(f, gid)
    assert (lido.nivel, lido.tipo, lido.solo) == (n.GlobalId, tp.GlobalId, solo) and lido.deslocamento == pytest.approx(disl, abs=1e-6)
    _confere_regioes(lido.regioes, (reg,))
    valido(f)
    _ciclo(m, antes, m.foto(), vazio=True)


@pytest.mark.parametrize("esquema,unidade,disl", [("IFC4", "MILLIMETRE", 0.0), ("IFC4", "MILLIMETRE", -0.05), ("IFC4", "MILLIMETRE", 0.20),
                                                  ("IFC4", "METRE", -0.05), ("IFC2X3", "MILLIMETRE", 0.20), ("IFC2X3", "METRE", 0.0)])
def test_deslocamentos_e_nivel_sem_relacao(novo, esquema, unidade, disl):
    from openbim_app import vistas_ifc as V
    P, k = _pi(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa(esquema, unidade)
    nv = f.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), **V._kw(f), Name="Subsolo", CompositionType="ELEMENT",
                         Elevation=-2.5 * k, ObjectPlacement=f.createIfcLocalPlacement(f.by_type("IfcBuilding")[0].ObjectPlacement,
                         f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, -2.5 * k)))))
    assert not nv.ContainsElements
    m, r1, r2 = novo(f, k), P.Regiao(RET, ()), P.Regiao(((6.0, 2.0), (8.0, 2.0), (8.0, 4.0), (6.0, 4.0)), ())
    antes = m.foto()
    gid1 = P.criar(m.s, m.h, P.GeoPiso(nv.GlobalId, (r1,), disl, None, False), fabrica=("Piso ceramico", PISO))
    gid2 = P.criar(m.s, m.h, P.GeoPiso(nv.GlobalId, (r2,), disl, None, False), fabrica=("Piso ceramico", PISO))
    assert len(nv.ContainsElements) == 1 and len(f.by_type("IfcSlabType")) == 1
    for gid, reg, area in ((gid1, r1, 12.0), (gid2, r2, 4.0)):
        _confere_faixas_z(f, f.by_guid(gid), k, -2.5, disl, PISO)
        _confere_ifc_geo(f.by_guid(gid), k, (reg,))
        _confere_shape(f.by_guid(gid), -2.5, disl, E_PISO, area, (reg,))
        assert P.ler(f, gid).deslocamento == pytest.approx(disl, abs=1e-6)
        _confere_regioes(P.ler(f, gid).regioes, (reg,))
    valido(f)
    _ciclo(m, antes, m.foto(), 2, vazio=True)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_furo_e_duas_regioes(novo, esquema, unidade):
    P, k = _pi(), 1000 if unidade == "MILLIMETRE" else 1
    m = novo(casa(esquema, unidade), k)
    n = nivel(m.f, "Térreo")
    furo_ah, furo_esp = ((2.0, 3.0), (3.0, 3.0), (3.0, 4.0), (2.0, 4.0)), ((2.0, 3.0), (2.0, 4.0), (3.0, 4.0), (3.0, 3.0))
    antes, reg1 = m.foto(), P.Regiao(RET, (furo_esp,))
    g1 = P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(RET, (furo_ah,)),), 0.0, None, False), fabrica=("Piso ceramico", PISO))
    _confere_ifc_geo(m.f.by_guid(g1), k, (reg1,))
    _confere_shape(m.f.by_guid(g1), 0.0, 0.0, E_PISO, 11.0, (reg1,))
    _confere_regioes(P.ler(m.f, g1).regioes, (reg1,))
    r_b, r_a = ((10.0, 2.0), (12.0, 2.0), (12.0, 4.0), (10.0, 4.0)), ((0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0))
    esp2 = (P.Regiao(r_a, ()), P.Regiao(r_b, ()))
    g2 = P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(r_b, ()), P.Regiao(r_a, ())), 0.0, None, False), fabrica=("Laje 10 cm", [LAJE]))
    _confere_ifc_geo(m.f.by_guid(g2), k, esp2)
    _confere_shape(m.f.by_guid(g2), 0.0, 0.0, 0.10, 8.0, esp2)
    _confere_regioes(P.ler(m.f, g2).regioes, esp2)
    valido(m.f)
    _ciclo(m, antes, m.foto(), 2)


def test_normalizacao_contorno_e_furos(novo):
    P, k = _pi(), 1000
    m = novo(casa("IFC4", "MILLIMETRE"), k)
    n = nivel(m.f, "Térreo")
    # Horário, fora do menor (y,x), duplicado, vértice a 0,5 mm, colineares e final quase igual ao inicial (<1 mm)
    bruto = [(6.0, 5.0), (6.0, 5.0), (6.0, 3.0), (6.0, 1.0), (3.0, 1.0), (1.0, 1.0), (1.0005, 1.0), (1.0, 5.0), (3.5, 5.0), (6.0005, 5.0)]
    f2_ah, f1_ah = ((4.0, 2.0), (5.0, 2.0), (5.0, 3.0), (4.0, 3.0)), ((2.0, 2.0), (3.0, 2.0), (3.0, 3.0), (2.0, 3.0))
    gid = P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(bruto, (f2_ah, f1_ah)),), 0.0, None, False), fabrica=("Laje 10 cm", [LAJE]))
    esp = P.Regiao(((1.0, 1.0), (6.0, 1.0), (6.0, 5.0), (1.0, 5.0)), (
        ((2.0, 2.0), (2.0, 3.0), (3.0, 3.0), (3.0, 2.0)), ((4.0, 2.0), (4.0, 3.0), (5.0, 3.0), (5.0, 2.0))))
    _confere_ifc_geo(m.f.by_guid(gid), k, (esp,))
    _confere_regioes(P.ler(m.f, gid).regioes, (esp,))
    _confere_shape(m.f.by_guid(gid), 0.0, 0.0, 0.10, 18.0, (esp,))
    casos = [  # limiares: fusão 0,9 mm vs 1,1 mm (fora da reta); colinearidade 0,5e-6 vs 2e-6
        ([(1.0, 1.0), (5.0, 1.0), (5.00072, 1.00054), (5.0, 5.0), (1.0, 5.0)], QUAD),
        ([(1.0, 1.0), (5.0, 1.0), (5.00088, 1.00066), (5.0, 5.0), (1.0, 5.0)], ((1.0, 1.0), (5.0, 1.0), (5.00088, 1.00066), (5.0, 5.0), (1.0, 5.0))),
        ([(1.0, 1.0), (3.0, 1.0000005), (5.0, 1.0), (5.0, 5.0), (1.0, 5.0)], QUAD),
        ([(1.0, 1.0), (3.0, 1.000002), (5.0, 1.0), (5.0, 5.0), (1.0, 5.0)], ((1.0, 1.0), (3.0, 1.000002), (5.0, 1.0), (5.0, 5.0), (1.0, 5.0))),
    ]
    for pts, esperado in casos:
        gc = P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(pts, ()),), 0.0, None, False), fabrica=("Laje 10 cm", [LAJE]))
        _confere_ifc_geo(m.f.by_guid(gc), k, (P.Regiao(esperado, ()),))
    valido(m.f)
