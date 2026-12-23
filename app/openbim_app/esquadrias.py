# SPDX-License-Identifier: AGPL-3.0-or-later
"""Portas e janelas hospedadas em paredes (F2-S07): IfcDoor/IfcWindow + IfcOpeningElement, IFC4 e IFC2X3."""
from collections import namedtuple
import math
import numbers

import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy

from openbim_app import niveis as N
from openbim_app import paredes as P
from openbim_app import vistas_ifc as V

Reconhecimento = P.Reconhecimento


class EsquadriaInvalida(ValueError):
    """Tipo, esquadria, vão ou pedido recusado pelo motor."""


class TipoComTravadas(EsquadriaInvalida):
    """Mudar largura/altura do tipo afetaria esquadrias travadas."""

    def __init__(self, lista):
        super().__init__(f"{len(lista)} esquadria(s) travada(s) no tipo")
        self.lista = tuple(lista)


GeoEsquadria = namedtuple(
    "GeoEsquadria",
    "categoria parede pos_m largura altura peitoril abrir_esquerda dobradica_inicio tipo",
)
TipoEsquadria = namedtuple(
    "TipoEsquadria",
    "guid categoria nome largura altura material editavel",
)

FABRICA_PORTAS = (
    ("Porta 70x210", 0.70, 2.10, "Madeira"),
    ("Porta 80x210", 0.80, 2.10, "Madeira"),
    ("Porta 90x210", 0.90, 2.10, "Madeira"),
)
FABRICA_JANELAS = (
    ("Janela 60x120", 0.60, 1.20, "Alumínio"),
    ("Janela 120x120", 1.20, 1.20, "Alumínio"),
    ("Janela 150x120", 1.50, 1.20, "Alumínio"),
)

PEITORIL_PADRAO = {"porta": 0.0, "janela": 1.0}
LARGURA_LIM = (0.20, 10.0)
ALTURA_LIM = (0.20, 10.0)
MARGEM_MIN = 0.01
GAP_VAOS = 0.01
FOLGA_VAO = 0.01
ESP_FOLHA = {"porta": 0.04, "janela": 0.06}
TOL_MM, TOL_ANG = P.TOL_MM, P.TOL_ANG
_PSET = "OBIM_Esquadria"
_MANTER = object()
PROPRIO = "porta ou janela com desenho próprio"


def _checar(ok, msg):
    if not ok:
        raise EsquadriaInvalida(msg)


def _num(v, o):
    try:
        ok = isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:
        ok = False
    _checar(ok, f"{o} inválido")
    return float(v)


def _txt(v, o, vazio_ok=False):
    if not isinstance(v, str) or not v.isprintable():
        raise EsquadriaInvalida(f"{o} inválido")
    s = v.strip()
    if not s and vazio_ok:
        return ""
    _checar(1 <= len(s) <= 255, f"{o} vazio ou longo")
    return s


def _cat_ok(cat):
    _checar(isinstance(cat, str) and cat in ("porta", "janela"), "categoria inválida")
    return cat


def _cat_de_ent(e):
    cls = e.is_a()
    if cls in ("IfcDoor", "IfcDoorStandardCase", "IfcDoorType", "IfcDoorStyle"):
        return "porta"
    if cls in ("IfcWindow", "IfcWindowStandardCase", "IfcWindowType", "IfcWindowStyle"):
        return "janela"
    return None


def _cls_tipo(f, cat):
    if f.schema != "IFC2X3":
        return "IfcDoorType" if cat == "porta" else "IfcWindowType"
    return "IfcDoorStyle" if cat == "porta" else "IfcWindowStyle"


def _cls_inst(cat):
    return "IfcDoor" if cat == "porta" else "IfcWindow"


def _ent(f, guid, classes, o):
    _checar(isinstance(guid, str) and guid, f"{o} inválido")
    try:
        e = f.by_guid(guid)
    except (RuntimeError, TypeError, ValueError) as exc:
        raise EsquadriaInvalida(f"{o} inexistente") from exc
    _checar(e is not None and e.is_a() in classes, f"{o} incompatível")
    return e


def _pset_de(ent):
    for rel in getattr(ent, "IsDefinedBy", ()) or ():
        pd = rel.RelatingPropertyDefinition if rel.is_a("IfcRelDefinesByProperties") else None
        if pd is not None and pd.is_a("IfcPropertySet") and pd.Name == _PSET:
            return pd
    for ps in getattr(ent, "HasPropertySets", ()) or ():
        if ps.is_a("IfcPropertySet") and ps.Name == _PSET:
            return ps
    return None


def _ler_props(ps):
    out = {}
    if ps is None:
        return out
    for pr in ps.HasProperties or ():
        if pr.is_a("IfcPropertySingleValue") and pr.NominalValue is not None:
            out[pr.Name] = pr.NominalValue.wrappedValue
    return out


def _mat_tipo(tp):
    for rel in getattr(tp, "HasAssociations", ()) or ():
        if rel.is_a("IfcRelAssociatesMaterial") and rel.RelatingMaterial and rel.RelatingMaterial.is_a("IfcMaterial"):
            return rel.RelatingMaterial.Name
    return None


