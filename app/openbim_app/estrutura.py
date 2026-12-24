# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pilar e viga retos simples: tipos, criar e ler (spec F2-S06 §1-§3)."""
import math
import numbers
from collections import namedtuple

import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy

from openbim_app import niveis as N
from openbim_app import paredes as P
from openbim_app import vistas_ifc as V
from openbim_app.estado_projeto import EstadoProjetoInvalido
from openbim_app.estado_projeto import codificar_guid_id as _cod
from openbim_app.estado_projeto import decodificar_guid_id as _decod
from openbim_app.transacao import HistoricoQuebrado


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
Reconhecimento = P.Reconhecimento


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


def _coords_ok(vals, dim, exato=False):
    if not vals or (len(vals) != dim if exato else len(vals) < dim):
        return None
    out = []
    for v in vals[:dim]:
        if not isinstance(v, numbers.Real) or isinstance(v, bool):
            return None
        try:
            fv = float(v)
        except OverflowError:
            return None
        if not math.isfinite(fv):
            return None
        out.append(fv)
    return tuple(out)


def _placement_ok(pl):
    vistos = set()
    while pl is not None:
        if pl.id() in vistos or not pl.is_a("IfcLocalPlacement"):
            return False
        vistos.add(pl.id())
        rp = pl.RelativePlacement
        if rp is None or not rp.is_a("IfcAxis2Placement3D") or rp.Location is None:
            return False
        if _coords_ok(rp.Location.Coordinates, 3, exato=True) is None:
            return False
        for ax in (rp.Axis, rp.RefDirection):
            if ax is not None and _coords_ok(ax.DirectionRatios, 3, exato=True) is None:
                return False
        pl = pl.PlacementRelTo
    return True


def _nivel_ok(f, guid):
    n = _ent(f, guid, "IfcBuildingStorey", "nível")
    if not _storey_ok(n):
        raise EstruturaInvalida("nível sem posição, singular ou inclinado")
    return n


def _ler_secao_tipo(f, tp):
    k = P._k(f)
    if f.schema == "IFC2X3":
        mats = [r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        if len(mats) != 1 or mats[0] is None or not mats[0].is_a("IfcMaterial"):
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
    if len(mats) != 1 or mats[0] is None or not mats[0].is_a("IfcMaterialProfileSet") or len(mats[0].MaterialProfiles or ()) != 1:
        raise EstruturaInvalida("tipo sem IfcMaterialProfileSet simples")
    mp = mats[0].MaterialProfiles[0]
    if mp is None:
        raise EstruturaInvalida("tipo sem perfil ou material")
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
    _vincular_tipo(f, elem, tp)
    _vincular_nivel(f, elem, n)


def _vincular_tipo(f, elem, tp):
    rt = next((r for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp), None)
    if rt:
        rt.RelatedObjects = (*rt.RelatedObjects, elem)
    else:
        P._rel(f, "IfcRelDefinesByType", RelatedObjects=[elem], RelatingType=tp)


def _vincular_nivel(f, elem, n):
    if n.ContainsElements:
        r = n.ContainsElements[0]
        r.RelatedElements = (*r.RelatedElements, elem)
    else:
        P._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[elem], RelatingStructure=n)


def _pos_ident(pr):  # perfil sem deslocamento nem giro
    pos = pr.Position
    if pos is None:
        return True
    rd = pos.RefDirection
    return all(abs(c) < 1e-12 for c in pos.Location.Coordinates) and (rd is None or (rd.DirectionRatios[1] == 0 and rd.DirectionRatios[0] > 0))


def _tipo_legivel(f, tp):  # Position do perfil do tipo malformada: recusa antes da transação
    if f.schema == "IFC4" and tp is not None:
        mps = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        if _ler_perfil_pilar(mps.MaterialProfiles[0].Profile, P._k(f)) is None:
            raise EstruturaInvalida("perfil do tipo malformado")


def _perfil_viga(f, tp, w, h):  # (w, h) no mundo, m; giro escolhido pela peça, nunca copiado do tipo
    k = P._k(f)
    w, h = w * k, h * k
    pt = None
    if f.schema == "IFC4":
        pt = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")).MaterialProfiles[0].Profile
    if pt is not None and pt.is_a("IfcRectangleProfileDef"):
        X, Y, tol = pt.XDim, pt.YDim, P.TOL_MM * k
        if abs(w - X) <= tol and abs(h - Y) <= tol:
            if _pos_ident(pt) and abs(w - X) <= 1e-6 * k and abs(h - Y) <= 1e-6 * k:
                return pt
        elif abs(w - Y) <= tol and abs(h - X) <= tol:
            return f.createIfcRectangleProfileDef("AREA", tp.Name, f.createIfcAxis2Placement2D(
                f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcDirection((0.0, 1.0))), h, w)
    return f.createIfcRectangleProfileDef("AREA", tp.Name, f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0))), w, h)


def _perfil_para_instancia(f, tp):
    # Position do perfil do tipo nao e identidade: perfil proprio (medidas do tipo), senao desloca/gira a peca.
    if f.schema == "IFC4":
        mps = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        pt = mps.MaterialProfiles[0].Profile
        if _pos_ident(pt):
            return mps, pt
    forma, l, p_ou_a, d, _ = _ler_secao_tipo(f, tp)
    mps = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")) if f.schema == "IFC4" else None
    return mps, _criar_perfil(f, tp.Name, forma, l, p_ou_a, d)


def _gravar_reps(f, elem, pr, pos_solid, depth_u):
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    sol = f.createIfcExtrudedAreaSolid(
        pr, f.createIfcAxis2Placement3D(pt(*pos_solid)), f.createIfcDirection((0.0, 0.0, 1.0)), depth_u)
    eixo = f.createIfcPolyline([pt(0.0, 0.0, 0.0), pt(0.0, 0.0, depth_u)])
    elem.Representation = f.createIfcProductDefinitionShape(None, None, [
        f.createIfcShapeRepresentation(P._contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "SweptSolid", [sol]),
        f.createIfcShapeRepresentation(P._contexto(f, "Model", "Axis", "GRAPH_VIEW"), "Axis", "Curve3D", [eixo]),
    ])


def _gravar_pilar(f, col, n, pr, px, py, base, alt, rot):
    k = P._k(f)
    mn = U.get_local_placement(n.ObjectPlacement)
    inv = numpy.linalg.inv(mn)
    o = inv @ (px * k, py * k, mn[2, 3] + base * k, 1.0)
    x_loc = inv[:3, :3] @ (math.cos(rot), math.sin(rot), 0.0)
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    col.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
        pt(*o[:3]), f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection([float(v) for v in x_loc])))
    _gravar_reps(f, col, pr, (0.0, 0.0, 0.0), round(alt * k, 6))


def _gravar_viga(f, beam, n, pr, p1, p2, desl, alt):
    k = P._k(f)
    L = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    mn = U.get_local_placement(n.ObjectPlacement)
    inv = numpy.linalg.inv(mn)
    u = ((p2[0] - p1[0]) / L, (p2[1] - p1[1]) / L)
    z_loc = inv[:3, :3] @ (u[0], u[1], 0.0)
    x_loc = (-float(z_loc[1]), float(z_loc[0]), 0.0)
    o = inv @ (p1[0] * k, p1[1] * k, mn[2, 3] + desl * k, 1.0)
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    beam.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
        pt(*o[:3]), f.createIfcDirection([float(v) for v in z_loc]), f.createIfcDirection(x_loc)))
    _gravar_reps(f, beam, pr, (0.0, -alt * k / 2.0, 0.0), round(L * k, 6))


def _gravar_pset_loadbearing(f, elem, pset_nome, val):
    ps = P._rel(f, "IfcPropertySet", Name=pset_nome, HasProperties=[
        f.createIfcPropertySingleValue("LoadBearing", None, f.createIfcBoolean(bool(val)), None)])
    P._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[elem], RelatingPropertyDefinition=ps)


