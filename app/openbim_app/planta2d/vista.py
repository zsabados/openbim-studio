# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vista 2D da planta (F2-V2D-A-C6): widget Qt sobre a CamadaLeve. Coordenadas do mundo em metros (y para cima).
O desenho e a inspecao saem da mesma lista de Comando (comandos_desenho). Selecao e caixa vem de selecao2d (C4)."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from openbim_app.planta2d import selecao2d

MPP_INICIAL = 0.01
MPP_MIN = 1e-4
MPP_MAX = 1e3
FATOR_ZOOM = 1.25
MARGEM_ENQUADRAMENTO_PX = 24.0
LIMITE_ARRASTO_PX = 3.0
COR_CORTE = "#000000"
LARGURA_CORTE = 2.0
COR_VISTA = "#374C69"
LARGURA_VISTA = 1.0
LARGURA_HACHURA = 0.5
COR_REALCE = "#0D99FF"
LARGURA_REALCE = 2.0
OPACIDADE_OUTRO_NIVEL = 0.4


@dataclass(frozen=True)
class Comando:
    tipo: str  # "corte" | "vista" | "preselecao" | "selecao" | "caixa"
    guid: str | None
    pontos: tuple
    cor: str
    largura: float
    tracejado: bool = False
    opacidade: float = 1.0
    camada: str = "leve"  # "leve" | "completo"


def _xy(p):
    """Aceita tupla, QPoint ou QPointF."""
    return (float(p.x()), float(p.y())) if hasattr(p, "x") else (float(p[0]), float(p[1]))


