# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes F2-V4-S13-09: Menu Inicial v4 sem projeto aberto."""
from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

import test_f1_s08_c6a2_oraculo_a as oraculo_a
from openbim_app import novo_projeto as NP
from openbim_app.main_window import MainWindow
from openbim_app.preferencias import Preferencias, carregar_preferencias, salvar_preferencias
from openbim_app.tela_inicial import TelaInicialV4
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar


@contextmanager
def _janela_inicio(tmp_path, monkeypatch):
    monkeypatch.setattr(oraculo_a, "MainWindow", lambda *a, **kw: MainWindow(*a, mostrar_inicio=True, **kw))
    with _janela_isolada(tmp_path, monkeypatch) as par:
        yield par


def _mime_ifc(caminho) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(caminho))])
    return mime


def test_menu_inicial_visivel_sem_projeto_e_preserva_abas(tmp_path, monkeypatch):
    with _janela_inicio(tmp_path, monkeypatch) as (w, _):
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
    with _janela_inicio(tmp_path, monkeypatch) as (w, _):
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

    with _janela_inicio(tmp_path, monkeypatch) as (w, _):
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
    with _janela_inicio(tmp_path, monkeypatch) as (w, _):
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


def test_menu_inicial_oculta_superficies_e_flutuantes_3d_no_obimcore(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import shiboken6
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QWindow
    from openbim_app.viewport import painel_3d

    janelas = []

    class _Cena:
        def __init__(self, gl):
            self.w = QWidget()
            self._host = QWindow()
            self._host.resize(200, 200)
            self._host.show()
            j = QWindow(self._host)
            j.resize(200, 200)
            j.show()
            janelas.append(j)

        def viewport_ptr(self):
            return shiboken6.getCppPointer(self.w)[0]

        def __getattr__(self, nome):
            if nome not in ("iniciar", "parar", "limpar", "enquadrar", "parar_animacao", "definir_estilo_destaque", "definir_tampa_corte"):
                raise AttributeError(nome)
            return lambda *a, **k: None

    monkeypatch.setattr(painel_3d, "_nome_plataforma", lambda: "xcb")
    monkeypatch.setattr(painel_3d, "_carregar_obimcore", lambda: SimpleNamespace(Cena=_Cena, agora=lambda: 0.0))

    with _janela_inicio(tmp_path, monkeypatch) as (w, _):
        w.resize(1120, 680)
        w.show()
        QApplication.processEvents()

        v = w.viewport_3d
        assert v.motor_ativo() == "obimcore"
        assert len(v._superficies) == 2
        assert v._oculto_por_sobreposicao is True
        assert all(not s.isVisible() for s in v._superficies)
        assert not v.cubo_vistas.isVisible()
        assert not v.botao_corte.isVisible()
        assert w.abas.isVisible()
        assert w.viewport_3d.isVisible()

        QApplication.sendEvent(v._superficies[0], QEvent(QEvent.FocusOut))
        v.navegacao.dica_mudou.emit("Pronto")
        assert "Escolha um projeto recente" in w.statusBar().currentMessage()

        w.projeto = object()
        w._sincronizar_tela_inicial()
        QApplication.processEvents()

        assert not w.tela_inicial.isVisible()
        assert v._oculto_por_sobreposicao is False
        assert all(s.isVisible() for s in v._superficies)
        assert v.cubo_vistas.isVisible()
        assert v.botao_corte.isVisible()

        w.projeto = None
        w._sincronizar_tela_inicial()
        QApplication.processEvents()

        assert w.tela_inicial.isVisible()
        assert v._oculto_por_sobreposicao is True
        assert all(not s.isVisible() for s in v._superficies)
        assert not v.cubo_vistas.isVisible()
        assert not v.botao_corte.isVisible()

    for j in janelas:
        if shiboken6.isValid(j) and j.parent() is not None:
            j.parent().destroy()


def test_menu_inicial_scroll_v4_e_folga_sem_cortar_tirar(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    existentes = [NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / f"Proj{i}.ifc", "pt_BR") for i in range(4)]
    ausentes = [obra / "Falta1.ifc", obra / "Falta2.ifc"]
    with _janela_inicio(tmp_path, monkeypatch) as (w, _):
        salvar_preferencias(Preferencias(modo_mouse="A", recentes=[str(c) for c in existentes[:4]]))
        w.tela_inicial.atualizar()
        w.resize(1120, 680)
        w.show()
        QApplication.processEvents()
        sc = w.tela_inicial._scroll
        assert sc.verticalScrollBar().maximum() == 0
        assert "width: 6px" in sc.styleSheet() and "#D4D4D4" in sc.styleSheet() and "height: 0px" in sc.styleSheet()

        salvar_preferencias(Preferencias(modo_mouse="A", recentes=[str(existentes[0]), str(ausentes[0]), str(ausentes[1]), *(str(c) for c in existentes[1:])]))
        w.tela_inicial.atualizar()
        QApplication.processEvents()
        QApplication.processEvents()
        assert sc.verticalScrollBar().maximum() > 0
        assert w.tela_inicial._lista_lay.contentsMargins().right() >= 10
        sb_x = sc.verticalScrollBar().mapTo(sc, sc.verticalScrollBar().rect().topLeft()).x()
        for btn in w.tela_inicial.findChildren(QPushButton, "btn_tirar_recente"):
            b_dir = btn.mapTo(sc, btn.rect().topRight()).x()
            assert b_dir < sb_x
