# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes F2-V4-S13-09: Menu Inicial v4 sem projeto aberto."""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from openbim_app import novo_projeto as NP
from openbim_app.main_window import MainWindow
from openbim_app.preferencias import Preferencias, carregar_preferencias, salvar_preferencias
from openbim_app.tela_inicial import TelaInicialV4
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar


def _mime_ifc(caminho) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(caminho))])
    return mime


def test_menu_inicial_visivel_sem_projeto_e_preserva_abas(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.resize(1120, 680)
        w.show()
        QApplication.processEvents()

        assert isinstance(w.tela_inicial, TelaInicialV4)
        assert w.tela_inicial.isVisible()
        assert w.centralWidget() is w.abas
        assert w.abas.isVisible()
        assert w.barra_superior.nome.text() == "nenhum projeto aberto"
        assert not w.menu_modelo.menuAction().isEnabled()
        assert "Escolha um projeto recente" in w.statusBar().currentMessage()
        assert w.tela_inicial.y() == w.menuBar().height()
        assert w.tela_inicial.height() == w.height() - w.menuBar().height() - w.statusBar().height()


def test_menu_inicial_oculta_ao_abrir_e_reaparece_ao_fechar(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.resize(1120, 680)
        w.show()
        QApplication.processEvents()
        assert w.tela_inicial.isVisible()

        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), 10.0)
        QApplication.processEvents()

        assert not w.tela_inicial.isVisible()
        assert w.centralWidget() is w.abas
        assert w.abas.isVisible()
        assert w.menu_modelo.menuAction().isEnabled()
        assert w.barra_superior.nome.text() == "Casa"

        w._fechar_projeto_atual()
        QApplication.processEvents()
        assert w.projeto is None
        assert w.tela_inicial.isVisible()
        assert not w.menu_modelo.menuAction().isEnabled()


def test_menu_inicial_item_existente_ausente_e_tirar(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    ausente = obra / "Galpao Norte.ifc"

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        salvar_preferencias(Preferencias(modo_mouse="A", recentes=[str(casa), str(ausente)]))
        w.tela_inicial.atualizar()
        w.resize(1120, 680)
        w.show()
        QApplication.processEvents()

        itens_ok = w.tela_inicial.findChildren(QPushButton, "item_recente_existente")
        itens_aus = w.tela_inicial.findChildren(QWidget, "item_recente_ausente")
        assert len(itens_ok) == 1 and itens_ok[0].property("caminho") == str(casa)
        assert len(itens_aus) == 1 and itens_aus[0].property("caminho") == str(ausente)
        badges = itens_aus[0].findChildren(QLabel, "badge_ausente")
        assert badges and badges[0].text() == "ausente"

        btn_tirar = itens_aus[0].findChild(QPushButton, "btn_tirar_recente")
        assert btn_tirar is not None
        btn_tirar.click()
        QApplication.processEvents()

        assert w.tela_inicial.findChildren(QWidget, "item_recente_ausente") == []
        assert carregar_preferencias().recentes == [str(casa)]

        itens_ok = w.tela_inicial.findChildren(QPushButton, "item_recente_existente")
        assert len(itens_ok) == 1
        chamadas = []
        monkeypatch.setattr(w, "abrir_projeto_ui", lambda c, **kw: chamadas.append(str(c)))
        itens_ok[0].click()
        assert chamadas == [str(casa)]


def test_menu_inicial_drag_and_drop_ifc(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.resize(1120, 680)
        w.show()
        QApplication.processEvents()

        mime = _mime_ifc(tmp_path / "Modelo.ifc")
        enter = QDragEnterEvent(QPoint(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        w.tela_inicial.dragEnterEvent(enter)
        assert enter.isAccepted()
        assert w.tela_inicial._arrastando is True

        leave = QDragLeaveEvent()
        w.tela_inicial.dragLeaveEvent(leave)
        assert w.tela_inicial._arrastando is False

        chamadas = []
        monkeypatch.setattr(w, "abrir_projeto_ui", lambda c, **kw: chamadas.append(str(c)))
        drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        w.tela_inicial.dropEvent(drop)
        assert drop.isAccepted()
        assert chamadas == [str(tmp_path / "Modelo.ifc")]
