# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exporta uma cópia do MODELO em IFC 2x3 (sem vistas, pranchas e desenhos 2D). O modelo aberto nunca é editado."""
import os
import time
from collections import Counter, namedtuple
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.util.element as UE
import numpy
from ifcopenshell.util.schema import Migrator

from . import gravacao_atomica as GA
from . import pisos, vistas_ifc as V

_ARCO = 16  # trechos retos por arco
# classes só do IFC4 com ancestral que o 2x3 tem; vão continua vão (o padrão seria virar proxy e o furo sumir)
_TROCAS = {f"Ifc{n}StandardCase": f"Ifc{n}" for n in "Beam Column Door Member Plate Slab Window".split()} | {
    "IfcOpeningStandardCase": "IfcOpeningElement", "IfcSlabElementedCase": "IfcSlab", "IfcWallElementedCase": "IfcWall", "IfcVoidingFeature": "IfcOpeningElement",
    "IfcFurniture": "IfcFurnishingElement", "IfcSystemFurnitureElement": "IfcFurnishingElement"}
# existem no 2x3 mas lá são abstratas: a conversão perderia os dados calada
_ABSTRATAS = ("IfcMaterialProperties", "IfcProfileProperties", "IfcProfileDef", "IfcAppliedValue")
_VALORES = {**dict.fromkeys(("IfcDate", "IfcDateTime", "IfcDuration", "IfcTime", "IfcURIReference"), "IfcLabel"),
            "IfcPositiveInteger": "IfcInteger", "IfcNonNegativeLengthMeasure": "IfcLengthMeasure"}
# sem equivalente: recusar antes de converter, na ordem, para a mensagem citar a causa e não uma peça interna dela
_RECUSADAS = ("IfcAdvancedBrep", "IfcExtrudedAreaSolidTapered", "IfcRevolvedAreaSolidTapered", "IfcMirroredProfileDef",
              "IfcIndexedColourMap", "IfcIndexedTextureMap")
# ficam órfãs na cópia depois do preparo; se algo ainda apontar para uma delas, a conversão recusa
_PULAR = {f"Ifc{n}" for n in (
    "DoorType WindowType MaterialProfileSetUsage MaterialProfileSetUsageTapering MaterialProfileSet MaterialProfile "
    "MaterialProfileWithOffsets MaterialConstituentSet MaterialConstituent IndexedPolyCurve CartesianPointList2D CartesianPointList3D "
    "PolygonalFaceSet TriangulatedFaceSet TriangulatedIrregularNetwork IndexedPolygonalFace IndexedPolygonalFaceWithVoids").split()}


class ExportacaoInvalida(ValueError):
    """Recusa ou falha da exportação; `str(e)` já está em pt-BR."""


Resultado = namedtuple("Resultado", "caminho avisos")  # caminho: Path; avisos: tupla de textos


def _sem_equivalente(classe):
    return ExportacaoInvalida(f"Não dá para salvar em IFC 2x3: o projeto usa {classe}, que não tem equivalente.")


def _recusar_destino(destino, aberto):
    if destino.suffix.lower() != ".ifc":
        raise ExportacaoInvalida("O nome da cópia precisa terminar em .ifc.")
    if not destino.parent.is_dir():
        raise ExportacaoInvalida(f"A pasta {destino.parent} não existe.")
    if aberto is not None:
        ligado = destino.exists() and os.path.exists(aberto) and os.path.samefile(destino, aberto)
        if ligado or os.path.normcase(destino.resolve()) == os.path.normcase(Path(aberto).resolve()):
            raise ExportacaoInvalida("A cópia não pode ser gravada por cima do projeto aberto.")
    if destino.with_suffix(".obim").exists() or (destino.exists() and b"OBIM_Project" in destino.read_bytes()):
        raise ExportacaoInvalida(f"{destino.name} é um projeto do OpenBIM Studio. Escolha outro nome para a cópia.")


