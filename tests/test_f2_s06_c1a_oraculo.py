# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C1a (base, tipos, criar, ler; spec §1, §2, §7 T1-T3).
API `openbim_app.estrutura` (metros, mundo): `EstruturaInvalida(ValueError)`, `TipoComTravadas(EstruturaInvalida)`,
  `GeoPilar(nivel,ponto,base,altura,forma,largura,profundidade,diametro,rotacao,estrutural,tipo)`, `GeoViga(nivel,p1,p2,deslocamento,largura,altura,tipo)`,
  `TipoPilar(guid,nome,forma,largura,profundidade,diametro,material,editavel)`, `TipoViga(guid,nome,largura,altura,material,editavel)`,
  `listar_tipos_pilar/viga`, `criar_tipo_pilar/viga`, `criar_pilar/viga`, `ler_pilar/viga`.
Escolhas mínimas: (1) `listar_tipos_*` conferido por guid (sem ordem fixa); `tipo=None` reusa 1º compatível por nome;
(2) `ler_pilar` circular devolve `rotacao=0.0` (spec §4); retangular `[0, 2*pi)`; (3) IFC2X3 `criar_tipo_*` grava `IfcMaterial` + `OBIM_Secao`,
lido por `listar_tipos_*` sem instância; (4) `valido(f)` usa `validate(..., express_rules=True)` preenchendo `FamilyName="u"` no `casa("IFC2X3")`."""
import math
import sys

import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import casa, mover, nivel, novo  # noqa: F401

ESQ = [("IFC4", "MILLIMETRE"), ("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE"), ("IFC2X3", "METRE")]
_es = lambda: __import__("openbim_app.estrutura", fromlist=["*"])  # noqa: E731
_tipo_de = lambda f, e: next(r.RelatingType for r in f.by_type("IfcRelDefinesByType") if e in r.RelatedObjects)  # noqa: E731
_mat_de = lambda e: next(r.RelatingMaterial for r in e.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))  # noqa: E731


@pytest.fixture(autouse=True)
def _sem_edit_placement(monkeypatch):
    R.exigir()
    sys.modules.pop("openbim_app.estrutura", None)
    import ifcopenshell.api.geometry as G
    orig = G.edit_object_placement

    def vigia(*a, **kw):
        q = sys._getframe(1)
        while q:
            mod = q.f_globals.get("__name__", "")
            assert mod != "openbim_app.estrutura" and not mod.startswith("openbim_app.estrutura."), "proibido edit_object_placement"
            q = q.f_back
        return orig(*a, **kw)
    monkeypatch.setattr(G, "edit_object_placement", vigia)
    monkeypatch.setattr(sys.modules["ifcopenshell.api.geometry.edit_object_placement"], "edit_object_placement", vigia)


def casa_ok(esquema="IFC4", unidade="MILLIMETRE"):
    f = casa(esquema, unidade)
    for p in (f.by_type("IfcPerson") if esquema == "IFC2X3" else ()):
        p.FamilyName = p.FamilyName or "u"
    return f


def valido(f):
    import ifcopenshell.validate
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log, express_rules=True)
    assert not (erros := [x for x in log.statements if x.get("level") != "info"]), erros[:5]


def _girar_cobertura(f, k):
    n = nivel(f, "Cobertura")
    n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint((2. * k, -1. * k, 3. * k)), f.createIfcDirection((0., 0., 1.)), f.createIfcDirection((0., 1., 0.)))
    return n


def geop(m, nome="Térreo", **kw):
    d = dict(nivel=nivel(m.f, nome).GlobalId, ponto=(1., 2.), base=0.2, altura=2.81234567, forma="retangular",
             largura=0.25, profundidade=0.40, diametro=None, rotacao=0., estrutural=True, tipo=None)
    if kw.get("forma") == "circular":
        d.update(largura=None, profundidade=None, diametro=0.30)
    return _es().GeoPilar(**{**d, **kw})


def geov(m, nome="Térreo", **kw):
    return _es().GeoViga(**{**dict(nivel=nivel(m.f, nome).GlobalId, p1=(1., 2.), p2=(4., 6.),
                                   deslocamento=-0.10, largura=0.20, altura=0.40, tipo=None), **kw})


def _verts(elem):
    import ifcopenshell.geom
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    return numpy.array(ifcopenshell.geom.create_shape(s, elem).geometry.verts).reshape(-1, 3)


def _conferir_comum(f, elem, tp, n, k, depth_m, rels_antes, esquema):
    assert [r.RelatingStructure for r in elem.ContainedInStructure] == [n] and len(f.by_type("IfcRelContainedInSpatialStructure")) == rels_antes
    assert elem.ObjectPlacement.PlacementRelTo == n.ObjectPlacement and elem.Name == tp.Name
    assert tp.PredefinedType == "NOTDEFINED" and not tp.RepresentationMaps and (esquema == "IFC2X3" or elem.PredefinedType is None)
    reps = elem.Representation.Representations
    assert [r.RepresentationIdentifier for r in reps] == ["Body", "Axis"], "Body deve vir antes de Axis"
    bd, ax = reps
    assert (bd.ContextOfItems.ContextType, bd.ContextOfItems.ContextIdentifier, bd.ContextOfItems.TargetView) == ("Model", "Body", "MODEL_VIEW")
    assert bd.RepresentationType == "SweptSolid" and len(bd.Items) == 1 and bd.Items[0].is_a("IfcExtrudedAreaSolid")
    sol = bd.Items[0]
    assert tuple(sol.ExtrudedDirection.DirectionRatios) == (0., 0., 1.) and sol.Depth == round(depth_m * k, 6)
    assert sol.SweptArea.ProfileType == "AREA" and sol.SweptArea.Position.is_a("IfcAxis2Placement2D") and tuple(sol.SweptArea.Position.Location.Coordinates) == (0., 0.)
    assert (ax.ContextOfItems.ContextType, ax.ContextOfItems.ContextIdentifier, ax.ContextOfItems.TargetView) == ("Model", "Axis", "GRAPH_VIEW")
    assert ax.RepresentationType == "Curve3D" and len(ax.Items) == 1 and ax.Items[0].is_a("IfcPolyline")
    assert numpy.allclose([p.Coordinates for p in ax.Items[0].Points], [(0, 0, 0), (0, 0, sol.Depth)], atol=1e-6 * k)
    return sol


@pytest.mark.parametrize("forma,rot,estr", [("retangular", 0., True), ("retangular", math.pi / 2, False),
                                            ("retangular", 0.7, True), ("circular", 0.7, False)])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_criar_pilar_grava_e_desfaz(novo, esquema, unidade, forma, rot, estr):
    import ifcopenshell.util.element as UE
    import ifcopenshell.util.placement as U
    E, k = _es(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa_ok(esquema, unidade)
    n, m, rels = _girar_cobertura(f, k), novo(f, k), len(f.by_type("IfcRelContainedInSpatialStructure"))
    antes, g = m.foto(), geop(m, "Cobertura", forma=forma, rotacao=rot, estrutural=estr)
    col = f.by_guid(E.criar_pilar(m.s, m.h, g, fabrica=("Pilar Teste", "Concreto")))
    assert col.is_a() == "IfcColumn" and m.h.rotulo_desfazer == "Criar pilar"
    [tp] = f.by_type("IfcColumnType")
    assert _tipo_de(f, col) == tp
    sol = _conferir_comum(f, col, tp, n, k, g.altura, rels, esquema)
    assert tuple(sol.Position.Location.Coordinates) == (0., 0., 0.)
    pr = sol.SweptArea
    assert (pr.is_a() == "IfcRectangleProfileDef" and (pr.XDim, pr.YDim) == pytest.approx((0.25 * k, 0.40 * k))) if forma == "retangular" else (
        pr.is_a() == "IfcCircleProfileDef" and pr.Radius == pytest.approx(0.15 * k))
    if esquema == "IFC4":
        mps, usg = _mat_de(tp), _mat_de(col)
        assert mps.is_a("IfcMaterialProfileSet") and len(mps.MaterialProfiles) == 1 and mps.MaterialProfiles[0].Profile == pr
        assert usg.is_a("IfcMaterialProfileSetUsage") and usg.ForProfileSet == mps and usg.CardinalPoint == 5
    else:
        sec = UE.get_psets(tp, psets_only=True)["OBIM_Secao"]
        assert _mat_de(tp).is_a("IfcMaterial") and sec["Forma"] == forma
        assert (sec["Largura"], sec["Profundidade"]) == pytest.approx((0.25 * k, 0.40 * k)) if forma == "retangular" else sec["Diametro"] == pytest.approx(0.30 * k)
    assert UE.get_psets(col, psets_only=True)["Pset_ColumnCommon"]["LoadBearing"] is estr
    M = U.get_local_placement(col.ObjectPlacement)
    assert numpy.allclose(M[:3, 3], (1. * k, 2. * k, 3.2 * k), atol=1e-6 * k) and numpy.allclose(M[:3, 0], (math.cos(rot), math.sin(rot), 0.), atol=1e-9)
    loc = (_verts(col) - (1., 2., 3.2)) @ numpy.array([[math.cos(rot), math.sin(rot), 0], [-math.sin(rot), math.cos(rot), 0], [0, 0, 1]]).T
    hx, hy = (0.125, 0.20) if forma == "retangular" else (0.15, 0.15)
    assert (loc[:, 0].min(), loc[:, 0].max()) == pytest.approx((-hx, hx), abs=2e-3) and (loc[:, 1].min(), loc[:, 1].max()) == pytest.approx((-hy, hy), abs=2e-3)
    assert (loc[:, 2].min(), loc[:, 2].max()) == pytest.approx((0., g.altura), abs=1e-5)
    r = E.ler_pilar(f, col.GlobalId)
    assert (r.nivel, r.forma, r.estrutural, r.tipo) == (g.nivel, forma, estr, tp.GlobalId) and r.ponto == pytest.approx(g.ponto, abs=1e-6)
    assert (r.base, r.altura) == pytest.approx((0.2, g.altura), abs=1e-6) and r.rotacao == pytest.approx(0. if forma == "circular" else rot, abs=1e-6)
    assert ((r.largura, r.profundidade) == pytest.approx((0.25, 0.40), abs=1e-6) and r.diametro is None) if forma == "retangular" else (
        r.largura is None and r.profundidade is None and r.diametro == pytest.approx(0.30, abs=1e-6))
    valido(f)
    depois = m.foto()
    assert mover(m, True) is not None and not m.h.pode_desfazer and R.diferencas(antes, m.foto()) == [] and mover(m, False) is not None and R.diferencas(depois, m.foto()) == []


@pytest.mark.parametrize("p1,p2,desl", [((0., 0.), (1., 1.), -0.10), ((1., 2.), (4., 6.), 0.),
                                        ((0., 0.), (4., 0.), -0.10), ((2., -1.), (2., 3.), -0.15)])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_criar_viga_grava_e_desfaz(novo, esquema, unidade, p1, p2, desl):
    import ifcopenshell.geom
    import ifcopenshell.util.element as UE
    import ifcopenshell.util.placement as U
    E, k = _es(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa_ok(esquema, unidade)
    n, m, rels = _girar_cobertura(f, k), novo(f, k), len(f.by_type("IfcRelContainedInSpatialStructure"))
    antes, g = m.foto(), geov(m, "Cobertura", p1=p1, p2=p2, deslocamento=desl)
    L = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    u = ((p2[0] - p1[0]) / L, (p2[1] - p1[1]) / L)
    beam = f.by_guid(E.criar_viga(m.s, m.h, g, fabrica=("Viga 20x40", "Concreto")))
    assert beam.is_a() == "IfcBeam" and m.h.rotulo_desfazer == "Criar viga"
    [tp] = f.by_type("IfcBeamType")
    assert _tipo_de(f, beam) == tp
    sol = _conferir_comum(f, beam, tp, n, k, L, rels, esquema)
    assert tuple(sol.Position.Location.Coordinates) == pytest.approx((0., -0.20 * k, 0.), abs=1e-6 * k)
    assert sol.SweptArea.is_a() == "IfcRectangleProfileDef" and (sol.SweptArea.XDim, sol.SweptArea.YDim) == pytest.approx((0.20 * k, 0.40 * k))
    if esquema == "IFC4":
        mps, usg = _mat_de(tp), _mat_de(beam)
        assert mps.is_a("IfcMaterialProfileSet") and len(mps.MaterialProfiles) == 1 and mps.MaterialProfiles[0].Profile == sol.SweptArea
        assert usg.is_a("IfcMaterialProfileSetUsage") and usg.ForProfileSet == mps and usg.CardinalPoint == 8
    else:
        sec = UE.get_psets(tp, psets_only=True)["OBIM_Secao"]
        assert _mat_de(tp).is_a("IfcMaterial") and sec["Forma"] == "retangular" and (sec["Largura"], sec["Altura"]) == pytest.approx((0.20 * k, 0.40 * k))
    assert UE.get_psets(beam, psets_only=True)["Pset_BeamCommon"]["LoadBearing"] is True
    M = U.get_local_placement(beam.ObjectPlacement)
    assert numpy.linalg.det(M[:3, :3]) == pytest.approx(1., abs=1e-9) and numpy.allclose(M[:3, 3], (p1[0] * k, p1[1] * k, (3. + desl) * k), atol=1e-6 * k)
    assert numpy.allclose(M[:3, 2], (u[0], u[1], 0.), atol=1e-9) and numpy.allclose(M[:3, 1], (0., 0., 1.), atol=1e-9)
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    assert ifcopenshell.geom.iterator(s, f, include=[beam]).initialize()
    loc = (_verts(beam) - (p1[0], p1[1], 3. + desl)) @ numpy.array([[u[0], u[1], 0], [-u[1], u[0], 0], [0, 0, 1]]).T
    assert (loc[:, 0].min(), loc[:, 0].max()) == pytest.approx((0., L), abs=1e-5)
    assert (loc[:, 1].min(), loc[:, 1].max()) == pytest.approx((-0.10, 0.10), abs=1e-5) and (loc[:, 2].min(), loc[:, 2].max()) == pytest.approx((-0.40, 0.), abs=1e-5)
    r = E.ler_viga(f, beam.GlobalId)
    assert (r.nivel, r.tipo) == (g.nivel, tp.GlobalId) and r.p1 == pytest.approx(p1, abs=1e-6) and r.p2 == pytest.approx(p2, abs=1e-6)
    assert (r.deslocamento, r.largura, r.altura) == pytest.approx((desl, 0.20, 0.40), abs=1e-6)
    valido(f)
    depois = m.foto()
    assert mover(m, True) is not None and not m.h.pode_desfazer and R.diferencas(antes, m.foto()) == [] and mover(m, False) is not None and R.diferencas(depois, m.foto()) == []


@pytest.mark.parametrize("esquema,unidade", [("IFC4", "MILLIMETRE"), ("IFC2X3", "MILLIMETRE"), ("IFC2X3", "METRE")])
def test_tipos_reuso_fabrica_e_vinculo_c6(novo, esquema, unidade):
    E, k = _es(), 1000 if unidade == "MILLIMETRE" else 1
    assert issubclass(E.EstruturaInvalida, ValueError) and E.TipoComTravadas([("g", "P", "n", "m")]).travadas == (("g", "P", "n", "m"),)
    m = novo(casa_ok(esquema, unidade), k)
    tz = E.criar_tipo_pilar(m.s, m.h, " Z_25x40 ", "retangular", "Concreto", largura=0.25, profundidade=0.40)
    assert m.h.rotulo_desfazer == "Criar tipo de pilar"
    ta = E.criar_tipo_pilar(m.s, m.h, "A_25x40", "retangular", "Concreto", largura=0.25, profundidade=0.40)
    tc = E.criar_tipo_pilar(m.s, m.h, "PC30", "circular", "Concreto", diametro=0.30)
    tvz = E.criar_tipo_viga(m.s, m.h, " Z_V20x40 ", 0.20, 0.40, "Concreto")
    assert m.h.rotulo_desfazer == "Criar tipo de viga"
    tva = E.criar_tipo_viga(m.s, m.h, "A_V20x40", 0.20, 0.40, "Concreto")
    assert [x.Name for x in m.f.by_type("IfcMaterial")].count("Concreto") == 1
    tps, tvs = {t.guid: t for t in E.listar_tipos_pilar(m.f)}, {t.guid: t for t in E.listar_tipos_viga(m.f)}
    assert tps[tz] == E.TipoPilar(tz, "Z_25x40", "retangular", pytest.approx(0.25), pytest.approx(0.40), None, "Concreto", True)
    assert tps[tc] == E.TipoPilar(tc, "PC30", "circular", None, None, pytest.approx(0.30), "Concreto", True)
    assert tvs[tvz] == E.TipoViga(tvz, "Z_V20x40", pytest.approx(0.20), pytest.approx(0.40), "Concreto", True)
    nid = nivel(m.f, "Térreo").GlobalId
    p1 = m.f.by_guid(E.criar_pilar(m.s, m.h, E.GeoPilar(nid, (1., 2.), 0.2, 2.8, "retangular", 0.25, 0.40, None, 0., True, None)))
    v1 = m.f.by_guid(E.criar_viga(m.s, m.h, E.GeoViga(nid, (1., 2.), (4., 6.), -0.10, 0.20, 0.40, None)))
    assert _tipo_de(m.f, p1).GlobalId == ta and _tipo_de(m.f, v1).GlobalId == tva, "deve reusar 1º compatível por nome"
    rels_t, sub_c = len(m.f.by_type("IfcRelDefinesByType")), len(m.f.by_type("IfcGeometricRepresentationSubContext"))
    p1b, v1b = m.f.by_guid(E.criar_pilar(m.s, m.h, geop(m, tipo=ta))), m.f.by_guid(E.criar_viga(m.s, m.h, geov(m, tipo=tva)))
    assert len(m.f.by_type("IfcRelDefinesByType")) == rels_t and len(m.f.by_type("IfcGeometricRepresentationSubContext")) == sub_c
    assert E.ler_pilar(m.f, p1b.GlobalId).tipo == ta and E.ler_viga(m.f, v1b.GlobalId).tipo == tva
    antes = m.foto()
    p2 = m.f.by_guid(E.criar_pilar(m.s, m.h, geop(m, largura=0.30, profundidade=0.50), fabrica=("  P 30x50 ", "Concreto")))
    assert _tipo_de(m.f, p2).Name == "P 30x50" and len(m.f.by_type("IfcColumnType")) == 4
    assert mover(m, True) is not None and R.diferencas(antes, m.foto()) == [], "fabrica + instancia em 1 passo"
    valido(m.f)
