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
from openbim_app import regiao_piso as RP
from openbim_app import vistas_ifc as V
from openbim_app.estado_projeto import EstadoProjetoInvalido
from openbim_app.estado_projeto import codificar_guid_id as _cod
from openbim_app.estado_projeto import decodificar_guid_id as _decod

_CAT = {"estrutura": "LoadBearing", "acabamento": "Finish"}
_CAT_INV = {v: k for k, v in _CAT.items()}
TOL_M = 5e-4
TOL_ANG = 1e-3

Reconhecimento = P.Reconhecimento

# piso (IfcSlab, ancorado no topo) e forro (IfcCovering CEILING, ancorado na base) dividem o motor; `so_predef` filtra peça e tipo
Familia = namedtuple("Familia", "nome classes classe_tipo predef_tipo so_predef colecao base")
PISO = Familia("piso", ("IfcSlab", "IfcSlabStandardCase"), "IfcSlabType", "NOTDEFINED", None, "pisos", False)
FORRO = Familia("forro", ("IfcCovering",), "IfcCoveringType", "CEILING", "CEILING", "forros", True)


class PisoInvalido(ValueError):
    """Tipo de piso ou camada que o motor recusa."""


class TipoComTravadas(PisoInvalido):
    """Mudança de camadas/espessura deixaria pisos travados incoerentes."""

    def __init__(self, travadas, msg=None):
        super().__init__(msg or f"{len(travadas)} peça(s) travada(s) no tipo")
        self.travadas = tuple(travadas)


Regiao = namedtuple("Regiao", "contorno furos")
GeoPiso = namedtuple("GeoPiso", "nivel regioes deslocamento tipo solo")
Camada = namedtuple("Camada", "material espessura funcao")
TipoPiso = namedtuple("TipoPiso", "guid nome camadas editavel")
Vinculo = namedtuple("Vinculo", "borda paredes sementes solto", defaults=(False,))


def _eh(e, fam):
    if e is None or e.is_a() not in fam.classes:
        return False
    if fam.so_predef is None:
        return True
    pt = e.PredefinedType
    if pt in (None, "NOTDEFINED"):  # IFC importado: o predefinido pode estar so no tipo
        pt = ifcopenshell.util.element.get_predefined_type(e)
    return pt == fam.so_predef


def _tipos(f, fam):
    return [t for t in f.by_type(fam.classe_tipo) if fam.so_predef is None or t.PredefinedType == fam.so_predef]


def _ent_tipo(f, guid, fam):
    tp = _ent(f, guid, fam.classe_tipo, "tipo")
    _checar(fam.so_predef is None or tp.PredefinedType == fam.so_predef, "tipo inexistente")
    return tp


def _familia_de(e):
    return FORRO if e.is_a() in FORRO.classes else PISO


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


def _novo_tipo(f, nome, camadas, fam=PISO):
    tp = P._rel(f, fam.classe_tipo, Name=nome, PredefinedType=fam.predef_tipo)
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


def listar_tipos(arquivo, fam=PISO):
    k = P._k(arquivo)
    tipos = []
    for tp in _tipos(arquivo, fam):
        nome = tp.Name or ""
        try:
            camadas, editavel = _ler_camadas(arquivo, tp, k), True
        except Exception:
            camadas, editavel = (), False
        tipos.append(TipoPiso(tp.GlobalId, nome, camadas, editavel))
    return sorted(tipos, key=lambda t: t.nome)


def criar_tipo(sessao, historico, nome, camadas, fam=PISO):
    nome = _txt(nome, "nome")
    camadas_ok = _validar_camadas(camadas)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        if nome in {(t.Name or "").strip() for t in _tipos(f, fam)}:
            raise PisoInvalido("nome repetido")
        with historico.transacao(esc, rotulo=f"Criar tipo de {fam.nome}"):
            return _novo_tipo(f, nome, camadas_ok, fam).GlobalId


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


