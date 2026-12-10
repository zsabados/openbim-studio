# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes F1-S10-C2: barra de progresso na barra de estado (modos, textos, cancelar, timer e prints)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow

from openbim_app.barra_estado import BarraEstadoStudio, modo_progresso, texto_etapa


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _criar_janela_com_barra(qapp):
    janela = QMainWindow()
    janela.resize(900, 120)
    barra_studio = BarraEstadoStudio(janela.statusBar(), parent=janela)
    janela.show()
    QApplication.processEvents()
    return janela, barra_studio


def test_modo_progresso_limites():
    assert modo_progresso(-10) == "oculto"
    assert modo_progresso(0) == "oculto"
    assert modo_progresso(999) == "oculto"
    assert modo_progresso(1000) == "barra"
    assert modo_progresso(10000) == "barra"
    assert modo_progresso(10001) == "etapa"


@pytest.mark.parametrize(
    ("fase", "feitos", "total", "projeto_pronto", "desenho_pronto", "esperado"),
    [
        (None, 0, 0, False, False, "Abrindo o projeto"),
        ("abrindo", 0, 0, False, False, "Lendo o arquivo"),
        ("listando", 0, 0, False, False, "Listando as peças"),
        ("convertendo", 12, 50, False, False, "Gerando o desenho: 12 de 50 peças"),
        ("caixa", 3, 10, False, False, "Simplificando peças lentas"),
        ("convertendo", 50, 50, False, True, "Abrindo o projeto"),
        (None, 0, 0, False, True, "Abrindo o projeto"),
        ("convertendo", 50, 50, True, True, "Montando a árvore"),
    ],
)
def test_texto_etapa_fases(fase, feitos, total, projeto_pronto, desenho_pronto, esperado):
    assert (
        texto_etapa(
            fase,
            feitos,
            total,
            projeto_pronto=projeto_pronto,
            desenho_pronto=desenho_pronto,
        )
        == esperado
    )


def test_barra_indeterminada_com_total_zero(qapp):
    janela, be = _criar_janela_com_barra(qapp)
    try:
        be.atualizar_progresso(0, 0)
        assert be._progresso_barra.minimum() == 0
        assert be._progresso_barra.maximum() == 0

        be.atualizar_progresso(4, 10)
        assert be._progresso_barra.minimum() == 0
        assert be._progresso_barra.maximum() == 10
        assert be._progresso_barra.value() == 4

        be.atualizar_progresso(0, 0)
        assert be._progresso_barra.minimum() == 0
        assert be._progresso_barra.maximum() == 0
    finally:
        be.encerrar_progresso()
        janela.close()


def test_modo_so_avanca_e_nao_volta(qapp):
    janela, be = _criar_janela_com_barra(qapp)
    tempo_ms = [500]
    try:
        be.iniciar_progresso(cancelavel=True)
        be._relogio.elapsed = lambda: tempo_ms[0]
        assert be._timer_progresso.interval() == 250
        assert be._timer_progresso.isActive()

        be._reavaliar_modo()
        assert be._modo == "oculto"
        assert not be._progresso_box.isVisible()

        tempo_ms[0] = 1500
        be._reavaliar_modo()
        assert be._modo == "barra"
        assert be._progresso_box.isVisible()
        assert be._progresso_barra.isVisible()
        assert not be._etapa_lbl.isVisible()
        assert not be._btn_cancelar.isVisible()

        # Mesmo se o relogio retornar valor menor, o modo nao volta
        tempo_ms[0] = 500
        be._reavaliar_modo()
        assert be._modo == "barra"

        tempo_ms[0] = 10500
        be._reavaliar_modo()
        assert be._modo == "etapa"
        assert be._etapa_lbl.isVisible()
        assert be._progresso_barra.isVisible()
        assert be._btn_cancelar.isVisible()

        tempo_ms[0] = 2000
        be._reavaliar_modo()
        assert be._modo == "etapa"
    finally:
        be.encerrar_progresso()
        janela.close()


