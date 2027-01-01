# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cubo de vistas: presets de orientacao (26) e widget que gira com a camera.

Convencao (camera_3d.py): posicao = alvo + d*(cos el cos az, cos el sin az, sin el), Z para cima.
Frente = camera em -Y (az -90), Direita +X (0), Trás +Y (90), Esquerda -X (180), Topo el +89, Base el -89.
"""
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from openbim_app.tema import FONTE_MONO, FONTE_TEXTO, MenuV4

FACES_PT = ("Frente", "Trás", "Esquerda", "Direita", "Topo", "Base")
_NORMAL = {"Frente": (0, -1, 0), "Trás": (0, 1, 0), "Esquerda": (-1, 0, 0),
           "Direita": (1, 0, 0), "Topo": (0, 0, 1), "Base": (0, 0, -1)}
_POR_NORMAL = {v: k for k, v in _NORMAL.items()}
_AZ = {"Frente": -90.0, "Trás": 90.0, "Esquerda": 180.0, "Direita": 0.0}
_OPOSTAS = ({"Frente", "Trás"}, {"Esquerda", "Direita"}, {"Topo", "Base"})
_COR = {"Topo": "#FFFFFF", "Frente": "#FAFAFA", "Direita": "#FAFAFA",
        "Esquerda": "#F5F5F5", "Trás": "#F5F5F5", "Base": "#EFEFEF"}
_ROTULO = {"Topo": "TOPO", "Base": "BASE", "Frente": "FRENTE",
           "Trás": "TRÁS", "Esquerda": "ESQ.", "Direita": "DIR."}
_EIXOS_TEXTO = {
    "Topo": ((1, 0, 0), (0, -1, 0)),
    "Base": ((1, 0, 0), (0, 1, 0)),
    "Frente": ((1, 0, 0), (0, 0, -1)),
    "Direita": ((0, 1, 0), (0, 0, -1)),
    "Trás": ((-1, 0, 0), (0, 0, -1)),
    "Esquerda": ((0, -1, 0), (0, 0, -1)),
}
_CARDEAIS = (("N", (0.0, 1.0), True), ("L", (1.0, 0.0), False),
             ("S", (0.0, -1.0), False), ("O", (-1.0, 0.0), False))
_TAM, _META, _LIMIAR_PX = 120, 28.0, 4  # lado do widget, meia aresta do cubo, limiar de arrasto
_CASINHA = QRectF(4, 4, 18, 18)
_ANEL_R, _ANEL_IN, _ANEL_Z = 52.0, 41.0, -29.0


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
        self.setMouseTracking(True)
        self.setFixedSize(_TAM, _TAM)
        self._camera = (-45.0, 30.0)
        self._inicial = (-45.0, 30.0)
        self._press = None  # (posicao inicial, ultima posicao, regiao, arrastando)
        self._hover = None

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
        p = ev.position()
        if self._press is None:
            novo = self.regiao_em(p.x(), p.y())
            if novo != self._hover:
                self._hover = novo
                self.update()
            return
        ini, ult, regiao, arrasto = self._press
        d = p - ini
        if not arrasto and math.hypot(d.x(), d.y()) < _LIMIAR_PX:
            return
        if self._hover is not None:
            self._hover = None
            self.update()
        self._press = (ini, p, regiao, True)
        self.orbita_arrastada.emit(p.x() - ult.x(), p.y() - ult.y())

    def leaveEvent(self, _ev):
        if self._hover is not None:
            self._hover = None
            self.update()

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
        menu = MenuV4(self)
        menu.addAction("Redefinir vista inicial").triggered.connect(
            lambda: self.redefinir_vista_inicial(*self._camera))
        menu.exec(ev.globalPos())

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        c, r, u = _eixos(self._camera)
        cx = cy = _TAM / 2.0
        proj = lambda pt: QPointF(cx + _dot(pt, r), cy - _dot(pt, u))

        # Anel de bussola na base do cubo (N, L, S, O)
        passos = 64
        pts_ext, pts_int = [], []
        for i in range(passos):
            ang = 2.0 * math.pi * i / passos
            ca, sa = math.cos(ang), math.sin(ang)
            pts_ext.append(proj((_ANEL_R * ca, _ANEL_R * sa, _ANEL_Z)))
            pts_int.append(proj((_ANEL_IN * ca, _ANEL_IN * sa, _ANEL_Z)))
        anel, furo = QPainterPath(), QPainterPath()
        anel.addPolygon(QPolygonF(pts_ext))
        anel.closeSubpath()
        furo.addPolygon(QPolygonF(pts_int))
        furo.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(250, 250, 250, 230))
        p.drawPath(anel.subtracted(furo))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#E6E6E6"), 1))
        p.drawPolygon(QPolygonF(pts_ext))

        f_card = QFont(FONTE_MONO)
        f_card.setPixelSize(8)
        f_card.setWeight(QFont.Bold)
        cardeais = sorted(
            ((_dot((_ANEL_R * dx, _ANEL_R * dy, _ANEL_Z), c), letra,
              proj((_ANEL_R * dx, _ANEL_R * dy, _ANEL_Z)), norte)
             for letra, (dx, dy), norte in _CARDEAIS),
            key=lambda it: it[0],
        )

        def _pintar_cardeal(letra, pt2, norte):
            raio = 6.2 if norte else 5.8
            p.setBrush(QColor("#FFFFFF"))
            p.setPen(QPen(QColor("#0D99FF" if norte else "#E6E6E6"), 1.2 if norte else 1.0))
            p.drawEllipse(pt2, raio, raio)
            p.setFont(f_card)
            p.setPen(QColor("#0D99FF" if norte else "#8C8C8C"))
            p.drawText(QRectF(pt2.x() - 8, pt2.y() - 8, 16, 16), Qt.AlignCenter, letra)

        for z, letra, pt2, norte in cardeais:
            if z < 0:
                _pintar_cardeal(letra, pt2, norte)

        # Faces do cubo, face ativa e hover
        ativa = next((nome for nome, n in _NORMAL.items() if _dot(n, c) > 0.995), None)
        hover_partes = set(self._hover.split("+")) if self._hover and self._hover != "casinha" else set()
        f_face = QFont(FONTE_TEXTO)
        f_face.setPixelSize(8)
        f_face.setWeight(QFont.DemiBold)
        f_face.setLetterSpacing(QFont.AbsoluteSpacing, 0.5)
        destaques = []

        for nome, o, a, b, viz in self._faces_visiveis():
            quad = QPolygonF([QPointF(o[0] + s * a[0] + t * b[0], o[1] + s * a[1] + t * b[1])
                              for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            e_ativa, e_hover = nome == ativa, nome == self._hover and nome != ativa
            if e_ativa:
                bg, borda_c, txt_c, larg = "#0D99FF", "#0B7FD4", "#FFFFFF", 1.2
            elif e_hover:
                bg, borda_c, txt_c, larg = "#E8F5FF", "#0D99FF", "#0B7FD4", 1.2
            else:
                bg, borda_c, txt_c, larg = _COR[nome], "#DCDCDC", "#595959", 1.0
            p.setBrush(QColor(bg))
            p.setPen(QPen(QColor(borda_c), larg, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolygon(quad)
            if e_ativa or e_hover:
                destaques.append((quad, borda_c, larg))
            elif len(hover_partes) > 1 and nome in hover_partes:
                (s0, s1), (t0, t1) = [
                    (0.5, 1.0) if m in hover_partes else (-1.0, -0.5) if n_ in hover_partes else (-0.5, 0.5)
                    for m, n_ in viz
                ]
                sub_q = QPolygonF([QPointF(o[0] + s * a[0] + t * b[0], o[1] + s * a[1] + t * b[1])
                                   for s, t in ((s0, t0), (s1, t0), (s1, t1), (s0, t1))])
                p.setBrush(QColor("#E8F5FF"))
                p.setPen(Qt.NoPen)
                p.drawPolygon(sub_q)
                destaques.append((sub_q, "#0D99FF", 1.1))
            if abs(a[0] * b[1] - a[1] * b[0]) * 4 > 400:  # so rotula face larga o bastante
                eu, ev = _EIXOS_TEXTO[nome]
                ux, uy = _META * _dot(eu, r), -_META * _dot(eu, u)
                vx, vy = _META * _dot(ev, r), -_META * _dot(ev, u)
                p.save()
                p.setTransform(QTransform(ux / _META, uy / _META, vx / _META, vy / _META, o[0], o[1]), True)
                p.setFont(f_face)
                p.setPen(QColor(txt_c))
                p.drawText(QRectF(-_META, -_META, 2 * _META, 2 * _META), Qt.AlignCenter, _ROTULO[nome])
                p.restore()

        for quad, borda_c, larg in destaques:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(borda_c), larg, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolygon(quad)

        for z, letra, pt2, norte in cardeais:
            if z >= 0:
                _pintar_cardeal(letra, pt2, norte)

        # Botao Home (_CASINHA)
        r = _CASINHA
        hover_casa = self._hover == "casinha"
        p.setBrush(QColor("#E8F5FF" if hover_casa else "#FFFFFF"))
        p.setPen(QPen(QColor("#0D99FF" if hover_casa else "#DCDCDC"), 1.2 if hover_casa else 1.0))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 5.0, 5.0)
        ic = r.adjusted(3.5, 3.5, -3.5, -3.5)
        sx, sy = ic.width() / 16.0, ic.height() / 16.0
        pt = lambda vx, vy: QPointF(ic.left() + vx * sx, ic.top() + vy * sy)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#0B7FD4" if hover_casa else "#595959"), 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(QPolygonF([pt(2.2, 7.0), pt(8.0, 2.2), pt(13.8, 7.0)]))
        p.drawPolyline(QPolygonF([pt(3.6, 6.0), pt(3.6, 13.4), pt(12.4, 13.4), pt(12.4, 6.0)]))
        p.drawPolyline(QPolygonF([pt(6.6, 13.4), pt(6.6, 9.5), pt(9.4, 9.5), pt(9.4, 13.4)]))
        p.end()
