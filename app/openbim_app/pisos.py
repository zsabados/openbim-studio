# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pisos e tipos de piso (IfcSlab / IfcSlabType) com camadas de material."""

import math
import numbers
from collections import namedtuple

import ifcopenshell.guid
import ifcopenshell.util.element
import ifcopenshell.util.placement as U
import numpy

from openbim_app import estrutura as E
from openbim_app import niveis as N
from openbim_app import paredes as P
from openbim_app import vistas_ifc as V

_CAT = {"estrutura": "LoadBearing", "acabamento": "Finish"}
_CAT_INV = {v: k for k, v in _CAT.items()}
TOL_M = 5e-4
TOL_ANG = 1e-3

Reconhecimento = P.Reconhecimento


class PisoInvalido(ValueError):
    """Tipo de piso ou camada que o motor recusa."""


class TipoComTravadas(PisoInvalido):
    """Mudança de camadas/espessura deixaria pisos travados incoerentes."""

    def __init__(self, travadas, msg=None):
        super().__init__(msg or f"{len(travadas)} piso(s) travado(s) no tipo")
        self.travadas = tuple(travadas)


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


def _criar_layerset(f, nome, camadas):
    k = P._k(f)
    lys = []
    for c in camadas:
        mat = next((m for m in f.by_type("IfcMaterial") if m.Name == c.material), None) or f.createIfcMaterial(c.material)
        esp_u = round(c.espessura * k, 6)
        if f.schema == "IFC4":
            ly = f.createIfcMaterialLayer(mat, esp_u, None, Name=c.material, Category=_CAT[c.funcao])
        else:
            ly = f.createIfcMaterialLayer(mat, esp_u, None)
        lys.append(ly)
    return f.createIfcMaterialLayerSet(lys, nome)


def _criar_pset_funcoes(f, camadas):
    fn_str = ";".join(c.funcao for c in camadas)
    prop = f.createIfcPropertySingleValue("Funcoes", None, f.createIfcLabel(fn_str), None)
    return P._rel(f, "IfcPropertySet", Name="OBIM_Camadas", HasProperties=[prop])


def _definir_pset_funcoes(f, tp, camadas):
    outros = [x for x in (tp.HasPropertySets or ()) if x.Name != "OBIM_Camadas"]
    tp.HasPropertySets = [*outros, _criar_pset_funcoes(f, camadas)]


def _novo_tipo(f, nome, camadas):
    tp = P._rel(f, "IfcSlabType", Name=nome, PredefinedType="NOTDEFINED")
    ls = _criar_layerset(f, nome, camadas)
    P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=ls)
    if f.schema != "IFC4":
        tp.HasPropertySets = [_criar_pset_funcoes(f, camadas)]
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
        if not E._fpos(esp_u):
            raise ValueError
        fn = _CAT_INV.get(ly.Category) if arquivo.schema == "IFC4" else fns[i]
        if fn is None:
            raise ValueError
        camadas.append(Camada(mat.Name, float(esp_u) / k, fn))
    return tuple(camadas)


def _ler_ls_basico(ls):
    if ls is None or not ls.is_a("IfcMaterialLayerSet") or not ls.MaterialLayers:
        return None
    esps = []
    for ly in ls.MaterialLayers:
        mat, esp_u = ly.Material, ly.LayerThickness
        if mat is None or not isinstance(mat.Name, str) or not 1 <= len(mat.Name.strip()) <= 255:
            return None
        if not E._fpos(esp_u):
            return None
        esps.append(float(esp_u))
    return math.fsum(esps)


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
    o = limpos[0]
    if (math.fsum((limpos[i][0] - o[0]) * (limpos[(i + 1) % n][1] - o[1]) - (limpos[(i + 1) % n][0] - o[0]) * (limpos[i][1] - o[1])
                  for i in range(n)) > 0) == horario:
        limpos.reverse()
    idx = min(range(n), key=lambda i: (limpos[i][1], limpos[i][0]))
    return tuple(limpos[idx:] + limpos[:idx])