def _ler_tipo_info(f, tp):
    k = P._k(f)
    cat = _cat_de_ent(tp)
    if cat is None:
        return None
    pr = _ler_props(_pset_de(tp))
    try:
        l = float(pr["Largura"]) / k
        a = float(pr["Altura"]) / k
        ok = (math.isfinite(l) and math.isfinite(a)
              and LARGURA_LIM[0] - 1e-6 <= l <= LARGURA_LIM[1] + 1e-6
              and ALTURA_LIM[0] - 1e-6 <= a <= ALTURA_LIM[1] + 1e-6)
        if not ok:
            return TipoEsquadria(tp.GlobalId, cat, tp.Name or "", None, None, _mat_tipo(tp), False)
        return TipoEsquadria(tp.GlobalId, cat, tp.Name or "", l, a, _mat_tipo(tp), True)
    except (KeyError, TypeError, ValueError):
        return TipoEsquadria(tp.GlobalId, cat, tp.Name or "", None, None, _mat_tipo(tp), False)


def listar_tipos(arquivo, categoria=None) -> list[TipoEsquadria]:
    cats = ("porta", "janela") if categoria is None else (_cat_ok(categoria),)
    out = []
    for cat in cats:
        for tp in arquivo.by_type(_cls_tipo(arquivo, cat)):
            info = _ler_tipo_info(arquivo, tp)
            if info is not None:
                out.append(info)
    out.sort(key=lambda t: (t.categoria, t.nome, t.guid))
    return out


def _set_material_tipo(f, tp, material):
    for rel in list(getattr(tp, "HasAssociations", ()) or ()):
        if rel.is_a("IfcRelAssociatesMaterial"):
            if len(rel.RelatedObjects) > 1:
                rel.RelatedObjects = [x for x in rel.RelatedObjects if x != tp]
            else:  # remove_deep2(rel) levaria junto o tipo sem peças
                m = rel.RelatingMaterial
                f.remove(rel)
                _limpar_velhos(f, [m])
    if material:
        mat = next((m for m in f.by_type("IfcMaterial") if m.Name == material), None)
        if mat is None:
            mat = f.createIfcMaterial(material)
        P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=mat)


def _novo_tipo(f, cat, nome, largura, altura, material=None):
    k = P._k(f)
    cls = _cls_tipo(f, cat)
    kw = dict(V._kw(f))
    if f.schema != "IFC2X3":
        if cat == "porta":
            kw.update(PredefinedType="DOOR", OperationType="NOTDEFINED")
        else:
            kw.update(PredefinedType="WINDOW", PartitioningType="SINGLE_PANEL")
    else:
        if cat == "porta":
            kw.update(OperationType="NOTDEFINED", ConstructionType="NOTDEFINED",
                      ParameterTakesPrecedence=False, Sizeable=False)
        else:
            kw.update(OperationType="SINGLE_PANEL", ConstructionType="NOTDEFINED",
                      ParameterTakesPrecedence=False, Sizeable=False)
    ps = P._rel(
        f, "IfcPropertySet", Name=_PSET,
        HasProperties=[
            f.createIfcPropertySingleValue("Largura", None, f.createIfcPositiveLengthMeasure(round(largura * k, 6)), None),
            f.createIfcPropertySingleValue("Altura", None, f.createIfcPositiveLengthMeasure(round(altura * k, 6)), None),
        ],
    )
    tp = f.create_entity(cls, GlobalId=ifcopenshell.guid.new(), Name=nome, HasPropertySets=[ps], **kw)
    if material:
        _set_material_tipo(f, tp, material)
    return tp


def _validar_dims(largura, altura):
    l = _num(largura, "largura")
    a = _num(altura, "altura")
    _checar(LARGURA_LIM[0] <= l <= LARGURA_LIM[1], "largura fora da faixa")
    _checar(ALTURA_LIM[0] <= a <= ALTURA_LIM[1], "altura fora da faixa")
    return l, a


def criar_tipo(sessao, historico, categoria, nome, largura, altura, material=None) -> str:
    cat = _cat_ok(categoria)
    nome = _txt(nome, "nome")
    l, a = _validar_dims(largura, altura)
    mat = _txt(material, "material", vazio_ok=True) if material is not None else None
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        _checar(round(l * k, 6) > 0 and round(a * k, 6) > 0, "dimensão some na unidade do arquivo")
        nomes = {(t.Name or "").strip() for t in f.by_type(_cls_tipo(f, cat))}
        _checar(nome not in nomes, "nome repetido")
        rot = "Criar tipo de porta" if cat == "porta" else "Criar tipo de janela"
        with historico.transacao(esc, rotulo=rot):
            tp = _novo_tipo(f, cat, nome, l, a, mat or None)
        return tp.GlobalId


def _placement_cadeia_ok(pl):
    vistos = set()
    while pl is not None:
        if pl.id() in vistos or not pl.is_a("IfcLocalPlacement"):
            return False
        vistos.add(pl.id())
        rp = pl.RelativePlacement
        if rp is None or not rp.is_a("IfcAxis2Placement3D") or rp.Location is None:
            return False
        coords = rp.Location.Coordinates
        if coords is None or len(coords) != 3 or not all(isinstance(c, numbers.Real) and math.isfinite(c) for c in coords):
            return False
        pl = pl.PlacementRelTo
    return True


def _mat_ok(m):
    r = m[:3, :3]
    return bool(numpy.all(numpy.isfinite(m)) and numpy.allclose(r.T @ r, numpy.eye(3), atol=1e-6)
                and abs(numpy.linalg.det(r) - 1.0) <= 1e-6)


