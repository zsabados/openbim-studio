# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes da tela das pastas do usuário no painel 'Modelo' (F1-S03-N5a2)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QItemSelectionModel, QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import PainelModelo

G1 = "0000000000000000000001"
G2 = "0000000000000000000002"
G_FORA = "0000000000000000000999"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _arvore() -> No:
    p1 = No("elemento", "Parede 1", G1, "IfcWall", 1)
    p2 = No("elemento", "Parede 2", G2, "IfcWall", 1)
    cat = No("categoria", "IfcWall", None, "IfcWall", 2, (p1, p2))
    pav = No("pavimento", "Térreo", "000000000000000000000p", None, 2, (cat,))
    return No("projeto", "Casa", "00000000000000000000pr", None, 2, (pav,))


def _novo_painel() -> PainelModelo:
    painel = PainelModelo()
    painel.definir_arvore(_arvore())
    return painel


def test_criar_e_nome_repetido_com_acento_e_capitalizacao(qapp):
    p = _novo_painel()
    pp = p.painel_pastas
    avisos: list[str] = []
    respostas = iter(["Áreas", "areas"])
    pp._pedir_nome = lambda *_a: next(respostas)
    pp._avisar = avisos.append

    pp.btn_nova_pasta.click()
    assert pp.modelo.rowCount() == 1 and pp.modelo.item(0).text() == "Áreas (0)"
    assert avisos == []

    pp.btn_nova_pasta.click()
    assert pp.modelo.rowCount() == 1 and len(avisos) == 1 and "Já existe" in avisos[0]


def test_renomear_e_apagar_vazia_e_com_itens(qapp):
    p = _novo_painel()
    pp = p.painel_pastas
    pid = p.sessao_pastas.criar("Alvenaria")
    pp._pedir_nome = lambda *_a: "Paredes"
    pp._renomear_pasta(p.sessao_pastas.pastas()[0])
    assert pp.modelo.item(0).text() == "Paredes (0)"

    # Pasta vazia apaga sem confirmação
    confirmacoes: list[str] = []
    pp._confirmar = lambda txt: (confirmacoes.append(txt), True)[1]
    pp._apagar_pasta(p.sessao_pastas.pastas()[0])
    assert pp.modelo.rowCount() == 0
    assert confirmacoes == []

    # Pasta com itens pede confirmação: não mantém, sim apaga
    pid2 = p.sessao_pastas.criar("Cheia")
    p.sessao_pastas.adicionar_itens(pid2, [G1])
    pp._confirmar = lambda txt: (confirmacoes.append(txt), False)[1]
    pp._apagar_pasta(p.sessao_pastas.pastas()[0])
    assert pp.modelo.rowCount() == 1
    assert "Cheia" in confirmacoes[0] and "1 itens" in confirmacoes[0]

    pp._confirmar = lambda _txt: True
    pp._apagar_pasta(p.sessao_pastas.pastas()[0])
    assert pp.modelo.rowCount() == 0


def test_itens_com_e_sem_modelo_e_selecao_por_clique(qapp):
    p = _novo_painel()
    pp = p.painel_pastas
    emissoes: list[tuple] = []
    p.selecao_pedida.connect(emissoes.append)

    pid = p.sessao_pastas.criar("Seleção")
    p.sessao_pastas.adicionar_itens(pid, [G1, G_FORA, G2])

    item_pasta = pp.modelo.item(0)
    assert item_pasta.text() == "Seleção (3)"
    assert item_pasta.child(0).text() == "Parede 1"
    assert item_pasta.child(1).text() == f"{G_FORA} (sem modelo)"
    assert item_pasta.child(1).foreground().color() == QColor(Qt.GlobalColor.gray)
    assert item_pasta.child(2).text() == "Parede 2"

    sm = pp.arvore.selectionModel()
    idx_pasta = pp.modelo.index(0, 0)
    flag = QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
    sm.select(pp.modelo.index(0, 0, idx_pasta), flag)
    sm.select(pp.modelo.index(1, 0, idx_pasta), flag)
    sm.select(idx_pasta, flag)
    assert emissoes == [(G1,), (), (G1, G2)]

    # Clique em área vazia não emite nada
    p.show()
    p.resize(300, 800)
    qapp.processEvents()
    pos_vazia = QPoint(5, pp.arvore.viewport().height() - 5)
    assert not pp.arvore.indexAt(pos_vazia).isValid()
    QTest.mouseClick(pp.arvore.viewport(), Qt.MouseButton.LeftButton, pos=pos_vazia)
    assert len(emissoes) == 3
    p.close()


def test_desfazer_refazer_ctrl_z_ctrl_y(qapp):
    p = _novo_painel()
    pp = p.painel_pastas
    p.show()
    p.activateWindow()
    pp.arvore.setFocus()
    qapp.processEvents()

    pp._pedir_nome = lambda *_a: "Temp"
    pp.btn_nova_pasta.click()
    assert pp.modelo.rowCount() == 1

    pp._pedir_nome = lambda *_a: "Renomeada"
    pp._renomear_pasta(p.sessao_pastas.pastas()[0])
    assert pp.modelo.item(0).text() == "Renomeada (0)"

    pp._apagar_pasta(p.sessao_pastas.pastas()[0])
    assert pp.modelo.rowCount() == 0

    QTest.keyClick(pp.arvore, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert pp.modelo.rowCount() == 1 and pp.modelo.item(0).text() == "Renomeada (0)"
    QTest.keyClick(pp.arvore, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert pp.modelo.item(0).text() == "Temp (0)"
    QTest.keyClick(pp.arvore, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert pp.modelo.rowCount() == 0

    QTest.keyClick(pp.arvore, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert pp.modelo.item(0).text() == "Temp (0)"
    QTest.keyClick(pp.arvore, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert pp.modelo.item(0).text() == "Renomeada (0)"
    QTest.keyClick(pp.arvore, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert pp.modelo.rowCount() == 0
    p.close()


def test_abrir_outro_modelo_zera_e_limpar_esconde(qapp):
    p = PainelModelo()
    assert p.painel_pastas.isHidden()

    p.definir_arvore(_arvore())
    assert not p.painel_pastas.isHidden()
    p.sessao_pastas.criar("Pasta A")
    assert p.painel_pastas.modelo.rowCount() == 1

    p.definir_arvore(_arvore())
    assert not p.painel_pastas.isHidden() and p.painel_pastas.modelo.rowCount() == 0

    p.sessao_pastas.criar("Pasta B")
    p.limpar()
    assert p.painel_pastas.isHidden() and p.painel_pastas.modelo.rowCount() == 0
