# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C5b (Opus; só o Opus edita): `paredes.mover` na casa do modelo Brasil (IFC4 mm e IFC2X3 m), com topo preso,
registro estragado, GlobalId de fora, vão, entradas absurdas e mutação "$"/singular na parede e no nível dela. API: docstring
do c5a (nada muda aqui). Fixados aqui:
  - parede nossa: ler(g) depois = antes com p1 e p2 + (dx, dy); base, altura, espessura, linha e tipo iguais; posição segue
    relativa ao nível (PlacementRelTo = posição do nível), contêiner igual, reconhecer igual; nada órfão; validate 0 erros.
  - .obim: mover não toca o lateral (registro de topo preso, registro lixo, id que não decodifica: tudo igual); a parede presa
    movida continua presa (um plano de níveis depois recalcula o topo dela).
  - GlobalId de fora (22 caracteres com "-") e IfcWallStandardCase movem normal. Parede com vão (travada): vão e porta andam.
  - origem da posição de cada parede movida fica em |x|, |y| <= 1e6 m no mundo (a caixa do criar; escolha deste oráculo):
    destino fora = ParedeInvalida, nada muda. Vetor com int ou numpy.float64: aceito. Entradas fora da regra: ParedeInvalida, nada muda (lista no c5a).
  - Mutação (como o c4f): para cada "$" ou valor singular na posição/corpo da parede ou na posição do nível dela, mover dá
    ParedeInvalida com tudo intacto OU move no invariante do c5a (posição da parede finita antes e depois, anda v exato, Ctrl+Z
    exato). Nunca exceção crua. Mutação só no corpo não impede mover (travada move, decisão 11); sem ObjectPlacement: recusa.
    A parede de controle em outro nível move sempre (recusar tudo não passa).
  - Dependente que move com posição que não se calcula (Location 2D absoluta; pendurado em pai de eixo nulo): recusa.
  - Outro nível com IfcGridPlacement na cadeia: recusar (ParedeInvalida) ou mover no invariante; nunca exceção crua.
