# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pilar e viga retos simples: tipos, criar e ler (spec F2-S06 §1-§3)."""
import math
import numbers
from collections import namedtuple

import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy

from openbim_app import paredes as P
from openbim_app import vistas_ifc as V


class EstruturaInvalida(ValueError):
    """Pilar, viga, tipo ou pedido recusado pelo motor."""


class TipoComTravadas(EstruturaInvalida):
    """Mudança de seção em tipo que possui instâncias travadas."""
    def __init__(self, travadas, msg="tipo possui instâncias travadas"):
        super().__init__(msg)
        self.travadas = tuple(travadas)


GeoPilar = namedtuple("GeoPilar", "nivel ponto base altura forma largura profundidade diametro rotacao estrutural tipo")
GeoViga = namedtuple("GeoViga", "nivel p1 p2 deslocamento largura altura tipo")
TipoPilar = namedtuple("TipoPilar", "guid nome forma largura profundidade diametro material editavel")
TipoViga = namedtuple("TipoViga", "guid nome largura altura material editavel")


def _ent(f, guid, classe, o):
    try:
        e = f.by_guid(guid)
    except (RuntimeError, TypeError):
        e = None
    if e is None or not e.is_a(classe):
        raise EstruturaInvalida(f"{o} inexistente")
    return e


def _num(v, o):
    try:
        ok = isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:
        ok = False
    if not ok:
        raise EstruturaInvalida(f"{o} inválido")
    return float(v)


def _txt(v, o):
    if not isinstance(v, str) or not v.isprintable() or not 1 <= len(v.strip()) <= 255:
        raise EstruturaInvalida(f"{o} vazio, longo ou inválido")
    return v.strip()


def _pt2(p, o):
    if not isinstance(p, (tuple, list)) or len(p) != 2 or any(abs(_num(c, o)) > 1e6 for c in p):
        raise EstruturaInvalida(f"{o} inválido")
    return float(p[0]), float(p[1])


def _sec(v, o):
    x = _num(v, o)
    if not 0.05 <= x <= 5.0:
        raise EstruturaInvalida(f"{o} fora de [0.05, 5.00]")
    return x


def _norm_rot(r):
    x = _num(r, "rotacao")
    if abs(x) > 1e6:
        raise EstruturaInvalida("rotacao fora do limite")
    y = x % (2.0 * math.pi)
    return 0.0 if abs(y - 2.0 * math.pi) < 1e-12 else y


def _nivel_ok(f, guid):
    n = _ent(f, guid, "IfcBuildingStorey", "nível")
    m = U.get_local_placement(n.ObjectPlacement) if n.ObjectPlacement is not None and n.ObjectPlacement.is_a("IfcLocalPlacement") else None
    if m is None or not (abs(numpy.linalg.det(m[:3, :3]) - 1.0) <= 1e-6) or not numpy.allclose(m[:3, 2], (0.0, 0.0, 1.0), atol=1e-6):
        raise EstruturaInvalida("nível sem posição, singular ou inclinado")
    return n


