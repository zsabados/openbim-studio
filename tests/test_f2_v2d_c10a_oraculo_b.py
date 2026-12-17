# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-A-C10a parte b (Opus; só o Opus edita): recusas de `edicao.mover` (classe, grade R14, entradas). API e
modelo: docstring da parte a. Recusa = ValueError com motivo, nada muda, sem passo (parte a, `recusa`). Depois de cada
recusa, um lote bom ainda move (recusar tudo não passa).
Classe que não move (spec §7.4, "Mover esta peça vem depois." é da tela, C10b): janela, porta, vão, laje, nível, tipo,
  GlobalId inexistente; sozinha ou no meio de um lote bom (nada anda).
Grade (R14, IfcGridPlacement): na parede, no pilar, na viga, na cadeia da viga e na janela (dependente que andaria).
Hoje falha: `edicao.mover` não existe (AttributeError)."""
import ifcopenshell.guid
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c3a_oraculo import pt, raiz
from test_f2_s04_c4a_oraculo import ESQ, novo  # noqa: F401  (novo = fixture)
from test_f2_v2d_c10a_oraculo import V, _ed, lp, montar, passo, recusa

BOM = ["W1", "P1", "V1"]


def _extra(m, quem):  # GlobalId da peça de classe que não move
    f, g = m.f, m.g
    if quem in g:
        return g[quem]
    if quem == "inexistente":
        return ifcopenshell.guid.new()
    if quem == "nivel":
        return nivel(f, "Térreo").GlobalId
    if quem == "tipo_pilar":
        return next(r.RelatingType for r in f.by_type("IfcRelDefinesByType") if f.by_guid(g["P1"]) in r.RelatedObjects).GlobalId
    nv = nivel(f, "Térreo")
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        e = raiz(f, {"laje": "IfcSlab", "porta": "IfcDoor", "movel": "IfcFurnishingElement"}[quem], Name=quem,
                 ObjectPlacement=lp(m, nv.ObjectPlacement, 3.0, 3.0, 0.0))
        nv.ContainsElements[0].RelatedElements = (*nv.ContainsElements[0].RelatedElements, e)
    return e.GlobalId


@pytest.mark.parametrize("quem", ["Janela", "Vao", "porta", "laje", "movel", "nivel", "tipo_pilar", "inexistente"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_classe_que_nao_move_recusa_sem_mexer(novo, esquema, unidade, quem):
    m = montar(novo, esquema, unidade)
    x = _extra(m, quem)
    recusa(m, [x])
    recusa(m, [m.g["W1"], m.g["P1"], x, m.g["V1"]])  # lote com 1 de classe ruim: nada anda
    recusa(m, (x, m.g["W2"]))
    passo(m, BOM, set(BOM))


def _grade(m):  # IfcGrid G (peça parada no Térreo) e uma IfcGridPlacement no cruzamento A/1
    f, k = m.f, m.k
    eixo = lambda n, p: f.createIfcGridAxis(n, f.createIfcPolyline([pt(f, 0.0, 0.0), pt(f, *p)]), True)  # noqa: E731
    nv = nivel(f, "Térreo")
    gr = raiz(f, "IfcGrid", Name="G", ObjectPlacement=lp(m, nv.ObjectPlacement, 0.0, 0.0, 0.0))
    gr.UAxes, gr.VAxes = [eixo("A", (20.0 * k, 0.0))], [eixo("1", (0.0, 20.0 * k))]
    return f.createIfcGridPlacement(f.createIfcVirtualGridIntersection([gr.UAxes[0], gr.VAxes[0]], (0.0, 0.0, 0.0)), None)


GRADE = {"parede": ("W1", ["W1", "P2", "V1"]), "pilar": ("P1", ["W1", "P1", "V1"]), "viga": ("V1", ["W2", "P1", "V1"]),
         "cadeia_da_viga": ("V1", ["W1", "V1"]), "janela": ("Janela", ["P1", "W2", "V1"])}


@pytest.mark.parametrize("onde", list(GRADE))
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_grade_recusada_r14(novo, esquema, unidade, onde):
    m = montar(novo, esquema, unidade)
    alvo, lote = GRADE[onde]
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="grade"):
        gp, e = _grade(m), m.f.by_guid(m.g[alvo])
        if onde == "cadeia_da_viga":
            e.ObjectPlacement = m.f.createIfcLocalPlacement(gp, e.ObjectPlacement.RelativePlacement)
        else:
            e.ObjectPlacement = gp
    recusa(m, [m.g[n] for n in lote])
    if onde != "janela":
        recusa(m, [m.g[alvo]])
    if onde != "cadeia_da_viga":  # grade sem dono na cadeia de peça parada: borda do S03, não fixada aqui
        bons = [n for n in ("W1", "P2", "Pf", "Wf") if n != alvo]
        passo(m, bons, set(bons))


@pytest.mark.parametrize("ruim", ["str", "item_int", "item_none", "set"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_guids_ruins(novo, esquema, unidade, ruim):
    m = montar(novo, esquema, unidade)
    g = m.g
    gs = {"str": g["W1"], "item_int": [g["W1"], 5, g["P1"]], "item_none": [g["V1"], None], "set": {g["W1"], g["P1"]}}[ruim]
    recusa(m, gs)


@pytest.mark.parametrize("v", [None, "2,0,0", (2.0, 0.0), (2.0, 0.0, 0.0, 0.0), (True, 0, 0), (float("nan"), 0, 0),
                               (float("inf"), 0, 0), (2e6, 0.0, 0.0), (0.0, -1e7, 0.0)], ids=lambda v: repr(v)[:20])
def test_vetor_ruim(novo, v):
    m = montar(novo)
    recusa(m, [m.g[n] for n in BOM], v)
    passo(m, BOM, set(BOM), V)
