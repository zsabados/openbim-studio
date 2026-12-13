# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C1 (Opus; só o Opus edita): tipo de parede, criar, _gravar, ler. Regras: spec F2-S04 §2.1 a §2.3 e §3.1;
cartão F2-S04-C1. Hoje cada caso falha com ModuleNotFoundError (`openbim_app.paredes` não existe).
API fixada de `app/openbim_app/paredes.py` (metros e coordenadas do mundo; conversão para a unidade do arquivo lá dentro):
  ParedeInvalida(ValueError).  Geo = namedtuple("Geo", "nivel p1 p2 base altura espessura linha tipo")  nivel: GlobalId do
      IfcBuildingStorey; p1, p2: (x, y) da linha de localização; base: z acima do nível (z local da posição); linha: "eixo" |
      "esquerda" | "direita" (de quem anda de p1 a p2); tipo: GlobalId de IfcWallType ou None.
  criar(sessao, historico, geo, topo_preso=False, *, fabrica=None) -> GlobalId  um sessao.escrever(espera=0.2), uma transação "Criar parede".
      Recusa (ParedeInvalida, arquivo intacto, sem passo): comprimento < 0,01 m; altura <= 0 ou > 100 m; espessura fora de
      [0,01; 2,00] m; nível inexistente ou que não é IfcBuildingStorey; linha fora das 3; tipo inexistente, que não é IfcWallType
      ou sem exatamente 1 camada (tipo de 0 camada: C2, §3.2 R16); tipo dado com espessura diferente da camada (> 1e-6 m);
      tipo=None sem tipo reusável e sem `fabrica`.
      tipo=None (decisão deste oráculo, a spec não fixa): usa o IfcWallType de 1 camada com essa espessura (o 1º por nome);
      sem nenhum, cria no mesmo passo o tipo `fabrica` = (nome, material) com essa espessura. Nomes vêm da tela com self.tr
      (§2.2; o motor não tem texto de usuário): o oráculo passa ("Parede 15 cm", "Alvenaria"). IfcMaterial reusado pelo nome.
      topo_preso=True é do C4 (não testado aqui).
  criar_tipo(sessao, historico, nome, espessura, material) -> GlobalId  transação "Criar tipo de parede". Nome sem espaços nas
      pontas, 1 a 255, único entre IfcWallType; espessura em [0,01; 2,00] m; senão ParedeInvalida, nada muda.
  ler(arquivo, guid) -> Geo  ida e volta do que criar gravou (1e-6 m); guid inexistente ou que não é parede: ParedeInvalida.