def _intervalo_vao_na_parede(f, w, base, op):
    """(s0_m, s1_m, peitoril_m, altura_m) de um IfcOpeningElement retangular na parede, ou None."""
    k, tol, _, _, ex_w, Mw, Ms_w, x0, y0, x1, y1, t = base
    if op.ObjectPlacement is None or not _placement_cadeia_ok(op.ObjectPlacement):
        return None
    if op.Representation is None:
        return None
    bodies = [r for r in (op.Representation.Representations or ()) if r.RepresentationIdentifier == "Body"]
    if len(bodies) != 1 or len(bodies[0].Items or ()) != 1:
        return None
    sol = bodies[0].Items[0]
    if not sol.is_a("IfcExtrudedAreaSolid") or not sol.SweptArea.is_a("IfcRectangleProfileDef"):
        return None
    if not _num_ok_raw(sol.Depth) or sol.Depth <= 0:
        return None
    try:
        Mop = U.get_local_placement(op.ObjectPlacement)
        Msol = U.get_axis2placement(sol.Position) if sol.Position else numpy.eye(4)
        if not _mat_ok(Mop) or not _mat_ok(Msol):
            return None
        M_rel = numpy.linalg.inv(Mw) @ Mop @ Msol
        if not _mat_ok(M_rel):
            return None
        if sol.ExtrudedDirection is None:
            return None
        dr = sol.ExtrudedDirection.DirectionRatios
        if dr is None or len(dr) != 3 or not all(_num_ok_raw(c) for c in dr):
            return None
        d = M_rel[:3, :3] @ numpy.array(dr, float)
        dn = float(numpy.linalg.norm(d))
        if not numpy.all(numpy.isfinite(d)) or dn <= 0.0 or d[2] <= 0.0:
            return None
        if math.acos(max(-1.0, min(1.0, float(d[2] / dn)))) > TOL_ANG:
            return None
        nz = M_rel[:3, 2]
        nzn = float(numpy.linalg.norm(nz))
        if not numpy.all(numpy.isfinite(nz)) or nzn <= 0.0 or nz[2] <= 0.0:
            return None
        if math.acos(max(-1.0, min(1.0, float(nz[2] / nzn)))) > TOL_ANG:
            return None
        pr = sol.SweptArea
        if not (_num_ok_raw(pr.XDim) and pr.XDim > 0 and _num_ok_raw(pr.YDim) and pr.YDim > 0):
            return None
        Mp = U.get_axis2placement(pr.Position) if pr.Position else numpy.eye(4)
        hx, hy = float(pr.XDim) / 2.0, float(pr.YDim) / 2.0
        cantos_local = [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]
        pts_w = []
        for cx, cy in cantos_local:
            pl = Mp @ numpy.array([cx, cy, 0.0, 1.0])
            pw = M_rel @ numpy.array([pl[0], pl[1], 0.0, 1.0])
            if not numpy.all(numpy.isfinite(pw)):
                return None
            pts_w.append(pw)
    except Exception:
        return None
    xs = [float(p[0]) for p in pts_w]
    ys = [float(p[1]) for p in pts_w]
    # Verificar alinhamento ao eixo X da parede (sem rotacao obliqua)
    vx, vy = pts_w[1][0] - pts_w[0][0], pts_w[1][1] - pts_w[0][1]
    if min(abs(vx), abs(vy)) > TOL_ANG * math.hypot(vx, vy):
        return None
    # Verificar que atravessa a espessura da parede em Y
    if min(ys) > y0 + tol or max(ys) < y0 + t - tol:
        return None
    s0 = (min(xs) - x0) / k
    s1 = (max(xs) - x0) / k
    peit = (float(min(p[2] for p in pts_w)) - float(Ms_w[2, 3])) / k
    alt = float(sol.Depth) / k
    return s0, s1, peit, alt


def _num_ok_raw(v):
    return isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)


def _analisar(f, guid):
    """(motivo, dados) onde dados = (cat, e, op, w, base_w, s0, s1, peit, alt, ab_esq, dob_ini, tp_guid)."""
    try:
        e = f.by_guid(guid)
    except (RuntimeError, TypeError, ValueError):
        return "inexistente", None
    cat = _cat_de_ent(e)
    if cat is None or not (e.is_a("IfcDoor") or e.is_a("IfcWindow")):
        return "inexistente", None
    fills = list(getattr(e, "FillsVoids", ()) or ())
    if not fills:
        return "sem_vao", None
    if len(fills) > 1:
        return "multiplos_vaos", None
    op = fills[0].RelatingOpeningElement
    if op is None or not op.is_a("IfcOpeningElement"):
        return "sem_vao", None
    if len(list(getattr(op, "HasFillings", ()) or ())) != 1:
        return "vao_compartilhado", None
    voids = list(getattr(op, "VoidsElements", ()) or ())
    if len(voids) != 1 or not voids[0].RelatingBuildingElement or not voids[0].RelatingBuildingElement.is_a("IfcWall"):
        return "parede_complexa", None
    w = voids[0].RelatingBuildingElement
    mot_w, base = P._base_parede(f, w)
    if mot_w is not None:
        return mot_w if mot_w in ("grade", "inclinada", "orientacao", "sem_nivel") else "parede_complexa", None
    if e.ObjectPlacement is not None and e.ObjectPlacement.is_a("IfcGridPlacement"):
        return "grade", None
    if e.ObjectPlacement is None or not _placement_cadeia_ok(e.ObjectPlacement):
        return "sem_nivel", None
    if op.ObjectPlacement is not None and op.ObjectPlacement.is_a("IfcGridPlacement"):
        return "grade", None
    iv = _intervalo_vao_na_parede(f, w, base, op)
    if iv is None:
        return "perfil", None
    s0, s1, peit, alt = iv
    pr = _ler_props(_pset_de(e))
    ab_esq = pr.get("AbrirEsquerda") if isinstance(pr.get("AbrirEsquerda"), bool) else None
    dob_ini = pr.get("DobradicaInicio") if isinstance(pr.get("DobradicaInicio"), bool) else None
    tp = UE.get_type(e)
    tp_g = tp.GlobalId if tp is not None else None
    return None, (cat, e, op, w, base, s0, s1, peit, alt, ab_esq, dob_ini, tp_g)