def _niveis(f):
    if not N.niveis_ok(f):
        raise EstruturaInvalida("nível sem posição, singular ou inclinado")
    try:
        return {n.guid: n.cota for n in N.ler_niveis(f)}
    except N.NivelInvalido as e:
        raise EstruturaInvalida(str(e)) from e


def _altura_presa(f, cotas, base_nivel, base, topo, desl, peca="do pilar"):  # altura (m) até topo + desl, ou recusa se < 1 cm
    k = P._k(f)
    alt = round(cotas[topo] + desl * k - (cotas[base_nivel] + base * k), 6)
    if P.invertida(f, alt) or alt / k > 100.0:
        raise EstruturaInvalida(f"altura {peca} com topo preso fora de 0,01 a 100 m")
    return alt / k


def _acima_de(f, cotas, nivel):  # GlobalId do nível imediatamente acima, por cota
    c = cotas[nivel]
    ac = [(x, g) for g, x in cotas.items() if x > c]
    if not ac:
        raise EstruturaInvalida("sem nível acima")
    return min(ac)[1]


def _id(guid):  # None se o GlobalId não cabe no lateral
    try:
        return _cod(guid)
    except EstadoProjetoInvalido:
        return None


def _num_ok(v):
    try:
        return isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:  # int maior que o maior float
        return False


def _reg_ok(r, classe):  # limite de confiança: .obim editado fora
    ref = "topo_nivel" if classe == "pilar" else "ref_nivel"
    return (isinstance(r, dict) and r.get("classe") == classe and isinstance(r.get(ref), str) and _num_ok(r.get("deslocamento_topo"))
            and abs(r["deslocamento_topo"]) <= 1000.0 and (classe == "viga" or isinstance(r.get("invertida"), bool)))


def _regs(lado):  # (id, GlobalId, registro); id lixo fica de fora e intacto
    out = []
    for i in lado.ids("estrutura"):
        try:
            out.append((i, _decod(i), lado.obter("estrutura", i)))
        except EstadoProjetoInvalido:
            pass
    return out


def criar_pilar(sessao, historico, geo, *, topo_preso=False, fabrica=None):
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
        if topo_preso:
            cotas = _niveis(f)
            topo = _acima_de(f, cotas, n.GlobalId)
            alt = _altura_presa(f, cotas, n.GlobalId, base, topo, 0.0)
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
        _tipo_legivel(f, tp)
        with historico.transacao(esc, rotulo="Criar pilar") as t:
            tp = tp or _novo_tipo(f, "IfcColumnType", fab[0], fab[1], geo.forma, l, p, d)
            col = f.create_entity("IfcColumn", GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
            _vincular_tipo_e_nivel(f, col, tp, n)
            mps, pr = _perfil_para_instancia(f, tp)
            _gravar_pilar(f, col, n, pr, px, py, base, alt, rot)
            if f.schema == "IFC4":
                P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[col], RelatingMaterial=f.createIfcMaterialProfileSetUsage(mps, 5, None))
            _gravar_pset_loadbearing(f, col, "Pset_ColumnCommon", geo.estrutural)
            if topo_preso:
                t.lado.criar("estrutura", _cod(col.GlobalId), _reg_pilar(topo))
        return col.GlobalId


def _reg_pilar(topo, desl=0.0, invertida=False):
    return {"versao": 1, "classe": "pilar", "topo_nivel": topo, "deslocamento_topo": desl, "invertida": invertida}


def _reg_viga(ref_nivel, desl=0.0):
    return {"versao": 1, "classe": "viga", "ref_nivel": ref_nivel, "deslocamento_topo": float(desl), "alinhamento": "topo_centro"}


def criar_viga(sessao, historico, geo, *, vincular_nivel=False, fabrica=None):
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
        _tipo_legivel(f, tp)
        with historico.transacao(esc, rotulo="Criar viga") as t:
            tp = tp or _novo_tipo(f, "IfcBeamType", fab[0], fab[1], "retangular", larg, alt, None)
            beam = f.create_entity("IfcBeam", GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
            _vincular_tipo_e_nivel(f, beam, tp, n)
            mps = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")) if f.schema == "IFC4" else None
            pr = _perfil_viga(f, tp, larg, alt)
            _gravar_viga(f, beam, n, pr, p1, p2, desl, alt)
            if f.schema == "IFC4":
                P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[beam], RelatingMaterial=f.createIfcMaterialProfileSetUsage(mps, 8, None))
            _gravar_pset_loadbearing(f, beam, "Pset_BeamCommon", True)
            if vincular_nivel:
                t.lado.criar("estrutura", _cod(beam.GlobalId), _reg_viga(geo.nivel, desl))
        return beam.GlobalId


def _fpos(v):
    return isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _mat_ok(m):
    r = m[:3, :3]
    return bool(numpy.all(numpy.isfinite(m)) and numpy.allclose(r.T @ r, numpy.eye(3), atol=1e-6) and abs(numpy.linalg.det(r) - 1.0) <= 1e-6)


def _storey_ok(n):
    if n.ObjectPlacement is None or not _placement_ok(n.ObjectPlacement):
        return False
    try:
        m = U.get_local_placement(n.ObjectPlacement)
    except (ValueError, ZeroDivisionError, TypeError, AttributeError, OverflowError, numpy.linalg.LinAlgError):
        return False
    return _mat_ok(m) and bool(numpy.allclose(m[:3, 2], (0.0, 0.0, 1.0), atol=1e-6))


def _ler_curva_reta(c, dim, exato=False):
    if c is None:
        return None
    if c.is_a() == "IfcPolyline":
        pts = [_coords_ok(q.Coordinates, dim, exato=exato) if q is not None else None for q in (c.Points or ())]
        return pts if pts and all(p is not None for p in pts) else None
    if c.is_a() == "IfcIndexedPolyCurve":
        if exato and dim == 2 and (c.Points is None or not c.Points.is_a("IfcCartesianPointList2D")):
            return None
        coords = c.Points.CoordList if c.Points and hasattr(c.Points, "CoordList") else None
        if not coords:
            return None
        if not c.Segments:
            pts = [_coords_ok(q, dim, exato=exato) for q in coords]
            return pts if all(p is not None for p in pts) else None
        if any(s is None or not s.is_a("IfcLineIndex") for s in c.Segments):
            return None
        pts, last = [], None
        for s in c.Segments:
            raw = s.wrappedValue or ()
            if len(raw) < 2 or any(not isinstance(i, int) or isinstance(i, bool) or i < 1 or i > len(coords) for i in raw):
                return None
            idx = [i - 1 for i in raw]
            if last is not None:
                if idx[0] != last:
                    return None
                idx = idx[1:]
            for i in idx:
                p = _coords_ok(coords[i], dim, exato=exato)
                if p is None:
                    return None
                pts.append(p)
            last = raw[-1] - 1
        return pts
    return None