def _validar_regioes(regs_raw, lim=1e6):
    from shapely.geometry import Polygon
    regs = _iter(regs_raw, "regiões")
    _checar(1 <= len(regs) <= 50, "quantidade de regiões inválida")
    regs_norm, polys_reg = [], []
    for r in regs:
        _checar(isinstance(r, (Regiao, tuple, list)) and len(r) == 2, "região inválida")
        ext, furos_raw = _norm_anel(r[0], False, lim=lim), _iter(r[1], "furos")
        p_ext = Polygon(ext)
        _checar(p_ext.is_valid and not p_ext.is_empty, "cruza")
        _checar(p_ext.area >= 0.01, "pequeno")
        _checar(len(furos_raw) <= 100, "muitos furos")
        furos_norm, polys_furo = [], []
        for f_pts in furos_raw:
            fr = _norm_anel(f_pts, True, lim=lim)
            pf = Polygon(fr)
            _checar(pf.is_valid and not pf.is_empty, "cruza")
            _checar(p_ext.covers(pf), "furo_fora")
            _checar(not p_ext.boundary.intersects(pf.boundary), "furo_borda")
            _checar(not any(pf.intersects(o) for o in polys_furo), "furos_juntos")
            furos_norm.append(fr)
            polys_furo.append(pf)
        furos_norm.sort(key=lambda c: (c[0][1], c[0][0], c))
        p_reg = Polygon(ext, furos_norm)
        _checar(p_reg.area >= 0.01, "pequeno")
        _checar(not any(p_reg.relate_pattern(o, "T********") for o in polys_reg), "regioes_juntas")
        regs_norm.append(Regiao(ext, tuple(furos_norm)))
        polys_reg.append(p_reg)
    regs_norm.sort(key=lambda rg: (rg.contorno[0][1], rg.contorno[0][0], rg.contorno))
    return tuple(regs_norm)


def _validar_geo(geo, lim=1e6):
    _checar(isinstance(geo, GeoPiso) and isinstance(geo.nivel, str) and isinstance(geo.solo, bool), "geo inválido")
    disl = _num(geo.deslocamento, "deslocamento")
    _checar(abs(disl) <= (1000.0 + 1e-6 if lim > 1e6 else 1000.0), "deslocamento fora do limite")
    regs_norm = _validar_regioes(geo.regioes, lim=lim)
    return geo._replace(regioes=regs_norm, deslocamento=disl)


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


# --- Reconhecimento (R1-R14) e leitura de editáveis/importados ---

def _ang_z(v):
    v = numpy.asarray(v, dtype=float)
    n = float(numpy.linalg.norm(v))
    if n <= 0 or not math.isfinite(n):
        return math.inf
    return math.acos(max(-1.0, min(1.0, float(v[2]) / n)))


def _eixos3d_ok(rp, checar_ort=True):
    if rp is None or not rp.is_a("IfcAxis2Placement3D") or rp.Location is None:
        return False
    if E._coords_ok(rp.Location.Coordinates, 3, exato=True) is None:
        return False
    ax = E._coords_ok(rp.Axis.DirectionRatios, 3, exato=True) if rp.Axis is not None else None
    rd = E._coords_ok(rp.RefDirection.DirectionRatios, 3, exato=True) if rp.RefDirection is not None else None
    if rp.Axis is not None and (ax is None or not (0.0 < float(numpy.linalg.norm(ax)) < math.inf)):
        return False
    if rp.RefDirection is not None and (rd is None or not (0.0 < float(numpy.linalg.norm(rd)) < math.inf)):
        return False
    if checar_ort and ax is not None and rd is not None:
        ua = numpy.asarray(ax, float) / float(numpy.linalg.norm(ax))
        ur = numpy.asarray(rd, float) / float(numpy.linalg.norm(rd))
        if abs(float(numpy.dot(ua, ur))) > TOL_ANG:
            return False
    return True


def _placement_cadeia_ok(pl, checar_ort=True):
    vistos = set()
    while pl is not None:
        if pl.id() in vistos or not pl.is_a("IfcLocalPlacement"):
            return False
        vistos.add(pl.id())
        if not _eixos3d_ok(pl.RelativePlacement, checar_ort=checar_ort):
            return False
        pl = pl.PlacementRelTo
    return True


