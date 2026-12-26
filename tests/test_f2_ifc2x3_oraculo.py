# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-IFC2X3-C1: exportar cópia do MODELO em IFC 2x3 (sem plantas, cortes, pranchas e desenhos 2D).
API fixada (app/openbim_app/exportar_ifc2x3.py):
  exportar(sessao, destino, aberto=None) -> Resultado(caminho: Path, avisos: tuple[str, ...])
      sessao: SessaoModelo; destino: .ifc; aberto: caminho do IFC aberto (None = projeto sem arquivo).
  ExportacaoInvalida(ValueError): toda recusa ou falha, com mensagem em pt-BR; pasta de destino igual a antes.
Fontes: ficha docs/research/exportar-ifc2x3.md; esquemas IFC4 e IFC2X3 da buildingSMART (lidos pelo ifcopenshell).
Hoje falha: o módulo não existe."""
import math
import os
import tempfile
import threading
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.unit as UU
import numpy
import pytest
from ifcopenshell.util.schema import Migrator

from openbim_app import desenho2d, eixos, esquadrias as ES, estrutura as ET, forros, paredes as PA, pisos as PI
from openbim_app import rodapes as RO, rodapes_tipos as RT, vistas_ifc as V
from s05_conteudo_aux import foto
from test_f2_s06_c1a_oraculo import casa_ok, valido

QUARTO = ((0.0, 0.0), (5.0, 0.0), (5.0, 4.0), (0.0, 4.0))
novo_guid = ifcopenshell.guid.new


def _mod():
    from openbim_app import exportar_ifc2x3
    return exportar_ifc2x3


# ---------- montagem ----------

def _abrir(f):  # com o Historico aberto, editar f fora de transação dá erro: vale também para o exportador
    from openbim_app.lateral import Lateral
    from openbim_app.sessao_modelo import SessaoModelo
    from openbim_app.transacao import Historico
    s, lat = SessaoModelo(f), Lateral()
    return SimpleNamespace(f=f, s=s, h=Historico(s, lat), lat=lat)


def _terreo(f):
    return min(f.by_type("IfcBuildingStorey"), key=lambda n: n.Elevation or 0.0)


def _oh(f):
    return next(iter(f.by_type("IfcOwnerHistory")), None)


def _lugar(f, ponto=(0.0, 0.0, 0.0)):
    k = 1 / UU.calculate_unit_scale(f)
    p = f.createIfcCartesianPoint(tuple(c * k for c in ponto))
    return f.createIfcLocalPlacement(_terreo(f).ObjectPlacement, f.createIfcAxis2Placement3D(p))


def _corpo(f, item, tipo):
    ctx = next(c for c in f.by_type("IfcGeometricRepresentationContext", include_subtypes=False) if c.ContextType == "Model")
    sub = next((c for c in f.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body"), ctx)
    return f.createIfcProductDefinitionShape(None, None, [f.createIfcShapeRepresentation(sub, "Body", tipo, [item])])


def _extrusao(f, perfil, altura=1.0):
    k = 1 / UU.calculate_unit_scale(f)
    return f.createIfcExtrudedAreaSolid(perfil, None, f.createIfcDirection((0.0, 0.0, 1.0)), altura * k)


def _caixa(f, x=1.0, y=0.5, z=0.8):
    k = 1 / UU.calculate_unit_scale(f)
    return _extrusao(f, f.createIfcRectangleProfileDef("AREA", None, None, x * k, y * k), z)


def _peca(f, classe, nome, item=None, tipo="SweptSolid", ponto=(8.0, 1.0, 0.0), **kw):
    e = f.create_entity(classe, novo_guid(), _oh(f), nome, ObjectPlacement=_lugar(f, ponto),
                        Representation=None if item is None else _corpo(f, item, tipo), **kw)
    f.create_entity("IfcRelContainedInSpatialStructure", novo_guid(), _oh(f), RelatedElements=[e], RelatingStructure=_terreo(f))
    return e


def _pset(f, e, nome, **valores):  # valores: nome=(classe do valor, valor)
    ps = f.createIfcPropertySet(novo_guid(), _oh(f), nome, None, [
        f.createIfcPropertySingleValue(n, None, f.create_entity(c, v), None) for n, (c, v) in valores.items()])
    f.create_entity("IfcRelDefinesByProperties", novo_guid(), _oh(f), RelatedObjects=[e], RelatingPropertyDefinition=ps)


def _carimbar(f):
    _pset(f, f.by_type("IfcProject")[0], "OBIM_Project", SideId=("IfcText", "lado-secreto"), Revision=("IfcInteger", 7))


def _vistas(f):  # antes de abrir o Historico; devolve o que falta desenhar com ele
    n = _terreo(f)
    planta = V.criar_planta_do_pavimento(f, n, "Planta X")
    corte = V.criar_corte(f, "Corte A", (0.0, 2.0), (5.0, 2.0), (2.0, 4.0), 3.0, (-0.5, 3.5))
    V.criar_prancha(f, "A-901", "Prancha X")
    V.colocar_vista(f, "A-901", planta)
    return planta, corte


def _desenhos(x, planta, corte):
    linha = sorted(desenho2d.LINHAS)[0]
    desenho2d.criar_linha(x.s, x.h, planta, [(0.0, 0.0), (1.0, 1.0)], linha)
    desenho2d.criar_area(x.s, x.h, corte, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)], sorted(desenho2d.PREENCHIMENTOS)[0], linha)


def _projeto(unidade):
    f = casa_ok("IFC4", unidade)
    vistas = _vistas(f)
    x = _abrir(f)
    s, h = x.s, x.h
    n = _terreo(f).GlobalId
    tp = PA.criar_tipo_camadas(s, h, "Parede 3", [("Reboco", 0.02, "acabamento"), ("Tijolo", 0.11, "estrutura"), ("Gesso", 0.02, "acabamento")])
    ws = [PA.criar(s, h, PA.Geo(n, a, b, 0.0, 2.8, 0.15, "eixo", tp)) for a, b in zip(QUARTO, QUARTO[1:] + QUARTO[:1])]
    tpo = ES.criar_tipo(s, h, "porta", *ES.FABRICA_PORTAS[1])
    tja = ES.criar_tipo(s, h, "janela", *ES.FABRICA_JANELAS[1])
    ES.criar(s, h, ES.GeoEsquadria("porta", ws[0], 1.5, 0.80, 2.10, None, True, False, tpo))
    ES.criar(s, h, ES.GeoEsquadria("janela", ws[2], 2.0, 1.20, 1.20, 1.0, None, None, tja))
    tpi = PI.criar_tipo(s, h, "Piso X", [("Concreto", 0.10, "estrutura"), ("Cerâmica", 0.01, "acabamento")])
    furo = ((1.0, 1.0), (2.0, 1.0), (2.0, 2.0), (1.0, 2.0))
    PI.criar(s, h, PI.GeoPiso(n, (PI.Regiao(QUARTO, (furo,)),), 0.0, tpi, False))
    tfo = forros.criar_tipo(s, h, "Forro X", [("Gesso", 0.0125, "acabamento")])
    forros.criar(s, h, forros.GeoForro(n, (PI.Regiao(QUARTO, ()),), 2.6, tfo))
    RO.criar(s, h, RO.faces_do_comodo(f, n, (2.5, 2.0)), tipo=RT.criar_tipo(s, h, *RT.TIPOS_FABRICA[1]))
    ET.criar_pilar(s, h, ET.GeoPilar(n, (7.0, 2.0), 0.0, 2.8, "retangular", 0.25, 0.4, None, 0.3, True, None), fabrica=("Pilar R", "Concreto"))
    ET.criar_pilar(s, h, ET.GeoPilar(n, (7.0, 4.0), 0.0, 2.8, "circular", None, None, 0.3, 0.0, True, None), fabrica=("Pilar C", "Concreto"))
    ET.criar_viga(s, h, ET.GeoViga(n, (7.0, 2.0), (7.0, 4.0), -0.1, 0.2, 0.4, None), fabrica=("Viga X", "Concreto"))
    eixos.aplicar_grade(s, h, [("A", 0.0), ("B", 4.0)], [("1", 0.0), ("2", 5.0)])
    _desenhos(x, *vistas)
    h.encerrar()
    # o que o programa ainda não cria, mas abre
    _peca(f, "IfcRoof", "Telhado", _caixa(f, 5.0, 4.0, 0.1), ponto=(2.5, 2.0, 3.0))
    _peca(f, "IfcStair", "Escada", _caixa(f, 1.0, 3.0, 1.0))
    amb = f.create_entity("IfcSpace", novo_guid(), _oh(f), "Sala", ObjectPlacement=_lugar(f, (2.5, 2.0, 0.0)),
                          Representation=_corpo(f, _caixa(f, 4.0, 3.0, 2.6), "SweptSolid"), LongName="Sala de estar")
    f.create_entity("IfcRelAggregates", novo_guid(), _oh(f), RelatingObject=_terreo(f), RelatedObjects=[amb])
    cor = _caixa(f)
    f.createIfcStyledItem(cor, [f.createIfcSurfaceStyle("Vermelho", "BOTH", [
        f.createIfcSurfaceStyleRendering(f.createIfcColourRgb(None, 0.9, 0.1, 0.2), 0.25, ReflectanceMethod="NOTDEFINED")])], None)
    p = _peca(f, "IfcBuildingElementProxy", "Colorido", cor, ponto=(9.0, 3.0, 0.0))
    _pset(f, p, "Pset_X", Texto=("IfcLabel", "ação"), Numero=("IfcReal", 1.5), Sim=("IfcBoolean", True))
    _carimbar(f)
    valido(f)  # a origem precisa ser válida para a cópia ser cobrada
    return _abrir(f)


@pytest.fixture(scope="module", params=["MILLIMETRE", "METRE"], ids=["mm", "m"])
def caso(request, tmp_path_factory):  # exporta uma vez; os testes abaixo só leem
    x = _projeto(request.param)
    pasta = tmp_path_factory.mktemp("copia")
    x.antes, x.marca = foto(x.f, x.lat), x.h.marca_ifc
    x.r = _mod().exportar(x.s, pasta / "Casa-2x3.ifc")
    x.pasta, x.g = pasta, ifcopenshell.open(str(pasta / "Casa-2x3.ifc"))
    yield x
    x.h.encerrar()


def _simples(unidade="METRE"):  # sem Historico: o teste ainda edita f à mão
    from openbim_app.sessao_modelo import SessaoModelo
    f = casa_ok("IFC4", unidade)
    for v in [a.GlobalId for a in f.by_type("IfcAnnotation")]:
        V.apagar_vista(f, v)
    return SimpleNamespace(f=f, s=SessaoModelo(f), peca=_peca(f, "IfcBuildingElementProxy", "Caixa", _caixa(f)).GlobalId)


def _exportar(x, tmp_path):
    r = _mod().exportar(x.s, tmp_path / "c.ifc")
    return r, ifcopenshell.open(str(tmp_path / "c.ifc"))


# ---------- comparação ----------

def _vista(e):  # DRAWING, ou anotação que pertence a um grupo DRAWING
    return e.is_a("IfcAnnotation") and (e.ObjectType == "DRAWING" or any(
        r.is_a("IfcRelAssignsToGroup") and r.RelatingGroup.ObjectType == "DRAWING" for r in e.HasAssignments))


def _objetos(f):
    return {e.GlobalId: e for e in f.by_type("IfcObjectDefinition")
            if not _vista(e) and not (e.is_a("IfcGroup") and e.ObjectType in ("DRAWING", "DRAWINGS"))}


def _forma(e):  # caixa, volume, área e centro em metros no mundo, mais as cores; None = sem corpo
    if not e.is_a("IfcProduct") or e.Representation is None or e.is_a("IfcAnnotation") or e.is_a("IfcGrid"):
        return None
    aj = ifcopenshell.geom.settings()
    aj.set("use-world-coords", True)
    m = ifcopenshell.geom.create_shape(aj, e).geometry
    v = numpy.array(m.verts).reshape(-1, 3)
    a, b, c = (v[numpy.array(m.faces).reshape(-1, 3)[:, i]] for i in range(3))
    n = numpy.cross(b - a, c - a)
    area = numpy.linalg.norm(n, axis=1) / 2
    centro = ((a + b + c) / 3 * area[:, None]).sum(axis=0) / area.sum()
    med = numpy.concatenate([v.min(axis=0), v.max(axis=0), centro, [area.sum(), (a * numpy.cross(b, c)).sum() / 6]])
    cores = sorted(tuple(round(x, 4) for x in (t.diffuse.r(), t.diffuse.g(), t.diffuse.b(), t.transparency if t.has_transparency() else 0.0))
                   for t in m.materials)
    return med, cores


def _materiais(e):  # [(nome, espessura)], mais o encaixe da camada
    m, uso = UE.get_material(e), None
    if m is None:
        return None
    if m.is_a("IfcMaterialLayerSetUsage"):
        uso, m = (m.LayerSetDirection, m.DirectionSense, round(m.OffsetFromReferenceLine, 6)), m.ForLayerSet
    if m.is_a("IfcMaterialLayerSet"):
        return uso, [(c.Material.Name, round(c.LayerThickness, 6)) for c in m.MaterialLayers]
    if m.is_a("IfcMaterialProfileSetUsage"):
        m = m.ForProfileSet
    if m.is_a("IfcMaterialProfileSet"):
        return None, [(p.Material.Name, None) for p in m.MaterialProfiles]
    if m.is_a("IfcMaterialConstituentSet"):
        return None, sorted((c.Material.Name, None) for c in m.MaterialConstituents)
    if m.is_a("IfcMaterialList"):
        return None, sorted((c.Name, None) for c in m.Materials)
    return None, [(m.Name, None)]


def _psets(e):
    return {n: {k: v for k, v in p.items() if k != "id"} for n, p in UE.get_psets(e, psets_only=True).items() if n != "OBIM_Project"}


def _gid(e):
    return None if e is None else e.GlobalId


def _lacos(e):  # contêiner, pai, tipo, vão e quem o preenche
    pai = UE.get_aggregate(e)
    vao = quem = None
    if e.is_a("IfcOpeningElement"):
        vao = [r.RelatingBuildingElement.GlobalId for r in e.VoidsElements]
        quem = sorted(r.RelatedBuildingElement.GlobalId for r in e.HasFillings)
    cont = UE.get_container(e, should_get_direct=True) if e.is_a("IfcElement") or e.is_a("IfcGrid") or e.is_a("IfcAnnotation") else None
    return _gid(cont), _gid(pai), _gid(UE.get_type(e)) if e.is_a("IfcObject") else None, vao, quem


TROCAS = {"IfcDoorType": "IfcDoorStyle", "IfcWindowType": "IfcWindowStyle"}


def _conferir(f, g, tol=1e-6):
    a, b = _objetos(f), _objetos(g)
    assert set(a) == set(b), ("sumiu", [a[k] for k in set(a) - set(b)], "apareceu", [b[k] for k in set(b) - set(a)])
    nomes = {d.name() for d in ifcopenshell.schema_by_name("IFC2X3").entities()}
    for k, e in a.items():
        c, rot = b[k], str(e)
        if (classe := TROCAS.get(e.is_a(), e.is_a())) in nomes:
            assert c.is_a() == classe, rot
        elif c.is_a() == "IfcBuildingElementProxy":
            assert e.is_a() in (e.ObjectType, c.ObjectType) or e.ObjectType, rot  # não esconder a troca
        else:
            assert e.is_a(c.is_a()) and c.is_a() != "IfcElement", rot  # ancestral do 2x3 (móvel -> IfcFurnishingElement)
        assert (c.Name, c.Description) == (e.Name, e.Description), rot
        assert _lacos(c) == _lacos(e), rot
        assert _materiais(c) == _materiais(e), rot
        pa, pb = _psets(e), _psets(c)
        assert {n: pb.get(n) for n in pa} == pa, rot
        assert set(pb) - set(pa) <= {"OBIM_Secao", "OBIM_Camadas"}, rot
        fa, fb = _forma(e), _forma(c)
        assert (fa is None) == (fb is None), rot
        if fa:
            numpy.testing.assert_allclose(fb[0], fa[0], rtol=0, atol=tol, err_msg=rot)
            assert fb[1] == fa[1], rot


# ---------- 1. projeto do programa ----------

def test_reabre_como_2x3_valido(caso):
    assert caso.g.schema == "IFC2X3"
    assert "CoordinationView" in " ".join(caso.g.header.file_description.description)
    valido(caso.g)


def test_nada_some_e_forma_igual(caso):
    assert {"IfcWall", "IfcDoor", "IfcWindow", "IfcSlab", "IfcCovering", "IfcColumn", "IfcBeam", "IfcGrid", "IfcRoof", "IfcStair",
            "IfcSpace", "IfcOpeningElement"} <= {e.is_a() for e in _objetos(caso.f).values()}
    _conferir(caso.f, caso.g)


def test_so_o_modelo_sem_vistas_nem_carimbo(caso):
    assert caso.f.by_type("IfcAnnotation") and caso.f.by_type("IfcDocumentInformation")
    g = caso.g
    assert not g.by_type("IfcAnnotation") and not g.by_type("IfcDocumentInformation") and not g.by_type("IfcDocumentReference")
    assert not [r for r in g.by_type("IfcGroup") if r.ObjectType in ("DRAWING", "DRAWINGS")]
    dados = (caso.pasta / "Casa-2x3.ifc").read_bytes()
    for texto in (b"OBIM_Project", b"lado-secreto", b"EPset_Drawing", b"A-901", b"Corte A"):
        assert texto not in dados, texto


def test_so_um_arquivo_e_sem_obim(caso):
    assert [p.name for p in caso.pasta.iterdir()] == ["Casa-2x3.ifc"]
    assert caso.r.caminho == caso.pasta / "Casa-2x3.ifc" and isinstance(caso.r.avisos, tuple)


def test_original_intacto(caso):
    assert foto(caso.f, caso.lat) == caso.antes and caso.h.marca_ifc == caso.marca
    assert caso.f.schema == "IFC4"


def test_programa_le_a_copia_igual(caso):
    f, g = caso.f, caso.g
    leitores = [("IfcDoor", ES), ("IfcWindow", ES), ("IfcSlab", PI),
                ("IfcColumn", SimpleNamespace(reconhecer_editavel=ET.reconhecer_editavel_pilar, ler=ET.ler_pilar)),
                ("IfcBeam", SimpleNamespace(reconhecer_editavel=ET.reconhecer_editavel_viga, ler=ET.ler_viga))]
    for classe, m in leitores:
        for e in f.by_type(classe):
            assert m.reconhecer_editavel(f, e.GlobalId).estado == "editavel", e
            assert m.reconhecer_editavel(g, e.GlobalId).estado == "editavel", e
            assert repr(m.ler(g, e.GlobalId)) == repr(m.ler(f, e.GlobalId))
    for e in f.by_type("IfcCovering"):
        m = forros if e.PredefinedType == "CEILING" else RO
        assert m.reconhecer_editavel(f, e.GlobalId).estado == m.reconhecer_editavel(g, e.GlobalId).estado == "editavel", e
    for listar in (lambda a: ES.listar_tipos(a, "porta"), lambda a: ES.listar_tipos(a, "janela"), PI.listar_tipos, forros.listar_tipos,
                   RT.listar_tipos, ET.listar_tipos_pilar, ET.listar_tipos_viga, lambda a: [eixos.ler_grade(a)]):
        assert sorted(map(repr, listar(g))) == sorted(map(repr, listar(f)))


def test_rodape_e_enum_da_esquadria(caso):
    rod = [c for c in caso.g.by_type("IfcCovering") if c.PredefinedType == "USERDEFINED"]
    assert len(rod) == sum(c.PredefinedType == "SKIRTINGBOARD" for c in caso.f.by_type("IfcCovering")) > 0
    assert {c.ObjectType for c in rod} == {"SKIRTINGBOARD"}
    for t, attr in [(t, "OperationType") for t in caso.f.by_type("IfcDoorType")] + [(t, "PartitioningType") for t in caso.f.by_type("IfcWindowType")]:
        assert caso.g.by_guid(t.GlobalId).OperationType == getattr(t, attr)


def test_autoria_no_maximo_uma_nova(caso):
    assert len(caso.g.by_type("IfcOwnerHistory")) <= len(caso.f.by_type("IfcOwnerHistory")) + 1


# ---------- 2. arquivo de terceiro ----------

def test_autoria_de_terceiro_fica(tmp_path):
    x = _simples()
    f = x.f
    org = f.createIfcOrganization(None, "Escritório Z")
    oh = f.createIfcOwnerHistory(f.createIfcPersonAndOrganization(f.createIfcPerson(None, "Zed"), org),
                                 f.createIfcApplication(org, "9", "Outro", "outro"), None, "NOCHANGE", None, None, None, 1234567)
    f.by_guid(x.peca).OwnerHistory = oh
    _, g = _exportar(x, tmp_path)
    assert g.by_guid(x.peca).OwnerHistory.CreationDate == 1234567
    assert g.by_guid(x.peca).OwnerHistory.OwningUser.ThePerson.FamilyName == "Zed"


def test_anotacao_e_documento_que_nao_sao_de_vista_ficam(tmp_path):
    x = _simples()
    f = x.f
    nota = _peca(f, "IfcAnnotation", "Nota do colega")
    doc = f.create_entity("IfcDocumentInformation", Identification="MEM-1", Name="Memorial")
    f.create_entity("IfcRelAssociatesDocument", novo_guid(), _oh(f), RelatedObjects=[f.by_guid(x.peca)], RelatingDocument=doc)
    grupo = f.create_entity("IfcGroup", novo_guid(), _oh(f), "Etapa 1")
    f.create_entity("IfcRelAssignsToGroup", novo_guid(), _oh(f), RelatedObjects=[f.by_guid(x.peca)], RelatingGroup=grupo)
    _, g = _exportar(x, tmp_path)
    assert g.by_guid(nota.GlobalId).Name == "Nota do colega"
    assert [(d.DocumentId, d.Name) for d in g.by_type("IfcDocumentInformation")] == [("MEM-1", "Memorial")]
    assert [[o.GlobalId for o in r.RelatedObjects] for r in g.by_type("IfcRelAssignsToGroup")] == [[x.peca]]
    _conferir(f, g)


def _malha(f, poligonal, pn=False, fechada=True):
    k = 1 / UU.calculate_unit_scale(f)
    c = f.createIfcCartesianPointList3D([tuple(v * k for v in p) for p in
                                        [(0., 0., 0.), (1., 0., 0.), (1., 1., 0.), (0., 1., 0.), (0., 0., 2.), (1., 0., 2.), (1., 1., 2.), (0., 1., 2.)]])
    q = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]
    q = q if fechada else q[:1] + q[2:]  # sem a tampa
    ordem = None
    if pn:  # índice indireto: a posição i aponta para o ponto ordem[i]
        ordem = (8, 7, 6, 5, 4, 3, 2, 1)
        q = [tuple(9 - i for i in face) for face in q]
    if poligonal:
        return f.createIfcPolygonalFaceSet(c, fechada, [f.createIfcIndexedPolygonalFace(face) for face in q], ordem)
    tri = [t for a, b, d, e in q for t in ((a, b, d), (a, d, e))]
    return f.create_entity("IfcTriangulatedFaceSet", Coordinates=c, Closed=fechada, CoordIndex=tri, PnIndex=ordem)


@pytest.mark.parametrize("fechada", [True, False], ids=["fechada", "aberta"])
@pytest.mark.parametrize("pn", [False, True], ids=["direto", "pnindex"])
@pytest.mark.parametrize("poligonal", [True, False], ids=["poligonos", "triangulos"])
def test_malha_mesma_forma(tmp_path, poligonal, pn, fechada):
    x = _simples("MILLIMETRE")
    m = _peca(x.f, "IfcFurniture", "Mesa", _malha(x.f, poligonal, pn, fechada), "Tessellation")
    r, g = _exportar(x, tmp_path)
    valido(g)
    _conferir(x.f, g)
    if fechada:
        assert _forma(g.by_guid(m.GlobalId))[0][-1] == pytest.approx(2.0, abs=1e-6)
    assert r.avisos


def test_malha_com_furo_na_face(tmp_path):
    x = _simples()
    f = x.f
    fora = [(0., 0.), (3., 0.), (3., 3.), (0., 3.)]
    dentro = [(1., 1.), (2., 1.), (2., 2.), (1., 2.)]
    c = f.createIfcCartesianPointList3D([(a, b, z) for z in (0., 1.) for anel in (fora, dentro) for a, b in anel])
    lado = [(i + 1, (i + 1) % 4 + 1, (i + 1) % 4 + 9, i + 9) for i in range(4)]
    furo = [((i + 1) % 4 + 5, i + 5, i + 13, (i + 1) % 4 + 13) for i in range(4)]
    faces = [f.createIfcIndexedPolygonalFace(q) for q in lado + furo]
    faces += [f.createIfcIndexedPolygonalFaceWithVoids((4, 3, 2, 1), [(5, 6, 7, 8)]),
              f.createIfcIndexedPolygonalFaceWithVoids((9, 10, 11, 12), [(16, 15, 14, 13)])]
    p = _peca(f, "IfcBuildingElementProxy", "Anel", f.createIfcPolygonalFaceSet(c, True, faces), "Tessellation")
    _, g = _exportar(x, tmp_path)
    assert _forma(g.by_guid(p.GlobalId))[0][-1] == pytest.approx(8.0, abs=1e-6)  # 3x3x1 menos 1x1x1
    _conferir(f, g)


def test_arco_aproximado_e_avisado(tmp_path):  # meio disco de raio 1 sobre um retângulo 2 x 1: área pi/2 + 2
    x = _simples("MILLIMETRE")
    f = x.f
    pts = f.createIfcCartesianPointList2D([(1000., 0.), (0., 1000.), (-1000., 0.), (-1000., -1000.), (1000., -1000.)])
    curva = f.createIfcIndexedPolyCurve(pts, [f.createIfcArcIndex((1, 2, 3)), f.createIfcLineIndex((3, 4, 5, 1))], False)
    p = _peca(f, "IfcBuildingElementProxy", "Meio disco", _extrusao(f, f.createIfcArbitraryClosedProfileDef("AREA", None, curva)))
    r, g = _exportar(x, tmp_path)
    valido(g)
    med = _forma(g.by_guid(p.GlobalId))[0]
    assert med[-1] == pytest.approx(math.pi / 2 + 2, abs=0.015) and med[4] - med[1] == pytest.approx(2.0, abs=0.005)
    assert any("arco" in a.lower() for a in r.avisos)


@pytest.mark.parametrize("segmentos", [True, False], ids=["segmentos", "sem_segmentos"])
def test_polilinha_indexada_reta_exata(tmp_path, segmentos):
    x = _simples()
    f = x.f
    pts = [(0., 0.), (2., 0.), (2., 1.), (0., 1.)]
    lista = f.createIfcCartesianPointList2D(pts if segmentos else pts + pts[:1])
    seg = [f.createIfcLineIndex((1, 2, 3)), f.createIfcLineIndex((3, 4, 1))] if segmentos else None
    _peca(f, "IfcBuildingElementProxy", "Reta", _extrusao(f, f.createIfcArbitraryClosedProfileDef(
        "AREA", None, f.createIfcIndexedPolyCurve(lista, seg, False))))
    _, g = _exportar(x, tmp_path)
    valido(g)
    _conferir(f, g)


def test_propriedades_com_valor_que_o_2x3_nao_tem(tmp_path):
    x = _simples()
    vals = {"D": ("IfcDate", "2026-12-25"), "DT": ("IfcDateTime", "2026-12-25T10:00:00"), "Du": ("IfcDuration", "P2D"), "T": ("IfcTime", "10:00:00"),
            "P": ("IfcPositiveInteger", 3), "N": ("IfcNonNegativeLengthMeasure", 0.5)}
    _pset(x.f, x.f.by_guid(x.peca), "Pset_Datas", **vals)
    _, g = _exportar(x, tmp_path)
    valido(g)
    assert _psets(g.by_guid(x.peca))["Pset_Datas"] == {k: v for k, (_c, v) in vals.items()}


def _perfil_i(f):
    return f.createIfcIShapeProfileDef("AREA", "I", None, 0.2, 0.4, 0.01, 0.02, None)


def _associar(f, e, m):
    f.create_entity("IfcRelAssociatesMaterial", novo_guid(), _oh(f), RelatedObjects=[e], RelatingMaterial=m)


@pytest.mark.parametrize("caso_mat", ["perfil_i", "dois_perfis", "constituintes"])
def test_material_de_terceiro_nao_some(tmp_path, caso_mat):
    x = _simples()
    f = x.f
    a, b = f.createIfcMaterial("Aço"), f.createIfcMaterial("Vidro")
    if caso_mat == "constituintes":
        m = f.createIfcMaterialConstituentSet("C", None, [f.createIfcMaterialConstituent("a", None, a), f.createIfcMaterialConstituent("b", None, b)])
    else:
        m = f.createIfcMaterialProfileSet("P", None, [f.createIfcMaterialProfile("p", None, q, _perfil_i(f)) for q in
                                                    ((a,) if caso_mat == "perfil_i" else (a, b))])
    t = f.create_entity("IfcColumnType", novo_guid(), _oh(f), "Tipo I", PredefinedType="COLUMN")
    p = _peca(f, "IfcColumn", "Pilar I", _extrusao(f, _perfil_i(f), 3.0))
    f.create_entity("IfcRelDefinesByType", novo_guid(), _oh(f), RelatedObjects=[p], RelatingType=t)
    _associar(f, t, m)
    _, g = _exportar(x, tmp_path)
    valido(g)
    _conferir(f, g)


def test_classe_e_enum_so_do_ifc4(tmp_path):
    x = _simples()
    f = x.f
    _peca(f, "IfcGeographicElement", "Terreno", _caixa(f), PredefinedType="TERRAIN")
    _peca(f, "IfcFurniture", "Cadeira", _caixa(f))
    t = f.create_entity("IfcWallType", novo_guid(), _oh(f), "Divisória", PredefinedType="PARTITIONING")
    r, g = _exportar(x, tmp_path)
    valido(g)
    assert g.by_guid(t.GlobalId).PredefinedType in ("NOTDEFINED", "USERDEFINED")
    _conferir(f, g)
    assert any("IfcGeographicElement" in a for a in r.avisos)


def test_georreferencia_sai_com_aviso(tmp_path):
    x = _simples()
    f = x.f
    ctx = next(c for c in f.by_type("IfcGeometricRepresentationContext", include_subtypes=False) if c.ContextType == "Model")
    f.createIfcMapConversion(ctx, f.createIfcProjectedCRS("EPSG:31983"), 333000.0, 7394000.0, 760.0)
    r, g = _exportar(x, tmp_path)
    valido(g)
    _conferir(f, g)
    assert any("georref" in a.lower() for a in r.avisos)


def _afunilado(f):
    a, b = (f.createIfcRectangleProfileDef("AREA", None, None, s, s) for s in (1.0, 0.5))
    return f.createIfcExtrudedAreaSolidTapered(a, None, f.createIfcDirection((0.0, 0.0, 1.0)), 1.0, b)


def _espelhado(f):
    return _extrusao(f, f.create_entity("IfcMirroredProfileDef", ProfileType="AREA", ParentProfile=_perfil_i(f)))


def _avancado(f):
    return f.createIfcAdvancedBrep(f.createIfcClosedShell([f.createIfcAdvancedFace(
        [f.createIfcFaceOuterBound(f.createIfcEdgeLoop([]), True)], f.createIfcPlane(f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0., 0., 0.)))), True)]))


@pytest.mark.parametrize("fazer,classe", [(_afunilado, "IfcExtrudedAreaSolidTapered"), (_espelhado, "IfcMirroredProfileDef"), (_avancado, "IfcAdvancedBrep")])
def test_forma_sem_equivalente_recusa_com_o_nome(tmp_path, fazer, classe):
    x = _simples()
    _peca(x.f, "IfcBuildingElementProxy", "Difícil", fazer(x.f))
    antes = foto(x.f)
    with pytest.raises(_mod().ExportacaoInvalida, match=classe):
        _exportar(x, tmp_path)
    assert list(tmp_path.iterdir()) == [] and foto(x.f) == antes


# ---------- 2b. revisão do PR 323: nada muda nem some calado ----------

def _perfil_assimetrico(f):
    return f.create_entity("IfcAsymmetricIShapeProfileDef", ProfileType="AREA", BottomFlangeWidth=0.2, OverallDepth=0.4, WebThickness=0.01,
                           BottomFlangeThickness=0.02, TopFlangeWidth=0.15, TopFlangeThickness=0.02)


@pytest.mark.parametrize("fazer,atributo", [(_perfil_i, "FlangeSlope"), (_perfil_i, "FlangeEdgeRadius")] + [
    (_perfil_assimetrico, a) for a in ("BottomFlangeSlope", "TopFlangeSlope", "BottomFlangeEdgeRadius", "TopFlangeEdgeRadius")])
def test_perfil_i_com_mesa_inclinada_ou_arredondada_recusa(tmp_path, fazer, atributo):  # o 2x3 não tem o atributo: a forma mudaria
    x = _simples()
    perfil = fazer(x.f)
    setattr(perfil, atributo, 0.14 if "Slope" in atributo else 0.008)
    _peca(x.f, "IfcBeam", "Viga I", _extrusao(x.f, perfil))
    with pytest.raises(_mod().ExportacaoInvalida, match=f"(?s){perfil.is_a()}.*{atributo}"):
        _exportar(x, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("valor", [None, 0.0])
def test_perfil_i_com_mesa_reta_exporta(tmp_path, valor):  # zero é a mesma forma que vazio
    x = _simples()
    perfil = _perfil_i(x.f)
    perfil.FlangeSlope = perfil.FlangeEdgeRadius = valor
    _peca(x.f, "IfcBeam", "Viga I", _extrusao(x.f, perfil))
    valido(x.f)
    _, g = _exportar(x, tmp_path)
    valido(g)
    _conferir(x.f, g)


def _avisou(r, *textos):
    assert all(any(t.lower() in a.lower() for a in r.avisos) for t in textos), r.avisos


def _tipar(f, peca, tipo):
    f.create_entity("IfcRelDefinesByType", novo_guid(), _oh(f), RelatedObjects=[peca], RelatingType=tipo)


def test_aspecto_de_forma_do_tipo_sai_com_aviso(tmp_path):  # no 2x3 o aspecto só serve à peça, não ao tipo
    x = _simples()
    f = x.f
    peca = f.by_guid(x.peca)
    solta = _corpo(f, _caixa(f), "SweptSolid")
    rep = solta.Representations[0]
    f.remove(solta)
    mapa = f.createIfcRepresentationMap(f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0., 0., 0.))), rep)
    tipo = f.create_entity("IfcBuildingElementProxyType", novo_guid(), _oh(f), "Tipo", RepresentationMaps=[mapa], PredefinedType="NOTDEFINED")
    _tipar(f, peca, tipo)
    parte = f.createIfcShapeRepresentation(rep.ContextOfItems, "Body", "SweptSolid", [rep.Items[0]])
    f.createIfcShapeAspect([parte], "Caixilho", None, True, mapa)
    da_peca = f.createIfcShapeRepresentation(rep.ContextOfItems, "Body", "SweptSolid", [peca.Representation.Representations[0].Items[0]])
    f.createIfcShapeAspect([da_peca], "Da peça", None, True, peca.Representation)
    valido(x.f)
    r, g = _exportar(x, tmp_path)
    valido(g)
    _conferir(f, g)
    assert len(g.by_guid(tipo.GlobalId).RepresentationMaps) == 1
    assert [a.Name for a in g.by_type("IfcShapeAspect")] == ["Da peça"]  # o que o 2x3 aceita fica
    _avisou(r, "aspecto")


def test_classificacao_em_niveis_aponta_para_a_raiz(tmp_path):
    x = _simples()
    f = x.f
    raiz = f.create_entity("IfcClassification", Source="Editora", Edition="1", Name="Tabela")
    pai = None
    for codigo in ("03", "03 30", "03 30 10"):
        pai = f.create_entity("IfcClassificationReference", Identification=codigo, Name=f"Item {codigo}", ReferencedSource=pai or raiz)
    f.create_entity("IfcRelAssociatesClassification", novo_guid(), _oh(f), RelatedObjects=[f.by_guid(x.peca)], RelatingClassification=pai)
    valido(x.f)
    r, g = _exportar(x, tmp_path)
    valido(g)
    rel, = g.by_type("IfcRelAssociatesClassification")
    c = rel.RelatingClassification
    assert [o.GlobalId for o in rel.RelatedObjects] == [x.peca]
    assert (c.ItemReference, c.Name, c.ReferencedSource.is_a(), c.ReferencedSource.Name) == ("03 30 10", "Item 03 30 10", "IfcClassification", "Tabela")
    _avisou(r, "classifica")


def _declarar(f, *itens):
    f.create_entity("IfcRelDeclares", novo_guid(), _oh(f), RelatingContext=f.by_type("IfcProject")[0], RelatedDefinitions=list(itens))


def _tipo_parede(f):
    return f.create_entity("IfcWallType", novo_guid(), _oh(f), "Parede do colega", PredefinedType="STANDARD")


def test_declaracao_so_de_tipos_sai_com_aviso(tmp_path):
    x = _simples()
    tipos = [_tipo_parede(x.f), x.f.create_entity("IfcDoorType", novo_guid(), _oh(x.f), "Porta do colega", PredefinedType="DOOR",
                                                  OperationType="SINGLE_SWING_LEFT")]
    _declarar(x.f, *tipos)
    valido(x.f)
    r, g = _exportar(x, tmp_path)
    valido(g)
    _conferir(x.f, g)
    assert [g.by_guid(t.GlobalId).Name for t in tipos] == ["Parede do colega", "Porta do colega"]
    _avisou(r, "IfcRelDeclares")


def test_declaracao_de_modelo_de_propriedade_segue_recusada(tmp_path):  # junto com um tipo: não vale tirar a relação
    x = _simples()
    f = x.f
    prop = f.create_entity("IfcSimplePropertyTemplate", novo_guid(), _oh(f), "P")
    _declarar(f, _tipo_parede(f), f.create_entity("IfcPropertySetTemplate", novo_guid(), _oh(f), "Modelo", HasPropertyTemplates=[prop]))
    with pytest.raises(_mod().ExportacaoInvalida):
        _exportar(x, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_numero_de_espelhos_da_escada_e_copiado(tmp_path):  # NumberOfRisers no IFC4, NumberOfRiser no 2x3
    x = _simples()
    e = _peca(x.f, "IfcStairFlight", "Lance", _caixa(x.f), NumberOfRisers=17, NumberOfTreads=16, RiserHeight=0.175, TreadLength=0.28)
    _, g = _exportar(x, tmp_path)
    c = g.by_guid(e.GlobalId)
    assert (c.NumberOfRiser, c.NumberOfTreads, c.RiserHeight, c.TreadLength) == (17, 16, 0.175, 0.28)


def test_valor_de_ajuste_da_propriedade_com_limites_avisa(tmp_path):
    x = _simples()
    f = x.f
    v = [f.createIfcReal(n) for n in (3.0, 1.0, 2.0)]
    _pset(f, f.by_guid(x.peca), "Pset_L", Texto=("IfcLabel", "a"))
    ps = next(p for p in f.by_type("IfcPropertySet") if p.Name == "Pset_L")
    ps.HasProperties = [*ps.HasProperties, f.create_entity("IfcPropertyBoundedValue", Name="Faixa", UpperBoundValue=v[0], LowerBoundValue=v[1], SetPointValue=v[2])]
    valido(x.f)
    r, g = _exportar(x, tmp_path)
    valido(g)
    b, = g.by_type("IfcPropertyBoundedValue")
    assert (b.Name, b.UpperBoundValue.wrappedValue, b.LowerBoundValue.wrappedValue) == ("Faixa", 3.0, 1.0)
    _avisou(r, "SetPointValue")


def test_abertura_de_porta_sem_tipo_avisa(tmp_path):
    x = _simples()
    _peca(x.f, "IfcDoor", "Porta solta", _caixa(x.f), OperationType="SINGLE_SWING_LEFT")
    r, g = _exportar(x, tmp_path)
    _conferir(x.f, g)
    _avisou(r, "OperationType")


def test_predefinido_da_peca_que_o_2x3_nao_tem_avisa(tmp_path):
    x = _simples()
    _peca(x.f, "IfcWall", "Divisória", _caixa(x.f), PredefinedType="PARTITIONING")
    r, g = _exportar(x, tmp_path)
    _conferir(x.f, g)
    _avisou(r, "PredefinedType")


def test_sem_aviso_quando_nada_se_perde(tmp_path):  # vazio e NOTDEFINED não dizem nada
    x = _simples()
    _peca(x.f, "IfcWall", "Parede", _caixa(x.f), PredefinedType="NOTDEFINED")
    _peca(x.f, "IfcDoor", "Porta", _caixa(x.f), OperationType="NOTDEFINED")
    r, _ = _exportar(x, tmp_path)
    assert r.avisos == ()


def test_espaco_externo_avisa_a_troca(tmp_path):
    x = _simples()
    f = x.f
    e = f.create_entity("IfcExternalSpatialElement", novo_guid(), _oh(f), "Quintal", ObjectPlacement=_lugar(f), PredefinedType="EXTERNAL")
    f.create_entity("IfcRelAggregates", novo_guid(), _oh(f), RelatingObject=f.by_type("IfcSite")[0], RelatedObjects=[e])
    valido(x.f)
    r, g = _exportar(x, tmp_path)
    valido(g)
    assert g.by_guid(e.GlobalId).Name == "Quintal"
    _avisou(r, "IfcExternalSpatialElement")


# ---------- 3. origem 2x3 e 4x3 ----------

@pytest.mark.parametrize("unidade", ["MILLIMETRE", "METRE"])
def test_origem_2x3(tmp_path, unidade):
    f = casa_ok("IFC2X3", unidade)
    vistas = _vistas(f)
    _carimbar(f)
    x = _abrir(f)
    n = _terreo(f).GlobalId
    PA.criar(x.s, x.h, PA.Geo(n, (0.0, 0.0), (5.0, 0.0), 0.0, 2.8, 0.15, "eixo", PA.criar_tipo(x.s, x.h, "Alv", 0.15, "Alvenaria")))
    _desenhos(x, *vistas)
    antes = foto(x.f, x.lat)
    _, g = _exportar(x, tmp_path)
    assert g.schema == "IFC2X3" and foto(x.f, x.lat) == antes
    valido(g)
    _conferir(x.f, g)
    assert not g.by_type("IfcAnnotation") and not g.by_type("IfcDocumentInformation")
    assert b"OBIM_Project" not in (tmp_path / "c.ifc").read_bytes()


def test_origem_4x3_recusa(tmp_path):
    from openbim_app.sessao_modelo import SessaoModelo
    f = ifcopenshell.file(schema="IFC4X3_ADD2")
    f.create_entity("IfcProject", novo_guid(), None, "P")
    x = SimpleNamespace(f=f, s=SessaoModelo(f))
    with pytest.raises(_mod().ExportacaoInvalida, match="(?i)4x3"):
        _exportar(x, tmp_path)
    assert list(tmp_path.iterdir()) == []


# ---------- 4. destino e falhas ----------

def _pasta(p):
    return {q.name: q.read_bytes() for q in p.iterdir() if q.is_file()}


def _recusa(x, tmp_path, destino, aberto=None):
    antes, modelo = _pasta(tmp_path), foto(x.f)
    with pytest.raises(_mod().ExportacaoInvalida) as e:
        _mod().exportar(x.s, destino, aberto=aberto)
    assert str(e.value) and _pasta(tmp_path) == antes and foto(x.f) == modelo


def test_nunca_grava_por_cima_do_aberto(tmp_path):  # sem .obim nem carimbo: só o caminho denuncia
    x = _simples()
    aberto = tmp_path / "Casa.ifc"
    x.f.write(str(aberto))
    (tmp_path / "sub").mkdir()
    _recusa(x, tmp_path, aberto, aberto)
    _recusa(x, tmp_path, tmp_path / "sub" / ".." / "Casa.ifc", aberto)
    os.link(aberto, tmp_path / "Atalho.ifc")
    _recusa(x, tmp_path, tmp_path / "Atalho.ifc", aberto)


@pytest.mark.parametrize("ifc_existe", [True, False])
def test_nunca_grava_ao_lado_de_obim(tmp_path, ifc_existe):  # outro projeto, não o aberto
    x = _simples()
    if ifc_existe:
        x.f.write(str(tmp_path / "Outra.ifc"))
    (tmp_path / "Outra.obim").write_bytes(b"lado")
    _recusa(x, tmp_path, tmp_path / "Outra.ifc", tmp_path / "Casa.ifc")


def test_nunca_grava_por_cima_de_ifc_carimbado(tmp_path):  # projeto cujo .obim se perdeu
    x, outro = _simples(), _simples()
    _carimbar(outro.f)
    outro.f.write(str(tmp_path / "Outra.ifc"))
    _recusa(x, tmp_path, tmp_path / "Outra.ifc")


@pytest.mark.parametrize("nome", ["Casa.obim", "Casa", "Casa.txt"])
def test_destino_tem_de_ser_ifc(tmp_path, nome):
    _recusa(_simples(), tmp_path, tmp_path / nome)


def test_pasta_inexistente(tmp_path):
    _recusa(_simples(), tmp_path, tmp_path / "nao_existe" / "c.ifc")
    assert not (tmp_path / "nao_existe").exists()


def test_troca_copia_antiga(tmp_path):  # repetir a exportação é permitido
    x = _simples()
    _exportar(x, tmp_path)
    x.f.by_guid(x.peca).Name = "Mudou"
    _, g = _exportar(x, tmp_path)
    assert g.by_guid(x.peca).Name == "Mudou"
    assert {p.name for p in tmp_path.iterdir()} <= {"c.ifc", "c.ifc.bak"}


@pytest.mark.parametrize("existe", [True, False], ids=["por_cima", "novo"])
@pytest.mark.parametrize("etapa", ["escrever", "fsync", "conferir", "bak", "trocar"])
def test_falha_ao_gravar_nao_deixa_resto(tmp_path, monkeypatch, etapa, existe):
    x = _simples()
    if existe:
        (tmp_path / "c.ifc").write_bytes(b"copia antiga")
    antes, modelo = _pasta(tmp_path), foto(x.f)
    monkeypatch.setenv("OBIM_S05_FALHA_EM", etapa)
    with pytest.raises(_mod().ExportacaoInvalida) as e:
        _mod().exportar(x.s, tmp_path / "c.ifc")
    depois = _pasta(tmp_path)
    depois.pop("c.ifc.bak", None)  # a geração anterior pode ficar; ela é a cópia antiga inteira
    assert depois == antes and foto(x.f) == modelo
    assert ".tmp" not in str(e.value)  # não prometer um arquivo que foi apagado


@pytest.mark.parametrize("como", ["quebra", "perde_calado"])
def test_conversao_que_falha_ou_perde_peca_nao_grava(tmp_path, monkeypatch, como):
    x = _simples()
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    original, vistos = Migrator.migrate, []

    def migrar(self, e, g, *a, **k):
        if e.is_a("IfcBuildingElementProxy"):
            vistos.append(1)
            if como == "quebra":
                raise RuntimeError("quebrou no meio")
            n = original(self, e, g, *a, **k)
            n.GlobalId = novo_guid()  # a peça da origem não está mais na cópia
            return n
        return original(self, e, g, *a, **k)
    monkeypatch.setattr(Migrator, "migrate", migrar)
    antes = foto(x.f)
    with pytest.raises(_mod().ExportacaoInvalida):
        _mod().exportar(x.s, tmp_path / "c.ifc")
    assert vistos and foto(x.f) == antes
    assert [p.name for p in tmp_path.iterdir()] == ["temp"] and list(temp.iterdir()) == []


def test_converte_sem_segurar_o_modelo(tmp_path, monkeypatch):  # outra thread consegue editar durante a conversão
    x = _simples()
    original, livres = Migrator.migrate, []

    def migrar(self, e, g, *a, **k):
        if not livres:
            def editar():
                with x.s.escrever(espera=2.0):
                    livres.append(True)
            t = threading.Thread(target=editar)
            t.start()
            t.join(5.0)
            livres.append(False)
        return original(self, e, g, *a, **k)
    monkeypatch.setattr(Migrator, "migrate", migrar)
    _exportar(x, tmp_path)
    assert livres[0] is True
    assert x.s.estado()["leitores"] == 0
