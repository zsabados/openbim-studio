# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP C1: a pintura em lote sai igual, pixel a pixel (tolerancia 0), ao laco de uma linha por vez."""
import numpy as np
import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication

from openbim_app.planta2d import completo, leve
from openbim_app.planta2d.vista import VistaPlanta


def _caixa(x, y, dx, dy, z0, z1, nivel="t", **extra):
    v = np.array([(x + i * dx, y + j * dy, z) for z in (z0, z1) for j in (0, 1) for i in (0, 1)], float)
    q = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    t = np.array([tri for a, b, c, d in q for tri in ((a, b, c), (a, c, d))])
    return leve.Malha(v, t, nivel, (x, y, z0, x + dx, y + dy, z1), **extra)


def _referencia(w):
    """O laco antigo do paintEvent, sobre os mesmos comandos."""
    im = QImage(w.size(), QImage.Format_RGB32)
    pt = QPainter(im)
    pt.setRenderHint(QPainter.Antialiasing)
    pt.fillRect(im.rect(), Qt.white)
    for c in w.comandos_desenho():
        pt.setOpacity(c.opacidade)
        a, b = QPointF(*c.pontos[0]), QPointF(*c.pontos[1])
        ponto = c.tipo == "hachura" and a == b
        pt.setPen(QPen(QColor(c.cor), max(c.largura, 1.5) if ponto else c.largura,
                       Qt.DashLine if c.tracejado else Qt.SolidLine, Qt.RoundCap if ponto else Qt.SquareCap))
        if c.tipo == "caixa":
            pt.drawRect(QRectF(a, b).normalized())
        elif ponto:
            pt.drawPoint(a)
        else:
            pt.drawLine(a, b)
    pt.end()
    return im


def _conferir(w, passo):
    for centro, mpp in (((4.0, 2.0), 0.02), ((0.1, 0.05), 0.002), ((5.3, 1.7), 0.0071), ((4.0, 2.0), 0.1), ((4.013, 2.007), 0.0537)):
        w.definir_vista(centro, mpp)
        tela = w.grab().toImage().convertToFormat(QImage.Format_RGB32)
        ref = _referencia(w)
        assert tela == ref, f"{passo} em {centro} {mpp}"
        assert ref.pixelColor(0, 0).isValid()


@pytest.fixture
def vista():
    app = QApplication.instance() or QApplication([])
    cam = leve.CamadaLeve("t", 1.0, (0.0, 3.0), niveis_referencia=("b",))
    cam.adicionar({"w1": _caixa(0, 0, 8, 0.2, 0, 3), "w2": _caixa(0, 0.2, 0.2, 4, 0, 3),
                   "piso": _caixa(0.2, 0.2, 7, 3.8, -0.2, 0.0, eh_piso=True),
                   "viga": _caixa(0, 2, 8, 0.15, 2.5, 3.0, eh_viga=True),
                   "baixo": _caixa(1, 1, 1, 1, -3, -2.5, nivel="b")},
                  materiais={"w1": ("Concreto", "IfcWall"), "w2": ("Terra", "IfcWall")})
    pontos = np.array([(x, 0.1, x, 0.1) for x in np.arange(3.0, 4.0, 0.1)] + [(3.0, 0.0, 4.0, 0.2)])
    cam._p["w1"]["hachura"] = np.vstack([cam._p["w1"]["hachura"], pontos])
    cam.trocar_provisoria("prov", [(5, 3, 7, 3), (7, 3, 7, 4)])
    w = VistaPlanta(cam)
    w.resize(640, 480)
    yield w
    w.deleteLater()
    app.processEvents()


def test_pintura_em_lote_igual_apos_cada_mudanca(vista):
    w, cam = vista, vista.camada
    assert {c.tracejado for c in w.comandos_desenho()} == {False, True}
    _conferir(w, "base")
    w.definir_selecao(("w1", "piso"))
    w.definir_preselecao("w2")
    w._caixa = (500.0, 300.0, 100.0, 100.0)
    _conferir(w, "realces e caixa")
    w.definir_escondidos(("w2",))
    _conferir(w, "esconder")
    w.definir_escondidos(())
    w.definir_unioes([frozenset({"w1", "w2"})])
    _conferir(w, "unioes")
    antes = w._blocos_de["piso"]
    cam.transladar(["viga"], (0.0, 0.5))
    _conferir(w, "mover")
    assert w._blocos_de["piso"] is antes  # so a peca editada se refaz
    cam.remover(["prov"])
    _conferir(w, "remover")
    linha = np.array([(0.0, 3.0), (6.0, 3.5)])
    w.definir_completo({"w1": completo.Grupo("w1", "IfcWall", (linha,), (linha + 0.3,), (linha + 0.6,), (0, 0, 6, 4))})
    _conferir(w, "completo")
    w.definir_completo({})
    _conferir(w, "sem completo")