def _limpar(f):
    attr = "DocumentId" if f.schema == "IFC2X3" else "Identification"
    for d in V._pranchas(f):
        setattr(d, attr, numero := f"apagar-{d.id()}")  # número repetido ou vazio não pode impedir a limpeza
        V.apagar_prancha(f, numero)
    for gid in [a.GlobalId for a in f.by_type("IfcAnnotation") if a.ObjectType == "DRAWING"]:
        V.apagar_vista(f, gid)
    for ps in [p for p in f.by_type("IfcPropertySet") if p.Name == "OBIM_Project"]:
        for rel in [r for r in f.get_inverse(ps) if r.is_a("IfcRelDefinesByProperties")]:
            f.remove(rel)
        UE.remove_deep2(f, ps)


def _trocar(f, velho, novo):
    for inv in f.get_inverse(velho):
        UE.replace_attribute(inv, velho, novo)


def _pset(f, tipo, oh, nome, valores):
    props = [f.createIfcPropertySingleValue(k, None, f.create_entity(c, v), None) for k, c, v in valores]
    tipo.HasPropertySets = [*(tipo.HasPropertySets or ()), f.createIfcPropertySet(ifcopenshell.guid.new(), oh, nome, None, props)]


def _autoria(f):  # um só OwnerHistory para quem não tem; o de terceiros fica
    sem, oh = [r for r in f.by_type("IfcRoot") if r.OwnerHistory is None], next(iter(f.by_type("IfcOwnerHistory")), None)
    if sem or oh is None:
        org = f.createIfcOrganization(None, "OpenBIM Studio")
        app = f.createIfcApplication(org, "0", "OpenBIM Studio", "openbim-studio")
        oh = f.createIfcOwnerHistory(f.createIfcPersonAndOrganization(f.createIfcPerson(None, "Usuario"), org), app,
                                     None, "NOCHANGE", None, None, None, int(time.time()))
        for r in sem:
            r.OwnerHistory = oh
    return oh


def _esquadrias(f):  # DoorType/WindowType -> Style; devolve {id do style: operação}, aplicada já no 2x3
    operacoes = {}
    for cls, novo, origem in (("IfcDoorType", "IfcDoorStyle", "OperationType"), ("IfcWindowType", "IfcWindowStyle", "PartitioningType")):
        for t in f.by_type(cls):
            mesmos = ("GlobalId", "OwnerHistory", "Name", "Description", "ApplicableOccurrence", "HasPropertySets", "RepresentationMaps", "Tag")
            s = f.create_entity(novo, ConstructionType="NOTDEFINED", OperationType="NOTDEFINED", ParameterTakesPrecedence=False,
                                Sizeable=False, **{a: getattr(t, a) for a in mesmos})
            operacoes[s.id()] = getattr(t, origem)
            _trocar(f, t, s)
    return operacoes


def _materiais(f, oh):  # perfis e constituintes -> material simples ou lista
    for u in f.by_type("IfcMaterialProfileSetUsage"):
        _trocar(f, u, u.ForProfileSet)
    for classe, itens in (("IfcMaterialProfileSet", "MaterialProfiles"), ("IfcMaterialConstituentSet", "MaterialConstituents")):
        for s in f.by_type(classe):
            partes = getattr(s, itens) or ()
            mats = [p.Material for p in partes if p.Material]
            if not mats:
                raise _sem_equivalente(f"{classe} sem material")
            if classe == "IfcMaterialProfileSet" and len(partes) == 1 and partes[0].Profile:
                _secao(f, s, partes[0].Profile, oh)
            _trocar(f, s, mats[0] if len(mats) == 1 else f.createIfcMaterialList(mats))