O que se grava (§2.1-2.3): só IfcWall (nunca IfcWallStandardCase), Name = nome do tipo, sem PredefinedType; IfcWallType
(PredefinedType preenchido, sem RepresentationMaps) com IfcMaterialLayerSet de 1 camada (LayerThickness na unidade do arquivo);
IfcMaterialLayerSetUsage na parede (AXIS2, POSITIVE, offset eixo -t/2, direita 0, esquerda -t; ForLayerSet = o do tipo);
contida na relação existente do nível; IfcLocalPlacement relativo ao do nível (origem p1, x p1->p2, z vertical), sem
edit_object_placement; Axis/Curve2D IfcPolyline (0,0)->(L,0) no contexto Plan/Axis/GRAPH_VIEW (criado se faltar); Body/
SweptSolid 1 IfcExtrudedAreaSolid de perfil IfcArbitraryClosedProfileDef (IfcPolyline de 5 pontos), Depth = round(h, 6) na
unidade do arquivo. IFC2X3: OwnerHistory de vistas_ifc._kw (o app não configura api.owner). validate 0 erros."""
import sys

import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, mover, nivel, novo  # noqa: F401  (novo = fixture)

OFF = {"eixo": -0.5, "direita": 0.0, "esquerda": -1.0}  # offset / espessura (spec §2.3)
ESQ = [("IFC4", "MILLIMETRE"), ("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE"), ("IFC2X3", "METRE")]


def _pa():
    import openbim_app.paredes as P  # hoje: ModuleNotFoundError em cada caso
    return P


@pytest.fixture(autouse=True)
def _sem_edit_placement(monkeypatch):  # spec §2.1: posição gravada à mão (o resto do app, como novo_projeto, pode usar)
    R.exigir()
    import ifcopenshell.api.geometry as G
    orig = G.edit_object_placement

    def vigia(*a, **kw):
        q = sys._getframe(1)
        while q:
            assert q.f_globals.get("__name__") != "openbim_app.paredes", "paredes não usa edit_object_placement (spec §2.1)"
            q = q.f_back
        return orig(*a, **kw)
    monkeypatch.setattr(G, "edit_object_placement", vigia)
    monkeypatch.setattr(sys.modules["ifcopenshell.api.geometry.edit_object_placement"], "edit_object_placement", vigia)


def geo(m, nome="Térreo", **kw):
    d = dict(nivel=nivel(m.f, nome).GlobalId, p1=(1.0, 2.0), p2=(4.0, 6.0), base=0.0, altura=2.8, espessura=0.15, linha="eixo", tipo=None)
    return _pa().Geo(**{**d, **kw})


def criar(m, fabrica=("Parede 15 cm", "Alvenaria"), **kw):
    return m.f.by_guid(_pa().criar(m.s, m.h, geo(m, **kw), fabrica=fabrica))


def rep(w, ident):
    [r] = [r for r in w.Representation.Representations if r.RepresentationIdentifier == ident]
    return r


def usage(w):
    [u] = [r.RelatingMaterial for r in w.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    return u


def tipo(f, w):
    [t] = [r.RelatingType for r in f.by_type("IfcRelDefinesByType") if w in r.RelatedObjects]
    return t


def camada(t):
    [ls] = [r.RelatingMaterial for r in t.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    assert ls.is_a("IfcMaterialLayerSet") and len(ls.MaterialLayers) == 1, "tipo leva o layer set, nunca o usage"
    return ls, ls.MaterialLayers[0]


def confere_caixa(w, g, zn):  # vértices reais (ifcopenshell.geom, m) no sistema da parede: x [0,L], y pela linha, z [0,h]
    import ifcopenshell.geom
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    v = numpy.array(ifcopenshell.geom.create_shape(s, w).geometry.verts).reshape(-1, 3)
    a, b = numpy.array(g.p1), numpy.array(g.p2)
    L, ux = numpy.linalg.norm(b - a), (b - a) / numpy.linalg.norm(b - a)
    loc = (v - (a[0], a[1], zn + g.base)) @ numpy.array([[ux[0], ux[1], 0], [-ux[1], ux[0], 0], [0, 0, 1]]).T
    lo = OFF[g.linha] * g.espessura
    for j, (x, y) in enumerate([(0.0, L), (lo, lo + g.espessura), (0.0, g.altura)]):
        c = loc[:, j]
        assert numpy.all(numpy.isclose(c, x, atol=1e-5) | numpy.isclose(c, y, atol=1e-5)), (j, sorted(set(c.round(4))))
        assert c.min() == pytest.approx(x, abs=1e-5) and c.max() == pytest.approx(y, abs=1e-5), (j, c.min(), c.max())


@pytest.mark.parametrize("linha", list(OFF))
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_criar_grava_tudo_e_desfaz(novo, esquema, unidade, linha):
    k = 1000 if unidade == "MILLIMETRE" else 1
    f = casa(esquema, unidade)
    n = nivel(f, "Cobertura")  # nível girado 90° e fora da origem: pega posição gravada em coordenadas do mundo
    n.ObjectPlacement.RelativePlacement = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((2.0 * k, -1.0 * k, 3.0 * k)),
                                                                     f.createIfcDirection((0.0, 0.0, 1.0)), f.createIfcDirection((0.0, 1.0, 0.0)))
    m = novo(f, k)
    rels, corpos = len(f.by_type("IfcRelContainedInSpatialStructure")), f.by_type("IfcGeometricRepresentationSubContext")
    antes, g = m.foto(), geo(m, "Cobertura", linha=linha)
    w = criar(m, nome="Cobertura", linha=linha)
    assert w.is_a() == "IfcWall" and m.h.rotulo_desfazer == "Criar parede"
    [tp] = f.by_type("IfcWallType")
    assert tipo(f, w) == tp and w.Name == tp.Name == "Parede 15 cm" and tp.PredefinedType and not tp.RepresentationMaps
    assert esquema == "IFC2X3" or w.PredefinedType is None
    ls, ly = camada(tp)
    assert ly.LayerThickness == pytest.approx(0.15 * k, abs=1e-9 * k) and ly.Material.Name == "Alvenaria", "m -> unidade do arquivo"
    u = usage(w)
    assert u.is_a("IfcMaterialLayerSetUsage") and u.ForLayerSet == ls and (u.LayerSetDirection, u.DirectionSense) == ("AXIS2", "POSITIVE")
    assert u.OffsetFromReferenceLine == pytest.approx(OFF[linha] * 0.15 * k, abs=1e-9 * k), "offset da linha (§2.3)"
    assert [r.RelatingStructure for r in w.ContainedInStructure] == [n] and len(f.by_type("IfcRelContainedInSpatialStructure")) == rels
    import ifcopenshell.util.placement as U
    assert w.ObjectPlacement.PlacementRelTo == n.ObjectPlacement, "posição relativa ao nível (§2.1)"
    M = U.get_local_placement(w.ObjectPlacement)
    assert numpy.allclose(M[:3, 3], (1.0 * k, 2.0 * k, 3.0 * k), atol=1e-6 * k), "origem = p1 no mundo"
    assert numpy.allclose(M[:3, :3], [[.6, -.8, 0], [.8, .6, 0], [0, 0, 1]], atol=1e-9), "x = p1->p2, z vertical"
    assert w.ObjectPlacement.RelativePlacement.Location.Coordinates[2] == pytest.approx(0.0, abs=1e-9 * k)
    ax = rep(w, "Axis")
    c = ax.ContextOfItems
    assert ax.RepresentationType == "Curve2D" and (c.ContextType, c.ContextIdentifier, c.TargetView) == ("Plan", "Axis", "GRAPH_VIEW")
    [pl] = ax.Items
    assert pl.is_a() == "IfcPolyline" and numpy.allclose([p.Coordinates for p in pl.Points], [(0, 0), (5.0 * k, 0)], atol=1e-6 * k)
    bd = rep(w, "Body")
    assert bd.RepresentationType == "SweptSolid" and bd.ContextOfItems in corpos and bd.ContextOfItems.ContextIdentifier == "Body"
    [ex] = bd.Items
    assert ex.is_a("IfcExtrudedAreaSolid") and tuple(ex.ExtrudedDirection.DirectionRatios) == (0.0, 0.0, 1.0)
    assert ex.Depth == round(2.8 * k, 6), f"Depth com ruído ou sem conversão: {ex.Depth!r}"
    pr = ex.SweptArea
    assert pr.is_a() == "IfcArbitraryClosedProfileDef" and pr.OuterCurve.is_a() == "IfcPolyline" and len(pr.OuterCurve.Points) == 5
    assert pr.OuterCurve.Points[0].Coordinates == pr.OuterCurve.Points[-1].Coordinates
    confere_caixa(w, g, 3.0)
    r = _pa().ler(f, w.GlobalId)
    assert (r.nivel, r.linha, r.tipo) == (g.nivel, linha, tp.GlobalId)
    assert numpy.allclose([*r.p1, *r.p2, r.base, r.altura, r.espessura], [*g.p1, *g.p2, 0.0, 2.8, 0.15], atol=1e-6), r
    valido(f)
    depois = m.foto()
    assert mover(m, True) is not None and not m.h.pode_desfazer, "criar deve ser UM passo"
    assert R.diferencas(antes, m.foto()) == [], "Ctrl+Z não voltou tudo (tipo, material, contexto inclusive)"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == []


@pytest.mark.parametrize("esquema,unidade", [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")])
def test_tipos_reusados(novo, esquema, unidade):
    P, k = _pa(), 1000 if unidade == "MILLIMETRE" else 1
    m = novo(casa(esquema, unidade), k)
    a, b = criar(m), criar(m, p1=(0.0, 0.0), p2=(3.0, 0.0), linha="direita")
    assert len(m.f.by_type("IfcWallType")) == 1 and tipo(m.f, a) == tipo(m.f, b) and usage(a).ForLayerSet == usage(b).ForLayerSet
    c = criar(m, espessura=0.2, fabrica=("Parede 20 cm", "Alvenaria"))
    assert tipo(m.f, c).Name == "Parede 20 cm" and camada(tipo(m.f, c))[1].LayerThickness == pytest.approx(0.2 * k)
    assert len(m.f.by_type("IfcWallType")) == 2 and [x.Name for x in m.f.by_type("IfcMaterial")].count("Alvenaria") == 1
    mats = len(m.f.by_type("IfcMaterial"))
    t = P.criar_tipo(m.s, m.h, " Meio tijolo ", 0.115, "Alvenaria")
    assert m.h.rotulo_desfazer == "Criar tipo de parede" and len(m.f.by_type("IfcMaterial")) == mats, "material reusado pelo nome"
    tt = m.f.by_guid(t)
    assert tt.is_a("IfcWallType") and tt.Name == "Meio tijolo" and camada(tt)[1].LayerThickness == pytest.approx(0.115 * k)
    d, e = criar(m, tipo=t, espessura=0.115, base=0.5), criar(m, espessura=0.115, fabrica=None)
    assert tipo(m.f, d) == tipo(m.f, e) == tt and len(m.f.by_type("IfcWallType")) == 3
    assert d.ObjectPlacement.RelativePlacement.Location.Coordinates[2] == pytest.approx(0.5 * k), "base = z local"
    assert (P.ler(m.f, d.GlobalId).tipo, P.ler(m.f, d.GlobalId).base) == (t, pytest.approx(0.5))
    assert len([c for c in m.f.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Axis"]) == 1
    antes = m.foto()
    for args in (("Meio tijolo", 0.1, "X"), ("", 0.1, "X"), ("Y", 0.005, "X"), ("Y", 2.5, "X"), ("Y", 0.0, "X"), ("x" * 256, 0.1, "X")):
        with pytest.raises(P.ParedeInvalida):
            P.criar_tipo(m.s, m.h, *args)
    with pytest.raises(P.ParedeInvalida):
        P.criar(m.s, m.h, geo(m, tipo=t, espessura=0.15), fabrica=("X", "X"))
    assert R.diferencas(antes, m.foto()) == [] and m.h.rotulo_desfazer == "Criar parede", "recusa não cria passo"
    valido(m.f)


@pytest.mark.parametrize("caso", ["comprimento_0", "comprimento_5mm", "espessura_0", "espessura_neg", "espessura_2m5", "altura_0",
                                  "altura_neg", "altura_101", "nivel_inexistente", "nivel_edificio", "linha_centro", "tipo_inexistente", "tipo_nivel",
                                  "tipo_2_camadas", "sem_fabrica"])
def test_recusas_nada_muda(novo, caso):  # num arquivo sem tipo ainda: criar o tipo e só depois validar deixa restos
    import ifcopenshell.guid
    P, f = _pa(), casa()  # o tipo de 2 camadas não é reusável: o arquivo continua sem tipo usável
    t2 = f.create_entity("IfcWallType", GlobalId=ifcopenshell.guid.new(), Name="Dupla", PredefinedType="NOTDEFINED")
    ly = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(f.by_type("IfcMaterial")[0], x) for x in (50.0, 100.0)])
    f.create_entity("IfcRelAssociatesMaterial", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[t2], RelatingMaterial=ly)
    m, ed, t = novo(f), f.by_type("IfcBuilding")[0].GlobalId, nivel(f, "Térreo").GlobalId
    kw = {"comprimento_0": dict(p2=(1.0, 2.0)), "comprimento_5mm": dict(p2=(1.005, 2.0)), "espessura_0": dict(espessura=0.0),
          "espessura_neg": dict(espessura=-0.15), "espessura_2m5": dict(espessura=2.5), "altura_0": dict(altura=0.0),
          "altura_neg": dict(altura=-1.0), "altura_101": dict(altura=101.0), "nivel_inexistente": dict(nivel="0" * 22),
          "nivel_edificio": dict(nivel=ed), "linha_centro": dict(linha="centro"), "tipo_inexistente": dict(tipo="0" * 22),
          "tipo_nivel": dict(tipo=t), "tipo_2_camadas": dict(tipo=t2.GlobalId), "sem_fabrica": dict(fabrica=None)}[caso]
    antes = m.foto()
    with pytest.raises(P.ParedeInvalida):
        criar(m, **kw)
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer and issubclass(P.ParedeInvalida, ValueError)
    for g in (t, "0" * 22):
        with pytest.raises(P.ParedeInvalida):
            P.ler(m.f, g)
