# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S05 M1a: C1b (recusas/limites antes da transação) e C3 (reconhecer_editavel R1-R14 + ler importado)."""
import math

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.guid
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401

LAJE = ("Concreto", 0.10, "estrutura")
PISO = [LAJE, ("Argamassa", 0.03, "acabamento"), ("Ceramica", 0.01, "acabamento")]
RET = ((1.0, 2.0), (5.0, 2.0), (5.0, 5.0), (1.0, 5.0))
FURO = ((2.0, 2.5), (3.0, 2.5), (3.0, 3.5), (2.0, 3.5))


def _pi():
    import openbim_app.pisos as P
    return P


def _niv(f):
    return sorted(f.by_type("IfcBuildingStorey"), key=lambda s: U.get_local_placement(s.ObjectPlacement)[2, 3])[0].GlobalId


def _sem_transacao(monkeypatch, fn, exc=None):
    P = _pi()
    from openbim_app import transacao
    chamou = []
    orig = transacao.Historico.transacao

    def vigia(self, *a, **kw):
        chamou.append(1)
        return orig(self, *a, **kw)

    monkeypatch.setattr(transacao.Historico, "transacao", vigia)
    with pytest.raises(exc or P.PisoInvalido):
        fn()
    assert not chamou, "recusa deve acontecer antes de abrir transacao"


def _novo_piso(novo, esq="IFC4", un="MILLIMETRE", regioes=None, disl=0.0, solo=False, camadas=None):
    P = _pi()
    f = casa(esq, un)
    x = novo(f, 1000.0 if un == "MILLIMETRE" else 1.0)
    n = _niv(f)
    regs = regioes if regioes is not None else (P.Regiao(RET, ()),)
    cs = camadas if camadas is not None else [LAJE]
    g = P.criar(x.s, x.h, P.GeoPiso(n, regs, disl, None, solo), fabrica=("Laje 10", cs))
    return x, n, g


def _copia_sem_tx(f):
    return ifcopenshell.file.from_string(f.to_string())


