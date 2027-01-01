# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B7: linha de cada corte na planta. Fica fora da camada leve: não atrai ímã, não entra na caixa nem move.
`ler` roda sob `sessao.ler`; `na_cena`, `pintar` e `acertar` na tela."""
from __future__ import annotations

import logging
import math
from collections import namedtuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPen, QPolygonF

log = logging.getLogger(__name__)
# pontas (x, y) em metros; olhar = unitário para onde o corte enxerga
# vertical False = girado ou inclinado (de fora): a geometria não se edita
LinhaCorte = namedtuple("LinhaCorte", "gid nome p1 p2 olhar vertical", defaults=(True,))
TOLERANCIA_PX = 5.0
TEXTO_MM = 2.5  # altura do texto no papel


def ler(a) -> tuple:
    """Cortes do arquivo, no mundo. Vista sem volume ou sem direção horizontal não tem linha."""
    from openbim_app import vistas_ifc  # tardio: a vista importa este módulo e não pode puxar o ifcopenshell (regra 9)
    saida = []
    for o in a.by_type("IfcAnnotation"):
        if o.ObjectType != "DRAWING":
            continue
        try:
            q = vistas_ifc.ler_quadro(a, o.GlobalId)
        except ValueError:  # planta, forro ou corte sem volume
            continue
        except Exception:  # noqa: BLE001  estragado de fora: só este fica sem linha
            log.warning("corte %s: sem linha na planta", o.GlobalId, exc_info=True)
            continue
        n = math.hypot(q.w[0], q.w[1])
        p1, p2 = (tuple(q.origem[i] + q.u[i] * t for i in (0, 1)) for t in q.janela[:2])
        if n > 1e-3 and math.dist(p1, p2) > 1e-3:
            saida.append(LinhaCorte(o.GlobalId, o.Name or "", p1, p2, (-q.w[0] / n, -q.w[1] / n), q.vertical))
    return tuple(saida)


def na_cena(cortes, desl) -> tuple:
    d = (desl[0], desl[1])
    return tuple(c._replace(p1=(c.p1[0] - d[0], c.p1[1] - d[1]), p2=(c.p2[0] - d[0], c.p2[1] - d[1])) for c in cortes)


def acertar(cortes, para_tela, x, y):
    """O corte mais perto do ponto (px), até TOLERANCIA_PX, ou None."""
    achado, menor = None, TOLERANCIA_PX
    for c in cortes:
        (ax, ay), (bx, by) = para_tela(*c.p1), para_tela(*c.p2)
        ux, uy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * ux + (y - ay) * uy) / ((ux * ux + uy * uy) or 1.0)))
        if (d := math.hypot(x - ax - t * ux, y - ay - t * uy)) <= menor:
            achado, menor = c, d
    return achado


def px_por_mm(escala, mpp) -> float:
    """Pixels na tela de 1 mm no papel, na escala da vista (denominador) e no zoom (metros por pixel)."""
    return escala / 1000.0 / mpp


def _fonte(pt, mm) -> int:
    """Texto do tamanho de papel; devolve a altura em px. Menor que 3 px não se lê e não é pintado."""
    # shortcut: teto de 400 px no zoom extremo, para o Qt não montar letra gigante
    alto = min(400, round(TEXTO_MM * mm))
    fonte = QFont(pt.font())
    fonte.setPixelSize(max(1, alto))
    pt.setFont(fonte)
    return alto


def pintar(pt, cortes, para_tela, realce, cor, cor_realce, mm) -> None:
    """Traço-ponto, uma seta em cada ponta para onde o corte olha e o nome ao lado da seta. Medidas em mm de papel."""
    pt.save()
    alto = _fonte(pt, mm)
    fm = pt.fontMetrics()
    for c in cortes:
        tinta = QColor(cor_realce if c.gid == realce else cor)
        a, b = QPointF(*para_tela(*c.p1)), QPointF(*para_tela(*c.p2))
        pt.setPen(QPen(tinta, max(1.0, 0.18 * mm), Qt.PenStyle.DashDotLine))
        pt.drawLine(a, b)
        ox, oy = c.olhar[0], -c.olhar[1]  # na tela o y desce
        for p in (a, b):
            def q(frente, lado, p=p):
                return QPointF(p.x() + (ox * frente - oy * lado) * mm, p.y() + (oy * frente + ox * lado) * mm)
            pt.setPen(QPen(tinta, max(1.0, 0.35 * mm)))
            pt.drawLine(p, q(3.5, 0))
            pt.setPen(Qt.PenStyle.NoPen)
            pt.setBrush(tinta)
            pt.drawPolygon(QPolygonF([q(5.5, 0), q(3, 1.25), q(3, -1.25)]))
            pt.setBrush(Qt.BrushStyle.NoBrush)
            if alto < 3:
                continue
            largura, centro = fm.horizontalAdvance(c.nome) + 0.8 * alto, q(8.5, 0)
            r = QRectF(centro.x() - largura / 2, centro.y() - 0.7 * alto, largura, 1.4 * alto)
            pt.fillRect(r, Qt.GlobalColor.white)
            pt.setPen(QPen(tinta, 1.0))
            pt.drawText(r, Qt.AlignmentFlag.AlignCenter, c.nome)
    pt.restore()


def pintar_niveis(pt, niveis, janela_u, para_tela, cor, mm) -> None:
    """Corte: linha traço-ponto de cada nível [(texto, v)], com o triângulo e o texto à direita da janela."""
    pt.save()
    alto = _fonte(pt, mm)
    for texto, v in niveis:
        (x0, y), (x1, _) = para_tela(janela_u[0], v), para_tela(janela_u[1], v)
        fim = x1 + 6.0 * mm
        pt.setPen(QPen(QColor(cor), max(1.0, 0.18 * mm), Qt.PenStyle.DashDotLine))
        pt.drawLine(QPointF(x0 - 4.0 * mm, y), QPointF(fim, y))
        pt.setPen(QPen(QColor(cor), 1.0))
        pt.setBrush(QColor("#FFFFFF"))
        pt.drawPolygon(QPolygonF([QPointF(fim, y), QPointF(fim - 1.5 * mm, y - 2.5 * mm),
                                  QPointF(fim + 1.5 * mm, y - 2.5 * mm)]))
        if alto >= 3:
            pt.drawText(QPointF(fim + 2.5 * mm, y - 0.8 * mm), texto)
    pt.restore()