def _secao(f, conjunto, perfil, oh):  # a forma já está na geometria; OBIM_Secao deixa o tipo editável
    tipos = [t for r in f.get_inverse(conjunto) if r.is_a("IfcRelAssociatesMaterial") for t in r.RelatedObjects]
    for t in tipos:
        coluna = t.is_a("IfcColumnType")
        if not (coluna or t.is_a("IfcBeamType")) or any(p.Name == "OBIM_Secao" for p in t.HasPropertySets or ()):
            continue
        if perfil.is_a() == "IfcRectangleProfileDef":  # classe exata: oco e arredondado não são retângulo
            v = [("Forma", "IfcLabel", "retangular"), ("Largura", "IfcLengthMeasure", perfil.XDim),
                 ("Profundidade" if coluna else "Altura", "IfcLengthMeasure", perfil.YDim)]
        elif perfil.is_a() == "IfcCircleProfileDef" and coluna:
            v = [("Forma", "IfcLabel", "circular"), ("Diametro", "IfcLengthMeasure", 2 * perfil.Radius)]
        else:
            continue
        _pset(f, t, oh, "OBIM_Secao", v)


def _arco(a, m, b):  # pontos intermediários do arco a-m-b (2D ou 3D), sem os extremos
    p, u, v = (numpy.resize([*x, 0.0], 3) for x in (a, numpy.subtract(m, a), numpy.subtract(b, a)))  # 2D ganha z = 0
    n = numpy.cross(u, v)
    n2 = n @ n
    if n2 <= 1e-12 * (u @ u) * (v @ v):  # alinhados: é uma reta
        return [m]
    c = (u @ u * numpy.cross(v, n) + v @ v * numpy.cross(n, u)) / (2 * n2)  # centro, relativo a `a`
    e1 = -c
    e2 = numpy.cross(n / numpy.sqrt(n2), e1)
    passos = numpy.arctan2((v - c) @ e2, (v - c) @ e1) % (2 * numpy.pi) * numpy.arange(1, _ARCO) / _ARCO
    return [tuple(float(x) for x in (p + c + e1 * numpy.cos(t) + e2 * numpy.sin(t))[:len(a)]) for t in passos]


def _curvas(f, avisos):
    for c in f.by_type("IfcIndexedPolyCurve"):
        if any(seg.is_a("IfcArcIndex") for seg in c.Segments or ()):  # os trechos mudam: início e fim dados cortariam a peça
            for s in f.get_inverse(c):
                if getattr(s, "Directrix", None) == c and (s.StartParam or s.EndParam is not None):
                    raise _sem_equivalente(f"{s.is_a()} com início e fim sobre arco")
        coords, novo = c.Points.CoordList, f.createIfcCartesianPoint
        cps = {i: novo(p) for i, p in enumerate(coords, 1)}
        pts = [] if c.Segments else list(cps.values())
        for seg in c.Segments or ():
            idx = seg.wrappedValue
            trecho = [cps[i] for i in idx]
            if seg.is_a("IfcArcIndex"):
                trecho[1:-1] = map(novo, _arco(*(coords[i - 1] for i in idx)))
                avisos["arco (aproximado por trechos retos)"] += 1
            pts += trecho[1:] if pts and pts[-1] == trecho[0] else trecho
        _trocar(f, c, f.createIfcPolyline(pts))
        for p in cps.values():
            if not f.get_total_inverses(p):
                f.remove(p)
    # parâmetro vazio no IFC4 = curva inteira; o Migrator poria 1.0 e cortaria a peça
    for s in f.by_type("IfcSweptDiskSolid") + f.by_type("IfcSurfaceCurveSweptAreaSolid"):
        if s.EndParam is None or s.StartParam is None:
            if not s.Directrix.is_a("IfcPolyline"):
                raise _sem_equivalente(f"{s.is_a()} sem início e fim na curva")
            s.StartParam = 0.0 if s.StartParam is None else s.StartParam
            s.EndParam = float(len(s.Directrix.Points) - 1) if s.EndParam is None else s.EndParam