def _ler_curva_fechada(c, k):
    pts = E._ler_curva_reta(c, 2, exato=True)
    if not pts or len(pts) < 3:
        return None
    if math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > 1e-6 * k:
        return None
    return pts[:-1]


def _ler_perfil(pr, k):
    cls = pr.is_a() if pr is not None else None
    if cls not in ("IfcRectangleProfileDef", "IfcArbitraryClosedProfileDef", "IfcArbitraryProfileDefWithVoids"):
        return None
    if getattr(pr, "ProfileType", None) != "AREA":
        return None
    pos = getattr(pr, "Position", None)
    if pos is not None:
        if not pos.is_a("IfcAxis2Placement2D") or pos.Location is None:
            return None
        if E._coords_ok(pos.Location.Coordinates, 2, exato=True) is None:
            return None
        if pos.RefDirection is not None:
            rd = E._coords_ok(pos.RefDirection.DirectionRatios, 2, exato=True)
            if rd is None or not (0.0 < math.hypot(rd[0], rd[1]) < math.inf):
                return None
    if cls == "IfcRectangleProfileDef":
        if not (E._fpos(pr.XDim) and E._fpos(pr.YDim)):
            return None
        hx, hy = float(pr.XDim) / 2.0, float(pr.YDim) / 2.0
        return [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)], []
    ext = _ler_curva_fechada(pr.OuterCurve, k)
    if ext is None:
        return None
    inners = []
    if cls == "IfcArbitraryProfileDefWithVoids":
        for ic in (pr.InnerCurves or ()):
            pts = _ler_curva_fechada(ic, k)
            if pts is None:
                return None
            inners.append(pts)
    return ext, inners


def _checar_material(s, tp, prof, z_base_rel, k):
    ls_tp = None
    if tp is not None:
        tp_rels = [r for r in (tp.HasAssociations or ()) if r.is_a("IfcRelAssociatesMaterial")]
        if len(tp_rels) > 1:
            return False
        if len(tp_rels) == 1:
            tm = tp_rels[0].RelatingMaterial
            if tm is not None and tm.is_a("IfcMaterialLayerSet"):
                soma = _ler_ls_basico(tm)
                if soma is None or abs(soma - prof) > TOL_M * k:
                    return False
                ls_tp = tm
            elif tm is None or not tm.is_a("IfcMaterial"):
                return False
    s_rels = [r for r in (s.HasAssociations or ()) if r.is_a("IfcRelAssociatesMaterial")]
    if len(s_rels) > 1:
        return False
    if len(s_rels) == 1:
        sm = s_rels[0].RelatingMaterial
        if sm is not None and sm.is_a("IfcMaterialLayerSetUsage"):
            if sm.LayerSetDirection != "AXIS3":
                return False
            soma = _ler_ls_basico(sm.ForLayerSet)
            if soma is None or abs(soma - prof) > TOL_M * k:
                return False
            if ls_tp is not None and sm.ForLayerSet != ls_tp:
                return False
            off = sm.OffsetFromReferenceLine
            if not isinstance(off, numbers.Real) or isinstance(off, bool) or not math.isfinite(off):
                return False
            if sm.DirectionSense == "POSITIVE":
                if abs(float(off) - z_base_rel) > TOL_M * k:
                    return False
            elif sm.DirectionSense == "NEGATIVE":
                if abs(float(off) - (z_base_rel + prof)) > TOL_M * k:
                    return False
            else:
                return False
        elif sm is None or not sm.is_a("IfcMaterial"):
            return False
    return True


def _tem_grade(pl):
    vistos = set()
    while pl is not None:
        if pl.id() in vistos:
            return False
        vistos.add(pl.id())
        if not pl.is_a("IfcLocalPlacement"):
            return True
        pl = pl.PlacementRelTo
    return False


