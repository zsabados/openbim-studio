# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N9a: selecao de varias pecas no viewport 3D (Ctrl+clique alterna).

Contrato: (1) `guids_selecionados() -> tuple[str, ...]` na ordem de selecao e `guid_selecionado()` = ultimo ou None;
(2) `selecionar_em(x, y, *, somar=False)` troca sem somar, alterna com somar, ignora fundo com somar e devolve o guid
atingido ou None; (3) no controlador: Ctrl+clique simples chama `selecionar_em(..., somar=True)` sem limpar no fundo,
Ctrl+arrasto nao seleciona (mantendo zoom no Modo B), clique sem Ctrl troca e no fundo limpa tudo; (4) `pivo_atual()` =
centro da caixa uniao local (sem somar `deslocamento`), ou centro do modelo sem selecao; (5) `enquadrar_selecao()`
enquadra a caixa uniao, e sem selecao devolve False com `aviso_estado` de 4000 ms; (6) `limpar()` do lote e troca de
modelo (`abrir_ifc` / `open_ifc`) esvaziam a selecao; (7) `selecao_mudou(tuple)` emite 1x por mudanca real e 0x se igual.
Mutantes -> testes: C1 M1 (set/sorted ou 1o em guid_selecionado) -> test_guids_selecionados_*; C2 M2 (somar limpa fundo
ou retorna None ao desmarcar) -> test_guids_selecionados_*, test_selecionar_em_*; C3 M3 (Ctrl+clique bloqueado/limpa ou
Ctrl+arrasto seleciona) -> test_controlador_*, test_qtest_*; C4 M4 (media de centros, so _guid_sel ou +deslocamento) ->
test_pivo_atual_*; C5 M5 (enquadra so ultima peca ou sem aviso 4000) -> test_enquadrar_selecao_*; C6 M6 (limpar/abrir_ifc
mantem _guids_sel) -> test_limpar_troca_*; C7 M7 (emite sem mudanca, 2x no fundo ou olha so _guid_sel) -> test_limpar_*.
"""
from __future__ import annotations

import dataclasses, importlib, inspect, time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent, QWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from openbim_app.camera_3d import EstadoCamera, aproximar_no_ponteiro, enquadrar_caixa, interpolar_camera, orbitar_em_pivo
from openbim_app.localidade import criar_aplicacao
from openbim_app.main_window import MainWindow
from openbim_app.navegacao_3d import AlvoNavegacao3D, ControladorNavegacao3D
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.painel_3d import PainelViewport3D
from openbim_app.viewport.viewport_qrhi import adaptador as mod_adaptador
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga

LARG, ALT = 400.0, 300.0
GEO = (500000.0, 7500000.0, 800.0)
GA, GB, GC, GD = "A" * 22, "B" * 22, "C" * 22, "D" * 22
# Caixas assimetricas disjuntas em X: uniao(GA, GB) = ((0,0,0), (20,12,8)), centro = (10,6,4) != media (8, 4.5, 3).
CAIXAS = {GA: ((0.0, 0.0, 0.0), (2.0, 2.0, 2.0)),
          GB: ((10.0, 4.0, 2.0), (20.0, 12.0, 8.0)),
          GC: ((60.0, 0.0, 0.0), (70.0, 10.0, 10.0))}
CAM0 = EstadoCamera(alvo=(35.0, 6.0, 5.0), distancia=90.0, azimute=-90.0, elevacao=30.0, proporcao=LARG / ALT)
CASA_IFC = Path(__file__).resolve().parent / "amostras" / "casa-simples.ifc"
E, M_, NB = Qt.LeftButton, Qt.MiddleButton, Qt.NoButton
SH, CT, AL, SEM = Qt.ShiftModifier, Qt.ControlModifier, Qt.AltModifier, Qt.NoModifier
_JANELAS: list[QWindow] = []


def _lote(pecas, desl=GEO, indice: int = 0) -> LoteMalha:
    n = len(pecas)
    v, o = np.zeros(3 * n, dtype=DTYPE_VERTICE), np.zeros(n, dtype=DTYPE_OBJETO)
    for i, item in enumerate(pecas):
        id_step, g, (mn, mx) = (10 + i, item[0], item[1]) if len(item) == 2 else item
        v["pos"][3 * i:3 * i + 3] = [mn, (mx[0], mn[1], mx[2]), (mn[0], mx[1], mx[2])]
        o[i] = (id_step, g.encode("ascii"), 3 * i, 3, 3 * i, 3, mn, mx)
    return LoteMalha(indice, v, np.arange(3 * n, dtype=np.uint32), o, np.array(desl, np.float64), 1, 1)


def _lote_padrao(guids=(GA, GB, GC), desl=GEO) -> LoteMalha:
    return _lote([(g, CAIXAS[g]) for g in guids], desl=desl)


def _igual_cam(a: EstadoCamera, b: EstadoCamera, atol: float = 1e-5) -> bool:
    return (np.allclose(a.alvo, b.alvo, atol=atol)
            and abs(a.distancia - b.distancia) <= atol * max(1.0, b.distancia)
            and abs(((a.azimute - b.azimute + 180.0) % 360.0) - 180.0) <= atol and abs(a.elevacao - b.elevacao) <= atol)


def _timers16(w: QWidget) -> list[QTimer]:
    return [t for t in w.findChildren(QTimer) if t.isActive() and t.interval() == 16]


def _soltar_tudo_qtest(app: QApplication) -> None:
    w = QWidget()
    w.resize(32, 32), w.show()
    try:
        alvo, presos = w.windowHandle() or w, app.mouseButtons()
        for b in (E, Qt.RightButton, M_):
            if presos & b:
                QTest.mouseRelease(alvo, b, SEM, QPoint(8, 8))
        for k in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt):
            QTest.keyRelease(alvo, k, SEM)
        if app.keyboardModifiers() != SEM:
            QTest.keyClick(alvo, Qt.Key_F24, SEM)
        app.processEvents()
    finally:
        w.close(), shiboken6.delete(w)


class _CenaFalsa:
    criadas: list[_CenaFalsa] = []

    def __init__(self, gl):
        self.w, self._host = QWidget(), QWindow()
        self._host.resize(200, 200), self._host.show()
        _JANELAS.append(j := QWindow(self._host))
        j.resize(200, 200), j.show()
        self.cam = {"alvo": (0.0, 0.0, 0.0), "distancia": 3.2, "azimute": -45.0, "elevacao": 30.0}
        self.chamadas, self.lotes, self.sel, self.pronto, self.resposta = [], [], [], True, None
        _CenaFalsa.criadas.append(self)

    def viewport_ptr(self): return shiboken6.getCppPointer(self.w)[0]  # noqa: E704
    def adicionar_lote(self, lote): self.lotes.append(lote); return len(self.lotes)  # noqa: E704,E702
    def relogio(self): return []  # noqa: E704

    def definir_camera(self, alvo=None, distancia=None, azimute=None, elevacao=None):
        for k, v in zip(("alvo", "distancia", "azimute", "elevacao"), (alvo, distancia, azimute, elevacao)):
            if v is not None:
                self.cam[k] = tuple(float(x) for x in v) if k == "alvo" else float(v)

    def selecionar(self, x, y):
        self.sel.append((x, y))
        if not self.pronto:
            raise ValueError("antes do 1o quadro")
        return self.resposta

    def __getattr__(self, nome):
        if nome not in ("iniciar", "parar", "limpar", "enquadrar", "parar_animacao"):
            raise AttributeError(nome)
        return lambda *a, **k: self.chamadas.append(nome)


class _AlvoFalso:
    def __init__(self):
        self.cam, self.pivo, self.acerta = CAM0, (10.0, 6.0, 4.0), None
        self.aplicadas, self.sel, self.limpou, self.tudo, self.selecao = [], [], 0, 0, 0

    def estado_camera(self): return self.cam  # noqa: E704
    def pivo_atual(self): return self.pivo  # noqa: E704
    def limpar_selecao(self): self.limpou += 1  # noqa: E704
    def enquadrar_tudo(self): self.tudo += 1  # noqa: E704
    def enquadrar_selecao(self): self.selecao += 1  # noqa: E704
    def aplicar_camera(self, cam, *a, **k): self.cam = cam; self.aplicadas.append(cam)  # noqa: E704,E702
    def selecionar_em(self, x: float, y: float, *, somar: bool = False):  # noqa: E301
        self.sel.append((float(x), float(y), bool(somar)))
        return self.acerta


@pytest.fixture(scope="module")
def qapp(): return criar_aplicacao([])  # noqa: E704


@pytest.fixture(autouse=True)
def _isolamento(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n9a"))
    _CenaFalsa.criadas.clear(), _JANELAS.clear()
    yield
    _soltar_tudo_qtest(qapp)
    for c in _CenaFalsa.criadas:
        if shiboken6.isValid(c._host):
            c._host.close(), shiboken6.delete(c._host)
    _CenaFalsa.criadas.clear(), _JANELAS.clear()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete), qapp.processEvents()


@pytest.fixture
def cena(qapp):
    alvo = _AlvoFalso()
    return alvo, ControladorNavegacao3D(alvo)


@pytest.fixture(params=["qrhi", "obimcore"])
def novo(request, qapp, monkeypatch):
    mod = importlib.import_module("openbim_app.viewport.painel_3d")
    if request.param == "obimcore":
        monkeypatch.setattr(mod, "_nome_plataforma", lambda: "xcb")
        monkeypatch.setattr(mod, "_carregar_obimcore", lambda: SimpleNamespace(Cena=_CenaFalsa, agora=lambda: 0.0))
    criados: list[PainelViewport3D] = []

    def fazer(*, lotes=(_lote_padrao(),)):
        p = mod.PainelViewport3D()
        p.mostrar_dialogos = False
        criados.append(p)
        assert p.motor_ativo() == request.param
        p.resize(int(LARG), int(ALT)), p.show(), p.layout().activate(), qapp.processEvents()
        for lt in lotes:
            p.adicionar_lote(lt)
        p.aplicar_camera(CAM0)
        return p

    yield fazer
    for p in reversed(criados):
        if shiboken6.isValid(p):
            p.fechar(), p.window().close()
            if shiboken6.isValid(p.window()):
                shiboken6.delete(p.window())
    qapp.sendPostedEvents(None, QEvent.DeferredDelete), qapp.processEvents()


def _mirar_caixa(p: PainelViewport3D, caixa, guid_resp: str | None) -> tuple[float, float]:
    alvo = tuple(float(v) for v in (np.asarray(caixa[0], float) + np.asarray(caixa[1], float)) / 2.0)
    p.aplicar_camera(dataclasses.replace(CAM0, alvo=alvo, distancia=25.0, azimute=-90.0, elevacao=30.0))
    if p.motor_ativo() == "obimcore":
        _CenaFalsa.criadas[-1].pronto, _CenaFalsa.criadas[-1].resposta = True, guid_resp
    s = p._superficies[0] if p._superficies and isinstance(p._superficies[0], QWidget) else p
    return s.width() / 2.0, s.height() / 2.0


def _mirar(p: PainelViewport3D, guid: str | None) -> tuple[float, float]:
    return _mirar_caixa(p, ((-60.0, -2.0, 90.0), (-58.0, 0.0, 92.0)), None) if guid is None else _mirar_caixa(p, CAIXAS[guid], guid)


def _ev(ctl: ControladorNavegacao3D, tipo, x: float, y: float, botao=NB, botoes=NB, mods=SEM) -> bool:
    return ctl.processar_evento(QMouseEvent(tipo, QPointF(x, y), QPointF(x, y), botao, botoes, mods), LARG, ALT)


def test_guids_selecionados_ordem_alternancia_e_ultimo_guid(novo):
    p = novo()
    assert p.guids_selecionados() == () and type(p.guids_selecionados()) is tuple and p.guid_selecionado() is None
    par = inspect.signature(PainelViewport3D.selecionar_em).parameters.get("somar")
    assert par is not None and par.kind is inspect.Parameter.KEYWORD_ONLY and par.default is False
    with pytest.raises(TypeError):
        p.selecionar_em(10.0, 10.0, True)  # type: ignore[misc]
    assert p.selecionar_em(*_mirar(p, GC)) == GC
    assert p.guids_selecionados() == (GC,) and type(p.guids_selecionados()) is tuple and p.guid_selecionado() == GC
    assert p.selecionar_em(*_mirar(p, GA), somar=True) == GA and p.selecionar_em(*_mirar(p, GB), somar=True) == GB
    assert p.guids_selecionados() == (GC, GA, GB) and p.guid_selecionado() == GB  # ordem de selecao, nao alfabetica
    assert p.selecionar_em(*_mirar(p, GA), somar=True) == GA and p.guids_selecionados() == (GC, GB) and p.guid_selecionado() == GB
    assert p.selecionar_em(*_mirar(p, GB), somar=True) == GB and p.guids_selecionados() == (GC,) and p.guid_selecionado() == GC
    assert p.selecionar_em(*_mirar(p, GA), somar=True) == GA and p.guids_selecionados() == (GC, GA) and p.guid_selecionado() == GA
    assert p.selecionar_em(*_mirar(p, GC), somar=True) == GC and p.guids_selecionados() == (GA,)
    assert p.selecionar_em(*_mirar(p, GA), somar=True) == GA and p.guids_selecionados() == () and p.guid_selecionado() is None
    assert p.selecionar_em(*_mirar(p, GB), somar=True) == GB and p.guids_selecionados() == (GB,)
    assert p.selecionar_em(*_mirar(p, GB), somar=True) == GB and p.guids_selecionados() == () and p.guid_selecionado() is None


def test_selecionar_em_troca_sem_somar_e_preserva_no_fundo_com_somar(novo):
    p = novo()
    p.selecionar_em(*_mirar(p, GA)), p.selecionar_em(*_mirar(p, GB), somar=True)
    fx, fy = _mirar(p, None)
    for x, y in ((fx, fy), (-2.0, 10.0), (LARG, 10.0), (10.0, ALT), (float("nan"), 10.0)):
        assert p.selecionar_em(x, y, somar=True) is None and p.guids_selecionados() == (GA, GB) and p.guid_selecionado() == GB
    if p.motor_ativo() == "obimcore":
        cena = _CenaFalsa.criadas[-1]
        cena.pronto, cena.resposta = False, GC
        assert p.selecionar_em(10.0, 10.0, somar=True) is None and p.guids_selecionados() == (GA, GB)
    assert p.selecionar_em(*_mirar(p, GB)) == GB and p.guids_selecionados() == (GB,) and p.guid_selecionado() == GB
    p.selecionar_em(*_mirar(p, GA), somar=True)
    assert p.selecionar_em(*_mirar(p, GC), somar=False) == GC and p.guids_selecionados() == (GC,)
    assert p.selecionar_em(*_mirar(p, None)) is None and p.guids_selecionados() == () and p.guid_selecionado() is None
    assert p.selecionar_em(*_mirar(p, None), somar=True) is None and p.guids_selecionados() == ()


@pytest.mark.parametrize("modo", ["A", "B"])
def test_controlador_ctrl_clique_ctrl_arrasto_e_modificadores(cena, modo):
    alvo, ctl = cena
    inspect.signature(AlvoNavegacao3D.selecionar_em).bind(alvo, 10.0, 20.0, somar=True)
    ctl.definir_modo(modo)
    alvo.acerta = GA
    _ev(ctl, QEvent.MouseButtonPress, 50, 60, E, E, CT), _ev(ctl, QEvent.MouseButtonRelease, 50, 60, E, NB, CT)
    _ev(ctl, QEvent.MouseButtonPress, 50, 60, E, E, CT), _ev(ctl, QEvent.MouseMove, 54, 60, NB, E, CT)
    _ev(ctl, QEvent.MouseButtonRelease, 54, 60, E, NB, CT)  # <= LIMITE_ARRASTO (4.0): ainda e clique
    assert alvo.sel == [(50.0, 60.0, True), (54.0, 60.0, True)] and alvo.limpou == 0

    alvo.acerta = None
    _ev(ctl, QEvent.MouseButtonPress, 25, 35, E, E, CT), _ev(ctl, QEvent.MouseButtonRelease, 25, 35, E, NB, CT)
    assert alvo.sel[-1] == (25.0, 35.0, True) and alvo.limpou == 0

    n_sel, alvo.acerta, alvo.cam, alvo.aplicadas = len(alvo.sel), GB, CAM0, []
    _ev(ctl, QEvent.MouseButtonPress, 100, 100, E, E, CT), _ev(ctl, QEvent.MouseMove, 100, 60, NB, E, CT)
    _ev(ctl, QEvent.MouseButtonRelease, 100, 60, E, NB, CT)
    assert len(alvo.sel) == n_sel and alvo.limpou == 0
    assert _igual_cam(alvo.cam, aproximar_no_ponteiro(CAM0, 1.0, 100.0, 60.0, LARG, ALT)) if modo == "B" else alvo.aplicadas == []

    alvo.acerta = GC
    _ev(ctl, QEvent.MouseButtonPress, 70, 80, E, E, SEM), _ev(ctl, QEvent.MouseButtonRelease, 70, 80, E, NB, SEM)
    assert alvo.sel[-1] == (70.0, 80.0, False) and alvo.limpou == 0
    alvo.acerta = None
    _ev(ctl, QEvent.MouseButtonPress, 12, 14, E, E, SEM), _ev(ctl, QEvent.MouseButtonRelease, 12, 14, E, NB, SEM)
    assert alvo.sel[-1] == (12.0, 14.0, False) and alvo.limpou == 1

    n_sel, alvo.acerta = len(alvo.sel), GA
    for mods in (SH, AL, CT | SH, CT | AL):
        _ev(ctl, QEvent.MouseButtonPress, 80, 80, E, E, mods), _ev(ctl, QEvent.MouseButtonRelease, 80, 80, E, NB, mods)
    ctl.iniciar_voo_teclado()
    _ev(ctl, QEvent.MouseButtonPress, 80, 80, E, E, CT), _ev(ctl, QEvent.MouseButtonRelease, 80, 80, E, NB, CT)
    assert not ctl.em_voo() and len(alvo.sel) == n_sel and alvo.limpou == 1


def test_qtest_superficie_fluxo_completo_ctrl_clique_arrasto_e_fundo(qapp):
    pecas_tela = [(GA, ((-7.0, -1.0, -1.0), (-5.0, 1.0, 1.0))),
                  (GB, ((-1.0, -1.0, -1.0), (1.0, 1.0, 1.0))),
                  (GC, ((5.0, -1.0, -1.0), (7.0, 1.0, 1.0)))]
    cam_frente = EstadoCamera(alvo=(0.0, 0.0, 0.0), distancia=20.0, azimute=-90.0, elevacao=0.0, proporcao=LARG / ALT)
    p = PainelViewport3D()
    p.mostrar_dialogos = False
    p.resize(int(LARG), int(ALT)), p.show(), p.layout().activate(), qapp.processEvents()
    try:
        p.adicionar_lote(_lote(pecas_tela, desl=GEO)), p.aplicar_camera(cam_frente)
        sup, sinais = p._superficies[0], []
        pt_ga, pt_gb, pt_gc, pt_fundo = QPoint(86, 150), QPoint(200, 150), QPoint(314, 150), QPoint(20, 20)
        p.selecao_mudou.connect(sinais.append)
        QTest.mouseClick(sup, E, SEM, pt_ga), QTest.mouseClick(sup, E, CT, pt_gc)
        assert p.guids_selecionados() == (GA, GC) and sinais == [(GA,), (GA, GC)]
        QTest.mouseClick(sup, E, CT, pt_fundo)
        for modo in ("A", "B"):
            p.navegacao.definir_modo(modo)
            QTest.mousePress(sup, E, CT, pt_gb)
            QApplication.sendEvent(sup, QMouseEvent(QEvent.MouseMove, QPointF(200, 90), sup.mapToGlobal(QPointF(200, 90)), NB, E, CT))
            QTest.mouseRelease(sup, E, CT, QPoint(200, 90))
        assert p.estado_camera().distancia < cam_frente.distancia and p.guids_selecionados() == (GA, GC) and len(sinais) == 2
        p.navegacao.definir_modo("A"), p.aplicar_camera(cam_frente)
        QTest.mouseClick(sup, E, CT, pt_ga), QTest.mouseClick(sup, E, CT, pt_gb)
        QTest.mouseClick(sup, E, SEM, pt_ga), QTest.mouseClick(sup, E, CT, pt_gb), QTest.mouseClick(sup, E, SEM, pt_fundo)
        assert p.guids_selecionados() == () and p.guid_selecionado() is None
        assert sinais == [(GA,), (GA, GC), (GC,), (GC, GB), (GA,), (GA, GB), ()] and all(type(x) is tuple for x in sinais)
    finally:
        p.fechar(), p.close(), shiboken6.delete(p)


def test_pivo_atual_caixa_uniao_sem_deslocamento_e_orbita(novo):
    p = novo()
    assert np.allclose(p.pivo_atual(), (35.0, 6.0, 5.0), atol=1e-6)  # modelo local, sem GEO=(500000,7500000,800)
    p.selecionar_em(*_mirar(p, GA))
    assert np.allclose(p.pivo_atual(), (1.0, 1.0, 1.0), atol=1e-6)
    p.selecionar_em(*_mirar(p, GB), somar=True)
    assert p.guids_selecionados() == (GA, GB) and np.allclose(p.pivo_atual(), (10.0, 6.0, 4.0), atol=1e-6)
    p.aplicar_camera(CAM0)
    cam_base, sup = p.estado_camera(), p._superficies[0]
    QApplication.sendEvent(sup, QMouseEvent(QEvent.MouseButtonPress, QPointF(100, 100), QPointF(100, 100), M_, M_, SH))
    QApplication.sendEvent(sup, QMouseEvent(QEvent.MouseMove, QPointF(130, 85), QPointF(130, 85), NB, M_, SH))
    QApplication.sendEvent(sup, QMouseEvent(QEvent.MouseButtonRelease, QPointF(130, 85), QPointF(130, 85), M_, NB, SH))
    assert _igual_cam(p.estado_camera(), orbitar_em_pivo(cam_base, 30.0, -15.0, (10.0, 6.0, 4.0)))
    p.selecionar_em(*_mirar(p, GA), somar=True)
    assert p.guids_selecionados() == (GB,) and np.allclose(p.pivo_atual(), (15.0, 8.0, 5.0), atol=1e-6)
    p.selecionar_em(*_mirar(p, GB), somar=True)
    assert p.guids_selecionados() == () and np.allclose(p.pivo_atual(), (35.0, 6.0, 5.0), atol=1e-6)
    p.limpar()
    assert np.allclose(p.pivo_atual(), (0.0, 0.0, 0.0), atol=1e-6)


def test_enquadrar_selecao_caixa_uniao_transicao_e_aviso_sem_selecao(novo, monkeypatch):
    relogio = [100.0]
    monkeypatch.setattr(time, "perf_counter", lambda: relogio[0])
    p, avisos = novo(), []
    p.aviso_estado.connect(lambda txt, ms: avisos.append((txt, ms)))
    cam_ini = p.estado_camera()
    assert p.enquadrar_selecao(duracao_ms=0) is False
    assert len(avisos) == 1 and isinstance(avisos[0][0], str) and avisos[0][0] and avisos[0][1] == 4000
    assert _igual_cam(p.estado_camera(), cam_ini)

    p.selecionar_em(*_mirar(p, GA)), p.selecionar_em(*_mirar(p, GB), somar=True), p.aplicar_camera(CAM0)
    esp = enquadrar_caixa(p.estado_camera(), (0.0, 0.0, 0.0), (20.0, 12.0, 8.0))
    assert abs(esp.distancia - enquadrar_caixa(p.estado_camera(), *CAIXAS[GB]).distancia) > 5.0
    assert p.enquadrar_selecao(duracao_ms=0) is True and len(avisos) == 1 and _igual_cam(p.estado_camera(), esp)

    p.aplicar_camera(CAM0)
    origem = p.estado_camera()
    destino = dataclasses.replace(enquadrar_caixa(origem, (0.0, 0.0, 0.0), (20.0, 12.0, 8.0)),
                                  fov=origem.fov, proporcao=origem.proporcao)
    assert p.enquadrar_selecao() is True and len(timers := _timers16(p)) == 1
    relogio[0] = 100.075
    timers[0].timeout.emit()
    assert _igual_cam(p.estado_camera(), interpolar_camera(origem, destino, 0.5))
    relogio[0] = 100.150
    timers[0].timeout.emit()
    assert not _timers16(p) and _igual_cam(p.estado_camera(), destino)

    p.selecionar_em(*_mirar(p, GA), somar=True), p.selecionar_em(*_mirar(p, GB), somar=True)
    cam_fim = p.estado_camera()
    assert p.enquadrar_selecao(duracao_ms=0) is False
    assert len(avisos) == 2 and avisos[1][1] == 4000 and _igual_cam(p.estado_camera(), cam_fim)


def test_guid_repetido_em_lotes_diferentes_une_caixa_e_nao_duplica(novo):
    pedaco_0, pedaco_1 = ((0.0, 0.0, 0.0), (2.0, 10.0, 2.0)), ((6.0, 0.0, 0.0), (8.0, 2.0, 6.0))
    p = novo(lotes=(_lote([(10, GD, pedaco_0)], desl=GEO, indice=0),
                    _lote([(20, GD, pedaco_1), (21, GB, CAIXAS[GB])], desl=GEO, indice=1)))
    sinais: list[tuple[str, ...]] = []
    p.selecao_mudou.connect(sinais.append)
    assert p.selecionar_em(*_mirar_caixa(p, pedaco_0, GD)) == GD and p.guids_selecionados() == (GD,)
    assert p.selecionar_em(*_mirar_caixa(p, pedaco_1, GD), somar=True) == GD
    assert p.guids_selecionados() == () and p.guid_selecionado() is None and sinais == [(GD,), ()]
    p.selecionar_em(*_mirar_caixa(p, pedaco_0, GD), somar=True), p.selecionar_em(*_mirar(p, GB), somar=True)
    assert p.guids_selecionados() == (GD, GB) and np.allclose(p.pivo_atual(), (10.0, 6.0, 4.0), atol=1e-6)
    p.aplicar_camera(CAM0)
    esp = enquadrar_caixa(p.estado_camera(), (0.0, 0.0, 0.0), (20.0, 12.0, 8.0))
    assert p.enquadrar_selecao(duracao_ms=0) is True and _igual_cam(p.estado_camera(), esp)


def test_limpar_troca_de_modelo_e_contagem_exata_selecao_mudou(novo, qapp, monkeypatch):
    class _CarregadorFalso:
        def __init__(self, caminho, **opcoes):
            self.saidas = [_lote_padrao((GA, GC)), ResumoCarga("concluido", None, 2, 2, 2, 6, 1)]
            self.iniciar, self.aguardar = lambda: None, lambda timeout=None: True
        def cancelar(self): self.saidas = []  # noqa: E704,E301
        def obter(self, timeout=0.0): return self.saidas.pop(0) if self.saidas else None  # noqa: E704,E301

    def drenar(vp: PainelViewport3D) -> None:
        for _ in range(5):
            for t in _timers16(vp):
                t.timeout.emit()

    monkeypatch.setattr(mod_adaptador, "CarregadorMalhas", _CarregadorFalso)
    p, sinais = novo(), []
    p.selecao_mudou.connect(sinais.append), p.limpar_selecao()
    assert p.selecionar_em(*_mirar(p, None)) is None and p.selecionar_em(*_mirar(p, None), somar=True) is None
    p.limpar()
    assert sinais == []

    p.adicionar_lote(_lote_padrao())
    assert p.selecionar_em(*_mirar(p, GB)) == GB and sinais == [(GB,)]
    assert p.selecionar_em(*_mirar(p, GB)) == GB and len(sinais) == 1
    assert p.selecionar_em(*_mirar(p, GA), somar=True) == GA and sinais[-1] == (GB, GA) and len(sinais) == 2
    assert p.selecionar_em(*_mirar(p, None), somar=True) is None and len(sinais) == 2
    assert p.selecionar_em(*_mirar(p, GA)) == GA and sinais[-1] == (GA,) and len(sinais) == 3
    p.limpar_selecao(), p.limpar_selecao()
    assert sinais[-1] == () and len(sinais) == 4

    p.selecionar_em(*_mirar(p, GA)), p.selecionar_em(*_mirar(p, GC), somar=True), p.limpar(), p.limpar()
    assert p.guids_selecionados() == () and p.guid_selecionado() is None and sinais[-1] == () and len(sinais) == 7

    p.adicionar_lote(_lote_padrao()), p.selecionar_em(*_mirar(p, GA)), p.selecionar_em(*_mirar(p, GB), somar=True)
    p.abrir_ifc(str(CASA_IFC))
    assert p.guids_selecionados() == () and p.guid_selecionado() is None
    drenar(p)
    assert not _timers16(p) and p.guids_selecionados() == () and sinais[-1] == () and len(sinais) == 10
    p.abrir_ifc(str(CASA_IFC)), drenar(p)
    assert len(sinais) == 10 and all(type(x) is tuple for x in sinais)

    w = MainWindow()
    w.show_error_dialogs = False
    w.resize(int(LARG), int(ALT)), w.show(), w.viewport_3d.layout().activate(), qapp.processEvents()
    try:
        vp, ev_w = w.viewport_3d, []
        vp.adicionar_lote(_lote_padrao()), vp.selecao_mudou.connect(ev_w.append)
        vp.selecionar_em(*_mirar(vp, GA)), vp.selecionar_em(*_mirar(vp, GB), somar=True)
        assert w.open_ifc(str(CASA_IFC)) is None
        drenar(vp)
        assert vp.guids_selecionados() == () and vp.guid_selecionado() is None and ev_w == [(GA,), (GA, GB), ()]
    finally:
        w.close(), shiboken6.delete(w)
