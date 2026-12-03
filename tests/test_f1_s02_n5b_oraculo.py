# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N5b (T3): Cubo de vistas sobre a viewport 3D e menu Vista.

CONTRATO (nao mudar sem revisao), nos dois motores (reserva CuboViewport real e obimcore simulado pelos ganchos
`_nome_plataforma`/`_carregar_obimcore`, Cena falsa com QWindow interna como no N4b):
- `PainelViewport3D.cubo_vistas` -> CuboDeVistas; `aplicar_camera` chama `sincronizar_camera(az, el)`.
- `orientacao_escolhida(az, el)` (face, quina, canto, casinha) -> transicao de 150 ms (QTimer de 16 ms, como no N3) com
  az/el do preset e MESMO alvo e distancia em todo o caminho; `orbita_arrastada(dx, dy)` -> na hora,
  `orbitar_em_pivo(cam, dx, dy, pivo_atual())` (graus_por_px padrao).
- obimcore: cubo numa subjanela propria (`cubo.window()` nao e a janela do painel) com Qt.Tool, FramelessWindowHint,
  WindowDoesNotAcceptFocus e WA_ShowWithoutActivating. qrhi: `cubo.parentWidget() is painel`, fora do layout.
- Ancorado no canto superior direito (borda direita e topo a no maximo 24 px do canto, inteiro dentro do painel),
  acompanhando redimensionar, mover a janela e esconder/mostrar; oculto se o painel for menor que o cubo, visivel se
  sobrar 48 px; nunca infla `minimumSizeHint` do painel.
- Clique real (entregue a QWindow de topo do cubo, como o sistema faria; offscreen nao respeita mascara de subjanela)
  onde `regiao_em(x, y) is None` chega a superficie 3D: `selecionar_em` recebe o ponto EM COORDENADAS DO PAINEL (+-1 px)
  e a peca atras fica selecionada. Clique em face nao chama `selecionar_em`.
- `fechar()` (e `MainWindow.close()`) nao deixa top-level visivel de sobra; `fechar()` duplo sem erro.
- Menu da MainWindow cujo titulo sem "&" e "Vista": acoes (texto sem "&") FACES_PT, "Isométrica"
  (= orientacao_preset("Frente+Direita+Topo")), "Vista inicial" (= cubo_vistas.vista_inicial() no momento do clique),
  "Enquadrar tudo" e "Enquadrar seleção" (= enquadrar_caixa da caixa total / da peca selecionada), todas em 150 ms.
