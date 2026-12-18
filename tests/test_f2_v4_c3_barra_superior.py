# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C3: barra superior de 36 px (monograma, ponto de mudança, Ctrl+K)."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.main_window import MainWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def janela(app):
    j = MainWindow()
    j.show_error_dialogs = False
    yield j
    j.close()


def test_altura_36(janela):
    assert janela.menuBar().height() == 36 or janela.menuBar().maximumHeight() == 36


def test_monograma_menu_com_acoes_existentes(janela):
    ac = janela.barra_superior.menu_programa.actions()
    assert janela.action_new in ac and janela.action_open in ac
    assert janela.action_preferences in ac and janela.action_quit in ac
    assert janela.menu_recentes.menuAction() in ac
    assert janela.action_preferences.text() == "Configurações…"


def test_ponto_segue_modificado(janela):
    b = janela.barra_superior
    assert b.ponto.isHidden()
    janela._caminho_ifc = "/tmp/Casa.ifc"
    janela._titulo_modificado = True
    b.atualizar()
    assert not b.ponto.isHidden() and b.nome.text() == "Casa"
    janela._titulo_modificado = False
    b.atualizar()
    assert b.ponto.isHidden()


def test_ctrl_k_abre_busca_e_so_fecha_com_esc(janela):
    b = janela.barra_superior
    b.abrir_busca()
    d = b.dialogo
    assert d.isVisible() and d.campo.placeholderText() == "Buscar comando (em breve)"
    QTest.keyClick(d, Qt.Key.Key_Return)
    assert d.isVisible()
    QTest.keyClick(d, Qt.Key.Key_Escape)
    assert not d.isVisible()