def reconhecer_editavel(arquivo, guid) -> Reconhecimento:
    mot, _ = _analisar(arquivo, guid)
    return Reconhecimento("editavel", None) if mot is None else Reconhecimento("travada", mot)


def ler(arquivo, guid) -> GeoEsquadria:
    mot, d = _analisar(arquivo, guid)
    _checar(mot is None, f"esquadria travada: {mot}")
    cat, _e, _op, w, _base, s0, s1, peit, alt, ab_esq, dob_ini, tp_g = d
    return GeoEsquadria(cat, w.GlobalId, (s0 + s1) / 2.0, s1 - s0, alt, peit, ab_esq, dob_ini, tp_g)


def _bonecas(comp, pos_m, largura):
    return pos_m - largura / 2.0, comp - (pos_m + largura / 2.0)


def boneca(arquivo, guid) -> float:
    mot, d = _analisar(arquivo, guid)
    _checar(mot is None, f"esquadria travada: {mot}")
    _, _, _, _, base, s0, s1, *_ = d
    k, _, _, _, _, _, _, x0, _, x1, _, _ = base
    comp = (x1 - x0) / k
    esq, dir_ = _bonecas(comp, (s0 + s1) / 2.0, s1 - s0)
    return min(esq, dir_)


def _checar_limites_e_vaos(f, w, base, pos_m, larg, alt, peit, *, ignorar_ops=(), outros_novos=()):
    k, _, _, _, ex_w, _, _, x0, _, x1, _, _ = base
    comp = (x1 - x0) / k
    alt_w = float(ex_w.Depth) / k
    s0, s1 = pos_m - larg / 2.0, pos_m + larg / 2.0
    _checar(s0 >= MARGEM_MIN - 1e-6 and s1 <= comp - MARGEM_MIN + 1e-6, "vão fora da parede")
    _checar(peit >= -1e-6, "peitoril negativo")
    _checar(peit + alt <= alt_w + 1e-6, "esquadria ultrapassa altura da parede")
    ign = set(ignorar_ops)
    intervalos = list(outros_novos)
    for rel in getattr(w, "HasOpenings", ()) or ():
        op = rel.RelatedOpeningElement
        if op is None or op.GlobalId in ign:
            continue
        iv = _intervalo_vao_na_parede(f, w, base, op)
        _checar(iv is not None, "vão existente não retangular na parede")
        intervalos.append((iv[0], iv[1]))
    for a0, a1 in intervalos:
        if s0 < a1 + GAP_VAOS - 1e-6 and a0 < s1 + GAP_VAOS - 1e-6:
            raise EsquadriaInvalida("vão cruza outro vão na parede")


def _nivel_da_parede(w):
    rels = [r for r in (getattr(w, "ContainedInStructure", ()) or ()) if r.is_a("IfcRelContainedInSpatialStructure")]
    _checar(len(rels) == 1 and rels[0].RelatingStructure and rels[0].RelatingStructure.is_a("IfcBuildingStorey"),
            "parede sem nível")
    return rels[0].RelatingStructure


def _gravar_vao(f, op, w, base, pos_m, larg, alt, peit):
    k, _, _, _, _, _, Ms_w, x0, y0, _, _, t = base
    lu, au, fu, tu = round(larg * k, 6), round(alt * k, 6), FOLGA_VAO * k, t
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    if f.schema != "IFC2X3":
        op.PredefinedType = "OPENING"
    op.ObjectPlacement = f.createIfcLocalPlacement(
        w.ObjectPlacement,
        f.createIfcAxis2Placement3D(
            pt(x0 + (pos_m - larg / 2.0) * k, y0 - fu, float(Ms_w[2, 3]) + peit * k),
            f.createIfcDirection((0.0, 0.0, 1.0)),
            f.createIfcDirection((1.0, 0.0, 0.0)),
        ),
    )
    prof = f.createIfcRectangleProfileDef(
        "AREA", None, f.createIfcAxis2Placement2D(pt(lu / 2.0, (tu + 2.0 * fu) / 2.0)), lu, tu + 2.0 * fu,
    )
    sol = f.createIfcExtrudedAreaSolid(
        prof, f.createIfcAxis2Placement3D(pt(0.0, 0.0, 0.0)), f.createIfcDirection((0.0, 0.0, 1.0)), au,
    )
    op.Representation = f.createIfcProductDefinitionShape(None, None, [
        f.createIfcShapeRepresentation(P._contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "SweptSolid", [sol]),
    ])