MUTANTES (20, todos mortos): borda engole clique / repassa sem mapear -> test_borda_*; cubo no layout, minimo
inflado, canto errado, nao oculta, nao segue mover/esconder, subjanela sem flags -> test_ancorado_*, test_janela_*;
sem sincronizar -> test_sincroniza_*; transicao muda alvo/distancia, sem animacao, cubo transparente ao mouse ->
test_clique_*, test_menu_*; pivo errado -> test_arrasto_*; subjanela sobrevive -> test_fechar_*; menu sem acao, Topo no
lugar de Frente, vista inicial lida na construcao, Enquadrar selecao = tudo -> test_menu_*.
"""
import dataclasses
import importlib
import random
import time
from types import SimpleNamespace

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from openbim_app.camera_3d import EstadoCamera, enquadrar_caixa, orbitar_em_pivo
from openbim_app.cubo_vistas import FACES_PT, CuboDeVistas, orientacao_preset
from openbim_app.localidade import criar_aplicacao
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from test_f1_pre_t01_janela_oraculo import _conferir_invariantes_layout

GA, GB, GP = "A" * 22, "B" * 22, "P" * 22
CAIXAS = {GA: ((0, 0, 0), (10, 10, 3)), GB: ((30, 0, 0), (40, 10, 3)), GP: ((-500, -500, 0), (500, 500, 3))}
CAMX = EstadoCamera(alvo=(5.0, 5.0, 1.5), distancia=60.0, azimute=10.0, elevacao=20.0)  # longe de todo preset
TOPO = EstadoCamera(alvo=(0.0, 0.0, 1.5), distancia=50.0, azimute=-90.0, elevacao=89.0)  # GP cobre a tela toda
INICIAL = (120.0, -20.0)
FOLGA, SOBRA = 24, 48
_JANELAS = []


@pytest.fixture
def qapp(): return criar_aplicacao([])  # noqa: E704


def _mod(): return importlib.import_module("openbim_app.viewport.painel_3d")  # noqa: E704
def _timers16(p): return [t for t in p.findChildren(QTimer) if t.isActive() and t.interval() == 16]  # noqa: E704
def _dang(a, b): return abs((a - b + 180.0) % 360.0 - 180.0)  # noqa: E704


def _rodar(app, seg):
    fim = time.perf_counter() + seg
    while time.perf_counter() < fim:
        app.processEvents(), time.sleep(0.002)


def _lote(guids):
    v = np.zeros(3 * len(guids), dtype=DTYPE_VERTICE)
    o = np.zeros(len(guids), dtype=DTYPE_OBJETO)
    for i, g in enumerate(guids):
        mn, mx = CAIXAS[g]
        v["pos"][3 * i:3 * i + 3] = [mn, (mx[0], mn[1], mx[2]), (mn[0], mx[1], mx[2])]
        o[i] = (10 + i, g.encode(), 3 * i, 3, 3 * i, 3, mn, mx)
    return LoteMalha(0, v, np.arange(3 * len(guids), dtype=np.uint32), o, np.zeros(3, np.float64), 1, 1)


def _caixa(*guids):
    return (np.min([CAIXAS[g][0] for g in guids], axis=0).astype(float),
            np.max([CAIXAS[g][1] for g in guids], axis=0).astype(float))


class _CenaFalsa:
    """Imita obimcore.Cena com QWidget + QWindow filha visivel (sem createWindowContainer para evitar segfault em offscreen)."""
    criadas = []

    def __init__(self, gl):
        self.w, self._host = QWidget(), QWindow()
        self._host.resize(200, 200), self._host.show()
        _JANELAS.append(j := QWindow(self._host))
        j.resize(200, 200), j.show()
        self.resposta = None
        _CenaFalsa.criadas.append(self)

    def viewport_ptr(self): return shiboken6.getCppPointer(self.w)[0]  # noqa: E704
    def adicionar_lote(self, lote): return 1  # noqa: E704
    def definir_camera(self, alvo=None, distancia=None, azimute=None, elevacao=None): pass  # noqa: E704
    def selecionar(self, x, y): return self.resposta  # noqa: E704
    def estatisticas(self): return {}  # noqa: E704

    def __getattr__(self, nome):
        if nome in ("iniciar", "parar", "limpar", "enquadrar", "parar_animacao"):
            return lambda *a, **k: None
        raise AttributeError(nome)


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


def _visiveis(): return {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()}  # noqa: E704


@pytest.fixture
def novo(qapp, motor):
    criados, antes = [], _visiveis()

    def fazer(guids=(GA, GB), cam=CAMX):
        p = _mod().PainelViewport3D()
        criados.append(p)
        assert p.motor_ativo() == motor
        p.resize(400, 300), p.show(), p.adicionar_lote(_lote(guids)), _rodar(qapp, 0.03)
        p.aplicar_camera(cam)
        return p
    yield fazer
    for p in reversed(criados):
        if shiboken6.isValid(p):
            p.fechar(), p.close()
    _rodar(qapp, 0.03)
    assert _visiveis() <= antes, "sobrou top-level visivel depois de fechar()"
    for p in reversed(criados):
        if shiboken6.isValid(p):
            topo = p.window()
            if shiboken6.isValid(topo):
                shiboken6.delete(topo)


def _rect_global(w): return QRect(w.mapToGlobal(QPoint(0, 0)), w.size())  # noqa: E704


def _ancorado(p, ctx=""):
    cv = p.cubo_vistas
    rp, rc = _rect_global(p), _rect_global(cv)
    assert cv.isVisible(), f"[{ctx}] cubo oculto com painel {p.size()}"
    assert rp.contains(rc), f"[{ctx}] cubo {rc} fora do painel {rp}"
    assert 0 <= rp.right() - rc.right() <= FOLGA and 0 <= rc.top() - rp.top() <= FOLGA, (
        f"[{ctx}] cubo {rc} nao ancorado no canto superior direito de {rp}")


def _regra_cubo(p, ctx):
    cv, w, h = p.cubo_vistas, p.width(), p.height()
    if w < cv.width() or h < cv.height():
        assert not cv.isVisible(), f"[{ctx}] painel {w}x{h} menor que o cubo e o cubo segue visivel"
    elif w >= cv.width() + SOBRA and h >= cv.height() + SOBRA or cv.isVisible():
        _ancorado(p, ctx)


def _clicar(cv, x, y):
    """Clique real: entra pela QWindow de topo do cubo (subjanela ou janela do painel), roteado pelo Qt."""
    topo = cv.window()
    pos = cv.mapTo(topo, QPoint(int(x), int(y)))
    QTest.mouseClick(topo.windowHandle(), Qt.LeftButton, Qt.NoModifier, pos)


def _espiar_selecao(p):
    vistos, original = [], p.selecionar_em

    p.selecionar_em = lambda x, y: vistos.append((float(x), float(y))) or original(x, y)
    return vistos


def _ponto_de_face(cv):
    """Ponto de uma face pura com vizinhanca de 3 px na mesma regiao (robusto a arredondamento)."""
    for y in range(10, cv.height() - 10, 2):
        for x in range(10, cv.width() - 10, 2):
            r = cv.regiao_em(x, y)
            if r in FACES_PT and all(cv.regiao_em(x + a, y + b) == r for a in (-3, 3) for b in (-3, 3)):
                return x, y, r
    raise AssertionError("nenhuma face pura no cubo")


def _ponto_de_canto_ou_quina(cv):
    pts = {}
    for y in range(10, cv.height() - 10):
        for x in range(10, cv.width() - 10):
            r = cv.regiao_em(x, y)
            if r and "+" in r:
                pts.setdefault(r, []).append((x, y))
    r, grupo = max(pts.items(), key=lambda kv: (kv[0].count("+"), len(kv[1])))
    cx = sum(x for x, _ in grupo) / len(grupo)
    cy = sum(y for _, y in grupo) / len(grupo)
    x, y = min(grupo, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    return x, y, r


def _transita(qapp, p, acionar, alvo, dist, az, el, fixos=True):
    """Aciona e acompanha com relogio deterministico: anima no QTimer de 16 ms, passa por quadro intermediario, >=150 ms."""
    antes = p.estado_camera()
    relogio = [1000.0]
    orig_perf = time.perf_counter
    time.perf_counter = lambda: relogio[0]
    try:
        acionar()
        ini = p.estado_camera()
        assert _timers16(p), "a troca de vista deve animar num QTimer de 16 ms (transicao de 150 ms)"
        assert not (_dang(ini.azimute, az) < 1e-6 and abs(ini.elevacao - el) < 1e-6
                    and np.allclose(ini.alvo, alvo) and abs(ini.distancia - dist) < 1e-6), "destino aplicado na hora"

        def _chegou(c):
            return (_dang(c.azimute, az) < 1e-9 and abs(c.elevacao - el) < 1e-9
                    and np.allclose(c.alvo, alvo, atol=1e-6) and abs(c.distancia - dist) < 1e-6 * max(1.0, dist))

        def _esperar_passo(cond, seg=0.5):
            fim = time.monotonic() + seg
            while not cond() and time.monotonic() < fim:
                qapp.processEvents()
                if fixos:
                    c = p.estado_camera()
                    assert np.allclose(c.alvo, antes.alvo, atol=1e-9) and abs(c.distancia - antes.distancia) < 1e-9, (
                        f"a transicao de orientacao mudou alvo/distancia: {c}")
                time.sleep(0.002)
            return cond()

        # Quadro intermediario (75 ms): ja saiu da origem, nao chegou ao destino e timer segue ativo
        relogio[0] = 1000.075
        assert _esperar_passo(lambda: p.estado_camera() != antes), "transicao nao produziu quadro intermediario"
        c_meio = p.estado_camera()
        assert _timers16(p) and not _chegou(c_meio), f"chegou cedo demais em 75 ms: {c_meio}"

        # Pouco antes de 150 ms (140 ms): ainda nao concluiu
        relogio[0] = 1000.140
        _esperar_passo(lambda: False, seg=0.025)
        assert _timers16(p) and not _chegou(p.estado_camera()), "transicao concluiu antes de 150 ms"

        # Apos 150 ms (155 ms): conclui no destino exato e para o timer
        relogio[0] = 1000.155
        assert _esperar_passo(lambda: not _timers16(p) and _chegou(p.estado_camera())), (
            f"nao chegou a az={az} el={el} alvo={alvo} d={dist}: {p.estado_camera()}")
    finally:
        time.perf_counter = orig_perf


def test_ancorado_motor_e_minimo(qapp, novo):
    p = novo()
    cv = p.cubo_vistas
    assert isinstance(cv, CuboDeVistas) and p.cubo_vistas is cv
    _ancorado(p, "400x300")
    if p.motor_ativo() == "obimcore":
        topo = cv.window()
        assert topo is not p.window(), "no obimcore o cubo deve ficar numa subjanela (a QWindow nativa cobre irmaos)"
        f = topo.windowFlags()
        for flag in (Qt.Tool, Qt.FramelessWindowHint, Qt.WindowDoesNotAcceptFocus):
            assert f & flag == flag, f"subjanela sem {flag}"
        assert topo.testAttribute(Qt.WA_ShowWithoutActivating)
    else:
        assert cv.parentWidget() is p and cv.window() is p.window(), "na reserva o cubo e filho direto do painel"
    mh = p.minimumSizeHint().expandedTo(p.minimumSize())
    assert mh.width() < cv.width() and mh.height() < cv.height(), f"o cubo inflou o minimo do painel: {mh}"
    for w, h in ((100, 300), (400, 90), (60, 60), (520, 410)):
        p.resize(w, h), _rodar(qapp, 0.02)
        assert p.size().width() == w and p.size().height() == h, f"painel nao aceitou {w}x{h}: {p.size()}"
        _regra_cubo(p, f"{w}x{h}")
    p.move(p.pos() + QPoint(45, 35)), _rodar(qapp, 0.02)
    _ancorado(p, "painel avulso movido")
    p.hide(), _rodar(qapp, 0.02)
    assert not cv.isVisible(), "painel escondido e o cubo segue visivel"
    p.show(), _rodar(qapp, 0.02)
    _ancorado(p, "mostrado de novo")


def test_sincroniza_em_aplicar_camera(qapp, novo):
    p = novo()
    cv = p.cubo_vistas
    c = (cv.width() / 2, cv.height() / 2)  # centro do widget = centro da face de frente para a camera
    for az, el, face in ((0.0, 0.0, "Direita"), (180.0, 0.0, "Esquerda"), (-90.0, 89.0, "Topo"), (90.0, 0.0, "Trás")):
        p.aplicar_camera(dataclasses.replace(CAMX, azimute=az, elevacao=el))
        assert cv.regiao_em(*c) == face, f"cubo nao acompanhou aplicar_camera(az={az}, el={el})"


def test_clique_na_face_e_na_casinha_transiciona(qapp, novo):
    p = novo()
    cv, sel = p.cubo_vistas, _espiar_selecao(p)
    x, y, face = _ponto_de_face(cv)
    az, el = orientacao_preset(face)
    _transita(qapp, p, lambda: _clicar(cv, x, y), CAMX.alvo, CAMX.distancia, az, el)
    assert sel == [], "clique na face do cubo nao pode ir a selecao 3D"
    assert cv.regiao_em(cv.width() / 2, cv.height() / 2) is not None
    p.aplicar_camera(CAMX)
    cv.definir_vista_inicial(*INICIAL)
    assert cv.regiao_em(13, 13) == "casinha"
    _transita(qapp, p, lambda: _clicar(cv, 13, 13), CAMX.alvo, CAMX.distancia, *INICIAL)
    assert sel == []
    p.aplicar_camera(CAMX)
    cx, cy, reg = _ponto_de_canto_ou_quina(cv)
    q = orientacao_preset(reg)
    _transita(qapp, p, lambda: _clicar(cv, cx, cy), CAMX.alvo, CAMX.distancia, *q)
    assert sel == []


def test_borda_transparente_seleciona_atras(qapp, novo, motor):
    p = novo(guids=(GP,), cam=TOPO)
    cv = p.cubo_vistas
    if motor == "obimcore":
        _CenaFalsa.criadas[-1].resposta = GP
    p.limpar_selecao()
    sel = _espiar_selecao(p)
    cantos = [(cv.width() - 3, cv.height() - 3), (3, cv.height() - 3), (cv.width() - 3, 3)]
    x, y = next(c for c in cantos if cv.regiao_em(*c) is None)
    alvo = p.mapFromGlobal(cv.mapToGlobal(QPoint(x, y)))
    antes = p.estado_camera()
    _clicar(cv, x, y), _rodar(qapp, 0.03)
    assert sel, "clique na borda transparente do cubo nao chegou a superficie 3D (engolido)"
    assert abs(sel[-1][0] - alvo.x()) <= 1 and abs(sel[-1][1] - alvo.y()) <= 1, (
        f"ponto repassado {sel[-1]} != ponto do painel ({alvo.x()}, {alvo.y()}): faltou mapear coordenadas")
    assert p.guid_selecionado() == GP, "a peca atras da borda transparente deve ser selecionada"
    assert p.estado_camera() == antes, "clique simples na borda nao mexe a camera"
    n = len(sel)
    _clicar(cv, cv.width() / 2, cv.height() / 2), _rodar(qapp, 0.03)  # controle: no cubo o clique e do cubo
    assert len(sel) == n, "clique no cubo atravessou para a cena"
    _rodar(qapp, 0.3)


def test_arrasto_no_cubo_orbita_no_pivo(qapp, novo, motor):
    p = novo()
    cx, cy = p.width() / 2, p.height() / 2
    c = _caixa(GB)
    p.aplicar_camera(dataclasses.replace(CAMX, alvo=tuple((c[0] + c[1]) / 2), distancia=40.0, azimute=-90.0))
    if motor == "obimcore":
        _CenaFalsa.criadas[-1].resposta = GB
    assert p.selecionar_em(cx, cy) == GB and p.guid_selecionado() == GB
    p.aplicar_camera(CAMX)
    pivo = np.asarray(p.pivo_atual(), float)
    assert not np.allclose(pivo, CAMX.alvo)
    antes = p.estado_camera()
    cv = p.cubo_vistas
    fx, fy, _ = _ponto_de_face(cv)
    topo = cv.window()
    p0 = cv.mapTo(topo, QPoint(fx, fy))
    p1 = cv.mapTo(topo, QPoint(fx + 30, fy - 10))
    QTest.mousePress(topo.windowHandle(), Qt.LeftButton, Qt.NoModifier, p0)
    try:
        QTest.mouseMove(topo.windowHandle(), p1), qapp.processEvents()
    finally:
        QTest.mouseRelease(topo.windowHandle(), Qt.LeftButton, Qt.NoModifier, p1)
    qapp.processEvents()
    esp = orbitar_em_pivo(antes, 30.0, -10.0, pivo)
    c = p.estado_camera()
    assert np.allclose(c.alvo, esp.alvo, atol=1e-6) and abs(c.distancia - esp.distancia) < 1e-6, (
        f"arrasto no cubo deve orbitar no pivo_atual(): {c} != {esp}")
    assert _dang(c.azimute, esp.azimute) < 1e-6 and abs(c.elevacao - esp.elevacao) < 1e-6


def test_fechar_encerra_subjanela(qapp, novo):
    antes = _visiveis()
    p = novo()
    cv = p.cubo_vistas
    assert cv.isVisible()
    p.fechar(), _rodar(qapp, 0.03)
    assert not (shiboken6.isValid(cv) and cv.isVisible()), "o cubo segue visivel depois de fechar()"
    assert _visiveis() - antes == {id(p)}, "fechar() deixou top-level visivel de sobra"
    p.fechar()  # duplo: sem erro
    p.hide(), p.show(), p.resize(500, 400), _rodar(qapp, 0.03)
    assert not (shiboken6.isValid(cv) and cv.isVisible()), "o cubo voltou depois de fechar()"


# ---------- MainWindow: menu Vista e layout ----------
@pytest.fixture
def janela(qapp, motor):
    from openbim_app.main_window import MainWindow
    antes = _visiveis()
    w = MainWindow()
    w.show_error_dialogs = False
    w.resize(1000, 700), w.show(), _rodar(qapp, 0.03)
    assert w.viewport_3d.motor_ativo() == motor
    yield w
    w.close(), _rodar(qapp, 0.03)
    assert _visiveis() <= antes, "MainWindow.close() deixou top-level visivel (subjanela do cubo?)"
    if shiboken6.isValid(w):
        shiboken6.delete(w)


def _acoes_vista(w):
    menus = [a.menu() for a in w.menuBar().actions() if a.menu() is not None and a.text().replace("&", "") == "Vista"]
    assert len(menus) == 1, "falta o menu &Vista na MainWindow"
    return {a.text().replace("&", ""): a for a in menus[0].actions() if not a.isSeparator()}


ACOES = list(FACES_PT) + ["Isométrica", "Vista inicial", "Enquadrar tudo", "Enquadrar seleção"]


@pytest.mark.parametrize("nome", ACOES)
def test_menu_vista_transiciona(qapp, janela, motor, nome):
    p = janela.viewport_3d
    p.adicionar_lote(_lote((GA, GB)))
    c = _caixa(GB)
    p.aplicar_camera(dataclasses.replace(CAMX, alvo=tuple((c[0] + c[1]) / 2), distancia=40.0, azimute=-90.0))
    if motor == "obimcore":
        _CenaFalsa.criadas[-1].resposta = GB
    assert p.selecionar_em(p.width() / 2, p.height() / 2) == GB
    p.aplicar_camera(CAMX)
    p.cubo_vistas.definir_vista_inicial(*INICIAL)  # depois da construcao: a acao le na hora do clique
    acao = _acoes_vista(janela)[nome]
    if nome in FACES_PT or nome in ("Isométrica", "Vista inicial"):
        az, el = (INICIAL if nome == "Vista inicial" else
                  orientacao_preset("Frente+Direita+Topo" if nome == "Isométrica" else nome))
        _transita(qapp, p, acao.trigger, CAMX.alvo, CAMX.distancia, az, el)
    else:
        caixa = _caixa(GA, GB) if nome == "Enquadrar tudo" else _caixa(GB)
        esp = enquadrar_caixa(p.estado_camera(), *caixa)
        _transita(qapp, p, acao.trigger, esp.alvo, esp.distancia, CAMX.azimute, CAMX.elevacao, fixos=False)


def test_janela_menu_resizes_move_e_minimo(qapp, janela):
    assert set(_acoes_vista(janela)) >= set(ACOES), f"acoes do menu Vista: {sorted(_acoes_vista(janela))}"
    assert len({tuple(round(v, 6) for v in orientacao_preset(f)) for f in FACES_PT}) == 6
    p, cv = janela.viewport_3d, janela.viewport_3d.cubo_vistas
    _regra_cubo(p, "inicial")
    mh = p.minimumSizeHint().expandedTo(p.minimumSize())
    assert mh.width() < cv.width() and mh.height() < cv.height(), f"o cubo inflou o minimo do painel: {mh}"
    janela.resize(1, 1), _rodar(qapp, 0.02)
    _conferir_invariantes_layout(janela, "resize(1, 1)")
    assert p.width() < cv.width() or p.height() < cv.height(), f"painel {p.size()} nao encolheu abaixo do cubo"
    _regra_cubo(p, "resize(1, 1)")
    g = random.Random(20261130)
    for i in range(1, 51):
        janela.resize(g.randint(1, 2200), g.randint(1, 1400))
        if i % 10 == 0:
            janela.move(janela.pos() + QPoint(37, 23))
        _rodar(qapp, 0.005)
        _conferir_invariantes_layout(janela, f"passo {i}")
        _regra_cubo(p, f"passo {i} ({janela.width()}x{janela.height()})")
    janela.resize(1000, 700), _rodar(qapp, 0.02)
    for d in (QPoint(80, 40), QPoint(-50, 15)):
        janela.move(janela.pos() + d), _rodar(qapp, 0.02)
        _ancorado(p, f"janela movida {d}")
    janela.hide(), _rodar(qapp, 0.02)
    assert not cv.isVisible(), "janela escondida e o cubo segue visivel"
    janela.show(), _rodar(qapp, 0.02)
    _ancorado(p, "janela mostrada de novo")
