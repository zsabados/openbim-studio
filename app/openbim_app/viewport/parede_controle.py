# SPDX-License-Identifier: AGPL-3.0-or-later
"""Controle Qt do desenho de parede no 3D (F2-S04 §4.2/§4.3). Liga DesenhoParede (C7a), captura da medicao e o fantasma em linhas."""
from __future__ import annotations

import itertools
import math

import numpy as np
import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QFont, QMouseEvent

from openbim_app import paredes
from openbim_app.navegacao_3d import LIMITE_ARRASTO
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS
from openbim_app.viewport import medicao_captura
from openbim_app.viewport.medicao_controle import _criar_flutuante
from openbim_app.viewport.parede_desenho import DesenhoParede

COR_FANTASMA = (0.2, 0.8, 0.4)
_TEXTO = frozenset("0123456789,.")


def vetor_mover(base, destino):
    return (destino[0] - base[0], destino[1] - base[1], 0.0)


class DesenhoMover(DesenhoParede):
    def __init__(self, cota=0.0, simbolo="m"):
        super().__init__(cota, simbolo, False)

    def _plano(self, p):
        return (float(p[0]), float(p[1]), float(p[2]))

    def _distancia(self, fim):
        return math.hypot(fim[0] - self._inicio[0], fim[1] - self._inicio[1])

    @property
    def vetores_pedidos(self):
        return [vetor_mover(a, b) for a, b in self.paredes_pedidas]


