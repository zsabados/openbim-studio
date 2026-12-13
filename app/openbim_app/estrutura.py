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

