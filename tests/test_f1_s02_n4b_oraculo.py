# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N4b (T3): eventos da superficie 3D, timer de voo, clique de selecao e cursores no PainelViewport3D.

CONTRATO (nao mudar sem revisao): nos dois motores (reserva CuboViewport real e obimcore simulado pelos ganchos
`_nome_plataforma`/`_carregar_obimcore`). A Cena falsa imita `motor.h`: `viewport_ptr()` e um contêiner
`QWidget.createWindowContainer(QWindow)` e o mouse/teclado chegam a essa QWindow interna (que a Cena NAO expoe; o painel
precisa acha-la sozinho, como faria com a Cena real). `PainelViewport3D.navegacao` = ControladorNavegacao3D com alvo o
proprio painel; `voo_mudou`, `velocidade_voo_mudou`, `dica_mudou` re-emitidos pelo painel. eventFilter na superficie
(QWindow interna E contêiner; ou CuboViewport) manda mouse/roda/teclado/FocusOut a `navegacao.processar_evento(ev, larg,
alt)` com larg/alt = tamanho do painel; removido em `fechar()`. Voo: QTimer de 16 ms filho do painel chamando
`avancar_voo(dt em s)` so enquanto ha tecla de voo; para ao soltar W, soltar direito, FocusOut e `fechar()`.
`cursor_mudou` -> `setCursor` na superficie (None = ArrowCursor).
MUTANTES -> teste: filtro so no painel / so no contêiner / no app inteiro / sem consumir (cubo orbita junto) ->
test_filtro_*; clique apos arrasto ou com modificador seleciona, clique sem selecionar -> test_clique_*; voo nao anda
com o tempo, dt em ms, timer nao para (soltar W, direito, FocusOut, fechar), timer so liga em voo_mudou, filtro nao
removido em fechar, sinais nao repassados -> test_voo_*; cursor nao aplicado ou nao restaurado -> test_cursor_*.
"""
import dataclasses
import importlib
import time
from types import SimpleNamespace

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent, QWheelEvent, QWindow
from PySide6.QtWidgets import QApplication, QWidget

from openbim_app.camera_3d import EstadoCamera, aproximar_no_ponteiro, orbitar_em_pivo
from openbim_app.localidade import criar_aplicacao
from openbim_app.navegacao_3d import ControladorNavegacao3D
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi.cubo_rhi import CuboViewport

GA, GB = "A" * 22, "B" * 22
CAIXAS = {GA: ((0, 0, 0), (10, 10, 3)), GB: ((30, 0, 0), (40, 10, 3))}
CAM0 = EstadoCamera(alvo=(5.0, 5.0, 1.5), distancia=60.0, azimute=-90.0, elevacao=30.0)
CEU = EstadoCamera(alvo=(5.0, 5.0, 100.0), distancia=10.0, azimute=-90.0, elevacao=-30.0)  # olha para cima: fundo vazio
NB, SEM = Qt.NoButton, Qt.NoModifier
L, M, R = Qt.LeftButton, Qt.MiddleButton, Qt.RightButton
_JANELAS = []  # QWindow interna de cada Cena falsa; so o teste ve (a Cena real nao expoe a janela)


@pytest.fixture
def qapp(): return criar_aplicacao([])  # noqa: E704


def _esperar(app, cond, seg=2.0):
    fim = time.monotonic() + seg
    while not cond() and time.monotonic() < fim:
        app.processEvents()
        time.sleep(0.002)
    return cond()


def _mod(): return importlib.import_module("openbim_app.viewport.painel_3d")  # noqa: E704
def _rodar(app, seg): _esperar(app, lambda: False, seg)  # noqa: E704
def _timers16(p): return [t for t in p.findChildren(QTimer) if t.isActive() and t.interval() == 16]  # noqa: E704
def _pos(p): return np.asarray(p.estado_camera().posicao, float)  # noqa: E704


def _lote(guids=(GA, GB)):
    v = np.zeros(3 * len(guids), dtype=DTYPE_VERTICE)
    o = np.zeros(len(guids), dtype=DTYPE_OBJETO)
    for i, g in enumerate(guids):
        mn, mx = CAIXAS[g]
        v["pos"][3 * i:3 * i + 3] = [mn, (mx[0], mn[1], mx[2]), (mn[0], mx[1], mx[2])]
        o[i] = (10 + i, g.encode(), 3 * i, 3, 3 * i, 3, mn, mx)
    return LoteMalha(0, v, np.arange(3 * len(guids), dtype=np.uint32), o, np.zeros(3, np.float64), 1, 1)


def _centro(g): return (np.array(CAIXAS[g][0], float) + np.array(CAIXAS[g][1], float)) / 2.0  # noqa: E704


class _CenaFalsa:
    """Imita obimcore.Cena com QWidget + QWindow filha visivel (sem createWindowContainer para evitar segfault em offscreen)."""
    criadas = []

    def __init__(self, gl):
        self.w, self._host = QWidget(), QWindow()
        self._host.resize(200, 200), self._host.show()
        _JANELAS.append(j := QWindow(self._host))
        j.resize(200, 200), j.show()
        self.cam = {"alvo": (0.0, 0.0, 0.0), "distancia": 3.2, "azimute": -45.0, "elevacao": 30.0}
        self.chamadas, self.lotes, self.sel = [], [], []
        self.resposta = None
        _CenaFalsa.criadas.append(self)

    def viewport_ptr(self): return shiboken6.getCppPointer(self.w)[0]  # noqa: E704
    def adicionar_lote(self, lote): return self.lotes.append(lote) or len(self.lotes)  # noqa: E704

    def definir_camera(self, alvo=None, distancia=None, azimute=None, elevacao=None):
        for k, v in zip(("alvo", "distancia", "azimute", "elevacao"), (alvo, distancia, azimute, elevacao)):
            if v is not None:
                self.cam[k] = tuple(float(x) for x in v) if k == "alvo" else float(v)

    def selecionar(self, x, y):
        self.sel.append((x, y))
        return self.resposta

    def __getattr__(self, nome):
        if nome not in ("iniciar", "parar", "limpar", "enquadrar", "parar_animacao"):
            raise AttributeError(nome)
        return lambda *a, **k: self.chamadas.append(nome)


@pytest.fixture(autouse=True)
def _limpar_teardown(qapp):
    _CenaFalsa.criadas.clear(), _JANELAS.clear()
    yield
    for c in _CenaFalsa.criadas:
        if shiboken6.isValid(c._host):
            shiboken6.delete(c._host)
    _CenaFalsa.criadas.clear(), _JANELAS.clear()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete), qapp.processEvents()


@pytest.fixture(params=["qrhi", "obimcore"])
def motor(request, monkeypatch):
    m = _mod()
    if request.param == "obimcore":
        monkeypatch.setattr(m, "_nome_plataforma", lambda: "xcb")
        monkeypatch.setattr(m, "_carregar_obimcore", lambda: SimpleNamespace(Cena=_CenaFalsa))
    return request.param


@pytest.fixture
def novo(qapp, motor):
    criados = []

    def fazer():
        p = _mod().PainelViewport3D()
        criados.append(p)
        assert p.motor_ativo() == motor
        p.resize(400, 300)
        p.show()
        p.adicionar_lote(_lote())
        _rodar(qapp, 0.03)
        p.aplicar_camera(CAM0)
        return p
    yield fazer
    for p in reversed(criados):
        if shiboken6.isValid(p):
            p.fechar()
            topo = p.window()
            topo.close()
            if shiboken6.isValid(topo):
                shiboken6.delete(topo)
    _rodar(qapp, 0.03)


def _sup(p):
    """Superficies que recebem o mouse: [QWindow interna, contêiner] no obimcore; [CuboViewport] na reserva."""
    if p.motor_ativo() == "obimcore":
        return [_JANELAS[-1], _CenaFalsa.criadas[-1].w]
    return p.findChildren(CuboViewport)


def _motor_cam(p):
    if p.motor_ativo() == "obimcore":
        return np.array([*_CenaFalsa.criadas[-1].cam["alvo"], _CenaFalsa.criadas[-1].cam["distancia"]])
    c = p.findChildren(CuboViewport)[0].camera
    return np.array([*c.alvo, c.distancia, c.azimute, c.elevacao], float)


def _m(alvo, tipo, x, y, botao=NB, botoes=NB, mods=SEM):
    QApplication.sendEvent(alvo, QMouseEvent(tipo, QPointF(x, y), QPointF(x, y), botao, botoes, mods))


def _clique(alvo, x, y, botao=L, mods=SEM, ate=None):
    _m(alvo, QEvent.MouseButtonPress, x, y, botao, botao, mods)
    if ate is not None:
        for f in (0.3, 0.7, 1.0):
            _m(alvo, QEvent.MouseMove, x + f * (ate[0] - x), y + f * (ate[1] - y), NB, botao, mods)
        x, y = ate
    _m(alvo, QEvent.MouseButtonRelease, x, y, botao, NB, mods)


def _tecla(alvo, k, solto=False):
    QApplication.sendEvent(alvo, QKeyEvent(QEvent.KeyRelease if solto else QEvent.KeyPress, k, SEM))


def _roda(alvo, x, y, passos=1):
    QApplication.sendEvent(alvo, QWheelEvent(QPointF(x, y), QPointF(x, y), QPoint(0, 0), QPoint(0, 120 * passos),
                                             NB, SEM, Qt.NoScrollPhase, False))


def _contar(p):
    """Envolve `navegacao.processar_evento` da instancia e devolve a lista de (tipo, larg, alt) recebidos."""
    nav, original, vistos = p.navegacao, p.navegacao.processar_evento, []

    def espiao(ev, larg, alt):
        vistos.append((ev.type(), larg, alt))
        return original(ev, larg, alt)
    nav.processar_evento = espiao
    return vistos


def _mirar(p, guid):
    """Camera mirando a caixa local da peca; na Cena falsa o pick responde essa peca."""
    p.aplicar_camera(dataclasses.replace(CAM0, alvo=tuple(_centro(guid)), distancia=40.0))
    if p.motor_ativo() == "obimcore":
        _CenaFalsa.criadas[-1].resposta = guid


def _ceu(p):
    p.aplicar_camera(CEU)
    if p.motor_ativo() == "obimcore":
        _CenaFalsa.criadas[-1].resposta = None


def test_filtro_na_superficie_que_recebe_o_mouse(qapp, novo):
    p = novo()
    nav = p.navegacao
    assert isinstance(nav, ControladorNavegacao3D) and p.navegacao is nav
    vistos, sup = _contar(p), _sup(p)
    estranho = QWidget()
    estranho.resize(50, 50)
    try:
        _clique(estranho, 5, 5)
        _roda(estranho, 5, 5)
        assert vistos == [], "eventos de outro widget nao podem ir a navegacao (filtro no app inteiro?)"
    finally:
        estranho.deleteLater()
    for s in sup:  # QWindow interna e contêiner (obimcore) ou CuboViewport (reserva)
        n = len(vistos)
        QApplication.sendEvent(s, QFocusEvent(QEvent.FocusOut))
        assert len(vistos) == n + 1 and vistos[-1][0] == QEvent.FocusOut, f"FocusOut em {s} nao chegou a navegacao"
    cam = p.estado_camera()
    _roda(sup[0], 300.0, 80.0)
    assert vistos[-1] == (QEvent.Wheel, p.width(), p.height()), f"larg/alt devem ser o tamanho do painel: {vistos[-1]}"
    esp = aproximar_no_ponteiro(cam, 1.0, 300.0, 80.0, p.width(), p.height())
    assert np.allclose(p.estado_camera().alvo, esp.alvo, atol=1e-6)
    assert abs(p.estado_camera().distancia - esp.distancia) < 1e-6, "roda na superficie deve aproximar no ponteiro"
    cam, motor0 = p.estado_camera(), _motor_cam(p)
    _clique(sup[0], 100, 100, ate=(180, 140))  # Modo A: esquerdo arrastando sozinho nao mexe a camera
    assert np.allclose(p.estado_camera().alvo, cam.alvo) and p.estado_camera().azimute == cam.azimute
    assert np.allclose(_motor_cam(p), motor0), "o handler proprio do CuboViewport orbitou junto (evento nao consumido)"


def test_clique_seleciona_limpa_e_arrasto_nao(qapp, novo):
    p = novo()
    sup, cx, cy = _sup(p)[0], p.width() / 2, p.height() / 2
    _mirar(p, GB)
    _clique(sup, cx, cy)
    assert p.guid_selecionado() == GB, "clique simples esquerdo sobre a peca deve selecionar"
    if p.motor_ativo() == "obimcore":
        assert _CenaFalsa.criadas[-1].sel[-1] == (cx, cy), "coordenadas do clique devem ir sem conversao"
    antes = p.estado_camera()
    _m(sup, QEvent.MouseButtonPress, cx, cy, M, M, Qt.ShiftModifier)
    _m(sup, QEvent.MouseMove, cx + 30, cy, NB, M, Qt.ShiftModifier)
    _m(sup, QEvent.MouseButtonRelease, cx + 30, cy, M, NB, Qt.ShiftModifier)
    esp = orbitar_em_pivo(antes, 30.0, 0.0, _centro(GB))
    assert np.allclose(p.estado_camera().alvo, esp.alvo, atol=1e-6), "o giro deve orbitar no pivo da peca clicada"
    assert abs(((p.estado_camera().azimute - esp.azimute + 180) % 360) - 180) < 1e-6
    _ceu(p)
    _clique(sup, cx, cy)
    assert p.guid_selecionado() is None, "clique no fundo deve limpar a selecao"
    _mirar(p, GA)
    _clique(sup, cx, cy)
    assert p.guid_selecionado() == GA
    _mirar(p, GB)
    motor0 = _motor_cam(p)
    _clique(sup, cx, cy, ate=(cx + 60, cy + 20))
    assert p.guid_selecionado() == GA, "arrasto com o esquerdo nao troca a selecao ao soltar"
    assert np.allclose(_motor_cam(p), motor0), "arrasto esquerdo no Modo A nao mexe a camera do motor"
    # N9a (PO, 02/12): Ctrl+clique agora soma/tira peca; so Shift continua sem trocar a selecao
    _clique(sup, cx, cy, mods=Qt.ShiftModifier)
    assert p.guid_selecionado() == GA, "clique com Shift nao troca a selecao"


@pytest.mark.parametrize("parada", ["soltar_w", "soltar_direito", "focusout", "fechar"])
def test_voo_timer_continuo_e_paradas(qapp, novo, parada, monkeypatch):
    relogio = [100.0]
    monkeypatch.setattr(time, "perf_counter", lambda: relogio[0])
    p = novo()
    sup, cx, cy = _sup(p)[0], p.width() / 2, p.height() / 2
    voo, vel, dicas = [], [], []
    p.voo_mudou.connect(voo.append)
    p.velocidade_voo_mudou.connect(vel.append)
    p.dica_mudou.connect(dicas.append)
    vistos = _contar(p)
    assert not _timers16(p), "nenhum timer de 16 ms antes do voo"
    frente = p.estado_camera().eixos()[2]
    v = p.navegacao.velocidade_voo()
    p0 = _pos(p)
    _m(sup, QEvent.MouseButtonPress, cx, cy, R, R)
    _tecla(sup, Qt.Key_W)
    assert voo == [True] and p.navegacao.em_voo(), "direito + W deve entrar em voo e o painel repassar voo_mudou"
    assert dicas and all(isinstance(d, str) for d in dicas), "o painel deve repassar dica_mudou"
    assert _timers16(p), "o voo deve rodar num QTimer de 16 ms filho do painel"
    relogio[0] = 100.06
    assert _esperar(qapp, lambda: np.linalg.norm(_pos(p) - p0) > 0.1)
    p1 = _pos(p)
    assert np.allclose(p1 - p0, 0.06 * v * frente, atol=1e-4)
    relogio[0] = 100.14
    assert _esperar(qapp, lambda: np.linalg.norm(_pos(p) - p1) > 0.1)
    p2 = _pos(p)
    assert np.allclose(p2 - p0, 0.14 * v * frente, atol=1e-4)
    _roda(sup, cx, cy)
    assert vel and vel[-1] > v, "roda em voo deve mudar a velocidade e o painel repassar velocidade_voo_mudou"
    if parada == "soltar_w":
        _tecla(sup, Qt.Key_W, solto=True)
    elif parada == "soltar_direito":
        _m(sup, QEvent.MouseButtonRelease, cx, cy, R, NB)
        assert voo == [True, False], "soltar o direito encerra o voo (voo_mudou(False) repassado)"
    elif parada == "focusout":
        QApplication.sendEvent(sup, QFocusEvent(QEvent.FocusOut))
    else:
        p.fechar()
    _rodar(qapp, 0.05)
    q0 = _pos(p)
    _rodar(qapp, 0.12)
    assert np.allclose(_pos(p), q0, atol=1e-9), f"{parada}: a camera continuou andando"
    assert not _timers16(p), f"{parada}: o timer de voo deve parar"
    if parada == "soltar_w":  # direito ainda preso: outra tecla religa o timer
        direita = p.estado_camera().eixos()[0]
        v_nova = p.navegacao.velocidade_voo()
        _tecla(sup, Qt.Key_D)
        assert _timers16(p), "D com o direito preso deve religar o timer de voo"
        q0 = _pos(p)
        relogio[0] = 100.20
        assert _esperar(qapp, lambda: np.linalg.norm(_pos(p) - q0) > 0.1)
        assert np.allclose(_pos(p) - q0, 0.06 * v_nova * direita, atol=1e-4), "D deve deslocar para a direita"
        _tecla(sup, Qt.Key_D, solto=True)
        _m(sup, QEvent.MouseButtonRelease, cx, cy, R, NB)
    if parada == "fechar":
        n, cam = len(vistos), p.estado_camera()
        for s in _sup(p):  # filtro removido: nada chega a navegacao e nada levanta
            _roda(s, cx, cy)
            _m(s, QEvent.MouseButtonPress, cx, cy, R, R)
            _tecla(s, Qt.Key_S)
            _m(s, QEvent.MouseMove, cx + 40, cy, NB, R)
        _rodar(qapp, 0.08)
        assert len(vistos) == n, "eventFilter continuou ligado depois de fechar()"
        assert np.allclose(p.estado_camera().alvo, cam.alvo) and p.estado_camera().distancia == cam.distancia
        assert not _timers16(p)
        p.fechar()  # duplo: sem erro


def _formas(p):
    return [s.cursor().shape() for s in _sup(p)]


def test_cursor_na_superficie_e_restaura(qapp, novo):
    p = novo()
    sup, cx, cy = _sup(p)[0], p.width() / 2, p.height() / 2
    emitidos = []
    p.navegacao.cursor_mudou.connect(emitidos.append)
    assert set(_formas(p)) == {Qt.ArrowCursor}
    vistas = set()
    for botao, mods in ((M, Qt.ShiftModifier), (M, SEM)):  # orbitar e deslocar no Modo A
        _m(sup, QEvent.MouseButtonPress, cx, cy, botao, botao, mods)
        _m(sup, QEvent.MouseMove, cx + 10, cy, NB, botao, mods)
        assert emitidos and emitidos[-1] is not None
        assert set(_formas(p)) == {emitidos[-1]} != {Qt.ArrowCursor}, f"cursor nao aplicado: {_formas(p)}"
        vistas.add(emitidos[-1])
        _m(sup, QEvent.MouseButtonRelease, cx + 10, cy, botao, NB, mods)
        assert set(_formas(p)) == {Qt.ArrowCursor}, f"cursor nao restaurado: {_formas(p)}"
    _m(sup, QEvent.MouseButtonPress, cx, cy, R, R)
    _tecla(sup, Qt.Key_W)
    assert p.navegacao.em_voo() and emitidos[-1] is not None
    assert set(_formas(p)) == {emitidos[-1]} != {Qt.ArrowCursor}, f"cursor de voo nao aplicado: {_formas(p)}"
    vistas.add(emitidos[-1])
    _tecla(sup, Qt.Key_W, solto=True)
    _m(sup, QEvent.MouseButtonRelease, cx, cy, R, NB)
    assert not p.navegacao.em_voo() and set(_formas(p)) == {Qt.ArrowCursor}, "ao sair do voo volta a seta"
    assert len(vistas) == 3, f"orbitar, deslocar e voar devem ter cursores proprios: {vistas}"