def _ler_perfil_pilar(pr, k):
    if pr is None:
        return None
    pos = getattr(pr, "Position", None)
    try:
        if pos is not None:
            if not pos.is_a("IfcAxis2Placement2D") or pos.Location is None or _coords_ok(pos.Location.Coordinates, 2, exato=True) is None:
                return None
            if pos.RefDirection is not None and _coords_ok(pos.RefDirection.DirectionRatios, 2, exato=True) is None:
                return None
            pm = U.get_axis2placement(pos)
            if not _mat_ok(pm):
                return None
        else:
            pm = numpy.eye(4)
    except (ValueError, ZeroDivisionError, TypeError, AttributeError, OverflowError, numpy.linalg.LinAlgError):
        return None
    if pr.is_a() == "IfcRectangleProfileDef":
        if not (_fpos(pr.XDim) and _fpos(pr.YDim)):
            return None
        return "retangular", (float(pm[0, 3]), float(pm[1, 3])), (float(pm[0, 0]), float(pm[1, 0])), float(pr.XDim), float(pr.YDim), None
    if pr.is_a() == "IfcCircleProfileDef":
        if not _fpos(pr.Radius):
            return None
        return "circular", (float(pm[0, 3]), float(pm[1, 3])), (1.0, 0.0), None, None, float(2.0 * pr.Radius)
    if pr.is_a() == "IfcArbitraryClosedProfileDef":
        pts = _ler_curva_reta(pr.OuterCurve, 2, exato=True)
        if not pts or len(pts) != 5:
            return None
        dx, dy = pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]
        if not (math.isfinite(dx) and math.isfinite(dy) and math.hypot(dx, dy) <= P.TOL_MM * k):
            return None
        p4 = numpy.array([(pm @ (x, y, 0.0, 1.0))[:2] for x, y in pts[:-1]], float)
        if not numpy.all(numpy.isfinite(p4)):
            return None
        ls = []
        for i in range(4):
            a, b = p4[i] - p4[i - 1], p4[(i + 1) % 4] - p4[i]
            la, lb = float(numpy.linalg.norm(a)), float(numpy.linalg.norm(b))
            if not (math.isfinite(la) and math.isfinite(lb)) or la <= 1e-9 * k or lb <= 1e-9 * k or abs(float(numpy.dot(a, b))) > P.TOL_ANG * la * lb:
                return None
            ls.append(lb)
        c_prof = tuple(float(v) for v in p4.mean(axis=0))
        if not all(math.isfinite(v) for v in c_prof):
            return None
        e0 = p4[1] - p4[0]
        return "retangular", c_prof, (float(e0[0] / ls[0]), float(e0[1] / ls[0])), ls[0], ls[1], None
    return None


def _mps_bate(mps, forma, l_u, p_u, d_u, k, tol, eh_arb):
    if not mps.is_a("IfcMaterialProfileSet") or len(mps.MaterialProfiles or ()) != 1:
        return False
    mp = mps.MaterialProfiles[0]
    if mp is None:
        return False
    pr_t = mp.Profile
    pf = _ler_perfil_pilar(pr_t, k)
    if pf is None or pf[0] != forma:
        return False
    if forma == "circular":
        return abs(pf[5] - d_u) <= tol
    if eh_arb or pr_t.is_a() == "IfcArbitraryClosedProfileDef":
        a1, a2 = sorted((pf[3], pf[4]))
        b1, b2 = sorted((l_u, p_u))
        return abs(a1 - b1) <= tol and abs(a2 - b2) <= tol
    return abs(pf[3] - l_u) <= tol and abs(pf[4] - p_u) <= tol


def _analisar(f, guid, viga=False):
    if not isinstance(guid, str):
        return "classe", None
    try:
        col = f.by_guid(guid)
    except (RuntimeError, TypeError, ValueError):
        col = None
    if col is None or col.is_a() not in (("IfcBeam", "IfcBeamStandardCase") if viga else ("IfcColumn", "IfcColumnStandardCase")):
        return "classe", None
    if any(r.RelatedObjects for r in (col.IsDecomposedBy or ())):
        return "partes", None
    if col.HasOpenings or col.HasProjections:
        return "abertura", None
    if col.ObjectPlacement is None:
        return "sem_nivel", None
    if not _placement_ok(col.ObjectPlacement):
        return "grade", None
    cont = [r.RelatingStructure for r in (col.ContainedInStructure or ())]
    if len(cont) != 1 or cont[0] is None or not cont[0].is_a("IfcBuildingStorey") or not _storey_ok(cont[0]):
        return "sem_nivel", None
    n = cont[0]
    if col.Representation is None or not col.Representation.is_a("IfcProductDefinitionShape"):
        return "corpo", None
    reps = [r for r in (col.Representation.Representations or ()) if r is not None]
    bd = [r for r in reps if r.RepresentationIdentifier == "Body"]
    if len(bd) != 1:
        return "corpo", None
    b = bd[0]
    items = b.Items or ()
    if b.RepresentationType == "MappedRepresentation" or any(it is not None and it.is_a("IfcMappedItem") for it in items):
        return "mapeado", None
    if b.RepresentationType != "SweptSolid" or len(items) != 1 or items[0] is None or items[0].is_a() != "IfcExtrudedAreaSolid":
        return "corpo", None
    ex = items[0]
    if not _fpos(ex.Depth):
        return "corpo", None
    k = P._k(f)
    if not _fpos(k):
        return "ilegivel", None
    tol = P.TOL_MM * k
    pf = _ler_perfil_pilar(ex.SweptArea, k)
    if pf is None or (viga and pf[0] != "retangular"):
        return "perfil", None
    forma, c_prof, ux_prof, l_u, p_u, d_u = pf
    try:
        mw = U.get_local_placement(col.ObjectPlacement)
        if ex.Position is not None:
            if not ex.Position.is_a("IfcAxis2Placement3D") or ex.Position.Location is None or _coords_ok(ex.Position.Location.Coordinates, 3, exato=True) is None:
                return "extrusao", None
            for ax_dir in (ex.Position.Axis, ex.Position.RefDirection):
                if ax_dir is not None and _coords_ok(ax_dir.DirectionRatios, 3, exato=True) is None:
                    return "extrusao", None
            ms = U.get_axis2placement(ex.Position)
        else:
            ms = numpy.eye(4)
        dr_t = _coords_ok(ex.ExtrudedDirection.DirectionRatios, 3, exato=True) if ex.ExtrudedDirection is not None else None
        if dr_t is None:
            return "extrusao", None
        dr = numpy.array(dr_t, float)
    except (ValueError, ZeroDivisionError, TypeError, AttributeError, OverflowError, numpy.linalg.LinAlgError):
        return "extrusao", None
    if not _mat_ok(mw) or not _mat_ok(ms):
        return "extrusao", None
    dn = float(numpy.linalg.norm(dr))
    if dn <= 1e-9:
        return "extrusao", None
    du = dr / dn
    if abs(float(du[2])) < math.cos(P.TOL_ANG):
        return "extrusao", None
    m = mw @ ms
    if not _mat_ok(m):
        return "extrusao", None
    v_ext = m[:3, :3] @ du
    v_ext = v_ext / float(numpy.linalg.norm(v_ext))
    if (abs(float(v_ext[2])) > math.sin(P.TOL_ANG)) if viga else (math.acos(min(1.0, abs(float(v_ext[2])))) > P.TOL_ANG):
        return ("inclinada" if viga else "inclinado"), None
    ax = [r for r in reps if r.RepresentationIdentifier == "Axis"]
    if ax:
        ax_items = ax[0].Items or ()
        if len(ax) != 1 or len(ax_items) != 1 or ax_items[0] is None:
            return "eixo", None
        ap = _ler_curva_reta(ax_items[0], 3)
        if not ap or len(ap) != 2:
            return "eixo", None
        va = numpy.array(ap[1], float) - numpy.array(ap[0], float)
        la = float(numpy.linalg.norm(va))
        if not math.isfinite(la) or la <= 1e-9 or abs(la - float(ex.Depth)) > tol:
            return "eixo", None
        vc = ms[:3, :3] @ du
        vc = vc / float(numpy.linalg.norm(vc))
        if abs(float(numpy.dot(va / la, vc))) < math.cos(P.TOL_ANG):
            return "eixo", None
    rels_tp = [r for r in (col.IsTypedBy if hasattr(col, "IsTypedBy") else (col.IsDefinedBy or ())) if r.is_a("IfcRelDefinesByType")]
    if len(rels_tp) > 1 or any(r.RelatingType is None or not r.RelatingType.is_a("IfcBeamType" if viga else "IfcColumnType") for r in rels_tp):
        return "tipo", None
    tp = rels_tp[0].RelatingType if rels_tp else None
    eh_arb = ex.SweptArea.is_a() == "IfcArbitraryClosedProfileDef"
    for m_rel in (col.HasAssociations or ()):
        if not m_rel.is_a("IfcRelAssociatesMaterial"):
            continue
        mt = m_rel.RelatingMaterial
        if mt is None:
            return "material", None
        if mt.is_a("IfcMaterialProfileSetUsageTapering"):
            return "material", None
        if mt.is_a("IfcMaterialProfileSetUsage"):
            if mt.ForProfileSet is None or not _mps_bate(mt.ForProfileSet, forma, l_u, p_u, d_u, k, tol, eh_arb):
                return "material", None
        elif mt.is_a("IfcMaterialProfileSet"):
            if not _mps_bate(mt, forma, l_u, p_u, d_u, k, tol, eh_arb):
                return "material", None
        elif not mt.is_a("IfcMaterial"):
            return "material", None
    if tp is not None:
        for m_rel in (tp.HasAssociations or ()):
            if not m_rel.is_a("IfcRelAssociatesMaterial"):
                continue
            mt = m_rel.RelatingMaterial
            if mt is None:
                return "material", None
            if mt.is_a("IfcMaterialProfileSet"):
                if not _mps_bate(mt, forma, l_u, p_u, d_u, k, tol, eh_arb):
                    return "material", None
            elif not mt.is_a("IfcMaterial"):
                return "material", None
    q0 = (m @ numpy.array([c_prof[0], c_prof[1], 0.0, 1.0]))[:3]
    q1 = (m @ numpy.array([c_prof[0] + ex.Depth * du[0], c_prof[1] + ex.Depth * du[1], ex.Depth * du[2], 1.0]))[:3]
    if viga:
        return _geo_viga(n, tp, m, q0, q1, ux_prof, l_u, p_u, k)
    wb = q0 if q0[2] <= q1[2] else q1
    zn = float(U.get_local_placement(n.ObjectPlacement)[2, 3])
    base, alt = float((wb[2] - zn) / k), float(ex.Depth / k)
    dims = (d_u / k,) if forma == "circular" else (l_u / k, p_u / k)
    if (
        not (numpy.all(numpy.isfinite(q0)) and numpy.all(numpy.isfinite(q1)) and numpy.all(numpy.isfinite(wb)))
        or not (math.isfinite(base) and math.isfinite(alt) and all(math.isfinite(x) for x in dims))
        or not (math.isfinite(float(wb[0] / k)) and math.isfinite(float(wb[1] / k)))
        or any(not (0.05 - 1e-9 <= x <= 5.0 + 1e-9) or round(x * k, 6) <= 0 for x in dims)
        or not (0.0 < alt <= 100.0 + 1e-9)
        or round(alt * k, 6) <= 0
        or abs(base) > 1000.0 + 1e-9
    ):
        return "dimensao", None
    if forma == "circular":
        l, p_dim, d, rot = None, None, float(d_u / k), 0.0
    else:
        l, p_dim, d = float(l_u / k), float(p_u / k), None
        wx = m[:3, :3] @ numpy.array([ux_prof[0], ux_prof[1], 0.0])
        rot = float(math.atan2(float(wx[1]), float(wx[0])) % (2.0 * math.pi))
        if abs(rot - 2.0 * math.pi) < 1e-12:
            rot = 0.0
    estr = (UE.get_psets(col, psets_only=True).get("Pset_ColumnCommon") or {}).get("LoadBearing") is True
    return None, GeoPilar(
        n.GlobalId, (float(wb[0] / k), float(wb[1] / k)), base, alt, forma, l, p_dim, d, rot, estr, tp.GlobalId if tp else None
    )


