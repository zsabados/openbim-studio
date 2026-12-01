# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cubo de vistas: presets de orientacao (26) e widget que gira com a camera.

Convencao (camera_3d.py): posicao = alvo + d*(cos el cos az, cos el sin az, sin el), Z para cima.
Frente = camera em -Y (az -90), Direita +X (0), Trás +Y (90), Esquerda -X (180), Topo el +89, Base el -89.
"""
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QMenu, QWidget

FACES_PT = ("Frente", "Trás", "Esquerda", "Direita", "Topo", "Base")
_NORMAL = {"Frente": (0, -1, 0), "Trás": (0, 1, 0), "Esquerda": (-1, 0, 0),
           "Direita": (1, 0, 0), "Topo": (0, 0, 1), "Base": (0, 0, -1)}
_POR_NORMAL = {v: k for k, v in _NORMAL.items()}
_AZ = {"Frente": -90.0, "Trás": 90.0, "Esquerda": 180.0, "Direita": 0.0}
_OPOSTAS = ({"Frente", "Trás"}, {"Esquerda", "Direita"}, {"Topo", "Base"})
_COR = {"Topo": "#f6f8fa", "Frente": "#e6ebf1", "Direita": "#dbe2ea",
        "Esquerda": "#dbe2ea", "Trás": "#d0d8e2", "Base": "#c6cfda"}
_TAM, _META, _LIMIAR_PX = 120, 28.0, 4  # lado do widget, meia aresta do cubo, limiar de arrasto
_CASINHA = QRectF(4, 4, 18, 18)


def _chave(nomes):
    return "+".join(sorted(nomes, key=FACES_PT.index))


def orientacao_preset(chave):
    """(az, el) em graus para a chave de preset ('Frente+Direita+Topo'); ValueError se invalida."""
    partes = chave.split("+")
    if (not all(p in FACES_PT for p in partes) or _chave(partes) != chave
            or len(set(partes)) != len(partes) or any(o <= set(partes) for o in _OPOSTAS)):
        raise ValueError(f"preset invalido: {chave!r}")
    lado = [p for p in partes if p in _AZ]
    vert = [p for p in partes if p not in _AZ]
    if lado:
        x = sum(math.cos(math.radians(_AZ[p])) for p in lado)
        y = sum(math.sin(math.radians(_AZ[p])) for p in lado)
        az = math.degrees(math.atan2(y, x))
    else:
        az = -90.0  # Topo/Base puros: Frente fica embaixo
    el = 0.0
    if vert:
        el = (89.0 if not lado else 45.0 if len(lado) == 2 else 44.5) * (1 if vert[0] == "Topo" else -1)
    return az, el


def _eixos(camera):
    az, el = math.radians(camera[0]), math.radians(camera[1])
    c = (math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el))
    r = (-math.sin(az), math.cos(az), 0.0)
    u = (-math.sin(el) * math.cos(az), -math.sin(el) * math.sin(az), math.cos(el))
    return c, r, u


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


class CuboDeVistas(QWidget):
    orientacao_escolhida = Signal(float, float)
    orbita_arrastada = Signal(float, float)
    vista_inicial_mudou = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(_TAM, _TAM)
        self._camera = (-45.0, 30.0)
        self._inicial = (-45.0, 30.0)
        self._press = None  # (posicao inicial, ultima posicao, regiao, arrastando)

    def sizeHint(self):
        return QSize(_TAM, _TAM)

    def sincronizar_camera(self, az, el):
        self._camera = (float(az), float(el))
        self.update()

    def vista_inicial(self):
        return self._inicial

    def definir_vista_inicial(self, az, el):
        self._inicial = (float(az), float(el))

    def redefinir_vista_inicial(self, az, el):
        self.definir_vista_inicial(az, el)
        self.vista_inicial_mudou.emit(*self._inicial)

    def ir_para_vista_inicial(self):
        self.orientacao_escolhida.emit(*self._inicial)

    def _faces_visiveis(self):
        """Por face visivel: (nome, origem(x,y), eixo A, eixo B, vizinhas por eixo); cubo ortografico."""
        c, r, u = _eixos(self._camera)
        cx = cy = _TAM / 2
        saida = []
        for nome, n in _NORMAL.items():
            if _dot(n, c) <= 1e-9:
                continue
            ab = [e for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1)) if _dot(e, n) == 0]
            tela = lambda p: (cx + _META * _dot(p, r), cy - _META * _dot(p, u))
            o = tela(n)
            eixos = [(tela(e)[0] - cx, tela(e)[1] - cy) for e in ab]
            viz = [(_POR_NORMAL[e], _POR_NORMAL[tuple(-k for k in e)]) for e in ab]
            saida.append((nome, o, eixos[0], eixos[1], viz))
        return saida

    def regiao_em(self, x, y):
        """Chave de preset sob (x, y), 'casinha' ou None. Puro: nao emite nada."""
        if _CASINHA.contains(x, y):
            return "casinha"
        for nome, o, a, b, viz in self._faces_visiveis():
            det = a[0] * b[1] - a[1] * b[0]
            if abs(det) < 1e-6:
                continue
            dx, dy = x - o[0], y - o[1]
            s = (dx * b[1] - dy * b[0]) / det
            t = (a[0] * dy - a[1] * dx) / det
            if abs(s) > 1 or abs(t) > 1:
                continue
            nomes = {nome}
            for coord, (mais, menos) in zip((s, t), viz):
                if abs(coord) > 0.5:
                    nomes.add(mais if coord > 0 else menos)
            return _chave(nomes)
        return None

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            p = ev.position()
            self._press = (p, p, self.regiao_em(p.x(), p.y()), False)

    def mouseMoveEvent(self, ev):
        if self._press is None:
            return
        ini, ult, regiao, arrasto = self._press
        p = ev.position()
        d = p - ini
        if not arrasto and math.hypot(d.x(), d.y()) < _LIMIAR_PX:
            return
        self._press = (ini, p, regiao, True)
        self.orbita_arrastada.emit(p.x() - ult.x(), p.y() - ult.y())

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton or self._press is None:
            return
        _, _, regiao, arrasto = self._press
        self._press = None
        p = ev.position()
        if arrasto or regiao is None or regiao != self.regiao_em(p.x(), p.y()):
            return
        if regiao == "casinha":
            self.ir_para_vista_inicial()
        else:
            self.orientacao_escolhida.emit(*orientacao_preset(regiao))

    def contextMenuEvent(self, ev):
        menu = QMenu(self)
        menu.addAction("Redefinir vista inicial").triggered.connect(
            lambda: self.redefinir_vista_inicial(*self._camera))
        menu.exec(ev.globalPos())

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#8a97a8"), 1))
        for nome, o, a, b, _ in self._faces_visiveis():
            quad = QPolygonF([QPointF(o[0] + s * a[0] + t * b[0], o[1] + s * a[1] + t * b[1])
                              for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            p.setBrush(QColor(_COR[nome]))
            p.drawPolygon(quad)
            if abs(a[0] * b[1] - a[1] * b[0]) * 4 > 400:  # so rotula face larga o bastante
                p.setPen(QColor("#2b3544"))
                p.drawText(quad.boundingRect(), Qt.AlignCenter, nome)
                p.setPen(QPen(QColor("#8a97a8"), 1))
        p.setBrush(QColor("#f6f8fa"))
        r = _CASINHA
        p.drawPolygon(QPolygonF([QPointF(r.left() + 2, r.bottom() - 2), QPointF(r.left() + 2, r.center().y()),
                                 r.center() - QPointF(0, r.height() / 2 - 2), QPointF(r.right() - 2, r.center().y()),
                                 QPointF(r.right() - 2, r.bottom() - 2)]))
        p.end()
