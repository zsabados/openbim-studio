# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes de arrastar para pastas, tirar da pasta e reordenar pastas (F1-S03-N5b)."""
from __future__ import annotations

import json

import pytest
from PySide6.QtCore import QItemSelectionModel, QPoint, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_modelo import No, guids_do_no
from openbim_app.arvore_painel import PainelModelo
from openbim_app.pastas_painel import MIME_GUIDS, MIME_PASTA

G1 = "0000000000000000000001"
G2 = "0000000000000000000002"
G3 = "0000000000000000000003"
G4 = "0000000000000000000004"
G_FORA = "0000000000000000000999"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _arvore() -> No:
    p1 = No("elemento", "Parede 1", G1, "IfcWall", 1)
    p2 = No("elemento", "Parede 2", G2, "IfcWall", 1)
    j1 = No("elemento", "Janela 1", G3, "IfcWindow", 1)
    s1 = No("elemento", "Solta 1", G4, "IfcWall", 1)
    cat_w = No("categoria", "IfcWall", None, "IfcWall", 2, (p1, p2))
    cat_j = No("categoria", "IfcWindow", None, "IfcWindow", 1, (j1,))
    cat_s = No("categoria", "IfcWall", None, "IfcWall", 1, (s1,))
    pav = No("pavimento", "Térreo", "000000000000000000000p", None, 3, (cat_w, cat_j))
    ed = No("edificio", "Prédio", "00000000000000000000ed", None, 3, (pav,))
    ter = No("terreno", "Lote", "00000000000000000000te", None, 3, (ed,))
    sem = No("sem_pavimento", "Sem pavimento", None, None, 1, (cat_s,))
    return No("projeto", "Casa", "00000000000000000000pr", None, 4, (ter, sem))


def _novo_painel() -> PainelModelo:
    painel = PainelModelo()
    painel.definir_arvore(_arvore())
    return painel


def test_flags_e_mimedata_da_arvore(qapp):
    p = _novo_painel()
    m = p.modelo_arvore()
    idx_proj = m.index(0, 0)
    idx_ter, idx_sem = m.index(0, 0, idx_proj), m.index(1, 0, idx_proj)
    idx_ed = m.index(0, 0, idx_ter)
    idx_pav = m.index(0, 0, idx_ed)
    idx_cat_w = m.index(0, 0, idx_pav)
    idx_p1 = m.index(0, 0, idx_cat_w)

    for idx in (idx_proj, idx_ter, idx_ed):
        assert not (m.flags(idx) & Qt.ItemFlag.ItemIsDragEnabled)
    for idx in (idx_pav, idx_sem, idx_cat_w, idx_p1):
        assert m.flags(idx) & Qt.ItemFlag.ItemIsDragEnabled

    assert m.mimeTypes() == [MIME_GUIDS]
    assert json.loads(bytes(m.mimeData([idx_p1]).data(MIME_GUIDS))) == [G1]
    assert json.loads(bytes(m.mimeData([idx_cat_w]).data(MIME_GUIDS))) == [G1, G2]
    assert json.loads(bytes(m.mimeData([idx_pav, idx_cat_w, idx_p1]).data(MIME_GUIDS))) == [G1, G2, G3]


def test_soltar_guids_sem_duplicar_e_em_duas_pastas(qapp):
    p = _novo_painel()
    pp = p.painel_pastas
    pid1, pid2 = p.sessao_pastas.criar("Alvenaria"), p.sessao_pastas.criar("Revisão")

    pp.soltar_guids(pid1, [G1, G2, G3])
    pp.soltar_guids(pid1, [G2, G3])
    pp.soltar_guids(pid2, [G1])

    pastas = {x.id: x for x in p.sessao_pastas.pastas()}
    assert pastas[pid1].ifc_guids == (G1, G2, G3)
    assert pastas[pid2].ifc_guids == (G1,)
    assert guids_do_no(p.modelo_arvore().index(0, 0).internalPointer()) == (G1, G2, G3, G4)


def test_drop_event_simulado_na_vista(qapp):
    p = _novo_painel()
    pp = p.painel_pastas
    p.sessao_pastas.criar("Alvo")
    p.show()
    p.resize(300, 800)
    qapp.processEvents()

    m = p.modelo_arvore()
    idx_cat_w = m.index(0, 0, m.index(0, 0, m.index(0, 0, m.index(0, 0, m.index(0, 0)))))
    mime = m.mimeData([idx_cat_w])

    pos_pasta = pp.arvore.visualRect(pp.modelo.index(0, 0)).center()
    ev = QDropEvent(QPointF(pos_pasta), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    pp.arvore.dropEvent(ev)
    assert ev.isAccepted() and p.sessao_pastas.pastas()[0].ifc_guids == (G1, G2)

    pos_vazia = QPoint(5, pp.arvore.viewport().height() - 5)
    assert not pp.arvore.indexAt(pos_vazia).isValid()
    ev_vazio = QDropEvent(QPointF(pos_vazia), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    pp.arvore.dropEvent(ev_vazio)
    assert not ev_vazio.isAccepted()
    p.close()


def test_tirar_da_pasta_menu_del_sem_modelo_e_pasta_intacta(qapp):
    p = _novo_painel()
    pp = p.painel_pastas
    pid1, pid2 = p.sessao_pastas.criar("A"), p.sessao_pastas.criar("B")
    pp.soltar_guids(pid1, [G1, G_FORA, G2])
    pp.soltar_guids(pid2, [G3])

    pp._tirar_da_pasta(pid1, [G_FORA])
    assert p.sessao_pastas.pastas()[0].ifc_guids == (G1, G2)

    p.show()
    p.activateWindow()
    pp.arvore.setFocus()
    qapp.processEvents()
    sm = pp.arvore.selectionModel()
    sel = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    sm.select(pp.modelo.index(0, 0, pp.modelo.index(0, 0)), sel)
    sm.select(pp.modelo.index(0, 0, pp.modelo.index(1, 0)), sel)
    QTest.keyClick(pp.arvore, Qt.Key.Key_Delete)

    pastas = p.sessao_pastas.pastas()
    assert pastas[0].ifc_guids == (G2,) and pastas[1].ifc_guids == ()

    sm.clearSelection()
    sm.select(pp.modelo.index(0, 0), sel)
    QTest.keyClick(pp.arvore, Qt.Key.Key_Delete)
    assert len(p.sessao_pastas.pastas()) == 2
    p.close()


def test_reordenar_pastas_e_desfazer(qapp):
    p = _novo_painel()
    pp = p.painel_pastas
    a, b, c = p.sessao_pastas.criar("A"), p.sessao_pastas.criar("B"), p.sessao_pastas.criar("C")
    pp.soltar_guids(a, [G1])

    idx_pasta_a = pp.modelo.index(0, 0)
    idx_item = pp.modelo.index(0, 0, idx_pasta_a)
    assert pp.modelo.flags(idx_pasta_a) & Qt.ItemFlag.ItemIsDragEnabled
    assert not (pp.modelo.flags(idx_item) & Qt.ItemFlag.ItemIsDragEnabled)
    assert bytes(pp.modelo.mimeData([idx_pasta_a]).data(MIME_PASTA)).decode("utf-8") == a

    pp.soltar_pasta(a, a)
    assert [x.id for x in p.sessao_pastas.pastas()] == [a, b, c]
    pp.soltar_pasta(a, c)
    assert [x.id for x in p.sessao_pastas.pastas()] == [b, c, a]
    p.sessao_pastas.desfazer()
    assert [x.id for x in p.sessao_pastas.pastas()] == [a, b, c]
