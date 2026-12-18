# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4 C1b: Configuracoes no padrao v4 (cabecalho, lateral com busca, selecionado azul, segmentado)."""
import pytest
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QLineEdit, QListWidget, QPushButton

from openbim_app.dialogo_preferencias import JanelaConfiguracoes
from openbim_app.preferencias import Preferencias
from openbim_app.tema import TOKENS


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _j(qapp):
    j = JanelaConfiguracoes(Preferencias())
    j.show()
    return j


def test_cabecalho(qapp):
    j = _j(qapp)
    textos = [q.text() for q in j.findChildren(QLabel)]
    assert "Configurações do OpenBIM Studio" in textos and "Vale na hora · Esc" in textos
    assert "JetBrains Mono" in j.styleSheet()


def test_lateral_busca_e_selecionado_azul(qapp):
    j = _j(qapp)
    assert j.findChild(QLineEdit).placeholderText() == "Buscar ajuste..."
    assert j._categorias.item(0).icon().isNull() is False
    assert f"QListWidget::item:selected {{ background: {TOKENS['accent-solid']}" in j.styleSheet()
    j._busca.setText("unidade")
    assert j._categorias.item(0).isHidden() and not j._categorias.item(2).isHidden()
    assert j._categorias.currentRow() == 2 and j._titulo_secao.text() == "Unidades"
    j._busca.setText("")
    assert not any(j._categorias.item(i).isHidden() for i in range(3))


def test_segmentado_modo_mouse(qapp):
    j = _j(qapp)
    assert j._a.isChecked() and j._a.parentWidget().objectName() == "segmentado"
    vistos = []
    j.modo_mouse_escolhido.connect(vistos.append)
    j._b.click()
    assert vistos == ["B"] and not j._a.isChecked()
    assert isinstance(j._b, QPushButton) and isinstance(j.findChild(QListWidget), QListWidget)
    assert isinstance(j._a.parentWidget(), QFrame)
