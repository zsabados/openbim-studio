# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N4d (parte 1/2): N3, N4b e N4c.1 (distantes, fechar, selecao, voo, mouse tracking e foco no clique).

Cobre N3.1, N3.2, N3.3, N4b.1, N4b.2, N4b.3, N4c.1 e os mutantes M-N3-4, M-N3-8, M-N3-9, M-N3-10,
M-N4b-1, M-N4b-6 e M-N4c-1. Fora do alcance: N3.4 e N4c.4.
Premissas: na carga multi-lote (AdaptadorCarga), o enquadramento parcial antes do ResumoCarga nao abre QMessageBox
interativo de distantes (so pergunta ao concluir a carga, com todas as caixas); dt do voo tem teto de 0.1 s.
"""
import dataclasses
import importlib
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QPushButton, QWidget

from openbim_app.camera_3d import EstadoCamera, analisar_elementos_distantes, enquadrar_caixa
from openbim_app.localidade import criar_aplicacao
from openbim_app.main_window import MainWindow
from openbim_app.navegacao_3d import girar_olhar_voar
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi import adaptador as mod_adaptador
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga

GA, GB, GC, GD, GP = "A" * 22, "B" * 22, "C" * 22, "D" * 22, "P" * 22
CAIXAS = {GA: ((0, 0, 0), (10, 10, 3)), GB: ((30, 0, 0), (40, 10, 3)), GC: ((2000, 0, 0), (2010, 10, 3)),
          GD: ((0, 50, 0), (10, 60, 3)), GP: ((-500, -500, 0), (500, 500, 3))}
AN3 = analisar_elementos_distantes(np.array([CAIXAS[g][0] for g in (GA, GB, GC)], float),
                                   np.array([CAIXAS[g][1] for g in (GA, GB, GC)], float))
AN4 = analisar_elementos_distantes(np.array([CAIXAS[g][0] for g in (GA, GB, GC, GD)], float),
                                   np.array([CAIXAS[g][1] for g in (GA, GB, GC, GD)], float))
CAM0 = EstadoCamera(alvo=(5.0, 5.0, 1.5), distancia=60.0, azimute=-90.0, elevacao=30.0)
CEU = EstadoCamera(alvo=(5.0, 5.0, 100.0), distancia=10.0, azimute=-90.0, elevacao=-30.0)
DEST = EstadoCamera(alvo=(35.0, 5.0, 1.5), distancia=20.0, azimute=10.0, elevacao=45.0)
NB, SEM, L, R = Qt.NoButton, Qt.NoModifier, Qt.LeftButton, Qt.RightButton
JANELAS = []


def _mod(): return importlib.import_module("openbim_app.viewport.painel_3d")  # noqa: E704
def K(letra): return Qt.Key(ord(letra))  # noqa: E704
def timers16(p): return [t for t in p.findChildren(QTimer) if t.isActive() and t.interval() == 16]  # noqa: E704
def boxes(): return [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]  # noqa: E704
def rodar(app, seg=0.03): esperar(app, lambda: False, seg)  # noqa: E704
def limpar_fila(app): app.sendPostedEvents(None, QEvent.DeferredDelete), app.processEvents()  # noqa: E704


def esperar(app, cond, seg=2.5):
    fim = time.monotonic() + seg
    while not cond() and time.monotonic() < fim:
        app.processEvents(), time.sleep(0.002)
    return cond()


def vigiar_menus(parent=None):
    """Fecha QMenu bloqueante (exec) assim que abrir e registra na lista retornada."""
    vistos, t = [], QTimer(parent)
    t.setInterval(5)
    t.timeout.connect(lambda: (vistos.append(1), p.close()) if isinstance(p := QApplication.activePopupWidget(), QMenu) else None)
    t.start()
    return vistos, t


def lote(guids=(GA, GB)):
    v, o = np.zeros(3 * len(guids), dtype=DTYPE_VERTICE), np.zeros(len(guids), dtype=DTYPE_OBJETO)
    for i, g in enumerate(guids):
        mn, mx = CAIXAS[g]
        v["pos"][3 * i:3 * i + 3] = [mn, (mx[0], mn[1], mx[2]), (mn[0], mx[1], mx[2])]
        o[i] = (10 + i, g.encode(), 3 * i, 3, 3 * i, 3, mn, mx)
    return LoteMalha(0, v, np.arange(3 * len(guids), dtype=np.uint32), o, np.zeros(3, np.float64), 1, 1)


def enquadrado(p, antes, mn, mx):
    cam = p.estado_camera()
    esp = enquadrar_caixa(dataclasses.replace(antes, proporcao=cam.proporcao, fov=cam.fov), mn, mx)
    return np.allclose(cam.alvo, esp.alvo, atol=1e-5) and abs(cam.distancia - esp.distancia) <= 1e-5 * max(1.0, esp.distancia)


def canto_transparente(cv):
    return next(c for c in ((cv.width() - 3, cv.height() - 3), (3, cv.height() - 3), (cv.width() - 3, 3)) if cv.regiao_em(*c) is None)


class CenaFalsa:
    """Imita obimcore.Cena com QWidget + QWindow filha visivel (sem createWindowContainer para evitar segfault em offscreen)."""
    criadas = []

    def __init__(self, gl):
        self.w, self._host = QWidget(), QWindow()
        self._host.resize(200, 200), self._host.show()
        JANELAS.append(j := QWindow(self._host))
        j.resize(200, 200), j.show()
        self.cam = {"alvo": (0.0, 0.0, 0.0), "distancia": 3.2, "azimute": -45.0, "elevacao": 30.0}
        self.chamadas, self.historico, self.lotes, self.pronto, self.resposta = [], [], [], True, None
        CenaFalsa.criadas.append(self)

    def viewport_ptr(self): return shiboken6.getCppPointer(self.w)[0]  # noqa: E704
    def adicionar_lote(self, lt): return self.lotes.append(lt) or len(self.lotes)  # noqa: E704
    def estatisticas(self): return {}  # noqa: E704
    def relogio(self): return []  # noqa: E704

    def definir_camera(self, alvo=None, distancia=None, azimute=None, elevacao=None):
        for k, v in zip(("alvo", "distancia", "azimute", "elevacao"), (alvo, distancia, azimute, elevacao)):
            if v is not None:
                self.cam[k] = tuple(float(x) for x in v) if k == "alvo" else float(v)
        self.historico.append(dict(self.cam))

    def selecionar(self, x, y):
        if not self.pronto or x < 0 or y < 0 or x >= self.w.width() or y >= self.w.height():
            raise ValueError("fora da janela")
        return self.resposta

    def __getattr__(self, nome):
        if nome not in ("iniciar", "parar", "limpar", "enquadrar", "parar_animacao"):
            raise AttributeError(nome)
        return lambda *a, **k: self.chamadas.append(nome)


def ligar_obimcore(monkeypatch):
    m = _mod()
    monkeypatch.setattr(m, "_nome_plataforma", lambda: "xcb")
    monkeypatch.setattr(m, "_carregar_obimcore", lambda: SimpleNamespace(Cena=CenaFalsa, agora=lambda: 0.0))

def limpar_raizes(app, raizes):
    for b in list(boxes()):
        b.close()
    for w in reversed(raizes):
        if shiboken6.isValid(w):
            v = getattr(w, "viewport_3d", w if hasattr(w, "fechar") else None)
            if v is not None and shiboken6.isValid(v):
                v.fechar()
            topo = w.window()
            topo.close()
            if shiboken6.isValid(topo):
                shiboken6.delete(topo)
    for c in CenaFalsa.criadas:
        if shiboken6.isValid(c._host):
            shiboken6.delete(c._host)
    CenaFalsa.criadas.clear(), JANELAS.clear(), limpar_fila(app)


def novo_painel(app, registrar, lotes=((GA, GB),), cam=CAM0):
    p = registrar(_mod().PainelViewport3D())
    p.resize(400, 300), p.show()
    for g in lotes:
        p.adicionar_lote(lote(g))
    rodar(app, 0.02), p.aplicar_camera(cam)
    return p

def nova_mw(app, registrar, lotes=((GA, GB),)):
    w = registrar(MainWindow())
    w.show_error_dialogs = False
    w.resize(1200, 800), w.show(), w.activateWindow()
    QTest.qWaitForWindowActive(w)
    for g in lotes:
        w.viewport_3d.adicionar_lote(lote(g))
    rodar(app, 0.02), w.viewport_3d.aplicar_camera(CAM0)
    return w


@pytest.fixture(scope="module")
def qapp(): return criar_aplicacao([])  # noqa: E704

@pytest.fixture
def excecoes(monkeypatch):
    vistas = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: vistas.append(a))
    return vistas

@pytest.fixture(params=["qrhi", "obimcore"])
def motor(request, monkeypatch):
    CenaFalsa.criadas.clear(), JANELAS.clear()
    if request.param == "obimcore":
        ligar_obimcore(monkeypatch)
    yield request.param
    CenaFalsa.criadas.clear(), JANELAS.clear()

@pytest.fixture
def ambiente(qapp):
    raizes = []
    yield lambda w: (raizes.append(w), w)[1]
    limpar_raizes(qapp, raizes)


# ---------- N3: distantes, fechar, selecao ----------

def test_n3_1a_enquadrar_tudo_repetido_sem_duplicar_nem_runtime_error(qapp, motor, ambiente, excecoes):
    p = novo_painel(qapp, ambiente, lotes=((GA, GB), (GC,)))
    antes = p.estado_camera()
    p.enquadrar_tudo(duracao_ms=0)
    assert len(boxes()) == 1
    box1 = boxes()[0]
    p.enquadrar_tudo(duracao_ms=0)  # M-N3-4: 2a chamada com dialogo visivel nao duplica
    assert boxes() == [box1]
    {b.text().replace("&", ""): b for b in box1.buttons()}["Sim"].click()
    limpar_fila(qapp)
    assert enquadrado(p, antes, *AN3.caixa_nucleo)
    p.aplicar_camera(CAM0)
    p.enquadrar_tudo(duracao_ms=0)  # N3.1a: objeto C++ anterior destruido (WA_DeleteOnClose)
    assert excecoes == [] and len(boxes()) == 1
    {b.text().replace("&", ""): b for b in boxes()[0].buttons()}["Não"].click()
    limpar_fila(qapp)
    assert enquadrado(p, CAM0, *AN3.caixa_total)
    p.enquadrar_tudo(duracao_ms=0)
    boxes()[0].reject(), limpar_fila(qapp)
    p.enquadrar_tudo(duracao_ms=0)
    assert excecoes == [] and len(boxes()) == 1


def test_n3_1b_carga_multilote_distantes_pergunta_so_no_fim(qapp, motor, ambiente, monkeypatch, excecoes):
    liberar = [False]

    class _CarregadorFaseado:
        def __init__(self, caminho, **opcoes):
            self.f1, self.f2 = [lote((GA, GB, GC))], [lote((GD,)), ResumoCarga("concluido", None, 4, 4, 4, 12, 2)]
            self.iniciar, self.aguardar = lambda: None, lambda timeout=None: True

        def cancelar(self): self.f1, self.f2 = [], []  # noqa: E704
        def obter(self, timeout=0.0): return self.f1.pop(0) if self.f1 else (self.f2.pop(0) if liberar[0] and self.f2 else None)  # noqa: E704

    monkeypatch.setattr(mod_adaptador, "CarregadorMalhas", _CarregadorFaseado)
    p = novo_painel(qapp, ambiente, lotes=())
    p.mostrar_dialogos = True
    progresso, fim = [], []
    p.carga_progresso.connect(lambda a, b: progresso.append((a, b)))
    p.carga_terminou.connect(fim.append)
    p.abrir_ifc("multilote.ifc")
    assert esperar(qapp, lambda: len(progresso) >= 1)
    rodar(qapp, 0.04)
    assert boxes() == [], "enquadramento parcial do 1o lote nao pode abrir dialogo interativo de distantes"
    assert enquadrado(p, CAM0, *AN3.caixa_nucleo), "1o lote deve enquadrar o nucleo parcial sem dialogo"
    liberar[0] = True
    assert esperar(qapp, lambda: bool(fim)) and excecoes == [] and len(boxes()) == 1
    antes = p.estado_camera()
    {b.text().replace("&", ""): b for b in boxes()[0].buttons()}["Sim"].click()
    limpar_fila(qapp)
    assert enquadrado(p, antes, *AN4.caixa_nucleo), "Sim deve enquadrar o nucleo completo dos 2 lotes (GA, GB, GD)"


def test_n3_2_fechar_encerra_dialogo_e_trava_transicao_tardia(qapp, motor, ambiente):
    p1 = novo_painel(qapp, ambiente)
    p1.transicionar_camera(DEST, duracao_ms=1000)
    assert timers16(p1)
    p1.fechar()  # M-N3-10
    cam_p1 = p1.estado_camera()
    assert not timers16(p1)
    rodar(qapp, 0.05)
    assert p1.estado_camera() == cam_p1

    p2 = novo_painel(qapp, ambiente, lotes=((GA, GB), (GC,)))
    p2.enquadrar_tudo(duracao_ms=150)
    (box,) = boxes()
    sim = {b.text().replace("&", ""): b for b in box.buttons()}["Sim"]
    cam_antes = p2.estado_camera()
    p2.fechar()
    n_hist = len(CenaFalsa.criadas[-1].historico) if motor == "obimcore" else 0
    assert not (shiboken6.isValid(box) and box.isVisible())
    if shiboken6.isValid(sim):
        sim.click()
    p2.transicionar_camera(DEST, duracao_ms=150), p2.aplicar_camera(DEST)
    rodar(qapp, 0.05)
    assert not timers16(p2) and p2.estado_camera() == cam_antes
    if motor == "obimcore":
        assert len(CenaFalsa.criadas[-1].historico) == n_hist


def test_n3_3_selecionar_em_limites_zero_nan_e_limpar(qapp, motor, ambiente):
    cam_gp = EstadoCamera(alvo=(0.0, 0.0, 1.5), distancia=50.0, azimute=-90.0, elevacao=89.0)
    p = novo_painel(qapp, ambiente, lotes=((GP,),), cam=cam_gp)
    cx, cy = p.width() / 2.0, p.height() / 2.0

    def sel_gp():
        p.aplicar_camera(cam_gp)
        if motor == "obimcore":
            CenaFalsa.criadas[-1].resposta = GP
        assert p.selecionar_em(cx, cy) == GP and p.guid_selecionado() == GP

    sel_gp(), p.aplicar_camera(CEU)
    if motor == "obimcore":
        CenaFalsa.criadas[-1].resposta = None
    assert p.selecionar_em(cx, cy) is None and p.guid_selecionado() is None  # M-N3-8
    for x, y in ((-1.0, cy), (cx, -1.0), (float(p.width()), cy), (cx, float(p.height())), (float("nan"), cy), (cx, float("inf"))):
        sel_gp()
        assert p.selecionar_em(x, y) is None and p.guid_selecionado() is None
    sel_gp()
    if motor == "obimcore":
        CenaFalsa.criadas[-1].pronto = False
        assert p.selecionar_em(cx, cy) is None and p.guid_selecionado() is None
        CenaFalsa.criadas[-1].pronto = True
        sel_gp()
    p.limpar()  # M-N3-9
    assert p.guid_selecionado() is None
    p.adicionar_lote(lote((GP,))), sel_gp()
    p.setMinimumSize(0, 0), p.resize(0, 0), p._superficies[0].resize(0, 0)
    assert p.selecionar_em(0.0, 0.0) is None and p.guid_selecionado() is None  # N3.3 (qrhi e obimcore)


# ---------- N4b e N4c.1: mouse tracking em VO, cursor/voo, teto de dt e foco no clique direito ----------

def test_n4b_1_vo_olhar_livre_pelo_caminho_real_do_qt_sem_salto(qapp, ambiente):
    w = nova_mw(qapp, ambiente)
    v, nav, sup, wh = w.viewport_3d, w.viewport_3d.navegacao, w.viewport_3d._superficies[0], w.windowHandle()
    if qapp.mouseButtons() & Qt.RightButton:  # outro teste pode terminar com o botao preso no estado global do Qt
        QTest.mouseRelease(wh, Qt.RightButton, SEM, sup.mapTo(w, QPoint(15, 15)))
    QTest.mouseClick(wh, L, SEM, sup.mapTo(w, QPoint(15, 15)))
    cam0 = v.estado_camera()
    pt1, pt2 = sup.mapTo(w, QPoint(200, 150)), sup.mapTo(w, QPoint(240, 130))
    QTest.keyClick(wh, K("V")), QTest.keyClick(wh, K("O"))
    assert nav.em_voo() and sup.hasMouseTracking()
    QTest.mouseMove(wh, pt1), qapp.processEvents()
    c1 = v.estado_camera()
    assert abs(((c1.azimute - cam0.azimute + 180) % 360) - 180) < 1e-6 and abs(c1.elevacao - cam0.elevacao) < 1e-6
    QTest.mouseMove(wh, pt2), qapp.processEvents()
    c2, esp = v.estado_camera(), girar_olhar_voar(c1, 40.0, -20.0)
    assert abs(((c2.azimute - esp.azimute + 180) % 360) - 180) < 1e-5 and abs(c2.elevacao - esp.elevacao) < 1e-5
    assert np.allclose(c2.posicao, cam0.posicao, atol=1e-5)
    QTest.keyClick(wh, Qt.Key_Escape), QTest.mouseMove(wh, sup.mapTo(w, QPoint(280, 110))), qapp.processEvents()
    assert not nav.em_voo() and not sup.hasMouseTracking() and v.estado_camera() == c2


def test_n4b_2_fechar_sai_do_voo_e_cursor_tolera_superficie_destruida(qapp, motor, ambiente, excecoes):
    p = novo_painel(qapp, ambiente)
    p.navegacao.iniciar_voo_teclado(), p.fechar()
    assert not p.navegacao.em_voo()
    antes = [s.cursor().shape() for s in p._superficies if shiboken6.isValid(s)]
    p.navegacao.cursor_mudou.emit(Qt.CursorShape.OpenHandCursor)
    assert [s.cursor().shape() for s in p._superficies if shiboken6.isValid(s)] == antes
    p3 = novo_painel(qapp, ambiente)
    p3.fechar()
    p3.navegacao.cursor_mudou.emit(Qt.CursorShape.CrossCursor)
    assert all(s.cursor().shape() != Qt.CursorShape.CrossCursor for s in p3._superficies if shiboken6.isValid(s))
    p2 = novo_painel(qapp, ambiente)
    for s in list(p2._superficies):
        if isinstance(s, QWidget) and shiboken6.isValid(s):
            shiboken6.delete(s)
    p2.navegacao.cursor_mudou.emit(Qt.CursorShape.OpenHandCursor)
    p2.navegacao.iniciar_voo_teclado()
    assert excecoes == []


def test_n4b_3_passo_voo_proporcional_teto_100ms_e_ignora_autorepeat(qapp, ambiente, monkeypatch):
    p = novo_painel(qapp, ambiente)
    sup, relogio = p._superficies[0], [100.0]
    p.navegacao.definir_velocidade_voo(10.0)
    monkeypatch.setattr(time, "perf_counter", lambda: relogio[0])
    pos0 = np.asarray(p.estado_camera().posicao, float)
    frente = p.estado_camera().eixos()[2]
    QApplication.sendEvent(sup, QMouseEvent(QEvent.MouseButtonPress, QPointF(50, 50), QPointF(50, 50), R, R, SEM))
    QApplication.sendEvent(sup, QKeyEvent(QEvent.KeyPress, Qt.Key_W, SEM, "w", False))
    QApplication.sendEvent(sup, QKeyEvent(QEvent.KeyRelease, Qt.Key_W, SEM, "w", True))  # M-N4b-1
    QApplication.sendEvent(sup, QKeyEvent(QEvent.KeyPress, Qt.Key_W, SEM, "w", True))
    assert p.navegacao.teclas_voo_ativas() and timers16(p)
    relogio[0] = 100.05  # M-N4b-6: 0.05 s -> 0.50 m
    assert esperar(qapp, lambda: np.linalg.norm(p.estado_camera().posicao - pos0) > 0.2)
    pos1 = np.asarray(p.estado_camera().posicao, float)
    assert np.allclose(pos1 - pos0, 0.50 * frente, atol=1e-4)
    relogio[0] = 102.05  # N4b.3: teto 0.1 s -> 1.00 m
    assert esperar(qapp, lambda: np.linalg.norm(p.estado_camera().posicao - pos1) > 0.2)
    pos2 = np.asarray(p.estado_camera().posicao, float)
    assert np.allclose(pos2 - pos1, 1.00 * frente, atol=1e-4)
    relogio[0] = 101.0  # dt < 0 limitado a 0.0
    rodar(qapp, 0.04)
    assert np.allclose(p.estado_camera().posicao, pos2, atol=1e-9)
    QApplication.sendEvent(sup, QKeyEvent(QEvent.KeyRelease, Qt.Key_W, SEM, "w", False))
    assert not p.navegacao.teclas_voo_ativas() and not timers16(p)
    QApplication.sendEvent(sup, QKeyEvent(QEvent.KeyPress, Qt.Key_W, SEM, "w", True))
    assert not p.navegacao.teclas_voo_ativas() and not timers16(p)
    relogio[0] = 102.5
    rodar(qapp, 0.04)
    assert np.allclose(p.estado_camera().posicao, pos2, atol=1e-9)
    QApplication.sendEvent(sup, QMouseEvent(QEvent.MouseButtonRelease, QPointF(50, 50), QPointF(50, 50), R, NB, SEM))


@pytest.mark.parametrize("onde", ["superficie", "borda_cubo"])
def test_n4c_1_clique_direito_foca_teclado_no_obimcore_e_na_borda_do_cubo(qapp, motor, ambiente, onde):
    w = nova_mw(qapp, ambiente)
    menus, vigia = vigiar_menus(w)
    v, nav = w.viewport_3d, w.viewport_3d.navegacao
    sup_w = next(s for s in v._superficies if isinstance(s, QWidget))
    assert bool(sup_w.focusPolicy() & Qt.ClickFocus)  # M-N4c-1
    b = QPushButton("foco", w)
    b.show(), b.setFocus()
    assert QApplication.focusWidget() is b
    if onde == "borda_cubo":
        cv = v.cubo_vistas
        x, y = canto_transparente(cv)
        alvo_wh, pt = cv.window().windowHandle(), cv.mapTo(cv.window(), QPoint(x, y))
    elif motor == "obimcore":
        alvo_wh, pt = JANELAS[-1], QPoint(60, 60)
    else:
        alvo_wh, pt = w.windowHandle(), sup_w.mapTo(w, QPoint(60, 60))
    p0 = np.asarray(v.estado_camera().posicao, float)
    QTest.mousePress(alvo_wh, R, SEM, pt)
    try:
        qapp.processEvents()
        assert QApplication.focusWidget() is sup_w
        QTest.keyPress(w.windowHandle(), Qt.Key_W), qapp.processEvents()
        assert nav.em_voo() and nav.teclas_voo_ativas() and w.despachante_atalhos.pendente() == ""
        assert esperar(qapp, lambda: np.linalg.norm(v.estado_camera().posicao - p0) > 1e-3)
    finally:
        QTest.keyRelease(w.windowHandle(), Qt.Key_W), QTest.mouseRelease(alvo_wh, R, SEM, pt)
        vigia.stop()
    assert menus == []
