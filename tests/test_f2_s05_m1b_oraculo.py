# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S05 M1b: C4 (mudar, editar_tipo, TipoComTravadas, entidades compartilhadas, IFC4/2X3 x mm/m)."""
import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.util.element
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401

ESQ = [("IFC4", "MILLIMETRE"), ("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE"), ("IFC2X3", "METRE")]
LAJE = ("Concreto", 0.10, "estrutura")
PISO = [LAJE, ("Argamassa", 0.03, "acabamento"), ("Ceramica", 0.01, "acabamento")]
RET = ((1.0, 2.0), (5.0, 2.0), (5.0, 5.0), (1.0, 5.0))
FURO = ((2.0, 2.5), (3.0, 2.5), (3.0, 3.5), (2.0, 3.5))


def _pi():
    import openbim_app.pisos as P
    return P


def _niv(f):
    return sorted(f.by_type("IfcBuildingStorey"), key=lambda s: U.get_local_placement(s.ObjectPlacement)[2, 3])[0].GlobalId


def _z_topo_base(f, gid):
    s = f.by_guid(gid)
    k = 1000.0 if any(u.is_a("IfcSIUnit") and u.UnitType == "LENGTHUNIT" and u.Prefix == "MILLI" for u in f.by_type("IfcSIUnit")) else 1.0
    ms = U.get_local_placement(s.ObjectPlacement)
    sol = next(r for r in s.Representation.Representations if r.RepresentationIdentifier == "Body").Items[0]
    m_sol = ms @ (U.get_axis2placement(sol.Position) if sol.Position else numpy.eye(4))
    z_base = float(m_sol[2, 3]) / k
    return z_base + float(sol.Depth) / k, z_base


def _sem_erro_piso(f, esq):
    if esq == "IFC4":
        valido(f)
    else:
        import ifcopenshell.validate
        log = ifcopenshell.validate.json_logger()
        ifcopenshell.validate.validate(f, log)
        erros = [x for x in log.statements if x.get("level") != "info" and "IfcPerson" not in str(x)]
        assert erros == []


@pytest.mark.parametrize("esq,un", ESQ)
def test_c4_mudar_tipo_desl_solo_furos_regioes_e_undo(novo, esq, un):
    P = _pi()
    f = casa(esq, un)
    x = novo(f, 1000.0 if un == "MILLIMETRE" else 1.0)
    n = _niv(f)
    t1 = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    t2 = P.criar_tipo(x.s, x.h, "Piso ceramico", PISO)
    gid = P.criar(x.s, x.h, P.GeoPiso(n, (P.Regiao(RET, ()),), 0.0, t1, False))
    antes_topo, antes_base = _z_topo_base(f, gid)
    n_ents_0 = len(list(f))
    # Trocar tipo: topo parado, base desce 4 cm, GlobalId intacto
    res = P.mudar(x.s, x.h, gid, tipo=t2)
    assert res is not None and f.by_guid(gid) is not None
    topo2, base2 = _z_topo_base(f, gid)
    assert abs(topo2 - antes_topo) <= 1e-6 and abs(base2 - (antes_base - 0.04)) <= 1e-6
    _sem_erro_piso(f, esq)
    # Deslocamento, solo e furo
    P.mudar(x.s, x.h, gid, deslocamento=-0.05, solo=True, furos=((FURO,),))
    g = P.ler(f, gid)
    assert abs(g.deslocamento + 0.05) <= 1e-6 and g.solo is True and len(g.regioes[0].furos) == 1
    _sem_erro_piso(f, esq)
    # No-op com furo reordenado (CCW vs CW) retorna None sem passo
    furo_ccw = tuple(reversed(FURO))
    revs = x.h.revisao
    assert P.mudar(x.s, x.h, gid, furos=((furo_ccw,),)) is None and x.h.revisao == revs
    # Limpar furo
    P.mudar(x.s, x.h, gid, furos=((),))
    assert P.ler(f, gid).regioes[0].furos == ()
    # Trocar regioes
    nova_reg = (P.Regiao(((0.0, 0.0), (3.0, 0.0), (3.0, 3.0), (0.0, 3.0)), ()),)
    P.mudar(x.s, x.h, gid, regioes=nova_reg)
    assert P.ler(f, gid).regioes[0].contorno[2] == (3.0, 3.0)
    # Recusa furos e regioes juntos
    with pytest.raises(P.PisoInvalido):
        P.mudar(x.s, x.h, gid, furos=((),), regioes=nova_reg)
    # Undo / Redo 1 passo volta tipo/topo/base
    foto_antes = x.foto()
    P.mudar(x.s, x.h, gid, tipo=t1)
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto_antes) == []
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.refazer(esc)
    assert abs(_z_topo_base(f, gid)[0] - (topo2 - 0.05)) <= 1e-6
    assert len(list(f)) <= n_ents_0 + 20  # sem vazamento expressivo de orfaos


