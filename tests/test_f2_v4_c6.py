# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C6: caixa de ferramentas em grupos (divisorias, titulos so no 148, indisponivel sem sumir)."""
import pytest
from PySide6.QtCore import QAbstractAnimation
from PySide6.QtWidgets import QApplication, QLabel

from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.tema import TOKENS


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _col(app, largura):
    c = ColunaFerramentas()
    c.definir_largura(largura)
    c.show()
    c.resize(c.width(), c.sizeHint().height())  # sem pai a janela nasce com 2/3 da tela e o ultimo grupo vai para o menu
    app.processEvents()
    return c


def test_divisorias_entre_grupos_com_cor_do_token(app):
    c = _col(app, 148)
    assert len(c._divisorias) == 3 and all(a.isVisible() for a in c._divisorias)
    assert TOKENS["border-divider"] == "#EFEFEF" and "#EFEFEF" in c.styleSheet() and "::separator" in c.styleSheet()
    c76 = _col(app, 76)
    assert len(c76._divisorias) == 3 and all(a.isVisible() for a in c76._divisorias)
    assert c76.widgetForAction(c76._acoes["selecionar"]).y() < c76.widgetForAction(c76._acoes["medir"]).y()
    assert c76.widgetForAction(c76._acoes["medir"]).y() == c76.widgetForAction(c76._acoes["mover"]).y()
    assert c76.widgetForAction(c76._acoes["estrutura"]).y() < c76.widgetForAction(c76._acoes["linha"]).y()


def test_titulo_de_grupo_so_no_148(app):
    for largura, visivel in ((44, False), (76, False), (148, True)):
        c = _col(app, largura)
        titulos = [c.widgetForAction(a) for a in c._titulos]
        assert [t.text() for t in titulos] == ["Seleção", "Modificar", "Modelar", "Desenho 2D"]
        assert all(isinstance(t, QLabel) and t.isVisible() == visivel for t in titulos), largura


def test_tres_larguras(app):
    for largura in (44, 76, 148):
        c = _col(app, largura)
        assert c.width() == largura == c.largura_formato()


def test_indisponivel_fica_visivel_em_c2c2(app):
    c = _col(app, 148)
    c.definir_medir_disponivel(False)
    app.processEvents()
    b = c.widgetForAction(c._acoes["medir"])
    assert b.isVisible() and not b.isEnabled() and not c._acoes["medir"].isEnabled()
    assert TOKENS["text-disabled"] == "#C2C2C2" and f"QToolButton:disabled {{ color: #C2C2C2" in c.styleSheet()


def test_troca_de_formato_sem_animacao(app):
    c = _col(app, 148)
    c.definir_largura(44)  # imediato: a largura ja vale na mesma chamada
    assert c.width() == 44 and not c.findChildren(QAbstractAnimation)