def _ler_secao_tipo(f, tp):
    k = P._k(f)
    if f.schema == "IFC2X3":
        mats = [r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        if len(mats) != 1 or not mats[0].is_a("IfcMaterial"):
            raise EstruturaInvalida("material de tipo inválido")
        sec = UE.get_psets(tp, psets_only=True).get("OBIM_Secao")
        if not sec:
            raise EstruturaInvalida("tipo sem OBIM_Secao")
        forma = sec.get("Forma")
        if forma == "retangular":
            if tp.is_a("IfcColumnType"):
                return "retangular", sec["Largura"] / k, sec["Profundidade"] / k, None, mats[0].Name
            return "retangular", sec["Largura"] / k, sec["Altura"] / k, None, mats[0].Name
        if forma == "circular" and tp.is_a("IfcColumnType"):
            return "circular", None, None, sec["Diametro"] / k, mats[0].Name
        raise EstruturaInvalida("seção inválida no tipo")
    mats = [r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    if len(mats) != 1 or not mats[0].is_a("IfcMaterialProfileSet") or len(mats[0].MaterialProfiles) != 1:
        raise EstruturaInvalida("tipo sem IfcMaterialProfileSet simples")
    mp = mats[0].MaterialProfiles[0]
    pr, mat = mp.Profile, mp.Material
    if pr is None or mat is None:
        raise EstruturaInvalida("tipo sem perfil ou material")
    if pr.is_a() == "IfcRectangleProfileDef" and pr.XDim > 0 and pr.YDim > 0:
        return "retangular", pr.XDim / k, pr.YDim / k, None, mat.Name
    if pr.is_a() == "IfcCircleProfileDef" and pr.Radius > 0 and tp.is_a("IfcColumnType"):
        return "circular", None, None, (2.0 * pr.Radius) / k, mat.Name
    raise EstruturaInvalida("perfil não suportado no tipo")


def listar_tipos_pilar(arquivo):
    res = []
    for tp in sorted(arquivo.by_type("IfcColumnType"), key=lambda t: (t.Name or "", t.GlobalId)):
        try:
            forma, l, p, d, mat = _ler_secao_tipo(arquivo, tp)
            res.append(TipoPilar(tp.GlobalId, tp.Name or "", forma, l, p, d, mat, True))
        except (EstruturaInvalida, KeyError, TypeError):
            res.append(TipoPilar(tp.GlobalId, tp.Name or "", None, None, None, None, None, False))
    return res


def listar_tipos_viga(arquivo):
    res = []
    for tp in sorted(arquivo.by_type("IfcBeamType"), key=lambda t: (t.Name or "", t.GlobalId)):
        try:
            forma, l, a, _, mat = _ler_secao_tipo(arquivo, tp)
            if forma != "retangular":
                raise EstruturaInvalida("viga circular")
            res.append(TipoViga(tp.GlobalId, tp.Name or "", l, a, mat, True))
        except (EstruturaInvalida, KeyError, TypeError):
            res.append(TipoViga(tp.GlobalId, tp.Name or "", None, None, None, False))
    return res


def _validar_forma_pilar(forma, largura, profundidade, diametro):
    if forma == "retangular":
        if diametro is not None or largura is None or profundidade is None:
            raise EstruturaInvalida("pilar retangular exige largura e profundidade sem diametro")
        return _sec(largura, "largura"), _sec(profundidade, "profundidade"), None
    if forma == "circular":
        if largura is not None or profundidade is not None or diametro is None:
            raise EstruturaInvalida("pilar circular exige diametro sem largura/profundidade")
        return None, None, _sec(diametro, "diametro")
    raise EstruturaInvalida("forma inválida")


def _criar_perfil(f, nome, forma, l, p_ou_a, d):
    k = P._k(f)
    pos = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0)))
    if forma == "retangular":
        return f.createIfcRectangleProfileDef("AREA", nome, pos, l * k, p_ou_a * k)
    return f.createIfcCircleProfileDef("AREA", nome, pos, (d / 2.0) * k)


def _novo_tipo(f, cls, nome, material, forma, l, p_ou_a, d):
    k = P._k(f)
    mat = next((m for m in f.by_type("IfcMaterial") if m.Name == material), None) or f.createIfcMaterial(material)
    tp = P._rel(f, cls, Name=nome, PredefinedType="NOTDEFINED")
    if f.schema == "IFC4":
        pr = _criar_perfil(f, nome, forma, l, p_ou_a, d)
        mps = f.createIfcMaterialProfileSet(nome, None, [f.createIfcMaterialProfile(nome, None, mat, pr, None, None)], None)
        P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=mps)
    else:
        P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=mat)
        props = [f.createIfcPropertySingleValue("Forma", None, f.createIfcLabel(forma), None)]
        if forma == "retangular":
            lbl2 = "Profundidade" if cls == "IfcColumnType" else "Altura"
            props.append(f.createIfcPropertySingleValue("Largura", None, f.createIfcLengthMeasure(l * k), None))
            props.append(f.createIfcPropertySingleValue(lbl2, None, f.createIfcLengthMeasure(p_ou_a * k), None))
        else:
            props.append(f.createIfcPropertySingleValue("Diametro", None, f.createIfcLengthMeasure(d * k), None))
        ps = P._rel(f, "IfcPropertySet", Name="OBIM_Secao", HasProperties=props)
        tp.HasPropertySets = [ps]
    return tp


def criar_tipo_pilar(sessao, historico, nome, forma, material, *, largura=None, profundidade=None, diametro=None):
    nome, material = _txt(nome, "nome"), _txt(material, "material")
    l, p, d = _validar_forma_pilar(forma, largura, profundidade, diametro)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        if nome in {(t.Name or "").strip() for t in f.by_type("IfcColumnType")}:
            raise EstruturaInvalida("nome de tipo repetido")
        with historico.transacao(esc, rotulo="Criar tipo de pilar"):
            return _novo_tipo(f, "IfcColumnType", nome, material, forma, l, p, d).GlobalId


