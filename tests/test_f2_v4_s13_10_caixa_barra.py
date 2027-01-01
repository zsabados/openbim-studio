# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-S13-10: Caixa de ferramentas (#C2C2C2, submenus, hover #F5F5F5) e Barra de estado v4."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame

import test_f1_s08_c6a2_oraculo_a as oraculo_a
from openbim_app.barra_estado import ALTURA_BARRA, BarraEstadoStudio
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.main_window import MainWindow
from openbim_app.tema import FONTE_MONO, TOKENS, aplicar_tema
from test_f1_s08_c6a2_oraculo_a import _janela_isolada


def _tem_cor(img, hex_cor: str, min_pixels: int = 4) -> bool:
    alvo = QColor(hex_cor)
    achados = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if abs(c.red() - alvo.red()) <= 2 and abs(c.green() - alvo.green()) <= 2 and abs(c.blue() - alvo.blue()) <= 2:
                achados += 1
                if achados >= min_pixels:
                    return True
    return False


def test_caixa_estados_c2c2_hover_e_submenus():
    app = QApplication.instance() or QApplication([])
    aplicar_tema(app)
    c = ColunaFerramentas()
    try:
        c.definir_medir_disponivel(False)
        c.definir_ferramenta("parede")
        c.show()
        c.resize(148, c.sizeHint().height())
        app.processEvents()

        css = c.styleSheet()
        assert TOKENS["bg-field"] in css and "#F5F5F5" in css
        assert "QToolButton:enabled:hover" in css
        assert "QToolButton:disabled:hover" in css

        # Medir desabilitada: icone, texto e triangulo de submenu em #C2C2C2
        assert _tem_cor(c._canto.grab().toImage(), TOKENS["text-disabled"], min_pixels=3)
        b_med = c.widgetForAction(c._acoes["medir"])
        assert not b_med.isEnabled()
        assert _tem_cor(b_med.grab().toImage(), TOKENS["text-disabled"], min_pixels=20)

        # Estrutura ativa (#0D99FF): triangulo de submenu em #FFFFFF
        c.definir_ferramenta("pilar")
        app.processEvents()
        assert _tem_cor(c._canto_estrutura.grab().toImage(), TOKENS["text-on-accent"], min_pixels=3)

        # Hover real em Porta (#F5F5F5)
        b_porta = c.widgetForAction(c._acoes["porta"])
        c.raise_()
        c.activateWindow()
        b_porta.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
        QTest.mouseMove(b_porta, b_porta.rect().center())
        QApplication.sendEvent(
            b_porta,
            QHoverEvent(
                QEvent.Type.HoverEnter,
                QPointF(b_porta.rect().center()),
                QPointF(b_porta.rect().center()),
                QPointF(-1, -1),
            ),
        )
        app.processEvents()
        assert _tem_cor(b_porta.grab().toImage(), TOKENS["bg-field"], min_pixels=100)

        # Bloqueio sem projeto: Selecionar ativa e demais desabilitadas (#C2C2C2)
        c.definir_projeto_aberto(False)
        app.processEvents()
        assert c.ferramenta() == "selecionar"
        assert c._acoes["selecionar"].isEnabled() and c._acoes["selecionar"].isChecked()
        for nome, acao in c._acoes.items():
            if nome != "selecionar":
                assert not acao.isEnabled()
        assert _tem_cor(c._canto_estrutura.grab().toImage(), TOKENS["text-disabled"], min_pixels=3)
    finally:
        c.close()


def test_janela_sem_projeto_bloqueia_ferramentas_e_snaps_e_reabilita_ao_abrir(tmp_path, monkeypatch):
    monkeypatch.setattr(oraculo_a, "MainWindow", lambda *a, **kw: MainWindow(*a, mostrar_inicio=True, **kw))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.resize(1120, 680)
        w.show()
        QApplication.processEvents()

        col = w.coluna_ferramentas
        be = w.barra_estado
        assert col.ferramenta() == "selecionar"
        assert col._acoes["selecionar"].isEnabled()
        assert not col._acoes["parede"].isEnabled()
        assert not col._acoes["estrutura"].isEnabled()
        assert all(not btn.isEnabled() for btn in be._snaps.values())

        # Simula abertura do projeto
        w.projeto = object()
        w._sincronizar_tela_inicial()
        QApplication.processEvents()

        assert col._acoes["parede"].isEnabled()
        assert col._acoes["estrutura"].isEnabled()
        assert all(btn.isEnabled() for btn in be._snaps.values())

        w.projeto = None
        w._sincronizar_tela_inicial()
        QApplication.processEvents()
        assert not col._acoes["parede"].isEnabled()
        assert all(not btn.isEnabled() for btn in be._snaps.values())


def test_barra_estado_v4_separadores_sem_corte_e_sem_grip(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.resize(960, 600)
        w.show()
        QApplication.processEvents()

        sb = w.statusBar()
        be = w.barra_estado
        assert isinstance(be, BarraEstadoStudio)
        assert sb.height() == ALTURA_BARRA == 26
        assert not sb.isSizeGripEnabled()
        assert TOKENS["bg-subtle"] in sb.styleSheet()
        assert TOKENS["border-frame"] in sb.styleSheet()

        seps = [f for f in be._grupo_dir.findChildren(QFrame) if f.width() == 1 and f.height() == 12]
        assert len(seps) == 4
        assert be._xy.font().family() == FONTE_MONO
        assert be._fps.font().family() == FONTE_MONO
        assert be._escala.font().family() == FONTE_MONO

        # Dica longa na barra esquerda deve caber inteira sem corte prematuro em 960 px
        w.projeto = object()
        w._sincronizar_tela_inicial()
        dica = "Parede · clique no primeiro ponto ou digite o comprimento · Esc cancela"
        be.definir_dica(dica)
        be.definir_xy(4.25, 2.80)
        agora = 10000.0
        be.atualizar_fps([agora - 16.67 * (60 - i) for i in range(61)], agora)
        QApplication.processEvents()

        assert be._dica_lbl.isVisible()
        assert be._dica_lbl.text() == dica
        larg_disp = be._dica_lbl.contentsRect().width()
        larg_txt = QFontMetrics(be._dica_lbl.font()).horizontalAdvance(dica)
        assert larg_disp >= larg_txt, f"texto cortado: disp={larg_disp} < txt={larg_txt}"

        w.projeto = None