def _malhas(f, avisos):
    reps = set()
    for fs in f.by_type("IfcPolygonalFaceSet") + f.by_type("IfcTriangulatedFaceSet"):
        pts = [f.createIfcCartesianPoint(p) for p in fs.Coordinates.CoordList]
        pn, tri, faces = fs.PnIndex, fs.is_a("IfcTriangulatedFaceSet"), []
        for face in fs.CoordIndex if tri else fs.Faces:
            aneis = [face] if tri else [face.CoordIndex, *(getattr(face, "InnerCoordIndices", None) or ())]
            faces.append(f.createIfcFace([f.create_entity("IfcFaceOuterBound" if n == 0 else "IfcFaceBound",
                f.createIfcPolyLoop([pts[(pn[i - 1] if pn else i) - 1] for i in anel]), True) for n, anel in enumerate(aneis)]))
        reps.update(r for r in f.get_inverse(fs) if r.is_a("IfcShapeRepresentation"))
        _trocar(f, fs, f.createIfcFacetedBrep(f.createIfcClosedShell(faces)))
        avisos["malha convertida em sólido facetado" + (" (malha aberta)" if fs.Closed is False else "")] += 1
    for r in reps:
        if all(i.is_a("IfcFacetedBrep") for i in r.Items):
            r.RepresentationType = "Brep"


def _adaptar(f, avisos):  # o que o 2x3 não aceita: recusar se mudaria a forma, senão tirar e avisar
    for p in f.by_type("IfcIShapeProfileDef") + f.by_type("IfcAsymmetricIShapeProfileDef"):
        for nome, valor in p.get_info().items():  # o 2x3 não tem esses atributos: a forma mudaria calada
            if nome.endswith(("FlangeSlope", "FlangeEdgeRadius")) and valor:
                raise _sem_equivalente(f"{p.is_a()} com {nome}")
    for aspecto in f.by_type("IfcShapeAspect"):
        de = aspecto.PartOfProductDefinitionShape
        if not (de and de.is_a("IfcProductDefinitionShape")):  # no 2x3 o aspecto só serve à peça
            formas = aspecto.ShapeRepresentations
            f.remove(aspecto)
            for forma in formas:
                if all(i.is_a("IfcPresentationLayerAssignment") for i in f.get_inverse(forma)):
                    f.remove(forma)
            avisos["aspecto de forma que não é de peça retirado"] += 1
    for ref in f.by_type("IfcClassificationReference"):
        raiz, vistos = ref.ReferencedSource, {ref}
        while raiz and raiz.is_a("IfcClassificationReference") and raiz not in vistos:
            vistos.add(raiz)
            raiz = raiz.ReferencedSource
        if raiz != ref.ReferencedSource:
            ref.ReferencedSource = raiz
            avisos["classificação em níveis ligada direto à tabela"] += 1
    for tabela in f.by_type("IfcClassification"):  # no 2x3 a peça não aponta para a tabela, só para um item dela
        if diretas := [r for r in f.get_inverse(tabela) if r.is_a("IfcRelAssociatesClassification")]:
            item = f.create_entity("IfcClassificationReference", Name=tabela.Name, ReferencedSource=tabela)
            for r in diretas:
                r.RelatingClassification = item
            avisos["classificação sem item ganhou um com o nome da tabela"] += 1
    for r in f.by_type("IfcRelDeclares"):  # só de tipos: o 2x3 dispensa; com outra coisa, a conversão recusa
        if all(d.is_a("IfcTypeObject") for d in r.RelatedDefinitions):
            f.remove(r)
            avisos["declaração de tipos no projeto (IfcRelDeclares) retirada"] = 1


def _perdas(f, g, m, avisos):  # atributos da peça que o 2x3 não tem
    for e in f.by_type("IfcStairFlight"):
        m.migrate(e, g).NumberOfRiser = e.NumberOfRisers  # só o nome muda
    if any(p.SetPointValue is not None for p in f.by_type("IfcPropertyBoundedValue")):
        avisos["valor de ajuste (SetPointValue) de propriedade retirado"] = 1
    for classe, attr in (("IfcDoor", "OperationType"), ("IfcWindow", "PartitioningType")):
        for e in f.by_type(classe):
            if getattr(e, attr) not in (None, "NOTDEFINED") and not UE.get_type(e):
                avisos[f"{attr} de {classe} sem tipo retirado"] += 1
    for e in f.by_type("IfcObject"):
        valor = getattr(e, "PredefinedType", None)
        if valor not in (None, "NOTDEFINED"):
            n = m.migrate(e, g)
            if valor not in [getattr(n, a, None) for a in ("PredefinedType", "ShapeType", "InteriorOrExteriorSpace")]:
                avisos[f"PredefinedType de {e.is_a()} retirado"] += 1


