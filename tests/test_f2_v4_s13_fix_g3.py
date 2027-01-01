# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-S13 correção: fechar cancelado mantém o visual v4 e o triângulo abre o menu."""
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabBar, QToolButton

from openbim_app import tema
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.localidade import criar_aplicacao
from test_f1_s08_c6a2_oraculo_a import _janela_isolada


def test_fechar_cancelado_mantem_filtros_v4(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show()
        QApplication.processEvents()
        w.tabifyDockWidget(w.painel_modelo, w.painel_propriedades)
        QApplication.processEvents()
        barra = next(b for b in w.findChildren(QTabBar) if b.parent() is w)
        with monkeypatch.context() as m:
            m.setattr(w, "_gravar_campo_pendente", lambda: False)  # closeEvent recusa, como em "Cancelar"
            assert not w.close()
        barra.setTabToolTip(0, "")
        QApplication.sendEvent(barra, QEvent(QEvent.Type.LayoutRequest))
        assert barra.tabToolTip(0)
        btn = w.barra_superior.btn_maximizar
        btn.setToolTip("")
        QApplication.sendEvent(w, QEvent(QEvent.Type.WindowStateChange))
        assert btn.toolTip()


def test_triangulo_da_estrutura_abre_o_menu_com_clique_esquerdo():
    QApplication.instance() or QApplication([])
    for largura in (44, 76, 148):
        c = ColunaFerramentas()
        c.definir_largura(largura)
        c.show()
        QTest.qWait(30)
        btn = c.widgetForAction(c._acoes["estrutura"])
        menu = c._acoes["estrutura"].menu()
        abriu = []
        menu.aboutToShow.connect(lambda: (abriu.append(1), QTimer.singleShot(0, menu.close)))
        QTest.mouseClick(btn, Qt.MouseButton.LeftButton, pos=QPoint(btn.width() - 3, btn.height() - 3))
        assert abriu, largura
        c.close()


def test_menus_cabem_na_barra_superior(tmp_path, monkeypatch):
    tema.aplicar_tema(criar_aplicacao([]))  # como main.py: a fonte do tema muda a largura dos menus
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.resize(1280, 700)
        w.show()
        QApplication.processEvents()
        extra = w.menuBar().findChild(QToolButton, "qt_menubar_ext_button")
        assert extra is None or not extra.isVisible()  # ">>" = os menus sumiram da barra