def _geo_viga(n, tp, m, q0, q1, ux_prof, l_u, p_u, k):
    # eixo vertical do perfil: o 1o (XDim) ou o 2o (YDim); nenhum <= TOL_ANG = torção (R11)
    ang = [math.acos(min(1.0, abs(float((m[:3, :3] @ e)[2])))) for e in ((ux_prof[0], ux_prof[1], 0.0), (-ux_prof[1], ux_prof[0], 0.0))]
    if min(ang) > P.TOL_ANG:
        return "torcao", None
    h, w = (l_u, p_u) if ang[0] <= P.TOL_ANG else (p_u, l_u)
    zn = float(U.get_local_placement(n.ObjectPlacement)[2, 3])
    p1, p2 = (float(q0[0] / k), float(q0[1] / k)), (float(q1[0] / k), float(q1[1] / k))
    desl, L = float(((q0[2] + q1[2]) / 2.0 + h / 2.0 - zn) / k), math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    vals = (*p1, *p2, desl, L, h / k, w / k)
    if (
        not all(math.isfinite(v) for v in vals)
        or any(abs(v) > 1e6 + 1e-9 for v in (*p1, *p2))
        or abs(desl) > 1000.0 + 1e-9
        or L < 0.01 - 1e-9
        or round(L * k, 6) <= 0
        or any(not 0.05 - 1e-9 <= x / k <= 5.0 + 1e-9 or round(x, 6) <= 0 for x in (h, w))
    ):
        return "dimensao", None
    return None, GeoViga(n.GlobalId, p1, p2, desl, float(w / k), float(h / k), tp.GlobalId if tp else None)


def _seguro(f, guid, viga):
    try:
        return _analisar(f, guid, viga)
    except Exception:
        return "ilegivel", None


def reconhecer_editavel_pilar(arquivo, guid):
    mot, _ = _seguro(arquivo, guid, False)
    return Reconhecimento("editavel" if mot is None else "travada", mot)


def ler_pilar(arquivo, guid):
    mot, geo = _seguro(arquivo, guid, False)
    if mot:
        raise EstruturaInvalida(f"pilar travado: {mot}")
    return geo


def reconhecer_editavel_viga(arquivo, guid):
    mot, _ = _seguro(arquivo, guid, True)
    return Reconhecimento("editavel" if mot is None else "travada", mot)


def ler_viga(arquivo, guid):
    mot, geo = _seguro(arquivo, guid, True)
    if mot:
        raise EstruturaInvalida(f"viga travada: {mot}")
    return geo


def _sair(f, rel, attr, elem):
    resto = [e for e in getattr(rel, attr) if e != elem]
    if resto:
        setattr(rel, attr, resto)
    else:
        f.remove(rel)


def _limpar(f, *velhos):  # só o que ficou sem dono (peça que divide a entidade não perde nada)
    for e in velhos:
        inv = f.get_inverse(e) if e is not None and e.is_a("IfcProductDefinitionShape") else ()
        if inv and all(i.is_a("IfcShapeAspect") for i in inv):  # corpo sem produto, só com aspecto: aspecto sai junto
            for a in inv:
                UE.remove_deep2(f, a)  # o último aspecto leva o PDS e o corpo junto
            continue
        if e is not None and f.get_total_inverses(e) == 0:
            UE.remove_deep2(f, e)


