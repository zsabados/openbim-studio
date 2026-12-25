# SPDX-License-Identifier: AGPL-3.0-or-later
"""Desenho 2D da vista no IFC: linha de detalhe e área preenchida (F2-S11). Sem Qt.

1 desenho = 1 `IfcAnnotation` (LINEWORK ou FILL_AREA), posicionado em relação à vista, no grupo DRAWING e no
pavimento dela. Pontos (u, v) em metros na API e na unidade do arquivo no IFC. O pset `OBIM_Drawing2D` diz que o
desenho é nosso e guarda o tipo; o estilo IFC gravado é só para os outros programas."""
import logging
import math
import threading
import time
from collections import namedtuple

import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.unit as UU

from openbim_app import vistas_ifc as V

log = logging.getLogger("openbim.desenho2d")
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
    _dar_pset(f, d, [_prop(f, n, v) for n, v in valores.items()])
    return d


def _prop(f, nome, valor):
    return f.create_entity("IfcPropertySingleValue", Name=nome, NominalValue=f.createIfcLabel(valor))


def _dar_pset(f, d, props):
    kw = V._kw(f)
    ps = f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name=PSET, HasProperties=props, **kw)
    f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[d],
                    RelatingPropertyDefinition=ps, **kw)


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


def _rel_pset(d):
    return next((r for r in d.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")
                 and getattr(r.RelatingPropertyDefinition, "Name", None) == PSET), None)


def eh_desenho(o):
    """É nosso (tem o pset), mesmo que a geometria não se leia."""
    return o.is_a("IfcAnnotation") and _rel_pset(o) is not None


def ceder(itens, lote=64):
    """Devolve os itens; fora da thread da tela dorme 1 ms a cada `lote`, para a tela pegar o GIL."""
    # shortcut: só cede entre itens; se uma leitura única passar de ~30 ms, ler em outro processo
    for i, x in enumerate(itens, 1):
        yield x
        if i % lote == 0 and threading.current_thread() is not threading.main_thread():
            time.sleep(0.001)


def desenhos_da_vista(a):
    """Anotações nossas do grupo DRAWING da vista `a` (entidade), na ordem de criação."""
    membros = {o for r in a.HasAssignments if r.is_a("IfcRelAssignsToGroup") and r.RelatingGroup.ObjectType == "DRAWING"
               for g in r.RelatingGroup.IsGroupedBy for o in ceder(g.RelatedObjects) if eh_desenho(o)}
    return sorted(membros, key=lambda o: o.id())


def _itens(d, classe):  # (IfcAnnotationFillArea ou None, IfcPolyline); ValueError se não se lê
    reps = d.Representation.Representations if d.Representation else ()
    itens = reps[0].Items if reps else ()
    item, area = itens[0] if itens else None, None
    if classe == "area" and item is not None and item.is_a("IfcAnnotationFillArea"):
        area, item = item, item.OuterBoundary
    if item is None or not item.is_a("IfcPolyline") or (classe == "area") != (area is not None):
        raise ValueError("geometria do desenho 2D não se lê")
    return area, item


def _ler(d, k):
    """Desenho nosso lido; None se não é nosso; ValueError se é nosso e não se lê."""
    rel = _rel_pset(d) if d.is_a("IfcAnnotation") else None
    classe = next((c for c, n in _CLASSE.items() if rel is not None and n == d.ObjectType), None)
    if classe is None:
        return None
    ps = {p.Name: getattr(getattr(p, "NominalValue", None), "wrappedValue", None)  # get_psets custa 3x isto
          for p in getattr(rel.RelatingPropertyDefinition, "HasProperties", None) or ()}
    try:
        pts = tuple((float(p.Coordinates[0]) / k, float(p.Coordinates[1]) / k) for p in _itens(d, classe)[1].Points)
    except (IndexError, TypeError):
        pts = ()
    if len(pts) < (4 if classe == "area" else 2):  # a área repete o 1º ponto
        raise ValueError("geometria do desenho 2D não se lê")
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
    """Desenhos nossos da vista, na ordem de criação. O que não se lê é pulado, com aviso."""
    a, k = V._anotacao(arquivo, vista), 1.0 / UU.calculate_unit_scale(arquivo)
    saida = []
    for o in ceder(desenhos_da_vista(a)):
        try:
            x = _ler(o, k)
        except ValueError:
            log.warning("Desenho 2D pulado, geometria não se lê: %s", o.GlobalId)
            continue
        if x is not None:
            saida.append(x)
    return saida


# ---- edição ----
def _abrir(f, guids):
    """[(anotação, Desenho)] sem repetir; recusa tudo se algum id não é desenho nosso legível."""
    k, saida = 1.0 / UU.calculate_unit_scale(f), []
    for g in dict.fromkeys(guids):
        try:
            d = f.by_guid(g)
            x = _ler(d, k)
        except (RuntimeError, ValueError):
            x = None
        if x is None:
            raise DesenhoInvalido(f"não é um desenho 2D: {g!r}")
        saida.append((d, x))
    return saida