def _analisar(arquivo, guid):
    try:
        # R3
        try:
            s = arquivo.by_guid(guid) if isinstance(guid, str) else None
        except (RuntimeError, TypeError):
            s = None
        if s is None or s.is_a() not in ("IfcSlab", "IfcSlabStandardCase"):
            return "classe", None
        # R4
        if any(r.RelatedObjects for r in (s.IsDecomposedBy or ())):
            return "partes", None
        # R5
        if bool(s.HasOpenings) or bool(getattr(s, "HasProjections", ())):
            return "abertura", None
        # R13
        if s.ObjectPlacement is not None and _tem_grade(s.ObjectPlacement):
            return "grade", None
        # R12
        if s.ObjectPlacement is None:
            return "sem_nivel", None
        rels = [r for r in (s.ContainedInStructure or ()) if r.is_a("IfcRelContainedInSpatialStructure")]
        if len(rels) != 1 or rels[0].RelatingStructure is None or not rels[0].RelatingStructure.is_a("IfcBuildingStorey"):
            return "sem_nivel", None
        n = rels[0].RelatingStructure
        if n.ObjectPlacement is None or not _placement_cadeia_ok(n.ObjectPlacement, checar_ort=False) or not N.nivel_ok(n):
            return "sem_nivel", None
        k = P._k(arquivo)
        # R6
        bodies = [r for r in (s.Representation.Representations if s.Representation else ())
                  if r.RepresentationIdentifier == "Body"]
        if len(bodies) != 1:
            return "corpo", None
        rep = bodies[0]
        if rep.RepresentationType == "MappedRepresentation" or any(
                it is not None and it.is_a("IfcMappedItem") for it in (rep.Items or ())):
            return "mapeado", None
        if rep.RepresentationType != "SweptSolid" or not rep.Items:
            return "corpo", None
        if not _placement_cadeia_ok(s.ObjectPlacement, checar_ort=True):
            return "inclinada", None
        ms, zn = U.get_local_placement(s.ObjectPlacement), U.get_local_placement(n.ObjectPlacement)[2, 3] / k
        if not E._mat_ok(ms):
            return "inclinada", None
        if _ang_z(ms[:3, 2]) > TOL_ANG:
            return "inclinada", None
        regioes_raw, topos, depths, dirs, z_bases_rel = [], [], [], [], []
        for sol in rep.Items:
            if sol is None or sol.is_a() != "IfcExtrudedAreaSolid" or not E._fpos(sol.Depth):
                return "corpo", None
            prof = float(sol.Depth)
            # R8
            if sol.Position is not None and not _eixos3d_ok(sol.Position):
                return "inclinada", None
            if sol.ExtrudedDirection is None:
                return "inclinada", None
            d = E._coords_ok(sol.ExtrudedDirection.DirectionRatios, 3, exato=True)
            if d is None:
                return "inclinada", None
            dv = numpy.asarray(d, dtype=float)
            nd = float(numpy.linalg.norm(dv))
            if nd <= 0 or not math.isfinite(nd):
                return "inclinada", None
            du = dv / nd
            m_sol_rel = U.get_axis2placement(sol.Position) if sol.Position else numpy.eye(4)
            m_sol = ms @ m_sol_rel
            if not E._mat_ok(m_sol):
                return "inclinada", None
            d_mundo = m_sol[:3, :3] @ du
            if _ang_z(m_sol[:3, 2]) > TOL_ANG or _ang_z(du) > TOL_ANG or _ang_z(d_mundo) > TOL_ANG or d_mundo[2] <= 0:
                return "inclinada", None
            depths.append(prof)
            topos.append((float(m_sol[2, 3]) + prof) / k)
            dirs.append(d_mundo / float(numpy.linalg.norm(d_mundo)))
            z_bases_rel.append(float(m_sol_rel[2, 3]))
            # R7
            pr = sol.SweptArea
            lido_pr = _ler_perfil(pr, k)
            if lido_pr is None:
                return "perfil", None
            ext_loc, inners_loc = lido_pr
            m_pr = m_sol @ (U.get_axis2placement(pr.Position) if getattr(pr, "Position", None) else numpy.eye(4))
            if not E._mat_ok(m_pr):
                return "perfil", None

            def _mundo(pts_loc):
                return [(float((m_pr @ (px, py, 0.0, 1.0))[0]) / k,
                         float((m_pr @ (px, py, 0.0, 1.0))[1]) / k) for px, py in pts_loc]

            regioes_raw.append(Regiao(_mundo(ext_loc), tuple(_mundo(ic) for ic in inners_loc)))
        # R9
        if any(abs(dp - depths[0]) > TOL_M * k for dp in depths):
            return "corpo", None
        if any(abs(t - topos[0]) > TOL_M for t in topos):
            return "corpo", None
        if any(math.acos(max(-1.0, min(1.0, float(numpy.dot(dm, dirs[0]))))) > TOL_ANG for dm in dirs):
            return "corpo", None
        # R10/R11
        tp = ifcopenshell.util.element.get_type(s)
        if not _checar_material(s, tp, depths[0], z_bases_rel[0], k):
            return "material", None
        # R14
        esp = depths[0] / k
        disl = topos[0] - zn
        if not (0.01 - TOL_M <= esp <= 3.0 + TOL_M) or round(depths[0], 6) <= 0 or abs(disl) > 1000.0 + 1e-6:
            return "dimensao", None
        try:
            geo = _validar_geo(GeoPiso(n.GlobalId, tuple(regioes_raw), disl, tp.GlobalId if tp else None,
                                       s.PredefinedType == "BASESLAB"), lim=1e6 + 1e-6)
        except PisoInvalido:
            return "contorno", None
        return None, geo
    except (AttributeError, TypeError, ValueError, IndexError, OverflowError, ZeroDivisionError,
            RuntimeError, KeyError, numpy.linalg.LinAlgError):
        return "corpo", None


