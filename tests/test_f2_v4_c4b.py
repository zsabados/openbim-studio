# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C4b: painel direito (Ajustes e Navegador do projeto) no padrão do design v4."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLabel

from openbim_app.arvore_painel import PainelModelo
from openbim_app.painel_parede import PainelParede
from openbim_app.propriedades_painel import PainelPropriedades
from openbim_app.tema import TOKENS


def _qapp():
    return QApplication.instance() or QApplication([])


def test_titulos_visiveis_dos_paineis():
    _qapp()
    p, m = PainelPropriedades(), PainelModelo()
    assert p.titleBarWidget().text() == "Ajustes" and p.titleBarWidget().height() == 36
    assert m.titleBarWidget().text() == "Navegador do projeto"
    assert p.objectName() == "PainelPropriedades" and m.objectName() == "PainelModelo"


def test_rotulo_em_coluna_fixa_de_88_px_e_cor():
    _qapp()
    pp = PainelParede()
    rotulos = [w for w in pp.findChildren(QLabel) if w.text() in ("Tipo", "Linha")]
    assert rotulos and all(w.width() == 88 or w.minimumWidth() == 88 == w.maximumWidth() for w in rotulos)
    assert TOKENS["text-secondary"] in pp.styleSheet() and TOKENS["text-secondary"] == "#595959"


def test_erro_em_vermelho_e_esc_restaura():
    _qapp()
    pp = PainelParede()
    pp._txt = "2,80 m"
    pp.edt_altura.setText("-2,00")
    pp._invalido()
    ss = pp.edt_altura.styleSheet()
    assert TOKENS["danger"] == "#C92A2A" and ss.count("#C92A2A") == 2 and "fdd" not in ss
    pp.eventFilter(pp.edt_altura, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert pp.edt_altura.text() == "2,80 m" and pp.edt_altura.styleSheet() == ""


def test_selecao_da_arvore_azul_cheio_texto_branco():
    _qapp()
    m = PainelModelo()
    qss = m.widget().styleSheet()
    assert "QTreeView::item:selected" in qss and "#0975C7" in qss and "#FFFFFF" in qss
    assert "#F0F4F8" in qss and "min-height: 22px" in qss
