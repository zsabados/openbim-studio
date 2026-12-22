# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04b: alças da parede na planta (esticar/girar a ponta, mover pelo meio, canto acompanha)."""
import math
from types import SimpleNamespace

import ifcopenshell.guid
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtWidgets import QApplication

from openbim_app import edicao as ED, esquadrias as ES, paredes as PA
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s07_m1_oraculo import _n0, _orfaos, _parede, _sem_orfaos, _validar
from test_f2_v2d_c10b_oraculo import (apertar, arrastar, cena, clicar_mundo, eixo, enquadrar, erros, esperar,  # noqa: F401
                                      local, parede, passos, soltar)

ESQUEMAS = [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)]


def _eixo(f, g):
    geo = PA._analisar(f, g, permitir_abertura=True)[1]
    return (*geo.p1, *geo.p2)


def _porta(x, parede, pos):
    with x.s.ler() as a:
        tipos = ES.listar_tipos(a, "porta")
    tp = tipos[0].guid if tipos else ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    return ES.criar(x.s, x.h, ES.GeoEsquadria("porta", parede, pos, 0.80, 2.10, None, True, False, tp))


def _pos(f, porta):
    d = ES._analisar(f, porta)[1]
    return (d[5] + d[6]) / 2


@pytest.mark.parametrize("esq,un,k", ESQUEMAS)
def test_esticar_pontas_e_meio_mantem_cantos_e_porta(novo, esq, un, k):
    x = novo(casa(esq, un), k)
    a, tp = _parede(x, (0.0, 0.0), (4.0, 0.0))
    b, _ = _parede(x, (4.0, 0.0), (4.0, 3.0), tp=tp)
    c, _ = _parede(x, (0.0, 3.0), (0.0, 0.0), tp=tp)  # canto com `a` pela ponta final
    porta = _porta(x, a, 1.5)
    vizinha = _porta(x, b, 2.0)  # o canto está em b.p1: a porta mede a partir de b.p2 (1,0 m)
    orfaos = _orfaos(x.f)

    # ponta final: estica; a vizinha do canto acompanha; a porta fica onde estava
    assert ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (5.0, 0.0)) is not None
    assert _eixo(x.f, a) == pytest.approx((0, 0, 5, 0), abs=1e-6)
    assert _eixo(x.f, b) == pytest.approx((5, 0, 4, 3), abs=1e-6)
    assert _eixo(x.f, c) == pytest.approx((0, 3, 0, 0), abs=1e-6)
    assert _pos(x.f, porta) == pytest.approx(1.5, abs=1e-6)
    assert math.dist((5, 0), (4, 3)) - _pos(x.f, vizinha) == pytest.approx(1.0, abs=1e-6)
    # ponta inicial: a porta mantém a distância até a ponta que ficou parada (3,5 m do fim)
    ED.mover_pontas(x.s, x.h, a, (-1.0, 0.0), (5.0, 0.0))
    assert _pos(x.f, porta) == pytest.approx(2.5, abs=1e-6)
    assert _eixo(x.f, c) == pytest.approx((0, 3, -1, 0), abs=1e-6)
    # meio: a parede anda inteira e os dois cantos vão junto
    ED.mover_pontas(x.s, x.h, a, (-1.0, -1.0), (5.0, -1.0))
    assert _eixo(x.f, b)[:2] == pytest.approx((5, -1), abs=1e-6)
    assert _eixo(x.f, c)[2:] == pytest.approx((-1, -1), abs=1e-6)
    assert _pos(x.f, porta) == pytest.approx(2.5, abs=1e-6)
    # girar
    ED.mover_pontas(x.s, x.h, a, (-1.0, -1.0), (5.0, 1.0))
    assert _eixo(x.f, a) == pytest.approx((-1, -1, 5, 1), abs=1e-6)
    for g in (a, b, c, porta):
        assert x.f.by_guid(g)
    _sem_orfaos(x.f, orfaos)
    _validar(x.f)