class ControladorParede(QObject):
    def __init__(self, painel, parent=None):
        super().__init__(parent or painel)
        self._p = painel
        self._d = None
        self._cap = medicao_captura.MotorCaptura()
        self._press = self._pos_press = None
        self._ctx = self._mv = None
        self._zp = 0.0
        self._arrastou = False
        f = QFont("JetBrains Mono")
        f.setPixelSize(11)
        self.cartao = _criar_flutuante(painel, f, "3px 6px")

    def digitando(self) -> bool:
        """True com um trecho em curso: o teclado e do campo de comprimento."""
        return self._d is not None and self._d._inicio is not None

    def ativo(self):
        return self._d is not None

    def iniciar(self, sessao, historico, molde, cota, simbolo="m", encadear=True, topo_preso=False, fabrica=None, criar=None):
        p = self._p
        if not medicao_captura.cena_suportada(p._cena):
            p.aviso_estado.emit(self.tr("Desenhar parede precisa do 3D pronto."), 3000)
            return False
        p._medicao_ctrl.definir_ferramenta("selecionar")
        p.navegacao.sair_voo()
        self._ctx = (sessao, historico, molde, topo_preso, fabrica, criar or paredes.criar)
        self._mv = None
        self._zp = cota - float(p._eixos_desl[2])
        self._d = DesenhoParede(self._zp, simbolo, encadear)
        self._cap.limpar_interacao()
        p.aviso_estado.emit(self.tr("Clique o início da parede"), 0)
        p._sincronizar_mouse_tracking()
        p._atualizar_linhas()
        return True

    def iniciar_mover(self, guids, executar, simbolo="m"):
        p = self._p
        if not medicao_captura.cena_suportada(p._cena):
            p.aviso_estado.emit(self.tr("Mover precisa do 3D pronto."), 3000)
            return False
        p._medicao_ctrl.definir_ferramenta("selecionar")
        p.navegacao.sair_voo()
        self._mv, self._ctx = (tuple(guids), executar), None
        self._zp = min((p._caixas[g][0][2] for g in guids if g in p._caixas), default=0.0)
        self._d = DesenhoMover(self._zp, simbolo)
        self._cap.limpar_interacao()
        p.aviso_estado.emit(self.tr("Clique o ponto base do movimento"), 0)
        p._sincronizar_mouse_tracking()
        p._atualizar_linhas()
        return True

    def parar(self):
        if self._d is None:
            return
        self._d = self._mv = None
        self._press = None
        self.cartao.hide()
        self._p.aviso_estado.emit("", 0)
        self._p._sincronizar_mouse_tracking()
        self._p._atualizar_linhas()

    def encerrar_cadeia(self):
        if self._d is not None:
            self._d._inicio = None
            self._d.limpar_textos()
            self._atualizar()

    def fechar(self):
        self.parar()
        self._press = None
        if shiboken6.isValid(self.cartao):
            self.cartao.hide()

    def cartao_info(self):
        f = self._d.fantasma() if self._d else None
        if f is None:
            return "", False
        return (self._d.texto_digitado or self._d.comprimento_texto), self._d.texto_invalido

    # --- ponto sob o cursor
    def _ponto(self, pos):
        p, c = self._p, self._p._cena
        cap = self._cap.ponto_para_clique(c, pos, None, False, p.escondidos())
        if cap is not None:
            return (cap[0], cap[1], self._zp)
        o, d = (np.asarray(v, float) for v in c.raio(*pos))
        if abs(d[2]) < 1e-9 or (t := (self._zp - o[2]) / d[2]) <= 0:
            return None
        q = o + d * t
        return (float(q[0]), float(q[1]), self._zp)

    def _atualizar(self):
        p = self._p
        p._atualizar_linhas()
        f = self._d.fantasma() if self._d else None
        if f is None or not p.isVisible() or not p._superficies:
            self.cartao.hide()
            return
        self.cartao.setStyleSheet(self.cartao.styleSheet().split(" /*")[0] + (f" /*x*/ QLabel {{ color: {TOKENS['danger']}; }}" if self._d.texto_invalido else ""))
        self.cartao.setText(self.cartao_info()[0])
        self.cartao.adjustSize()
        a, b, _ = f
        pr = np.asarray(p._cena.projetar(np.asarray([[(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, a[2]]], float)), float)
        if not np.all(np.isfinite(pr[0, :2])):
            return self.cartao.hide()
        g = p._superficies[0].mapToGlobal(QPoint(round(pr[0, 0]), round(pr[0, 1])))
        self.cartao.move(g + QPoint(12, 12))
        self.cartao.show()

    def reposicionar(self):
        if self._d is not None:
            self._atualizar()

    def _despachar_mover(self):
        pend, ex = list(self._d.vetores_pedidos), self._mv[1]
        self._d.paredes_pedidas.clear()
        if pend:
            self.parar()
            ex(pend[0])
            self._p.ferramenta_mudou.emit("selecionar")
            return
        self._p.aviso_estado.emit(self.tr("Clique o destino (Shift ortogonal, digite a distância)") if self._d._inicio is not None else self.tr("Clique o ponto base do movimento"), 0)
        self._atualizar()

    def _despachar(self):
        if self._mv:
            return self._despachar_mover()
        s, h, molde, topo, fab, criar = self._ctx
        dx, dy = (float(v) for v in self._p._eixos_desl[:2])
        try:
            for a, b in self._d.paredes_pedidas:
                geo = molde._replace(p1=(a[0] + dx, a[1] + dy), p2=(b[0] + dx, b[1] + dy))
                try:
                    guid = criar(s, h, geo, topo, fabrica=fab)
                except paredes.ParedeInvalida as e:
                    self._p.aviso_estado.emit(str(e), 4000)
                    continue
                except ModeloOcupado:
                    self._p.aviso_estado.emit(self.tr("Modelo ocupado, tente de novo."), 4000)
                    continue
                self._p.parede_criada.emit(guid)
        finally:
            self._d.paredes_pedidas.clear()
        self._p.aviso_estado.emit(self.tr("Clique o fim (Shift ortogonal, digite o comprimento)") if self._d._inicio is not None else self.tr("Clique o início da parede"), 0)
        self._atualizar()

    def linhas(self):
        vazio = (np.empty((0, 2, 3)), np.empty((0, 3)))
        f = self._d.fantasma() if self._d else None
        if f is None:
            return vazio
        if self._mv:
            a, b = (np.array(v, float) for v in f[:2])
            v = (b - a) * (1, 1, 0)
            seg = [(a, b)]
            for g in self._mv[0]:
                if (c := self._p._caixas.get(g)) is not None:
                    q = [np.where(m, c[1], c[0]) + v for m in itertools.product((0, 1), repeat=3)]
                    seg += [(x, y) for i, x in enumerate(q) for y in q[i + 1:] if np.count_nonzero(np.not_equal(x, y)) == 1]
            return np.array(seg, float), np.tile(COR_FANTASMA, (len(seg), 1))
        a, b = (np.array(v, float) for v in f[:2])
        L = f[2]
        if L < 1e-9:
            return vazio
        u = (b - a) / L
        n = np.array((-u[1], u[0], 0.0))
        t, m = self._ctx[2].espessura, self._ctx[2]
        lo = paredes.recuo(paredes.camadas_previa(self._ctx[0], m) or (("", t, "estrutura"),), m.linha)
        hi = lo + t
        z0, z1 = a[2] + m.base, a[2] + m.base + m.altura
        a, b = a + (0, 0, m.base), b + (0, 0, m.base)
        base = [a + n * lo, b + n * lo, b + n * hi, a + n * hi]
        seg = []
        for i in range(4):
            q, r = base[i], base[(i + 1) % 4]
            topo = (0, 0, m.altura)
            seg += [(q, r), (q + topo, r + topo), (q, q + topo)]
        seg.append((a, b))
        c, k = (a + b) / 2, min(0.3, L / 4)
        seg += [(c, c - u * k + n * k / 2), (c, c - u * k - n * k / 2)]
        seg = np.array(seg, float)
        return seg, np.tile(COR_FANTASMA, (len(seg), 1))

    def _avisar_texto(self):
        if not hasattr(self._p, "aviso_estado"):  # controlador sem painel (uso isolado)
            return
        if self._d.texto_invalido:
            self._p.aviso_estado.emit(self.tr("Texto inválido (Esc apaga)"), 0)
        else:
            self._despachar()  # devolve a dica da ferramenta

    # --- eventos
    def processar_evento(self, ev):
        if self._d is None or self._p.navegacao.em_voo():
            return False
        t = ev.type()
        if t == QEvent.KeyPress:
            return self._tecla(ev)
        if t == QEvent.MouseMove:
            return self._mover(ev)
        if ev.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.MouseButtonRelease) and ev.button() == Qt.LeftButton:
            if t == QEvent.MouseButtonPress:
                self._press = QMouseEvent(t, ev.position(), ev.globalPosition(), ev.button(), ev.buttons(), ev.modifiers())
                self._pos_press, self._arrastou = (ev.position().x(), ev.position().y()), False
            elif t == QEvent.MouseButtonDblClick:
                self._press = None
                self.encerrar_cadeia()
                self._despachar()
            else:
                press, self._press = self._press, None
                arrastou, self._arrastou = self._arrastou, False
                if arrastou:
                    return False  # navegacao ja tem o press: release passa
                if press is not None:
                    self._clicar(ev)
            return True
        return False

    def _pos(self, ev):
        self._d.ortogonal(bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        return (ev.position().x(), ev.position().y())

    def _mover(self, ev):
        x, y = ev.position().x(), ev.position().y()
        if self._press is not None:
            if math.hypot(x - self._pos_press[0], y - self._pos_press[1]) > LIMITE_ARRASTO:
                self._p.navegacao.processar_evento(self._press, self._p.width(), self._p.height())
                self._press, self._arrastou = None, True
                return False
            return True
        if ev.buttons() != Qt.NoButton:
            return False
        pos = self._pos(ev)
        if (q := self._ponto(pos)) is not None:
            self._d.mover(q)
            self._atualizar()
        return True

    def _clicar(self, ev):
        pos = self._pos(ev)
        if (q := self._ponto(pos)) is None:
            return self._p.aviso_estado.emit(self.tr("Sem ponto aqui."), 3000)
        self._d.clicar(q)
        self._despachar()

    def _tecla(self, ev):
        k, d = ev.key(), self._d
        if k == Qt.Key_Escape:
            r = d.esc()
            if r == "sair":
                self.parar()
                self._p.ferramenta_mudou.emit("selecionar")
            else:
                self._avisar_texto()
                self._atualizar()
            return True
        if k in (Qt.Key_Return, Qt.Key_Enter):
            d.enter()
            self._despachar()
            return True
        if d._inicio is None:
            return False
        if k in (Qt.Key_Tab, Qt.Key_Backtab):
            d.tab()
            self._atualizar()
            return True
        permitido = _TEXTO | {"-"} if d.campo == "angulo" else _TEXTO | {"+", "-"}
        if ev.text().isalpha():  # letra nao entra no campo, mas avisa
            self._p.aviso_estado.emit(self.tr("Texto inválido (Esc apaga)"), 0)
            return False
        if k == Qt.Key_Backspace or (ev.text() and all(c in permitido for c in ev.text())):
            d.digitar("\b" if k == Qt.Key_Backspace else ev.text())
            self._avisar_texto()
            self._atualizar()
            return True
        return False
