# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N3 (T3): ponte camera-cena local, selecao, transicao 150 ms e elementos distantes.

CONTRATO (nao mudar sem revisao): interface do cartao em `PainelViewport3D`, nos dois motores (reserva CuboViewport e
obimcore simulado pelos ganchos `_nome_plataforma`/`_carregar_obimcore`). Camera e pivo no espaco LOCAL do lote. Gravar no
motor = `Cena.definir_camera` (estado somado, None mantem o campo) ou `CuboViewport.camera`. Enquadrar = `enquadrar_caixa`
sobre a camera atual. Transicao > 0 ms num QTimer de 16 ms filho do painel, parado ao fim. `selecionar_em` nunca levanta
ValueError (obimcore: fora da area ou antes do 1o quadro = None). Distantes: QMessageBox `.open()`, texto exato, "Sim" =
nucleo, "Nao" = total; so com `mostrar_dialogos` e `window().show_error_dialogs`; senao nucleo + `aviso_estado(.., 4000)`.
Fim da carga: proxy chama `PainelViewport3D.enquadrar_tudo`, nunca `Cena.enquadrar()`. MainWindow: aviso -> statusBar.
MUTANTES -> teste: M1 pivo+deslocamento, M15 pick da reserva sem zerar deslocamento -> test_pivo_*; M2 exec(), M6 Sim/Nao
trocados, M13 enquadrar antes da resposta -> test_dialogo_real_*; M3 Cena.enquadrar no fim da carga -> test_carga_*; M4
aplicar sem cancelar, M12 sem animacao, M18 timer sem parar -> test_aplicar_*, test_transicao_*; M5 ValueError -> test_clique_*;
M7 prazo != 4000, M16 camera muda sem selecao -> test_enquadrar_selecao; M8 callback ignorado, M10 motor.enquadrar ->
test_decidir_*; M9 show_error_dialogs ignorado, M17 sem aviso -> test_sem_dialogos_*; M11 duracao <= 0 anima ->
test_duracao_zero_*; M14 aviso fora da barra -> test_main_window_*.
"""
import dataclasses
import importlib
import time
from types import SimpleNamespace

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from openbim_app.camera_3d import EstadoCamera, analisar_elementos_distantes, enquadrar_caixa, interpolar_camera
from openbim_app.localidade import criar_aplicacao
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi import adaptador as mod_adaptador
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from openbim_app.viewport.viewport_qrhi.cubo_rhi import CuboViewport

GEO = (500000.0, 7500000.0, 800.0)
GA, GB, GC = "A" * 22, "B" * 22, "C" * 22
CAIXAS = {GA: ((0, 0, 0), (10, 10, 3)), GB: ((30, 0, 0), (40, 10, 3)), GC: ((2000, 0, 0), (2010, 10, 3))}
TEXTO = "Há elementos distantes. Enquadrar sem eles?"
AN = analisar_elementos_distantes(np.array([CAIXAS[g][0] for g in CAIXAS], float),
                                  np.array([CAIXAS[g][1] for g in CAIXAS], float))  # C fica distante
CAM0 = EstadoCamera(alvo=(5.0, 5.0, 1.5), distancia=60.0, azimute=-90.0, elevacao=30.0)
DEST = EstadoCamera(alvo=(35.0, 5.0, 1.5), distancia=20.0, azimute=10.0, elevacao=45.0)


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
def _mesma(a, b): return _igual(a, b.alvo, b.distancia, b.azimute, b.elevacao, 1e-9)  # noqa: E704
def _motor_igual(p, cam): return _igual(_motor_cam(p), cam.alvo, cam.distancia, cam.azimute, cam.elevacao)  # noqa: E704
def _timers16(p): return [t for t in p.findChildren(QTimer) if t.isActive() and t.interval() == 16]  # noqa: E704


def _lote(guids=(GA, GB), desl=GEO):
    """Um triangulo por peca, dentro da caixa LOCAL da peca (deslocamento ja subtraido)."""
    v = np.zeros(3 * len(guids), dtype=DTYPE_VERTICE)
    o = np.zeros(len(guids), dtype=DTYPE_OBJETO)
    for i, g in enumerate(guids):
        mn, mx = CAIXAS[g]
        v["pos"][3 * i:3 * i + 3] = [mn, (mx[0], mn[1], mx[2]), (mn[0], mx[1], mx[2])]
        o[i] = (10 + i, g.encode(), 3 * i, 3, 3 * i, 3, mn, mx)
    return LoteMalha(0, v, np.arange(3 * len(guids), dtype=np.uint32), o, np.array(desl, np.float64), 1, 1)


def _centro(*guids):
    mn, mx = np.min([CAIXAS[g][0] for g in guids], axis=0), np.max([CAIXAS[g][1] for g in guids], axis=0)
    return (mn + mx) / 2.0, mn, mx


class _CenaFalsa:
    """Imita obimcore.Cena (ponte_viewport.cpp): definir_camera com None = campo mantido, selecionar com ValueError."""
    criadas = []

    def __init__(self, gl):
        self.w = QWidget()
        self.cam = {"alvo": (0.0, 0.0, 0.0), "distancia": 3.2, "azimute": -45.0, "elevacao": 30.0}
        self.chamadas, self.historico, self.lotes, self.sel = [], [], [], []
        self.pronto, self.resposta = False, None
        _CenaFalsa.criadas.append(self)

    def viewport_ptr(self): return shiboken6.getCppPointer(self.w)[0]  # noqa: E704
    def adicionar_lote(self, lote): return self.lotes.append(lote) or len(self.lotes)  # noqa: E704

    def definir_camera(self, alvo=None, distancia=None, azimute=None, elevacao=None):
        if alvo is not None and len(alvo := tuple(float(x) for x in alvo)) != 3:
            raise ValueError("alvo = 3 números")
        lim = {"alvo": lambda v: v, "distancia": lambda v: min(max(float(v), 0.1), 1e4), "azimute": float,
               "elevacao": lambda v: min(max(float(v), -89.0), 89.0)}
        for k, v in zip(lim, (alvo, distancia, azimute, elevacao)):
            if v is not None:
                self.cam[k] = lim[k](v)
        self.historico.append(dict(self.cam))

    def selecionar(self, x, y):
        self.sel.append((x, y))
        if not self.pronto or x < 0 or y < 0 or x >= self.w.width() or y >= self.w.height():
            raise ValueError("selecionar: ponto fora da janela")
        return self.resposta

    def __getattr__(self, nome):
        if nome not in ("iniciar", "parar", "limpar", "enquadrar", "parar_animacao"):
            raise AttributeError(nome)
        return lambda *a, **k: self.chamadas.append(nome)


@pytest.fixture(params=["qrhi", "obimcore"])
def motor(request, monkeypatch):
    m = _mod()
    _CenaFalsa.criadas = []
    if request.param == "obimcore":
        monkeypatch.setattr(m, "_nome_plataforma", lambda: "xcb")
        monkeypatch.setattr(m, "_carregar_obimcore", lambda: SimpleNamespace(Cena=_CenaFalsa))
    return request.param


@pytest.fixture
def novo(qapp, motor):
    criados, antes = [], set(map(id, QApplication.topLevelWidgets()))

    def fazer(parent=None, lotes=((GA, GB),)):
        p = _mod().PainelViewport3D(parent)
        criados.append(p)
        assert p.motor_ativo() == motor
        p.resize(600, 300)
        (parent or p).show()
        for g in lotes:
            p.adicionar_lote(_lote(g))
        _rodar(qapp, 0.03)
        p.aplicar_camera(CAM0)
        return p
    yield fazer
    for w in QApplication.topLevelWidgets():
        if isinstance(w, QMessageBox) and id(w) not in antes and w.isVisible():
            w.close()
    for p in criados:
        if shiboken6.isValid(p):
            p.fechar()
            p.window().deleteLater()
    _rodar(qapp, 0.03)


def _motor_cam(p):
    """Camera gravada no motor (Cena falsa somada ou CuboViewport.camera)."""
    if p.motor_ativo() == "obimcore":
        return SimpleNamespace(**_CenaFalsa.criadas[0].cam)
    c = p.findChildren(CuboViewport)[0].camera
    return SimpleNamespace(alvo=np.array(c.alvo), distancia=c.distancia, azimute=c.azimute, elevacao=c.elevacao)


def _igual(cam, alvo, distancia=None, az=None, el=None, tol=1e-6):
    ok = np.allclose(np.asarray(cam.alvo, float), alvo, atol=tol, rtol=0)
    ok = ok and (distancia is None or abs(cam.distancia - distancia) <= tol * max(1.0, distancia))
    ok = ok and (az is None or abs(((cam.azimute - az + 180) % 360) - 180) <= tol)
    return ok and (el is None or abs(cam.elevacao - el) <= tol)


def _enquadrado(p, antes, mn, mx):
    """Camera final igual a enquadrar_caixa(antes, caixa), com proporcao calculada do widget."""
    cam = p.estado_camera()
    prop = p.width() / max(p.height(), 1)
    assert cam.proporcao == pytest.approx(prop), f"proporcao esperada {prop}, obtida {cam.proporcao}"
    esp = enquadrar_caixa(dataclasses.replace(antes, proporcao=prop, fov=antes.fov), mn, mx)
    return _igual(cam, esp.alvo, esp.distancia, antes.azimute, antes.elevacao)


def _avisos(p):
    lista = []
    p.aviso_estado.connect(lambda t, ms: lista.append((t, ms)))
    return lista


def _selecionar(p, guid):
    """Seleciona `guid` pelo clique no centro da tela com a camera mirando a caixa local da peca."""
    p.aplicar_camera(dataclasses.replace(CAM0, alvo=tuple(_centro(guid)[0]), distancia=40.0))
    if p.motor_ativo() == "obimcore":
        cena = _CenaFalsa.criadas[0]
        cena.pronto, cena.resposta = True, guid
    assert p.selecionar_em(p.width() / 2, p.height() / 2) == guid
    assert p.guid_selecionado() == guid


def test_pivo_local_sem_e_com_selecao(qapp, novo):
    p = novo()
    assert p.mostrar_dialogos is True and p.guid_selecionado() is None
    centro, _, _ = _centro(GA, GB)
    assert np.allclose(p.pivo_atual(), centro, atol=1e-6), f"sem selecao: centro local do modelo, veio {p.pivo_atual()}"
    for g in (GB, GA):
        _selecionar(p, g)
        assert np.allclose(p.pivo_atual(), _centro(g)[0], atol=1e-6), f"pivo de {g[0]} fora da caixa local"
        assert max(abs(x) for x in p.pivo_atual()) < 1e3, "pivo somou o deslocamento"
    p.limpar_selecao()
    assert p.guid_selecionado() is None and np.allclose(p.pivo_atual(), centro, atol=1e-6)


def test_enquadrar_selecao(qapp, novo):
    p = novo()
    avisos, antes, motor0 = _avisos(p), p.estado_camera(), _motor_cam(p)
    assert p.enquadrar_selecao(duracao_ms=0) is False
    _rodar(qapp, 0.05)
    assert _mesma(p.estado_camera(), antes), "sem selecao a camera deve ficar como estava"
    assert _mesma(_motor_cam(p), motor0), "sem selecao o motor nao recebe camera nova"
    assert len(avisos) == 1 and isinstance(avisos[0][0], str) and avisos[0][0] and avisos[0][1] == 4000
    _selecionar(p, GB)
    antes = p.estado_camera()
    assert p.enquadrar_selecao(duracao_ms=0) is True
    _, mn, mx = _centro(GB)
    assert _enquadrado(p, antes, mn, mx), f"esperado enquadrar_caixa da peca B, veio {p.estado_camera()}"
    assert _motor_igual(p, p.estado_camera()), "camera nao chegou ao motor"


@pytest.mark.parametrize("resposta", [True, False, None])  # None: modelo sem distantes, callback nao e chamado
def test_decidir_distantes_callback(qapp, novo, monkeypatch, resposta):
    p = novo(lotes=((GA, GB),) if resposta is None else ((GA, GB), (GC,)))
    abertos = []
    monkeypatch.setattr(QMessageBox, "open", lambda *a, **k: abertos.append(a))
    chamadas, antes = [], p.estado_camera()
    p.enquadrar_tudo(lambda: chamadas.append(1) or resposta, duracao_ms=0)
    _rodar(qapp, 0.02)
    assert AN.tem_distantes and chamadas == ([] if resposta is None else [1]) and abertos == []
    mn, mx = _centro(GA, GB)[1:] if resposta is None else AN.caixa_nucleo if resposta else AN.caixa_total
    assert _enquadrado(p, antes, mn, mx), f"decidir={resposta}: caixa errada {p.estado_camera()}"
    assert _motor_igual(p, p.estado_camera())


@pytest.mark.parametrize("botao", ["Sim", "Não"])
def test_dialogo_real_nao_bloqueante(qapp, novo, botao):
    p = novo(lotes=((GA, GB), (GC,)))
    antes, preso = p.estado_camera(), []

    def vigia():  # so dispara se enquadrar_tudo ainda nao voltou (exec() bloqueante)
        preso.append(1)
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QMessageBox) and w.isVisible():
                w.reject()
    guarda = QTimer(singleShot=True, interval=2000)
    guarda.timeout.connect(vigia)
    guarda.start()
    try:
        p.enquadrar_tudo(duracao_ms=0)
    finally:
        guarda.stop()
    assert preso == [], "o dialogo de distantes bloqueou (exec); deve abrir com .open()"
    _rodar(qapp, 0.05)
    (box,) = [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]
    assert box.text() == TEXTO
    botoes = {b.text().replace("&", ""): b for b in box.buttons()}
    assert set(botoes) == {"Sim", "Não"}, f"botoes: {list(botoes)}"
    assert _mesma(p.estado_camera(), antes), "a camera mudou antes da resposta"
    botoes[botao].click()
    mn, mx = AN.caixa_nucleo if botao == "Sim" else AN.caixa_total
    assert _esperar(qapp, lambda: _enquadrado(p, antes, mn, mx)), f"{botao}: caixa errada {p.estado_camera()}"
    assert not box.isVisible() and _motor_igual(p, p.estado_camera())


@pytest.mark.parametrize("via", ["janela", "painel"])
def test_sem_dialogos_enquadra_nucleo_com_aviso(qapp, novo, monkeypatch, via):
    abertos = []
    for nome in ("open", "exec", "show"):
        monkeypatch.setattr(QMessageBox, nome, lambda *a, **k: abertos.append(a))
    host = QWidget() if via == "janela" else None
    if host is not None:
        host.show_error_dialogs = False
    p = novo(parent=host, lotes=((GA, GB), (GC,)))
    if via == "painel":
        p.mostrar_dialogos = False
    else:
        assert p.window() is host and p.mostrar_dialogos is True
    avisos, antes = _avisos(p), p.estado_camera()
    p.enquadrar_tudo(duracao_ms=0)
    _rodar(qapp, 0.05)
    assert abertos == [] and not [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]
    assert _enquadrado(p, antes, *AN.caixa_nucleo), "sem dialogos: enquadrar o nucleo"
    assert len(avisos) == 1 and avisos[0][0] and avisos[0][1] == 4000


def test_transicao_150ms_intermediarios_e_destino(qapp, novo, monkeypatch):
    relogio = [100.0]
    monkeypatch.setattr(time, "perf_counter", lambda: relogio[0])
    p = novo()
    prop = p.width() / max(p.height(), 1)
    p.transicionar_camera(DEST, duracao_ms=150)
    assert not _igual(p.estado_camera(), DEST.alvo, DEST.distancia), "destino aplicado na hora (sem animar)"
    assert _timers16(p), "a transicao deve rodar num QTimer de 16 ms filho do painel"

    relogio[0] = 100.045  # t = 0.3
    assert _esperar(qapp, lambda: p.estado_camera().distancia != CAM0.distancia), "transicao nao avancou em 45 ms"
    c1, esp1 = p.estado_camera(), interpolar_camera(CAM0, DEST, 0.3)
    assert _mesma(c1, esp1) and c1.fov == pytest.approx(esp1.fov) and c1.proporcao == pytest.approx(prop)
    assert _motor_igual(p, esp1), "estado intermediario (t=0.3) nao foi ao motor"

    relogio[0] = 100.105  # t = 0.7
    assert _esperar(qapp, lambda: abs(p.estado_camera().distancia - c1.distancia) > 1e-6), "transicao parou em t=0.7"
    c2, esp2 = p.estado_camera(), interpolar_camera(CAM0, DEST, 0.7)
    assert _mesma(c2, esp2) and c2.fov == pytest.approx(esp2.fov) and c2.proporcao == pytest.approx(prop)
    assert _motor_igual(p, esp2), "estado intermediario (t=0.7) nao foi ao motor"

    relogio[0] = 100.1485  # t = 0.99 (< 150 ms): ainda em curso
    _rodar(qapp, 0.04)
    assert _timers16(p) and not _igual(p.estado_camera(), DEST.alvo, DEST.distancia), "chegou antes de 150 ms"

    relogio[0] = 100.150  # t = 1.0
    assert _esperar(qapp, lambda: not _timers16(p)), "o timer deve parar ao chegar"
    assert _mesma(p.estado_camera(), DEST) and _motor_igual(p, DEST), "o motor nao recebeu o destino"
    if p.motor_ativo() == "obimcore":
        assert len(_CenaFalsa.criadas[0].historico) >= 4, "estados intermediarios devem ir a Cena"


def test_aplicar_no_meio_interrompe(qapp, novo):
    p = novo()
    outra = EstadoCamera(alvo=(1.0, 2.0, 3.0), distancia=7.0, azimute=200.0, elevacao=-20.0)
    p.transicionar_camera(DEST, duracao_ms=1000)  # longa: CI lento nao chega ao destino antes do aplicar
    _rodar(qapp, 0.05)
    assert not _igual(p.estado_camera(), DEST.alvo, DEST.distancia)
    p.aplicar_camera(outra)
    assert _mesma(p.estado_camera(), outra) and _motor_igual(p, outra)
    n = len(_CenaFalsa.criadas[0].historico) if p.motor_ativo() == "obimcore" else 0
    _rodar(qapp, 0.3)
    assert _mesma(p.estado_camera(), outra) and _motor_igual(p, outra), "a transicao continuou depois de aplicar_camera"
    if p.motor_ativo() == "obimcore":
        assert all(h == _CenaFalsa.criadas[0].historico[n - 1] for h in _CenaFalsa.criadas[0].historico[n:])
    assert not _timers16(p)


@pytest.mark.parametrize("ms", [0, -5])
def test_duracao_zero_aplica_na_hora(qapp, novo, ms):
    p = novo()
    p.transicionar_camera(DEST, duracao_ms=ms)
    assert _mesma(p.estado_camera(), DEST) and _motor_igual(p, DEST) and not _timers16(p)


def test_clique_fora_ou_antes_do_quadro_sem_valueerror(qapp, novo):
    p = novo()
    obim = p.motor_ativo() == "obimcore"
    pontos = [(10.0, 10.0), (-1.0, 5.0), (5.0, -3.0), (float(p.width()), 5.0), (5.0, float(p.height())), (1e6, 1e6)]
    for x, y in pontos:  # obimcore: Cena sem 1o quadro (pronto=False) levanta ValueError para tudo
        r = p.selecionar_em(x, y)
        assert r is None or isinstance(r, str)
        if obim:
            assert r is None
    if obim:
        cena = _CenaFalsa.criadas[0]
        assert cena.sel, "selecionar_em deve usar Cena.selecionar"
        cena.pronto, cena.resposta = True, GA
        assert p.selecionar_em(5.0, 5.0) == GA and p.guid_selecionado() == GA
        for x, y in pontos[1:]:
            assert p.selecionar_em(x, y) is None


class _CarregadorFalso:
    def __init__(self, caminho, **opcoes):
        self.saidas = [_lote((GA, GB)), _lote((GC,)), ResumoCarga("concluido", None, 3, 3, 3, 9, 2)]
        self.iniciar, self.aguardar = lambda: None, lambda timeout=None: True

    def cancelar(self): self.saidas = []  # noqa: E704
    def obter(self, timeout=0.0): return self.saidas.pop(0) if self.saidas else None  # noqa: E704


def test_carga_termina_em_enquadrar_tudo(qapp, novo, monkeypatch):
    monkeypatch.setattr(mod_adaptador, "CarregadorMalhas", _CarregadorFalso)
    m = _mod()
    original, chamadas = m.PainelViewport3D.enquadrar_tudo, []
    monkeypatch.setattr(m.PainelViewport3D, "enquadrar_tudo",
                        lambda self, *a, **k: (chamadas.append(1), original(self, *a, **k))[1])
    p = novo(lotes=())
    p.mostrar_dialogos = False
    fim, avisos = [], _avisos(p)
    p.carga_terminou.connect(fim.append)
    antes = p.estado_camera()
    p.abrir_ifc("modelo.ifc")
    assert _esperar(qapp, lambda: fim, 5.0)
    assert chamadas, "o fim da carga deve passar por PainelViewport3D.enquadrar_tudo"
    assert _esperar(qapp, lambda: _enquadrado(p, antes, *AN.caixa_nucleo)), f"carga: {p.estado_camera()}"
    assert any(ms == 4000 for _, ms in avisos)
    if p.motor_ativo() == "obimcore":
        assert "enquadrar" not in _CenaFalsa.criadas[0].chamadas, "Cena.enquadrar() direto ignora os distantes"


def test_main_window_aviso_vai_a_barra(qapp):
    from openbim_app.main_window import MainWindow
    w = MainWindow()
    w.show_error_dialogs = False
    try:
        w.viewport_3d.aviso_estado.emit("aviso de teste", 4000)
        assert w.statusBar().currentMessage() == "aviso de teste"
    finally:
        w.close()
        w.deleteLater()
        _rodar(qapp, 0.03)
