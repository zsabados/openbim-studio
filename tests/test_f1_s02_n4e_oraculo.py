# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N4e: bloqueios N4a.1, N4a.2, N6b.1 e recomendados N7.1, N7.2 (revisao3_neon.md).

Decisao de produto (N4a.1): duplo clique do MEIO sem modificador (fora de voo) enquadra tudo; duplo clique ESQUERDO
sem modificador sobre peca (fora de voo) seleciona e enquadra; duplo clique com DIREITO (ou botao extra) ou com
Shift/Ctrl/Alt nao seleciona, nao limpa selecao e nao enquadra, seguindo o gesto normal (arrasto e direito+WASD).
Mutantes: M1 _duplo_clique aceita Right/BackButton; M2 ignora Shift/Ctrl/Alt no Middle; M3 ignora Shift/Ctrl/Alt no
Left; M4 _clicavel aceita AltModifier; M5 DblClick em VO seleciona/enquadra; M6 apagar duplo clique valido; M7 FocusOut
so solta RightButton (hover move camera e prende cursor); M8 FocusOut mantem _clicavel; M9 setValue reentrante trava
"7,5"/"12,5" em 7.0/12.0; M10 mudar velocidade reseta aba Atalhos; M11 roda para de sincronizar campo; M12 estado
bloqueado/editavel/Ctrl/Alt nao limpa letra pendente; M13 Key_Shift/Key_CapsLock cancela letra pendente.
"""
import time
import types

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QLocale, QPoint, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLabel, QLineEdit, QPushButton, QWidget

from openbim_app.atalhos import DespachanteAtalhos
from openbim_app.camera_3d import EstadoCamera, aproximar_no_ponteiro, deslocar, enquadrar_caixa, orbitar_em_pivo
from openbim_app.localidade import criar_aplicacao, fixar_numerico_c, numerico_ok
from openbim_app.main_window import MainWindow
from openbim_app.navegacao_3d import ControladorNavegacao3D, girar_olhar_voar
from openbim_app.preferencias import ATALHOS_FABRICA, carregar_preferencias
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.painel_3d import PainelViewport3D

LARG, ALT = 800.0, 600.0
CAM0 = EstadoCamera((3.0, 1.0, 0.0), 20.0, 30.0, 25.0, proporcao=LARG / ALT)
PIVO = (10.0, 5.0, 2.0)
GA, GB = "A" * 22, "B" * 22
CAIXAS = {GA: ((-5.0, -5.0, -1.0), (5.0, 5.0, 1.0)), GB: ((-18.0, -3.0, -1.0), (-12.0, 3.0, 1.0))}
E, D_, M_, X1, NB = Qt.LeftButton, Qt.RightButton, Qt.MiddleButton, Qt.BackButton, Qt.NoButton
SH, CT, AL, SEM = Qt.ShiftModifier, Qt.ControlModifier, Qt.AltModifier, Qt.NoModifier
_BOTOES_QT = (E, D_, M_, X1)


def K(letra: str) -> Qt.Key: return Qt.Key(ord(letra))  # noqa: E704


def _igual(a: EstadoCamera, b: EstadoCamera, atol: float = 1e-6) -> bool:
    return (np.allclose(a.alvo, b.alvo, atol=atol) and abs(a.distancia - b.distancia) <= atol * max(1.0, b.distancia)
            and abs(((a.azimute - b.azimute + 180.0) % 360.0) - 180.0) <= atol and abs(a.elevacao - b.elevacao) <= atol)


def _esperar(app, cond, seg: float = 2.0) -> bool:
    fim = time.monotonic() + seg
    while not cond() and time.monotonic() < fim:
        app.processEvents(), time.sleep(0.003)
    return bool(cond())


def _soltar_tudo_qtest(app) -> None:
    w = QWidget()
    w.resize(32, 32), w.show()
    try:
        alvo, presos = w.windowHandle() or w, app.mouseButtons()
        for b in _BOTOES_QT:
            if presos & b:
                QTest.mouseRelease(alvo, b, SEM, QPoint(8, 8))
        for k in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt):
            QTest.keyRelease(alvo, k, SEM)
        if app.keyboardModifiers() != SEM:
            QTest.keyClick(alvo, Qt.Key_F24, SEM)
        app.processEvents()
    finally:
        w.close(), shiboken6.delete(w)


def _dclick_widget(app, w, botao, pt, *, mover_ate=None, espera_s: float = 0.0) -> None:
    QTest.mouseDClick(w, botao, SEM, pt)
    try:
        if mover_ate is not None:
            QTest.mouseMove(w, mover_ate), app.processEvents()
        if espera_s > 0.0:
            _esperar(app, lambda: False, espera_s)
    finally:
        QTest.mouseRelease(w, botao, SEM, mover_ate or pt)


@pytest.fixture(scope="module")
def qapp(): return criar_aplicacao([])  # noqa: E704


@pytest.fixture(autouse=True)
def _isolamento_n4e(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n4e"))
    loc_ant = QLocale()
    fixar_numerico_c()
    try:
        yield
    finally:
        QLocale.setDefault(loc_ant), fixar_numerico_c(), _soltar_tudo_qtest(qapp)
        assert qapp.mouseButtons() == NB


@pytest.fixture
def janelas(qapp):
    abertas = []

    def criar(*, localidade_app: bool = False):
        if localidade_app:
            QLocale.setDefault(QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil)), fixar_numerico_c()
        w = MainWindow()
        w.show_error_dialogs = False
        w.resize(1200, 800), w.show(), w.activateWindow(), QTest.qWaitForWindowActive(w), qapp.processEvents()
        abertas.append(w)
        return w

    yield criar
    for w in reversed(abertas):
        if shiboken6.isValid(w):
            for d in [x for x in w.findChildren(QWidget) if shiboken6.isValid(x) and x.isWindow()]:
                d.close()
            w.close(), shiboken6.delete(w)
    qapp.sendPostedEvents(None, QEvent.DeferredDelete), qapp.processEvents()


class _AlvoFalso:
    def __init__(self):
        self.cam, self.pivo, self.acerta = CAM0, PIVO, False
        self.aplicadas, self.sel, self.limpou, self.tudo, self.selecao = [], [], 0, 0, 0

    def estado_camera(self): return self.cam  # noqa: E704
    def pivo_atual(self): return self.pivo  # noqa: E704
    def limpar_selecao(self): self.limpou += 1  # noqa: E704
    def enquadrar_tudo(self): self.tudo += 1  # noqa: E704
    def enquadrar_selecao(self): self.selecao += 1  # noqa: E704
    def aplicar_camera(self, cam, *a, **k): self.cam = cam; self.aplicadas.append(cam)  # noqa: E704,E702
    def selecionar_em(self, x, y, *, somar=False): self.sel.append((x, y)); return self.acerta  # noqa: E704,E702


@pytest.fixture
def cena(qapp):
    alvo, s = _AlvoFalso(), types.SimpleNamespace(voo=[], vel=[], dica=[], cursor=[])
    ctl = ControladorNavegacao3D(alvo)
    ctl.voo_mudou.connect(s.voo.append), ctl.velocidade_voo_mudou.connect(s.vel.append)
    ctl.dica_mudou.connect(s.dica.append), ctl.cursor_mudou.connect(s.cursor.append)
    return alvo, ctl, s


def _ev(ctl, tipo, x, y, botao=NB, botoes=NB, mods=SEM):
    return ctl.processar_evento(QMouseEvent(tipo, QPointF(x, y), QPointF(x, y), botao, botoes, mods), LARG, ALT)


def _arrastar_duplo(alvo, ctl, botao, mods, dx, dy):
    alvo.cam, alvo.aplicadas = CAM0, []
    _ev(ctl, QEvent.MouseButtonDblClick, 100, 100, botao, botao, mods)
    _ev(ctl, QEvent.MouseMove, 100 + dx, 100 + dy, NB, botao, mods)
    _ev(ctl, QEvent.MouseButtonRelease, 100 + dx, 100 + dy, botao, NB, mods)


def _lote(guids=(GA, GB)) -> LoteMalha:
    v, o = np.zeros(3 * len(guids), dtype=DTYPE_VERTICE), np.zeros(len(guids), dtype=DTYPE_OBJETO)
    for i, g in enumerate(guids):
        mn, mx = CAIXAS[g]
        v["pos"][3 * i:3 * i + 3] = [mn, (mx[0], mn[1], mx[2]), (mn[0], mx[1], mx[2])]
        o[i] = (10 + i, g.encode(), 3 * i, 3, 3 * i, 3, mn, mx)
    return LoteMalha(0, v, np.arange(3 * len(guids), dtype=np.uint32), o, np.zeros(3, np.float64), 1, 1)


def test_n4a_1_direito_e_botao_extra_nao_selecionam_nem_enquadram_e_seguem_gesto(cena):
    alvo, ctl, _ = cena
    alvo.acerta = True
    _ev(ctl, QEvent.MouseButtonDblClick, 100, 100, D_, D_), _ev(ctl, QEvent.MouseMove, 140, 120, NB, D_)
    assert alvo.sel == [] and (alvo.selecao, alvo.tudo, alvo.limpou) == (0, 0, 0) and alvo.aplicadas == []  # M1
    assert ctl.processar_evento(QKeyEvent(QEvent.KeyPress, Qt.Key_W, SEM), LARG, ALT) is True and ctl.em_voo()
    ctl.processar_evento(QKeyEvent(QEvent.KeyRelease, Qt.Key_W, SEM), LARG, ALT)
    _ev(ctl, QEvent.MouseButtonRelease, 140, 120, D_, NB)
    assert not ctl.em_voo()

    alvo.acerta = False
    _ev(ctl, QEvent.MouseButtonDblClick, 20, 20, D_, D_), _ev(ctl, QEvent.MouseButtonRelease, 20, 20, D_, NB)
    assert alvo.sel == [] and (alvo.selecao, alvo.tudo, alvo.limpou) == (0, 0, 0)

    ctl.definir_modo("B")
    alvo.acerta = True
    _arrastar_duplo(alvo, ctl, D_, SEM, 30, -15)
    assert alvo.sel == [] and (alvo.selecao, alvo.tudo, alvo.limpou) == (0, 0, 0) and _igual(alvo.cam, deslocar(CAM0, 30, -15, ALT))  # M1
    _arrastar_duplo(alvo, ctl, X1, SEM, 0, 0)
    assert alvo.sel == [] and (alvo.selecao, alvo.tudo, alvo.limpou) == (0, 0, 0)

    ctl.iniciar_voo_teclado(), _ev(ctl, QEvent.MouseMove, 100, 100, NB, NB)
    antes_voo = alvo.cam
    _ev(ctl, QEvent.MouseButtonDblClick, 100, 100, D_, D_)
    _ev(ctl, QEvent.MouseMove, 120, 90, NB, D_), _ev(ctl, QEvent.MouseButtonRelease, 120, 90, D_, NB)
    assert ctl.em_voo() and alvo.sel == [] and (alvo.selecao, alvo.tudo) == (0, 0) and _igual(alvo.cam, girar_olhar_voar(antes_voo, 20, -10))  # M5
    _ev(ctl, QEvent.MouseButtonDblClick, 100, 100, E, E), _ev(ctl, QEvent.MouseButtonRelease, 100, 100, E, NB)
    assert alvo.sel == [] and (alvo.selecao, alvo.tudo) == (0, 0)  # M5
    _ev(ctl, QEvent.MouseButtonDblClick, 100, 100, M_, M_), _ev(ctl, QEvent.MouseButtonRelease, 100, 100, M_, NB)
    assert ctl.em_voo() and alvo.sel == [] and (alvo.selecao, alvo.tudo, alvo.limpou) == (0, 0, 0)  # M5 MiddleButton
    ctl.sair_voo()
    alvo.acerta = False
    _ev(ctl, QEvent.MouseButtonDblClick, 25, 35, E, E), _ev(ctl, QEvent.MouseButtonRelease, 25, 35, E, NB)
    assert alvo.sel == [(25.0, 35.0)] and (alvo.selecao, alvo.tudo) == (0, 0)  # LeftButton fundo vazio


def test_n4a_1_modificadores_seguem_gesto_normal_sem_selecionar_ou_enquadrar(cena):
    alvo, ctl, _ = cena
    alvo.acerta = True
    for modo in ("A", "B"):
        ctl.definir_modo(modo)
        for mod, dx, dy, esp in (
            (SH, 40, -15, orbitar_em_pivo(CAM0, 40, -15, PIVO)),
            (CT, 30, -10, deslocar(CAM0, 30, -10, ALT)),
            (AL, 30, -10, deslocar(CAM0, 30, -10, ALT)),
        ):
            _arrastar_duplo(alvo, ctl, M_, mod, dx, dy)
            assert (alvo.tudo, alvo.selecao, alvo.limpou) == (0, 0, 0) and alvo.sel == [] and _igual(alvo.cam, esp)  # M2

    ctl.definir_modo("B")
    for mod, dx, dy, esp in (
        (SH, 25, 12, orbitar_em_pivo(CAM0, 25, 12, PIVO)),
        (CT, 0, -40, aproximar_no_ponteiro(CAM0, 1.0, 100.0, 60.0, LARG, ALT)),
    ):
        _arrastar_duplo(alvo, ctl, E, mod, dx, dy)
        assert (alvo.tudo, alvo.selecao, alvo.limpou) == (0, 0, 0) and alvo.sel == [] and _igual(alvo.cam, esp)  # M3

    for modo in ("A", "B"):
        ctl.definir_modo(modo)
        for acerta in (True, False):
            alvo.acerta = acerta
            for mod in (SH, CT, AL):
                alvo.cam, alvo.aplicadas = CAM0, []
                _ev(ctl, QEvent.MouseButtonDblClick, 80, 80, E, E, mod), _ev(ctl, QEvent.MouseButtonRelease, 80, 80, E, NB, mod)
                assert (alvo.tudo, alvo.selecao, alvo.limpou) == (0, 0, 0) and alvo.sel == [] and alvo.aplicadas == []  # M4


def test_n4a_1_painel_viewport_duplo_clique_preserva_selecao_e_mantem_meio_e_esquerdo(qapp):
    cam_topo = EstadoCamera(alvo=(0.0, 0.0, 0.0), distancia=40.0, azimute=-90.0, elevacao=89.0)
    p = PainelViewport3D()
    p.mostrar_dialogos = False
    p.resize(400, 300), p.show()
    try:
        p.adicionar_lote(_lote((GA, GB))), _esperar(qapp, lambda: False, 0.02), p.aplicar_camera(cam_topo)
        sup, pt_fundo, pt_gb, pt_ga = p._superficies[0], QPoint(15, 15), QPoint(64, 150), QPoint(200, 150)
        assert p.selecionar_em(pt_gb.x(), pt_gb.y()) == GB and p.selecionar_em(pt_fundo.x(), pt_fundo.y()) is None
        assert p.selecionar_em(pt_ga.x(), pt_ga.y()) == GA and p.guid_selecionado() == GA

        for pt in (pt_fundo, pt_gb):
            _dclick_widget(qapp, sup, D_, pt, espera_s=0.04)
            assert p.guid_selecionado() == GA and _igual(p.estado_camera(), cam_topo)  # M1

        p.navegacao.definir_modo("B")
        cam_base = p.estado_camera()
        _dclick_widget(qapp, sup, D_, pt_gb, mover_ate=QPoint(pt_gb.x() + 30, pt_gb.y() - 20))
        assert p.guid_selecionado() == GA and _igual(p.estado_camera(), deslocar(cam_base, 30, -20, p.height()), atol=1e-4)

        p.aplicar_camera(cam_topo)
        _dclick_widget(qapp, sup, E, pt_fundo)
        assert _igual(p.estado_camera(), cam_topo) and p.guid_selecionado() is None  # LeftButton fundo vazio

        p.aplicar_camera(cam_topo)
        esp_gb = enquadrar_caixa(p.estado_camera(), *CAIXAS[GB])
        _dclick_widget(qapp, sup, E, pt_gb)
        assert p.guid_selecionado() == GB and _esperar(qapp, lambda: _igual(p.estado_camera(), esp_gb, atol=1e-3))  # M6

        esp_tudo = enquadrar_caixa(p.estado_camera(), np.minimum(CAIXAS[GA][0], CAIXAS[GB][0]),
                                   np.maximum(CAIXAS[GA][1], CAIXAS[GB][1]))
        _dclick_widget(qapp, sup, M_, pt_fundo)
        assert _esperar(qapp, lambda: _igual(p.estado_camera(), esp_tudo, atol=1e-3))  # M6
    finally:
        p.fechar(), p.close(), shiboken6.delete(p)


@pytest.mark.parametrize(("modo", "botao", "mods"), [("A", M_, SEM), ("A", M_, SH), ("B", E, SH), ("B", E, CT)])
def test_n4a_2_ctl_focus_out_solta_botoes_arrasto_e_cursor(cena, modo, botao, mods):
    alvo, ctl, s = cena
    ctl.definir_modo(modo)
    _ev(ctl, QEvent.MouseButtonPress, 100, 100, botao, botao, mods)
    _ev(ctl, QEvent.MouseMove, 125, 80, NB, botao, mods)
    assert len(alvo.aplicadas) == 1 and s.cursor[-1] is not None and s.dica[-1] != "Pronto"
    assert ctl.processar_evento(QFocusEvent(QEvent.FocusOut), LARG, ALT) is True
    assert s.cursor[-1] is None and s.dica[-1] == "Pronto"  # M7
    cam_pos = alvo.cam
    _ev(ctl, QEvent.MouseMove, 180, 140, NB, NB, SEM)
    assert len(alvo.aplicadas) == 1 and _igual(alvo.cam, cam_pos)  # M7
    alvo.acerta = False
    _ev(ctl, QEvent.MouseButtonPress, 50, 50, E, E, SEM)
    ctl.processar_evento(QFocusEvent(QEvent.FocusOut), LARG, ALT)
    _ev(ctl, QEvent.MouseButtonRelease, 50, 50, E, NB, SEM)
    assert alvo.sel == [] and alvo.limpou == 0  # M8

    # FocusOut zera _ultimo (proximo MouseMove em VO nao salta camera) e _ignorar_soltar (proximo clique esquerdo seleciona)
    ctl.iniciar_voo_teclado()
    _ev(ctl, QEvent.MouseMove, 100, 100, NB, NB, SEM)
    cam_voo = alvo.cam
    ctl.processar_evento(QFocusEvent(QEvent.FocusOut), LARG, ALT)
    _ev(ctl, QEvent.MouseMove, 220, 170, NB, NB, SEM)
    assert _igual(alvo.cam, cam_voo)
    _ev(ctl, QEvent.MouseButtonPress, 50, 50, E, E, SEM)  # sai do voo e marca _ignorar_soltar=True
    assert not ctl.em_voo()
    ctl.processar_evento(QFocusEvent(QEvent.FocusOut), LARG, ALT)
    alvo.acerta = True
    _ev(ctl, QEvent.MouseButtonPress, 80, 80, E, E, SEM)
    _ev(ctl, QEvent.MouseButtonRelease, 80, 80, E, NB, SEM)
    assert alvo.sel == [(80.0, 80.0)]


@pytest.mark.parametrize(("modo", "botao", "mods"), [("A", M_, SEM), ("B", E, SH)])
def test_n4a_2_mw_perda_de_foco_no_arrasto_para_camera_e_restaura_cursor(janelas, qapp, modo, botao, mods):
    w = janelas()
    v, sup, wh = w.viewport_3d, next(s for s in w.viewport_3d._superficies if isinstance(s, QWidget)), w.windowHandle()
    v.navegacao.definir_modo(modo)
    outro = QPushButton("foco_externo", w)
    outro.show()
    pt1, pt2 = sup.mapTo(w, QPoint(100, 100)), sup.mapTo(w, QPoint(135, 80))
    QTest.mousePress(wh, botao, mods, pt1)
    try:
        QApplication.sendEvent(sup, QMouseEvent(QEvent.MouseMove, QPointF(135, 80), QPointF(135, 80), NB, botao, mods))
        qapp.processEvents()
        assert QApplication.focusWidget() is sup and sup.cursor().shape() != Qt.CursorShape.ArrowCursor
        outro.setFocus(), qapp.processEvents()
        assert sup.cursor().shape() == Qt.CursorShape.ArrowCursor  # M7
        cam_antes = v.estado_camera()
        for mx, my in ((190, 150), (210, 170)):
            QTest.mouseMove(wh, sup.mapTo(w, QPoint(mx, my)))
        qapp.processEvents()
        assert _igual(v.estado_camera(), cam_antes)  # M7
    finally:
        QTest.mouseRelease(wh, botao, SEM, pt2)


def _spins_velocidade(d):
    # guarda: os spins "casas_*" da pagina Unidades (C8b2) nao sao a velocidade
    return [s for s in d.findChildren(QAbstractSpinBox) if not s.objectName().startswith("casas_")]


def test_n6b_1_digitar_velocidade_decimal_com_virgula_na_main_window(janelas, qapp):
    w = janelas(localidade_app=True)
    assert numerico_ok() is True
    (spin,) = _spins_velocidade(w.abrir_configuracoes("Mouse e 3D"))
    assert "," in spin.text(), f"esperava virgula decimal na localidade do app, veio {spin.text()!r}"
    for texto, esperado in (("7,5", 7.5), ("12,5", 12.5)):
        spin.setFocus(), spin.selectAll(), QTest.keyClicks(spin, texto), qapp.processEvents()
        assert spin.value() == pytest.approx(esperado) and w.viewport_3d.navegacao.velocidade_voo() == pytest.approx(esperado)  # M9
        assert carregar_preferencias().velocidade_voo == pytest.approx(esperado) and numerico_ok() is True


def test_n6b_1_aba_atalhos_nao_reinicia_quando_so_velocidade_muda(janelas, qapp):
    w = janelas(localidade_app=True)
    d = w.abrir_configuracoes("Atalhos")
    (spin,) = _spins_velocidade(d)
    ed_tudo, ed_voar = d.findChild(QLineEdit, "gravador_enquadrar_tudo"), d.findChild(QLineEdit, "gravador_voar")
    aviso = d.findChild(QLabel, "aviso_conflito")
    trocar = next(b for b in d.findChildren(QPushButton) if b.text().replace("&", "") == "Trocar os dois")

    ed_tudo.setFocus(), ed_tudo.selectAll(), QTest.keyClicks(ed_tudo, "ZS"), QTest.keyClick(ed_tudo, Qt.Key_Return)
    assert aviso is not None and not aviso.isHidden() and "ZS" in aviso.text() and trocar.isEnabled()
    ed_voar.setFocus(), ed_voar.selectAll(), QTest.keyClicks(ed_voar, "VA")
    assert ed_voar.text() == "VA"

    w.viewport_3d.navegacao.iniciar_voo_teclado()
    QApplication.sendEvent(w.viewport_3d._superficies[0], QWheelEvent(
        QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, 240), NB, SEM, Qt.NoScrollPhase, False))
    w.viewport_3d.navegacao.sair_voo(), qapp.processEvents()
    assert spin.value() == pytest.approx(w.viewport_3d.navegacao.velocidade_voo(), abs=0.1)  # M11
    assert ed_tudo.text() == "ZS" and ed_voar.text() == "VA" and not aviso.isHidden() and trocar.isEnabled()  # M10

    d.selecionar_secao("Mouse e 3D")
    spin.setFocus(), spin.selectAll(), QTest.keyClicks(spin, "7,5"), qapp.processEvents()
    assert spin.value() == pytest.approx(7.5)
    d.selecionar_secao("Atalhos")
    assert ed_tudo.text() == "ZS" and ed_voar.text() == "VA" and not aviso.isHidden() and trocar.isEnabled()  # M10
    trocar.click()
    esp = dict(ATALHOS_FABRICA, enquadrar_tudo="ZS", enquadrar_selecao="ZE")
    assert w.despachante_atalhos.mapa() == esp and carregar_preferencias().atalhos == esp


def test_n7_1_pendente_limpa_em_voo_modificador_ou_campo_editavel(janelas, qapp, monkeypatch):
    for kw, mods, tecla in (({"bloqueado": True}, SEM, K("E")), ({"foco_editavel": True}, SEM, K("E")),
                            ({}, CT, Qt.Key_Comma), ({}, CT, K("E")), ({}, AL, K("E"))):
        d = DespachanteAtalhos(dict(ATALHOS_FABRICA))
        ecos, cmds = [], []
        d.eco_mudou.connect(ecos.append), d.comando_acionado.connect(cmds.append)
        assert d.alimentar_tecla(K("Z"), "z", SEM, foco_editavel=False) is True and d.pendente() == "Z"
        assert d.alimentar_tecla(tecla, "", mods, foco_editavel=kw.get("foco_editavel", False),
                                 bloqueado=kw.get("bloqueado", False)) is False
        assert d.pendente() == "" and ecos == ["Z", ""] and cmds == []  # M12
        assert d.alimentar_tecla(K("E"), "e", SEM, foco_editavel=False) is False and cmds == []

    tudo = []
    monkeypatch.setattr(PainelViewport3D, "enquadrar_tudo", lambda self, *a, **k: tudo.append(1))
    w = janelas()
    nav, sup, wh = w.viewport_3d.navegacao, next(s for s in w.viewport_3d._superficies if isinstance(s, QWidget)), w.windowHandle()
    pt = sup.mapTo(w, QPoint(60, 60))
    visiveis = lambda: [lb.text() for lb in w.statusBar().findChildren(QLabel) if lb.isVisibleTo(w.statusBar()) and lb.text()]

    QTest.keyClick(sup, K("Z")), qapp.processEvents()
    assert w.despachante_atalhos.pendente() == "Z" and "Z" in visiveis()
    QTest.mousePress(wh, D_, SEM, pt)
    try:
        QTest.keyPress(wh, Qt.Key_W)
        try:
            qapp.processEvents()
            assert nav.em_voo() and w.despachante_atalhos.pendente() == "" and "Z" not in visiveis()  # M12
        finally:
            QTest.keyRelease(wh, Qt.Key_W)
    finally:
        QTest.mouseRelease(wh, D_, SEM, pt)
    qapp.processEvents(), QTest.keyClick(sup, K("E"))
    assert tudo == [] and not nav.em_voo()
    QTest.keyClick(sup, K("V")), QTest.keyClick(sup, K("O"))
    assert nav.em_voo()  # M12
    QTest.keyClick(sup, Qt.Key_Escape), QTest.keyClick(sup, K("Z"))
    assert w.despachante_atalhos.pendente() == "Z"
    try:
        QTest.keyClick(w, Qt.Key_Comma, CT), qapp.processEvents()
    finally:
        QTest.keyClick(wh, Qt.Key_F24, SEM)
    assert w.despachante_atalhos.pendente() == "" and "Z" not in visiveis()

    from PySide6.QtWidgets import QDoubleSpinBox
    if w._janela_cfg is not None and shiboken6.isValid(w._janela_cfg):
        w._janela_cfg.close()
        qapp.processEvents()
    w.activateWindow(), QTest.qWaitForWindowActive(w), sup.setFocus(), qapp.processEvents()
    for campo in (QLineEdit(w), QDoubleSpinBox(w)):
        campo.show()
        QTest.keyClick(sup, K("Z")), qapp.processEvents()
        assert w.despachante_atalhos.pendente() == "Z" and "Z" in visiveis()
        campo.setFocus(), qapp.processEvents()
        assert isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox))
        QTest.keyClick(campo, K("E")), qapp.processEvents()
        assert w.despachante_atalhos.pendente() == "" and "Z" not in visiveis() and tudo == []
        sup.setFocus(), qapp.processEvents()

    QTest.keyClick(sup, K("Z")), qapp.processEvents()
    assert w.despachante_atalhos.pendente() == "Z" and "Z" in visiveis()
    nav.iniciar_voo_teclado(), qapp.processEvents()
    assert nav.em_voo() and w.despachante_atalhos.pendente() == "" and "Z" not in visiveis()
    nav.sair_voo(), qapp.processEvents()


def test_n7_2_shift_e_capslock_preservam_letra_pendente(janelas, qapp, monkeypatch):
    d = DespachanteAtalhos(dict(ATALHOS_FABRICA))
    ecos, cmds = [], []
    d.eco_mudou.connect(ecos.append), d.comando_acionado.connect(cmds.append)
    assert d.alimentar_tecla(K("Z"), "z", SEM, foco_editavel=False) is True
    assert d.alimentar_tecla(Qt.Key_Shift, "", SH, foco_editavel=False) is False and d.pendente() == "Z" and ecos == ["Z"]  # M13
    assert d.alimentar_tecla(K("E"), "E", SH, foco_editavel=False) is True and cmds == ["enquadrar_tudo"] and ecos == ["Z", ""]
    assert d.alimentar_tecla(K("V"), "v", SEM, foco_editavel=False) is True
    assert d.alimentar_tecla(Qt.Key_CapsLock, "", SEM, foco_editavel=False) is False and d.pendente() == "V"  # M13
    assert d.alimentar_tecla(K("O"), "O", SEM, foco_editavel=False) is True and cmds == ["enquadrar_tudo", "voar"]
    for tecla_ruim, txt in ((Qt.Key_1, "1"), (Qt.Key_Space, " ")):
        assert d.alimentar_tecla(K("Z"), "z", SEM, foco_editavel=False) is True
        assert d.alimentar_tecla(tecla_ruim, txt, SEM, foco_editavel=False) is False and d.pendente() == ""

    tudo = []
    monkeypatch.setattr(PainelViewport3D, "enquadrar_tudo", lambda self, *a, **k: tudo.append(1))
    w = janelas()
    sup = next(s for s in w.viewport_3d._superficies if isinstance(s, QWidget))
    QTest.keyClick(sup, K("Z")), QTest.keyPress(sup, Qt.Key_Shift)
    try:
        QTest.keyClick(sup, K("E"), SH)
    finally:
        QTest.keyRelease(sup, Qt.Key_Shift)
    qapp.processEvents()
    assert len(tudo) == 1 and w.despachante_atalhos.pendente() == ""  # M13
    QTest.keyClick(sup, K("Z")), QTest.keyClick(sup, Qt.Key_CapsLock), QTest.keyClick(sup, K("E"))
    qapp.processEvents()
    assert len(tudo) == 2 and w.despachante_atalhos.pendente() == ""