def _gravar(f, piso, geo, tp, fam=PISO):
    k, n = P._k(f), f.by_guid(geo.nivel)
    ls = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
    e_u = round(math.fsum(c.espessura for c in _ler_camadas(f, tp, k)) * k, 6)
    p0, mn = geo.regioes[0].contorno[0], U.get_local_placement(n.ObjectPlacement)
    inv = numpy.linalg.inv(mn)
    o, x = inv @ (p0[0] * k, p0[1] * k, mn[2, 3] + geo.deslocamento * k, 1.0), inv[:3, :3] @ (1.0, 0.0, 0.0)
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    pl = lambda pts: f.createIfcPolyline([pt((px - p0[0]) * k, (py - p0[1]) * k) for px, py in (*pts, pts[0])])  # noqa: E731
    piso.Name, piso.PredefinedType = tp.Name, fam.so_predef or ("BASESLAB" if geo.solo else "FLOOR")
    z0 = 0.0 if fam.base else -e_u  # base do sólido em relação à âncora
    piso.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
        pt(*o[:3]), f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection([float(v) for v in x])))
    sols = [f.createIfcExtrudedAreaSolid(
        f.createIfcArbitraryProfileDefWithVoids("AREA", None, pl(rg.contorno), [pl(fr) for fr in rg.furos])
        if rg.furos else f.createIfcArbitraryClosedProfileDef("AREA", None, pl(rg.contorno)),
        f.createIfcAxis2Placement3D(pt(0, 0, z0)), f.createIfcDirection((0.0, 0.0, 1.0)), e_u) for rg in geo.regioes]
    piso.Representation = f.createIfcProductDefinitionShape(None, None, [
        f.createIfcShapeRepresentation(P._contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "SweptSolid", sols)])
    P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[piso],
           RelatingMaterial=f.createIfcMaterialLayerSetUsage(ls, "AXIS3", "POSITIVE", z0))


