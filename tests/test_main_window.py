# SPDX-License-Identifier: AGPL-3.0-or-later
"""Teste da janela principal, sem exibir a janela."""
import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication

from openbim_app.main_window import MainWindow


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp):
    w = MainWindow()
    yield w
    w.close()


def _titles(menu):
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def test_menus(window):
    menus = {a.text().replace("&", ""): a.menu() for a in window.menuBar().actions()}
    assert set(menus) == {"Arquivo", "Editar", "Modelo", "Vista", "Ajuda"}
    assert _titles(menus["Arquivo"]) == ["Novo projeto…", "Abrir projeto…", "Abrir recentes", "Salvar", "Salvar como…", "Exportar cópia em IFC 2x3…", "Configurações…", "Sair"]
    assert _titles(menus["Ajuda"]) == ["Sobre", "Abrir pasta de registros"]  # RG-11: item novo


def test_central_viewport_and_status(window):
    from openbim_app.viewport.painel_3d import PainelViewport3D
    central = window.centralWidget()
    assert isinstance(window.viewport_3d, PainelViewport3D)
    assert central is not window.viewport_3d and central.isAncestorOf(window.viewport_3d)
    assert window.abas is central and window.abas.aba_3d_ativa()
    assert window.statusBar() is not None


def _mime(path):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    return mime


def test_drop_ifc_shows_name(window):
    mime = _mime("/tmp/Casa.ifc")
    enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.dragEnterEvent(enter)
    assert enter.isAccepted()
    drop = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.dropEvent(drop)
    assert "Casa.ifc" in window.statusBar().currentMessage()


def test_drop_non_ifc_rejected(window):
    mime = _mime("/tmp/foto.png")
    enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    enter.setAccepted(True)
    window.dragEnterEvent(enter)
    assert not enter.isAccepted()


def test_selftest_mode(qapp, capsys, monkeypatch):
    from openbim_app.main import main

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "")
    monkeypatch.delenv("OBIM_VISIB_NATIVO")
    assert main(["openbim", "--selftest"]) == 0
    assert "OK" in capsys.readouterr().out