def _gravar_esquadria(f, elem, op, cat, base, larg, alt, ab_esq, dob_ini):
    k, _, _, _, _, _, _, _, _, _, _, t = base
    lu, au, fu = round(larg * k, 6), round(alt * k, 6), FOLGA_VAO * k
    esp_f = min(ESP_FOLHA[cat], t / k) * k
    pt = lambda *c: f.createIfcCartesianPoint([float(v) for v in c])  # noqa: E731
    elem.OverallWidth = lu
    elem.OverallHeight = au
    if f.schema != "IFC2X3":
        if cat == "porta":
            elem.PredefinedType = "DOOR"
            if ab_esq is not None and dob_ini is not None:
                elem.OperationType = "SINGLE_SWING_RIGHT" if (ab_esq == dob_ini) else "SINGLE_SWING_LEFT"
        else:
            elem.PredefinedType = "WINDOW"
            elem.PartitioningType = "SINGLE_PANEL"
    elem.ObjectPlacement = f.createIfcLocalPlacement(
        op.ObjectPlacement,
        f.createIfcAxis2Placement3D(
            pt(0.0, fu, 0.0),
            f.createIfcDirection((0.0, 0.0, 1.0)),
            f.createIfcDirection((1.0, 0.0, 0.0)),
        ),
    )
    prof = f.createIfcRectangleProfileDef(
        "AREA", None, f.createIfcAxis2Placement2D(pt(lu / 2.0, t / 2.0)), lu, esp_f,
    )
    sol = f.createIfcExtrudedAreaSolid(
        prof, f.createIfcAxis2Placement3D(pt(0.0, 0.0, 0.0)), f.createIfcDirection((0.0, 0.0, 1.0)), au,
    )
    elem.Representation = f.createIfcProductDefinitionShape(None, None, [
        f.createIfcShapeRepresentation(P._contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "SweptSolid", [sol]),
    ])


def _set_pset_inst(f, elem, ab_esq, dob_ini):
    for rel in list(getattr(elem, "IsDefinedBy", ()) or ()):
        pd = rel.RelatingPropertyDefinition if rel.is_a("IfcRelDefinesByProperties") else None
        if pd is not None and pd.is_a("IfcPropertySet") and pd.Name == _PSET:
            if len(rel.RelatedObjects) > 1:
                rel.RelatedObjects = [x for x in rel.RelatedObjects if x != elem]
            else:
                UE.remove_deep2(f, rel)
    props = []
    if ab_esq is not None:
        props.append(f.createIfcPropertySingleValue("AbrirEsquerda", None, f.createIfcBoolean(bool(ab_esq)), None))
    if dob_ini is not None:
        props.append(f.createIfcPropertySingleValue("DobradicaInicio", None, f.createIfcBoolean(bool(dob_ini)), None))
    if props:
        ps = P._rel(f, "IfcPropertySet", Name=_PSET, HasProperties=props)
        P._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[elem], RelatingPropertyDefinition=ps)


def _limpar_velhos(f, velhos):
    for e in velhos:
        if e is not None and len(f.get_inverse(e)) == 0:
            UE.remove_deep2(f, e)


def _no_vao(f, elem, op, w, base):
    """Esquadria vista do canto do vão, nos eixos da parede: não depende da origem do vão nem da rotação da peça."""
    k, *_, Ms_w, x0, y0, _, _, _ = base
    s0, _s1, peit, _alt = _intervalo_vao_na_parede(f, w, base, op)
    canto = numpy.eye(4)
    canto[:3, 3] = x0 + s0 * k, y0, float(Ms_w[2, 3]) + peit * k
    return numpy.linalg.inv(base[5] @ canto) @ U.get_local_placement(elem.ObjectPlacement)


def _regravar_par(f, elem, op, w, base, cat, pos_m, larg, alt, peit, ab_esq, dob_ini, base_velha=None):
    """`base_velha`: a da parede antes de regravada."""
    proprio = desenho_proprio(elem)
    velhos = [op.ObjectPlacement, op.Representation, elem.ObjectPlacement, elem.Representation]
    if proprio:  # só muda de lugar: corpo, medidas e psets ficam
        rel = _no_vao(f, elem, op, w, base_velha or base)
        rel[1, 3] += FOLGA_VAO * base[0]  # o vão começa uma folga antes da face
    _gravar_vao(f, op, w, base, pos_m, larg, alt, peit)
    if not proprio:
        _gravar_esquadria(f, elem, op, cat, base, larg, alt, ab_esq, dob_ini)
        if ab_esq is not None or dob_ini is not None:
            _set_pset_inst(f, elem, ab_esq, dob_ini)
        P._religar_filhos(f, velhos[2], elem.ObjectPlacement)
    P._religar_filhos(f, velhos[0], op.ObjectPlacement)  # leva junto o antigo da esquadria, que sai a seguir
    if proprio:
        pl = elem.ObjectPlacement
        if len(pl.PlacesObject) > 1 or velhos[0].PlacementRelTo == pl:  # posição dividida (ou era a da parede): só a peça sai
            elem.ObjectPlacement = f.createIfcLocalPlacement(pl.PlacementRelTo, pl.RelativePlacement)
        velhos[2] = elem.ObjectPlacement.RelativePlacement
        elem.ObjectPlacement.PlacementRelTo = op.ObjectPlacement
        elem.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint(rel[:3, 3].tolist()), f.createIfcDirection(rel[:3, 2].tolist()),
            f.createIfcDirection(rel[:3, 0].tolist()))
    _limpar_velhos(f, velhos)


