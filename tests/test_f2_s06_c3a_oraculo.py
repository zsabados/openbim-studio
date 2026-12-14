# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C3 parte a (mudar_pilar; spec F2-S06 §1, §2, §3, §5, §7 T6, §8 C3). Viga e importados: c3b; recusas e rede: c3c.
API fixada em `openbim_app.estrutura` (metros e mundo; radianos):
  mudar_pilar(sessao, historico, guid, *, tipo=None, altura=None, topo_preso=None, rotacao=None, estrutural=None, base=None)
      -> transacao.Resumo | None    rótulo do passo "Editar pilar"
  mudar_viga(sessao, historico, guid, *, tipo=None, nivel=None, deslocamento=None) -> transacao.Resumo | None  rótulo "Editar viga"
  Argumento None = não mexe. Um `sessao.escrever(espera=0.2)` e UMA transação com tudo o que foi pedido.
  Com mudança real: devolve o Resumo do passo (geometria mudada: o guid está em `Resumo.alterados`). Sem mudança real (nada
  pedido, ou tudo igual ao atual a 1e-6 m / 1e-6 rad, rotação módulo 2*pi): devolve None, sem passo.
  Depois de mudar: `reconhecer_editavel_*` continua "editavel"; `ler_*` devolve o Geo antigo só com o pedido trocado (1e-6);
  a caixa de `ifcopenshell.geom.create_shape` no mundo bate com o Geo lido; nada órfão (entidade sem IfcRoot e sem inverso);
  voltar aos valores de partida devolve a mesma contagem de entidades; Desfazer/Refazer exatos em 1 passo; validate 0 erros.
  tipo: GlobalId de IfcColumnType/IfcBeamType editável (listar_tipos_* com editavel=True). Troca a relação de tipo (a velha sai
      se ficar vazia), Name = nome do tipo, seção = do tipo; IFC4: 1 só IfcRelAssociatesMaterial na peça, com
      IfcMaterialProfileSetUsage(ForProfileSet = set do tipo, CardinalPoint 5 no pilar / 8 na viga). mudar_* NÃO cria tipo.
  Pilar: centro, base, altura e rotação ficam ao trocar o tipo; retangular -> circular permitido (ler dá rotacao 0.0).
  estrutural: Pset_ColumnCommon.LoadBearing; outras propriedades do Pset ficam; Pset compartilhado com outra peça (mesma
      relação ou mesmo Pset) é clonado antes: a outra peça não muda. Sem Pset e estrutural=True: cria.