def _ctx_body(f):
    return next(c for c in f.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")


# --- Bloco A: C1b recusas e limites ---

@pytest.mark.parametrize("bad_geo", [
    "nan_x", "inf_y", "bool_x", "pt_3d", "fora_1e6", "disl_1001", "2_pts",
    "area_pequena", "oito", "furo_fora", "furo_borda", "furos_juntos", "regioes_juntas",
    "1001_pts", "101_furos", "51_regioes",
])
def test_c1b_recusas_geometria_antes_da_transacao(novo, monkeypatch, bad_geo):
    P = _pi()
    x, n, _ = _novo_piso(novo)
    tp = P.listar_tipos(x.f)[0].guid
    f_grande = ((1.2, 2.2), (1.8, 2.2), (1.8, 2.8), (1.2, 2.8))
    casos = {
        "nan_x": P.GeoPiso(n, (P.Regiao(((float("nan"), 0), (1, 0), (1, 1)), ()),), 0.0, tp, False),
        "inf_y": P.GeoPiso(n, (P.Regiao(((0, float("inf")), (1, 0), (1, 1)), ()),), 0.0, tp, False),
        "bool_x": P.GeoPiso(n, (P.Regiao(((True, 0), (1, 0), (1, 1)), ()),), 0.0, tp, False),
        "pt_3d": P.GeoPiso(n, (P.Regiao(((0, 0, 0), (1, 0, 0), (1, 1, 0)), ()),), 0.0, tp, False),
        "fora_1e6": P.GeoPiso(n, (P.Regiao(((1e6 + 1, 0), (1e6 + 3, 0), (1e6 + 3, 2)), ()),), 0.0, tp, False),
        "disl_1001": P.GeoPiso(n, (P.Regiao(RET, ()),), 1001.0, tp, False),
        "2_pts": P.GeoPiso(n, (P.Regiao(((0, 0), (1, 0)), ()),), 0.0, tp, False),
        "area_pequena": P.GeoPiso(n, (P.Regiao(((0, 0), (0.09, 0), (0.09, 0.09), (0, 0.09)), ()),), 0.0, tp, False),
        "oito": P.GeoPiso(n, (P.Regiao(((0, 0), (2, 2), (2, 0), (0, 2)), ()),), 0.0, tp, False),
        "furo_fora": P.GeoPiso(n, (P.Regiao(RET, (((0, 0), (0.5, 0), (0.5, 0.5), (0, 0.5)),)),), 0.0, tp, False),
        "furo_borda": P.GeoPiso(n, (P.Regiao(RET, (((1.0, 2.5), (2.0, 2.5), (2.0, 3.5), (1.0, 3.5)),)),), 0.0, tp, False),
        "furos_juntos": P.GeoPiso(n, (P.Regiao(RET, (f_grande, ((1.5, 2.4), (2.5, 2.4), (2.5, 2.6), (1.5, 2.6)))),), 0.0, tp, False),
        "regioes_juntas": P.GeoPiso(n, (P.Regiao(RET, ()), P.Regiao(((3, 3), (6, 3), (6, 6), (3, 6)), ())), 0.0, tp, False),
        "1001_pts": P.GeoPiso(n, (P.Regiao(tuple((math.cos(2 * math.pi * i / 1001), math.sin(2 * math.pi * i / 1001)) for i in range(1001)), ()),), 0.0, tp, False),
        "101_furos": P.GeoPiso(n, (P.Regiao(((0, 0), (30, 0), (30, 30), (0, 30)), tuple(((1 + i * 0.25, 1), (1.1 + i * 0.25, 1), (1.1 + i * 0.25, 1.5), (1 + i * 0.25, 1.5)) for i in range(101))),), 0.0, tp, False),
        "51_regioes": P.GeoPiso(n, tuple(P.Regiao(((i * 2, 0), (i * 2 + 1, 0), (i * 2 + 1, 1), (i * 2, 1)), ()) for i in range(51)), 0.0, tp, False),
    }
    _sem_transacao(monkeypatch, lambda: P.criar(x.s, x.h, casos[bad_geo]))


@pytest.mark.parametrize("camadas", [
    [],
    [LAJE] * 11,
    [("Concreto", 0.0009, "estrutura")],
    [("Concreto", 2.01, "estrutura")],
    [("Concreto", 0.009, "estrutura")],
    [("Concreto", 1.8, "estrutura"), ("Argamassa", 1.5, "acabamento")],
    [("Concreto", 0.1, [])],
    {"a": 1},
    bytearray(b"abc"),
    [("", 0.1, "estrutura")],
    [("   ", 0.1, "estrutura")],
    [("X" * 256, 0.1, "estrutura")],
    [("A\nB", 0.1, "estrutura")],
    [("A\u2028B", 0.1, "estrutura")],
])
def test_c1b_recusas_camadas_e_nomes(novo, monkeypatch, camadas):
    P = _pi()
    f = casa("IFC4", "MILLIMETRE")
    x = novo(f, 1000.0)
    _sem_transacao(monkeypatch, lambda: P.criar_tipo(x.s, x.h, "Valido", camadas))


def test_c1b_recusas_referencias_e_borda_positiva(novo, monkeypatch):
    P = _pi()
    x, n, _ = _novo_piso(novo)
    bld = x.f.by_type("IfcBuilding")[0].GlobalId
    with x.s.escrever(espera=0.2) as esc:
        with x.h.transacao(esc, rotulo="fixture walltype"):
            wt = x.f.createIfcWallType(GlobalId=ifcopenshell.guid.new(), Name="W", PredefinedType="SOLIDWALL")
    tp = P.listar_tipos(x.f)[0].guid
    _sem_transacao(monkeypatch, lambda: P.criar(x.s, x.h, P.GeoPiso("inexistente", (P.Regiao(RET, ()),), 0.0, tp, False)))
    _sem_transacao(monkeypatch, lambda: P.criar(x.s, x.h, P.GeoPiso(bld, (P.Regiao(RET, ()),), 0.0, tp, False)))
    _sem_transacao(monkeypatch, lambda: P.criar(x.s, x.h, P.GeoPiso(n, (P.Regiao(RET, ()),), 0.0, wt.GlobalId, False)))
    _sem_transacao(monkeypatch, lambda: P.criar(x.s, x.h, P.GeoPiso(n, (P.Regiao(RET, ()),), 0.0, tp, 1)))
    _sem_transacao(monkeypatch, lambda: P.criar(x.s, x.h, P.GeoPiso(n, (P.Regiao(RET, ()),), 0.0, None, False)))
    _sem_transacao(monkeypatch, lambda: P.criar(x.s, x.h, P.GeoPiso(n, (P.Regiao(RET, ()),), 0.0, None, False),
                                                fabrica=("Laje 10", [("Concreto", 0.20, "estrutura")])))
    # Positivo: vértices a 0,5 mm fundem e criam
    g_ok = P.criar(x.s, x.h, P.GeoPiso(n, (P.Regiao(((0, 0), (0.0005, 0), (2, 0), (2, 2), (0, 2)), ()),), 0.0, tp, False))
    assert len(P.ler(x.f, g_ok).regioes[0].contorno) == 4
    # Positivo: coordenada na borda 1e6 com nível girado
    f2 = casa("IFC4", "MILLIMETRE")
    st = f2.by_guid(_niv(f2))
    r = math.radians(22)
    st.ObjectPlacement.RelativePlacement = f2.createIfcAxis2Placement3D(
        f2.createIfcCartesianPoint((0., 0., 0.)), f2.createIfcDirection((0., 0., 1.)), f2.createIfcDirection((math.cos(r), math.sin(r), 0.)))
    x2 = novo(f2, 1000.0)
    gb = P.criar(x2.s, x2.h, P.GeoPiso(st.GlobalId, (P.Regiao(((999990, 999990), (1e6, 999990), (1e6, 1e6), (999990, 1e6)), ()),), 0.0, None, False),
                 fabrica=("Borda", [LAJE]))
    assert P.ler(x2.f, gb).nivel == st.GlobalId


# --- Bloco B: C3 reconhecer_editavel R1-R14 e ler importado ---

def test_c3_positivos_criado_e_standardcase(novo):
    P = _pi()
    x, n, g1 = _novo_piso(novo, regioes=(P.Regiao(RET, (FURO,)), P.Regiao(((10, 0), (12, 0), (12, 2), (10, 2)), ())))
    f_foto = x.f.to_string()
    assert P.reconhecer_editavel(x.f, g1) == P.Reconhecimento("editavel", None)
    assert x.f.to_string() == f_foto
    # IfcSlabStandardCase com BASESLAB
    fc = _copia_sem_tx(x.f)
    s0 = fc.by_guid(g1)
    s_std = fc.createIfcSlabStandardCase(
        GlobalId=ifcopenshell.guid.new(), Name="Std", PredefinedType="BASESLAB",
        ObjectPlacement=s0.ObjectPlacement, Representation=s0.Representation)
    fc.createIfcRelContainedInSpatialStructure(ifcopenshell.guid.new(), RelatedElements=[s_std], RelatingStructure=fc.by_guid(n))
    assert P.reconhecer_editavel(fc, s_std.GlobalId) == P.Reconhecimento("editavel", None)
    assert P.ler(fc, s_std.GlobalId).solo is True


@pytest.mark.parametrize("caso,motivo", [
    ("inexistente", "classe"),
    ("elemented", "classe"),
    ("roof", "classe"),
    ("partes", "partes"),
    ("abertura", "abertura"),
    ("sem_body", "corpo"),
    ("dois_body", "corpo"),
    ("brep", "corpo"),
    ("mapeado", "mapeado"),
    ("depth_neg", "corpo"),
    ("z_inv", "inclinada"),
    ("cisalhada", "inclinada"),
    ("ms_comp", "inclinada"),
    ("eixos_nao_ort", "inclinada"),
    ("espelhada", "inclinada"),
    ("escala_nao_unif", "inclinada"),
    ("dois_sol_depth", "corpo"),
    ("dois_sol_topo", "corpo"),
    ("perfil_circulo", "perfil"),
    ("curva_arco", "perfil"),
    ("curva_3d", "perfil"),
    ("curva_aberta", "perfil"),
    ("mat_axis2", "material"),
    ("mat_soma", "material"),
    ("mat_list", "material"),
    ("mat_pos_off", "material"),
    ("mat_neg_off", "material"),
    ("sem_nivel", "sem_nivel"),
    ("grid_place", "grade"),
    ("contorno_oito", "contorno"),
    ("dim_peq", "dimensao"),
])
def test_c3_negativos_r3_a_r14(novo, caso, motivo):
    P = _pi()
    x, n, gid = _novo_piso(novo)
    fc = _copia_sem_tx(x.f)
    s = fc.by_guid(gid)
    rep = s.Representation.Representations[0]
    sol = rep.Items[0]
    g_alvo = gid
    if caso == "inexistente":
        g_alvo = "nao-existe"
    elif caso == "elemented":
        e = fc.createIfcSlabElementedCase(GlobalId=ifcopenshell.guid.new(), Name="E")
        g_alvo = e.GlobalId
    elif caso == "roof":
        e = fc.createIfcRoof(GlobalId=ifcopenshell.guid.new(), Name="R")
        g_alvo = e.GlobalId
    elif caso == "partes":
        sub = fc.createIfcSlab(GlobalId=ifcopenshell.guid.new(), Name="Sub")
        fc.createIfcRelAggregates(ifcopenshell.guid.new(), RelatingObject=s, RelatedObjects=[sub])
    elif caso == "abertura":
        op = fc.createIfcOpeningElement(GlobalId=ifcopenshell.guid.new(), Name="Op")
        fc.createIfcRelVoidsElement(ifcopenshell.guid.new(), RelatingBuildingElement=s, RelatedOpeningElement=op)
    elif caso == "sem_body":
        s.Representation = None
    elif caso == "dois_body":
        rep2 = fc.createIfcShapeRepresentation(rep.ContextOfItems, "Body", "Brep", [])
        s.Representation.Representations = [rep, rep2]
    elif caso == "brep":
        rep.RepresentationType = "Brep"
    elif caso == "mapeado":
        rep.RepresentationType = "MappedRepresentation"
    elif caso == "depth_neg":
        sol.Depth = -100.0
    elif caso == "z_inv":
        sol.ExtrudedDirection.DirectionRatios = (0.0, 0.0, -1.0)
    elif caso == "cisalhada":
        a = math.radians(30)
        sol.Position = fc.createIfcAxis2Placement3D(
            fc.createIfcCartesianPoint((0., 0., -100.)),
            fc.createIfcDirection((0., math.sin(a), math.cos(a))),
            fc.createIfcDirection((1., 0., 0.)))
        sol.ExtrudedDirection.DirectionRatios = (0.0, -math.sin(a), math.cos(a))
    elif caso == "ms_comp":
        a = math.radians(30)
        s.ObjectPlacement.RelativePlacement = fc.createIfcAxis2Placement3D(
            fc.createIfcCartesianPoint((0., 0., 0.)),
            fc.createIfcDirection((0., math.sin(a), math.cos(a))),
            fc.createIfcDirection((1., 0., 0.)))
        sol.Position = fc.createIfcAxis2Placement3D(
            fc.createIfcCartesianPoint((0., 0., -100.)),
            fc.createIfcDirection((0., -math.sin(a), math.cos(a))),
            fc.createIfcDirection((1., 0., 0.)))
    elif caso == "eixos_nao_ort":
        sol.Position = fc.createIfcAxis2Placement3D(
            fc.createIfcCartesianPoint((0., 0., -100.)),
            fc.createIfcDirection((0., 0., 1.)),
            fc.createIfcDirection((1., 0., 0.5)))
    elif caso == "espelhada":
        s.ObjectPlacement.RelativePlacement = fc.createIfcAxis2Placement3D(
            fc.createIfcCartesianPoint((0., 0., 0.)),
            fc.createIfcDirection((0., 0., -1.)),
            fc.createIfcDirection((1., 0., 0.)))
        sol.Position = fc.createIfcAxis2Placement3D(
            fc.createIfcCartesianPoint((0., 0., -100.)),
            fc.createIfcDirection((0., 0., -1.)),
            fc.createIfcDirection((1., 0., 0.)))
    elif caso == "escala_nao_unif":
        sol.Position = fc.createIfcAxis2Placement3D(
            fc.createIfcCartesianPoint((0., 0., -100.)),
            fc.createIfcDirection((0., 0., 1.)),
            fc.createIfcDirection((1., 0., 0.)))
        # Simula nao ortogonalidade em ms
        s.ObjectPlacement.RelativePlacement.RefDirection = fc.createIfcDirection((1., 0., 0.1))
        motivo = "inclinada"
    elif caso == "dois_sol_depth":
        s2 = fc.createIfcExtrudedAreaSolid(sol.SweptArea, fc.createIfcAxis2Placement3D(fc.createIfcCartesianPoint((5000., 0., -50.))),
                                           fc.createIfcDirection((0., 0., 1.)), 50.0)
        rep.Items = [sol, s2]
    elif caso == "dois_sol_topo":
        s2 = fc.createIfcExtrudedAreaSolid(sol.SweptArea, fc.createIfcAxis2Placement3D(fc.createIfcCartesianPoint((5000., 0., 0.))),
                                           fc.createIfcDirection((0., 0., 1.)), 100.0)
        rep.Items = [sol, s2]
    elif caso == "perfil_circulo":
        sol.SweptArea = fc.createIfcCircleProfileDef("AREA", None, None, 500.0)
    elif caso == "curva_arco":
        pl = fc.createIfcCartesianPointList2D([(0., 0.), (1000., 0.), (1000., 1000.), (0., 0.)])
        sol.SweptArea.OuterCurve = fc.createIfcIndexedPolyCurve(pl, [fc.createIfcLineIndex((1, 2)), fc.createIfcArcIndex((2, 3, 4))])
    elif caso == "curva_3d":
        pl = fc.createIfcCartesianPointList3D([(0., 0., 0.), (1000., 0., 0.), (1000., 1000., 0.), (0., 0., 0.)])
        sol.SweptArea.OuterCurve = fc.createIfcIndexedPolyCurve(pl)
    elif caso == "curva_aberta":
        sol.SweptArea.OuterCurve.Points = sol.SweptArea.OuterCurve.Points[:-1]
    elif caso == "mat_axis2":
        u = next(r.RelatingMaterial for r in s.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        u.LayerSetDirection = "AXIS2"
    elif caso == "mat_soma":
        u = next(r.RelatingMaterial for r in s.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        u.ForLayerSet.MaterialLayers[0].LayerThickness = 200.0
    elif caso == "mat_list":
        r = next(r for r in s.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        r.RelatingMaterial = fc.createIfcMaterialList([fc.createIfcMaterial("X")])
    elif caso == "mat_pos_off":
        u = next(r.RelatingMaterial for r in s.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        u.OffsetFromReferenceLine = 0.0
    elif caso == "mat_neg_off":
        u = next(r.RelatingMaterial for r in s.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        u.DirectionSense = "NEGATIVE"
        u.OffsetFromReferenceLine = -100.0
    elif caso == "sem_nivel":
        r = next(r for r in s.ContainedInStructure if r.is_a("IfcRelContainedInSpatialStructure"))
        fc.remove(r)
    elif caso == "grid_place":
        s.ObjectPlacement = fc.createIfcGridPlacement()
    elif caso == "contorno_oito":
        pts = [(0., 0.), (2000., 2000.), (2000., 0.), (0., 2000.), (0., 0.)]
        sol.SweptArea.OuterCurve = fc.createIfcPolyline([fc.createIfcCartesianPoint(p) for p in pts])
    elif caso == "dim_peq":
        sol.Depth = 5.0
        sol.Position.Location.Coordinates = (0.0, 0.0, -5.0)
        u = next(r.RelatingMaterial for r in s.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        u.ForLayerSet.MaterialLayers[0].LayerThickness = 5.0
        u.OffsetFromReferenceLine = -5.0
    rec = P.reconhecer_editavel(fc, g_alvo)
    assert rec == P.Reconhecimento("travada", motivo), f"{caso}: esperava travada/{motivo}, obteve {rec}"
    antes = fc.to_string()
    with pytest.raises(P.PisoInvalido):
        P.ler(fc, g_alvo)
    assert fc.to_string() == antes


def test_c3_importados_validos_e_ler_vs_create_shape(novo):
    P = _pi()
    f = casa("IFC4", "MILLIMETRE")
    n = _niv(f)
    st = f.by_guid(n)
    ctx = _ctx_body(f)
    # Piso importado com IfcRectangleProfileDef girado + IfcIndexedPolyCurve + NEGATIVE coerente + sem OBIM_Camadas
    ang = math.radians(30)
    pr_pos = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((500., 300.)),
                                         f.createIfcDirection((math.cos(ang), math.sin(ang))))
    pr = f.createIfcRectangleProfileDef("AREA", None, pr_pos, 4000.0, 2000.0)
    sol = f.createIfcExtrudedAreaSolid(
        pr, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0., 0., -150.))),
        f.createIfcDirection((0., 0., 1.)), 150.0)
    rep = f.createIfcProductDefinitionShape(None, None, [f.createIfcShapeRepresentation(ctx, "Body", "SweptSolid", [sol])])
    pl = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((10000., 5000., 0.))))
    s = f.createIfcSlabStandardCase(GlobalId=ifcopenshell.guid.new(), Name="Imp", PredefinedType="FLOOR",
                                    ObjectPlacement=pl, Representation=rep)
    f.createIfcRelContainedInSpatialStructure(ifcopenshell.guid.new(), RelatedElements=[s], RelatingStructure=st)
    ls = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(f.createIfcMaterial("Concreto"), 150.0, None)], "ImpLS")
    f.createIfcRelAssociatesMaterial(ifcopenshell.guid.new(), RelatedObjects=[s],
                                     RelatingMaterial=f.createIfcMaterialLayerSetUsage(ls, "AXIS3", "NEGATIVE", 0.0))
    assert P.reconhecer_editavel(f, s.GlobalId) == P.Reconhecimento("editavel", None)
    g = P.ler(f, s.GlobalId)
    assert g.tipo is None and g.solo is False
    # Confere contra create_shape (caixa mundo em 0,5 mm)
    cfg = ifcopenshell.geom.settings()
    cfg.set(cfg.USE_WORLD_COORDS, True)
    verts = numpy.array(ifcopenshell.geom.create_shape(cfg, s).geometry.verts).reshape(-1, 3)
    pts = numpy.array(g.regioes[0].contorno)
    assert numpy.allclose(pts.min(axis=0), verts[:, :2].min(axis=0), atol=5e-4)
    assert numpy.allclose(pts.max(axis=0), verts[:, :2].max(axis=0), atol=5e-4)
    assert abs(g.deslocamento - verts[:, 2].max()) <= 5e-4
    # IfcIndexedPolyCurve reta valida
    fc = _copia_sem_tx(f)
    si = fc.by_guid(s.GlobalId)
    pl2 = fc.createIfcCartesianPointList2D([(0., 0.), (3000., 0.), (3000., 2000.), (0., 2000.), (0., 0.)])
    si.Representation.Representations[0].Items[0].SweptArea = fc.createIfcArbitraryClosedProfileDef(
        "AREA", None, fc.createIfcIndexedPolyCurve(pl2, [fc.createIfcLineIndex((1, 2, 3, 4, 5))]))
    assert P.reconhecer_editavel(fc, si.GlobalId) == P.Reconhecimento("editavel", None)
