# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C2: icones SVG do v4 e coluna de ferramentas."""
import pytest
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from openbim_app import icones
from openbim_app.coluna_ferramentas import ColunaFerramentas


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_75_codigos_carregam(app):
    cods = icones.codigos()
    assert len(cods) == 76
    for c in cods:
        assert not icones.pixmap(c, 24).isNull()
        assert icones.pixmap(c, 24).toImage().hasAlphaChannel()
        assert any(icones.pixmap(c, 24).toImage().pixelColor(x, y).alpha() for x in range(24) for y in range(24)), c


def test_tres_estados_diferem(app):
    a, b, c = (icones.pixmap("sel", 24, e).toImage() for e in ("repouso", "ativo", "desativado"))
    assert a != b and a != c and b != c


def test_coluna_usa_sel_wa_me(app):
    col = ColunaFerramentas()
    esperado = {"selecionar": "sel", "parede": "wa", "medir": "me"}
    for nome, codigo in esperado.items():
        ic = col._acoes[nome].icon()
        assert isinstance(ic, QIcon) and not ic.isNull()
        for modo, estado, nome_estado in ((QIcon.Normal, QIcon.Off, "repouso"), (QIcon.Normal, QIcon.On, "ativo"),
                                          (QIcon.Disabled, QIcon.Off, "desativado")):
            assert ic.pixmap(16, 16, modo, estado).toImage() == icones.pixmap(codigo, 16, nome_estado).toImage()