def criar_tipo_viga(sessao, historico, nome, largura, altura, material):
    nome, material = _txt(nome, "nome"), _txt(material, "material")
    l, a = _sec(largura, "largura"), _sec(altura, "altura")
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        if nome in {(t.Name or "").strip() for t in f.by_type("IfcBeamType")}:
            raise EstruturaInvalida("nome de tipo repetido")
        with historico.transacao(esc, rotulo="Criar tipo de viga"):
            return _novo_tipo(f, "IfcBeamType", nome, material, "retangular", l, a, None).GlobalId


def _validar_fabrica(fabrica):
    if fabrica is None:
        return None
    if not isinstance(fabrica, (tuple, list)) or len(fabrica) != 2:
        raise EstruturaInvalida("fábrica inválida")
    return _txt(fabrica[0], "nome da fábrica"), _txt(fabrica[1], "material")


def _achar_tipo(f, cls, forma, l, p_ou_a, d):
    for tp in sorted(f.by_type(cls), key=lambda t: (t.Name or "", t.GlobalId)):
        try:
            f2, l2, p2, d2, _ = _ler_secao_tipo(f, tp)
            if f2 != forma:
                continue
            if forma == "retangular" and abs(l2 - l) <= 1e-6 and abs(p2 - p_ou_a) <= 1e-6:
                return tp
            if forma == "circular" and abs(d2 - d) <= 1e-6:
                return tp
        except (EstruturaInvalida, KeyError, TypeError):
            pass
    return None


def _vincular_tipo_e_nivel(f, elem, tp, n):
    rt = next((r for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp), None)
    if rt:
        rt.RelatedObjects = (*rt.RelatedObjects, elem)
    else:
        P._rel(f, "IfcRelDefinesByType", RelatedObjects=[elem], RelatingType=tp)
    if n.ContainsElements:
        r = n.ContainsElements[0]
        r.RelatedElements = (*r.RelatedElements, elem)
    else:
        P._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[elem], RelatingStructure=n)


def _perfil_para_instancia(f, tp):
    if f.schema == "IFC4":
        mps = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        return mps, mps.MaterialProfiles[0].Profile
    forma, l, p_ou_a, d, _ = _ler_secao_tipo(f, tp)
    return None, _criar_perfil(f, tp.Name, forma, l, p_ou_a, d)


def _gravar_reps(f, elem, pr, pos_solid, depth_u):
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    sol = f.createIfcExtrudedAreaSolid(
        pr, f.createIfcAxis2Placement3D(pt(*pos_solid)), f.createIfcDirection((0.0, 0.0, 1.0)), depth_u)
    eixo = f.createIfcPolyline([pt(0.0, 0.0, 0.0), pt(0.0, 0.0, depth_u)])
    elem.Representation = f.createIfcProductDefinitionShape(None, None, [
        f.createIfcShapeRepresentation(P._contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "SweptSolid", [sol]),
        f.createIfcShapeRepresentation(P._contexto(f, "Model", "Axis", "GRAPH_VIEW"), "Axis", "Curve3D", [eixo]),
    ])


def _gravar_pset_loadbearing(f, elem, pset_nome, val):
    ps = P._rel(f, "IfcPropertySet", Name=pset_nome, HasProperties=[
        f.createIfcPropertySingleValue("LoadBearing", None, f.createIfcBoolean(bool(val)), None)])
    P._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[elem], RelatingPropertyDefinition=ps)


