# SPDX-License-Identifier: AGPL-3.0-or-later
"""Desenho 2D da vista no IFC: linha de detalhe e área preenchida (F2-S11). Sem Qt.

1 desenho = 1 `IfcAnnotation` (LINEWORK ou FILL_AREA), posicionado em relação à vista, no grupo DRAWING e no
pavimento dela. Pontos (u, v) em metros na API e na unidade do arquivo no IFC. O pset `OBIM_Drawing2D` diz que o
desenho é nosso e guarda o tipo; o estilo IFC gravado é só para os outros programas."""
import math
from collections import namedtuple

import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.unit as UU

from openbim_app import vistas_ifc as V

Desenho = namedtuple("Desenho", "guid classe pontos tipo contorno")
PSET = "OBIM_Drawing2D"
# tipo: (espessura no papel em mm, traço e vão em mm)
LINHAS = {"fina": (.13, None), "media": (.25, None), "grossa": (.50, None), "tracejada": (.25, (3.0, 1.5))}
# hachura: (ângulos em graus, espaçamento no papel em mm)
_HACHURAS = {"linhas_45": ((45,), 4.0), "alvenaria": ((45,), 2.5), "concreto": ((45,), 3.0),
             "madeira": ((0,), 4.0), "isolante": ((135,), 3.0), "solo": ((45, 135), 4.0)}
_CORES = {"solido": .6, "mascara": 1.0}  # tom de cinza
PREENCHIMENTOS = ("solido", *_HACHURAS, "mascara")
_CLASSE = {"linha": "LINEWORK", "area": "FILL_AREA"}


class DesenhoInvalido(ValueError):
    """Geometria ou tipo recusado."""


def _pontos(pontos, area):
    try:
        pts = [(float(u), float(v)) for u, v in pontos]
    except (TypeError, ValueError):
        raise DesenhoInvalido("pontos inválidos") from None
    if len(pts) < (3 if area else 2) or not all(math.isfinite(x) and abs(x) <= 1e6 for p in pts for x in p):
        raise DesenhoInvalido("poucos pontos ou valor fora do limite")
    pares = ((p, q) for i, p in enumerate(pts) for q in pts[i + 1:]) if area else zip(pts, pts[1:])
    if any(math.dist(p, q) < 1e-6 for p, q in pares):
        raise DesenhoInvalido("ponto repetido")
    if area:
        from shapely.geometry import Polygon  # como em pisos.py: só quando precisa
        anel = Polygon(pts)
        if not anel.is_valid or anel.area < 1e-8:
            raise DesenhoInvalido("contorno cruzado ou área zero")
    return pts


def criar_linha(sessao, historico, vista, pontos, tipo):
    if tipo not in LINHAS:
        raise DesenhoInvalido(f"tipo de linha desconhecido: {tipo!r}")
    return _criar(sessao, historico, vista, _pontos(pontos, False), "linha", tipo, None)


def criar_area(sessao, historico, vista, pontos, preenchimento, contorno):
    if preenchimento not in PREENCHIMENTOS or (contorno != "sem" and contorno not in LINHAS):
        raise DesenhoInvalido(f"preenchimento ou contorno desconhecido: {preenchimento!r}, {contorno!r}")
    return _criar(sessao, historico, vista, _pontos(pontos, True), "area", preenchimento, contorno)


def _criar(sessao, historico, vista, pts, classe, tipo, contorno):
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        a = V._anotacao(f, vista)
        # shortcut: vista importada sem grupo DRAWING é recusada; criar o grupo se algum arquivo real precisar
        rel = next((r for r in a.HasAssignments if r.is_a("IfcRelAssignsToGroup")
                    and r.RelatingGroup.ObjectType == "DRAWING"), None)
        if rel is None:
            raise DesenhoInvalido("vista sem grupo DRAWING: não dá para desenhar nela")
        with historico.transacao(esc, rotulo="Criar linha" if classe == "linha" else "Criar área"):
            d = _gravar(f, a, pts, classe, tipo, contorno)
            rel.RelatedObjects = (*rel.RelatedObjects, d)
            for r in a.ContainedInStructure:
                r.RelatedElements = (*r.RelatedElements, d)
        return d.GlobalId