def _preparar_4(f, avisos):  # muda só a cópia IFC4, antes de migrar
    for classe in _RECUSADAS + _ABSTRATAS:
        if f.by_type(classe, include_subtypes=classe not in _ABSTRATAS):
            raise _sem_equivalente(classe)
    for e in f.by_type("IfcCoordinateOperation") + f.by_type("IfcCoordinateReferenceSystem"):
        avisos["georreferência retirada (o IFC 2x3 não tem)"] = 1
        f.remove(e)
    _adaptar(f, avisos)
    oh, operacoes = _autoria(f), _esquadrias(f)
    _materiais(f, oh)
    _curvas(f, avisos)
    _malhas(f, avisos)
    for e in f.by_type("IfcCovering") + f.by_type("IfcCoveringType"):
        if e.PredefinedType == "SKIRTINGBOARD":
            e.PredefinedType = "USERDEFINED"
            setattr(e, "ElementType" if e.is_a("IfcCoveringType") else "ObjectType", "SKIRTINGBOARD")
    for t in f.by_type("IfcSlabType") + f.by_type("IfcCoveringType"):  # 2x3 não tem a função da camada
        m = UE.get_material(t)
        if m and m.is_a("IfcMaterialLayerSet") and not any(p.Name == "OBIM_Camadas" for p in t.HasPropertySets or ()):
            funcoes = [pisos._CAT_INV.get(c.Category) for c in m.MaterialLayers]
            if all(funcoes):
                _pset(f, t, oh, "OBIM_Camadas", [("Funcoes", "IfcLabel", ";".join(funcoes))])
    for s in f.by_type("IfcSurfaceStyleShading", include_subtypes=False):  # no 2x3 só o Rendering guarda transparência
        if s.Transparency:
            _trocar(f, s, f.createIfcSurfaceStyleRendering(s.SurfaceColour, s.Transparency, ReflectanceMethod="NOTDEFINED"))
            f.remove(s)
    return operacoes


class _Migrador(Migrator):
    def migrate(self, element, new_file, *a, **k):
        try:
            if element.id() == 0 and element.is_a() in _VALORES:
                return new_file.create_entity(_VALORES[element.is_a()], element.wrappedValue)
            return super().migrate(element, new_file, *a, **k)
        except ExportacaoInvalida:
            raise
        except Exception as e:  # noqa: BLE001 - entidade pela metade: abortar sem arquivo
            raise _sem_equivalente(element.is_a()) from e


def _enums(f, g, m):  # valor que o 2x3 não tem fica vazio sem erro: preencher
    esquema, cache = ifcopenshell.schema_by_name("IFC2X3"), {}
    for velho, novo in m.migrated_ids.items():
        e = g.by_id(novo)
        if e.is_a() not in cache:
            decl, lista = esquema.declaration_by_name(e.is_a()), cache.setdefault(e.is_a(), [])
            for a, derivado in zip(decl.all_attributes(), decl.derived()):
                tipo = a.type_of_attribute().as_named_type()
                enum = tipo and tipo.declared_type().as_enumeration_type()
                if enum and not derivado:
                    lista.append((a.name(), a.optional(), enum.enumeration_items()))
        for nome, opcional, itens in cache[e.is_a()]:
            if getattr(e, nome) is None and (not opcional or getattr(f.by_id(velho), nome, None) is not None):
                valor = "NOTDEFINED" if "NOTDEFINED" in itens else m.default_values.get(nome, "USERDEFINED")
                if valor not in itens:
                    raise _sem_equivalente(f"{e.is_a()}.{nome}")
                setattr(e, nome, valor)