def _somar(x, vetor):
    """(vetor, pontos deslocados) validados; (None, pontos) se o vetor é nulo."""
    try:
        du, dv = (float(c) for c in vetor)
    except (TypeError, ValueError):
        raise DesenhoInvalido("vetor inválido") from None
    pts = _pontos([(u + du, v + dv) for u, v in x.pontos], x.classe == "area")
    return ((du, dv) if math.hypot(du, dv) > 1e-9 else None), pts


def _repontar(f, d, classe, mudar):
    """`mudar(lista de nós sem o fecho)` devolve a nova; nunca altera um ponto no lugar (pode ser dividido)."""
    # shortcut: a polilinha em si dividida entre desenhos mudaria os dois; duplicá-la se algum arquivo real fizer isso
    linha = _itens(d, classe)[1]
    velhos = {p.id(): p for p in linha.Points}
    nos = list(linha.Points)
    if classe == "area":
        nos = mudar(nos[:-1])
        nos.append(nos[0])
    else:
        nos = mudar(nos)
    linha.Points = nos
    for i, p in velhos.items():
        if i not in {n.id() for n in nos} and not f.get_total_inverses(p):
            f.remove(p)


def _ponto(f, no, du, dv):
    return f.createIfcCartesianPoint((float(no.Coordinates[0]) + du, float(no.Coordinates[1]) + dv))


def mover_desenhos(sessao, historico, guids, vetor):
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        alvos = _abrir(f, guids)
        passos = [(d, x, _somar(x, vetor)[0]) for d, x in alvos]
        if not passos or passos[0][2] is None:
            return None
        k = 1.0 / UU.calculate_unit_scale(f)
        with historico.transacao(esc, rotulo="Mover desenho") as t:
            for d, x, (du, dv) in passos:
                _repontar(f, d, x.classe, lambda nos: [_ponto(f, n, du * k, dv * k) for n in nos])
    return t.resumo


def juntos(pontos, classe, indice):
    """Índices que andam com o vértice: na linha fechada, as duas pontas vão juntas."""
    pontas = (0, len(pontos) - 1)
    fechada = classe == "linha" and math.dist(pontos[0], pontos[-1]) < 1e-6
    return pontas if fechada and indice in pontas else (indice,)


def mover_vertice(sessao, historico, guid, indice, ponto):
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        [(d, x)] = _abrir(f, [guid])
        if type(indice) is not int or not 0 <= indice < len(x.pontos):
            raise DesenhoInvalido(f"vértice inexistente: {indice!r}")
        pts, ids = list(x.pontos), juntos(x.pontos, x.classe, indice)
        for i in ids:
            pts[i] = ponto
        pts = _pontos(pts, x.classe == "area")
        if math.dist(pts[indice], x.pontos[indice]) <= 1e-9:
            return None
        k = 1.0 / UU.calculate_unit_scale(f)
        novo = (pts[indice][0] * k, pts[indice][1] * k)
        with historico.transacao(esc, rotulo="Mover vértice") as t:
            p = f.createIfcCartesianPoint(novo)
            _repontar(f, d, x.classe, lambda nos: [p if i in ids else n for i, n in enumerate(nos)])
    return t.resumo


def copiar_desenhos(sessao, historico, guids, vetor):
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        passos = [(d, x, _somar(x, vetor)[0]) for d, x in _abrir(f, guids)]
        if not passos or passos[0][2] is None:
            return ()
        k, novos = 1.0 / UU.calculate_unit_scale(f), []
        with historico.transacao(esc, rotulo="Copiar desenho"):
            for d, x, (du, dv) in passos:
                n = _clonar(f, d, x.classe)
                _repontar(f, n, x.classe, lambda nos: [_ponto(f, p, du * k, dv * k) for p in nos])
                novos.append(n)
            for rel, attr in {(r, a) for d, *_ in passos for r, a in _relacoes(d)}:
                antes = getattr(rel, attr)
                setattr(rel, attr, (*antes, *(n for (d, *_), n in zip(passos, novos) if d in antes)))
        return tuple(n.GlobalId for n in novos)


def _relacoes(d):  # grupo e pavimento do desenho
    yield from ((r, "RelatedObjects") for r in d.HasAssignments if r.is_a("IfcRelAssignsToGroup"))
    yield from ((r, "RelatedElements") for r in d.ContainedInStructure)


def _clonar(f, d, classe):  # copia o que está gravado (inclusive tipo que não conhecemos); estilos IFC são divididos, nunca editados
    n = UE.copy(f, d)
    p = d.ObjectPlacement
    n.ObjectPlacement = f.createIfcLocalPlacement(p.PlacementRelTo, p.RelativePlacement)
    n.Representation = UE.copy_deep(f, d.Representation, exclude=["IfcGeometricRepresentationContext"])
    for velho, novo in zip(_itens(d, classe), _itens(n, classe)):
        for s in [i for i in f.get_inverse(velho) if i.is_a("IfcStyledItem")] if velho is not None else ():
            f.create_entity(s.is_a(), Item=novo, Styles=s.Styles)
    _dar_pset(f, n, [UE.copy(f, q) for q in _rel_pset(d).RelatingPropertyDefinition.HasProperties])
    return n


