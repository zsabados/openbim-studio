# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pisos e tipos de piso (IfcSlab / IfcSlabType) com camadas de material."""

import math
import numbers
from collections import namedtuple

import ifcopenshell.guid
import ifcopenshell.util.element
import ifcopenshell.util.placement as U
import numpy

from openbim_app import niveis as N
from openbim_app import paredes as P
from openbim_app import vistas_ifc as V

_CAT = {"estrutura": "LoadBearing", "acabamento": "Finish"}
_CAT_INV = {v: k for k, v in _CAT.items()}


class PisoInvalido(ValueError):
    """Tipo de piso ou camada que o motor recusa."""


Regiao = namedtuple("Regiao", "contorno furos")
GeoPiso = namedtuple("GeoPiso", "nivel regioes deslocamento tipo solo")
Camada = namedtuple("Camada", "material espessura funcao")
TipoPiso = namedtuple("TipoPiso", "guid nome camadas editavel")


def _num(v, o):
    try:
        ok = isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:
        ok = False
    if not ok:
        raise PisoInvalido(f"{o} inválido")
    return float(v)


def _txt(v, o):
    if not isinstance(v, str) or not v.isprintable() or not 1 <= len(v.strip()) <= 255:
        raise PisoInvalido(f"{o} vazio, longo ou inválido")
    return v.strip()


def _validar_camadas(camadas):
    if isinstance(camadas, (str, bytes, bytearray, dict)) or not hasattr(camadas, "__iter__"):
        raise PisoInvalido("camadas inválidas")
    itens = list(camadas)
    if not 1 <= len(itens) <= 10:
        raise PisoInvalido("quantidade de camadas inválida")
    saida = []
    for item in itens:
        if not isinstance(item, (tuple, list)) or len(item) != 3:
            raise PisoInvalido("camada inválida")
        mat = _txt(item[0], "material")
        esp = _num(item[1], "espessura")
        if not 0.001 <= esp <= 2.0:
            raise PisoInvalido("espessura fora da faixa")
        fn = item[2]
        if not isinstance(fn, str) or fn not in _CAT:
            raise PisoInvalido("função de camada inválida")
        saida.append(Camada(mat, esp, fn))
    if not 0.01 <= math.fsum(c.espessura for c in saida) <= 3.0:
        raise PisoInvalido("espessura total fora da faixa")
    return saida


def _novo_tipo(f, nome, camadas):
    k = P._k(f)
    tp = P._rel(f, "IfcSlabType", Name=nome, PredefinedType="NOTDEFINED")
    lys = []
    for c in camadas:
        mat = next((m for m in f.by_type("IfcMaterial") if m.Name == c.material), None) or f.createIfcMaterial(c.material)
        esp_u = round(c.espessura * k, 6)
        if f.schema == "IFC4":
            ly = f.createIfcMaterialLayer(mat, esp_u, None, Name=c.material, Category=_CAT[c.funcao])
        else:
            ly = f.createIfcMaterialLayer(mat, esp_u, None)
        lys.append(ly)
    ls = f.createIfcMaterialLayerSet(lys, nome)
    P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=ls)
    if f.schema != "IFC4":
        fn_str = ";".join(c.funcao for c in camadas)
        prop = f.createIfcPropertySingleValue("Funcoes", None, f.createIfcLabel(fn_str), None)
        ps = P._rel(f, "IfcPropertySet", Name="OBIM_Camadas", HasProperties=[prop])
        tp.HasPropertySets = [ps]
    return tp