def _converter(f, avisos):
    operacoes = _preparar_4(f, avisos)
    g, m = ifcopenshell.file(schema="IFC2X3"), _Migrador(fallback_element_to_proxy=True)
    m.class_4_to_2x3.update(_TROCAS)
    for e in f:
        if e.is_a() not in _PULAR:
            m.migrate(e, g)
    for e in f.by_type("IfcElement") + f.by_type("IfcElementType") + f.by_type("IfcExternalSpatialElement"):
        if e.is_a() in _PULAR:
            continue
        n = m.migrate(e, g)
        if n.is_a() != e.is_a():
            if n.is_a().startswith("IfcBuildingElementProxy"):
                campo = "ElementType" if e.is_a("IfcElementType") else "ObjectType"
                setattr(n, campo, getattr(n, campo) or e.is_a())
            avisos[f"{e.is_a()} virou {n.is_a()}"] += 1
    refs = {}  # no 2x3 é o documento que aponta para as referências
    for r in f.by_type("IfcDocumentReference"):
        if r.ReferencedDocument:
            refs.setdefault(r.ReferencedDocument, []).append(m.migrate(r, g))
    for doc, lista in refs.items():
        m.migrate(doc, g).DocumentReferences = lista
    for ident, op in operacoes.items():  # só agora: o Style do IFC4 não aceita a divisão de janela
        s = m.migrate(f.by_id(ident), g)
        try:
            s.OperationType = op or "NOTDEFINED"
        except (TypeError, ValueError, RuntimeError):  # fora da lista do 2x3
            s.OperationType = "NOTDEFINED"
    g.header.file_description.description = ("ViewDefinition [CoordinationView_V2.0]",)
    _perdas(f, g, m, avisos)
    _enums(f, g, m)
    for item in g.by_type("IfcStyledItem", include_subtypes=False):  # no 2x3 o estilo vem sempre dentro de um Assignment
        if not all(s.is_a("IfcPresentationStyleAssignment") for s in item.Styles):
            planos = [x for s in item.Styles for x in (s.Styles if s.is_a("IfcPresentationStyleAssignment") else [s])]
            item.Styles = [g.createIfcPresentationStyleAssignment(planos)]
    return g


def exportar(sessao, destino, aberto=None):
    """Grava em `destino` uma cópia IFC 2x3 do modelo da sessão; `aberto` é o IFC aberto (ou None)."""
    destino, avisos = Path(destino), Counter()
    try:
        _recusar_destino(destino, aberto)
        with sessao.ler() as vivo:
            texto = vivo.to_string()
        f = ifcopenshell.file.from_string(texto)
        if f.schema not in ("IFC4", "IFC2X3"):
            raise ExportacaoInvalida(f"Projeto em {f.schema}: a cópia em 2x3 só sai de projeto IFC4 ou IFC 2x3.")
        _limpar(f)
        antes = {e.GlobalId: e.is_a() for e in f.by_type("IfcObjectDefinition")}
        g = f if f.schema == "IFC2X3" else _converter(f, avisos)
        faltam = antes.keys() - {e.GlobalId for e in g.by_type("IfcObjectDefinition")}
        if faltam:
            raise ExportacaoInvalida(f"A conversão perderia peças ({', '.join(sorted({antes[i] for i in faltam}))}). Nada foi gravado.")
        try:
            GA.confirmar(GA.preparar(destino, lambda tmp: g.write(str(tmp)), conferir=GA.conferir_ifc))
        except GA.FalhaGravacao as e:
            if not e.gravado:
                GA.limpar_temporarios(destino)
                raise ExportacaoInvalida(f"Não foi possível gravar {destino.name}: {GA._TEXTO[e.motivo]}.") from e
            avisos["a cópia foi gravada, mas o disco não confirmou a pasta"] = 1  # a troca já aconteceu
    except ExportacaoInvalida:
        raise
    except Exception as e:  # noqa: BLE001
        raise ExportacaoInvalida(f"Não foi possível exportar a cópia: {e}") from e
    return Resultado(destino, tuple(f"{t} ({n})" if n > 1 else t for t, n in avisos.items()))