def reconhecer_editavel(arquivo, guid):
    """Classifica o piso sem alterar o arquivo e sem levantar exceção."""
    mot, _ = _analisar(arquivo, guid)
    return Reconhecimento("editavel", None) if mot is None else Reconhecimento("travada", mot)


def ler(arquivo, guid):
    mot, g = _analisar(arquivo, guid)
    if mot is not None:
        raise PisoInvalido(f"piso travado: {mot}")
    return g


# --- Edição de piso e de tipo (C4) ---

def _regs_iguais(a, b, tol=1e-6):
    if len(a) != len(b):
        return False
    for ra, rb in zip(a, b):
        if len(ra.contorno) != len(rb.contorno) or len(ra.furos) != len(rb.furos):
            return False
        if any(math.hypot(p[0] - q[0], p[1] - q[1]) > tol for p, q in zip(ra.contorno, rb.contorno)):
            return False
        for fa, fb in zip(ra.furos, rb.furos):
            if len(fa) != len(fb) or any(math.hypot(p[0] - q[0], p[1] - q[1]) > tol for p, q in zip(fa, fb)):
                return False
    return True


def _nome_copia(antigo, usados):
    suf = " (camadas antigas)"
    base = antigo[:255 - len(suf)] + suf
    if base not in usados:
        return base
    i = 2
    while True:
        cauda = f"{suf} {i}"
        cand = antigo[:255 - len(cauda)] + cauda
        if cand not in usados:
            return cand
        i += 1


def _repontar_usages(f, objs, ls_antigo, nls, grupo_dono):
    for obj in objs:
        for x in [x for x in (obj.HasAssociations or ()) if x.is_a("IfcRelAssociatesMaterial")]:
            u = x.RelatingMaterial
            if u is None or not u.is_a("IfcMaterialLayerSetUsage") or u.ForLayerSet != ls_antigo:
                continue
            if all(o in grupo_dono for y in f.get_inverse(u) if y.is_a("IfcRelAssociatesMaterial") for o in y.RelatedObjects):
                u.ForLayerSet = nls
                continue
            nu = ifcopenshell.util.element.copy(f, u)
            nu.ForLayerSet = nls
            if len(x.RelatedObjects) > 1:
                x.RelatedObjects = [o for o in x.RelatedObjects if o != obj]
                P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[obj], RelatingMaterial=nu)
            else:
                x.RelatingMaterial = nu


def _remover_se_orfao(f, ent):
    if ent is None:
        return
    try:
        if len(f.get_inverse(ent)) == 0:
            ifcopenshell.util.element.remove_deep2(f, ent)
    except Exception:
        pass


