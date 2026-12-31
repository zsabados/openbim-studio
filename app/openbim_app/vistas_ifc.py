# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vista e prancha dentro do IFC (ADR-003 §3, §5 e §8). Sem Qt, sem o `obimcore`.

Vista = `IfcAnnotation` (ObjectType "DRAWING") com volume CSG, pset `EPset_Drawing`, grupo e documento com uma
`IfcDocumentReference`; prancha = `IfcDocumentInformation` (Scope "SHEET") com referências LAYOUT, TITLEBLOCK e
DRAWING. Escrita só dentro de `Historico.transacao` (o `transacao` recusa fora); leitura aceita o arquivo cru.
IFC2X3 reaproveita o primeiro `IfcOwnerHistory` e usa `DocumentId`/`ItemReference`; IFC4/4X3 usam
`Identification`/`Description`. Funções não decidem esquema por conta própria: leem o do arquivo."""
import math
import re
import unicodedata
from typing import NamedTuple

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as UP
import ifcopenshell.util.unit as UU
import numpy as np

from openbim_app.camera_3d import EstadoCamera


class VistaInexistente(KeyError):
    """Não existe `IfcAnnotation` "DRAWING" com esse GlobalId."""


class PranchaInexistente(KeyError):
    """Não existe documento "SHEET" com esse número."""


class IdentificacaoRepetida(ValueError):
    """Já existe prancha com esse número (ou duas, o que também é repetição)."""


class IdentificacaoInvalida(ValueError):
    """Número de prancha vazio ou com espaço nas pontas."""


class PranchaAmbigua(ValueError):
    """Duas ou mais pranchas com o mesmo número; o módulo não escolhe."""


_TIPO = {"PLANTA": "PLAN_VIEW", "CORTE": "SECTION_VIEW", "FORRO": "REFLECTED_PLAN_VIEW", "3D": "MODEL_VIEW"}
_CAMPOS_CAMERA = ("CameraDistance", "CameraAzimuth", "CameraElevation", "CameraFov")
_VIEW = {v: k for k, v in _TIPO.items()}


def _e2x3(ifc):
    return ifc.schema == "IFC2X3"


def _kw(ifc):  # IFC2X3 exige OwnerHistory nos IfcRoot; reaproveita o primeiro
    if not _e2x3(ifc):
        return {}
    oh = ifc.by_type("IfcOwnerHistory")
    if not oh:
        raise ValueError("IFC2X3 sem IfcOwnerHistory: não dá para gravar vista ou prancha")
    return {"OwnerHistory": oh[0]}


def _pranchas(ifc):
    return [d for d in ifc.by_type("IfcDocumentInformation") if d.Scope == "SHEET"]


def _numero(ifc, d):
    return d.DocumentId if _e2x3(ifc) else d.Identification


def _refs(ifc, d):
    return list(d.DocumentReferences or ()) if _e2x3(ifc) else list(d.HasDocumentReferences or ())


def _doc_da_ref(ifc, r):
    if _e2x3(ifc):
        return r.ReferenceToDocument[0] if r.ReferenceToDocument else None
    return r.ReferencedDocument


def _etiqueta(r):
    return (r.ItemReference or "").split("/")[0] if not hasattr(r, "Description") else r.Description


def _ordem(r):
    return (r.ItemReference or "/").split("/")[-1] if not hasattr(r, "Description") else r.Identification


def _ordem_num(r):  # número da ordem, ou None quando outro programa gravou texto
    o = _ordem(r)
    return int(o) if o is not None and str(o).isdigit() else None


def _chave_ordem(r):  # numéricas pelo número, depois as não numéricas (na ordem do arquivo)
    n = _ordem_num(r)
    return (0, n) if n is not None else (1, 0)


def _contexto(ifc):
    ctx = [c for c in ifc.by_type("IfcGeometricRepresentationContext") if c.ContextType == "Model"]
    if not ctx:
        ctx = [ifcopenshell.api.run("context.add_context", ifc, context_type="Model")]
    return ctx[0]


def _caminho(nome):
    partes = []
    for p in str(nome).replace("\\", "/").replace(":", "").split("/"):
        p = p.strip()
        if p and p not in (".", ".."):
            partes.append(p)
    return "/".join(partes or ["vista"]) + ".svg"


def _caminho_prancha(numero):
    partes = []
    for p in str(numero).replace("\\", "/").replace(":", "").split("/"):
        p = p.strip()
        if p and p not in (".", ".."):
            partes.append(p)
    return "/".join(partes or ["prancha"])


_RESERVADOS = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def _componente_seguro(c):
    return (c not in ("", ".", "..")
            and not c.endswith((".", " ")) and not c.startswith(" ")
            and c.split(".")[0].upper() not in _RESERVADOS
            and re.search(r'[<>"|?*\x00-\x1f]', c) is None)


def _caminho_prancha_seguro(numero):
    cam = _caminho_prancha(numero)
    if not all(_componente_seguro(c) for c in cam.split("/")):
        raise IdentificacaoInvalida(numero)
    return cam


def _chave_fs(loc):  # o que um sistema insensível a caixa e à normalização unicode enxerga
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", loc).casefold())


def _usados_fs(ifc):
    return {_chave_fs(r.Location) for r in ifc.by_type("IfcDocumentReference") if r.Location}


def _location_livre(ifc, nome):
    usados = _usados_fs(ifc)
    base = _caminho(nome)
    if _chave_fs(base) not in usados:
        return base
    raiz = base[:-4]
    n = 2
    while _chave_fs(f"{raiz}-{n}.svg") in usados:
        n += 1
    return f"{raiz}-{n}.svg"


def _pasta_livre(ifc, cam):
    usados = _usados_fs(ifc)
    n = 1
    while True:
        pasta = cam if n == 1 else f"{cam}-{n}"
        if (_chave_fs(f"sheets/{pasta}/layout.svg") not in usados
                and _chave_fs(f"sheets/{pasta}/titleblock.svg") not in usados):
            return pasta
        n += 1


def _bloco(a):  # IfcBlock do volume da vista, ou None
    if a.Representation and a.Representation.Representations:
        itens = a.Representation.Representations[0].Items
        if itens and itens[0].is_a("IfcCsgSolid"):
            raiz = itens[0].TreeRootExpression
            return raiz if raiz is not None and raiz.is_a("IfcBlock") else None
    return None


def _vista_dict(ifc, a):
    ps = UE.get_psets(a).get("EPset_Drawing") or {}
    rel = next((r for r in a.HasAssociations if r.is_a("IfcRelAssociatesDocument")), None)
    ref = rel.RelatingDocument if rel is not None and rel.RelatingDocument.is_a("IfcDocumentReference") else None
    origem = tamanho = None
    if a.ObjectPlacement is not None:
        origem = tuple(float(x) for x in UP.get_local_placement(a.ObjectPlacement)[:3, 3])
    bloco = _bloco(a)
    if bloco is not None:
        tamanho = (bloco.XLength, bloco.YLength, bloco.ZLength)
    escala = ps.get("HumanScale") or ((ps.get("Scale") or "").replace("/", ":") or None)
    tipo = _VIEW.get(ps.get("TargetView"))
    if tipo == "3D" and _camera(a) is None:  # MODEL_VIEW de fora, sem a câmera: não é vista 3D nossa (ADR-003 §18)
        tipo = None
    return {"gid": a.GlobalId, "nome": a.Name, "tipo": tipo, "escala": escala,
            "location": ref.Location if ref is not None else None, "origem": origem, "tamanho": tamanho}


def _anotacao(ifc, gid):
    try:
        a = ifc.by_guid(gid)
    except RuntimeError:
        a = None
    if a is None or not a.is_a("IfcAnnotation") or a.ObjectType != "DRAWING":
        raise VistaInexistente(gid)
    return a


def renomear_vista(ifc, gid, nome):  # anotação, grupo DRAWING e documento; Location não muda
    a = _anotacao(ifc, gid)
    a.Name = nome
    for r in a.HasAssignments:
        if r.is_a("IfcRelAssignsToGroup") and r.RelatingGroup.ObjectType == "DRAWING":
            r.RelatingGroup.Name = nome
    for r in a.HasAssociations:
        if r.is_a("IfcRelAssociatesDocument") and r.RelatingDocument.is_a("IfcDocumentReference"):
            if (doc := _doc_da_ref(ifc, r.RelatingDocument)) is not None:
                doc.Name = nome


def _volume(ifc, medidas):
    bloco = ifc.create_entity("IfcBlock", Position=ifc.create_entity(
        "IfcAxis2Placement3D", Location=ifc.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0))),
        XLength=medidas[0], YLength=medidas[1], ZLength=medidas[2])
    forma = ifc.create_entity("IfcShapeRepresentation", ContextOfItems=_contexto(ifc), RepresentationIdentifier="Body",
                              RepresentationType="SolidModel", Items=[ifc.create_entity("IfcCsgSolid", TreeRootExpression=bloco)])
    return ifc.create_entity("IfcProductDefinitionShape", Representations=[forma])


def criar_vista(ifc, nome, tipo, escala="1:100", origem=(0, 0, 0), tamanho=(10.0, 10.0, 3.0)):
    if not isinstance(nome, str) or not nome.strip():
        raise ValueError(f"nome de vista inválido: {nome!r}")
    if tipo not in _TIPO:
        raise ValueError(f"tipo de vista inválido: {tipo!r}")
    try:
        coords = tuple(float(x) for x in origem)
    except (TypeError, ValueError):
        raise ValueError(f"origem inválida: {origem!r}") from None
    if len(coords) != 3 or not all(math.isfinite(x) for x in coords):
        raise ValueError(f"origem inválida: {origem!r}")
    try:
        medidas = tuple(float(x) for x in tamanho)
    except (TypeError, ValueError):
        raise ValueError(f"tamanho inválido: {tamanho!r}") from None
    if len(medidas) != 3 or any(x <= 0 for x in medidas) or not all(math.isfinite(x) for x in medidas):
        raise ValueError(f"tamanho inválido: {tamanho!r}")
    escala = str(escala).replace("/", ":")
    location, kw = _location_livre(ifc, nome), _kw(ifc)
    gid = ifcopenshell.guid.new()
    a = ifc.create_entity("IfcAnnotation", GlobalId=gid, Name=nome, ObjectType="DRAWING", **kw)
    if ifc.schema.startswith("IFC4X3"):
        a.PredefinedType = "USERDEFINED"
    eixo = ifc.create_entity("IfcAxis2Placement3D", Location=ifc.create_entity(
        "IfcCartesianPoint", Coordinates=coords))
    a.ObjectPlacement = ifc.create_entity("IfcLocalPlacement", RelativePlacement=eixo)
    a.Representation = _volume(ifc, medidas)
    props = [ifc.create_entity("IfcPropertySingleValue", Name=k, NominalValue=ifc.create_entity("IfcLabel", v))
             for k, v in (("TargetView", _TIPO[tipo]), ("Scale", escala.replace(":", "/")), ("HumanScale", escala))]
    ps = ifc.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name="EPset_Drawing",
                           HasProperties=props, **kw)
    ifc.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(),
                      RelatedObjects=[a], RelatingPropertyDefinition=ps, **kw)
    doc = ifc.create_entity("IfcDocumentInformation", Name=nome, Scope="DRAWING",
                            **({"DocumentId": location} if _e2x3(ifc) else {"Identification": location}))
    if _e2x3(ifc):
        ref = ifc.create_entity("IfcDocumentReference", Location=location)
        doc.DocumentReferences = [ref]
    else:
        ref = ifc.create_entity("IfcDocumentReference", Location=location, ReferencedDocument=doc)
    ifc.create_entity("IfcRelAssociatesDocument", GlobalId=ifcopenshell.guid.new(),
                      RelatedObjects=[a], RelatingDocument=ref, **kw)
    grupo = ifc.create_entity("IfcGroup", GlobalId=ifcopenshell.guid.new(), Name=nome, ObjectType="DRAWING", **kw)
    ifc.create_entity("IfcRelAssignsToGroup", GlobalId=ifcopenshell.guid.new(),
                      RelatedObjects=[a], RelatingGroup=grupo, **kw)
    pai = next((g for g in ifc.by_type("IfcGroup") if g.ObjectType == "DRAWINGS" and g.Name == "DRAWINGS"), None)
    if pai is None:
        pai = ifc.create_entity("IfcGroup", GlobalId=ifcopenshell.guid.new(), Name="DRAWINGS", ObjectType="DRAWINGS", **kw)
        ifc.create_entity("IfcRelAssignsToGroup", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[grupo], RelatingGroup=pai, **kw)
    else:
        rel = next((r for r in pai.IsGroupedBy if r.is_a("IfcRelAssignsToGroup")), None)
        if rel is None:
            ifc.create_entity("IfcRelAssignsToGroup", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[grupo], RelatingGroup=pai, **kw)
        else:
            rel.RelatedObjects = tuple(rel.RelatedObjects) + (grupo,)
    return gid


def ler_vista(ifc, gid):
    return _vista_dict(ifc, _anotacao(ifc, gid))


def listar_vistas(ifc):
    return [_vista_dict(ifc, a) for a in ifc.by_type("IfcAnnotation") if a.ObjectType == "DRAWING"]


class QuadroCorte(NamedTuple):  # metros, mundo do IFC
    origem: tuple
    u: tuple  # direita da tela
    v: tuple  # para cima
    w: tuple  # para quem olha
    janela: tuple  # (umin, umax, vmin, vmax)
    profundidade: float  # visível: -profundidade <= w <= 0
    vertical: bool  # False = v inclinado ou bloco girado: abre só para ver


def _finitos(valor, n):
    try:
        t = tuple(float(x) for x in valor)
    except (TypeError, ValueError):
        raise ValueError(f"valor não numérico: {valor!r}") from None
    if len(t) != n or not all(math.isfinite(x) for x in t):
        raise ValueError(f"valor inválido: {valor!r}")
    return t


def _profundidade(valor):
    (p,) = _finitos((valor,), 1)
    if p <= 0:
        raise ValueError(f"profundidade inválida: {valor!r}")
    return p


def criar_corte(ifc, nome, p1, p2, lado, profundidade, altura):
    """Corte vertical pela linha p1-p2 (x, y em metros) que olha para o lado do ponto `lado`."""
    a, b, c = (_finitos(x, 2) for x in (p1, p2, lado))
    z0, z1 = _finitos(altura, 2)
    p = _profundidade(profundidade)
    dx, dy = b[0] - a[0], b[1] - a[1]
    comprimento = math.hypot(dx, dy)
    if comprimento < 0.001:
        raise ValueError("os dois pontos do corte coincidem")
    dist = (dx * (c[1] - a[1]) - dy * (c[0] - a[0])) / comprimento  # > 0: lado à esquerda de p1->p2
    if abs(dist) < 0.001:
        raise ValueError("o lado do corte está sobre a linha")
    if z1 <= z0:
        raise ValueError(f"altura inválida: {altura!r}")
    s = math.copysign(1.0, dist) / comprimento
    w = (dy * s, -dx * s, 0.0)  # contrário ao olhar
    u = (-w[1], w[0], 0.0)  # v (+z) x w
    x, y = min((a, b), key=lambda q: q[0] * u[0] + q[1] * u[1])
    k = 1 / float(UU.calculate_unit_scale(ifc))
    gid = criar_vista(ifc, nome, "CORTE", origem=(x * k, y * k, z0 * k),
                      tamanho=(comprimento * k, (z1 - z0) * k, p * k))
    anotacao = ifc.by_guid(gid)
    eixo = anotacao.ObjectPlacement.RelativePlacement
    eixo.Axis = ifc.create_entity("IfcDirection", DirectionRatios=w)
    eixo.RefDirection = ifc.create_entity("IfcDirection", DirectionRatios=u)
    _bloco(anotacao).Position.Location.Coordinates = (0.0, 0.0, -p * k)  # ponto recém-criado, só deste corte
    return gid


def _corte(ifc, gid):
    a = _anotacao(ifc, gid)
    bloco = _bloco(a)
    if bloco is None or _vista_dict(ifc, a)["tipo"] != "CORTE":
        raise ValueError(f"vista não é um corte com volume: {gid}")
    return a, bloco


def _girado(posicao):  # `Position` do bloco com giro ou Z invertido (só em IFC de fora)
    m = UP.get_axis2placement(posicao)
    return any(abs(m[i][j] - (i == j)) > 1e-6 for i in range(3) for j in range(3))


def _partilhado(ifc, e):  # mais de um dono; estilo, camada e aspecto de forma não são donos
    enfeites = ("IfcStyledItem", "IfcPresentationLayerAssignment", "IfcShapeAspect")
    return sum(not any(i.is_a(c) for c in enfeites) for i in ifc.get_inverse(e)) > 1


def _bloco_proprio(ifc, anotacao, bloco):
    """O bloco só deste corte: copia o nível que serve a outro (IFC de fora) e o que está abaixo dele."""
    definicao = anotacao.Representation
    forma = definicao.Representations[0]
    solido = forma.Items[0]
    if _partilhado(ifc, definicao) or _partilhado(ifc, forma):
        novo = UE.copy(ifc, bloco)
        copia = ifc.create_entity(
            forma.is_a(), ContextOfItems=forma.ContextOfItems, RepresentationIdentifier=forma.RepresentationIdentifier,
            RepresentationType=forma.RepresentationType,
            Items=[ifc.create_entity("IfcCsgSolid", TreeRootExpression=novo), *forma.Items[1:]])
        anotacao.Representation = ifc.create_entity("IfcProductDefinitionShape",
                                                    Representations=[copia, *definicao.Representations[1:]])
        UE.remove_deep2(ifc, definicao)  # só sai o que ficou sem uso
        return novo
    if _partilhado(ifc, solido):
        solido = ifc.create_entity("IfcCsgSolid", TreeRootExpression=bloco)
        forma.Items = [solido, *forma.Items[1:]]
    if _partilhado(ifc, bloco):
        bloco = solido.TreeRootExpression = UE.copy(ifc, bloco)
    return bloco


def mudar_profundidade(ifc, gid, profundidade):
    p = _profundidade(profundidade)
    anotacao, bloco = _corte(ifc, gid)
    if _girado(bloco.Position):
        raise ValueError(f"corte com volume girado: só dá para ver ({gid})")
    p *= 1 / float(UU.calculate_unit_scale(ifc))
    bloco = _bloco_proprio(ifc, anotacao, bloco)
    antiga = bloco.Position  # pode ser compartilhada em IFC importado: cria nova
    ponto = ifc.create_entity("IfcCartesianPoint", Coordinates=(*antiga.Location.Coordinates[:2], -p))
    bloco.Position = ifc.create_entity("IfcAxis2Placement3D", Location=ponto, Axis=antiga.Axis,
                                       RefDirection=antiga.RefDirection)
    bloco.ZLength = p
    UE.remove_deep2(ifc, antiga)


def _corte_vertical(ifc, gid):  # o que se edita pela linha: girado ou inclinado só se vê
    a, bloco = _corte(ifc, gid)
    if not ler_quadro(ifc, gid).vertical:
        raise ValueError(f"corte girado ou inclinado: só dá para ver ({gid})")
    return a, bloco


def _trocar_posicao(ifc, dono, attr, coords, eixo_w, eixo_u):
    """Posição nova em `dono.attr` (a antiga pode ser compartilhada em IFC importado); só sai o que ficou sem uso."""
    antiga = getattr(dono, attr)
    ponto = ifc.create_entity("IfcCartesianPoint", Coordinates=tuple(float(x) for x in coords))
    setattr(dono, attr, ifc.create_entity("IfcAxis2Placement3D", Location=ponto, Axis=eixo_w, RefDirection=eixo_u))
    UE.remove_deep2(ifc, antiga)


def _largar_lugar(ifc, lugar):
    """Posição que a vista deixou. Com produto, fica; só com posições penduradas, elas vão ao avô e ela sai."""
    filhos = ifc.get_inverse(lugar)
    if all(x.is_a("IfcLocalPlacement") for x in filhos):  # sem produto (IFC2X3 exige um)
        m = UP.get_axis2placement(lugar.RelativePlacement)
        for filho in filhos:
            c = m @ UP.get_axis2placement(filho.RelativePlacement)
            eixo_w, eixo_u = (ifc.create_entity("IfcDirection", DirectionRatios=tuple(float(x) for x in c[:3, i]))
                              for i in (2, 0))
            _trocar_posicao(ifc, filho, "RelativePlacement", c[:3, 3], eixo_w, eixo_u)
            filho.PlacementRelTo = lugar.PlacementRelTo
        UE.remove_deep2(ifc, lugar)


def _lugar_proprio(ifc, a):
    """A `ObjectPlacement` só desta vista: se outra peça a usa (ou outra vista pende dela), o corte ganha a sua
    e leva só os desenhos dele."""
    from openbim_app import desenho2d  # tardio: desenho2d importa este módulo
    lugar = a.ObjectPlacement
    desenhos = desenho2d.desenhos_da_vista(a)

    def pendura(x):
        p = getattr(x, "ObjectPlacement", None)
        while p is not None and p != lugar:
            p = getattr(p, "PlacementRelTo", None)
        return p is not None

    if not (any(getattr(x, "ObjectPlacement", None) == lugar and x != a and x not in desenhos
                for x in ifc.get_inverse(lugar))
            or any(x != a and x.ObjectType == "DRAWING" and pendura(x) for x in ifc.by_type("IfcAnnotation"))):
        return lugar
    novo = a.ObjectPlacement = ifc.create_entity("IfcLocalPlacement", PlacementRelTo=lugar.PlacementRelTo,
                                                 RelativePlacement=lugar.RelativePlacement)

    def sob(p):  # a corrente de `p` até `lugar`, copiada sobre `novo`
        return novo if p == lugar else ifc.create_entity(
            "IfcLocalPlacement", PlacementRelTo=sob(p.PlacementRelTo), RelativePlacement=p.RelativePlacement)

    for d in desenhos:
        if pendura(d):
            p = d.ObjectPlacement
            d.ObjectPlacement = sob(p)
            UE.remove_deep2(ifc, p)
    _largar_lugar(ifc, lugar)
    return novo


def _no_pai(lugar, vetor):  # vetor do mundo nos eixos de quem segura a posição
    if lugar.PlacementRelTo is None:
        return vetor
    r = UP.get_local_placement(lugar.PlacementRelTo)[:3, :3]
    return tuple(sum(float(r[j, i]) * vetor[j] for j in range(3)) for i in range(3))


def _com_outro_dono(ifc, item, meus):  # alguém fora de `meus` chega em `item`
    pilha, visto = [item], set()
    while pilha:
        for x in ifc.get_inverse(pilha.pop()):
            if x.is_a("IfcRoot"):
                if x.is_a("IfcProduct") and x not in meus:
                    return True
            elif x.id() not in visto and not any(
                    x.is_a(c) for c in ("IfcStyledItem", "IfcPresentationLayerAssignment", "IfcShapeAspect")):
                visto.add(x.id())
                pilha.append(x)
    return False


def _desenho_proprio(ifc, d, classe):
    """Copia o caminho até a polilinha (IFC de fora: geometria que serve a desenho de outra vista); estilos divididos."""
    from openbim_app import desenho2d
    area, linha = desenho2d._itens(d, classe)
    definicao = d.Representation
    forma = definicao.Representations[0]
    nova = item = UE.copy(ifc, linha)
    pares = [(linha, nova)]
    if area is not None:
        item = UE.copy(ifc, area)
        item.OuterBoundary = nova
        pares.append((area, item))
    for velho, novo in pares:
        for s in [i for i in ifc.get_inverse(velho) if i.is_a("IfcStyledItem")]:
            ifc.create_entity(s.is_a(), Item=novo, Styles=s.Styles)
    copia = ifc.create_entity(
        forma.is_a(), ContextOfItems=forma.ContextOfItems, RepresentationIdentifier=forma.RepresentationIdentifier,
        RepresentationType=forma.RepresentationType, Items=[item, *forma.Items[1:]])
    d.Representation = ifc.create_entity("IfcProductDefinitionShape",
                                         Representations=[copia, *definicao.Representations[1:]])
    if ifc.get_total_inverses(definicao):
        return
    antiga = area.id() if area is not None else None
    UE.remove_deep2(ifc, definicao)
    if antiga is None:
        return
    try:
        area = ifc.by_id(antiga)
    except RuntimeError:  # sem estilo, já saiu com a definição
        return
    if all(x.is_a("IfcStyledItem") for x in ifc.get_inverse(area)):  # só o estilo a segura; a linha, dividida, fica
        desenho2d._despir(ifc, area)
        UE.remove_deep2(ifc, area)


def _corrigir_desenhos(ifc, a, conta):
    """`conta(x)` nos pontos (unidade do arquivo) dos desenhos 2D do corte `a`: eles ficam presos ao prédio."""
    from openbim_app import desenho2d  # tardio: desenho2d importa este módulo
    k = 1 / float(UU.calculate_unit_scale(ifc))
    desenhos = desenho2d.desenhos_da_vista(a)
    meus, feitas, novos = set(desenhos), set(), {}

    def ponto(no):  # ponto novo, um por antigo: o dividido anda uma vez e o de outro corte fica
        if no.id() not in novos:
            x, *resto = no.Coordinates
            novos[no.id()] = ifc.create_entity("IfcCartesianPoint", Coordinates=(conta(float(x)), *resto))
        return novos[no.id()]

    for d in desenhos:
        try:
            x = desenho2d._ler(d, k)
        except ValueError:  # ilegível não impede a ação
            continue
        if x is None:
            continue
        if _com_outro_dono(ifc, desenho2d._itens(d, x.classe)[1], meus):
            _desenho_proprio(ifc, d, x.classe)
        linha = desenho2d._itens(d, x.classe)[1]
        if linha.id() not in feitas:
            feitas.add(linha.id())
            desenho2d._repontar(ifc, d, x.classe, lambda nos: [ponto(n) for n in nos])


def mover_corte(ifc, gid, vetor):
    """Desloca linha e volume por (dx, dy) em metros, nos eixos do mundo. O desenho 2D só acompanha para frente
    ou para trás: de lado, fica no lugar no prédio."""
    dx, dy = _finitos(vetor, 2)
    a, _ = _corte_vertical(ifc, gid)
    u = ler_quadro(ifc, gid).u
    k = 1 / float(UU.calculate_unit_scale(ifc))
    lugar = _lugar_proprio(ifc, a)
    lado = (dx * u[0] + dy * u[1]) * k
    if lado:
        _corrigir_desenhos(ifc, a, lambda x: x - lado)
    antiga = lugar.RelativePlacement
    delta = _no_pai(lugar, (dx * k, dy * k, 0.0))
    _trocar_posicao(ifc, lugar, "RelativePlacement", [c + d for c, d in zip(antiga.Location.Coordinates, delta)],
                    antiga.Axis, antiga.RefDirection)


def esticar_corte(ifc, gid, umin, umax):
    """Pontas novas da linha, em metros a partir da origem da vista (que não muda: o desenho 2D fica parado)."""
    umin, umax = _finitos((umin, umax), 2)
    if umax - umin < 0.10 - 1e-9:
        raise ValueError(f"corte curto demais: {umin!r} a {umax!r}")
    a, bloco = _corte_vertical(ifc, gid)
    k = 1 / float(UU.calculate_unit_scale(ifc))
    bloco = _bloco_proprio(ifc, a, bloco)
    antiga = bloco.Position
    _trocar_posicao(ifc, bloco, "Position", (umin * k, *antiga.Location.Coordinates[1:]), antiga.Axis,
                    antiga.RefDirection)
    bloco.XLength = (umax - umin) * k


def inverter_corte(ifc, gid):
    """Vira o olhar: mesma linha e mesma janela, com a origem na outra ponta em relação à janela. O desenho 2D
    espelha na vista e não sai do lugar no prédio."""
    a, bloco = _corte_vertical(ifc, gid)
    lugar = _lugar_proprio(ifc, a)
    m = UP.get_axis2placement(lugar.RelativePlacement)  # no pai: eixos já unitários
    passo = 2 * bloco.Position.Location.Coordinates[0] + bloco.XLength  # umin + umax
    _corrigir_desenhos(ifc, a, lambda x: passo - x)
    eixo_w, eixo_u = (ifc.create_entity("IfcDirection", DirectionRatios=tuple(-float(x) for x in m[:3, i]))
                      for i in (2, 0))
    _trocar_posicao(ifc, lugar, "RelativePlacement", [m[i, 3] + m[i, 0] * passo for i in range(3)], eixo_w, eixo_u)


def ler_quadro(ifc, gid, deslocamento=(0.0, 0.0, 0.0)):
    a, bloco = _corte(ifc, gid)
    m = UP.get_local_placement(a.ObjectPlacement)
    k = float(UU.calculate_unit_scale(ifc))
    u, v, w = (tuple(float(x) for x in m[:3, i]) for i in range(3))
    x, y = (float(c) for c in bloco.Position.Location.Coordinates[:2])
    return QuadroCorte(tuple(float(m[i, 3]) * k - d for i, d in enumerate(deslocamento)), u, v, w,
                       (x * k, (x + bloco.XLength) * k, y * k, (y + bloco.YLength) * k),
                       bloco.ZLength * k, math.dist(v, (0.0, 0.0, 1.0)) < 1e-6 and not _girado(bloco.Position))


def _orbita(valores):
    """(distância, azimute, elevação, fov) finitos e nos limites de `estado_projeto.restaurar_camera`."""
    d, az, el, fov = _finitos(valores, 4)
    if not (d > 0 and abs(el) < 90 and 0 < fov < 180):
        raise ValueError(f"câmera inválida: {valores!r}")
    return d, az, el, fov


def _camera(a):  # os quatro números gravados na vista, ou None
    ps = UE.get_psets(a).get("OBIM_View") or {}
    valores = [ps.get(n) for n in _CAMPOS_CAMERA]
    if not all(type(x) in (int, float) for x in valores):
        return None
    try:
        return _orbita(valores)
    except ValueError:
        return None


def _enquadramento(ifc, camera, deslocamento):
    """(alvo no mundo, lado do cubo) na unidade do arquivo, e os quatro números; recusa antes de qualquer escrita."""
    alvo, desl = _finitos(camera.alvo, 3), _finitos(deslocamento, 3)
    valores = _orbita((camera.distancia, camera.azimute, camera.elevacao, camera.fov))
    k = 1 / float(UU.calculate_unit_scale(ifc))
    mundo = tuple((a + d) * k for a, d in zip(alvo, desl))
    lado = 2 * valores[0] * math.tan(math.radians(valores[3]) / 2) * k
    mundo, (lado,) = _finitos(mundo, 3), _finitos((lado,), 1)
    if lado <= 0:
        raise ValueError(f"câmera inválida: {camera!r}")
    return mundo, lado, valores


def _gravar_camera(ifc, a, valores):
    _gravar_props(ifc, a, "OBIM_View", {n: ("IfcReal", v) for n, v in zip(_CAMPOS_CAMERA, valores)})


def criar_vista_3d(ifc, nome, camera, deslocamento=(0.0, 0.0, 0.0)):
    """Vista 3D salva: só ângulo e distância; a posição é o alvo no mundo (ADR-003 §18)."""
    mundo, lado, valores = _enquadramento(ifc, camera, deslocamento)
    gid = criar_vista(ifc, nome, "3D", origem=mundo, tamanho=(lado,) * 3)
    a = ifc.by_guid(gid)
    _bloco(a).Position.Location.Coordinates = (-lado / 2,) * 3  # ponto recém-criado
    _gravar_camera(ifc, a, valores)
    return gid


def _vista_3d(ifc, gid):
    a = _anotacao(ifc, gid)
    if _vista_dict(ifc, a)["tipo"] != "3D" or a.ObjectPlacement is None:
        raise ValueError(f"não é uma vista 3D salva: {gid}")
    return a


def ler_camera(ifc, gid, deslocamento=(0.0, 0.0, 0.0)):
    a = _vista_3d(ifc, gid)
    desl = _finitos(deslocamento, 3)
    k = float(UU.calculate_unit_scale(ifc))
    mundo = UP.get_local_placement(a.ObjectPlacement)[:3, 3]
    return EstadoCamera(tuple(float(x) * k - d for x, d in zip(mundo, desl)), *_camera(a))


def atualizar_camera(ifc, gid, camera, deslocamento=(0.0, 0.0, 0.0)):
    a = _vista_3d(ifc, gid)
    mundo, lado, valores = _enquadramento(ifc, camera, deslocamento)
    lugar = a.ObjectPlacement
    pai, antiga = lugar.PlacementRelTo, lugar.RelativePlacement
    local = np.array([*mundo, 1.0])
    if pai is not None:
        local = np.linalg.inv(UP.get_local_placement(pai)) @ local
    ponto = ifc.create_entity("IfcCartesianPoint", Coordinates=tuple(float(x) for x in local[:3]))
    a.ObjectPlacement = ifc.create_entity("IfcLocalPlacement", PlacementRelTo=pai, RelativePlacement=ifc.create_entity(
        "IfcAxis2Placement3D", Location=ponto, Axis=antiga.Axis, RefDirection=antiga.RefDirection))
    _largar_lugar(ifc, lugar)  # nova posição só desta vista: quem pende da antiga não sai do lugar
    bloco = _bloco(a)
    if bloco is not None:
        bloco = _bloco_proprio(ifc, a, bloco)
        _trocar_posicao(ifc, bloco, "Position", (-lado / 2,) * 3, None, None)
        bloco.XLength = bloco.YLength = bloco.ZLength = lado
    elif a.Representation is None:
        a.Representation = _volume(ifc, (lado,) * 3)
        _bloco(a).Position.Location.Coordinates = (-lado / 2,) * 3
    _gravar_camera(ifc, a, valores)


def pavimentos_sem_planta(ifc, tipo="PLANTA"):
    """Pavimentos sem nenhuma vista do `tipo` contida neles (IFC vindo de fora não traz vistas)."""
    com = {r.RelatingStructure.GlobalId for a in ifc.by_type("IfcAnnotation") if a.ObjectType == "DRAWING"
           and _vista_dict(ifc, a)["tipo"] == tipo for r in a.ContainedInStructure}
    return sorted((p for p in ifc.by_type("IfcBuildingStorey") if p.GlobalId not in com),
                  key=lambda p: p.Elevation or 0.0)


def criar_planta_do_pavimento(ifc, pavimento, nome, escala="1:50", tipo="PLANTA"):
    """Cria a vista PLANTA (ou FORRO) do pavimento e a põe dentro dele (o corte vem do pavimento, não da caixa da vista)."""
    por_metro = 1 / float(UU.calculate_unit_scale(ifc))
    gid = criar_vista(ifc, nome, tipo, escala, (0.0, 0.0, float(pavimento.Elevation or 0.0)),
                      (10 * por_metro, 10 * por_metro, 3 * por_metro))
    ifc.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                      RelatedElements=[ifc.by_guid(gid)], RelatingStructure=pavimento, **_kw(ifc))
    return gid


def _gravar_props(ifc, a, nome, valores):
    """Grava {propriedade: (classe, valor) | None} no pset `nome` só desta vista; o que serve a outra é copiado antes."""
    rel = next((r for r in a.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")
                and r.RelatingPropertyDefinition.is_a("IfcPropertySet") and r.RelatingPropertyDefinition.Name == nome), None)
    novas = {k: ifc.create_entity("IfcPropertySingleValue", Name=k, NominalValue=ifc.create_entity(*v))
             for k, v in valores.items() if v is not None}
    ps = rel.RelatingPropertyDefinition if rel is not None else None
    velhas = list(ps.HasProperties) if ps is not None else []
    props = [novas.pop(x.Name, x) for x in velhas if x.Name not in valores or valores[x.Name] is not None] + list(novas.values())
    if ps is not None and len(rel.RelatedObjects) == 1 and not _partilhado(ifc, ps):
        ps.HasProperties = props
    else:
        if ps is None and not props:
            return
        if ps is None:
            ps = ifc.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name=nome, HasProperties=props, **_kw(ifc))
        else:
            ps = UE.copy(ifc, ps)
            ps.HasProperties = props
        if rel is not None and len(rel.RelatedObjects) == 1:
            rel.RelatingPropertyDefinition = ps
        else:
            if rel is not None:
                _tirar(ifc, rel, a)
            ifc.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(),
                              RelatedObjects=[a], RelatingPropertyDefinition=ps, **_kw(ifc))
    for x in velhas:
        UE.remove_deep2(ifc, x)  # só sai a que ficou sem dono


def mudar_escala(ifc, gid, escala):
    a = _anotacao(ifc, gid)
    m = re.fullmatch(r"1[:/]([0-9]+(\.[0-9]+)?)", escala) if isinstance(escala, str) else None
    if m is None or not 0 < float(m.group(1)) < math.inf:
        raise ValueError(f"escala inválida: {escala!r}")
    n = m.group(1)
    _gravar_props(ifc, a, "EPset_Drawing", {"Scale": ("IfcLabel", f"1/{n}"), "HumanScale": ("IfcLabel", f"1:{n}")})


def _planta(ifc, gid):
    a = _anotacao(ifc, gid)
    if _vista_dict(ifc, a)["tipo"] != "PLANTA":
        raise ValueError(f"só planta tem faixa: {gid}")
    return a


def ler_faixa(ifc, gid):
    """(corte, fundo) em metros a partir do nível (ADR-003 §18); fundo None = sem limite."""
    ps = UE.get_psets(_planta(ifc, gid)).get("OBIM_View") or {}
    fundo = ps.get("BottomHeight")
    return (_finitos((ps.get("CutHeight", 1.2),), 1)[0], None if fundo is None else _finitos((fundo,), 1)[0])


def mudar_faixa(ifc, gid, corte, fundo):
    a = _planta(ifc, gid)
    (c,) = _finitos((corte,), 1)
    f = None if fundo is None else _finitos((fundo,), 1)[0]
    if c <= 0 or (f is not None and f >= c):
        raise ValueError(f"faixa inválida: corte {corte!r}, fundo {fundo!r}")
    _gravar_props(ifc, a, "OBIM_View", {"CutHeight": ("IfcReal", c), "BottomHeight": None if f is None else ("IfcReal", f)})


def copiar_faixa(ifc, de, para):
    """Leva a faixa gravada de uma planta a outra; sem valor (ou ilegível, de fora) não grava os padrões."""
    try:
        faixa = ler_faixa(ifc, de)
        if faixa != (1.2, None):
            mudar_faixa(ifc, para, *faixa)
    except ValueError:
        pass


def _mapa_locais(ifc):
    mapa = {}
    for rel in ifc.by_type("IfcRelAssociatesDocument"):
        ref = rel.RelatingDocument
        if not ref.is_a("IfcDocumentReference") or not ref.Location:
            continue
        for o in rel.RelatedObjects:
            if o.is_a("IfcAnnotation") and o.ObjectType == "DRAWING":
                mapa[ref.Location] = o.GlobalId
    return mapa


def _vistas_da(ifc, d, mapa):
    refs = [r for r in _refs(ifc, d) if _etiqueta(r) == "DRAWING"]
    refs.sort(key=_chave_ordem)
    return [mapa[r.Location] for r in refs if r.Location in mapa]


def _prancha_dict(ifc, d, ambigua, mapa):
    return {"numero": _numero(ifc, d), "titulo": d.Name, "vistas": _vistas_da(ifc, d, mapa), "ambigua": ambigua}


def _uma_prancha(ifc, numero):
    ds = [d for d in _pranchas(ifc) if _numero(ifc, d) == numero]
    if not ds:
        raise PranchaInexistente(numero)
    if len(ds) > 1:
        raise PranchaAmbigua(numero)
    return ds[0]


def listar_pranchas(ifc):
    mapa, contagem = _mapa_locais(ifc), {}
    for d in _pranchas(ifc):
        contagem[_numero(ifc, d)] = contagem.get(_numero(ifc, d), 0) + 1
    return [_prancha_dict(ifc, d, contagem[_numero(ifc, d)] > 1, mapa) for d in _pranchas(ifc)]


def _nova_ref(ifc, d, etiqueta, location, ordem=None):
    if _e2x3(ifc):
        item = etiqueta if ordem is None else f"{etiqueta}/{ordem}"
        return ifc.create_entity("IfcDocumentReference", Location=location, ItemReference=item)
    kw = {"Identification": ordem} if ordem is not None else {}
    return ifc.create_entity("IfcDocumentReference", Location=location, Description=etiqueta,
                             ReferencedDocument=d, **kw)


def criar_prancha(ifc, numero, titulo):
    if not isinstance(numero, str) or not numero or numero != numero.strip():
        raise IdentificacaoInvalida(numero)
    if not isinstance(titulo, str) or not titulo.strip():
        raise ValueError(f"título de prancha inválido: {titulo!r}")
    if any(_numero(ifc, d) == numero for d in _pranchas(ifc)):
        raise IdentificacaoRepetida(numero)
    cam = _pasta_livre(ifc, _caminho_prancha_seguro(numero))
    kw = _kw(ifc)
    doc = ifc.create_entity("IfcDocumentInformation", Name=titulo, Scope="SHEET",
                            **({"DocumentId": numero} if _e2x3(ifc) else {"Identification": numero}))
    refs = [_nova_ref(ifc, doc, "LAYOUT", f"sheets/{cam}/layout.svg"),
            _nova_ref(ifc, doc, "TITLEBLOCK", f"sheets/{cam}/titleblock.svg")]
    if _e2x3(ifc):
        doc.DocumentReferences = refs
    return numero


def colocar_vista(ifc, numero, gid):
    d, v = _uma_prancha(ifc, numero), ler_vista(ifc, gid)
    if not v["location"]:
        raise ValueError("vista sem documento (Location); não dá para colocar na prancha")
    refs = [r for r in _refs(ifc, d) if _etiqueta(r) == "DRAWING"]
    if any(r.Location == v["location"] for r in refs):
        raise ValueError("a vista já está nesta prancha")
    ordem = max((n for n in (_ordem_num(r) for r in refs) if n is not None), default=0) + 1
    ref = _nova_ref(ifc, d, "DRAWING", v["location"], str(ordem))
    if _e2x3(ifc):
        d.DocumentReferences = tuple(d.DocumentReferences) + (ref,)
    return numero


def ler_prancha(ifc, numero):
    return _prancha_dict(ifc, _uma_prancha(ifc, numero), False, _mapa_locais(ifc))


def _desassociar_doc(ifc, item):
    for inv in list(ifc.get_inverse(item)):
        if inv.is_a("IfcDocumentInformationRelationship"):
            if getattr(inv, "RelatingDocument", None) == item:
                ifc.remove(inv)
            else:
                resto = tuple(x for x in inv.RelatedDocuments if x != item)
                if resto:
                    inv.RelatedDocuments = resto
                else:
                    ifc.remove(inv)
        elif inv.is_a("IfcRelAssociatesDocument"):
            ifc.remove(inv)


def apagar_prancha(ifc, numero):
    d = _uma_prancha(ifc, numero)
    for r in list(_refs(ifc, d)):
        _desassociar_doc(ifc, r)
        ifc.remove(r)
    _desassociar_doc(ifc, d)
    ifc.remove(d)


def _tirar(ifc, rel, obj):  # relação compartilhada perde só o objeto; vazia, sai
    resto = tuple(o for o in rel.RelatedObjects if o != obj)
    if resto:
        rel.RelatedObjects = resto
    else:
        ifc.remove(rel)


def _purgar_grupo(ifc, grupo):  # grupo da vista + relação com o pai; pai vazio sai junto
    for r in [r for r in ifc.get_inverse(grupo) if r.is_a("IfcRelAssignsToGroup") and getattr(r, "RelatingGroup", None) == grupo]:
        ifc.remove(r)
    for pr in [r for r in ifc.get_inverse(grupo) if r.is_a("IfcRelAssignsToGroup") and getattr(r, "RelatingGroup", None) != grupo]:
        resto = tuple(o for o in pr.RelatedObjects if o != grupo)
        if resto:
            pr.RelatedObjects = resto
            continue
        pai = pr.RelatingGroup
        ifc.remove(pr)
        if pai is not None and not any(r.is_a("IfcRelAssignsToGroup") and getattr(r, "RelatingGroup", None) == pai for r in ifc.get_inverse(pai)):
            ifc.remove(pai)
    ifc.remove(grupo)


def apagar_vista(ifc, gid):
    from openbim_app import desenho2d  # tardio: desenho2d importa este módulo
    a = _anotacao(ifc, gid)
    desenho2d.remover(ifc, desenho2d.desenhos_da_vista(a))  # nenhum desenho 2D fica sem vista
    location = _vista_dict(ifc, a)["location"]
    if location:
        for d in _pranchas(ifc):
            for r in list(_refs(ifc, d)):
                if _etiqueta(r) == "DRAWING" and r.Location == location:
                    if _e2x3(ifc) and d.DocumentReferences:
                        resto = tuple(x for x in d.DocumentReferences if x != r)
                        d.DocumentReferences = resto if resto else None
                    _desassociar_doc(ifc, r)
                    ifc.remove(r)
    for rel in list(ifc.get_inverse(a)):
        if rel not in ifc:
            continue
        if rel.is_a("IfcRelAssignsToGroup"):
            grupo = getattr(rel, "RelatingGroup", None)
            if grupo is None or grupo not in ifc:
                continue
            rels_membros = [r for r in ifc.get_inverse(grupo) if r.is_a("IfcRelAssignsToGroup") and getattr(r, "RelatingGroup", None) == grupo]
            membros = [o for r in rels_membros for o in (r.RelatedObjects or ())]
            if getattr(grupo, "ObjectType", None) == "DRAWING" and membros == [a]:
                _purgar_grupo(ifc, grupo)
            else:
                _tirar(ifc, rel, a)
        elif rel.is_a("IfcRelContainedInSpatialStructure") or rel.is_a("IfcRelAggregates"):
            attr = "RelatedElements" if rel.is_a("IfcRelContainedInSpatialStructure") else "RelatedObjects"
            resto = tuple(o for o in getattr(rel, attr) if o != a)
            if resto:
                setattr(rel, attr, resto)
            else:
                ifc.remove(rel)
        elif rel.is_a("IfcRelDefinesByProperties"):
            if len(rel.RelatedObjects) > 1:
                _tirar(ifc, rel, a)
            else:
                ps = rel.RelatingPropertyDefinition
                ifc.remove(rel)
                if ps is not None:
                    UE.remove_deep2(ifc, ps)
        elif rel.is_a("IfcRelAssociatesDocument"):
            if len(rel.RelatedObjects) > 1:
                _tirar(ifc, rel, a)
            else:
                ref = rel.RelatingDocument
                ifc.remove(rel)
                if ref.is_a("IfcDocumentReference"):
                    doc = _doc_da_ref(ifc, ref)
                    if doc is not None and _e2x3(ifc) and doc.DocumentReferences:
                        resto = tuple(r for r in doc.DocumentReferences if r != ref)
                        doc.DocumentReferences = resto if resto else None
                    _desassociar_doc(ifc, ref)
                    ifc.remove(ref)
                    if doc is not None and not _refs(ifc, doc):
                        _desassociar_doc(ifc, doc)
                        ifc.remove(doc)
    UE.remove_deep2(ifc, a)
