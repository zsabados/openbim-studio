# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-S13-11: Diálogo Novo Projeto v4 (frameless 580 px, cabeçalho ASCII 36 px, 3 linhas)."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from openbim_app import dialogos_projeto as DP, novo_projeto as NP
from openbim_app.tema import CabecalhoAscii, aplicar_tema


def _app() -> QApplication:
    app = QApplication.instance() or QApplication([])
    aplicar_tema(app)
    return app


def test_dialogo_novo_projeto_frameless_580_cabecalho_ascii_e_cantos():
    app = _app()
    modelos = NP.listar_modelos()
    d = DP.DialogoNovoProjeto(modelos, "BR", "pt_BR")
    try:
        d.show()
        app.processEvents()

        assert bool(d.windowFlags() & Qt.WindowType.Dialog)
        assert bool(d.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert d.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert d.width() == 580
        assert isinstance(d.cabecalho, CabecalhoAscii)
        assert d.cabecalho.height() == 36
        assert d.cabecalho.findChild(QPushButton, "btn_esc") is not None

        img = QImage(d.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        d.render(img)
        for cx, cy in ((0, 0), (d.width() - 1, 0), (0, d.height() - 1), (d.width() - 1, d.height() - 1)):
            assert img.pixelColor(cx, cy).alpha() == 0
    finally:
        d.close()


def test_dialogo_novo_projeto_troca_modelo_atualiza_unidade_e_escala():
    app = _app()
    modelos = NP.listar_modelos()
    br = next(m for m in modelos if m.region == "BR")
    outro = replace(
        next(m for m in modelos if m.region is None),
        display_unit="cm",
        length_unit="METRE",
        plan_views={"name": "Planta {storey}", "scale": "1:100"},
    )
    d = DP.DialogoNovoProjeto([br, outro], "BR", "pt_BR")
    try:
        d.show()
        app.processEvents()

        assert d.modelo_escolhido() == br
        assert d._lbl_unidade_texto.text() == "Metros (exibição) · Escala 1:50"
        assert d._lbl_unidade_mono.text() == "m · 1:50 · mm"

        d.lista.setCurrentRow(1)
        app.processEvents()

        assert d.modelo_escolhido() == outro
        assert d._lbl_unidade_texto.text() == "Centímetros (exibição) · Escala 1:100"
        assert d._lbl_unidade_mono.text() == "cm · 1:100 · m"
    finally:
        d.close()


def test_dialogo_novo_projeto_contrato_esc_cancelar_criar_e_duplo_clique():
    app = _app()
    modelos = NP.listar_modelos()

    d = DP.DialogoNovoProjeto(modelos, "BR", "pt_BR")
    try:
        d.show()
        app.processEvents()
        assert [d.lista.item(i).text() for i in range(d.lista.count())] == [
            NP.texto(m.name, "pt_BR") for m in modelos
        ]
        d.cabecalho.findChild(QPushButton, "btn_esc").click()
        assert d.result() == QDialog.DialogCode.Rejected
    finally:
        d.close()

    d_esc = DP.DialogoNovoProjeto(modelos, "BR", "pt_BR")
    try:
        d_esc.show()
        app.processEvents()
        QTest.keyClick(d_esc, Qt.Key.Key_Escape)
        assert d_esc.result() == QDialog.DialogCode.Rejected
    finally:
        d_esc.close()

    d_ok = DP.DialogoNovoProjeto(modelos, "US", "pt_BR")
    try:
        d_ok.show()
        app.processEvents()
        assert d_ok.modelo_escolhido().region is None
        d_ok.botao_criar.click()
        assert d_ok.result() == QDialog.DialogCode.Accepted
    finally:
        d_ok.close()

    d_dc = DP.DialogoNovoProjeto(modelos, "BR", "pt_BR")
    try:
        d_dc.show()
        app.processEvents()
        d_dc.lista.itemDoubleClicked.emit(d_dc.lista.item(0))
        assert d_dc.result() == QDialog.DialogCode.Accepted
    finally:
        d_dc.close()

    d_can = DP.DialogoNovoProjeto(modelos, "BR", "pt_BR")
    try:
        d_can.show()
        app.processEvents()
        d_can.botao_cancelar.click()
        assert d_can.result() == QDialog.DialogCode.Rejected
    finally:
        d_can.close()
