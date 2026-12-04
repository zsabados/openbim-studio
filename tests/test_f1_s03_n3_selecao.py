# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes da selecao bidirecional entre painel 'Modelo' e viewport 3D (F1-S03-N3)."""
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QItemSelectionModel, QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import PainelModelo
from openbim_app.main_window import MainWindow
from openbim_app.viewport.painel_3d import PainelViewport3D


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class _Duble3D(QObject):
    selecao_mudou = Signal(tuple)
    aviso_estado = Signal(str, int)

    def __init__(self, com_desenho: set[str]):
        super().__init__()
        self.com_desenho = set(com_desenho)
        self.selecionados: tuple[str, ...] = ()
        self.enquadrou = 0

    def definir_selecao(self, guids) -> None:
        if not guids:
            self._set(())
            return
        validos = tuple(dict.fromkeys(g for g in guids if g in self.com_desenho))
        if not validos:
            self.aviso_estado.emit("Sem desenho no 3D", 4000)
            return
        self._set(validos)

    def _set(self, novos: tuple[str, ...]) -> None:
        if novos != self.selecionados:
            self.selecionados = novos
            self.selecao_mudou.emit(novos)

    def limpar_selecao(self) -> None:
        self._set(())

    def enquadrar_selecao(self) -> bool:
        self.enquadrou += 1
        return bool(self.selecionados)


def _arvore() -> No:
    p1 = No("elemento", "Parede 1", "g1", "IfcWall", 1)
    p2 = No("elemento", "Parede 2", "g2", "IfcWall", 1)
    a1 = No("elemento", "Cota 1", "g_sem_3d", "IfcAnnotation", 1)
    cats = (
        No("categoria", "IfcAnnotation", None, "IfcAnnotation", 1, (a1,)),
        No("categoria", "IfcWall", None, "IfcWall", 2, (p1, p2)),
    )
    pav = No("pavimento", "Térreo", "gp", None, 2, cats)
    return No("projeto", "Casa", "gpr", None, 3, (pav,))


def _indices_arvore(painel: PainelModelo):
    m = painel.modelo_arvore()
    idx_proj = m.index(0, 0)
    idx_pav = m.index(0, 0, idx_proj)
    idx_cat_ano = m.index(0, 0, idx_pav)
    idx_cat_wall = m.index(1, 0, idx_pav)
    idx_ano = m.index(0, 0, idx_cat_ano)
    idx_p1 = m.index(0, 0, idx_cat_wall)
    idx_p2 = m.index(1, 0, idx_cat_wall)
    return idx_pav, idx_cat_wall, idx_ano, idx_p1, idx_p2


def test_arvore_para_3d_clique_ctrl_pavimento_e_foco(qapp):
    p = PainelModelo()
    d = _Duble3D({"g1", "g2"})
    p.selecao_pedida.connect(d.definir_selecao)
    p.foco_pedido.connect(d.enquadrar_selecao)
    d.selecao_mudou.connect(p.marcar_guids)

    p.definir_arvore(_arvore())
    idx_pav, _, _, idx_p1, idx_p2 = _indices_arvore(p)
    sm = p.arvore_view.selectionModel()

    sm.select(idx_p1, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
    assert d.selecionados == ("g1",)

    sm.select(idx_p2, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
    assert d.selecionados == ("g1", "g2")

    sm.select(idx_p1, QItemSelectionModel.SelectionFlag.Deselect | QItemSelectionModel.SelectionFlag.Rows)
    assert d.selecionados == ("g2",)

    sm.select(idx_pav, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
    assert d.selecionados == ("g1", "g2")

    p.arvore_view.setCurrentIndex(idx_p1)
    QTest.keyClick(p.arvore_view, Qt.Key.Key_Return)
    assert d.enquadrou == 1

    p.arvore_view.activated.emit(idx_pav)
    assert d.enquadrou == 2


def test_3d_para_arvore_sem_laco_e_limpar(qapp):
    p = PainelModelo()
    d = _Duble3D({"g1", "g2"})
    emissoes_arvore = []
    p.selecao_pedida.connect(emissoes_arvore.append)
    p.selecao_pedida.connect(d.definir_selecao)
    d.selecao_mudou.connect(p.marcar_guids)

    p.definir_arvore(_arvore())
    _, idx_cat_wall, _, idx_p1, idx_p2 = _indices_arvore(p)
    assert not p.arvore_view.isExpanded(idx_cat_wall)

    d._set(("g1", "g2"))
    assert emissoes_arvore == []
    assert p.arvore_view.isExpanded(idx_cat_wall)
    selecionados = set(p.arvore_view.selectionModel().selectedRows())
    assert selecionados == {idx_p1, idx_p2}

    d.limpar_selecao()
    assert emissoes_arvore == []
    assert p.arvore_view.selectionModel().selectedRows() == []

    p.limpar()
    assert p.esta_vazio()
    assert emissoes_arvore == []


def test_guid_sem_desenho_e_painel_3d_real_offscreen(qapp):
    v = PainelViewport3D()
    try:
        v._caixas["g1"] = (np.array([0.0, 0.0, 0.0]), np.array([1.0, 1.0, 1.0]))
        avisos = []
        v.aviso_estado.connect(lambda msg, ms: avisos.append(msg))

        v.definir_selecao(("g1", "g_sem_3d"))
        assert v.guids_selecionados() == ("g1",)
        assert avisos == []

        v.definir_selecao(("g_sem_3d",))
        assert v.guids_selecionados() == ("g1",)
        assert avisos == ["Sem desenho no 3D"]

        v.definir_selecao(())
        assert v.guids_selecionados() == ()
    finally:
        v.fechar()


def test_main_window_ligacao_bidirecional_e_vazio(qapp):
    w = MainWindow()
    w.show_error_dialogs = False
    try:
        assert w.painel_modelo.esta_vazio()
        assert w.viewport_3d.guids_selecionados() == ()

        w.viewport_3d._caixas["g1"] = (np.array([0.0, 0.0, 0.0]), np.array([1.0, 1.0, 1.0]))
        w.painel_modelo.definir_arvore(_arvore())

        emissoes = []
        w.painel_modelo.selecao_pedida.connect(emissoes.append)
        w.viewport_3d._definir_sel(("g1",))
        _, _, _, idx_p1, _ = _indices_arvore(w.painel_modelo)
        assert w.painel_modelo.arvore_view.selectionModel().selectedRows() == [idx_p1]
        assert emissoes == []

        w.viewport_3d.limpar_selecao()
        assert w.painel_modelo.arvore_view.selectionModel().selectedRows() == []
        assert emissoes == []
    finally:
        w.close()


def test_selecao_permanece_apos_filtro_e_busca(qapp):
    p = PainelModelo()
    d = _Duble3D({"g1", "g2"})
    p.selecao_pedida.connect(d.definir_selecao)
    d.selecao_mudou.connect(p.marcar_guids)
    p.definir_arvore(_arvore())

    d.definir_selecao(("g1",))
    p.campo_busca.setText("parede")  # busca nao esconde o selecionado
    assert d.selecionados == ("g1",)
    sel = p.arvore_view.selectionModel().selectedRows()
    assert [i.data() for i in sel] == ["Parede 1 (Térreo > Paredes)"]

    p.campo_busca.setText("")
    p._definir_todas(False)  # filtro esconde tudo: 3D nao muda
    assert d.selecionados == ("g1",)
    p._definir_todas(True)
    sel = p.arvore_view.selectionModel().selectedRows()
    assert [i.data() for i in sel] == ["Parede 1"]
    assert d.selecionados == ("g1",)