Escolhas mínimas (spec não fixa; ver PERGUNTA_PO): (1) devolve Resumo (spec §1), não None como paredes.mudar; (2) topo_preso=True
  recusa citando C6 (como criar_pilar); topo_preso=False numa peça solta = sem mudança; (3) rotação de pilar circular não é
  fixada; (4) não há prévia para mudar_* (nada a comparar)."""
import math

import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import mover, nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _girar_cobertura, _sem_edit_placement, _verts, casa_ok, geop, valido  # noqa: F401

ESQ4 = [("IFC4", "MILLIMETRE"), ("IFC4", "METRE"), ("IFC2X3", "MILLIMETRE"), ("IFC2X3", "METRE")]
ESQ2 = [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")]
tipo_de = lambda f, e: next((r.RelatingType for r in f.by_type("IfcRelDefinesByType") if e in r.RelatedObjects), None)  # noqa: E731
mats = lambda e: [r.RelatingMaterial for r in e.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]  # noqa: E731
corpo = lambda e: next(r for r in e.Representation.Representations if r.RepresentationIdentifier == "Body").Items[0]  # noqa: E731


def abrir(novo, esquema, unidade):  # noqa: F811
    k = 1000 if unidade == "MILLIMETRE" else 1
    f = casa_ok(esquema, unidade)
    _girar_cobertura(f, k)
    return novo(f, k)


def orfaos(f):
    return {e.id() for e in f if not e.is_a("IfcRoot") and f.get_total_inverses(e) == 0}


def igual(a, b):
    assert type(a) is type(b), (a, b)
    for nm, x, y in zip(a._fields, a, b):
        if isinstance(x, float) or isinstance(y, float) or isinstance(x, tuple):
            assert x is not None and y is not None and numpy.allclose(x, y, atol=1e-6), (nm, a, b)
        else:
            assert x == y, (nm, a, b)


def caixa(m, e, g):
    """Caixa de create_shape no mundo == Geo (pilar: eixos do perfil girados; viga: u, lateral, z)."""
    zn = float(U.get_local_placement(m.f.by_guid(g.nivel).ObjectPlacement)[2, 3]) / m.k
    v = _verts(e)
    if hasattr(g, "rotacao"):
        c, s = math.cos(g.rotacao), math.sin(g.rotacao)
        loc = (v - (g.ponto[0], g.ponto[1], zn + g.base)) @ numpy.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]).T
        if g.forma == "circular":
            r = numpy.hypot(loc[:, 0], loc[:, 1])
            assert r.max() == pytest.approx(g.diametro / 2, abs=1e-5) and r.min() >= g.diametro / 2 * math.cos(math.pi / 6) - 1e-5
        else:
            assert (loc[:, 0].min(), loc[:, 0].max(), loc[:, 1].min(), loc[:, 1].max()) == pytest.approx(
                (-g.largura / 2, g.largura / 2, -g.profundidade / 2, g.profundidade / 2), abs=1e-5), g
        assert (loc[:, 2].min(), loc[:, 2].max()) == pytest.approx((0., g.altura), abs=1e-5), g
        return
    L = math.hypot(g.p2[0] - g.p1[0], g.p2[1] - g.p1[1])
    u = ((g.p2[0] - g.p1[0]) / L, (g.p2[1] - g.p1[1]) / L)
    loc = (v - (g.p1[0], g.p1[1], zn + g.deslocamento)) @ numpy.array([[u[0], u[1], 0], [-u[1], u[0], 0], [0, 0, 1]]).T
    assert (loc[:, 0].min(), loc[:, 0].max(), loc[:, 1].min(), loc[:, 1].max(), loc[:, 2].min(), loc[:, 2].max()) == pytest.approx(
        (0., L, -g.largura / 2, g.largura / 2, -g.altura, 0.), abs=1e-5), g


def intacto(m, antes, passos):
    assert R.diferencas(antes, m.foto()) == [] and len(m.h._lh) == passos and not m.h._quebrado


def passo(m, fn, gid, rotulo, **kw):  # 1 passo, Resumo, nada órfão, continua editável; devolve (antes, depois, resumo)
    from openbim_app import transacao as T
    antes, orf, n = m.foto(), orfaos(m.f), len(m.h._lh)
    r = fn(m.s, m.h, gid, **kw)
    assert isinstance(r, T.Resumo), r
    assert len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == rotulo and not m.h._quebrado, "um passo só"
    assert orfaos(m.f) <= orf, f"sobrou entidade órfã: {sorted(orfaos(m.f) - orf)[:8]}"
    rec = (_es().reconhecer_editavel_pilar if "pilar" in rotulo else _es().reconhecer_editavel_viga)(m.f, gid)
    assert rec == ("editavel", None), rec
    return antes, m.foto(), r


def ida_e_volta(m, antes, depois):
    assert mover(m, True) is not None and R.diferencas(antes, m.foto()) == [], "Ctrl+Z não voltou tudo"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"


def sem_passo(m, fn, gid, **kw):
    antes, n = m.foto(), len(m.h._lh)
    assert fn(m.s, m.h, gid, **kw) is None, kw
    intacto(m, antes, n)


def pilar(m, **kw):
    E = _es()
    return E.criar_pilar(m.s, m.h, geop(m, "Cobertura", **kw), fabrica=("P base", "Concreto"))


@pytest.mark.parametrize("forma", ["retangular", "circular"])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_mudar_pilar_altura_base_rotacao(novo, esquema, unidade, forma):
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = pilar(m, forma=forma, rotacao=0.7 if forma == "retangular" else 0.0)
    col = m.f.by_guid(gid)
    g0 = E.ler_pilar(m.f, gid)
    n0, contagem = m.foto(), len(list(m.f))
    for kw in (dict(), dict(altura=g0.altura + 1e-8), dict(base=g0.base - 1e-8), dict(estrutural=g0.estrutural),
               dict(tipo=g0.tipo), dict(topo_preso=False), dict(altura=g0.altura, base=g0.base, estrutural=g0.estrutural)):
        sem_passo(m, E.mudar_pilar, gid, **kw)
    if forma == "retangular":
        for r in (0.7 + 2 * math.pi, 0.7 - 4 * math.pi, 0.7 + 5e-7):
            sem_passo(m, E.mudar_pilar, gid, rotacao=r)
    pedidos = [dict(altura=3.1), dict(base=-0.35), dict(altura=2.5, base=0.5)]
    if forma == "retangular":
        pedidos += [dict(rotacao=1.9), dict(rotacao=-1.0, altura=4.0, base=0.0)]
    g = g0
    for kw in pedidos:
        antes, depois, r = passo(m, E.mudar_pilar, gid, "Editar pilar", **kw)
        assert gid in r.alterados, r
        exp = {**kw, "rotacao": kw["rotacao"] % (2 * math.pi)} if "rotacao" in kw else kw
        g = g._replace(**exp)
        igual(E.ler_pilar(m.f, gid), g)
        caixa(m, col, g)
        assert corpo(col).Depth == round(g.altura * m.k, 6), "Depth com ruído ou sem conversão"
        assert col.ObjectPlacement.PlacementRelTo == nivel(m.f, "Cobertura").ObjectPlacement
        ida_e_volta(m, antes, depois)
    valido(m.f)
    passo(m, E.mudar_pilar, gid, "Editar pilar", altura=g0.altura, base=g0.base, **({"rotacao": g0.rotacao} if forma == "retangular" else {}))
    igual(E.ler_pilar(m.f, gid), g0)
    assert len(list(m.f)) == contagem, "regravar deixou entidade a mais ou a menos"
    for _ in range(len(pedidos) + 1):
        mover(m, True)
    assert R.diferencas(n0, m.foto()) == []


@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_mudar_pilar_tipo(novo, esquema, unidade):
    E, m = _es(), abrir(novo, esquema, unidade)
    a, b = pilar(m, rotacao=0.7), pilar(m, ponto=(5., 5.))
    ta = tipo_de(m.f, m.f.by_guid(a))
    tb = E.criar_tipo_pilar(m.s, m.h, "P 30x50", "retangular", "Aço", largura=0.30, profundidade=0.50)
    tc = E.criar_tipo_pilar(m.s, m.h, "PC35", "circular", "Concreto", diametro=0.35)
    ga, gb = E.ler_pilar(m.f, a), E.ler_pilar(m.f, b)
    sem_passo(m, E.mudar_pilar, a, tipo=ta.GlobalId)

    def confere(gid, tp, g):
        col, tpe = m.f.by_guid(gid), m.f.by_guid(tp)
        igual(E.ler_pilar(m.f, gid), g)
        caixa(m, col, g)
        assert tipo_de(m.f, col) == tpe and col.Name == tpe.Name
        assert len([r for r in m.f.by_type("IfcRelDefinesByType") if r.RelatingType == tpe]) == 1, "1 relação por tipo"
        if esquema == "IFC4":
            [u], [mps] = mats(col), mats(tpe)
            assert u.is_a("IfcMaterialProfileSetUsage") and u.ForProfileSet == mps and u.CardinalPoint == 5
            assert corpo(col).SweptArea == mps.MaterialProfiles[0].Profile
    antes, depois, r = passo(m, E.mudar_pilar, a, "Editar pilar", tipo=tb)
    assert a in r.alterados
    confere(a, tb, ga._replace(tipo=tb, largura=0.30, profundidade=0.50))
    confere(b, ta.GlobalId, gb)
    assert tipo_de(m.f, m.f.by_guid(b)) == ta, "o tipo velho ainda tem b"
    ida_e_volta(m, antes, depois)
    passo(m, E.mudar_pilar, b, "Editar pilar", tipo=tb)
    assert not [r for r in m.f.by_type("IfcRelDefinesByType") if r.RelatingType == ta], "relação vazia do tipo velho fica"
    confere(b, tb, gb._replace(tipo=tb, largura=0.30, profundidade=0.50))
    antes, depois, _ = passo(m, E.mudar_pilar, a, "Editar pilar", tipo=tc, altura=3.0)
    confere(a, tc, ga._replace(tipo=tc, forma="circular", largura=None, profundidade=None, diametro=0.35, rotacao=0.0, altura=3.0))
    valido(m.f)
    ida_e_volta(m, antes, depois)
    passo(m, E.mudar_pilar, a, "Editar pilar", tipo=ta.GlobalId, rotacao=0.7, altura=ga.altura)
    confere(a, ta.GlobalId, ga)
    valido(m.f)


def _pset(f, e):
    return next(r.RelatingPropertyDefinition for r in e.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")
                and r.RelatingPropertyDefinition.Name == "Pset_ColumnCommon")


@pytest.mark.parametrize("modo", ["mesma_rel", "mesmo_pset", "sozinho", "sem_pset"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_estrutural_pset_seguro(novo, esquema, unidade, modo):
    E, m = _es(), abrir(novo, esquema, unidade)
    a, b = pilar(m, estrutural=True), pilar(m, ponto=(5., 5.), estrutural=True)
    ca, cb, f = m.f.by_guid(a), m.f.by_guid(b), m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        ps = _pset(f, ca)
        ps.HasProperties = (*ps.HasProperties, f.createIfcPropertySingleValue("IsExternal", None, f.createIfcBoolean(True), None),
                            f.createIfcPropertySingleValue("Reference", None, f.createIfcIdentifier("PX"), None))
        rb = next(r for r in cb.IsDefinedBy if r.is_a("IfcRelDefinesByProperties"))
        if modo == "mesma_rel":
            velho = rb.RelatingPropertyDefinition
            rb.RelatingPropertyDefinition = ps
            UE.remove_deep2(f, velho)
            rb.RelatedObjects = (*rb.RelatedObjects, ca)
            ra = next(r for r in ca.IsDefinedBy if r.is_a("IfcRelDefinesByProperties") and r != rb)
            f.remove(ra)
        elif modo == "mesmo_pset":
            velho, rb.RelatingPropertyDefinition = rb.RelatingPropertyDefinition, ps
            UE.remove_deep2(f, velho)
        elif modo == "sem_pset":
            ra = next(r for r in ca.IsDefinedBy if r.is_a("IfcRelDefinesByProperties"))
            f.remove(ra)
            UE.remove_deep2(f, ps)
    g0, gb, pb = E.ler_pilar(f, a), E.ler_pilar(f, b), UE.get_psets(cb, psets_only=True)["Pset_ColumnCommon"]
    assert g0.estrutural is (modo != "sem_pset")
    novo_v = modo == "sem_pset"
    sem_passo(m, E.mudar_pilar, a, estrutural=g0.estrutural)
    antes, depois, _ = passo(m, E.mudar_pilar, a, "Editar pilar", estrutural=novo_v)
    igual(E.ler_pilar(f, a), g0._replace(estrutural=novo_v))
    pa = UE.get_psets(ca, psets_only=True)["Pset_ColumnCommon"]
    assert pa["LoadBearing"] is novo_v
    if modo != "sem_pset":
        assert (pa["IsExternal"], pa["Reference"]) == (True, "PX"), "outras propriedades do Pset somem"
    assert UE.get_psets(cb, psets_only=True)["Pset_ColumnCommon"] == pb and E.ler_pilar(f, b) == gb, "o pilar b mudou junto"
    assert len([r for r in ca.IsDefinedBy if r.is_a("IfcRelDefinesByProperties") and r.RelatingPropertyDefinition.Name == "Pset_ColumnCommon"]) == 1
    caixa(m, ca, g0)
    valido(f)
    ida_e_volta(m, antes, depois)
