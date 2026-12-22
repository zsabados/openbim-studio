# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vista 2D da planta (F2-V2D-A-C6): widget Qt sobre a CamadaLeve. Coordenadas do mundo em metros (y para cima).
O desenho e a inspecao saem da mesma lista de Comando (comandos_desenho). Selecao e caixa vem de selecao2d (C4).
Mover arrastando (C10b): aperto numa peca ja selecionada + movimento passa de LIMITE_ARRASTO_PX; base com snap no
aperto, fantasma transladado, destino com snap (Shift trava H/V); soltar emite mover_pedido, Esc cancela sem emitir."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QT_TR_NOOP, QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from openbim_app.planta2d import ferramentas, hachura, leve, selecao2d, snaps2d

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
COR_HACHURA = COR_CORTE
LARGURA_HACHURA = 0.5
COR_REALCE = "#0D99FF"
LARGURA_REALCE = 2.0
OPACIDADE_OUTRO_NIVEL = 0.4
COR_FANTASMA = "#33CC66"
LARGURA_FANTASMA = 1.5
COR_SNAP = "#0D99FF"
ALTURA_ROTULO = 18.0
COR_CARTAO_INVALIDO = "#C00000"
_NOME_SNAP = {"final": QT_TR_NOOP("Ponto final"), "meio": QT_TR_NOOP("Meio"), "intersecao": QT_TR_NOOP("Interseção"),
              "perpendicular": QT_TR_NOOP("Perpendicular"), "bloqueado": QT_TR_NOOP("Sem snap")}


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


def _hachura_do_grupo(grupo, mat, esc):
    """Linhas (n, 4) da hachura de um grupo do completo que nao a traz pronta, ou None."""
    if grupo.hachura:
        return None
    aneis = [a for a in grupo.corte if len(a) >= 3]
    if not aneis:
        return None
    nome, cat_ifc = (mat[0], mat[1]) if mat is not None else (None, None)
    padrao = hachura.PADROES[hachura.categoria_de(nome, cat_ifc)]
    if leve._estimar_hachura(aneis, padrao, esc) > leve.MAX_SEGMENTOS_HACHURA:
        padrao = hachura.PADROES["generica"]
    if leve._estimar_hachura(aneis, padrao, esc) > leve.MAX_SEGMENTOS_HACHURA:
        return None
    segs = hachura.linhas_hachura(aneis, padrao, esc)
    return segs if len(segs) else None


def calcular_hachuras(grupos, materiais, esc, *caches) -> dict:
    """guid -> (grupo, material, escala, linhas). Reaproveita a entrada de um cache com os mesmos tres. Pura: roda no fundo."""
    saida = {}
    for g, grupo in grupos.items() if materiais else ():
        mat = materiais.get(g)
        for cache in caches:
            e = cache.get(g)
            if e is not None and e[0] is grupo and e[1] == mat and e[2] == esc:
                break
        else:
            e = (grupo, mat, esc, _hachura_do_grupo(grupo, mat, esc))
        saida[g] = e
    return saida


