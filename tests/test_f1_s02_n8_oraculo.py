# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N8 (T2): medidor de FPS, `amostras_relogio_ms` e `BarraEstadoStudio` na MainWindow.

CONTRATO (nao mudar sem revisao). Texto de cada rotulo = `_textos(barra)`: `currentMessage()` do QStatusBar + texto de todo
QLabel descendente nao vazio e visivel ate a barra (`isVisibleTo`). Rotulo escondido ou de texto vazio nao conta. Dica e
aviso podem ser QLabel ou mensagem do QStatusBar; eco = rotulo com o codigo parcial exato; "Voar 5,0 m/s" com virgula
mesmo em localidade C. Relogio do qrhi: `time.perf_counter()` buscado no modulo `time` a cada quadro e a cada leitura.
Ganchos `_carregar_obimcore()` (modulo com `Cena` e `agora()`) e `_nome_plataforma()` como nos oraculos N1b/N4b.
Timer de 500 ms: ligado pela MainWindow/barra (o teste so espera o relogio real, ate ~2,5 s).
MUTANTES -> teste: relogio da Cena comparado com perf_counter -> test_obimcore_*; update() no timer de FPS ->
test_*_sem_update; "Voar" nao some ao sair / nao atualiza -> test_janela_voo; "FPS -" quando devia 60 -> test_obimcore_*;
aviso sem expirar -> test_barra_aviso*, test_janela_aviso*; eco que nao limpa -> test_barra_eco*.
"""
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QLocale, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QLabel, QMainWindow, QWidget

from openbim_app.barra_estado import BarraEstadoStudio, calcular_fps, formatar_fps
from openbim_app.localidade import criar_aplicacao, fixar_numerico_c, numerico_ok
from openbim_app.main_window import MainWindow
from openbim_app.viewport import painel_3d
from openbim_app.viewport.viewport_qrhi.cubo_rhi import CuboViewport

AGORA = 7_654_321.5  # epoca do steady_clock simulada: nada a ver com perf_counter()*1000
MARCAS_60 = [AGORA - 16.67 * (60 - i) for i in range(61)]


@pytest.fixture
def qapp(): return criar_aplicacao([])  # noqa: E704


def _esperar(app, cond, seg=2.5):
    fim = time.monotonic() + seg
    while not cond() and time.monotonic() < fim:
        app.processEvents()
        time.sleep(0.005)
    return cond()


def _textos(barra):
    ls = [rot.text() for rot in barra.findChildren(QLabel) if rot.text() and rot.isVisibleTo(barra)]
    return ([barra.currentMessage()] if barra.currentMessage() else []) + ls


def _tem(barra, trecho): return any(trecho in t for t in _textos(barra))  # noqa: E704


class _CenaFalsa:
    """Imita obimcore.Cena: contêiner de tela + `relogio()` = [(t_ms, dt_ms)] na epoca de `agora()`."""

    def __init__(self, gl):
        self.w = QWidget()
        self.chamadas_update = 0
        self.w.update = lambda *a: setattr(self, "chamadas_update", self.chamadas_update + 1)

    def viewport_ptr(self):
        import shiboken6
        return shiboken6.getCppPointer(self.w)[0]

    def relogio(self): return [(t, 16.67) for t in MARCAS_60]  # noqa: E704

    def __getattr__(self, nome):
        if nome not in ("iniciar", "parar", "limpar", "enquadrar", "parar_animacao"):
            raise AttributeError(nome)
        return lambda *a, **k: None


def _simular_obimcore(monkeypatch):
    monkeypatch.setattr(painel_3d, "_nome_plataforma", lambda: "xcb")
    monkeypatch.setattr(painel_3d, "_carregar_obimcore", lambda: SimpleNamespace(Cena=_CenaFalsa, agora=lambda: AGORA))


def _abrir(qapp, motor):
    j = MainWindow()
    j.show_error_dialogs = False
    assert j.viewport_3d.motor_ativo() == motor
    j.resize(600, 400)
    j.show()
    qapp.processEvents()
    return j


@pytest.fixture(params=["qrhi", "obimcore"])
def janela(qapp, request, monkeypatch):
    if request.param == "obimcore":
        _simular_obimcore(monkeypatch)
    j = _abrir(qapp, request.param)
    yield j
    j.close()
    qapp.processEvents()


@pytest.fixture
def janela_qrhi(qapp):
    j = _abrir(qapp, "qrhi")
    yield j
    j.close()
    qapp.processEvents()


@pytest.fixture
def janela_obim(qapp, monkeypatch):
    _simular_obimcore(monkeypatch)
    j = _abrir(qapp, "obimcore")
    yield j
    j.close()
    qapp.processEvents()


@pytest.fixture
def barra(qapp):
    j = QMainWindow()
    b = BarraEstadoStudio(j.statusBar())
    yield b, j.statusBar()
    j.close()


# --- 1. funcao pura ---
@pytest.mark.parametrize("n,passo,esperado", [(61, 16.67, 60), (31, 33.33, 30), (121, 8.33, 120)])
def test_calcular_fps_regular(n, passo, esperado):
    ts = [i * passo for i in range(n)]
    assert calcular_fps(ts, ts[-1]) == esperado
    assert calcular_fps([1e6 + t for t in ts], 1e6 + ts[-1]) == esperado


def test_calcular_fps_limites():
    assert calcular_fps([], 100.0) is None
    assert calcular_fps([100.0], 100.0) is None
    assert calcular_fps([100.0, 100.0], 100.0) is None  # dt = 0: sem divisao por zero
    assert calcular_fps([100.0, 100.0, 100.0], 100.0) is None
    assert calcular_fps([200.0, 100.0], 200.0) is None  # dt < 0
    assert calcular_fps(MARCAS_60, AGORA + 5000.0) is None  # tudo vencido (> 1000 ms)
    assert calcular_fps(MARCAS_60[-1:], AGORA) is None  # so 1 marca recente
    velhas, novas = [0.0, 10.0, 20.0], [AGORA - 16.67 * (60 - i) for i in range(61)]
    assert calcular_fps(velhas + novas, AGORA) == 60  # marcas vencidas nao distorcem
    assert calcular_fps(velhas + novas[-1:], AGORA) is None
    assert calcular_fps([0.0, 1000.0], 1000.0) == 1  # fronteira exata 1000 ms inclusa
    assert calcular_fps([0.0, 1000.0], 1001.0) is None  # 1001 ms exclui 0.0 (mata default 4000)
    lento = [i * 100.0 for i in range(8)]  # 0..700 ms a 10 FPS
    rapido = [800.0 + i * (200.0 / 12.0) for i in range(13)]  # 800..1000 ms a 60 FPS
    assert calcular_fps(lento + rapido, 1000.0, janela_ms=200.0) == 60
    assert calcular_fps(lento + rapido, 1000.0) == 20


def test_formatar_fps():
    assert formatar_fps(60) == "FPS 60"
    assert formatar_fps(0) == "FPS 0"
    assert formatar_fps(None) == "FPS -"


# --- 2. amostras do relogio por motor ---
def test_obimcore_amostras_usam_agora_do_motor(qapp, monkeypatch):
    _simular_obimcore(monkeypatch)
    p = painel_3d.PainelViewport3D()
    try:
        assert p.motor_ativo() == "obimcore"
        monkeypatch.setattr(time, "perf_counter", lambda: 123456.789)  # valor distinto: ler o relogio do Python muda o resultado
        ts, agora = p.amostras_relogio_ms()
        assert list(ts) == MARCAS_60 and agora == AGORA
        assert calcular_fps(ts, agora) == 60
    finally:
        p.fechar()


def test_qrhi_amostras_por_frame_submitted(qapp, monkeypatch):
    p = painel_3d.PainelViewport3D()
    try:
        assert p.motor_ativo() == "qrhi"
        assert list(p.amostras_relogio_ms()[0]) == []
        cubo = p.findChild(CuboViewport)
        relogio = [100.0]
        with monkeypatch.context() as m:
            m.setattr(time, "perf_counter", lambda: relogio[0])
            for _ in range(61):
                cubo.frameSubmitted.emit()
                relogio[0] += 0.01667
            relogio[0] -= 0.01667
            ts, agora = p.amostras_relogio_ms()
            assert agora == pytest.approx(relogio[0] * 1000.0)
            assert calcular_fps(ts, agora) == 60
            for _ in range(3000):  # buffer circular: avanca relogio e descarta antigas
                relogio[0] += 0.01
                cubo.frameSubmitted.emit()
            ts2, agora2 = p.amostras_relogio_ms()
            assert 2 <= len(ts2) < 2000 and ts2[0] > 120_000.0 and ts2[-1] == pytest.approx(agora2)
            assert calcular_fps(ts2, agora2) == 100
        antes = time.perf_counter() * 1000.0
        cubo.frameSubmitted.emit()
        ts, agora = p.amostras_relogio_ms()
        depois = time.perf_counter() * 1000.0
        assert antes <= ts[-1] <= agora <= depois
    finally:
        p.fechar()


def test_obimcore_barra_mostra_fps_60_sem_update(janela_obim, qapp):
    janela, v = janela_obim, janela_obim.viewport_3d
    cena = v._cena
    v.update = lambda *a: pytest.fail("update() do painel chamado")
    assert _esperar(qapp, lambda: _tem(janela.statusBar(), "FPS 60")), _textos(janela.statusBar())
    assert not _tem(janela.statusBar(), "FPS -")
    assert cena.chamadas_update == 0


def test_qrhi_timer_fps_sem_update(janela_qrhi, qapp, monkeypatch):
    janela = janela_qrhi
    v, chamadas, disparos = janela.viewport_3d, [], []
    v.update = lambda *a: chamadas.append("painel")
    cubo = v.findChild(CuboViewport)
    cubo.update = lambda *a: chamadas.append("cubo")
    assert janela._timer_fps.isActive()
    janela._timer_fps.timeout.connect(lambda: disparos.append(1))
    assert _esperar(qapp, lambda: len(disparos) >= 2 and _tem(janela.statusBar(), "FPS -"), 2.0)
    assert chamadas == []
    relogio = [500.0]
    with monkeypatch.context() as m:
        m.setattr(time, "perf_counter", lambda: relogio[0])
        for _ in range(61):
            cubo.frameSubmitted.emit()
            relogio[0] += 0.01667
        relogio[0] -= 0.01667
        n0 = len(disparos)
        assert _esperar(qapp, lambda: len(disparos) > n0, 1.5)
        assert "FPS 60" in _textos(janela.statusBar()) and not _tem(janela.statusBar(), "FPS -")
        relogio[0] += 2.0
        n1 = len(disparos)
        assert _esperar(qapp, lambda: len(disparos) > n1, 1.5)
        assert "FPS -" in _textos(janela.statusBar()) and not _tem(janela.statusBar(), "FPS 60")
    assert chamadas == []


# --- barra isolada ---
def test_barra_unidade_dica_e_aviso(barra, qapp, monkeypatch):
    b, sb = barra
    msgs, orig = [], sb.showMessage
    monkeypatch.setattr(sb, "showMessage", lambda t, ms=0: (msgs.append((t, ms)), orig(t, ms))[1])
    assert _tem(sb, "Unidade: m")
    b.definir_unidade("ft")
    assert _tem(sb, "Unidade: ft") and not _tem(sb, "Unidade: m")
    b.definir_dica("Dica base")
    assert _tem(sb, "Dica base")
    b.mostrar_aviso("Aviso curto", 50)
    assert _tem(sb, "Aviso curto") and msgs[-1] == ("Aviso curto", 50)
    assert _esperar(qapp, lambda: not _tem(sb, "Aviso curto"))
    assert _tem(sb, "Dica base")
    b.mostrar_aviso("Aviso padrao")  # duracao padrao 4000 ms
    assert msgs[-1] == ("Aviso padrao", 4000)
    _esperar(qapp, lambda: False, 0.15)
    assert _tem(sb, "Aviso padrao")


def test_barra_eco_e_voo(barra):
    b, sb = barra
    loc_ant = QLocale()
    QLocale.setDefault(QLocale.c())
    fixar_numerico_c()
    try:
        assert numerico_ok()
        assert not _tem(sb, "Voar") and not _tem(sb, "Z")
        b.definir_eco("Z")
        assert "Z" in _textos(sb)
        b.definir_eco("")
        assert not _tem(sb, "Z")
        b.definir_voo(True, 5.0)
        assert "Voar 5,0 m/s" in _textos(sb)
        b.definir_voo(True, 12.04)
        assert "Voar 12,0 m/s" in _textos(sb) and not _tem(sb, "5,0")
        b.definir_voo(False)
        assert not _tem(sb, "Voar")
    finally:
        QLocale.setDefault(loc_ant)
        fixar_numerico_c()


def test_barra_fps(barra):
    b, sb = barra
    assert _tem(sb, "FPS -")
    b.atualizar_fps(MARCAS_60, AGORA)
    assert "FPS 60" in _textos(sb)
    b.atualizar_fps(MARCAS_60, AGORA + 9000.0)
    assert "FPS -" in _textos(sb) and not _tem(sb, "FPS 60")


# --- 3. MainWindow ponta a ponta ---
def test_janela_unidade_e_eco(janela):
    sb = janela.statusBar()
    assert isinstance(janela.barra_estado, BarraEstadoStudio)
    assert _tem(sb, "Unidade: m")
    janela.barra_estado.definir_eco("Z")  # o ligamento ao despachante e do N7
    assert "Z" in _textos(sb)
    janela.barra_estado.definir_eco("")
    assert not _tem(sb, "Z")


def _roda(passos):
    return QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120 * passos), Qt.NoButton,
                       Qt.NoModifier, Qt.NoScrollPhase, False)


def test_janela_voo(janela):
    sb, nav = janela.statusBar(), janela.viewport_3d.navegacao
    assert not _tem(sb, "Voar")
    nav.iniciar_voo_teclado()
    assert _tem(sb, "Voar") and _tem(sb, "m/s")
    nav.velocidade_voo_mudou.emit(5.0)
    assert "Voar 5,0 m/s" in _textos(sb)
    nav.definir_velocidade_voo(7.5)
    assert "Voar 7,5 m/s" in _textos(sb) and not _tem(sb, "5,0")
    nav.definir_velocidade_voo(5.0)
    assert nav.processar_evento(_roda(1), 400, 300)  # roda em voo muda a velocidade: 5,0 * 1,1
    assert "Voar 5,5 m/s" in _textos(sb) and not _tem(sb, "5,0")
    nav.sair_voo()
    assert not _tem(sb, "Voar") and not _tem(sb, "m/s")
    nav.velocidade_voo_mudou.emit(9.0)  # fora do voo nao reaparece
    assert not _tem(sb, "Voar")
    nav.iniciar_voo_teclado()
    assert _tem(sb, "Voar")
    nav.sair_voo()
    assert not _tem(sb, "Voar")


def test_janela_aviso_volta_a_dica(janela, qapp):
    sb = janela.statusBar()
    janela.viewport_3d.navegacao.dica_mudou.emit("Dica da navegacao")
    assert _tem(sb, "Dica da navegacao")
    janela.viewport_3d.aviso_estado.emit("Aviso do painel", 50)
    assert _tem(sb, "Aviso do painel")
    assert _esperar(qapp, lambda: not _tem(sb, "Aviso do painel"))
    assert _tem(sb, "Dica da navegacao")
    janela.viewport_3d.aviso_estado.emit("Aviso longo", 4000)
    _esperar(qapp, lambda: False, 0.15)
    assert _tem(sb, "Aviso longo")


def test_janela_enquadrar_sem_selecao_avisa(janela, monkeypatch):
    sb = janela.statusBar()
    msgs, orig = [], sb.showMessage
    monkeypatch.setattr(sb, "showMessage", lambda t, ms=0: (msgs.append((t, ms)), orig(t, ms))[1])
    assert janela.viewport_3d.enquadrar_selecao() is False
    assert _tem(sb, "Nenhum elemento selecionado")
    assert any("Nenhum elemento selecionado" in t and ms == 4000 for t, ms in msgs)