def _ler_camadas(arquivo, tp, k):
    rels = [r for r in (tp.HasAssociations or ()) if r.is_a("IfcRelAssociatesMaterial")]
    if len(rels) != 1 or not rels[0].RelatingMaterial or not rels[0].RelatingMaterial.is_a("IfcMaterialLayerSet"):
        raise ValueError
    lys = rels[0].RelatingMaterial.MaterialLayers or ()
    if not lys:
        raise ValueError
    fns = None
    if arquivo.schema != "IFC4":
        pss = [x for x in (tp.HasPropertySets or ()) if x.Name == "OBIM_Camadas"]
        props = [q for x in pss for q in (x.HasProperties or ()) if q.Name == "Funcoes"]
        if len(pss) != 1 or len(props) != 1 or not props[0].NominalValue or not props[0].NominalValue.is_a("IfcLabel"):
            raise ValueError
        fns = props[0].NominalValue.wrappedValue.split(";")
        if len(fns) != len(lys) or any(fn not in _CAT for fn in fns):
            raise ValueError
    camadas = []
    for i, ly in enumerate(lys):
        mat, esp_u = ly.Material, ly.LayerThickness
        if mat is None or not isinstance(mat.Name, str) or not 1 <= len(mat.Name.strip()) <= 255:
            raise ValueError
        if not (isinstance(esp_u, numbers.Real) and not isinstance(esp_u, bool) and math.isfinite(esp_u) and esp_u > 0):
            raise ValueError
        fn = _CAT_INV.get(ly.Category) if arquivo.schema == "IFC4" else fns[i]
        if fn is None:
            raise ValueError
        camadas.append(Camada(mat.Name, float(esp_u) / k, fn))
    return tuple(camadas)


def listar_tipos(arquivo):
    k = P._k(arquivo)
    tipos = []
    for tp in arquivo.by_type("IfcSlabType"):
        nome = tp.Name or ""
        try:
            camadas, editavel = _ler_camadas(arquivo, tp, k), True
        except Exception:
            camadas, editavel = (), False
        tipos.append(TipoPiso(tp.GlobalId, nome, camadas, editavel))
    return sorted(tipos, key=lambda t: t.nome)


def criar_tipo(sessao, historico, nome, camadas):
    nome = _txt(nome, "nome")
    camadas_ok = _validar_camadas(camadas)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        if nome in {(t.Name or "").strip() for t in f.by_type("IfcSlabType")}:
            raise PisoInvalido("nome repetido")
        with historico.transacao(esc, rotulo="Criar tipo de piso"):
            return _novo_tipo(f, nome, camadas_ok).GlobalId


def _checar(ok, msg):
    if not ok:
        raise PisoInvalido(msg)


def _ent(f, guid, cls, o, exato=False):
    try:
        e = f.by_guid(guid) if isinstance(guid, str) else None
    except (RuntimeError, TypeError):
        e = None
    if e is not None:
        if exato:
            ok = e.is_a() == cls if isinstance(cls, str) else e.is_a() in cls
        else:
            ok = e.is_a(cls) if isinstance(cls, str) else any(e.is_a(c) for c in cls)
    else:
        ok = False
    _checar(ok, f"{o} inexistente")
    return e


def _iter(v, o):
    _checar(not isinstance(v, (str, bytes, bytearray, dict)) and hasattr(v, "__iter__"), f"{o} inválido")
    return list(v)