def criar_pilar(sessao, historico, geo, *, topo_preso=False, fabrica=None):
    if topo_preso:
        raise EstruturaInvalida("topo preso é do cartão C6")
    if not isinstance(geo, GeoPilar):
        raise EstruturaInvalida("geo inválido")
    fab = _validar_fabrica(fabrica)
    px, py = _pt2(geo.ponto, "ponto")
    base, alt = _num(geo.base, "base"), _num(geo.altura, "altura")
    if abs(base) > 1000.0 or not 0.0 < alt <= 100.0:
        raise EstruturaInvalida("base ou altura fora dos limites")
    l, p, d = _validar_forma_pilar(geo.forma, geo.largura, geo.profundidade, geo.diametro)
    rot = _norm_rot(geo.rotacao)
    if not isinstance(geo.estrutural, bool):
        raise EstruturaInvalida("estrutural deve ser bool")
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        k = P._k(f)
        if not round(alt * k, 6) > 0:
            raise EstruturaInvalida("altura vira Depth 0 na unidade do arquivo")
        n = _nivel_ok(f, geo.nivel)
        if geo.tipo is not None:
            tp = _ent(f, geo.tipo, "IfcColumnType", "tipo")
            f2, l2, p2, d2, _ = _ler_secao_tipo(f, tp)
            ok = (f2 == geo.forma) and (abs(l2 - l) <= 1e-6 and abs(p2 - p) <= 1e-6 if f2 == "retangular" else abs(d2 - d) <= 1e-6)
            if not ok:
                raise EstruturaInvalida("tipo incompatível com a seção pedida")
        elif (tp := _achar_tipo(f, "IfcColumnType", geo.forma, l, p, d)) is None:
            if not fab:
                raise EstruturaInvalida("sem tipo compatível nem fábrica")
            if fab[0] in {(t.Name or "").strip() for t in f.by_type("IfcColumnType")}:
                raise EstruturaInvalida("nome da fábrica já usado por tipo de outra seção")
        with historico.transacao(esc, rotulo="Criar pilar"):
            tp = tp or _novo_tipo(f, "IfcColumnType", fab[0], fab[1], geo.forma, l, p, d)
            col = f.create_entity("IfcColumn", GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
            _vincular_tipo_e_nivel(f, col, tp, n)
            mn = U.get_local_placement(n.ObjectPlacement)
            inv = numpy.linalg.inv(mn)
            o = inv @ (px * k, py * k, mn[2, 3] + base * k, 1.0)
            x_loc = inv[:3, :3] @ (math.cos(rot), math.sin(rot), 0.0)
            pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
            col.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
                pt(*o[:3]), f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection([float(v) for v in x_loc])))
            mps, pr = _perfil_para_instancia(f, tp)
            _gravar_reps(f, col, pr, (0.0, 0.0, 0.0), round(alt * k, 6))
            if f.schema == "IFC4":
                P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[col], RelatingMaterial=f.createIfcMaterialProfileSetUsage(mps, 5, None))
            _gravar_pset_loadbearing(f, col, "Pset_ColumnCommon", geo.estrutural)
        return col.GlobalId


def criar_viga(sessao, historico, geo, *, vincular_nivel=False, fabrica=None):
    if vincular_nivel:
        raise EstruturaInvalida("vincular_nivel é do cartão C6")
    if not isinstance(geo, GeoViga):
        raise EstruturaInvalida("geo inválido")
    fab = _validar_fabrica(fabrica)
    p1, p2 = _pt2(geo.p1, "p1"), _pt2(geo.p2, "p2")
    desl, larg, alt = _num(geo.deslocamento, "deslocamento"), _sec(geo.largura, "largura"), _sec(geo.altura, "altura")
    if abs(desl) > 1000.0:
        raise EstruturaInvalida("deslocamento fora dos limites")
    try:
        L = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    except OverflowError as e:
        raise EstruturaInvalida("comprimento overflow") from e
    if not math.isfinite(L) or L < 0.01:
        raise EstruturaInvalida("comprimento inválido")
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        k = P._k(f)
        if not round(L * k, 6) > 0:
            raise EstruturaInvalida("comprimento vira Depth 0 na unidade do arquivo")
        n = _nivel_ok(f, geo.nivel)
        if geo.tipo is not None:
            tp = _ent(f, geo.tipo, "IfcBeamType", "tipo")
            f2, l2, a2, _, _ = _ler_secao_tipo(f, tp)
            if f2 != "retangular" or abs(l2 - larg) > 1e-6 or abs(a2 - alt) > 1e-6:
                raise EstruturaInvalida("tipo incompatível com a viga pedida")
        elif (tp := _achar_tipo(f, "IfcBeamType", "retangular", larg, alt, None)) is None:
            if not fab:
                raise EstruturaInvalida("sem tipo compatível nem fábrica")
            if fab[0] in {(t.Name or "").strip() for t in f.by_type("IfcBeamType")}:
                raise EstruturaInvalida("nome da fábrica já usado por tipo de outra seção")
        with historico.transacao(esc, rotulo="Criar viga"):
            tp = tp or _novo_tipo(f, "IfcBeamType", fab[0], fab[1], "retangular", larg, alt, None)
            beam = f.create_entity("IfcBeam", GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
            _vincular_tipo_e_nivel(f, beam, tp, n)
            mn = U.get_local_placement(n.ObjectPlacement)
            inv = numpy.linalg.inv(mn)
            u = ((p2[0] - p1[0]) / L, (p2[1] - p1[1]) / L)
            z_loc = inv[:3, :3] @ (u[0], u[1], 0.0)
            x_loc = (-float(z_loc[1]), float(z_loc[0]), 0.0)
            o = inv @ (p1[0] * k, p1[1] * k, mn[2, 3] + desl * k, 1.0)
            pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
            beam.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
                pt(*o[:3]), f.createIfcDirection([float(v) for v in z_loc]), f.createIfcDirection(x_loc)))
            mps, pr = _perfil_para_instancia(f, tp)
            _gravar_reps(f, beam, pr, (0.0, -alt * k / 2.0, 0.0), round(L * k, 6))
            if f.schema == "IFC4":
                P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[beam], RelatingMaterial=f.createIfcMaterialProfileSetUsage(mps, 8, None))
            _gravar_pset_loadbearing(f, beam, "Pset_BeamCommon", True)
        return beam.GlobalId


