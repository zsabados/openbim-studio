# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mini-barra flutuante junto a selecao na planta (design v4, janela 06)."""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QToolButton

from openbim_app.coluna_ferramentas import T

FOLGA = 12
MARGEM = 4

_ESTILO = f"""
QFrame#BarraContextualSelecao {{ background: {T['bg-canvas']}; border: 1px solid {T['border-frame']}; border-radius: 9px; }}
QFrame#BarraContextualSelecao QToolButton {{ border: 1px solid transparent; border-radius: 5px; padding: 3px 7px; color: {T['text-primary']}; }}
QFrame#BarraContextualSelecao QToolButton:hover {{ background: {T['bg-hover']}; }}
QFrame#BarraContextualSelecao QToolButton:focus {{ border-color: {T['accent-solid']}; }}
"""


def posicionar(tam: QSize, peca: QRect, evitar, area: QRect) -> QPoint | None:
    """Canto da barra: abaixo, acima, a direita ou a esquerda da peca, sempre dentro da area (peca fora da
    tela: a barra fica na borda do lado dela). None se a peca nao deixar lugar."""
    util = area.adjusted(MARGEM, MARGEM, -MARGEM, -MARGEM)
    w, h = tam.width(), tam.height()

    def preso(v, ini, fim):
        return max(ini, min(v, fim))

    x = preso(peca.center().x() - w // 2, util.left(), util.right() + 1 - w)
    y = preso(peca.center().y() - h // 2, util.top(), util.bottom() + 1 - h)
    # duas voltas: a primeira tambem desvia das cotas, a segunda so da peca
    for cotas in (list(evitar), []):
        for lado in range(4):  # abaixo, acima, direita, esquerda
            r = QRect(QPoint(x, y), tam)
            obstaculos, batidos = [peca, *cotas], [peca]
            while batidos:  # empurra so para alem do que de fato bate
                if lado == 0:
                    r.moveTop(max(o.bottom() for o in batidos) + FOLGA)
                elif lado == 1:
                    r.moveBottom(min(o.top() for o in batidos) - FOLGA)
                elif lado == 2:
                    r.moveLeft(max(o.right() for o in batidos) + FOLGA)
                else:
                    r.moveRight(min(o.left() for o in batidos) - FOLGA)
                batidos = [o for o in obstaculos if r.intersects(o)]
            p = QPoint(preso(r.x(), util.left(), util.right() + 1 - w), preso(r.y(), util.top(), util.bottom() + 1 - h))
            if not any(QRect(p, tam).intersects(o) for o in obstaculos):
                return p
    return None


class MiniBarra(QFrame):
    """Filha do canvas da planta ativa; sem selecao a mostrar volta (escondida) para a janela."""

    def __init__(self, janela):
        super().__init__(janela)
        self._janela, self._canvas, self._arrastando = janela, None, False
        self.setObjectName("BarraContextualSelecao")
        self.setStyleSheet(_ESTILO)
        self.setAccessibleName(self.tr("Comandos da seleção"))
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)  # clique na borda nao limpa a selecao
        self.setCursor(Qt.CursorShape.ArrowCursor)
        linha = QHBoxLayout(self)
        linha.setContentsMargins(4, 4, 4, 4)
        linha.setSpacing(2)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(janela._atualizar_barra_selecao)
        self.hide()

    def agendar(self, *_):
        self.timer.start(0)

    def adicionar(self, acao) -> None:
        self.addAction(acao)
        botao = QToolButton(self)
        botao.setDefaultAction(acao)
        self.layout().addWidget(botao)

    def _estilo_botoes(self, estilo) -> None:
        for b in self.findChildren(QToolButton):
            b.setToolButtonStyle(estilo)
        self.layout().activate()
        self.adjustSize()

    def atualizar(self, lig, guids, permitida: bool) -> None:
        if self._arrastando and lig is not None and lig.widget is self._canvas:
            self.hide()  # pan emite vista_mudou a cada passo: so volta ao soltar
            return
        self._arrastando = False
        caixas = [] if lig is None or not permitida else [
            lig.camada.peca(g).caixa for g in guids if g in lig.camada.guids() and g not in lig.widget.escondidos()]
        canvas = lig.widget if caixas else None  # sem o que mostrar a planta fica sem filhos
        if canvas is None or canvas is not self._canvas:
            self.hide()
            self.setParent(canvas or self._janela)
            if canvas is not None:
                canvas.installEventFilter(self)
            self._canvas = canvas
        if canvas is None:
            return
        x0, y1 = canvas.mundo_para_tela(min(c[0] for c in caixas), min(c[1] for c in caixas))
        x1, y0 = canvas.mundo_para_tela(max(c[2] for c in caixas), max(c[3] for c in caixas))
        peca = QRect(QPoint(math.floor(x0), math.floor(y0)), QPoint(math.ceil(x1), math.ceil(y1)))
        corte = getattr(lig, "_tipo", None) == "CORTE"  # no corte so Mover (F2-V2D-B4)
        for b in self.findChildren(QToolButton):
            b.setVisible(not corte or b.defaultAction().objectName() == "MiniBarra_mover")
        self.ensurePolished()
        self._estilo_botoes(Qt.ToolButtonStyle.ToolButtonTextOnly)
        if self.width() > canvas.width() - 2 * MARGEM:
            self._estilo_botoes(Qt.ToolButtonStyle.ToolButtonIconOnly)
        ponto = posicionar(self.size(), peca, canvas.rects_cotas() + canvas.rects_alcas(), canvas.rect())
        if ponto is None:
            self.hide()
            return
        self.move(ponto)
        self.show()
        self.raise_()

    def eventFilter(self, obj, ev):
        if obj is self._canvas:
            tipo = ev.type()
            if tipo == QEvent.Type.MouseMove and ev.buttons() != Qt.MouseButton.NoButton:
                self._arrastando = True  # arrasto (mover, caixa, pan): nao atrapalha o desenho
                self.hide()
            elif tipo == QEvent.Type.MouseButtonRelease or (tipo == QEvent.Type.MouseMove and self._arrastando):
                self._arrastando = False  # o move sem botao cobre um release perdido
                self.agendar()
            elif tipo == QEvent.Type.Resize:
                self.agendar()
        return False