def test_um_passo_de_desfazer_recusa_sem_mudar_e_nivel(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    a, tp = _parede(x, (0.0, 0.0), (4.0, 0.0))
    b, _ = _parede(x, (4.0, 0.0), (4.0, 3.0), tp=tp)
    outro = next(s.GlobalId for s in x.f.by_type("IfcBuildingStorey") if s.GlobalId != _n0(x.f))
    cima = PA.criar(x.s, x.h, PA.Geo(outro, (4.0, 0.0), (4.0, 3.0), 0.0, 2.8, 0.15, "eixo", tp))
    _porta(x, a, 3.0)
    antes = x.foto()
    with pytest.raises(ES.EsquadriaInvalida):
        ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (3.0, 0.0))  # a porta não cabe
    with pytest.raises(PA.ParedeInvalida):
        ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (0.1, 0.0))
    assert x.foto() == antes
    assert ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (4.0, 0.0)) is None
    ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (6.0, 0.0))
    assert _eixo(x.f, cima) == pytest.approx((4, 0, 4, 3), abs=1e-6)  # outro nível não segue
    with x.s.escrever() as esc:
        x.h.desfazer(esc)
    assert _eixo(x.f, a) == pytest.approx((0, 0, 4, 0), abs=1e-6)
    assert _eixo(x.f, b) == pytest.approx((4, 0, 4, 3), abs=1e-6)


def _travar(s, h, guid):
    with s.escrever() as esc, h.transacao(esc):
        f = esc.arquivo
        w = f.by_guid(guid)
        for rel in list(w.HasAssociations):
            f.remove(rel)
        lista = f.createIfcMaterialList([f.createIfcMaterial("A"), f.createIfcMaterial("B")])
        f.createIfcRelAssociatesMaterial(ifcopenshell.guid.new(), None, None, None, [w], lista)


@pytest.mark.parametrize("esq,un,k", ESQUEMAS)
def test_canto_com_vizinha_travada(novo, esq, un, k):
    x = novo(casa(esq, un), k)
    a, tp = _parede(x, (0.0, 0.0), (4.0, 0.0))
    b, _ = _parede(x, (4.0, 0.0), (4.0, 3.0), tp=tp)
    assert not ED.canto_travado(x.f, a, (0.0, 0.0), (5.0, 0.0))  # vizinha editável acompanha
    _travar(x.s, x.h, b)
    assert ED.canto_travado(x.f, a, (0.0, 0.0), (5.0, 0.0))
    assert not ED.canto_travado(x.f, a, (-1.0, 0.0), (4.0, 0.0))  # a ponta do canto não saiu


def _trocar_eixo(s, h, guid, indexado):
    """Vizinha como vinda de outro programa: Axis em IfcIndexedPolyCurve, ou sem Axis."""
    with s.escrever() as esc, h.transacao(esc):
        f = esc.arquivo
        w = f.by_guid(guid)
        axis = next(r for r in w.Representation.Representations if r.RepresentationIdentifier == "Axis")
        if indexado:
            pts = [q.Coordinates[:2] for q in axis.Items[0].Points]
            axis.Items = [f.createIfcIndexedPolyCurve(f.createIfcCartesianPointList2D(pts), None, False)]
        else:
            w.Representation.Representations = [r for r in w.Representation.Representations if r != axis]


@pytest.mark.parametrize("esq,un,k,indexado", [("IFC4", "MILLIMETRE", 1000.0, True),
                                              *[(*e, False) for e in ESQUEMAS]])
def test_canto_com_vizinha_travada_importada(novo, esq, un, k, indexado):
    x = novo(casa(esq, un), k)
    a, tp = _parede(x, (0.0, 0.0), (4.0, 0.0))
    b, _ = _parede(x, (4.0, 0.0), (4.0, 3.0), tp=tp)
    _travar(x.s, x.h, b)
    _trocar_eixo(x.s, x.h, b, indexado)
    assert ED.canto_travado(x.f, a, (0.0, 0.0), (5.0, 0.0))
    assert not ED.canto_travado(x.f, a, (-1.0, 0.0), (4.0, 0.0))


# --- tela (cena com deslocamento diferente de zero, eventos reais na janela) ---
def _selecionar(t, g):
    enquadrar(t.lig, -5.0, 20.0)
    t.v.definir_selecao((g,))
    QApplication.processEvents()


def _refeito(t):
    assert t.w.aguardar_3d(15.0)
    esperar(t, t.lig)


def _teclar(lig, texto):
    for c in texto:
        lig.ferramenta.tecla(Qt.Key(ord(c)), c)
    lig.ferramenta.tecla(Qt.Key_Return)


