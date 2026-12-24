# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S09-UI3: mini-barra flutuante junto a selecao na planta."""
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolButton

from openbim_app.planta2d.minibarra import FOLGA, posicionar
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_v2d_c7_oraculo import _pastas_isoladas, com_cena, janela7  # noqa: F401

AREA = QRect(0, 0, 800, 600)
TAM = QSize(300, 36)


def test_posicionar_nao_cobre_e_fica_dentro():
    for peca in (QRect(100, 100, 200, 10), QRect(0, 580, 50, 20), QRect(790, 300, 10, 100), QRect(0, 0, 800, 40)):
        p = posicionar(TAM, peca, [], AREA)
        r = QRect(p, TAM)
        assert AREA.contains(r) and not r.intersects(peca)


def test_posicionar_desvia_de_cota_e_desiste_sem_espaco():
    peca, cota = QRect(300, 300, 200, 10), QRect(350, 315, 60, 20)
    r = QRect(posicionar(TAM, peca, [cota], AREA), TAM)
    assert not r.intersects(cota) and not r.intersects(peca)
    assert posicionar(TAM, QRect(-10, -10, 900, 700), [], AREA) is None  # peca cobre a tela
    p = posicionar(TAM, QRect(900, 100, 50, 10), [], AREA)  # peca fora da tela: borda do lado dela
    assert AREA.contains(QRect(p, TAM)) and p.x() > 400


def test_posicionar_fica_perto_mesmo_com_cota_longe():
    peca, longe = QRect(300, 100, 200, 10), QRect(350, 300, 60, 20)
    assert posicionar(TAM, peca, [longe], AREA).y() == peca.bottom() + FOLGA


def _mouse(w, tipo, botao, botoes, x):
    p = QPointF(x, 5)
    QApplication.sendEvent(w, QMouseEvent(tipo, p, p, botao, botoes, Qt.NoModifier))


def test_pan_com_botao_do_meio_nao_pisca(com_cena):
    t, lig = com_cena, com_cena.lig
    _selecionada(t)
    _mouse(lig.widget, QEvent.MouseButtonPress, Qt.MiddleButton, Qt.MiddleButton, 5)
    _mouse(lig.widget, QEvent.MouseMove, Qt.NoButton, Qt.MiddleButton, 25)
    _pronta()
    assert not t.w.barra_selecao_visivel()
    _mouse(lig.widget, QEvent.MouseButtonRelease, Qt.MiddleButton, Qt.NoButton, 25)
    _pronta()
    assert t.w.barra_selecao_visivel()


def _pronta():
    for _ in range(3):
        QApplication.processEvents()


def _ret_peca(lig, g):
    x0, y0, x1, y1 = lig.camada.peca(g).caixa
    a, b = lig.widget.mundo_para_tela(x0, y1), lig.widget.mundo_para_tela(x1, y0)
    return QRect(QPoint(int(a[0]), int(a[1])), QPoint(int(b[0]), int(b[1])))


def _selecionada(t):
    t.lig.widget.enquadrar(120)
    t.v.definir_selecao((t.A,))
    _pronta()
    assert t.w.barra_selecao_visivel()
    return t.w._tb_selecao


def _confere(lig, barra, g):
    assert lig.widget.rect().contains(barra.geometry())
    assert not barra.geometry().intersects(_ret_peca(lig, g))


def test_segue_zoom_e_pan_sem_cobrir_a_peca(com_cena):
    t, lig = com_cena, com_cena.lig
    barra = _selecionada(t)
    _confere(lig, barra, t.A)
    antes = barra.pos()
    lig.widget.arrastar(60, -40)
    _pronta()
    _confere(lig, barra, t.A)
    assert barra.pos() != antes
    lig.widget.aplicar_zoom(1.5)
    _pronta()
    if t.w.barra_selecao_visivel():
        _confere(lig, barra, t.A)
    lig.widget.arrastar(10000, 0)  # peca sai pela direita: a barra continua ao alcance, na borda
    _pronta()
    assert t.w.barra_selecao_visivel() and lig.widget.rect().contains(barra.geometry())
    assert barra.geometry().right() > lig.widget.width() - 20


def test_some_no_desenho_e_no_arrasto(com_cena):
    t, lig = com_cena, com_cena.lig
    _selecionada(t)
    t.w._acionar_comando("girar")
    _pronta()
    assert lig.ferramenta is not None and not t.w.barra_selecao_visivel()
    lig.ferramenta.parar()
    t.w.coluna_ferramentas.definir_ferramenta("selecionar")
    _pronta()
    assert t.w.barra_selecao_visivel()

    p = QPointF(5, 5)
    QApplication.sendEvent(lig.widget, QMouseEvent(QEvent.MouseMove, p, p, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    assert not t.w.barra_selecao_visivel()
    QApplication.sendEvent(lig.widget, QMouseEvent(QEvent.MouseButtonRelease, p, p, Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    t.v.definir_selecao((t.A,))
    _pronta()
    assert t.w.barra_selecao_visivel()


def test_teclado_aciona_o_comando(com_cena):
    t, lig = com_cena, com_cena.lig
    barra = _selecionada(t)
    botoes = barra.findChildren(QToolButton)
    assert len(botoes) == 6 and all(b.focusPolicy() & Qt.TabFocus and b.text() for b in botoes)
    botoes[2].setFocus(Qt.TabFocusReason)
    QTest.keyClick(botoes[2], Qt.Key_Space)
    _pronta()
    assert lig.ferramenta is not None and not t.w.barra_selecao_visivel()
    assert lig.widget.hasFocus()  # angulo digitado e Esc chegam a ferramenta


def test_canvas_estreito_usa_so_icones(com_cena):
    t, lig = com_cena, com_cena.lig
    barra = _selecionada(t)
    so_icones = lambda: all(b.toolButtonStyle() == Qt.ToolButtonIconOnly and b.toolTip() for b in barra.findChildren(QToolButton))
    assert so_icones()  # F2-S11-C6b: a mini-barra é sempre só ícones, não depende da largura
    lig.widget.setFixedWidth(barra.width() + 40)
    lig.widget.enquadrar(60)
    _pronta()
    assert t.w.barra_selecao_visivel() and so_icones()
    _confere(lig, barra, t.A)


def test_fechar_a_aba_nao_destroi_a_barra(com_cena):
    t = com_cena
    barra = _selecionada(t)
    t.w.abas.fechar_plantas()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    _pronta()
    assert not t.w.barra_selecao_visivel() and len(barra.actions()) == 6
    t.w.abrir_planta(t.vistas["Planta Térreo"])
    _pronta()
    assert len(barra.actions()) == 6