def _trocar_tipo(f, elem, tp, cardinal):
    velho = getattr(UE.get_type(elem), "Name", None)
    for r in [r for r in f.by_type("IfcRelDefinesByType") if elem in r.RelatedObjects]:
        _sair(f, r, "RelatedObjects", elem)
    _vincular_tipo(f, elem, tp)
    if elem.Name == velho:  # nome dado pelo usuário fica
        elem.Name = tp.Name
    for r in [r for r in elem.HasAssociations if r.is_a("IfcRelAssociatesMaterial") and (f.schema == "IFC4" or (r.RelatingMaterial is not None and r.RelatingMaterial.is_a("IfcMaterial")))]:
        mt = r.RelatingMaterial
        _sair(f, r, "RelatedObjects", elem)
        _limpar(f, mt)
    if f.schema == "IFC4":
        P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[elem], RelatingMaterial=f.createIfcMaterialProfileSetUsage(
            next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")), cardinal, None))


def _trocar_estrutural(f, col, val):
    rels = [r for r in col.IsDefinedBy if r.is_a("IfcRelDefinesByProperties") and r.RelatingPropertyDefinition is not None
            and r.RelatingPropertyDefinition.is_a("IfcPropertySet") and r.RelatingPropertyDefinition.Name == "Pset_ColumnCommon"]
    if not rels:
        return _gravar_pset_loadbearing(f, col, "Pset_ColumnCommon", val)
    rel = rels[0]
    ps = rel.RelatingPropertyDefinition
    if len(rel.RelatedObjects) > 1 or f.get_total_inverses(ps) > 1:  # dividido com outra peça: clona, nunca edita no lugar
        ps = P._rel(f, "IfcPropertySet", Name=ps.Name, Description=ps.Description, HasProperties=[UE.copy(f, q) for q in ps.HasProperties])
        if len(rel.RelatedObjects) > 1:
            _sair(f, rel, "RelatedObjects", col)
            P._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[col], RelatingPropertyDefinition=ps)
        else:
            rel.RelatingPropertyDefinition = ps
    lb = next((q for q in ps.HasProperties if q.Name == "LoadBearing"), None)
    if lb is None:
        ps.HasProperties = (*ps.HasProperties, f.createIfcPropertySingleValue("LoadBearing", None, f.createIfcBoolean(bool(val)), None))
    else:
        lb.NominalValue = f.createIfcBoolean(bool(val))


def _dif(a, b):  # 1e-6 m / 1e-6 rad; rotação módulo 2*pi
    for nm, x, y in zip(a._fields, a, b):
        if nm == "rotacao":
            if abs((y - x + math.pi) % (2.0 * math.pi) - math.pi) > 1e-6:
                return True
        elif isinstance(x, tuple):
            if any(abs(i - j) > 1e-6 for i, j in zip(x, y)):
                return True
        elif isinstance(x, float) and isinstance(y, float):
            if abs(x - y) > 1e-6:
                return True
        elif x != y:
            return True
    return False


def _guid_txt(v, o):
    if not isinstance(v, str):
        raise EstruturaInvalida(f"{o} inválido")
    return v


def _pedido(viga, **kw):  # validação de tudo o que veio, antes de abrir arquivo ou transação
    ped = {}
    if (tp := kw.pop("topo_preso", None)) is not None:
        if not isinstance(tp, bool):
            raise EstruturaInvalida("topo_preso deve ser bool")
        ped["topo_preso"] = tp
    if (ac := kw.pop("acompanhar", None)) is not None:
        if not viga or not isinstance(ac, bool):
            raise EstruturaInvalida("acompanhar inválido")
        ped["acompanhar"] = ac
    for nm, v in kw.items():
        if v is None:
            continue
        if nm in ("tipo", "nivel"):
            ped[nm] = _guid_txt(v, nm)
        elif nm == "estrutural":
            if not isinstance(v, bool):
                raise EstruturaInvalida("estrutural deve ser bool")
            ped[nm] = v
        elif nm == "rotacao":
            ped[nm] = _norm_rot(v)
        else:
            x = _num(v, nm)
            if abs(x) > 1000.0 or (nm == "altura" and not 0.0 < x <= 100.0):
                raise EstruturaInvalida(f"{nm} fora dos limites")
            ped[nm] = x
    return ped