def test_tela_arrastar_ponta_e_meio(cena, erros):
    t, lig = cena, cena.lig
    _selecionar(t, t.A)
    assert [tuple(round(v, 6) for v in p) for p in lig.widget.alcas()] == [
        tuple(round(v, 6) for v in local(p)) for p in ((0, 0), (4, 0), (2, 0))]
    n0 = passos(t)
    apertar(lig, *local((4.0, 0.0)))
    arrastar(lig, *local((5.0, 0.0)))
    assert lig.ferramenta.previa() and passos(t) == n0
    soltar(lig, *local((5.0, 0.0)))
    assert lig.ferramenta is None and passos(t) == n0 + 1
    p1, p2 = eixo(t, t.A)
    assert (*p1, *p2) == pytest.approx((0, 0, 5, 0), abs=0.03)
    assert p2[1] == pytest.approx(0.0, abs=1e-9)  # só estica, não gira por causa do pixel
    _refeito(t)
    _selecionar(t, t.A)
    meio = lig.widget.alcas()[2]
    apertar(lig, *meio)
    arrastar(lig, meio[0] + 0.7, meio[1] - 1.0)
    soltar(lig, meio[0] + 0.7, meio[1] - 1.0)
    q1, q2 = eixo(t, t.A)
    assert q1[0] == pytest.approx(p1[0], abs=1e-9) and q2[0] == pytest.approx(p2[0], abs=1e-9)  # só perpendicular
    assert q1[1] == pytest.approx(q2[1]) and q1[1] < -0.5


def test_tela_digitar_comprimento_esc_e_recusa(cena, erros):
    t, lig = cena, cena.lig
    _selecionar(t, t.A)
    n0 = passos(t)
    apertar(lig, *local((4.0, 0.0)))
    soltar(lig, *local((4.0, 0.0)))  # clique sem arrastar: fica armada
    assert lig.ferramenta is not None
    lig.ferramenta.tecla(Qt.Key_Escape)
    assert lig.ferramenta is None and passos(t) == n0
    apertar(lig, *local((4.0, 0.0)))
    soltar(lig, *local((4.0, 0.0)))
    _teclar(lig, "6,5")
    assert passos(t) == n0 + 1
    assert (*eixo(t, t.A)[0], *eixo(t, t.A)[1]) == pytest.approx((0, 0, 6.5, 0), abs=1e-6)
    _refeito(t)
    _selecionar(t, t.A)
    apertar(lig, *local((6.5, 0.0)))
    soltar(lig, *local((6.5, 0.0)))
    t.avisos.clear()
    _teclar(lig, "0,1")  # menor que a espessura
    assert passos(t) == n0 + 1 and lig.ferramenta is None
    assert t.avisos and "espessura" in t.avisos[-1]


def test_tela_aviso_de_canto_aberto(cena, erros):
    t, lig = cena, cena.lig
    E = parede(t, (4.0, 0.0), (4.0, 3.0))
    _travar(t.w.projeto.sessao, t.w.projeto.historico, E)
    _refeito(t)
    _selecionar(t, t.A)
    apertar(lig, *local((4.0, 0.0)))
    soltar(lig, *local((4.0, 0.0)))
    t.avisos.clear()
    _teclar(lig, "5")
    assert eixo(t, t.A)[1][0] == pytest.approx(5.0, abs=1e-6)
    assert t.avisos and "travada" in t.avisos[-1]


def test_tela_sem_alca_em_parede_travada_porta_que_nao_cabe_e_foco(cena, erros):
    t, lig = cena, cena.lig
    _selecionar(t, t.D)  # a janela da cena tem abertura que o editor não reconhece
    assert lig.widget.alcas() == []
    n0 = passos(t)
    apertar(lig, *local((2.0, 5.0)))
    arrastar(lig, *local((2.0, 6.5)))
    soltar(lig, *local((2.0, 6.5)))
    with t.w.projeto.sessao.ler() as a:
        assert passos(t) == n0 + 1 and _eixo(a, t.D)[1] > 6.0  # o mover antigo segue valendo
    _refeito(t)
    _porta(SimpleNamespace(s=t.w.projeto.sessao, h=t.w.projeto.historico), t.A, 2.5)
    _selecionar(t, t.A)
    lig.widget.invalidar_cotas()
    n0 = passos(t)
    apertar(lig, *local((4.0, 0.0)))
    soltar(lig, *local((4.0, 0.0)))
    t.avisos.clear()
    _teclar(lig, "2")
    assert passos(t) == n0 and t.avisos and "cabe" in t.avisos[-1]
    apertar(lig, *local((4.0, 0.0)))
    assert lig.ferramenta is not None
    QApplication.sendEvent(lig.widget, QFocusEvent(QEvent.Type.FocusOut))
    assert lig.ferramenta is None and passos(t) == n0