def _dist_seg(p, a, c):
    dx, dy, px, py = c[0] - a[0], c[1] - a[1], p[0] - a[0], p[1] - a[1]
    t = min(1.0, max(0.0, (px * dx + py * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
    return math.hypot(px - t * dx, py - t * dy)


def _norm_anel(pts_raw, horario, lim=1e6):
    pts = _iter(pts_raw, "contorno")
    _checar(3 <= len(pts) <= 1000, "pequeno" if len(pts) < 3 else "muitos vértices")
    limpos = []
    for p in pts:
        _checar(isinstance(p, (tuple, list)) and len(p) == 2, "ponto inválido")
        x, y = _num(p[0], "x"), _num(p[1], "y")
        _checar(abs(x) <= lim and abs(y) <= lim, "coordenada fora do limite")
        if not limpos or math.hypot(x - limpos[-1][0], y - limpos[-1][1]) >= 1e-3:
            limpos.append((x, y))
    while len(limpos) > 1 and math.hypot(limpos[-1][0] - limpos[0][0], limpos[-1][1] - limpos[0][1]) < 1e-3:
        limpos.pop()
    # Colineares um a um: o novo segmento a-c tem de cobrir (<= 1e-6 m) todos os vértices originais entre a e c.
    ids, mudou = list(range(len(limpos))), True
    while mudou and len(ids) >= 4:
        mudou = False
        for i in range(len(ids)):
            if len(ids) < 4:
                break
            ia, ic = ids[i - 1], ids[(i + 1) % len(ids)]
            cob = range(ia + 1, ic) if ia < ic else [*range(ia + 1, len(limpos)), *range(ic)]
            if all(_dist_seg(limpos[q], limpos[ia], limpos[ic]) <= 1e-6 for q in cob):
                ids.pop(i)
                mudou = True
                break
    limpos = [limpos[q] for q in ids]
    n = len(limpos)
    _checar(n >= 3, "pequeno")
    o = limpos[0]  # área assinada a partir da origem local: sem cancelamento em coordenadas grandes
    if (math.fsum((limpos[i][0] - o[0]) * (limpos[(i + 1) % n][1] - o[1]) - (limpos[(i + 1) % n][0] - o[0]) * (limpos[i][1] - o[1])
                  for i in range(n)) > 0) == horario:
        limpos.reverse()
    idx = min(range(n), key=lambda i: (limpos[i][1], limpos[i][0]))
    return tuple(limpos[idx:] + limpos[:idx])


def _validar_geo(geo):
    from shapely.geometry import Polygon
    _checar(isinstance(geo, GeoPiso) and isinstance(geo.nivel, str) and isinstance(geo.solo, bool), "geo inválido")
    disl = _num(geo.deslocamento, "deslocamento")
    _checar(abs(disl) <= 1000, "deslocamento fora do limite")
    regs_raw = _iter(geo.regioes, "regiões")
    _checar(1 <= len(regs_raw) <= 50, "quantidade de regiões inválida")
    regs_norm, polys_reg = [], []
    for r in regs_raw:
        _checar(isinstance(r, (Regiao, tuple, list)) and len(r) == 2, "região inválida")
        ext, furos_raw = _norm_anel(r[0], False), _iter(r[1], "furos")
        p_ext = Polygon(ext)
        _checar(p_ext.is_valid and not p_ext.is_empty, "cruza")
        _checar(p_ext.area >= 0.01, "pequeno")
        _checar(len(furos_raw) <= 100, "muitos furos")
        furos_norm, polys_furo = [], []
        for f_pts in furos_raw:
            fr = _norm_anel(f_pts, True)
            pf = Polygon(fr)
            _checar(pf.is_valid and not pf.is_empty, "cruza")
            _checar(p_ext.covers(pf), "furo_fora")
            _checar(not p_ext.boundary.intersects(pf.boundary), "furo_borda")
            _checar(not any(pf.intersects(o) for o in polys_furo), "furos_juntos")
            furos_norm.append(fr)
            polys_furo.append(pf)
        furos_norm.sort(key=lambda c: (c[0][1], c[0][0]))
        p_reg = Polygon(ext, furos_norm)
        _checar(p_reg.area >= 0.01, "pequeno")
        _checar(not any(p_reg.relate_pattern(o, "T********") for o in polys_reg), "regioes_juntas")
        regs_norm.append(Regiao(ext, tuple(furos_norm)))
        polys_reg.append(p_reg)
    regs_norm.sort(key=lambda rg: (rg.contorno[0][1], rg.contorno[0][0], rg.contorno))
    return geo._replace(regioes=tuple(regs_norm), deslocamento=disl)


def _gravar(f, piso, geo, tp):
    k, n = P._k(f), f.by_guid(geo.nivel)
    ls = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
    e_u = round(math.fsum(c.espessura for c in _ler_camadas(f, tp, k)) * k, 6)
    p0, mn = geo.regioes[0].contorno[0], U.get_local_placement(n.ObjectPlacement)
    inv = numpy.linalg.inv(mn)
    o, x = inv @ (p0[0] * k, p0[1] * k, mn[2, 3] + geo.deslocamento * k, 1.0), inv[:3, :3] @ (1.0, 0.0, 0.0)
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    pl = lambda pts: f.createIfcPolyline([pt((px - p0[0]) * k, (py - p0[1]) * k) for px, py in (*pts, pts[0])])  # noqa: E731
    piso.Name, piso.PredefinedType = tp.Name, ("BASESLAB" if geo.solo else "FLOOR")
    piso.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
        pt(*o[:3]), f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection([float(v) for v in x])))
    sols = [f.createIfcExtrudedAreaSolid(
        f.createIfcArbitraryProfileDefWithVoids("AREA", None, pl(rg.contorno), [pl(fr) for fr in rg.furos])
        if rg.furos else f.createIfcArbitraryClosedProfileDef("AREA", None, pl(rg.contorno)),
        f.createIfcAxis2Placement3D(pt(0, 0, -e_u)), f.createIfcDirection((0.0, 0.0, 1.0)), e_u) for rg in geo.regioes]
    piso.Representation = f.createIfcProductDefinitionShape(None, None, [
        f.createIfcShapeRepresentation(P._contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "SweptSolid", sols)])
    P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[piso],
           RelatingMaterial=f.createIfcMaterialLayerSetUsage(ls, "AXIS3", "POSITIVE", -e_u))