def desenho_proprio(e):
    """A peça não é igual à que `_gravar_esquadria` grava: regravar apagaria o desenho."""
    try:
        [r] = e.Representation.Representations
        [sol] = r.Items
        prof = sol.SweptArea
        if (r.RepresentationIdentifier != "Body" or sol.StyledByItem or sol.is_a() != "IfcExtrudedAreaSolid"
                or prof.is_a() != "IfcRectangleProfileDef"):
            return True
        op = e.FillsVoids[0].RelatingOpeningElement
        vao = op.Representation.Representations[0].Items[0]
        k = P._k(e.file)
        fu, lu, au = FOLGA_VAO * k, vao.SweptArea.XDim, vao.Depth
        t = vao.SweptArea.YDim - 2.0 * fu  # espessura que valia quando o vão foi gravado
        na_face = numpy.eye(4)
        na_face[1, 3] = fu
        centro = numpy.eye(3)
        centro[:2, 2] = lu / 2.0, t / 2.0
        pos2d = U.get_axis2placement(prof.Position) if prof.Position else numpy.eye(4)
        pares = (
            (numpy.linalg.inv(U.get_local_placement(op.ObjectPlacement)) @ U.get_local_placement(e.ObjectPlacement), na_face),
            (U.get_axis2placement(sol.Position) if sol.Position else numpy.eye(4), numpy.eye(4)),
            (pos2d[:2][:, [0, 1, 3]], centro[:2]),
            (sol.ExtrudedDirection.DirectionRatios, (0.0, 0.0, 1.0)),
            ((prof.XDim, prof.YDim, sol.Depth), (lu, min(ESP_FOLHA[_cat_de_ent(e)] * k, t), au)),
        )
        return not all(numpy.allclose(x, y, rtol=0.0, atol=1e-4) for x, y in pares)
    except (AttributeError, TypeError, ValueError, IndexError, KeyError):  # o que não se lê não se redesenha
        return True


def _ligar_tipo(f, e, op, tp):  # nome dado pelo usuário fica
    velho = getattr(UE.get_type(e), "Name", None)
    P._vincular(f, e, tp)
    if e.Name == velho:
        e.Name = tp.Name
    if op.Name == f"Vão {velho}":
        op.Name = f"Vão {tp.Name}"


def _seguir_rodapes(f, lado):
    from openbim_app import rodapes  # rodapes importa este módulo
    rodapes.seguir(f, lado)


def criar(sessao, historico, geo, *, fabrica=None) -> str:
    _checar(isinstance(geo, GeoEsquadria), "geo inválido")
    cat = _cat_ok(geo.categoria)
    pos_m = _num(geo.pos_m, "pos_m")
    l, a = _validar_dims(geo.largura, geo.altura)
    peit = PEITORIL_PADRAO[cat] if geo.peitoril is None else _num(geo.peitoril, "peitoril")
    ab_esq = True if geo.abrir_esquerda is None else geo.abrir_esquerda
    dob_ini = True if geo.dobradica_inicio is None else geo.dobradica_inicio
    _checar(isinstance(ab_esq, bool) and isinstance(dob_ini, bool), "lado/giro deve ser bool")
    fab = None
    if fabrica is not None:
        _checar(isinstance(fabrica, (tuple, list)) and len(fabrica) == 2, "fábrica inválida")
        fab = (_txt(fabrica[0], "nome da fábrica"), _txt(fabrica[1], "material", vazio_ok=True) or None)
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        _checar(round(l * k, 6) > 0 and round(a * k, 6) > 0, "dimensão some na unidade do arquivo")
        w = _ent(f, geo.parede, ("IfcWall", "IfcWallStandardCase"), "parede")
        mot_w, base = P._base_parede(f, w)
        _checar(mot_w is None, f"parede travada: {mot_w}")
        n = _nivel_da_parede(w)
        _checar_limites_e_vaos(f, w, base, pos_m, l, a, peit)
        tp = None
        if geo.tipo is not None:
            tp = _ent(f, geo.tipo, (_cls_tipo(f, cat),), "tipo")
            info = _ler_tipo_info(f, tp)
            _checar(info is not None and info.editavel, "tipo inválido")
            _checar(abs(info.largura - l) <= 1e-6 and abs(info.altura - a) <= 1e-6, "tipo incompatível")
        else:
            for t_i in listar_tipos(f, cat):
                if t_i.editavel and abs(t_i.largura - l) <= 1e-6 and abs(t_i.altura - a) <= 1e-6:
                    tp = f.by_guid(t_i.guid)
                    break
            if tp is None:
                _checar(fab is not None, "sem tipo compatível nem fábrica")
                existente = next((t for t in f.by_type(_cls_tipo(f, cat)) if (t.Name or "").strip() == fab[0]), None)
                if existente is not None:
                    info = _ler_tipo_info(f, existente)
                    _checar(info is not None and info.editavel and abs(info.largura - l) <= 1e-6 and abs(info.altura - a) <= 1e-6,
                            "nome da fábrica já usado por outro tipo")
                    tp = existente
        rot = "Criar porta" if cat == "porta" else "Criar janela"
        with historico.transacao(esc, rotulo=rot) as t:
            tp = tp or _novo_tipo(f, cat, fab[0], l, a, fab[1])
            op = f.create_entity("IfcOpeningElement", GlobalId=ifcopenshell.guid.new(), Name=f"Vão {tp.Name}", **V._kw(f))
            _gravar_vao(f, op, w, base, pos_m, l, a, peit)
            P._rel(f, "IfcRelVoidsElement", RelatingBuildingElement=w, RelatedOpeningElement=op)
            elem = f.create_entity(_cls_inst(cat), GlobalId=ifcopenshell.guid.new(), Name=tp.Name, **V._kw(f))
            _gravar_esquadria(f, elem, op, cat, base, l, a, ab_esq, dob_ini)
            _set_pset_inst(f, elem, ab_esq, dob_ini)
            P._rel(f, "IfcRelFillsElement", RelatingOpeningElement=op, RelatedBuildingElement=elem)
            P._vincular(f, elem, tp)
            if n.ContainsElements:
                n.ContainsElements[0].RelatedElements = (*n.ContainsElements[0].RelatedElements, elem)
            else:
                P._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[elem], RelatingStructure=n)
            _seguir_rodapes(f, t.lado)
        return elem.GlobalId