class VistaPlanta(QWidget):
    selecao_pedida = Signal(tuple)
    realce_mudou = Signal(object)
    cursor_movido = Signal(float, float)
    vista_mudou = Signal()

    def __init__(self, camada, parent=None):
        super().__init__(parent)
        self.camada = camada
        self._centro = (0.0, 0.0)
        self._mpp = MPP_INICIAL
        self._sel: tuple = ()
        self._pre = None
        self._esc: tuple = ()
        self._completo: dict = {}  # guid -> completo.Grupo ja filtrado pela ligacao (C8c)
        self._ciclo = selecao2d.Ciclo()
        self._caixa = None  # (x0, y0, x1, y1) em px
        self._press = None  # (pos QPointF, ctrl, candidato) do botao esquerdo
        self._pan = None  # ultima posicao do arrasto com o botao do meio
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    # --- estado ---
    def selecionados(self):
        return self._sel

    def preselecionado(self):
        return self._pre

    def escondidos(self):
        return self._esc

    def metros_por_px(self):
        return self._mpp

    def centro(self):
        return self._centro

    def caixa_ativa(self):
        return self._caixa

    def mundo_para_tela(self, x, y):
        return (self.width() / 2 + (x - self._centro[0]) / self._mpp, self.height() / 2 - (y - self._centro[1]) / self._mpp)

    def tela_para_mundo(self, px, py):
        return (self._centro[0] + (px - self.width() / 2) * self._mpp, self._centro[1] - (py - self.height() / 2) * self._mpp)

    def definir_selecao(self, guids):
        self._sel = tuple(guids)
        self.update()

    def definir_preselecao(self, guid):
        if guid != self._pre:
            self._pre = guid
            self.realce_mudou.emit(guid)
            self.update()

    def definir_escondidos(self, guids):
        self._esc = tuple(guids)
        self.update()

    def definir_completo(self, grupos):
        self._completo = dict(grupos)
        self.update()

    # --- vista ---
    def definir_vista(self, centro, metros_por_px):
        self._centro = (float(centro[0]), float(centro[1]))
        self._mpp = min(max(float(metros_por_px), MPP_MIN), MPP_MAX)
        self.update()
        self.vista_mudou.emit()

    def aplicar_zoom(self, fator, ancora_tela=None):
        ax, ay = _xy(ancora_tela) if ancora_tela is not None else (self.width() / 2, self.height() / 2)
        mx, my = self.tela_para_mundo(ax, ay)
        mpp = min(max(self._mpp / fator, MPP_MIN), MPP_MAX)
        # no limite do zoom o ponto pode sair da ancora (aceito)
        self.definir_vista((mx - (ax - self.width() / 2) * mpp, my + (ay - self.height() / 2) * mpp), mpp)

    def arrastar(self, dx_px, dy_px):
        self.definir_vista((self._centro[0] - dx_px * self._mpp, self._centro[1] + dy_px * self._mpp), self._mpp)

    def enquadrar(self, margem_px=MARGEM_ENQUADRAMENTO_PX):
        caixas = [self.camada.peca(g).caixa for g in self.camada.guids() if g not in self._esc]
        if not caixas:
            return
        x0, y0 = min(c[0] for c in caixas), min(c[1] for c in caixas)
        x1, y1 = max(c[2] for c in caixas), max(c[3] for c in caixas)
        w, h = self.width(), self.height()
        uw = w - 2 * margem_px if w > 2 * margem_px else w
        uh = h - 2 * margem_px if h > 2 * margem_px else h
        mpp = max((x1 - x0) / uw, (y1 - y0) / uh)
        self.definir_vista(((x0 + x1) / 2, (y0 + y1) / 2), mpp if mpp > 0 else self._mpp)

    # --- desenho ---
    def _contorno(self, p):
        return p.segmentos if len(p.segmentos) else p.arestas

    def _cmds(self, tipo, guid, linhas, cor, largura, tracejado=False, opacidade=1.0, camada="leve"):
        saida = []
        for x0, y0, x1, y1 in linhas:
            pts = (self.mundo_para_tela(x0, y0), self.mundo_para_tela(x1, y1))
            saida.append(Comando(tipo, guid, pts, cor, largura, tracejado, opacidade, camada))
        return saida

    def _cmds_completo(self, g, grupo):
        saida = []
        for tipo, polis, cor, larg in (("corte", grupo.corte, COR_CORTE, LARGURA_CORTE),
                                       ("vista", grupo.vista, COR_VISTA, LARGURA_VISTA),
                                       ("hachura", grupo.hachura, COR_VISTA, LARGURA_HACHURA)):
            for a in polis:
                saida += self._cmds(tipo, g, np.hstack([a[:-1], a[1:]]), cor, larg, camada="completo")
        return saida

    def comandos_desenho(self):
        esc, cmds = set(self._esc), []
        for g, grupo in self._completo.items():
            if g not in esc:
                cmds += self._cmds_completo(g, grupo)
        for g in self.camada.guids():
            if g in esc:
                continue
            p = self.camada.peca(g)
            if g in self._completo:
                continue  # trocada pelo completo; a camada leve segue dona de clique e realce
            op = OPACIDADE_OUTRO_NIVEL if p.outro_nivel else 1.0
            cmds += self._cmds("corte", g, p.segmentos, COR_CORTE, LARGURA_CORTE, p.provisoria, op)
            cmds += self._cmds("vista", g, p.arestas, COR_VISTA, LARGURA_VISTA, p.provisoria, op)
        for tipo, guids in (("preselecao", (self._pre,) if self._pre else ()), ("selecao", self._sel)):
            for g in guids:
                if g in esc or g not in self.camada.guids():
                    continue
                cmds += self._cmds(tipo, g, self._contorno(self.camada.peca(g)), COR_REALCE, LARGURA_REALCE)
        if self._caixa:
            x0, y0, x1, y1 = self._caixa
            cmds.append(Comando("caixa", None, ((x0, y0), (x1, y1)), COR_REALCE, 1.0, tracejado=x1 < x0))
        return tuple(cmds)

    def paintEvent(self, ev):
        pt = QPainter(self)
        pt.setRenderHint(QPainter.Antialiasing)
        pt.fillRect(self.rect(), Qt.white)
        for c in self.comandos_desenho():
            pt.setOpacity(c.opacidade)
            pt.setPen(QPen(QColor(c.cor), c.largura, Qt.DashLine if c.tracejado else Qt.SolidLine))
            (ax, ay), (bx, by) = c.pontos
            if c.tipo == "caixa":
                pt.drawRect(QRectF(QPointF(ax, ay), QPointF(bx, by)).normalized())
            else:
                pt.drawLine(QPointF(ax, ay), QPointF(bx, by))
        pt.end()

    # --- entrada ---
    def _hover(self, px, py):
        x, y = self.tela_para_mundo(px, py)
        self._ciclo.atualizar(self.camada, x, y, self._mpp, self._esc)
        self.definir_preselecao(self._ciclo.atual)
        return x, y

    def wheelEvent(self, ev):
        d = ev.angleDelta().y()
        if d:
            self.aplicar_zoom(FATOR_ZOOM ** (d / 120.0), ev.position())

    def event(self, ev):
        # Tab/Shift+Tab ciclam candidatos e nao trocam o foco; Ctrl+Tab e da janela
        if ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Tab, Qt.Key_Backtab) and not ev.modifiers() & Qt.ControlModifier:
            (self._ciclo.proximo if ev.key() == Qt.Key_Tab else self._ciclo.anterior)()
            self.definir_preselecao(self._ciclo.atual)
            return True
        return super().event(ev)

    def mousePressEvent(self, ev):
        pos = ev.position()
        if ev.button() == Qt.MiddleButton:
            self._pan = pos
        elif ev.button() == Qt.LeftButton:
            self.setFocus()
            self._hover(pos.x(), pos.y())
            self._press = (pos, bool(ev.modifiers() & Qt.ControlModifier), self._ciclo.atual)

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._pan is not None:
            self.arrastar(pos.x() - self._pan.x(), pos.y() - self._pan.y())
            self._pan = pos
            return
        x, y = self._hover(pos.x(), pos.y())
        self.cursor_movido.emit(x, y)
        if self._press and self._press[2] is None:
            p0 = self._press[0]
            if self._caixa or math.hypot(pos.x() - p0.x(), pos.y() - p0.y()) > LIMITE_ARRASTO_PX:
                self._caixa = (p0.x(), p0.y(), pos.x(), pos.y())
                self.update()

    def focusOutEvent(self, ev):
        # release perdido (alt-tab, popup): sem isto o arrasto do meio fica preso
        self._pan = self._press = self._caixa = None
        super().focusOutEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MiddleButton:
            self._pan = None
        elif ev.button() == Qt.LeftButton and self._press:
            (p0, ctrl, cand), self._press, self._caixa = self._press, None, None
            pos = ev.position()
            if math.hypot(pos.x() - p0.x(), pos.y() - p0.y()) <= LIMITE_ARRASTO_PX:
                self._sel = selecao2d.clique(self._sel, cand, ctrl)
            elif cand is None:
                self._sel = selecao2d.caixa(self.camada, self.tela_para_mundo(p0.x(), p0.y()),
                                            self.tela_para_mundo(pos.x(), pos.y()), self._esc, self._sel, ctrl)
            else:
                self.update()
                return  # mover peca e do C10b
            self.selecao_pedida.emit(self._sel)
            self.update()