def _regravar(f, piso, geo, tp):
    P._vincular(f, piso, tp)
    mats = [r for r in piso.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    velhos = [e for e in (piso.ObjectPlacement, piso.Representation) if e is not None]
    _gravar(f, piso, geo, tp)
    for r in mats:
        if len(r.RelatedObjects) > 1:
            r.RelatedObjects = [x for x in r.RelatedObjects if x != piso]
        else:
            ifcopenshell.util.element.remove_deep2(f, r)
    for e in velhos:
        ifcopenshell.util.element.remove_deep2(f, e)


def _camadas_tp(f, tp, k):
    try:
        return _ler_camadas(f, tp, k)
    except Exception as e:
        raise PisoInvalido("tipo inválido") from e


def criar(sessao, historico, geo, *, vinculo=None, fabrica=None):
    _checar(vinculo is None, "vínculo só no C5a")
    geo = _validar_geo(geo)
    _checar(fabrica is None or (isinstance(fabrica, (tuple, list)) and len(fabrica) == 2), "fábrica inválida")
    fab = (_txt(fabrica[0], "nome da fábrica"), _validar_camadas(fabrica[1])) if fabrica else None
    _checar(geo.tipo is not None or fab is not None, "sem tipo nem fábrica")
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        n = _ent(f, geo.nivel, "IfcBuildingStorey", "nível")
        _checar(N.nivel_ok(n), "nível inválido")
        if geo.tipo is not None:
            tp = _ent(f, geo.tipo, "IfcSlabType", "tipo")
            camadas = _camadas_tp(f, tp, k)
        else:
            tp = next((t for t in f.by_type("IfcSlabType") if (t.Name or "").strip() == fab[0]), None)
            if tp is not None:
                cs = _camadas_tp(f, tp, k)
                _checar(tp.PredefinedType in (None, "NOTDEFINED") and len(cs) == len(fab[1]) and all(
                    a.material == b.material and a.funcao == b.funcao and abs(a.espessura - b.espessura) <= 1e-6 for a, b in zip(cs, fab[1])
                ), "nome da fábrica já usado por outro tipo")
                camadas = cs
            else:
                camadas = fab[1]
        _checar(round(math.fsum(c.espessura for c in camadas) * k, 6) > 0, "espessura some na unidade do arquivo")
        with historico.transacao(esc, rotulo="Criar piso"):
            tp = tp or _novo_tipo(f, fab[0], fab[1])
            s = f.create_entity("IfcSlab", GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
            P._vincular(f, s, tp)
            if n.ContainsElements:
                n.ContainsElements[0].RelatedElements = (*n.ContainsElements[0].RelatedElements, s)
            else:
                P._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[s], RelatingStructure=n)
            _gravar(f, s, geo, tp)
        return s.GlobalId


def ler(arquivo, guid):
    try:
        return _ler(arquivo, guid)
    except PisoInvalido:
        raise
    except (AttributeError, TypeError, ValueError, IndexError, numpy.linalg.LinAlgError) as e:
        raise PisoInvalido("forma inconsistente") from e


def _ler(arquivo, guid):
    s = _ent(arquivo, guid, ("IfcSlab", "IfcSlabStandardCase"), "piso", exato=True)
    rels = [r for r in (s.ContainedInStructure or ()) if r.is_a("IfcRelContainedInSpatialStructure")]
    _checar(len(rels) == 1 and rels[0].RelatingStructure is not None and rels[0].RelatingStructure.is_a("IfcBuildingStorey")
            and N.nivel_ok(rels[0].RelatingStructure), "sem_nivel")
    n, k = rels[0].RelatingStructure, P._k(arquivo)
    _checar(s.ObjectPlacement is not None, "sem posição")
    ms, zn = U.get_local_placement(s.ObjectPlacement), U.get_local_placement(n.ObjectPlacement)[2, 3] / k
    bodies = [r for r in (s.Representation.Representations if s.Representation else ())
              if r.RepresentationIdentifier == "Body"]
    _checar(len(bodies) == 1 and bodies[0].RepresentationType == "SweptSolid" and bodies[0].Items, "corpo")
    regioes, topos, depths = [], [], []
    for sol in bodies[0].Items:
        _checar(sol.is_a("IfcExtrudedAreaSolid") and sol.SweptArea and sol.SweptArea.OuterCurve, "corpo")
        prof = _num(sol.Depth, "profundidade")
        _checar(prof > 0, "profundidade")
        _checar(sol.ExtrudedDirection is not None, "extrusão inclinada")
        d = numpy.asarray(sol.ExtrudedDirection.DirectionRatios, dtype=float)
        _checar(d.shape == (3,) and numpy.all(numpy.isfinite(d)), "extrusão inclinada")
        nd = float(numpy.linalg.norm(d))
        _checar(nd > 0, "extrusão inclinada")
        m_sol = ms @ (U.get_axis2placement(sol.Position) if sol.Position else numpy.eye(4))
        _checar(abs(float(numpy.linalg.det(m_sol[:3, :3])) - 1.0) <= 1e-6, "extrusão inclinada")
        _checar(numpy.allclose(m_sol[:3, :3] @ (d / nd), (0.0, 0.0, 1.0), atol=1e-9), "extrusão inclinada")
        depths.append(prof / k)
        topos.append((float(m_sol[2, 3]) + prof) / k)
        pr = sol.SweptArea
        m_pr = m_sol @ (U.get_axis2placement(pr.Position) if getattr(pr, "Position", None) else numpy.eye(4))

        def pts(c, h):
            ps = c.Points[:-1] if len(c.Points) > 1 and c.Points[-1].Coordinates == c.Points[0].Coordinates else c.Points
            mp = [m_pr @ (p.Coordinates[0], p.Coordinates[1], 0.0, 1.0) for p in ps]
            return _norm_anel([(float(q[0]) / k, float(q[1]) / k) for q in mp], h, lim=1e6 + 1e-6)
        regioes.append(Regiao(pts(pr.OuterCurve, False), tuple(sorted(
            (pts(c, True) for c in (getattr(pr, "InnerCurves", None) or ())), key=lambda c: (c[0][1], c[0][0])))))
    _checar(all(abs(t - topos[0]) <= 1e-6 for t in topos), "sólidos com topo diferente")
    _checar(all(abs(dp - depths[0]) <= 1e-6 for dp in depths), "sólidos com espessura diferente")
    regioes.sort(key=lambda rg: (rg.contorno[0][1], rg.contorno[0][0], rg.contorno))
    tp = ifcopenshell.util.element.get_type(s)
    return GeoPiso(n.GlobalId, tuple(regioes), topos[0] - zn, tp.GlobalId if tp else None, s.PredefinedType == "BASESLAB")
