# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C3 parte b (mudar_viga, peças importadas, peças que dividem entidades, GlobalId de fora).
API e escolhas: docstring de test_f2_s06_c3a_oraculo.py. Aqui, além dela:
  mudar_viga tipo: p1, p2 (eixo topo-centro) e deslocamento ficam: o topo fica parado e o fundo sobe/desce; a largura cresce
      simétrica ao eixo. nivel: GlobalId de IfcBuildingStorey válido (spec §3 _nivel_ok); p1, p2 no mundo e deslocamento
      ficam (topo em z_novo + deslocamento); a viga sai da IfcRelContainedInSpatialStructure velha (que sai se ficar vazia) e
      entra na do nível novo; PlacementRelTo = ObjectPlacement do nível novo. deslocamento: topo e fundo andam juntos.
  Toda viga regravada fica na Convenção B (spec §2): placement com Y = (0,0,1) e Z = u, det +1, solid.Position =
      (0, -altura*k/2, 0), ExtrudedDirection (0,0,1), Axis (0,0,0)->(0,0,L*k). Viga importada na Convenção A (Revit/ArchiCAD)
      normaliza na 1ª edição mantendo a mesma caixa no mundo.
  Importados editáveis (C2a/C2b): mudar só mexe no pedido; ler/caixa/editável conferidos depois.
  Peças que dividem ObjectPlacement, Representation, material ou Pset com outra: a outra não muda (nada é editado no lugar
      se tem outro dono; remove_deep2 só no que ficou sem inverso).
  GlobalId fora do padrão (texto de 22 caracteres com "-", arquivo de fora): mudar funciona (C3 não grava no .obim)."""
import math

import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import mover, nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _sem_edit_placement, _verts, geov, valido  # noqa: F401
from test_f2_s06_c2a_oraculo import clone_col, montar, poli, pt, rep, tira_rep
from test_f2_s06_c3a_oraculo import ESQ2, ESQ4, abrir, caixa, corpo, ida_e_volta, igual, mats, passo, pilar, sem_passo, tipo_de

P1, P2, DESL, BW, BH = (1.0, 2.0), (4.0, 6.0), -0.10, 0.20, 0.40


def viga(m, **kw):
    return _es().criar_viga(m.s, m.h, geov(m, "Cobertura", **kw), fabrica=("V base", "Concreto"))


def conv_b(m, beam, g):
    M = U.get_local_placement(beam.ObjectPlacement)
    L = math.hypot(g.p2[0] - g.p1[0], g.p2[1] - g.p1[1])
    u = ((g.p2[0] - g.p1[0]) / L, (g.p2[1] - g.p1[1]) / L, 0.0)
    assert numpy.linalg.det(M[:3, :3]) == pytest.approx(1., abs=1e-9) and numpy.allclose(M[:3, 1], (0, 0, 1), atol=1e-9) and numpy.allclose(M[:3, 2], u, atol=1e-9)
    ex = corpo(beam)
    assert tuple(ex.Position.Location.Coordinates) == pytest.approx((0., -g.altura * m.k / 2, 0.), abs=1e-6 * m.k) and tuple(ex.ExtrudedDirection.DirectionRatios) == (0., 0., 1.)
    assert numpy.allclose([q.Coordinates for q in rep(beam, "Axis").Items[0].Points], [(0, 0, 0), (0, 0, ex.Depth)], atol=1e-6 * m.k)
    assert beam.ObjectPlacement.PlacementRelTo == m.f.by_guid(g.nivel).ObjectPlacement
    assert [r.RelatingStructure.GlobalId for r in beam.ContainedInStructure] == [g.nivel]
    if m.f.schema == "IFC4":
        [u_] = mats(beam)
        assert u_.is_a("IfcMaterialProfileSetUsage") and u_.CardinalPoint == 8 and u_.ForProfileSet == mats(tipo_de(m.f, beam))[0]


@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_mudar_viga_tipo_desl_nivel(novo, esquema, unidade):
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = viga(m)
    beam, cob, ter = m.f.by_guid(gid), nivel(m.f, "Cobertura"), nivel(m.f, "Térreo")
    tb = E.criar_tipo_viga(m.s, m.h, "V 30x60", 0.30, 0.60, "Aço")
    g0, n0 = E.ler_viga(m.f, gid), len(list(m.f))
    for kw in (dict(), dict(deslocamento=g0.deslocamento + 1e-8), dict(nivel=g0.nivel), dict(tipo=g0.tipo),
               dict(tipo=g0.tipo, nivel=g0.nivel, deslocamento=g0.deslocamento)):
        sem_passo(m, E.mudar_viga, gid, **kw)
    g = g0
    for kw, exp in ((dict(tipo=tb), dict(tipo=tb, largura=0.30, altura=0.60)), (dict(deslocamento=-0.25), dict(deslocamento=-0.25)),
                    (dict(nivel=ter.GlobalId), dict(nivel=ter.GlobalId)), (dict(nivel=cob.GlobalId, deslocamento=0.0), dict(nivel=cob.GlobalId, deslocamento=0.0))):
        antes, depois, r = passo(m, E.mudar_viga, gid, "Editar viga", **kw)
        assert gid in r.alterados, r
        g = g._replace(**exp)
        igual(E.ler_viga(m.f, gid), g)
        caixa(m, beam, g)
        conv_b(m, beam, g)
        assert beam.Name == m.f.by_guid(g.tipo).Name
        ida_e_volta(m, antes, depois)
    assert beam not in [e for r in ter.ContainsElements for e in r.RelatedElements]
    valido(m.f)
    passo(m, E.mudar_viga, gid, "Editar viga", tipo=g0.tipo, deslocamento=g0.deslocamento)
    igual(E.ler_viga(m.f, gid), g0)
    assert len(list(m.f)) == n0, "regravar deixou entidade a mais ou a menos"
    valido(m.f)


def conv_a(m, beam, com_eixo):  # Revit/ArchiCAD: placement z para cima, x ao longo; solid gira a extrusão para +x
    f, k, ex, d = m.f, m.k, corpo(beam), m.f.createIfcDirection
    n = nivel(f, "Cobertura")
    L = math.hypot(P2[0] - P1[0], P2[1] - P1[1])
    mn = U.get_local_placement(n.ObjectPlacement)
    inv = numpy.linalg.inv(mn)
    o = inv @ (P1[0] * k, P1[1] * k, mn[2, 3] + DESL * k, 1.0)
    x_loc = inv[:3, :3] @ ((P2[0] - P1[0]) / L, (P2[1] - P1[1]) / L, 0.0)
    velho = beam.ObjectPlacement
    beam.ObjectPlacement = f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(pt(f, *o[:3]), d((0., 0., 1.)), d([float(v) for v in x_loc])))
    if f.get_total_inverses(velho) == 0:
        UE.remove_deep2(f, velho)
    ex.Position = f.createIfcAxis2Placement3D(pt(f, 0.0, 0.0, -BH * k / 2.0), d((1., 0., 0.)), d((0., 1., 0.)))
    if com_eixo:
        rep(beam, "Axis").Items = [poli(f, k, [(0., 0., 0.), (L, 0., 0.)])]
    else:
        tira_rep(f, beam, "Axis")


@pytest.mark.parametrize("com_eixo", [True, False])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_viga_conv_a_normaliza(novo, esquema, unidade, com_eixo):
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = viga(m, p1=P1, p2=P2, deslocamento=DESL, largura=BW, altura=BH)
    beam = m.f.by_guid(gid)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        conv_a(m, beam, com_eixo)
    t2 = E.criar_tipo_viga(m.s, m.h, "V outra 20x40", BW, BH, "Concreto")
    g0 = E.GeoViga(nivel(m.f, "Cobertura").GlobalId, P1, P2, DESL, BW, BH, tipo_de(m.f, beam).GlobalId)
    v0 = _verts(beam)
    antes, depois, _ = passo(m, E.mudar_viga, gid, "Editar viga", tipo=t2)
    v1 = _verts(beam)
    assert numpy.allclose([v1.min(0), v1.max(0)], [v0.min(0), v0.max(0)], atol=1e-6), "a caixa no mundo mudou ao normalizar"
    igual(E.ler_viga(m.f, gid), g0._replace(tipo=t2))
    caixa(m, beam, g0)
    conv_b(m, beam, g0._replace(tipo=t2))
    valido(m.f)
    ida_e_volta(m, antes, depois)
    mover(m, True)
    passo(m, E.mudar_viga, gid, "Editar viga", deslocamento=-0.30)
    g = g0._replace(deslocamento=-0.30)
    igual(E.ler_viga(m.f, gid), g)
    caixa(m, beam, g)
    conv_b(m, beam, g)


IMPORTADOS = ["R2_standardcase_ret", "R2_standardcase_circ_sem_tipo", "R8_ret_pos_desloc_girado", "R8_arb_girado_desloc",
              "R8_circ_pos_desloc", "R8_arb_idx_lineindex", "R9_ext_baixo", "R10_incl_5e-4_passa"]


@pytest.mark.parametrize("caso,esquema,unidade", [pytest.param(c, e, u, id=f"{c}-{e}") for c in IMPORTADOS for e, u in ESQ2
                                                  if not (c.startswith("R2") or "idx" in c) or e == "IFC4"])
def test_pilar_importado_editavel(novo, caso, esquema, unidade):
    E = _es()
    m, alvo, motivo = montar(novo, caso, esquema, unidade)
    assert motivo is None
    gid = alvo.GlobalId
    g0 = E.ler_pilar(m.f, gid)
    tb = E.criar_tipo_pilar(m.s, m.h, "P 30x50", "retangular", "Concreto", largura=0.30, profundidade=0.50)
    antes, depois, _ = passo(m, E.mudar_pilar, gid, "Editar pilar", altura=3.1, estrutural=not g0.estrutural)
    g = g0._replace(altura=3.1, estrutural=not g0.estrutural)
    igual(E.ler_pilar(m.f, gid), g)
    caixa(m, alvo, g)
    assert alvo.is_a() == m.f.by_guid(gid).is_a() and tipo_de(m.f, alvo) == (m.f.by_guid(g0.tipo) if g0.tipo else None)
    valido(m.f)
    ida_e_volta(m, antes, depois)
    passo(m, E.mudar_pilar, gid, "Editar pilar", tipo=tb)
    g = g._replace(tipo=tb, forma="retangular", largura=0.30, profundidade=0.50, diametro=None)
    igual(E.ler_pilar(m.f, gid), g)
    caixa(m, alvo, g)
    valido(m.f)


@pytest.mark.parametrize("alvo", ["pilar", "viga"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_peca_que_divide_entidades(novo, esquema, unidade, alvo):
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = pilar(m, estrutural=True) if alvo == "pilar" else viga(m)
    a = m.f.by_guid(gid)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        b = clone_col(m.f, a, a.is_a())  # mesma posição, representação, tipo, material, Pset e nível
    ler = E.ler_pilar if alvo == "pilar" else E.ler_viga
    g0, gb, pb = ler(m.f, gid), ler(m.f, b.GlobalId), UE.get_psets(b, psets_only=True)
    kw = dict(altura=3.1, estrutural=False, rotacao=1.2) if alvo == "pilar" else dict(deslocamento=-0.3)
    passo(m, E.mudar_pilar if alvo == "pilar" else E.mudar_viga, gid, f"Editar {alvo}", **kw)
    g = g0._replace(**kw)
    igual(ler(m.f, gid), g)
    caixa(m, a, g)
    igual(ler(m.f, b.GlobalId), gb)
    caixa(m, b, gb)
    assert UE.get_psets(b, psets_only=True) == pb, "o Pset da outra peça mudou"
    if esquema == "IFC4":
        valido(m.f)


@pytest.mark.parametrize("alvo", ["pilar", "viga"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_globalid_de_fora(novo, esquema, unidade, alvo):
    E, m = _es(), abrir(novo, esquema, unidade)
    gid = pilar(m) if alvo == "pilar" else viga(m)
    fora = "Peca-de-fora-000000001"
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        m.f.by_guid(gid).GlobalId = fora
    mudar, ler = (E.mudar_pilar, E.ler_pilar) if alvo == "pilar" else (E.mudar_viga, E.ler_viga)
    g0 = ler(m.f, fora)
    kw = dict(altura=3.3) if alvo == "pilar" else dict(deslocamento=-0.2)
    antes, depois, r = passo(m, mudar, fora, f"Editar {alvo}", **kw)
    assert fora in r.alterados
    igual(ler(m.f, fora), g0._replace(**kw))
    caixa(m, m.f.by_guid(fora), g0._replace(**kw))
    ida_e_volta(m, antes, depois)