def _despir(f, item):  # tira o estilo IFC do item; o que outro desenho usa fica
    for s in [i for i in f.get_inverse(item) if i.is_a("IfcStyledItem")]:
        _tirar_estilo(f, s)


def _tirar_estilo(f, s):
    estilos = s.Styles
    f.remove(s)
    for e in estilos:
        UE.remove_deep2(f, e)


def apagar_desenhos(sessao, historico, guids):
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        alvos = _abrir(f, guids)
        if not alvos:
            return None
        with historico.transacao(esc, rotulo="Apagar desenho") as t:
            remover(f, [d for d, _ in alvos])
    return t.resumo


def remover(f, desenhos):
    """Apaga as anotações (mesmo ilegíveis) sem deixar ponto, estilo ou pset solto. Só dentro de transação."""
    fora = set(desenhos)
    rels = {r for d in desenhos for r in f.get_inverse(d) if r.is_a("IfcRelationship")}
    for r in rels:  # uma edição por relação, não por desenho: o histórico guarda a lista inteira a cada uma
        for i, v in enumerate(r):
            if isinstance(v, tuple) and fora.intersection(v):
                resto = [o for o in v if o not in fora]
                if resto:
                    r[i] = resto
                else:
                    ps = r.RelatingPropertyDefinition if r.is_a("IfcRelDefinesByProperties") else None
                    f.remove(r)
                    if ps is not None:
                        UE.remove_deep2(f, ps)
                break
    for d in desenhos:
        for rep in d.Representation.Representations if d.Representation else ():
            for item in rep.Items or ():
                dentro = f.traverse(item)  # estilo que já está dentro do item sai com o remove_deep2
                soltos = {s for e in dentro if len([i for i in f.get_inverse(e) if not i.is_a("IfcStyledItem")]) <= 1  # item dividido mantém o estilo
                          for s in f.get_inverse(e) if s.is_a("IfcStyledItem") and s not in dentro}
                for s in soltos:
                    _tirar_estilo(f, s)
        UE.remove_deep2(f, d)


def trocar_linha(sessao, historico, guids, tipo):
    if tipo not in LINHAS:
        raise DesenhoInvalido(f"tipo de linha desconhecido: {tipo!r}")
    return _trocar(sessao, historico, guids, "linha", tipo, None)


def trocar_area(sessao, historico, guids, preenchimento=None, contorno=None):
    if (preenchimento is not None and preenchimento not in PREENCHIMENTOS) \
            or (contorno is not None and contorno != "sem" and contorno not in LINHAS):
        raise DesenhoInvalido(f"preenchimento ou contorno desconhecido: {preenchimento!r}, {contorno!r}")
    return _trocar(sessao, historico, guids, "area", preenchimento, contorno)


def _trocar(sessao, historico, guids, classe, tipo, contorno):
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        passos = []
        for d, x in _abrir(f, guids):
            if x.classe != classe:
                raise DesenhoInvalido(f"não é {classe}: {x.guid}")
            muda = {n: v for n, v, atual in (("Type", tipo, x.tipo), ("Outline", contorno, x.contorno))
                    if v is not None and v != atual}
            if muda:
                passos.append((d, muda))
        if not passos:
            return None
        k = 1.0 / UU.calculate_unit_scale(f)
        with historico.transacao(esc, rotulo="Trocar tipo") as t:
            for d, muda in passos:
                area, linha = _itens(d, classe)
                if classe == "area" and "Type" in muda:
                    _despir(f, area)
                    _estilizar(f, area, _preenchimento(f, muda["Type"], k), area=True)
                estilo = muda.get("Type" if classe == "linha" else "Outline")
                if estilo is not None:
                    _despir(f, linha)
                    if estilo != "sem":
                        _estilizar(f, linha, _curva(f, estilo, k))
                _definir(f, d, muda)
    return t.resumo


def _definir(f, d, valores):  # edita o pset no lugar; dividido com outro desenho, este ganha o seu
    rel = _rel_pset(d)
    ps = rel.RelatingPropertyDefinition
    velhas = list(ps.HasProperties)
    novas = [_prop(f, p.Name, valores[p.Name]) if p.Name in valores else p for p in velhas]
    novas += [_prop(f, n, v) for n, v in valores.items() if n not in {p.Name for p in velhas}]
    if len(rel.RelatedObjects) > 1 or len([i for i in f.get_inverse(ps) if i.is_a("IfcRelDefinesByProperties")]) > 1:
        resto = [o for o in rel.RelatedObjects if o != d]
        if resto:
            rel.RelatedObjects = resto
        else:
            f.remove(rel)
        _dar_pset(f, d, novas)
        return
    ps.HasProperties = novas
    for p in velhas:
        if not f.get_total_inverses(p):
            f.remove(p)
