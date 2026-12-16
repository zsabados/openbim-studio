# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C6, parte b: coordenadas, zoom, arrasto, enquadrar, comandos de desenho e imports.

API fixada em docs/state/reports/F2-V2D/C6-api-oraculo.md. Hoje falha na coleta (ImportError:
openbim_app.planta2d.vista nao existe). Sem pixel exato: o desenho e inspecionado por comandos_desenho().
"""
import os
import subprocess
import sys

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from openbim_app.planta2d.leve import CamadaLeve, Malha
from openbim_app.planta2d.vista import (
    COR_CORTE, COR_REALCE, COR_VISTA, LARGURA_CORTE, LARGURA_VISTA, MARGEM_ENQUADRAMENTO_PX,
    MPP_MAX, MPP_MIN, OPACIDADE_OUTRO_NIVEL, VistaPlanta,
)

MPP = 0.01
_T = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
               [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])


def _caixa(x0, y0, x1, y1, z0=0.0, z1=3.0, nivel="N1"):
    v = np.array([[x, y, z] for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], float)
    return Malha(v, _T, nivel)


def _camada(**pecas):
    c = CamadaLeve("N1", 1.2, (0.0, 3.0))
    c.adicionar(pecas)
    return c


def _casa():
    """Casa de 8 x 4 m: 4 paredes cortadas, laje de vista, pilar de outro nivel e uma peca provisoria."""
    return _camada(
        parede_n=_caixa(-4.0, 2.0, 4.0, 2.2),
        parede_s=_caixa(-4.0, -2.2, 4.0, -2.0),
        parede_l=_caixa(-4.0, -2.0, -3.8, 2.0),
        parede_o=_caixa(3.8, -2.0, 4.0, 2.0),
        laje=_caixa(-4.0, -2.0, 4.0, 2.0, z1=1.0),
        pilar_outro=_caixa(-0.5, -0.5, -0.3, -0.3, z0=0.5, z1=2.0, nivel="N0"),
        prov=Malha(None, None, "N1", (-1.0, -1.0, 0.0, 1.0, 1.0, 3.0)),
    )


def _vazia():
    return CamadaLeve("N1", 1.2, (0.0, 3.0))


def _q(vista, x, y):
    px, py = vista.mundo_para_tela(x, y)
    return QPoint(round(px), round(py))


def _roda(vista, ponto, delta):
    ev = QWheelEvent(QPointF(ponto), QPointF(vista.mapToGlobal(ponto)), QPoint(0, 0), QPoint(0, delta),
                     Qt.NoButton, Qt.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(vista, ev)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def criar(qapp):
    feitas = []

    def _criar(camada, centro=(0.0, 0.0), mpp=MPP, w=800, h=600):
        v = VistaPlanta(camada)
        v.setFixedSize(w, h)
        v.definir_vista(centro, mpp)
        v.show()
        QApplication.processEvents()
        feitas.append(v)
        return v

    yield _criar
    for v in feitas:
        v.close()
        v.deleteLater()
    QApplication.processEvents()


def _pontos(vista):
    for g in vista.camada.guids():
        x0, y0, x1, y1 = vista.camada.peca(g).caixa
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            yield vista.mundo_para_tela(x, y)


def _por_tipo(vista, tipo):
    return [c for c in vista.comandos_desenho() if c.tipo == tipo]


# ---------- coordenadas ----------

def test_coordenadas_ida_e_volta_e_centro(criar):
    v = criar(_vazia(), centro=(1.5, -2.0), mpp=0.02)
    assert v.metros_por_px() == pytest.approx(0.02)
    assert v.mundo_para_tela(1.5, -2.0) == pytest.approx((400.0, 300.0))
    assert v.tela_para_mundo(400.0, 300.0) == pytest.approx((1.5, -2.0))
    for x, y in ((0.0, 0.0), (-3.3, 2.7), (7.25, -1.125)):
        px, py = v.mundo_para_tela(x, y)
        assert v.tela_para_mundo(px, py) == pytest.approx((x, y), abs=1e-9)
    assert v.mundo_para_tela(1.5, 1.8)[1] < 300.0  # y do mundo para cima


def test_definir_vista_limita_o_zoom(criar):
    v = criar(_vazia())
    v.definir_vista((0.0, 0.0), 1e-9)
    assert v.metros_por_px() == pytest.approx(MPP_MIN)
    v.definir_vista((0.0, 0.0), 1e9)
    assert v.metros_por_px() == pytest.approx(MPP_MAX)


# ---------- roda, arrasto, enquadrar ----------

def test_roda_faz_zoom_mantendo_o_ponto_sob_o_cursor(criar):
    v = criar(_casa(), mpp=0.02)
    p = QPoint(250, 180)
    mundo = v.tela_para_mundo(p.x(), p.y())
    for _ in range(3):
        antes = v.metros_por_px()
        _roda(v, p, 120)
        assert v.metros_por_px() == pytest.approx(antes / 1.25, rel=1e-9)
        x, y = v.tela_para_mundo(p.x(), p.y())
        assert np.hypot(x - mundo[0], y - mundo[1]) / v.metros_por_px() <= 1.0


def test_zoom_extremo_satura_sem_quebrar(criar):
    v = criar(_casa())
    p = QPoint(400, 300)
    for _ in range(60):
        _roda(v, p, 120)
    assert v.metros_por_px() == pytest.approx(MPP_MIN)
    for _ in range(120):
        _roda(v, p, -120)
    assert v.metros_por_px() == pytest.approx(MPP_MAX)
    v.enquadrar()  # volta a um enquadramento valido
    assert MPP_MIN < v.metros_por_px() < MPP_MAX


def test_botao_do_meio_arrasta_sem_selecionar(criar):
    v = criar(_casa())
    selecao = []
    v.selecao_pedida.connect(selecao.append)
    p0, p1 = QPoint(300, 300), QPoint(400, 250)
    mundo = v.tela_para_mundo(p0.x(), p0.y())
    QTest.mousePress(v, Qt.MiddleButton, Qt.NoModifier, p0)
    QTest.mouseMove(v, p1)
    QTest.mouseRelease(v, Qt.MiddleButton, Qt.NoModifier, p1)
    x, y = v.mundo_para_tela(*mundo)
    assert np.hypot(x - p1.x(), y - p1.y()) <= 1.0
    assert v.centro() == pytest.approx((-1.0, -0.5))
    assert selecao == []


def test_enquadrar_casa_usa_a_area_com_margem(criar):
    v = criar(_casa())
    v.aplicar_zoom(4.0, (10, 10))  # suja a vista antes
    v.enquadrar()
    pts = list(_pontos(v))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    m = MARGEM_ENQUADRAMENTO_PX
    assert min(xs) >= m - 1 and max(xs) <= v.width() - m + 1
    assert min(ys) >= m - 1 and max(ys) <= v.height() - m + 1
    assert max(xs) - min(xs) == pytest.approx(v.width() - 2 * m, abs=1.0)  # largura domina


def test_enquadrar_planta_vazia_nao_muda_a_vista(criar):
    v = criar(_vazia(), centro=(1.0, 2.0), mpp=0.02)
    v.enquadrar()
    assert v.centro() == pytest.approx((1.0, 2.0))
    assert v.metros_por_px() == pytest.approx(0.02)


def test_vista_mudou_em_zoom_arrasto_enquadrar_e_definir(criar):
    v = criar(_casa())
    marcas = []
    v.vista_mudou.connect(lambda: marcas.append(1))
    v.aplicar_zoom(2.0, (400, 300))
    v.arrastar(10.0, -5.0)
    v.enquadrar()
    v.definir_vista((0.0, 0.0), MPP)
    assert len(marcas) == 4


# ---------- comandos de desenho ----------

def test_comandos_corte_e_vista_cores_e_larguras(criar):
    v = criar(_casa())
    v.enquadrar()
    corte, vista = _por_tipo(v, "corte"), _por_tipo(v, "vista")
    assert corte and vista
    for c in corte:
        assert (c.cor, c.largura) == (COR_CORTE, LARGURA_CORTE)
        assert len(c.pontos) == 2 and c.guid in v.camada.guids()
    for c in vista:
        assert (c.cor, c.largura) == (COR_VISTA, LARGURA_VISTA)
        assert len(c.pontos) == 2 and c.guid in v.camada.guids()
    for px, py in (p for c in corte + vista for p in c.pontos):
        assert 0 <= px <= v.width() and 0 <= py <= v.height()


def test_comandos_outro_nivel_esmaecido_40(criar):
    v = criar(_casa())
    outro = [c for c in v.comandos_desenho() if c.guid == "pilar_outro"]
    assert outro and all(c.opacidade == pytest.approx(OPACIDADE_OUTRO_NIVEL) for c in outro)
    aqui = [c for c in v.comandos_desenho() if c.guid == "parede_n"]
    assert aqui and all(c.opacidade == pytest.approx(1.0) for c in aqui)


def test_comandos_provisoria_tracejada(criar):
    v = criar(_casa())
    prov = [c for c in v.comandos_desenho() if c.guid == "prov"]
    assert prov and all(c.tracejado is True for c in prov)
    assert all(c.tracejado is False for c in v.comandos_desenho() if c.guid == "parede_n")


def test_comandos_realce_preselecao_e_selecao(criar):
    v = criar(_casa())
    v.definir_preselecao("parede_s")
    v.definir_selecao(("parede_n",))
    preselecao, selecao = _por_tipo(v, "preselecao"), _por_tipo(v, "selecao")
    assert preselecao and {c.guid for c in preselecao} == {"parede_s"}
    assert selecao and {c.guid for c in selecao} == {"parede_n"}
    assert all(c.cor == COR_REALCE for c in preselecao + selecao)
    v.definir_preselecao(None)
    v.definir_selecao(())
    assert _por_tipo(v, "preselecao") == [] and _por_tipo(v, "selecao") == []


def test_selecao_de_guid_ausente_fica_no_estado_e_nao_desenha(criar):
    v = criar(_casa())
    v.definir_selecao(("parede_n", "fantasma"))
    assert v.selecionados() == ("parede_n", "fantasma")
    assert {c.guid for c in _por_tipo(v, "selecao")} == {"parede_n"}


def test_planta_vazia_desenha_e_clica_no_vazio(criar):
    v = criar(_vazia())
    assert v.comandos_desenho() == ()
    assert not v.grab().isNull() and v.grab().size() == v.size()
    selecao = []
    v.selecao_pedida.connect(selecao.append)
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, QPoint(100, 100))
    assert selecao == [()]


# ---------- imports e classe ----------

def test_paint_event_proprio_e_subclasse_de_qwidget():
    assert issubclass(VistaPlanta, QWidget)
    assert VistaPlanta.paintEvent is not QWidget.paintEvent


def test_import_da_vista_nao_puxa_main_window_nem_geom():
    code = ("import sys, openbim_app.planta2d.vista; "
            "bad=[m for m in ('openbim_app.main_window','ifcopenshell.geom') if m in sys.modules]; "
            "assert not bad, bad")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": os.pathsep.join(sys.path)}  # guarda: o subprocesso acha openbim_app como o pytest acha
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