Hoje falha: AttributeError (`paredes.mover` não existe)."""
import math

import ifcopenshell.guid
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover, nivel
from test_f2_s04_c1_oraculo import _pa, rep
from test_f2_s04_c2a_oraculo import orfaos
from test_f2_s04_c3a_oraculo import poli, pt, raiz
from test_f2_s04_c4a_oraculo import ESQ, REG, _nv, aplicar, cod, nada, novo, parede, passos, reg, um_passo, valido  # noqa: F401
from test_f2_s04_c4f_oraculo import MUTA, _d
from test_f2_s04_c5a_oraculo import _w, invariante

V = (2.0, -1.0, 0.0)


def move(m, guids, movem, v=V):
    antes, n = _w(m.f), passos(m)
    foto = m.foto()
    assert _pa().mover(m.s, m.h, guids, v) is not None and passos(m) == n + 1
    invariante(m, antes, movem, v)
    um_passo(m, foto, "Mover")
    assert not m.h.quebrado


def recusa_ou_move(m, guids, movem, v=V):
    antes, n = m.foto(), passos(m)
    try:
        _pa().mover(m.s, m.h, guids, v)
    except _pa().ParedeInvalida:
        nada(m, antes, n)
        assert not m.h.quebrado
        return "recusou"
    mover(m, True)
    move(m, guids, movem, v)
    return "moveu"


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_parede_nossa_presa_e_registros(novo, esquema, unidade):
    P, m = _pa(), novo(esquema, unidade)
    g, h = parede(m), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0), linha="esquerda")
    x = parede(m, p1=(0.0, 5.0), p2=(0.0, 9.0))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="obim de fora") as t:
        t.lado.criar("paredes", cod(x), {"versao": 2})  # registro lixo
        t.lado.criar("paredes", "nao_decodifica", {"versao": 1})
    lat = {i: m.lat.obter("paredes", i) for i in m.lat.ids("paredes")}
    ga, ha = P.ler(m.f, g), P.ler(m.f, h)
    d0, orf = rep(m.f.by_guid(h), "Body").Items[0].Depth, orfaos(m.f)
    move(m, [g, h, x], {g, h, x})
    for a, w in ((ga, g), (ha, h)):
        n = P.ler(m.f, w)
        sh = lambda p: (p[0] + V[0], p[1] + V[1])  # noqa: E731
        assert (n.nivel, n.linha, n.tipo) == (a.nivel, a.linha, a.tipo)
        assert numpy.allclose([*n.p1, *n.p2, n.base, n.altura, n.espessura], [*sh(a.p1), *sh(a.p2), a.base, a.altura, a.espessura], atol=1e-6)
        e, nv = m.f.by_guid(w), nivel(m.f, "Térreo")
        assert e.ObjectPlacement.PlacementRelTo == nv.ObjectPlacement and [r.RelatingStructure for r in e.ContainedInStructure] == [nv]
        assert P.reconhecer_editavel(m.f, w).estado == "editavel"
    assert {i: m.lat.obter("paredes", i) for i in m.lat.ids("paredes")} == lat and reg(m, h) == REG(m, "Cobertura")
    assert rep(m.f.by_guid(h), "Body").Items[0].Depth == d0 and orfaos(m.f) <= orf, "mover não toca .obim, Depth nem deixa órfão"
    valido(m.f)
    aplicar(m, _nv().MudarCota(nivel(m.f, "Cobertura").GlobalId, 4.0 * m.k, False))
    n = P.ler(m.f, h)
    assert reg(m, h) == REG(m, "Cobertura") and n.base + n.altura == pytest.approx(4.0, abs=1e-6), "movida continua presa"


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_travada_com_vao_fora_do_padrao_e_standardcase(novo, esquema, unidade):
    P, m = _pa(), novo(esquema, unidade)
    f, k = m.f, m.k
    g, x = parede(m), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    nv = nivel(f, "Térreo")
    lp = lambda rel, *c: f.createIfcLocalPlacement(rel, f.createIfcAxis2Placement3D(pt(f, *(v * k for v in c))))  # noqa: E731
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="de fora"):
        w = f.by_guid(g)
        vao = raiz(f, "IfcOpeningElement", Name="Vao", ObjectPlacement=lp(w.ObjectPlacement, 0.5, 0.0, 0.0))
        porta = raiz(f, "IfcDoor", Name="Porta", ObjectPlacement=lp(None, 2.0, 2.5, 0.0))  # absoluta
        raiz(f, "IfcRelVoidsElement", RelatingBuildingElement=w, RelatedOpeningElement=vao)
        raiz(f, "IfcRelFillsElement", RelatingOpeningElement=vao, RelatedBuildingElement=porta)
        sc = raiz(f, "IfcWallStandardCase", Name="SC", ObjectPlacement=lp(nv.ObjectPlacement, 5.0, 5.0, 0.0))
        nv.ContainsElements[0].RelatedElements = (*nv.ContainsElements[0].RelatedElements, porta, sc)
        f.by_guid(x).GlobalId = gx = "012345678901234567890-"
    assert P.reconhecer_editavel(f, g) == P.Reconhecimento("travada", "abertura")
    move(m, [g, gx, sc.GlobalId], {g, vao.GlobalId, porta.GlobalId, gx, sc.GlobalId})  # sem validate: SC sem usage de propósito


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_limites_aceitos_e_sem_passo(novo, esquema, unidade):
    P, m = _pa(), novo(esquema, unidade)
    g = parede(m)  # origem da posição em (1, 2) m
    antes, n = m.foto(), passos(m)
    for v in ((1e6, 0.0, 0.0), (0.0, -1e6 - 3, 0.0)):  # destino da origem fora de |x|, |y| <= 1e6 m (a caixa do criar)
        with pytest.raises(P.ParedeInvalida):
            P.mover(m.s, m.h, [g], v)
    nada(m, antes, n)
    move(m, [g], {g}, (1e6 - 10, -1e6 + 10, 0.0))
    move(m, [g], {g}, (-(1e6 - 10), 1e6 - 10, 0.0))
    move(m, [g], {g}, (2, -3, 0))
    move(m, [g], {g}, (numpy.float64(0.25), 0.5, -0.0))
    antes, n = m.foto(), passos(m)
    for gs, v in (([], V), ([g], (0.0, 0.0, 0.0)), ([g, g], (0, 0, 0))):
        assert P.mover(m.s, m.h, gs, v) is None
    nada(m, antes, n)


NAN, INF = float("nan"), float("inf")
RUINS_V = {"none": None, "texto": "1,0,0", "dois": (1.0, 0.0), "quatro": (1.0, 0.0, 0.0, 0.0), "nan": (NAN, 0.0, 0.0),
           "inf": (INF, 0.0, 0.0), "menos_inf": (0.0, -INF, 0.0), "z_nan": (0.0, 0.0, NAN), "acima_1e6": (1e6 + 1, 0.0, 0.0),
           "abaixo_1e6": (0.0, -1e6 - 1, 0.0), "int_enorme": (10 ** 400, 0, 0), "bool": (True, 0.0, 0.0), "z": (0.0, 0.0, 0.001),
           "z_neg": (1.0, 0.0, -0.5), "comp_texto": ("1", 0.0, 0.0), "dict": {0: 1.0, 1: 0.0, 2: 0.0}, "1e308": (1e308, 0.0, 0.0),
           "comp_none": (1.0, None, 0.0)}
RUINS_G = {"str_sozinho": lambda g, o: g, "none": lambda g, o: None, "int": lambda g, o: 5, "item_none": lambda g, o: [None],
           "item_int": lambda g, o: [123], "inexistente": lambda g, o: [ifcopenshell.guid.new()],
           "fora_inexistente": lambda g, o: ["012345678901234567890-"], "vazio_txt": lambda g, o: [""],
           "laje": lambda g, o: [o["laje"]], "nivel": lambda g, o: [o["nivel"]], "tipo": lambda g, o: [o["tipo"]],
           "lote_laje": lambda g, o: [g, o["laje"]], "lote_inexistente": lambda g, o: [g, ifcopenshell.guid.new()],
           "set": lambda g, o: {g}}


@pytest.mark.parametrize("caso", [*(f"v_{c}" for c in RUINS_V), *(f"g_{c}" for c in RUINS_G)])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_entradas_recusadas(novo, esquema, unidade, caso):
    P, m = _pa(), novo(esquema, unidade)
    g = parede(m)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="laje"):
        laje = raiz(m.f, "IfcSlab", Name="Laje").GlobalId
    o = {"laje": laje, "nivel": nivel(m.f, "Térreo").GlobalId, "tipo": m.f.by_type("IfcWallType")[0].GlobalId}
    gs, v = ([g], RUINS_V[caso[2:]]) if caso.startswith("v_") else (RUINS_G[caso[2:]](g, o), V)
    antes, n = m.foto(), passos(m)
    with pytest.raises(P.ParedeInvalida):
        P.mover(m.s, m.h, gs, v)
    nada(m, antes, n)
    assert not m.h.quebrado


def _rpn(m):
    return nivel(m.f, "Térreo").ObjectPlacement.RelativePlacement


MUTA_N = {"n_axis_zero": lambda m: setattr(_rpn(m), "Axis", m.f.createIfcDirection((0.0, 0.0, 0.0))),
          "n_axis_igual_refdir": lambda m: setattr(_rpn(m), "Axis", m.f.createIfcDirection((1.0, 0.0, 0.0))),
          "n_refdir_zero": lambda m: setattr(_rpn(m), "RefDirection", m.f.createIfcDirection((0.0, 0.0, 0.0))),
          "n_location_$": lambda m: setattr(_rpn(m), "Location", None),
          "n_location_2d": lambda m: setattr(_rpn(m), "Location", pt(m.f, 0.0, 0.0)),
          "n_relplacement_$": lambda m: setattr(nivel(m.f, "Térreo").ObjectPlacement, "RelativePlacement", None),
          "n_objectplacement_$": lambda m: setattr(nivel(m.f, "Térreo"), "ObjectPlacement", None),
          "n_location_enorme": lambda m: setattr(_rpn(m), "Location", pt(m.f, 1e308, 0.0, 0.0))}
MOVE = {"representation_$", "position_$", "position_location_$", "extdir_$", "depth_$", "sweptarea_$", "extdir_zero",
        "position_singular", "position_2d", "axis_$", "refdir_$", "w_girada"}  # corpo estragado ou posição válida: tem de mover


@pytest.mark.parametrize("muta", [*MUTA, *MUTA_N, "w_location_enorme", "w_girada"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_mutacao(novo, esquema, unidade, muta):
    m = novo(esquema, unidade)
    g, h = parede(m), parede(m, "Cobertura", p1=(0.0, 0.0), p2=(3.0, 0.0))  # h: controle em outro nível
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        w = m.f.by_guid(g)
        if muta in MUTA:
            MUTA[muta](w)
        elif muta in MUTA_N:
            MUTA_N[muta](m)
        elif muta == "w_location_enorme":
            w.ObjectPlacement.RelativePlacement.Location = pt(m.f, 1e308, 0.0, 0.0)
        else:
            rp = w.ObjectPlacement.RelativePlacement
            rp.RefDirection = _d(w, math.cos(0.3), math.sin(0.3), 0.0)
    r = recusa_ou_move(m, [g], {g})
    if muta in MOVE:
        assert r == "moveu", f"{muta}: travada pelo corpo move (decisão 11)"
    if muta in ("objectplacement_$", "n_axis_zero"):
        assert r == "recusou", f"{muta}: sem posição ou posição não finita no mundo não move"
    move(m, [h], {h})


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_outro_nivel_em_grade(novo, esquema, unidade):  # borda do S03 (respec C4 §6): recusar ou mover, nunca crua
    m = novo(esquema, unidade)
    g, k = parede(m), m.k
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="grade de fora"):
        ax = [m.f.createIfcGridAxis(t, poli(m.f, k, xy), True) for t, xy in (("A", [(0, -9), (0, 9)]), ("1", [(-9, 0), (9, 0)]))]
        raiz(m.f, "IfcGrid", Name="G", UAxes=[ax[0]], VAxes=[ax[1]])
        nivel(m.f, "Cobertura").ObjectPlacement.PlacementRelTo = m.f.createIfcGridPlacement(
            m.f.createIfcVirtualGridIntersection(ax, [0.0, 0.0, 0.0]), None)
    recusa_ou_move(m, [g], {g})


@pytest.mark.parametrize("estrago", ["vao_location_2d", "porta_presa_a_eixo_singular"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_dependente_com_posicao_estragada(novo, esquema, unidade, estrago):  # dependente que não anda v exato: recusa
    m = novo(esquema, unidade)
    f, k, g = m.f, m.k, parede(m)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="de fora"):
        w = f.by_guid(g)
        if estrago == "vao_location_2d":  # Location 2D: somar só x, y "funciona", mas a posição não se calcula
            rel, loc = None, pt(f, 0.5 * k, 0.0)  # absoluto: o mover tem de somar nele
        else:  # vão pendurado numa coluna parada de eixo nulo: posição do pai não finita
            col = raiz(f, "IfcColumn", Name="Col", ObjectPlacement=f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(
                pt(f, 0.0, 0.0, 0.0), f.createIfcDirection((0.0, 0.0, 0.0)), None)))
            rel, loc = col.ObjectPlacement, pt(f, 1.0 * k, 0.0, 0.0)
        vao = raiz(f, "IfcOpeningElement", Name="Vao", ObjectPlacement=f.createIfcLocalPlacement(rel, f.createIfcAxis2Placement3D(loc)))
        raiz(f, "IfcRelVoidsElement", RelatingBuildingElement=w, RelatedOpeningElement=vao)
    assert recusa_ou_move(m, [g], {g, vao.GlobalId}) == "recusou"