def mudar(sessao, historico, guid, *, tipo=None, deslocamento=None, solo=None, furos=None, regioes=None):
    _checar(isinstance(guid, str), "piso inválido")
    _checar(not (furos is not None and regioes is not None), "use furos ou regioes, nunca ambos")
    if tipo is not None:
        _checar(isinstance(tipo, str), "tipo inválido")
    if deslocamento is not None:
        desl_in = _num(deslocamento, "deslocamento")
        _checar(abs(desl_in) <= 1000.0, "deslocamento fora do limite")
    else:
        desl_in = None
    if solo is not None:
        _checar(isinstance(solo, bool), "solo inválido")
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        s = _ent(f, guid, ("IfcSlab", "IfcSlabStandardCase"), "piso", exato=True)
        g = ler(f, guid)
        novo_disl = g.deslocamento if desl_in is None else desl_in
        novo_solo = g.solo if solo is None else solo
        if furos is not None:
            fs_raw = _iter(furos, "furos")
            _checar(len(fs_raw) == len(g.regioes), "quantidade de listas de furos diferente das regiões")
            for f_list in fs_raw:
                for f_pts in _iter(f_list, "furos"):
                    _norm_anel(f_pts, True, lim=1e6)
            regs_in = [Regiao(rg.contorno, f_list) for rg, f_list in zip(g.regioes, fs_raw)]
            novas_regs = _validar_regioes(regs_in, lim=1e6 + 1e-6)
        elif regioes is not None:
            novas_regs = _validar_regioes(regioes, lim=1e6)
        else:
            novas_regs = g.regioes
        novo_tp_gid = g.tipo if tipo is None else tipo
        mud_tipo = novo_tp_gid != g.tipo
        mud_disl = abs(novo_disl - g.deslocamento) > 1e-6
        mud_solo = novo_solo != g.solo
        mud_regs = not _regs_iguais(novas_regs, g.regioes)
        if not (mud_tipo or mud_disl or mud_solo or mud_regs):
            return None
        _checar(novo_tp_gid is not None, "piso sem tipo")
        tp = _ent(f, novo_tp_gid, "IfcSlabType", "tipo")
        cs = _camadas_tp(f, tp, k)
        _checar(round(math.fsum(c.espessura for c in cs) * k, 6) > 0, "espessura some na unidade do arquivo")
        novo_geo = GeoPiso(g.nivel, novas_regs, novo_disl, tp.GlobalId, novo_solo)
        with historico.transacao(esc, rotulo="Editar piso") as t:
            _regravar(f, s, novo_geo, tp)
        return t.resumo