def test_botao_cancelar_acessivel_teclado_e_cancelavel_falso(qapp):
    janela, be = _criar_janela_com_barra(qapp)
    pedidos = []
    be.cancelar_pedido.connect(lambda: pedidos.append(True))
    try:
        be.iniciar_progresso(cancelavel=True)
        be._relogio.elapsed = lambda: 12000
        be._reavaliar_modo()

        btn = be._btn_cancelar
        assert btn.isVisible()
        assert btn.focusPolicy() & Qt.FocusPolicy.TabFocus
        assert bool(btn.accessibleName())

        btn.setFocus()
        QTest.keyClick(btn, Qt.Key.Key_Space)
        QTest.keyClick(btn, Qt.Key.Key_Return)
        QTest.mouseClick(btn, Qt.MouseButton.LeftButton)
        assert len(pedidos) == 3

        be.encerrar_progresso()
        be.iniciar_progresso(cancelavel=False)
        be._relogio.elapsed = lambda: 12000
        be._reavaliar_modo()
        assert be._modo == "etapa"
        assert not btn.isVisible()
    finally:
        be.encerrar_progresso()
        janela.close()


def test_encerrar_progresso_esconde_e_para_timer(qapp):
    janela, be = _criar_janela_com_barra(qapp)
    try:
        be.iniciar_progresso(cancelavel=True)
        be._relogio.elapsed = lambda: 12000
        be._reavaliar_modo()
        be.definir_etapa("Lendo o arquivo")
        assert be._timer_progresso.isActive()
        assert be._progresso_box.isVisible()

        be.encerrar_progresso()
        assert not be._timer_progresso.isActive()
        assert be._modo == "oculto"
        assert not be._progresso_box.isVisible()
        assert not be._etapa_lbl.isVisible()
        assert not be._progresso_barra.isVisible()
        assert not be._btn_cancelar.isVisible()
    finally:
        janela.close()


def test_largura_botao_cancelar_estavel_quando_etapa_encurta(qapp):
    janela, be = _criar_janela_com_barra(qapp)
    try:
        be.iniciar_progresso(cancelavel=True)
        be._relogio.elapsed = lambda: 12000
        be._reavaliar_modo()

        be.definir_etapa("Gerando o desenho: 45 de 100 peças")
        QApplication.processEvents()
        largura_lbl_longa = be._etapa_lbl.width()
        largura_btn_antes = be._btn_cancelar.width()

        be.definir_etapa("Abrindo")
        QApplication.processEvents()
        largura_lbl_curta = be._etapa_lbl.width()
        largura_btn_depois = be._btn_cancelar.width()

        assert largura_lbl_curta < largura_lbl_longa
        assert largura_btn_depois == largura_btn_antes
    finally:
        be.encerrar_progresso()
        janela.close()


def test_posicao_antes_do_eco_e_gerar_prints(qapp, tmp_path):
    prints_dir = tmp_path / "prints"
    prints_dir.mkdir(parents=True, exist_ok=True)
    janela, be = _criar_janela_com_barra(qapp)
    try:
        be.definir_eco("Z")
        be.iniciar_progresso(cancelavel=True)
        be._relogio.elapsed = lambda: 500
        be._reavaliar_modo()
        QApplication.processEvents()
        assert be._progresso_box.x() <= be._eco.x()
        janela.statusBar().grab().save(str(prints_dir / "s10_c2_oculto.png"))

        be._relogio.elapsed = lambda: 2500
        be._reavaliar_modo()
        be.atualizar_progresso(40, 100)
        QApplication.processEvents()
        assert be._progresso_box.x() < be._eco.x()
        janela.statusBar().grab().save(str(prints_dir / "s10_c2_barra.png"))

        be._relogio.elapsed = lambda: 12000
        be._reavaliar_modo()
        be.definir_etapa(
            texto_etapa("convertendo", 45, 100, projeto_pronto=False, desenho_pronto=False)
        )
        be.atualizar_progresso(45, 100)
        QApplication.processEvents()
        janela.statusBar().grab().save(str(prints_dir / "s10_c2_etapa_cancelar.png"))

        be.definir_etapa(
            texto_etapa("convertendo", 100, 100, projeto_pronto=True, desenho_pronto=True)
        )
        be.atualizar_progresso(0, 0)
        QApplication.processEvents()
        janela.statusBar().grab().save(str(prints_dir / "s10_c2_indeterminada.png"))
    finally:
        be.encerrar_progresso()
        janela.close()