def _regravar(f, piso, geo, tp, fam=PISO, nome_tipo=None):  # nome_tipo: o de antes, se o tipo foi renomeado
    nome = piso.Name
    if nome_tipo is None:
        nome_tipo = getattr(ifcopenshell.util.element.get_type(piso), "Name", None)
    P._vincular(f, piso, tp)
    mats = [r for r in piso.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    pl = piso.ObjectPlacement
    velhos = [e for e in (pl, piso.Representation) if e is not None]
    _gravar(f, piso, geo, tp, fam)
    if nome != nome_tipo:  # nome dado pelo usuário fica
        piso.Name = nome
    P._religar_filhos(f, pl, piso.ObjectPlacement)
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


def _validar_vinculo(f, vinculo, regioes):
    if vinculo is None:
        return None
    _checar(isinstance(vinculo, Vinculo) and vinculo.borda in ("face_interna", "eixo"), "vínculo inválido")
    _checar(vinculo.solto is False, "vínculo não pode nascer solto")
    paredes_raw = _iter(vinculo.paredes, "paredes do vínculo")
    _checar(bool(paredes_raw) and all(isinstance(w, str) for w in paredes_raw), "paredes do vínculo inválidas")
    paredes_ok = list(dict.fromkeys(paredes_raw))
    for wg in paredes_ok:
        _ent(f, wg, "IfcWall", "parede")
        try:
            _cod(wg)
        except EstadoProjetoInvalido as e:
            raise PisoInvalido("GlobalId de parede fora do padrão") from e
    if vinculo.sementes:
        sems_raw = _iter(vinculo.sementes, "sementes")
        _checar(len(sems_raw) == len(regioes), "quantidade de sementes diferente das regiões")
        sementes = []
        for p in sems_raw:
            _checar(isinstance(p, (tuple, list)) and len(p) == 2, "semente inválida")
            sx, sy = _num(p[0], "semente x"), _num(p[1], "semente y")
            _checar(abs(sx) <= 1e6 and abs(sy) <= 1e6, "semente fora do limite")
            sementes.append([sx, sy])
    else:
        sementes = _sementes_de(regioes)
    return {"versao": 1, "borda": vinculo.borda, "paredes": paredes_ok, "sementes": sementes, "solto": False}


def _sementes_de(regioes):
    from shapely.geometry import Polygon
    out = []
    for rg in regioes:
        rp = Polygon(rg.contorno, rg.furos).representative_point()
        out.append([float(rp.x), float(rp.y)])
    return out


def criar(sessao, historico, geo, *, vinculo=None, fabrica=None, fam=PISO):
    geo = _validar_geo(geo)
    _checar(fabrica is None or (isinstance(fabrica, (tuple, list)) and len(fabrica) == 2), "fábrica inválida")
    fab = (_txt(fabrica[0], "nome da fábrica"), _validar_camadas(fabrica[1])) if fabrica else None
    _checar(geo.tipo is not None or fab is not None, "sem tipo nem fábrica")
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        n = _ent(f, geo.nivel, "IfcBuildingStorey", "nível")
        _checar(N.nivel_ok(n), "nível inválido")
        reg_v = _validar_vinculo(f, vinculo, geo.regioes)
        if geo.tipo is not None:
            tp = _ent_tipo(f, geo.tipo, fam)
            camadas = _camadas_tp(f, tp, k)
        else:
            tp = next((t for t in _tipos(f, fam) if (t.Name or "").strip() == fab[0]), None)
            if tp is not None:
                cs = _camadas_tp(f, tp, k)
                _checar(tp.PredefinedType in (None, fam.predef_tipo) and len(cs) == len(fab[1]) and all(
                    a.material == b.material and a.funcao == b.funcao and abs(a.espessura - b.espessura) <= 1e-6 for a, b in zip(cs, fab[1])
                ), "nome da fábrica já usado por outro tipo")
                camadas = cs
            else:
                camadas = fab[1]
        _checar(round(math.fsum(c.espessura for c in camadas) * k, 6) > 0, "espessura some na unidade do arquivo")
        with historico.transacao(esc, rotulo=f"Criar {fam.nome}") as t:
            tp = tp or _novo_tipo(f, fab[0], fab[1], fam)
            s = f.create_entity(fam.classes[0], GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
            P._vincular(f, s, tp)
            if n.ContainsElements:
                n.ContainsElements[0].RelatedElements = (*n.ContainsElements[0].RelatedElements, s)
            else:
                P._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[s], RelatingStructure=n)
            _gravar(f, s, geo, tp, fam)
            if reg_v is not None:
                t.lado.criar(fam.colecao, _cod(s.GlobalId), reg_v)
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


def _analisar(arquivo, guid, fam=PISO):
    try:
        # R3
        try:
            s = arquivo.by_guid(guid) if isinstance(guid, str) else None
        except (RuntimeError, TypeError):
            s = None
        if not _eh(s, fam):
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
        disl = topos[0] - zn - (esp if fam.base else 0.0)
        if not (0.01 - TOL_M <= esp <= 3.0 + TOL_M) or round(depths[0], 6) <= 0 or abs(disl) > 1000.0 + 1e-6 or (fam.base and disl <= 0):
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


def reconhecer_editavel(arquivo, guid, fam=PISO):
    """Classifica o piso sem alterar o arquivo e sem levantar exceção."""
    mot, _ = _analisar(arquivo, guid, fam)
    return Reconhecimento("editavel", None) if mot is None else Reconhecimento("travada", mot)


def ler(arquivo, guid, fam=PISO):
    mot, g = _analisar(arquivo, guid, fam)
    if mot is not None:
        raise PisoInvalido(f"{fam.nome} travado: {mot}")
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


def mudar(sessao, historico, guid, *, tipo=None, deslocamento=None, solo=None, furos=None, regioes=None, fam=PISO):
    _checar(isinstance(guid, str), f"{fam.nome} inválido")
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
        s = _ent(f, guid, fam.classes, fam.nome, exato=True)
        g = ler(f, guid, fam)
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
        _checar(novo_tp_gid is not None, f"{fam.nome} sem tipo")
        tp = _ent_tipo(f, novo_tp_gid, fam)
        cs = _camadas_tp(f, tp, k)
        _checar(round(math.fsum(c.espessura for c in cs) * k, 6) > 0, "espessura some na unidade do arquivo")
        novo_geo = GeoPiso(g.nivel, novas_regs, novo_disl, tp.GlobalId, novo_solo)
        with historico.transacao(esc, rotulo=f"Editar {fam.nome}") as t:
            _regravar(f, s, novo_geo, tp, fam)
            if regioes is not None and mud_regs:
                limpar_vinculos(t.lado, [guid])
        return t.resumo


def editar_tipo(sessao, historico, tipo, *, nome=None, camadas=None, continuar_travadas=False, fam=PISO):
    _checar(isinstance(tipo, str), "tipo inválido")
    _checar(isinstance(continuar_travadas, bool), "continuar_travadas inválido")
    nome_in = _txt(nome, "nome") if nome is not None else None
    c_in = _validar_camadas(camadas) if camadas is not None else None
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        tp = _ent_tipo(f, tipo, fam)
        c0 = _camadas_tp(f, tp, k)
        antigo = (tp.Name or "").strip()
        nome1 = antigo if nome_in is None else nome_in
        c1 = list(c0) if c_in is None else c_in
        mud_nome = nome1 != antigo
        if mud_nome and nome1 in {(t.Name or "").strip() for t in _tipos(f, fam) if t != tp}:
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
                mot, g = _analisar(f, o.GlobalId, fam)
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
        ls_id = ls.id()
        dividido = (
            len(a.RelatedObjects) > 1
            or any(r != a for r in f.get_inverse(ls) if r.is_a("IfcRelAssociatesMaterial"))
            or any(o not in dono for u in f.get_inverse(ls) if u.is_a("IfcMaterialLayerSetUsage")
                   for r in f.get_inverse(u) if r.is_a("IfcRelAssociatesMaterial") for o in r.RelatedObjects)
            or any(x != ls for ly in ls.MaterialLayers for x in f.get_inverse(ly))
        )
        velho = tp.Name
        with historico.transacao(esc, rotulo=f"Editar tipo de {fam.nome}") as t:
            if mud_esp:
                psets_antigos = [x for x in (tp.HasPropertySets or ()) if x.Name == "OBIM_Camadas"] if f.schema != "IFC4" else []
                if trav:
                    trav_objs = [o for o in dono if o not in eds]
                    usados = {(t0.Name or "").strip() for t0 in _tipos(f, fam)} | {nome1}
                    cp = P._rel(f, fam.classe_tipo, Name=_nome_copia(antigo, usados), PredefinedType=fam.predef_tipo)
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
                nome0, tp.Name = tp.Name, nome1
                for o, g in zip(eds, geos):
                    _regravar(f, o, g, tp, fam, nome0)
                if not trav and not dividido:
                    try:  # _regravar já apaga o set antigo com o último usage; apagar de novo quebra o desfazer
                        _remover_se_orfao(f, f.by_id(ls_id))
                    except RuntimeError:
                        pass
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
            P.seguir_nome_do_tipo(f, tp, velho)
        return t.resumo


# --- Cômodo, vínculo .obim, seguir paredes, mover, juntar e dividir (M2) ---

def _reg_ok(r):
    if not isinstance(r, dict):
        return False
    if type(r.get("versao")) is not int or r["versao"] != 1:
        return False
    if r.get("borda") not in ("face_interna", "eixo"):
        return False
    if type(r.get("solto")) is not bool:
        return False
    ps = r.get("paredes")
    if not isinstance(ps, list) or not ps or any(not isinstance(x, str) or not x for x in ps):
        return False
    sems = r.get("sementes")
    if not isinstance(sems, list) or not sems:
        return False
    for p in sems:
        if not isinstance(p, list) or len(p) != 2:
            return False
        for c in p:
            if not isinstance(c, numbers.Real) or isinstance(c, bool):
                return False
            try:
                fc = float(c)
            except OverflowError:
                return False
            if not math.isfinite(fc) or abs(fc) > 1e6:
                return False
    return True


def _lado_de(obj):
    return obj if hasattr(obj, "obter") else getattr(obj, "_lat", obj)


def registros(lado, colecao="pisos"):
    """Lista (id_codificado, guid, registro) da coleção; id lixo é ignorado e mantido."""
    lado = _lado_de(lado)
    out = []
    for i in lado.ids(colecao):
        try:
            out.append((i, _decod(i), lado.obter(colecao, i)))
        except EstadoProjetoInvalido:
            pass
    return out


def limpar_vinculos(lado, guids_apagados):
    """Vale para piso, forro e rodapé."""
    lado = _lado_de(lado)
    for g in guids_apagados:
        if not isinstance(g, str):
            continue
        try:
            i = _cod(g)
        except EstadoProjetoInvalido:
            continue
        for col in (PISO.colecao, FORRO.colecao, "rodapes"):
            if lado.obter(col, i) is not None:
                lado.apagar(col, i)


def ler_vinculo(lado_ou_lateral, guid):
    """Vale para piso e forro (o GlobalId está numa coleção só)."""
    if not isinstance(guid, str):
        return None
    lado = _lado_de(lado_ou_lateral)
    try:
        i = _cod(guid)
    except EstadoProjetoInvalido:
        return None
    r = lado.obter(PISO.colecao, i)
    if r is None:
        r = lado.obter(FORRO.colecao, i)
    if r is None:
        return None
    if not _reg_ok(r):
        return Vinculo(None, (), (), True)
    return Vinculo(r["borda"], tuple(r["paredes"]), tuple((float(x), float(y)) for x, y in r["sementes"]), r["solto"])


def solto(lado_ou_lateral, guid):
    v = ler_vinculo(lado_ou_lateral, guid)
    return bool(v is not None and v.solto)


def _pegadas_nivel(arquivo, nivel_gid):
    out = {}
    for w in arquivo.by_type("IfcWall"):
        rels = [r for r in (w.ContainedInStructure or ()) if r.is_a("IfcRelContainedInSpatialStructure")]
        if len(rels) == 1 and rels[0].RelatingStructure and rels[0].RelatingStructure.GlobalId == nivel_gid:
            pg = P.pegada(arquivo, w.GlobalId)
            if pg is not None:
                out[w.GlobalId] = pg
    return out


def regiao_por_paredes(arquivo, nivel, ponto, borda="face_interna", fam=PISO):
    """Só leitura: detecta cômodo no nível (ou imediatamente abaixo se aberto e níveis ok)."""
    _checar(borda in ("face_interna", "eixo"), "borda inválida")
    _checar(isinstance(ponto, (tuple, list)) and len(ponto) == 2, "ponto inválido")
    px, py = _num(ponto[0], "x"), _num(ponto[1], "y")
    _checar(abs(px) <= 1e6 and abs(py) <= 1e6, "ponto fora do limite")
    n = _ent(arquivo, nivel, "IfcBuildingStorey", "nível")
    _checar(N.nivel_ok(n), "nível inválido")
    candidatos = [n.GlobalId]
    if fam is PISO and N.niveis_ok(arquivo):
        cota_n = U.get_local_placement(n.ObjectPlacement)[2, 3]
        abaixo = [
            (U.get_local_placement(s.ObjectPlacement)[2, 3], s.GlobalId)
            for s in arquivo.by_type("IfcBuildingStorey")
            if N.nivel_ok(s) and U.get_local_placement(s.ObjectPlacement)[2, 3] < cota_n - 1e-6
        ]
        if abaixo:
            candidatos.append(max(abaixo)[1])
    for ng in candidatos:
        try:
            cont, ligadas = RP.regiao_por_ponto(_pegadas_nivel(arquivo, ng), (px, py), borda)
            regs_norm = _validar_regioes((Regiao(cont, ()),))
            return regs_norm[0], ligadas
        except ValueError as e:
            if str(e) == "borda inválida":
                raise PisoInvalido("borda inválida") from e
            continue
    raise PisoInvalido("aberto")


def _regioes_de_poly(poly):
    ext = [(float(x), float(y)) for x, y in list(poly.exterior.coords)[:-1]]
    furos = [[(float(x), float(y)) for x, y in list(ir.coords)[:-1]] for ir in poly.interiors]
    return Regiao(ext, furos)


def trocar_nivel(f, e, n):
    """Muda a contenção de `e` para o nível `n`, sem deixar relação vazia. Não mexe na posição."""
    for r in list(e.ContainedInStructure):
        if r.RelatingStructure == n:
            return
        resto = [x for x in r.RelatedElements if x != e]
        if resto:
            r.RelatedElements = resto
        else:
            dono = r.OwnerHistory
            f.remove(r)
            if dono:
                ifcopenshell.util.element.remove_deep2(f, dono)
    if n.ContainsElements:
        r = n.ContainsElements[0]
        r.RelatedElements = (*r.RelatedElements, e)
    else:
        P._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[e], RelatingStructure=n)