def mudar(sessao, historico, guid, *, tipo=None, peitoril=None, pos_m=None, abrir_esquerda=None, dobradica_inicio=None, fabrica=None):
    """fabrica=(nome, largura, altura, material): cria o tipo e troca no mesmo passo."""
    if abrir_esquerda is not None:
        _checar(isinstance(abrir_esquerda, bool), "abrir_esquerda deve ser bool")
    if dobradica_inicio is not None:
        _checar(isinstance(dobradica_inicio, bool), "dobradica_inicio deve ser bool")
    p_in = _num(pos_m, "pos_m") if pos_m is not None else None
    peit_in = _num(peitoril, "peitoril") if peitoril is not None else None
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        mot, d = _analisar(f, guid)
        _checar(mot is None, f"esquadria travada: {mot}")
        cat, e, op, w, base, s0, s1, peit0, alt0, ab0, dob0, tp_g0 = d
        pos0, larg0 = (s0 + s1) / 2.0, s1 - s0
        tp_novo = None
        larg1, alt1 = larg0, alt0
        if tipo is not None:
            tp_novo = _ent(f, tipo, (_cls_tipo(f, cat),), "tipo")
            info = _ler_tipo_info(f, tp_novo)
            _checar(info is not None and info.editavel, "tipo inválido")
            larg1, alt1 = info.largura, info.altura
        elif fabrica is not None:
            _checar(all((t.Name or "").strip() != fabrica[0] for t in f.by_type(_cls_tipo(f, cat))), "nome repetido")
            larg1, alt1 = _validar_dims(fabrica[1], fabrica[2])
        pos1 = pos0 if p_in is None else p_in
        peit1 = peit0 if peit_in is None else peit_in
        ab1 = ab0 if abrir_esquerda is None else abrir_esquerda
        dob1 = dob0 if dobradica_inicio is None else dobradica_inicio
        sem_mud = (
            (tipo is None or tipo == tp_g0) and fabrica is None
            and abs(pos1 - pos0) <= 1e-6 and abs(larg1 - larg0) <= 1e-6
            and abs(alt1 - alt0) <= 1e-6 and abs(peit1 - peit0) <= 1e-6
            and ab1 == ab0 and dob1 == dob0
        )
        if sem_mud:
            return None
        if desenho_proprio(e):  # redesenhar apagaria o desenho importado
            _checar((tipo is None or tipo == tp_g0) and fabrica is None and abs(larg1 - larg0) <= 1e-6
                    and abs(alt1 - alt0) <= 1e-6 and ab1 == ab0 and dob1 == dob0, PROPRIO)
        _checar_limites_e_vaos(f, w, base, pos1, larg1, alt1, peit1, ignorar_ops=(op.GlobalId,))
        rot = "Editar porta" if cat == "porta" else "Editar janela"
        with historico.transacao(esc, rotulo=rot) as t:
            if tipo is None and fabrica is not None:
                tp_novo = _novo_tipo(f, cat, fabrica[0], larg1, alt1, fabrica[3])
            if tp_novo is not None and tp_novo.GlobalId != tp_g0:
                _ligar_tipo(f, e, op, tp_novo)
            _regravar_par(f, e, op, w, base, cat, pos1, larg1, alt1, peit1, ab1, dob1)
            _seguir_rodapes(f, t.lado)
        return t.resumo


def _eixo_mundo_parede(base):
    Mw = base[5]
    vx, vy = float(Mw[0, 0]), float(Mw[1, 0])
    n = math.hypot(vx, vy)
    return (vx / n, vy / n)


def deslizar(sessao, historico, guid, pos_m):
    p_in = _num(pos_m, "pos_m")
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        mot, d = _analisar(f, guid)
        _checar(mot is None, f"esquadria travada: {mot}")
        _cat, _e, op, w, base, s0, s1, peit, alt, *_ = d
        pos0, larg = (s0 + s1) / 2.0, s1 - s0
        ds = p_in - pos0
        if abs(ds) <= 1e-9:
            return None
        _checar_limites_e_vaos(f, w, base, p_in, larg, alt, peit, ignorar_ops=(op.GlobalId,))
        ux, uy = _eixo_mundo_parede(base)
        with historico.transacao(esc, rotulo="Mover") as t:
            N._mover(f, [op.GlobalId], (ux * ds * k, uy * ds * k, 0.0))
            _seguir_rodapes(f, t.lado)
        return t.resumo


def _nome_copia(f, cls, antigo, novo):
    nomes = {(t.Name or "").strip() for t in f.by_type(cls)}
    base = f"{antigo} (dimensão antiga)"
    if base not in nomes and base != novo:
        return base
    i = 2
    while f"{base} {i}" in nomes or f"{base} {i}" == novo:
        i += 1
    return f"{base} {i}"


