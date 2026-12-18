# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4 C1 ajuste: clicar no meio da linha de Camadas nao deixa a linha azul/selecionada e o texto fica legivel."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_ui import PopoverCamadas

ELEM = {"w1": ("P1", "IfcWall"), "s1": ("L1", "IfcSlab")}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _azul(c):
    return c.blue() > c.red() + 40 and c.blue() > c.green() + 20


@pytest.mark.parametrize("cliques", [1, 2], ids=["oculta", "volta"])
def test_clique_no_meio_nao_pinta_azul(qapp, cliques):
    p = PopoverCamadas(Visibilidade({g: c for g, (_, c) in ELEM.items()}, com_desenho=ELEM), ELEM)
    p.resize(300, 380)
    p.show()
    qapp.processEvents()
    item = p.lista.item(1)
    r = p.lista.visualItemRect(item)
    for _ in range(cliques):
        QTest.mouseClick(p.lista.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(60, r.center().y()))
        QApplication.processEvents()
    assert not item.isSelected() and not p.lista.selectedItems()
    img = p.lista.viewport().grab().toImage()
    for x in range(0, img.width(), 6):
        assert not _azul(img.pixelColor(x, r.center().y())), x
    p.close()