def test_c4_mudar_normaliza_importado_negative_e_standardcase(novo):
    P = _pi()
    f = casa("IFC4", "MILLIMETRE")
    n = _niv(f)
    st = f.by_guid(n)
    ctx = next(c for c in f.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body")
    pr = f.createIfcRectangleProfileDef("AREA", None, None, 4000.0, 2000.0)
    sol = f.createIfcExtrudedAreaSolid(
        pr, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0., 0., -100.))),
        f.createIfcDirection((0., 0., 1.)), 100.0)
    rep = f.createIfcProductDefinitionShape(None, None, [f.createIfcShapeRepresentation(ctx, "Body", "SweptSolid", [sol])])
    pl = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((2000., 3000., 0.))))
    s = f.createIfcSlabStandardCase(GlobalId=ifcopenshell.guid.new(), Name="Imp", PredefinedType="FLOOR",
                                    ObjectPlacement=pl, Representation=rep)
    f.createIfcRelContainedInSpatialStructure(ifcopenshell.guid.new(), RelatedElements=[s], RelatingStructure=st)
    ls = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(f.createIfcMaterial("Concreto"), 100.0, None)], "ImpLS")
    f.createIfcRelAssociatesMaterial(ifcopenshell.guid.new(), RelatedObjects=[s],
                                     RelatingMaterial=f.createIfcMaterialLayerSetUsage(ls, "AXIS3", "NEGATIVE", 0.0))
    x = novo(f, 1000.0)
    t1 = P.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    # Sem tipo e tipo=None recusa
    with pytest.raises(P.PisoInvalido):
        P.mudar(x.s, x.h, s.GlobalId, deslocamento=0.1)
    antes = P.ler(f, s.GlobalId)
    P.mudar(x.s, x.h, s.GlobalId, tipo=t1)
    s2 = f.by_guid(s.GlobalId)
    assert s2.is_a() == "IfcSlabStandardCase"  # preserva classe
    assert s2.ObjectPlacement.PlacementRelTo == st.ObjectPlacement
    u = next(r.RelatingMaterial for r in s2.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
    assert u.DirectionSense == "POSITIVE"
    depois = P.ler(f, s.GlobalId)
    assert depois.regioes == antes.regioes and abs(depois.deslocamento - antes.deslocamento) <= 1e-6
    valido(f)


@pytest.mark.parametrize("esq,un", ESQ)
def test_c4_editar_tipo_nome_material_e_travadas(novo, esq, un):
    P = _pi()
    f = casa(esq, un)
    x = novo(f, 1000.0 if un == "MILLIMETRE" else 1.0)
    n = _niv(f)
    t1 = P.criar_tipo(x.s, x.h, "Laje A", [LAJE])
    P.criar_tipo(x.s, x.h, "Outro", [LAJE])
    g1 = P.criar(x.s, x.h, P.GeoPiso(n, (P.Regiao(RET, ()),), 0.0, t1, False))
    g2 = P.criar(x.s, x.h, P.GeoPiso(n, (P.Regiao(((6, 0), (8, 0), (8, 2), (6, 2)), ()),), 0.0, t1, False))
    # Nome repetido recusa
    with pytest.raises(P.PisoInvalido):
        P.editar_tipo(x.s, x.h, t1, nome="Outro")
    # So nome: instancias intactas
    assert P.editar_tipo(x.s, x.h, t1, nome="Laje B") is not None
    assert f.by_guid(t1).Name == "Laje B"
    assert P.editar_tipo(x.s, x.h, t1, nome="Laje B") is None
    # Cria travada ligada ao mesmo tipo (via abertura) + outro pset no tipo
    from openbim_app import vistas_ifc as V
    with x.s.escrever(espera=0.2) as esc:
        with x.h.transacao(esc, rotulo="fixture travada"):
            s_tr = f.by_guid(g2)
            op = f.createIfcOpeningElement(GlobalId=ifcopenshell.guid.new(), Name="Op", **V._kw(f))
            f.createIfcRelVoidsElement(ifcopenshell.guid.new(), RelatingBuildingElement=s_tr, RelatedOpeningElement=op, **V._kw(f))
            if esq != "IFC4":
                tp = f.by_guid(t1)
                ps_ext = f.createIfcPropertySet(ifcopenshell.guid.new(), V._kw(f)["OwnerHistory"], "OutroPset", None,
                                                [f.createIfcPropertySingleValue("Chave", None, f.createIfcLabel("v"), None)])
                tp.HasPropertySets = [*(tp.HasPropertySets or ()), ps_ext]
    # Mudar so material/funcao (mesma espessura): NAO levanta TipoComTravadas!
    P.editar_tipo(x.s, x.h, t1, camadas=[("Concreto C30", 0.10, "acabamento")])
    assert ifcopenshell.util.element.get_type(f.by_guid(g1)).GlobalId == t1
    assert ifcopenshell.util.element.get_type(f.by_guid(g2)).GlobalId == t1
    if esq != "IFC4":
        assert any(ps.Name == "OutroPset" for ps in f.by_guid(t1).HasPropertySets)
    # Mudar espessura sem continuar_travadas: levanta TipoComTravadas e arquivo intacto
    foto = x.foto()
    with pytest.raises(P.TipoComTravadas) as ei:
        P.editar_tipo(x.s, x.h, t1, camadas=PISO)
    assert len(ei.value.travadas) == 1 and ei.value.travadas[0][0] == g2 and ei.value.travadas[0][3] == "abertura"
    assert R.diferencas(x.foto(), foto) == []
    # Com continuar_travadas=True: cria copia "(camadas antigas)", editavel regravada topo parado, undo 1 passo
    topo_g1, base_g1 = _z_topo_base(f, g1)
    P.editar_tipo(x.s, x.h, t1, camadas=PISO, continuar_travadas=True)
    tp_g1 = ifcopenshell.util.element.get_type(f.by_guid(g1))
    tp_g2 = ifcopenshell.util.element.get_type(f.by_guid(g2))
    assert tp_g1.GlobalId == t1 and tp_g2.GlobalId != t1
    assert tp_g2.Name == "Laje B (camadas antigas)"
    t_novo, b_novo = _z_topo_base(f, g1)
    assert abs(t_novo - topo_g1) <= 1e-6 and abs(b_novo - (base_g1 - 0.04)) <= 1e-6
    _sem_erro_piso(f, esq)
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto) == []
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.refazer(esc)
    _sem_erro_piso(f, esq)
    assert ifcopenshell.util.element.get_type(f.by_guid(g2)).Name == "Laje B (camadas antigas)"