def _perfil_edicao(f, tp, viga, g1):
    if f.schema == "IFC4" and not _pos_ident(next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")).MaterialProfiles[0].Profile) and not viga:
        return _criar_perfil(f, tp.Name, g1.forma, g1.largura, g1.profundidade, g1.diametro)  # medidas do mundo
    if viga:
        return _perfil_viga(f, tp, g1.largura, g1.altura)
    return _perfil_para_instancia(f, tp)[1]


def _regravar(f, col, g1, viga, n):  # grava a peça inteira de novo a partir do Geo (Body e Axis novos; o antigo sai se ficou sem dono)
    try:  # tipo importado pode não ter seção legível (ou nem existir): perfil próprio
        tp_ef = f.by_guid(g1.tipo)
        _ler_secao_tipo(f, tp_ef)
        pr = _perfil_edicao(f, tp_ef, viga, g1)
    except (EstruturaInvalida, KeyError, TypeError, AttributeError, RuntimeError, StopIteration):
        pr = _criar_perfil(f, col.Name, "retangular" if viga else g1.forma, g1.largura,
                           g1.altura if viga else g1.profundidade, None if viga else g1.diametro)
    rep, pl = col.Representation, col.ObjectPlacement
    velhas = {r.RepresentationIdentifier: r for r in rep.Representations} if rep is not None else {}
    if viga:
        _gravar_viga(f, col, n, pr, g1.p1, g1.p2, g1.deslocamento, g1.altura)
    else:
        _gravar_pilar(f, col, n, pr, *g1.ponto, g1.base, g1.altura, g1.rotacao)
    if rep is not None:
        _herdar(f, col, rep, velhas)
    P._religar_filhos(f, pl, col.ObjectPlacement)
    _limpar(f, rep, pl)


def _herdar(f, col, pds, velhas):  # camada, cor e reps extras do corpo velho passam ao novo; o que é dividido fica e é copiado
    vai = {pds} if all(i.is_a("IfcShapeAspect") for i in f.get_inverse(pds)) else set()
    novas = {r.RepresentationIdentifier: r for r in col.Representation.Representations}
    pares = [(velhas[nm], novas[nm]) for nm in ("Body", "Axis") if nm in velhas and nm in novas]
    pares += [(o.Items[0], n.Items[0]) for o, n in list(pares) if len(o.Items) == 1 and len(n.Items) == 1]
    for o, n in pares:
        inv = list(f.get_inverse(o))
        if all(i in vai or i.is_a("IfcStyledItem") or i.is_a("IfcPresentationLayerAssignment") for i in inv):
            vai.add(o)
        for i in inv:
            if i.is_a("IfcPresentationLayerAssignment"):
                i.AssignedItems = [*(x for x in i.AssignedItems if x != o or o not in vai), n]
            elif i.is_a("IfcStyledItem"):
                (i if o in vai else UE.copy(f, i)).Item = n
    for r in pds.Representations:
        if r.RepresentationIdentifier in ("Body", "Axis"):
            continue
        if pds in vai:
            pds.Representations = [x for x in pds.Representations if x != r]
        col.Representation.Representations = [*col.Representation.Representations, r if pds in vai else UE.copy_deep(f, r, exclude=["IfcRepresentationContext"])]


def _mudar(sessao, historico, guid, viga, ped):
    nome = "viga" if viga else "pilar"
    guid = _guid_txt(guid, nome)
    with sessao.escrever(espera=0.2) as esc:
        try:
            f = esc.arquivo
            k = P._k(f)
            col = _ent(f, guid, "IfcBeam" if viga else "IfcColumn", nome)
            if "altura" in ped and not viga and not round(ped["altura"] * k, 6) > 0:
                raise EstruturaInvalida("altura vira Depth 0 na unidade do arquivo")
            tp = _ent(f, ped["tipo"], "IfcBeamType" if viga else "IfcColumnType", "tipo") if "tipo" in ped else None
            sec = _ler_secao_tipo(f, tp) if tp else None
            if sec and viga and sec[0] != "retangular":
                raise EstruturaInvalida("tipo de viga circular")
            if sec:
                _validar_forma_pilar(*sec[:4])
            if tp:
                _tipo_legivel(f, tp)
            n_novo = _nivel_ok(f, ped["nivel"]) if "nivel" in ped else None
            mot, g0 = _analisar(f, guid, viga)
            if mot:
                raise EstruturaInvalida(f"{nome} travado: {mot}")
            i = _id(guid)
            r = None if i is None else historico._lat.obter("estrutura", i)
            preso = not viga and _reg_ok(r, "pilar") and r["topo_nivel"] in _niveis(f)
            pedido = ped.get("topo_preso")
            quer = preso if pedido is None else pedido
            if "altura" in ped and quer:
                raise EstruturaInvalida("altura travada: topo preso")
            if pedido and i is None:
                raise EstruturaInvalida("GlobalId fora do padrão: não prende")
            upd = {k_: v for k_, v in ped.items() if k_ not in ("tipo", "topo_preso", "acompanhar")}
            if tp and tp.GlobalId != g0.tipo:
                upd["tipo"] = tp.GlobalId
                upd.update(zip(("largura", "altura") if viga else ("forma", "largura", "profundidade", "diametro"),
                               sec[1:3] if viga else sec[:4]))
            g1 = g0._replace(**upd)
            if not viga and g1.forma == "circular":
                g1 = g1._replace(rotacao=0.0)
            op = None  # (método do lado, registro): mudança no .obim, no mesmo passo
            if not viga and quer and (not preso or "base" in ped):
                cotas = _niveis(f)
                topo = r["topo_nivel"] if preso else _acima_de(f, cotas, g1.nivel)
                g1 = g1._replace(altura=_altura_presa(f, cotas, g1.nivel, g1.base, topo, r["deslocamento_topo"] if preso else 0.0))
                if not preso:
                    op = ("alterar" if r is not None else "criar", _reg_pilar(topo))
                elif r["invertida"]:
                    op = ("alterar", {**r, "invertida": False})
            elif pedido is False and r is not None:
                op = ("apagar",)
            elif viga and ped.get("acompanhar") is True:
                if i is None:
                    raise EstruturaInvalida("GlobalId fora do padrão: não prende")
                if not _reg_ok(r, "viga") or r["ref_nivel"] != g1.nivel or abs(r["deslocamento_topo"] - g1.deslocamento) > 1e-6:
                    op = ("alterar" if r is not None else "criar", _reg_viga(g1.nivel, g1.deslocamento))
            elif viga and ped.get("acompanhar") is False:
                if r is not None:
                    op = ("apagar",)
            elif viga and r is not None and _reg_ok(r, "viga") and ("nivel" in ped or "deslocamento" in ped):
                op = ("alterar", {**r, "ref_nivel": g1.nivel, "deslocamento_topo": g1.deslocamento})
            if not _dif(g0, g1) and op is None:
                return None
            with historico.transacao(esc, rotulo=f"Editar {nome}") as t:
                if g1.tipo != g0.tipo:
                    _trocar_tipo(f, col, tp, 8 if viga else 5)
                if _dif(g0, g1 if viga else g1._replace(estrutural=g0.estrutural)):
                    _regravar(f, col, g1, viga, n_novo or f.by_guid(g1.nivel))
                if viga and g1.nivel != g0.nivel:
                    for r in list(col.ContainedInStructure):
                        _sair(f, r, "RelatedElements", col)
                    _vincular_nivel(f, col, n_novo)
                if not viga and g1.estrutural != g0.estrutural:
                    _trocar_estrutural(f, col, g1.estrutural)
                if op:
                    getattr(t.lado, op[0])("estrutura", i, *op[1:])
            return t.resumo
        except (EstruturaInvalida, HistoricoQuebrado):
            raise
        except Exception as e:
            raise EstruturaInvalida(f"{nome} não pôde ser editado: {type(e).__name__}") from e


def mudar_pilar(sessao, historico, guid, *, tipo=None, altura=None, topo_preso=None, rotacao=None, estrutural=None, base=None):
    return _mudar(sessao, historico, guid, False, _pedido(False, tipo=tipo, altura=altura, topo_preso=topo_preso, rotacao=rotacao, estrutural=estrutural, base=base))


def mudar_viga(sessao, historico, guid, *, tipo=None, nivel=None, deslocamento=None, acompanhar=None):
    return _mudar(sessao, historico, guid, True, _pedido(True, tipo=tipo, nivel=nivel, deslocamento=deslocamento, acompanhar=acompanhar))

def _lista(guids):
    if not isinstance(guids, (list, tuple)) or any(not isinstance(g, str) for g in guids):
        raise EstruturaInvalida("guids inválido")
    return list(dict.fromkeys(guids))


def _checar_mover(f, guids, nome):  # posição das peças e dos dependentes: sem posição ou em grade não move
    from openbim_app import niveis as N
    mexe = {x for g in guids for x in (g, *N.dependentes(f, g))}
    for g in mexe:
        e = f.by_guid(g)
        if (e.ObjectPlacement is None and g in guids) or (e.ObjectPlacement is not None and not _placement_ok(e.ObjectPlacement)):
            raise EstruturaInvalida(f"{nome} sem posição ou em grade")


def _mover_pecas(sessao, historico, guids, vetor, viga):
    from openbim_app import niveis as N
    gs = _lista(guids)
    if not isinstance(vetor, (list, tuple)) or len(vetor) != 3:
        raise EstruturaInvalida("vetor inválido")
    v = [_num(c, "vetor") for c in vetor]
    if any(abs(c) > 1e6 for c in v) or v[2] != 0:
        raise EstruturaInvalida("vetor fora de 1e6 m ou com dz")
    if not gs or not any(v):
        return None
    nome = "viga" if viga else "pilar"
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        try:
            k = P._k(f)
            es = [_ent(f, g, "IfcBeam" if viga else "IfcColumn", nome) for g in gs]
            _checar_mover(f, [e.GlobalId for e in es], nome)
            with historico.transacao(esc, rotulo="Mover") as t:
                N._mover(f, gs, tuple(c * k for c in v))
        except (EstruturaInvalida, HistoricoQuebrado):
            raise
        except Exception as e:
            raise EstruturaInvalida(f"{nome} não pôde ser movido: {type(e).__name__}") from e
    return t.resumo


def mover_pilar(sessao, historico, guids, vetor):
    return _mover_pecas(sessao, historico, guids, vetor, False)


def mover_viga(sessao, historico, guids, vetor):
    return _mover_pecas(sessao, historico, guids, vetor, True)


def _apagar_pecas(sessao, historico, guids, viga):
    from collections import Counter
    from openbim_app import edicao as ED
    gs = _lista(guids)
    cls = "IfcBeam" if viga else "IfcColumn"
    with sessao.escrever(espera=0.2) as esc:
        a = esc.arquivo
        try:
            ok, rec = [], []
            for g in gs:
                e = ED._por_guid(a, g)
                (ok if e is not None and e.is_a(cls) else rec).append(g)
            if not ok:
                return ED.ResultadoApagar(None, {}, rec)
            feitas = {}
            ED._cascata([a.by_guid(g) for g in ok], feitas)
            contagem = Counter(c for g, c in feitas.items() if not a.by_guid(g).is_a("IfcFeatureElement"))
            cand = set()
            for g in feitas:
                for x in ED._anexos(a.by_guid(g)):
                    for raiz in (x.ObjectPlacement, x.Representation, *(r.RelatingMaterial for r in getattr(x, "HasAssociations", ())
                                                                        if r.is_a("IfcRelAssociatesMaterial"))):
                        if raiz is not None:
                            cand |= {y.id() for y in a.traverse(raiz) if not y.is_a("IfcRoot") and not y.is_a("IfcRepresentationContext")}
            with historico.transacao(esc, rotulo=ED.rotulo_apagar(contagem)) as t:
                for g in feitas:  # Pset dividido com outra peça: a peça só sai da relação
                    x = a.by_guid(g)
                    if getattr(x, "Representation", None) is not None and sum(i.is_a("IfcProduct") for i in a.get_inverse(x.Representation)) > 1:
                        x.Representation = None  # corpo dividido com outra peça fica com ela
                    for r in list(getattr(x, "IsDefinedBy", ())):
                        if not r.is_a("IfcRelDefinesByProperties"):
                            continue
                        if len(r.RelatedObjects) > 1:
                            r.RelatedObjects = [o for o in r.RelatedObjects if o != x]
                        elif r.RelatingPropertyDefinition is not None and a.get_total_inverses(r.RelatingPropertyDefinition) > 1:
                            a.remove(r)
                limpar_vinculos(t.lado, list(feitas))
                ED._remover(a, feitas)
                mudou = True
                while mudou:
                    mudou = False
                    for i in list(cand):
                        try:
                            y = a.by_id(i)
                        except RuntimeError:
                            cand.discard(i)
                            continue
                        if a.get_total_inverses(y) == 0:
                            a.remove(y)
                            cand.discard(i)
                            mudou = True
        except (EstruturaInvalida, HistoricoQuebrado):
            raise
        except Exception as e:
            raise EstruturaInvalida(f"não foi possível apagar: {type(e).__name__}") from e
    return ED.ResultadoApagar(t.resumo, dict(contagem), rec)


def limpar_vinculos(lado, guids_apagados):  # dentro da transação de apagar: o registro sai com a peça
    for g in guids_apagados:
        if (i := _id(g)) is not None and lado.obter("estrutura", i) is not None:
            lado.apagar("estrutura", i)


def _altura_ruim(f, alt):  # abaixo de 1 cm (invertida) ou acima de 100 m (limite da peça): Depth e Axis ficam
    return P.invertida(f, alt) or alt / P._k(f) > 100.0 + 1e-9


def recalcular_vinculos(arquivo, lado, eventos):  # dentro da transação "Editar níveis"; devolve os GlobalId invertidos
    f, k, inv = arquivo, P._k(arquivo), []
    cotas = {n.guid: n.cota for n in N.ler_niveis(f)}
    vigas_vinculadas = set()
    for i, g, r in _regs(lado):
        viga = isinstance(r, dict) and r.get("classe") == "viga"
        mot, geo = _seguro(f, g, viga)
        if mot or not _reg_ok(r, "viga" if viga else "pilar") or (not viga and r["topo_nivel"] not in cotas):
            try:
                if f.by_guid(g).is_a("IfcBeam"):
                    vigas_vinculadas.add(g)
            except (RuntimeError, TypeError, ValueError):
                pass
            lado.apagar("estrutura", i)  # peça sumiu, travou, topo apagado ou registro ruim: vira fixa
        elif viga:
            vigas_vinculadas.add(g)
            if r["ref_nivel"] not in cotas:  # ref apagado com destino: a viga fica onde está
                lado.alterar("estrutura", i, {**r, "ref_nivel": geo.nivel, "deslocamento_topo": geo.deslocamento})
        else:
            alt = round(cotas[r["topo_nivel"]] + r["deslocamento_topo"] * k - (cotas[geo.nivel] + geo.base * k), 6)
            ruim = _altura_ruim(f, alt)
            if ruim:
                inv.append(g)
            elif abs(geo.altura - alt / k) > 1e-6:
                _regravar(f, f.by_guid(g), geo._replace(altura=alt / k), False, f.by_guid(geo.nivel))
            if ruim != r["invertida"]:
                lado.alterar("estrutura", i, {**r, "invertida": ruim})
    tem_dz_viga = False
    dz_viga = {}
    dz_nivel = {}
    for ev in eventos or ():
        if len(ev) >= 2 and ev[0] == "vigas_dz" and isinstance(ev[1], dict):
            tem_dz_viga = True
            for gm, dy in ev[1].items():
                dz_viga[gm] = dz_viga.get(gm, 0.0) + float(dy)
        elif len(ev) >= 3 and ev[0] == "mover":
            dy = float(ev[2]) / k
            for gn in ev[1]:
                if isinstance(gn, str):
                    dz_nivel[gn] = dz_nivel.get(gn, 0.0) + dy
    if (tem_dz_viga and dz_viga) or (not tem_dz_viga and dz_nivel):
        for b in f.by_type("IfcBeam"):
            if b.GlobalId in vigas_vinculadas:
                continue
            mot, geo = _seguro(f, b.GlobalId, True)
            if mot:
                continue
            dz = (dz_viga.get(b.GlobalId, 0.0) / k) if tem_dz_viga else dz_nivel.get(geo.nivel, 0.0)
            if abs(dz) <= 1e-9:
                continue
            novo_desl = geo.deslocamento - dz
            if abs(novo_desl) <= 1000.0 + 1e-9:
                novo_desl = max(-1000.0, min(1000.0, novo_desl))
                _regravar(f, b, geo._replace(deslocamento=novo_desl), True, f.by_guid(geo.nivel))
    return sorted(inv)


def _pilar_existe(f, g):
    try:
        return f.by_guid(g).is_a("IfcColumn")
    except (RuntimeError, TypeError, ValueError):
        return False


def _conteiner(f, g):  # GlobalId do único nível que contém a peça, ou None
    try:
        ns = [r.RelatingStructure for r in f.by_guid(g).ContainedInStructure]
        return ns[0].GlobalId if len(ns) == 1 and ns[0] is not None and ns[0].is_a("IfcBuildingStorey") else None
    except (RuntimeError, TypeError, ValueError, AttributeError):
        return None


def previa_vinculos(arquivo, plano, lateral):  # (invertidas, soltas) como (GlobalId, Name); não muda nada
    f, k = arquivo, P._k(arquivo)
    regs = [(g, r) for _, g, r in _regs(lateral) if not (isinstance(r, dict) and r.get("classe") == "viga") and _pilar_existe(f, g)]
    if not regs:
        return (), ()
    cota, ps, somem, inv, soltas = {n.guid: n.cota for n in N.ler_niveis(f)}, {}, set(), [], []
    for g, r in regs:
        mot, geo = _seguro(f, g, False)
        ok = mot is None and _reg_ok(r, "pilar")
        # registro None = vira solta (travada ou registro ruim); z None = sem leitura
        ps[g] = [r if ok else None, cota[geo.nivel] + geo.base * k if ok else None, geo.nivel if ok else _conteiner(f, g)]
    for p in N._planejar(f, plano):
        if p[0] == "mover":
            for c in p[1]:
                cota[c] += p[2]
            for v in ps.values():
                if v[1] is not None and v[2] in p[1]:
                    v[1] += p[2]
        elif p[0] == "inserir":
            cota[p[1]] = float(p[2].cota)
        elif p[0] == "apagar":
            cota.pop(p[1], None)
            for g, v in ps.items():
                if v[2] == p[1]:
                    somem.add(g) if p[2] is None else v.__setitem__(2, p[2])
    for g, (r, z, _) in ps.items():
        if g in somem:
            continue
        if r is None or r["topo_nivel"] not in cota:
            soltas.append((g, f.by_guid(g).Name))
        elif _altura_ruim(f, round(cota[r["topo_nivel"]] + r["deslocamento_topo"] * k - z, 6)):
            inv.append((g, f.by_guid(g).Name))
    return tuple(sorted(inv)), tuple(sorted(soltas))


def apagar_pilar(sessao, historico, guids):
    return _apagar_pecas(sessao, historico, guids, False)


def apagar_viga(sessao, historico, guids):
    return _apagar_pecas(sessao, historico, guids, True)


# ---- editar tipo (spec F2-S06 §5, §7) ----
SUF_ANTIGA = " (seção antiga)"


def _assoc(tp):
    return [r for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]


def _nome_copia(f, cls, antigo, ocupado):  # "<nome> (seção antiga)", depois " 2", " 3"; corta o nome antigo para caber em 255
    usados = {(t.Name or "").strip() for t in f.by_type(cls)} | {ocupado}
    i, s = 1, SUF_ANTIGA
    while (nome := antigo[:255 - len(s)] + s) in usados:
        i += 1
        s = f"{SUF_ANTIGA} {i}"
    return nome


def _repontar(f, x, velho, novo, grupo):  # Usage da peça: só ForProfileSet; Usage dividido com peça de fora do grupo: copia
    for rel in [r for r in x.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]:
        u = rel.RelatingMaterial
        if u is not None and u == velho:  # peça ligada direto ao conjunto do tipo
            if set(rel.RelatedObjects) <= grupo:
                rel.RelatingMaterial = novo
            else:
                rel.RelatedObjects = [o for o in rel.RelatedObjects if o != x]
                P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[x], RelatingMaterial=novo)
            continue
        if u is None or not u.is_a("IfcMaterialProfileSetUsage") or u.ForProfileSet != velho:
            continue
        if {o for r in f.get_inverse(u) if r.is_a("IfcRelAssociatesMaterial") for o in r.RelatedObjects} <= grupo:
            u.ForProfileSet = novo
            continue
        nu = UE.copy(f, u)
        nu.ForProfileSet = novo
        if len(rel.RelatedObjects) > 1:
            rel.RelatedObjects = [o for o in rel.RelatedObjects if o != x]
            P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[x], RelatingMaterial=nu)
        else:
            rel.RelatingMaterial = nu