def _gravar(f, vista, pts, classe, tipo, contorno):
    k, kw = 1.0 / UU.calculate_unit_scale(f), V._kw(f)
    d = f.create_entity("IfcAnnotation", GlobalId=ifcopenshell.guid.new(), ObjectType=_CLASSE[classe], **kw)
    if f.schema.startswith("IFC4X3"):
        d.PredefinedType = "USERDEFINED"
    origem = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None)
    d.ObjectPlacement = f.createIfcLocalPlacement(vista.ObjectPlacement, origem)
    nos = [f.createIfcCartesianPoint((u * k, v * k)) for u, v in pts]
    if classe == "area":
        nos.append(nos[0])
    linha = item = f.createIfcPolyline(nos)
    if classe == "area":
        item = f.create_entity("IfcAnnotationFillArea", OuterBoundary=linha)
        _estilizar(f, item, _preenchimento(f, tipo, k), area=True)
    estilo = tipo if classe == "linha" else contorno
    if estilo != "sem":
        _estilizar(f, linha, _curva(f, estilo, k))
    forma = f.create_entity("IfcShapeRepresentation", ContextOfItems=V._contexto(f), RepresentationIdentifier="Annotation",
                            RepresentationType="Curve2D" if classe == "linha" else "Annotation2D", Items=[item])
    d.Representation = f.create_entity("IfcProductDefinitionShape", Representations=[forma])
    valores = {"Type": tipo} if classe == "linha" else {"Type": tipo, "Outline": contorno}
    props = [f.create_entity("IfcPropertySingleValue", Name=n, NominalValue=f.createIfcLabel(v)) for n, v in valores.items()]
    ps = f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name=PSET, HasProperties=props, **kw)
    f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[d],
                    RelatingPropertyDefinition=ps, **kw)
    return d


def _cor(f, tom):
    return f.create_entity("IfcColourRgb", Red=tom, Green=tom, Blue=tom)


def _curva(f, tipo, k):
    mm, traco = LINHAS[tipo]
    fonte = None
    if traco:
        padrao = f.create_entity("IfcCurveStyleFontPattern", VisibleSegmentLength=traco[0] * k / 1000,
                                 InvisibleSegmentLength=traco[1] * k / 1000)
        fonte = f.create_entity("IfcCurveStyleFont", PatternList=[padrao])
    return f.create_entity("IfcCurveStyle", CurveFont=fonte, CurveColour=_cor(f, 0.0),
                           CurveWidth=f.createIfcPositiveLengthMeasure(mm * k / 1000))


def _preenchimento(f, tipo, k):
    if tipo in _CORES:
        itens = [_cor(f, _CORES[tipo])]
    else:
        angulos, mm = _HACHURAS[tipo]
        rad = UU.calculate_unit_scale(f, "PLANEANGLEUNIT")
        itens = [f.create_entity("IfcFillAreaStyleHatching", HatchLineAppearance=_curva(f, "fina", k),
                                 StartOfNextHatchLine=f.createIfcPositiveLengthMeasure(mm * k / 1000),
                                 HatchLineAngle=math.radians(g) / rad) for g in angulos]
    return f.create_entity("IfcFillAreaStyle", Name=tipo, FillStyles=itens)


def _estilizar(f, item, estilo, area=False):
    if f.schema == "IFC2X3":
        atrib = f.create_entity("IfcPresentationStyleAssignment", Styles=[estilo])
        f.create_entity("IfcAnnotationFillAreaOccurrence" if area else "IfcStyledItem", Item=item, Styles=[atrib])
    else:
        f.create_entity("IfcStyledItem", Item=item, Styles=[estilo])


def _ler(d, k):
    ps = UE.get_psets(d).get(PSET)
    classe = next((c for c, n in _CLASSE.items() if n == d.ObjectType), None)
    if ps is None or classe is None or d.Representation is None:
        return None
    item = d.Representation.Representations[0].Items[0]
    if classe == "area":
        item = item.OuterBoundary
    pts = tuple((float(p.Coordinates[0]) / k, float(p.Coordinates[1]) / k) for p in item.Points)
    tipo = ps.get("Type")
    if classe == "linha":
        return Desenho(d.GlobalId, classe, pts, tipo if tipo in LINHAS else "media", None)
    contorno = ps.get("Outline")
    if contorno != "sem" and contorno not in LINHAS:
        contorno = "media"
    if tipo not in PREENCHIMENTOS:
        tipo, contorno = "sem", "media" if contorno == "sem" else contorno
    return Desenho(d.GlobalId, classe, pts[:-1], tipo, contorno)


def ler_desenhos(arquivo, vista):
    """Desenhos nossos da vista, na ordem de criação."""
    a, k = V._anotacao(arquivo, vista), 1.0 / UU.calculate_unit_scale(arquivo)
    membros = {o for r in a.HasAssignments if r.is_a("IfcRelAssignsToGroup") and r.RelatingGroup.ObjectType == "DRAWING"
               for g in r.RelatingGroup.IsGroupedBy for o in g.RelatedObjects if o.is_a("IfcAnnotation")}
    return [x for x in (_ler(o, k) for o in sorted(membros, key=lambda o: o.id())) if x is not None]