def editar_tipo(sessao, historico, tipo, *, nome=None, camadas=None, continuar_travadas=False):
    _checar(isinstance(tipo, str), "tipo inválido")
    _checar(isinstance(continuar_travadas, bool), "continuar_travadas inválido")
    nome_in = _txt(nome, "nome") if nome is not None else None
    c_in = _validar_camadas(camadas) if camadas is not None else None
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        tp = _ent(f, tipo, "IfcSlabType", "tipo")
        c0 = _camadas_tp(f, tp, k)
        antigo = (tp.Name or "").strip()
        nome1 = antigo if nome_in is None else nome_in
        c1 = list(c0) if c_in is None else c_in
        mud_nome = nome1 != antigo
        if mud_nome and nome1 in {(t.Name or "").strip() for t in f.by_type("IfcSlabType") if t != tp}:
            raise PisoInvalido("nome repetido")
        mud_esp = (len(c1) != len(c0)) or any(abs(a.espessura - b.espessura) > 1e-6 for a, b in zip(c0, c1))
        mud_mat_fn = (not mud_esp) and any(a.material != b.material or a.funcao != b.funcao for a, b in zip(c0, c1))
        if not (mud_nome or mud_esp or mud_mat_fn):
            return None
        if mud_esp:
            _checar(round(math.fsum(c.espessura for c in c1) * k, 6) > 0, "espessura some na unidade do arquivo")
        rels = [r for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp]
        dono = {o for r in rels for o in (r.RelatedObjects or ())}
        eds, trav, geos = [], [], []
        if mud_esp:
            for o in dono:
                mot, g = _analisar(f, o.GlobalId)
                if mot is None:
                    eds.append(o)
                    geos.append(g)
                else:
                    n_rels = [r for r in (getattr(o, "ContainedInStructure", ()) or ()) if r.is_a("IfcRelContainedInSpatialStructure")]
                    niv = n_rels[0].RelatingStructure.GlobalId if (
                        len(n_rels) == 1 and n_rels[0].RelatingStructure and n_rels[0].RelatingStructure.is_a("IfcBuildingStorey")
                    ) else None
                    trav.append((o.GlobalId, o.Name or "", niv, mot))
            if trav and not continuar_travadas:
                raise TipoComTravadas(sorted(trav, key=lambda x: (x[0], x[1], x[2] or "", x[3])))
        [a] = [r for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        ls = a.RelatingMaterial
        dividido = (
            len(a.RelatedObjects) > 1
            or any(r != a for r in f.get_inverse(ls) if r.is_a("IfcRelAssociatesMaterial"))
            or any(o not in dono for u in f.get_inverse(ls) if u.is_a("IfcMaterialLayerSetUsage")
                   for r in f.get_inverse(u) if r.is_a("IfcRelAssociatesMaterial") for o in r.RelatedObjects)
            or any(x != ls for ly in ls.MaterialLayers for x in f.get_inverse(ly))
        )
        with historico.transacao(esc, rotulo="Editar tipo de piso") as t:
            if mud_esp:
                psets_antigos = [x for x in (tp.HasPropertySets or ()) if x.Name == "OBIM_Camadas"] if f.schema != "IFC4" else []
                if trav:
                    trav_objs = [o for o in dono if o not in eds]
                    usados = {(t0.Name or "").strip() for t0 in f.by_type("IfcSlabType")} | {nome1}
                    cp = P._rel(f, "IfcSlabType", Name=_nome_copia(antigo, usados), PredefinedType="NOTDEFINED")
                    if dividido:
                        ls_cp = _criar_layerset(f, cp.Name, c0)
                        P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[cp], RelatingMaterial=ls_cp)
                        _repontar_usages(f, trav_objs, ls, ls_cp, set(trav_objs))
                        if f.schema != "IFC4":
                            cp.HasPropertySets = [_criar_pset_funcoes(f, c0)]
                    else:
                        P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[cp], RelatingMaterial=ls)
                        if f.schema != "IFC4":
                            cp.HasPropertySets = list(psets_antigos)
                    for o in trav_objs:
                        P._vincular(f, o, cp)
                nls = _criar_layerset(f, nome1, c1)
                P._proprio(f, tp, a, nls)
                if f.schema != "IFC4":
                    _definir_pset_funcoes(f, tp, c1)
                tp.Name = nome1
                for o, g in zip(eds, geos):
                    _regravar(f, o, g, tp)
                if not trav and not dividido:
                    _remover_se_orfao(f, ls)
                if f.schema != "IFC4" and not (trav and not dividido):
                    for ps in psets_antigos:
                        _remover_se_orfao(f, ps)
            elif mud_mat_fn:
                if dividido:
                    nls = _criar_layerset(f, nome1, c1)
                    P._proprio(f, tp, a, nls)
                    _repontar_usages(f, dono, ls, nls, dono)
                else:
                    for ly, c in zip(ls.MaterialLayers, c1):
                        mat = next((m for m in f.by_type("IfcMaterial") if m.Name == c.material), None) or f.createIfcMaterial(c.material)
                        ly.Material = mat
                        if f.schema == "IFC4":
                            ly.Name, ly.Category = c.material, _CAT[c.funcao]
                    ls.LayerSetName = nome1
                if f.schema != "IFC4":
                    psets_antigos = [x for x in (tp.HasPropertySets or ()) if x.Name == "OBIM_Camadas"]
                    _definir_pset_funcoes(f, tp, c1)
                    for ps in psets_antigos:
                        _remover_se_orfao(f, ps)
                tp.Name = nome1
            else:
                tp.Name = nome1
                if not dividido:
                    ls.LayerSetName = nome1
        return t.resumo
