# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13-V08: corte marcado na planta, com alças nas pontas, setinha de inverter e arrasto. Só a tela: não grava."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF

MINIMO_M = 0.10
ALCA_PX = 7.0
INVERTER_PX = 16.0  # afastada da linha: o duplo clique na linha continua abrindo


class EdicaoCorte:
    def __init__(self, vista, limite_px: float):
        self.v, self.limite_px = vista, limite_px
        self.gid = None
        self._arr = None  # [nome da alça ou "linha", pos px, cursor mundo, deslocamento, ativo]
        self.editavel = lambda: False  # a janela liga

    def corte(self, cortes=None):
        return next((c for c in (self.v.cortes() if cortes is None else cortes) if c.gid == self.gid), None)

    def marcar(self, gid) -> None:
        if gid != self.gid:
            self.gid, self._arr = gid, None
            self.v.update()
            self.v.corte_marcado_mudou.emit(gid or "")

    def alcas(self, cortes=None) -> list:
        """[(nome, ponto em px)] do corte marcado; nada sem edição ou em corte que só se vê."""
        c = self.corte(cortes)
        if c is None or not c.vertical or not self.editavel():
            return []
        a, b = (QPointF(*self.v.mundo_para_tela(*p)) for p in (c.p1, c.p2))
        fora = QPointF(c.olhar[0], -c.olhar[1]) * INVERTER_PX
        return [("p1", a), ("p2", b), ("inverter", (a + b) / 2 + fora)]

    def alca_em(self, pos):
        return next((n for n, p in self.alcas() if math.hypot(pos.x() - p.x(), pos.y() - p.y()) <= ALCA_PX), None)

    def apertar(self, pos) -> bool:
        """True: o aperto é do corte, não chega às peças."""
        mundo = self.v.tela_para_mundo(pos.x(), pos.y())
        if (nome := self.alca_em(pos)) == "inverter":
            self.v.corte_invertido.emit(self.gid)
            return True
        if nome:
            self._arr = [nome, pos, mundo, (0.0, 0.0), False]
            return True
        hit = self.v._corte_em(pos)
        if hit is None:
            self.marcar(None)
            return False
        if self.v.selecionados() or self.v.desenhos_selecionados():
            return True  # com peça marcada a linha não marca nem arrasta (B7)
        if hit.gid == self.gid and hit.vertical and self.editavel():
            self._arr = ["linha", pos, mundo, (0.0, 0.0), False]
        else:
            self.marcar(hit.gid)
        return True

    def mover(self, pos, shift: bool) -> bool:
        if self._arr is None:
            return False
        nome, p0, (x0, y0), _, ativo = self._arr
        if not ativo and math.hypot(pos.x() - p0.x(), pos.y() - p0.y()) <= self.limite_px:
            return True
        c, (x, y) = self.corte(), self.v.tela_para_mundo(pos.x(), pos.y())
        dx, dy, comprimento = x - x0, y - y0, math.dist(c.p1, c.p2)
        ux, uy = (c.p2[0] - c.p1[0]) / comprimento, (c.p2[1] - c.p1[1]) / comprimento
        if nome == "linha":
            if shift:  # só na perpendicular à linha
                t = dx * c.olhar[0] + dy * c.olhar[1]
                dx, dy = t * c.olhar[0], t * c.olhar[1]
        else:  # ponta: só na direção da linha, sem passar do mínimo
            s = dx * ux + dy * uy
            s = min(s, comprimento - MINIMO_M) if nome == "p1" else max(s, MINIMO_M - comprimento)
            dx, dy = s * ux, s * uy
        self._arr[3:] = (dx, dy), True
        self.v.update()
        return True

    def soltar(self) -> bool:
        if self._arr is None:
            return False
        (nome, _, _, (dx, dy), ativo), self._arr, c = self._arr, None, self.corte()
        self.v.update()
        if ativo and c is not None and math.hypot(dx, dy) > 1e-9:
            if nome == "linha":
                self.v.corte_movido.emit(c.gid, dx, dy)
            else:  # deslocamento da ponta ao longo de p1->p2, que é o u da vista
                s = (dx * (c.p2[0] - c.p1[0]) + dy * (c.p2[1] - c.p1[1])) / math.dist(c.p1, c.p2)
                self.v.corte_esticado.emit(c.gid, nome, s)
        return True

    def cancelar(self) -> bool:
        if self._arr is None:
            return False
        self._arr = None
        self.v.update()
        return True

    def na_tela(self) -> tuple:
        """Os cortes como se pintam: o arrastado já no lugar novo (fantasma)."""
        cortes = self.v.cortes()
        if self._arr is None or not self._arr[4]:
            return cortes
        nome, (dx, dy) = self._arr[0], self._arr[3]

        def novo(c):
            if c.gid != self.gid:
                return c
            muda = {p: (getattr(c, p)[0] + dx, getattr(c, p)[1] + dy)
                    for p in ("p1", "p2") if nome in ("linha", p)}
            return c._replace(**muda)
        return tuple(novo(c) for c in cortes)

    def pintar(self, pt, cor) -> None:
        """Alças por cima do desenho; a posição acompanha o fantasma."""
        alcas = self.alcas(self.na_tela())
        for nome, p in alcas:
            pt.setPen(QPen(QColor(cor), 1.5))
            pt.setBrush(QColor("#FFFFFF"))
            r = QRectF(p.x() - 4, p.y() - 4, 8, 8)
            if nome != "inverter":
                pt.drawRoundedRect(r, 2.0, 2.0)
                continue
            pt.drawEllipse(p, 8.0, 8.0)
            pt.setPen(Qt.PenStyle.NoPen)
            pt.setBrush(QColor(cor))
            for s in (-1, 1):  # duas pontas de seta opostas
                pt.drawPolygon(QPolygonF([p + QPointF(s, -4), p + QPointF(s * 6, 0), p + QPointF(s, 4)]))