class VistaPlanta(QWidget):
    selecao_pedida = Signal(tuple)
    mover_pedido = Signal(tuple, tuple)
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
        self._hach_comp: dict = {}  # guid -> (grupo, material, escala, linhas ou None): cache do C7d
        self._ciclo = selecao2d.Ciclo()
        self._caixa = None  # (x0, y0, x1, y1) em px
        self._press = None  # (pos QPointF, ctrl, candidato) do botao esquerdo
        self._mv = None  # {"base": ponto do snap no aperto, "delta": (dx, dy), "ativo": bool} do arrasto de mover
        self._pan = None  # ultima posicao do arrasto com o botao do meio
        self._pecas = None  # PecasDaCamada: vista viva da camada para os snaps do arrasto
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

    def _ferramenta(self):
        """Ferramenta de pontos da aba (C9): a que a ligacao da janela guardou para esta vista."""
        ativa = getattr(self.window(), "ligacao_ativa", None)  # vista fora da janela: sem ferramenta
        lig = None if ativa is None else ativa()
        return None if lig is None or lig.widget is not self else lig.ferramenta

    def _ferramenta_mouse(self):
        """So a ferramenta que trata o mouse de verdade (a das letras de snap do C7 nao trata)."""
        return f if (f := self._ferramenta()) is not None and hasattr(f, "mouse_clicar") else None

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

    def definir_completo(self, grupos, materiais=None, pronto=None):
        """pronto: saida de calcular_hachuras feita no fundo; o que faltar ou mudou e calculado aqui."""
        self._completo = dict(grupos)
        esc = getattr(self.camada, "escala_denominador", leve.ESCALA_PADRAO)
        self._hach_comp = calcular_hachuras(self._completo, materiais, esc, self._hach_comp, pronto or {})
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

    def _lados(self, p):
        """Lados do contorno (anel fechado do corte, senao segmentos/arestas), em metros locais."""
        if not len(p.aneis):
            return [tuple(float(v) for v in lado) for lado in self._contorno(p)]
        return [(float(a[i][0]), float(a[i][1]), float(a[(i + 1) % len(a)][0]), float(a[(i + 1) % len(a)][1]))
                for a in p.aneis for i in range(len(a))]

    def _cmds(self, tipo, guid, linhas, cor, largura, tracejado=False, opacidade=1.0, camada="leve"):
        a = np.asarray(linhas, float).reshape(-1, 4)  # mundo_para_tela em bloco: ponto a ponto pesava no quadro
        meio, centro = (self.width() / 2, self.height() / 2), self._centro
        xs = (meio[0] + (a[:, 0::2] - centro[0]) / self._mpp).tolist()
        ys = (meio[1] - (a[:, 1::2] - centro[1]) / self._mpp).tolist()
        return [Comando(tipo, guid, ((x0, y0), (x1, y1)), cor, largura, tracejado, opacidade, camada)
                for (x0, x1), (y0, y1) in zip(xs, ys)]

    def _cmds_completo(self, g, grupo):
        saida = []
        if grupo.hachura:
            for a in grupo.hachura:
                saida += self._cmds("hachura", g, np.hstack([a[:-1], a[1:]]), COR_HACHURA, LARGURA_HACHURA, camada="completo")
        elif (hc := self._hach_de_completo(g)) is not None:
            saida += self._cmds("hachura", g, hc, COR_HACHURA, LARGURA_HACHURA, camada="completo")
        for tipo, polis, cor, larg in (("corte", grupo.corte, COR_CORTE, LARGURA_CORTE),
                                       ("vista", grupo.vista, COR_VISTA, LARGURA_VISTA)):
            for a in polis:
                saida += self._cmds(tipo, g, np.hstack([a[:-1], a[1:]]), cor, larg, camada="completo")
        return saida

    def _hach_de_completo(self, g):
        e = self._hach_comp.get(g)
        return None if e is None else e[3]

    def _hachura_de(self, g):
        """(linhas (n, 4), camada) da hachura da peca g (completo ou leve), ou (None, camada)."""
        if g in self._completo:
            grupo = self._completo[g]
            if grupo.hachura:
                return np.concatenate([np.hstack([a[:-1], a[1:]]) for a in grupo.hachura]), "completo"
            return self._hach_de_completo(g), "completo"
        p = self.camada.peca(g)
        return (None if p is None else p.hachura), "leve"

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
            if p.hachura is not None and len(p.hachura):
                cmds += self._cmds("hachura", g, p.hachura, COR_HACHURA, LARGURA_HACHURA, False, op)
            cmds += self._cmds("corte", g, p.segmentos, COR_CORTE, LARGURA_CORTE, p.provisoria, op)
            cmds += self._cmds("vista", g, p.arestas, COR_VISTA, LARGURA_VISTA, p.provisoria, op)
        for tipo, guids in (("preselecao", (self._pre,) if self._pre else ()), ("selecao", self._sel)):
            for g in guids:
                if g in esc or g not in self.camada.guids():
                    continue
                if tipo == "selecao":
                    hl, cam = self._hachura_de(g)
                    if hl is not None and len(hl):
                        cmds += self._cmds("hachura", g, hl, COR_REALCE, LARGURA_HACHURA, camada=cam)
                cmds += self._cmds(tipo, g, self._contorno(self.camada.peca(g)), COR_REALCE, LARGURA_REALCE)
        if self._mv is not None and self._mv["ativo"]:  # fantasma do arrasto: contorno transladado pelo destino
            dx, dy = self._mv["delta"]
            for g in self._sel:
                if g in esc or g not in self.camada.guids():
                    continue
                linhas = [(x0 + dx, y0 + dy, x1 + dx, y1 + dy) for x0, y0, x1, y1 in self._lados(self.camada.peca(g))]
                cmds += self._cmds("fantasma", g, linhas, COR_FANTASMA, LARGURA_FANTASMA)
        f = self._ferramenta()
        desenhar = None if f is None else getattr(f, "comandos", None)
        if desenhar is not None:
            for tipo, linhas in desenhar():
                cmds += self._cmds(tipo, None, linhas, COR_FANTASMA, LARGURA_FANTASMA)
        if self._caixa:
            x0, y0, x1, y1 = self._caixa
            cmds.append(Comando("caixa", None, ((x0, y0), (x1, y1)), COR_REALCE, 1.0, tracejado=x1 < x0))
        return tuple(cmds)

    def paintEvent(self, ev):
        pt = QPainter(self)
        pt.setRenderHint(QPainter.Antialiasing)
        pt.fillRect(self.rect(), Qt.white)
        estilo = None  # criar QPen a cada linha era o maior custo do quadro
        for c in self.comandos_desenho():
            pt.setOpacity(c.opacidade)
            (ax, ay), (bx, by) = c.pontos
            ponto = c.tipo == "hachura" and ax == bx and ay == by
            novo = (c.cor, max(c.largura, 1.5) if ponto else c.largura, c.tracejado, ponto)
            if novo != estilo:
                estilo = novo
                pt.setPen(QPen(QColor(c.cor), novo[1], Qt.DashLine if c.tracejado else Qt.SolidLine,
                               Qt.RoundCap if ponto else Qt.SquareCap))
            if c.tipo == "caixa":
                pt.drawRect(QRectF(QPointF(ax, ay), QPointF(bx, by)).normalized())
            elif ponto:
                pt.drawPoint(QPointF(ax, ay))
            else:
                pt.drawLine(QPointF(ax, ay), QPointF(bx, by))
        pt.setOpacity(1.0)
        self._pintar_ferramenta(pt)
        self._pintar_rotulos(pt)
        pt.end()

    def _pintar_ferramenta(self, pt):
        f = self._ferramenta()
        if f is None or not hasattr(f, "indicador"):
            return
        if (ind := f.indicador()) is not None:  # o cartao nao depende do snap: segue o mouse livre
            tipo, ponto = ind
            px, py = self.mundo_para_tela(*ponto)
            self._pintar_snap(pt, tipo, px, py)
            if (nome := _NOME_SNAP.get(tipo)) is not None:
                pt.setPen(QPen(QColor(COR_SNAP), 1.0))
                pt.drawText(QPointF(px + 12, py - 10), self.tr(nome))
        texto, invalido = f.cartao_info()
        if texto and (cur := f.ponto_cursor()) is not None:
            cx, cy = self.mundo_para_tela(*cur)
            r = QRectF(cx + 14, cy + 12, pt.fontMetrics().horizontalAdvance(texto) + 12, 20.0)
            pt.setPen(QPen(QColor(COR_CARTAO_INVALIDO if invalido else COR_VISTA), 1.0))
            pt.setBrush(QColor("#FFFFFF"))
            pt.drawRoundedRect(r, 3.0, 3.0)
            pt.setPen(QPen(QColor(COR_CARTAO_INVALIDO if invalido else COR_CORTE), 1.0))
            pt.drawText(r, Qt.AlignmentFlag.AlignCenter, texto)
            pt.setBrush(Qt.BrushStyle.NoBrush)

    def _pintar_rotulos(self, pt):
        """Numero da medida ao lado do meio do trecho (C11b): caixa clara para ler sobre o desenho."""
        f = self._ferramenta()
        rotulos = None if f is None else getattr(f, "rotulos", None)
        if rotulos is None:
            return
        fm = pt.fontMetrics()
        for texto, ponto in rotulos():
            cx, cy = self.mundo_para_tela(*ponto)
            largura = fm.horizontalAdvance(texto) + 10.0
            r = QRectF(cx - largura / 2, cy - ALTURA_ROTULO - 6.0, largura, ALTURA_ROTULO)
            if not r.intersects(QRectF(self.rect())):
                continue
            pt.setPen(QPen(QColor(COR_VISTA), 1.0))
            pt.setBrush(QColor("#FFFFFF"))
            pt.drawRoundedRect(r, 3.0, 3.0)
            pt.setPen(QPen(QColor(COR_CORTE), 1.0))
            pt.drawText(r, Qt.AlignmentFlag.AlignCenter, texto)
        pt.setBrush(Qt.BrushStyle.NoBrush)

    @staticmethod
    def _pintar_snap(pt, tipo, px, py):
        cor = QColor(COR_CARTAO_INVALIDO if tipo == "bloqueado" else COR_SNAP)
        pt.setPen(QPen(cor, 1.5))
        d = 5.0
        if tipo == "intersecao" or tipo == "bloqueado":
            pt.drawLine(QPointF(px - d, py - d), QPointF(px + d, py + d))
            pt.drawLine(QPointF(px - d, py + d), QPointF(px + d, py - d))
        elif tipo == "meio":
            pt.drawPolygon([QPointF(px, py - d - 1), QPointF(px - d, py + d), QPointF(px + d, py + d)])
        elif tipo == "perpendicular":
            pt.drawLine(QPointF(px - d, py - d), QPointF(px - d, py + d))
            pt.drawLine(QPointF(px - d, py + d), QPointF(px + d, py + d))
        else:
            pt.drawRect(QRectF(px - d, py - d, 2 * d, 2 * d))

    # --- entrada ---
    def _hover(self, px, py):
        x, y = self.tela_para_mundo(px, py)
        self._ciclo.atualizar(self.camada, x, y, self._mpp, self._esc)
        self.definir_preselecao(self._ciclo.atual)
        return x, y

    def _snap(self, x, y):
        """Ponto do snap sob o cursor (prioridade do C3), senao o proprio ponto."""
        if self._pecas is None:
            self._pecas = ferramentas.PecasDaCamada(self.camada)
        cands = snaps2d.candidatos(self._pecas, (x, y), self._mpp, None, set(self._esc))
        return tuple(cands[0].ponto) if cands else (float(x), float(y))

    def _delta_mover(self, x, y, shift):
        """Translacao do fantasma: destino com snap; Shift trava na horizontal/vertical do ponto base."""
        base = self._mv["base"]
        dx, dy = self._snap(x, y)
        if shift:
            dx, dy = (dx, base[1]) if abs(x - base[0]) >= abs(y - base[1]) else (base[0], dy)
        return (dx - base[0], dy - base[1])

    def wheelEvent(self, ev):
        d = ev.angleDelta().y()
        if d:
            self.aplicar_zoom(FATOR_ZOOM ** (d / 120.0), ev.position())

    def event(self, ev):
        if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape and self._mv is not None:
            self._mv = None  # Esc cancela o arrasto: nada grava e o fantasma some
            self.update()
            return True
        if ev.type() == QEvent.KeyPress and not ev.isAutoRepeat():
            f = self._ferramenta()
            if f is not None and hasattr(f, "tecla") and f.tecla(ev.key(), ev.text(), ev.modifiers()):
                return True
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
            if (f := self._ferramenta_mouse()) is not None:
                x, y = self.tela_para_mundo(pos.x(), pos.y())
                f.mouse_clicar(x, y, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                return
            self._hover(pos.x(), pos.y())
            cand, ctrl = self._ciclo.atual, bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self._press = (pos, ctrl, cand)
            if cand is not None and cand in self._sel and not ctrl:  # peca ja selecionada: o arrasto pode mover (C10b)
                x, y = self.tela_para_mundo(pos.x(), pos.y())
                self._mv = {"base": self._snap(x, y), "delta": (0.0, 0.0), "ativo": False}

    def mouseDoubleClickEvent(self, ev):
        f = self._ferramenta_mouse() if ev.button() == Qt.LeftButton else None
        if f is None:
            return super().mouseDoubleClickEvent(ev)
        x, y = self.tela_para_mundo(ev.position().x(), ev.position().y())
        f.mouse_duplo(x, y, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._pan is not None:
            self.arrastar(pos.x() - self._pan.x(), pos.y() - self._pan.y())
            self._pan = pos
            return
        if (f := self._ferramenta_mouse()) is not None:
            x, y = self.tela_para_mundo(pos.x(), pos.y())
            f.mouse_mover(x, y, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            self.cursor_movido.emit(x, y)
            return
        x, y = self._hover(pos.x(), pos.y())
        self.cursor_movido.emit(x, y)
        if not self._press:
            return
        p0, cand = self._press[0], self._press[2]
        longe = math.hypot(pos.x() - p0.x(), pos.y() - p0.y()) > LIMITE_ARRASTO_PX
        if self._mv is not None:  # arrasto de mover iniciado no aperto
            if longe:
                self._mv["ativo"] = True
                self._mv["delta"] = self._delta_mover(x, y, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                self.update()
            return
        if cand is None and (self._caixa or longe):  # no vazio continua a caixa de selecao (C6)
            self._caixa = (p0.x(), p0.y(), pos.x(), pos.y())
            self.update()

    def focusOutEvent(self, ev):
        # release perdido (alt-tab, popup): sem isto o arrasto do meio fica preso
        self._pan = self._press = self._caixa = self._mv = None
        self.update()
        super().focusOutEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MiddleButton:
            self._pan = None
        elif ev.button() == Qt.LeftButton and self._ferramenta_mouse() is not None:
            self._press = None
        elif ev.button() == Qt.LeftButton and self._press:
            mv, self._mv = self._mv, None
            (p0, ctrl, cand), self._press, self._caixa = self._press, None, None
            pos = ev.position()
            if mv is not None and mv["ativo"]:  # soltar grava UM passo pela mesma via do MM; a selecao nao muda
                dx, dy = mv["delta"]
                self.update()
                if math.hypot(dx, dy) > 0:
                    self.mover_pedido.emit(tuple(self._sel), (dx, dy))
                return
            if math.hypot(pos.x() - p0.x(), pos.y() - p0.y()) <= LIMITE_ARRASTO_PX:
                self._sel = selecao2d.clique(self._sel, cand, ctrl)
            elif cand is None:
                self._sel = selecao2d.caixa(self.camada, self.tela_para_mundo(p0.x(), p0.y()),
                                            self.tela_para_mundo(pos.x(), pos.y()), self._esc, self._sel, ctrl)
            else:
                self.update()
                return  # arrasto comecado em peca nao selecionada nao move (C6)
            self.selecao_pedida.emit(self._sel)
            self.update()