def seguir_paredes(f, lado, mexidas=None, *, ignorar=()):
    """Recalcula pisos, forros e rodapés depois de mexer em paredes. Devolve guids que viraram soltos."""
    from openbim_app import rodapes
    rodapes.seguir(f, lado)  # sem filtro: parede ou janela que muda corta rodapé que não a cita
    return sorted(g for fam in (PISO, FORRO) for g in _seguir(f, lado, fam, mexidas, ignorar))


def _seguir(f, lado, fam, mexidas, ignorar):
    """Recalcula as peças vinculadas às paredes mexidas (itera por guid, D5). Devolve guids que viraram soltos (D2)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    lado = _lado_de(lado)
    ign = set(ignorar or ())
    mex = None if mexidas is None else set(mexidas)
    if mex is not None and not mex:
        return []
    soltos = []
    for i, g, r in registros(lado, fam.colecao):
        if g in ign:
            continue
        if mex is not None and (not _reg_ok(r) or r["solto"] or not (set(r["paredes"]) & mex)):
            continue
        try:
            s = f.by_guid(g)
        except (RuntimeError, TypeError):
            s = None
        if s is None or s.is_a() not in fam.classes:
            lado.apagar(fam.colecao, i)
            continue
        if mex is None and (not _reg_ok(r) or r["solto"]):
            continue
        mot, geo_atual = _analisar(f, g, fam)
        if mot is not None or geo_atual.tipo is None:
            lado.alterar(fam.colecao, i, {**r, "solto": True})
            soltos.append(g)
            continue
        pegadas = {}
        ok = True
        for wg in r["paredes"]:
            pg = P.pegada(f, wg)
            if pg is None:
                ok = False
                break
            pegadas[wg] = pg
        if not ok:
            lado.alterar(fam.colecao, i, {**r, "solto": True})
            soltos.append(g)
            continue
        novos_polys, novas_sems = [], []
        try:
            for sem in r["sementes"]:
                cont, _ = RP.regiao_por_ponto(pegadas, sem, r["borda"])
                poly = Polygon(cont)
                novos_polys.append(poly)
                pt = poly.representative_point()
                if not any(math.hypot(pt.x - s0[0], pt.y - s0[1]) <= 1e-6 for s0 in novas_sems):
                    novas_sems.append([float(pt.x), float(pt.y)])
        except ValueError:
            lado.alterar(fam.colecao, i, {**r, "solto": True})
            soltos.append(g)
            continue
        uniao = unary_union(novos_polys)
        geoms = [gm for gm in (list(uniao.geoms) if hasattr(uniao, "geoms") else [uniao]) if gm.geom_type == "Polygon"]
        if not geoms:
            lado.alterar(fam.colecao, i, {**r, "solto": True})
            soltos.append(g)
            continue
        furos_antigos = [Polygon(fr) for rg in geo_atual.regioes for fr in rg.furos]
        regs_raw = []
        for gm in geoms:
            ext = [(float(x), float(y)) for x, y in list(gm.exterior.coords)[:-1]]
            mantidos = [[(float(x), float(y)) for x, y in list(ir.coords)[:-1]] for ir in gm.interiors]
            p_mant = [Polygon(ir) for ir in gm.interiors]
            for pf in furos_antigos:
                if gm.covers(pf) and not gm.boundary.intersects(pf.boundary) and not any(pf.intersects(o) for o in p_mant):
                    mantidos.append([(float(x), float(y)) for x, y in list(pf.exterior.coords)[:-1]])
                    p_mant.append(pf)
            regs_raw.append(Regiao(ext, mantidos))
        try:
            novas_regs = _validar_regioes(regs_raw, lim=1e6 + 1e-6)
            tp = _ent_tipo(f, geo_atual.tipo, fam)
            _camadas_tp(f, tp, P._k(f))
        except PisoInvalido:
            lado.alterar(fam.colecao, i, {**r, "solto": True})
            soltos.append(g)
            continue
        sems_mud = (len(novas_sems) != len(r["sementes"]) or any(
            math.hypot(a[0] - b[0], a[1] - b[1]) > 1e-6 for a, b in zip(novas_sems, r["sementes"])))
        if not _regs_iguais(novas_regs, geo_atual.regioes, tol=1e-6):
            _regravar(f, s, geo_atual._replace(regioes=novas_regs), tp, fam)
            lado.alterar(fam.colecao, i, {**r, "sementes": novas_sems})
        elif sems_mud:
            lado.alterar(fam.colecao, i, {**r, "sementes": novas_sems})
    return soltos


def _checar_mover(f, guids, v, lado=None):
    k = P._k(f)
    mexe = {g for g0 in guids for g in (g0, *N.dependentes(f, g0))}
    for g in mexe:
        e = f.by_guid(g)
        if e.ObjectPlacement is not None and _tem_grade(e.ObjectPlacement):
            raise PisoInvalido("posição em grade não se move")
        try:
            m = U.get_local_placement(e.ObjectPlacement) if e.ObjectPlacement else None
        except Exception as exc:
            raise PisoInvalido("posição que não se calcula") from exc
        peca = _eh(e, PISO) or _eh(e, FORRO)
        if peca and m is None:
            raise PisoInvalido("posição que não se calcula")
        if m is not None and not numpy.all(numpy.isfinite(m)):
            raise PisoInvalido("posição que não se calcula")
        if m is not None and peca:
            if (abs(m[:2, 3] / k + numpy.array(v[:2])) > 1e6).any():
                raise PisoInvalido("destino fora de 1e6 m")
            mot, geo = _analisar(f, g, _familia_de(e))
            if mot is None:
                for rg in geo.regioes:
                    for anel in (rg.contorno, *rg.furos):
                        for x, y in anel:
                            if abs(x + v[0]) > 1e6 or abs(y + v[1]) > 1e6:
                                raise PisoInvalido("destino fora de 1e6 m")
            if lado is not None:
                vin = ler_vinculo(lado, g)
                if vin is not None and not vin.solto:
                    for sx, sy in vin.sementes:
                        if abs(sx + v[0]) > 1e6 or abs(sy + v[1]) > 1e6:
                            raise PisoInvalido("destino fora de 1e6 m")


def _pos_mover(lado, lajes, muros, v):
    lado = _lado_de(lado)
    m_set = set(muros or ())
    for g in lajes:
        try:
            i = _cod(g)
        except EstadoProjetoInvalido:
            continue
        for col in (PISO.colecao, FORRO.colecao):
            r = lado.obter(col, i)
            if r is None or not _reg_ok(r) or r["solto"]:
                continue
            if set(r["paredes"]) <= m_set:
                sems = [[float(x + v[0]), float(y + v[1])] for x, y in r["sementes"]]
                lado.alterar(col, i, {**r, "sementes": sems})
            else:
                lado.apagar(col, i)


def mover(sessao, historico, guids, vetor):
    _checar(isinstance(guids, (list, tuple)) and all(isinstance(g, str) for g in guids), "guids inválido")
    _checar(isinstance(vetor, (list, tuple)) and len(vetor) == 3, "vetor inválido")
    v = [_num(c, "vetor") for c in vetor]
    _checar(all(abs(c) <= 1e6 for c in v) and v[2] == 0, "vetor fora de 1e6 m ou com dz")
    gs = list(dict.fromkeys(guids))
    if not gs or not any(v):
        return None
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        for g in gs:
            _ent(f, g, ("IfcSlab", "IfcSlabStandardCase"), "piso", exato=True)
        _checar_mover(f, gs, v, historico)
        with historico.transacao(esc, rotulo="Mover") as t:
            N._mover(f, gs, tuple(c * k for c in v))
            _pos_mover(t.lado, gs, (), v)
    return t.resumo


def juntar(sessao, historico, guids):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    _checar(isinstance(guids, (list, tuple)) and all(isinstance(g, str) for g in guids), "guids inválido")
    gs = list(dict.fromkeys(guids))
    _checar(len(gs) >= 2, "juntar exige ao menos 2 pisos")
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        geos = [ler(f, g) for g in gs]
        g0 = geos[0]
        _checar(g0.tipo is not None, "piso sem tipo")
        for g in geos[1:]:
            _checar(g.nivel == g0.nivel and g.tipo == g0.tipo and g.solo == g0.solo
                    and abs(g.deslocamento - g0.deslocamento) <= 1e-6, "diferentes")
        tp = _ent(f, g0.tipo, "IfcSlabType", "tipo")
        _checar(round(math.fsum(c.espessura for c in _camadas_tp(f, tp, k)) * k, 6) > 0, "espessura some na unidade do arquivo")
        areas = [sum(Polygon(r.contorno, r.furos).area for r in g.regioes) for g in geos]
        max_area = max(areas)
        idx_surv = next(idx for idx, ar in enumerate(areas) if max_area - ar <= 1e-9)
        surv = gs[idx_surv]
        outros = [g for g in gs if g != surv]
        polys = [Polygon(r.contorno, r.furos) for g in geos for r in g.regioes]
        uniao = unary_union(polys)
        geoms = [gm for gm in (list(uniao.geoms) if hasattr(uniao, "geoms") else [uniao]) if gm.geom_type == "Polygon"]
        novas_regs = _validar_regioes([_regioes_de_poly(gm) for gm in geoms], lim=1e6)
        from openbim_app import edicao
        with historico.transacao(esc, rotulo="Juntar pisos") as t:
            vins = [t.lado.obter("pisos", _cod(g)) for g in gs]
            todos_ligados = all(v is not None and _reg_ok(v) and not v["solto"] for v in vins)
            mesma_borda = todos_ligados and len({v["borda"] for v in vins}) == 1
            limpar_vinculos(t.lado, outros)
            edicao._remover(f, {g: f.by_guid(g).is_a() for g in outros})
            _regravar(f, f.by_guid(surv), geos[idx_surv]._replace(regioes=novas_regs), tp)
            si = _cod(surv)
            if mesma_borda:
                paredes_u = sorted({wg for v in vins for wg in v["paredes"]})
                sems_u = []
                for v in vins:
                    for p in v["sementes"]:
                        if not any(math.hypot(p[0] - s0[0], p[1] - s0[1]) <= 1e-6 for s0 in sems_u):
                            sems_u.append([float(p[0]), float(p[1])])
                reg_v = {"versao": 1, "borda": vins[0]["borda"], "paredes": paredes_u,
                         "sementes": sems_u, "solto": False}
                (t.lado.criar if t.lado.obter("pisos", si) is None else t.lado.alterar)("pisos", si, reg_v)
            elif t.lado.obter("pisos", si) is not None:
                t.lado.apagar("pisos", si)
        return surv


def dividir(sessao, historico, guid, p1, p2):
    from shapely.geometry import LineString, Polygon
    from shapely.ops import split, unary_union
    _checar(isinstance(guid, str), "piso inválido")
    _checar(isinstance(p1, (tuple, list)) and len(p1) == 2 and isinstance(p2, (tuple, list)) and len(p2) == 2, "linha inválida")
    a = (_num(p1[0], "p1 x"), _num(p1[1], "p1 y"))
    b = (_num(p2[0], "p2 x"), _num(p2[1], "p2 y"))
    _checar(all(abs(c) <= 1e6 for c in (*a, *b)) and math.hypot(b[0] - a[0], b[1] - a[1]) >= 1e-6, "linha inválida")
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        g = ler(f, guid)
        _checar(g.tipo is not None, "piso sem tipo")
        tp = _ent(f, g.tipo, "IfcSlabType", "tipo")
        _checar(round(math.fsum(c.espessura for c in _camadas_tp(f, tp, k)) * k, 6) > 0, "espessura some na unidade do arquivo")
        u = unary_union([Polygon(r.contorno, r.furos) for r in g.regioes])
        base_polys = [gm for gm in (list(u.geoms) if hasattr(u, "geoms") else [u]) if gm.geom_type == "Polygon"]
        linha = LineString([a, b])
        por_poly = [
            [gm for gm in split(bp, linha).geoms if gm.geom_type == "Polygon" and gm.area >= 0.01]
            for bp in base_polys
        ]
        dividiu = any(len(ps) >= 2 for ps in por_poly)
        partes = [gm for ps in por_poly for gm in ps]
        _checar(dividiu and len(partes) >= 2, "nao_divide")
        partes.sort(key=lambda gm: (-gm.area, gm.bounds[1], gm.bounds[0]))
        regs_partes = [_validar_regioes((_regioes_de_poly(gm),), lim=1e6) for gm in partes]
        n = f.by_guid(g.nivel)
        with historico.transacao(esc, rotulo="Dividir piso") as t:
            limpar_vinculos(t.lado, [guid])
            _regravar(f, f.by_guid(guid), g._replace(regioes=regs_partes[0]), tp)
            criados = [guid]
            for regs in regs_partes[1:]:
                novo_s = f.create_entity("IfcSlab", GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
                P._vincular(f, novo_s, tp)
                if n.ContainsElements:
                    n.ContainsElements[0].RelatedElements = (*n.ContainsElements[0].RelatedElements, novo_s)
                else:
                    P._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[novo_s], RelatingStructure=n)
                _gravar(f, novo_s, g._replace(regioes=regs), tp)
                criados.append(novo_s.GlobalId)
        return criados
