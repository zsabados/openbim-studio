# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C6, parte a: clique, Tab/Shift+Tab, caixa e foco da vista 2D.

API fixada em docs/state/reports/F2-V2D/C6-api-oraculo.md. Hoje falha na coleta (ImportError:
openbim_app.planta2d.vista nao existe). Pecas montadas de malhas na CamadaLeve do C2 (nivel N1, z_c 1.2).
Mouse e teclado pelo caminho real do Qt (QTest), QT_QPA_PLATFORM=offscreen. Sem pixel exato.
"""
import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from openbim_app.planta2d.leve import CamadaLeve, Malha
from openbim_app.planta2d.vista import VistaPlanta

MPP = 0.01  # 1 cm/px; widget 800x600 -> mundo x +-4 m, y +-3 m
_T = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
               [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])


def _caixa(x0, y0, x1, y1, z0=0.0, z1=3.0, nivel="N1"):
    v = np.array([[x, y, z] for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], float)
    return Malha(v, _T, nivel)


def _camada(**pecas):
    c = CamadaLeve("N1", 1.2, (0.0, 3.0))
    c.adicionar(pecas)
    return c


def _q(vista, x, y):
    px, py = vista.mundo_para_tela(x, y)
    return QPoint(round(px), round(py))


def _sinais(vista):
    selecao, realce, cursor = [], [], []
    vista.selecao_pedida.connect(selecao.append)
    vista.realce_mudou.connect(realce.append)
    vista.cursor_movido.connect(lambda x, y: cursor.append((x, y)))
    return selecao, realce, cursor


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    for w in app.topLevelWidgets():  # guarda: janela solta de outro teste na mesma particao do CI intercepta o QTest.mouseMove
        w.hide()
    return app


@pytest.fixture
def criar(qapp):
    feitas = []

    def _criar(camada, centro=(0.0, 0.0), mpp=MPP, w=800, h=600):
        v = VistaPlanta(camada)
        v.setFixedSize(w, h)
        v.definir_vista(centro, mpp)
        v.show()
        QApplication.processEvents()
        feitas.append(v)
        return v

    yield _criar
    for v in feitas:
        v.close()
        v.deleteLater()
    QApplication.processEvents()


def _em_janela(qapp, camada):
    """Vista com um QLineEdit irmao: prova que Tab nao troca o foco."""
    win = QWidget()
    layout = QVBoxLayout(win)
    v = VistaPlanta(camada)
    v.setFixedSize(800, 600)
    campo = QLineEdit()
    layout.addWidget(v)
    layout.addWidget(campo)
    win.show()
    QApplication.processEvents()
    v.definir_vista((0.0, 0.0), MPP)
    v.setFocus()
    QApplication.processEvents()
    return win, v, campo


def _duas():
    # vaos de 0,2 m (20 px) entre A e B: o meio e vazio para clique
    return _camada(A=_caixa(0.0, 0.0, 0.4, 0.2), B=_caixa(0.6, 0.0, 1.0, 0.2))


def _aninhadas():
    # meia-largura 1 e 2 em volta de (0,0): cursor (0.5, 0) dentro das duas, a mais perto
    return _camada(a=_caixa(-1, -1, 1, 1), b=_caixa(-2, -2, 2, 2))


# ---------- clique ----------

def test_clique_na_parede_emite_guid(criar):
    v = criar(_camada(parede=_caixa(-1.0, -0.1, 1.0, 0.1)))
    selecao, _, _ = _sinais(v)
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.0, 0.0))  # dentro do anel, longe das linhas
    assert selecao == [("parede",)]
    assert v.selecionados() == ("parede",)


def test_clique_sobre_duas_pecas_pega_a_mais_proxima(criar):
    v = criar(_aninhadas())
    selecao, realce, _ = _sinais(v)
    QTest.mouseMove(v, _q(v, 0.5, 0.0))
    assert v.preselecionado() == "a" and realce[-1] == "a"
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.5, 0.0))
    assert selecao == [("a",)]
    # Tab troca o realce; o clique seguinte seleciona o realcado, nao o mais proximo
    QTest.keyClick(v, Qt.Key_Tab)
    assert v.preselecionado() == "b"
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.5, 0.0))
    assert selecao[-1] == ("b",)


def test_ctrl_clique_soma_e_tira(criar):
    v = criar(_camada(c=_caixa(-1.0, -1.0, -0.5, -0.5), d=_caixa(0.5, 0.5, 1.0, 1.0)))
    selecao, _, _ = _sinais(v)
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, _q(v, -0.75, -0.75))
    assert selecao[-1] == ("c",)
    QTest.mouseClick(v, Qt.LeftButton, Qt.ControlModifier, _q(v, 0.75, 0.75))
    assert selecao[-1] == ("c", "d") and v.selecionados() == ("c", "d")
    QTest.mouseClick(v, Qt.LeftButton, Qt.ControlModifier, _q(v, -0.75, -0.75))
    assert selecao[-1] == ("d",)  # Ctrl no ja selecionado tira


def test_clique_no_vazio_limpa_e_ctrl_no_vazio_mantem(criar):
    v = criar(_camada(parede=_caixa(-1.0, -0.1, 1.0, 0.1)))
    selecao, _, _ = _sinais(v)
    v.definir_selecao(("parede",))
    QTest.mouseClick(v, Qt.LeftButton, Qt.ControlModifier, _q(v, 2.0, 2.0))
    assert selecao[-1] == ("parede",) and v.selecionados() == ("parede",)
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, _q(v, 2.0, 2.0))
    assert selecao[-1] == () and v.selecionados() == ()


def test_clique_em_peca_escondida_e_vazio(criar):
    v = criar(_camada(a=_caixa(-1.0, -1.0, 1.0, 1.0)))
    selecao, _, _ = _sinais(v)
    v.definir_escondidos(("a",))
    QTest.mouseMove(v, _q(v, 0.0, 0.0))
    assert v.preselecionado() is None
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.0, 0.0))
    assert selecao == [()]


# ---------- Tab e Shift+Tab ----------

def test_tab_e_backtab_ciclam_nos_dois_sentidos_sem_tirar_o_foco(qapp):
    win, v, campo = _em_janela(qapp, _aninhadas())
    _, realce, _ = _sinais(v)
    QTest.mouseMove(v, _q(v, 0.5, 0.0))
    assert v.preselecionado() == "a"
    QTest.keyClick(v, Qt.Key_Tab)
    assert v.preselecionado() == "b" and realce[-1] == "b"
    QTest.keyClick(v, Qt.Key_Tab)
    assert v.preselecionado() == "a"  # circular com 2 candidatos
    QTest.keyClick(v, Qt.Key_Backtab, Qt.ShiftModifier)
    assert v.preselecionado() == "b"
    QTest.keyClick(v, Qt.Key_Backtab, Qt.ShiftModifier)
    assert v.preselecionado() == "a"
    assert QApplication.focusWidget() is v  # Tab nunca chegou ao QLineEdit
    QTest.keyClick(v, Qt.Key_Tab, Qt.ControlModifier)  # Ctrl+Tab e da janela: nao consome
    assert v.preselecionado() == "a" and QApplication.focusWidget() is v
    win.close()


def test_tab_sem_candidatos_nao_quebra_nem_muda_foco(qapp):
    win, v, _ = _em_janela(qapp, _camada(a=_caixa(2.0, 2.0, 2.4, 2.4)))
    QTest.mouseMove(v, _q(v, -2.0, -2.0))  # vazio
    assert v.preselecionado() is None
    QTest.keyClick(v, Qt.Key_Tab)
    QTest.keyClick(v, Qt.Key_Backtab, Qt.ShiftModifier)
    assert v.preselecionado() is None and QApplication.focusWidget() is v
    win.close()


def test_clique_da_foco_a_vista(qapp):
    win, v, campo = _em_janela(qapp, _camada(parede=_caixa(-1.0, -0.1, 1.0, 0.1)))
    campo.setFocus()
    QApplication.processEvents()
    assert QApplication.focusWidget() is campo
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.0, 0.0))
    assert QApplication.focusWidget() is v
    win.close()


# ---------- caixa ----------

def test_caixa_esquerda_direita_so_o_inteiro_dentro(criar):
    v = criar(_duas())
    selecao, _, _ = _sinais(v)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, _q(v, -0.2, -0.2))
    QTest.mouseMove(v, _q(v, 0.6, 0.3))  # pega meia B: B nao entra
    assert v.caixa_ativa() is not None
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.6, 0.3))
    assert selecao == [("A",)] and v.caixa_ativa() is None
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, _q(v, -0.2, -0.2))
    QTest.mouseMove(v, _q(v, 1.2, 0.3))
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, 1.2, 0.3))
    assert selecao[-1] == ("A", "B")


def test_caixa_direita_esquerda_pega_dentro_ou_tocando(criar):
    v = criar(_duas())
    selecao, _, _ = _sinais(v)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.6, 0.3))
    QTest.mouseMove(v, _q(v, -0.2, -0.2))  # toca B e cobre A
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, -0.2, -0.2))
    assert selecao == [("A", "B")]
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.5, 0.1))
    QTest.mouseMove(v, _q(v, 0.52, 0.1))  # 2 px: clique no vazio, nao caixa
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.52, 0.1))
    assert selecao[-1] == ()  # vazio entre A e B (10 px de cada)


def test_caixa_com_ctrl_soma(criar):
    v = criar(_duas())
    selecao, _, _ = _sinais(v)
    v.definir_selecao(("B",))
    QTest.mousePress(v, Qt.LeftButton, Qt.ControlModifier, _q(v, -0.2, -0.2))
    QTest.mouseMove(v, _q(v, 0.45, 0.3))
    QTest.mouseRelease(v, Qt.LeftButton, Qt.ControlModifier, _q(v, 0.45, 0.3))
    assert selecao[-1] == ("B", "A")


def test_caixa_desenhada_nas_duas_direcoes_e_limpa_ao_soltar(criar):
    v = criar(_duas())
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, _q(v, -0.2, -0.2))
    QTest.mouseMove(v, _q(v, 0.6, 0.3))
    janela = [c for c in v.comandos_desenho() if c.tipo == "caixa"]
    assert len(janela) == 1 and janela[0].tracejado is False and janela[0].guid is None
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.6, 0.3))
    assert [c for c in v.comandos_desenho() if c.tipo == "caixa"] == []
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.6, 0.3))
    QTest.mouseMove(v, _q(v, -0.2, -0.2))
    cruzamento = [c for c in v.comandos_desenho() if c.tipo == "caixa"]
    assert len(cruzamento) == 1 and cruzamento[0].tracejado is True
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, -0.2, -0.2))


def test_arrastar_a_partir_de_peca_nao_abre_caixa_nem_seleciona(criar):
    v = criar(_duas())
    selecao, _, _ = _sinais(v)
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.2, 0.1))  # dentro de A
    QTest.mouseMove(v, _q(v, 1.5, 1.5))
    assert v.caixa_ativa() is None
    assert [c for c in v.comandos_desenho() if c.tipo == "caixa"] == []
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, 1.5, 1.5))
    assert selecao == []  # mover e C10b


def test_mouse_move_emite_cursor_em_metros(criar):
    v = criar(_duas())
    _, _, cursor = _sinais(v)
    QTest.mouseMove(v, _q(v, 0.25, 0.1))
    x, y = cursor[-1]
    assert x == pytest.approx(0.25, abs=MPP) and y == pytest.approx(0.1, abs=MPP)