def ler_pilar(arquivo, guid):
    try:
        k = P._k(arquivo)
        col = _ent(arquivo, guid, "IfcColumn", "pilar")
        if col.is_a() != "IfcColumn":
            raise EstruturaInvalida("subtipo não suportado em C1a")
        n = col.ContainedInStructure[0].RelatingStructure
        tp = next(r.RelatingType for r in arquivo.by_type("IfcRelDefinesByType") if col in r.RelatedObjects)
        bd = next(r for r in col.Representation.Representations if r.RepresentationIdentifier == "Body")
        sol = bd.Items[0]
        pr = sol.SweptArea
        if len(col.ObjectPlacement.RelativePlacement.Location.Coordinates) != 3:
            raise EstruturaInvalida("Location 2D")
        m = U.get_local_placement(col.ObjectPlacement)
        zn = U.get_local_placement(n.ObjectPlacement)[2, 3]
        ps = UE.get_psets(col, psets_only=True).get("Pset_ColumnCommon", {})
        estr = bool(ps.get("LoadBearing", False))
        if pr.is_a() == "IfcRectangleProfileDef":
            forma, l, p, d = "retangular", pr.XDim / k, pr.YDim / k, None
            rot = math.atan2(m[1, 0], m[0, 0]) % (2.0 * math.pi)
            if abs(rot - 2.0 * math.pi) < 1e-12:
                rot = 0.0
        elif pr.is_a() == "IfcCircleProfileDef":
            forma, l, p, d, rot = "circular", None, None, (2.0 * pr.Radius) / k, 0.0
        else:
            raise EstruturaInvalida("perfil inválido")
        return GeoPilar(n.GlobalId, (m[0, 3] / k, m[1, 3] / k), (m[2, 3] - zn) / k, sol.Depth / k, forma, l, p, d, rot, estr, tp.GlobalId)
    except (IndexError, StopIteration, AttributeError, KeyError, TypeError, ValueError) as e:
        raise EstruturaInvalida("pilar fora da forma do motor") from e


def ler_viga(arquivo, guid):
    try:
        k = P._k(arquivo)
        beam = _ent(arquivo, guid, "IfcBeam", "viga")
        if beam.is_a() != "IfcBeam":
            raise EstruturaInvalida("subtipo não suportado em C1a")
        n = beam.ContainedInStructure[0].RelatingStructure
        tp = next(r.RelatingType for r in arquivo.by_type("IfcRelDefinesByType") if beam in r.RelatedObjects)
        bd = next(r for r in beam.Representation.Representations if r.RepresentationIdentifier == "Body")
        sol = bd.Items[0]
        pr = sol.SweptArea
        if not pr.is_a() == "IfcRectangleProfileDef":
            raise EstruturaInvalida("perfil inválido")
        if len(beam.ObjectPlacement.RelativePlacement.Location.Coordinates) != 3:
            raise EstruturaInvalida("Location 2D")
        m = U.get_local_placement(beam.ObjectPlacement)
        zn = U.get_local_placement(n.ObjectPlacement)[2, 3]
        L = sol.Depth / k
        p1 = (m[0, 3] / k, m[1, 3] / k)
        p2 = (p1[0] + m[0, 2] * L, p1[1] + m[1, 2] * L)
        return GeoViga(n.GlobalId, p1, p2, (m[2, 3] - zn) / k, pr.XDim / k, pr.YDim / k, tp.GlobalId)
    except (IndexError, StopIteration, AttributeError, KeyError, TypeError, ValueError) as e:
        raise EstruturaInvalida("viga fora da forma do motor") from e