def _tirar_material(f, tp):  # o tipo sai do material/seção que tinha (quem divide com ele não perde nada); devolve os velhos
    velhos = []
    for r in _assoc(tp):
        velhos.append(r.RelatingMaterial)
        _sair(f, r, "RelatedObjects", tp)
    if f.schema == "IFC2X3":
        ps = [p for p in (tp.HasPropertySets or ()) if p.is_a("IfcPropertySet") and p.Name == "OBIM_Secao"]
        tp.HasPropertySets = [p for p in tp.HasPropertySets if p not in ps] or None
        velhos += ps
    return velhos


def _editar_tipo(sessao, historico, tipo, viga, ped, continuar):
    nome_cls = "viga" if viga else "pilar"
    cls = "IfcBeamType" if viga else "IfcColumnType"
    tipo = _guid_txt(tipo, "tipo")
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        try:
            tp = _ent(f, tipo, cls, "tipo")
            try:
                forma0, l0, p0, d0, mat0 = _ler_secao_tipo(f, tp)
            except (KeyError, TypeError, AttributeError) as e:
                raise EstruturaInvalida("tipo sem seção legível") from e
            _tipo_legivel(f, tp)
            forma1 = ped.get("forma") or forma0
            if viga:
                l1, p1, d1 = ped.get("largura", l0), ped.get("altura", p0), None
            elif forma1 == forma0:
                if (forma1 == "retangular" and "diametro" in ped) or (forma1 == "circular" and {"largura", "profundidade"} & ped.keys()):
                    raise EstruturaInvalida("medida de outra forma")
                l1, p1, d1 = _validar_forma_pilar(forma1, ped.get("largura", l0), ped.get("profundidade", p0), ped.get("diametro", d0))
            else:
                l1, p1, d1 = _validar_forma_pilar(forma1, ped.get("largura"), ped.get("profundidade"), ped.get("diametro"))
            mud = forma1 != forma0 or any(a is not None and b is not None and abs(a - b) > 1e-6 for a, b in ((l1, l0), (p1, p0), (d1, d0)))
            if not mud:
                l1, p1, d1 = l0, p0, d0  # diferença abaixo de 1e-6 m não grava
            antigo = (tp.Name or "").strip()
            nome1, mat1 = ped.get("nome", antigo), ped.get("material", mat0)
            if nome1 != antigo and nome1 in {(t.Name or "").strip() for t in f.by_type(cls) if t != tp}:
                raise EstruturaInvalida("nome de tipo repetido")
            if not mud and nome1 == antigo and mat1 == mat0:
                return None
            insts = [o for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp for o in r.RelatedObjects]
            eds, trav = [], []  # classificar antes de mexer em qualquer coisa
            for x in insts if mud else ():
                mot, g = _seguro(f, x.GlobalId, viga)
                if mot is None:
                    eds.append((x, g))
                else:
                    cont = next((r.RelatingStructure.GlobalId for r in getattr(x, "ContainedInStructure", ()) or ()), None)
                    trav.append((x, (x.GlobalId, x.Name, cont, mot)))
            if trav and not continuar:
                raise TipoComTravadas([t for _, t in trav])
            with historico.transacao(esc, rotulo=f"Editar tipo de {nome_cls}") as t:
                velho_set = next((r.RelatingMaterial for r in _assoc(tp)), None) if f.schema == "IFC4" else None
                velhos = _tirar_material(f, tp)
                if trav:  # as travadas ficam com a seção e o material antigos, num tipo cópia
                    cp = _novo_tipo(f, cls, _nome_copia(f, cls, antigo, nome1), mat0, forma0, l0, p0, d0)
                    gt = {x for x, _ in trav}
                    for x in gt:
                        for r in [r for r in f.by_type("IfcRelDefinesByType") if x in r.RelatedObjects]:
                            _sair(f, r, "RelatedObjects", x)
                        _vincular_tipo(f, x, cp)
                        if f.schema == "IFC4":
                            _repontar(f, x, velho_set, _assoc(cp)[0].RelatingMaterial, gt)
                novo = _novo_tipo(f, cls, nome1, mat1, forma1, l1, p1, d1)  # só para fabricar seção e material; o tipo fica com eles
                for r in _assoc(novo):
                    r.RelatedObjects = [tp]
                if f.schema == "IFC2X3":
                    tp.HasPropertySets = [*(tp.HasPropertySets or ()), *novo.HasPropertySets]
                    novo.HasPropertySets = None
                f.remove(novo)
                velho, tp.Name = tp.Name, nome1
                P.seguir_nome_do_tipo(f, tp, velho)
                if f.schema == "IFC4":
                    fica = {x for x in insts if x not in {y for y, _ in trav}}
                    for x in fica:
                        _repontar(f, x, velho_set, _assoc(tp)[0].RelatingMaterial, fica)
                for x, g in eds:
                    rep, pl = x.Representation, x.ObjectPlacement
                    n = f.by_guid(g.nivel)
                    if viga:
                        _gravar_viga(f, x, n, _perfil_viga(f, tp, l1, p1), g.p1, g.p2, g.deslocamento, p1)
                    else:
                        _gravar_pilar(f, x, n, _perfil_para_instancia(f, tp)[1], *g.ponto, g.base, g.altura, 0.0 if forma1 == "circular" else g.rotacao)
                    P._religar_filhos(f, pl, x.ObjectPlacement)
                    _limpar(f, rep, pl)
                _limpar(f, *velhos)
            return t.resumo
        except (EstruturaInvalida, HistoricoQuebrado):
            raise
        except Exception as e:
            raise EstruturaInvalida(f"tipo não pôde ser editado: {type(e).__name__}") from e


def _ped_tipo(**kw):  # validação de tudo o que veio, antes de abrir arquivo ou transação
    ped = {}
    for nm, v in kw.items():
        if v is None:
            continue
        if nm in ("nome", "material"):
            ped[nm] = _txt(v, nm)
        elif nm == "forma":
            if v not in ("retangular", "circular"):
                raise EstruturaInvalida("forma inválida")
            ped[nm] = v
        else:
            ped[nm] = _sec(v, nm)
    return ped


def editar_tipo_pilar(sessao, historico, tipo, *, nome=None, forma=None, largura=None, profundidade=None, diametro=None, material=None,
                      continuar_travadas=False):
    return _editar_tipo(sessao, historico, tipo, False, _ped_tipo(nome=nome, forma=forma, largura=largura, profundidade=profundidade,
                                                                  diametro=diametro, material=material), continuar_travadas)


def editar_tipo_viga(sessao, historico, tipo, *, nome=None, largura=None, altura=None, material=None, continuar_travadas=False):
    return _editar_tipo(sessao, historico, tipo, True, _ped_tipo(nome=nome, largura=largura, altura=altura, material=material), continuar_travadas)