def editar_tipo(sessao, historico, tipo, *, nome=None, largura=None, altura=None, material=_MANTER, continuar_travadas=False):
    _checar(isinstance(continuar_travadas, bool), "continuar_travadas inválido")
    nome_in = _txt(nome, "nome") if nome is not None else None
    l_in = _num(largura, "largura") if largura is not None else None
    a_in = _num(altura, "altura") if altura is not None else None
    if l_in is not None:
        _checar(LARGURA_LIM[0] <= l_in <= LARGURA_LIM[1], "largura fora da faixa")
    if a_in is not None:
        _checar(ALTURA_LIM[0] <= a_in <= ALTURA_LIM[1], "altura fora da faixa")
    mat_in = _MANTER if material is _MANTER else ("" if material is None else _txt(material, "material", vazio_ok=True))
    with sessao.escrever(espera=0.2) as esc:
        f, k = esc.arquivo, P._k(esc.arquivo)
        tp = _ent(f, tipo, ("IfcDoorType", "IfcWindowType", "IfcDoorStyle", "IfcWindowStyle"), "tipo")
        info = _ler_tipo_info(f, tp)
        _checar(info is not None and info.editavel, "tipo inválido")
        cat = info.categoria
        antigo = (tp.Name or "").strip()
        nome1 = antigo if nome_in is None else nome_in
        l1 = info.largura if l_in is None else l_in
        a1 = info.altura if a_in is None else a_in
        mat1 = info.material if mat_in is _MANTER else (mat_in or None)
        mud_nome = nome1 != antigo
        if mud_nome:
            nomes = {(t.Name or "").strip() for t in f.by_type(_cls_tipo(f, cat)) if t != tp}
            _checar(nome1 not in nomes, "nome repetido")
        mud_dim = abs(l1 - info.largura) > 1e-6 or abs(a1 - info.altura) > 1e-6
        mud_mat = mat1 != info.material
        if not (mud_nome or mud_dim or mud_mat):
            return None
        if mud_dim:
            _checar(round(l1 * k, 6) > 0 and round(a1 * k, 6) > 0, "dimensão some na unidade do arquivo")
        rels = [r for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp]
        donos = list(dict.fromkeys(o for r in rels for o in (r.RelatedObjects or ())))
        eds, trav = [], []
        if mud_dim:
            por_parede = {}
            for o in donos:
                mot, d = _analisar(f, o.GlobalId)
                if mot is not None or desenho_proprio(o):
                    trav.append(o)
                else:
                    eds.append(d)
                    por_parede.setdefault(d[3].GlobalId, []).append(d)
            if trav and not continuar_travadas:
                raise TipoComTravadas(sorted(o.GlobalId for o in trav))
            for itens_w in por_parede.values():
                w, base = itens_w[0][3], itens_w[0][4]
                ign = tuple(d[2].GlobalId for d in itens_w)
                novos_int = []
                for d in itens_w:
                    pos_m = (d[5] + d[6]) / 2.0
                    _checar_limites_e_vaos(f, w, base, pos_m, l1, a1, d[7], ignorar_ops=ign, outros_novos=novos_int)
                    novos_int.append((pos_m - l1 / 2.0, pos_m + l1 / 2.0))
        rot = "Editar tipo de porta" if cat == "porta" else "Editar tipo de janela"
        with historico.transacao(esc, rotulo=rot) as t:
            velho = tp.Name
            if trav:
                # a cópia parte do nome novo, para nada ficar com o antigo
                cp = _novo_tipo(f, cat, _nome_copia(f, _cls_tipo(f, cat), nome1, nome1), info.largura, info.altura, info.material)
                for o in trav:
                    P._vincular(f, o, cp)
                if mud_nome:
                    P.seguir_nome_do_tipo(f, cp, velho)
            tp.Name = nome1
            P.seguir_nome_do_tipo(f, tp, velho)
            if mud_dim:
                ps = _pset_de(tp)
                if ps is not None:
                    vals = {"Largura": round(l1 * k, 6), "Altura": round(a1 * k, 6)}
                    if len(f.get_inverse(ps)) > 1:
                        novas_props = []
                        for pr in ps.HasProperties or ():
                            if pr.Name in vals:
                                novas_props.append(f.createIfcPropertySingleValue(
                                    pr.Name, None, f.createIfcPositiveLengthMeasure(vals[pr.Name]), None))
                            else:
                                novas_props.append(pr)
                        ps_novo = P._rel(f, "IfcPropertySet", Name=_PSET, HasProperties=novas_props)
                        tp.HasPropertySets = [ps_novo if x == ps else x for x in (tp.HasPropertySets or ())]
                    else:
                        novas_props = []
                        trocou = False
                        for pr in ps.HasProperties or ():
                            if pr.Name in vals:
                                if len(f.get_inverse(pr)) > 1:
                                    novas_props.append(f.createIfcPropertySingleValue(
                                        pr.Name, None, f.createIfcPositiveLengthMeasure(vals[pr.Name]), None))
                                    trocou = True
                                else:
                                    pr.NominalValue = f.createIfcPositiveLengthMeasure(vals[pr.Name])
                                    novas_props.append(pr)
                            else:
                                novas_props.append(pr)
                        if trocou:
                            ps.HasProperties = novas_props
            if mud_mat:
                _set_material_tipo(f, tp, mat1)
            for d in eds:
                c_i, e_i, op_i, w_i, base_i, s0, s1, peit_i, _alt_i, ab_i, dob_i, _ = d
                _regravar_par(f, e_i, op_i, w_i, base_i, c_i, (s0 + s1) / 2.0, l1, a1, peit_i, ab_i, dob_i)
            _seguir_rodapes(f, t.lado)
        return t.resumo
