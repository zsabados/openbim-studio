# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N4d (parte 2/2): N4c.2, N4c.3, N5b e N6a (FocusOut, cubo sobreposto, menu Vista e preferencias).

Cobre N4c.2, N4c.3, N5b.1, N5b.2, N5b.3, N6a.1, N6a.2, N6a.3 e os mutantes M-N4c-3, M-N4c-8, M-N5b-2, M-N5b-4,
M-N5b-5, M-N5b-6, M-N5b-7, M-N6a-2, M-N6a-3, M-N6a-4 e M-N6a-6.
Premissas:
- No obimcore o CuboDeVistas tem a janela do painel como owner/transientParent e oculta quando a janela minimiza.
- DialogoEscolhaMouseInicial descreve os gestos reais de ControladorNavegacao3D sem fixar a redacao inteira:
  Modo A -> meio (sem Shift) move/desloca e Shift gira/orbita; Modo B -> direito move/desloca e Shift+esquerdo gira/orbita.
- carregar_preferencias rejeita bool, NaN/Inf, velocidade_voo <= 0, vista_inicial fora de [-89, 89], atalhos fora de
  [A-Z]{2} e codigos duplicados (mesmo apos mesclar ATALHOS_FABRICA), registrando warning e voltando ao padrao do campo.
- salvar_preferencias recusa NaN/Inf e passa conferencia JSON estrita ao gravar_atomico.
- MainWindow.abrir_configuracoes preserva valores da sessao apos falha de gravacao, mas rele do disco quando nao ha
  mudanca pendente nao gravada na sessao (compativel com o oraculo N6b).
"""
import dataclasses
import json
import logging
import math
import os
import re
import time
import unicodedata

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QApplication, QLabel, QPushButton, QWidget

from openbim_app.camera_3d import EstadoCamera, aproximar_no_ponteiro, enquadrar_caixa
from openbim_app.cubo_vistas import FACES_PT
from openbim_app.gravacao_atomica import FalhaGravacao
from openbim_app.main_window import MainWindow
from openbim_app.navegacao_3d import ControladorNavegacao3D
from openbim_app.preferencias import (ATALHOS_FABRICA, DialogoEscolhaMouseInicial, Preferencias,
                                      arquivo_preferencias, carregar_preferencias, salvar_preferencias)
from test_f1_s02_n4d_oraculo import (AN3, CAM0, GA, GB, GC, JANELAS, K, L, NB, R, SEM, ambiente, canto_transparente,
                                     esperar, excecoes, limpar_fila, limpar_raizes, lote, motor, nova_mw, novo_painel,
                                     qapp, rodar, timers16, vigiar_menus)

__all__ = ["ambiente", "excecoes", "motor", "qapp"]


@pytest.fixture(autouse=True)
def cfg(tmp_path, monkeypatch):
    monkeypatch.delenv("OBIM_S05_FALHA_EM", raising=False)
    monkeypatch.delenv("OBIM_S05_MORRER_EM", raising=False)
    pasta = tmp_path / "cfg"
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(pasta))
    return pasta


@pytest.fixture
def janelas(qapp):
    criadas = []

    def nova(dialogos=False):
        w = MainWindow()
        w.show_error_dialogs = dialogos
        w.show(), w.activateWindow()
        QTest.qWaitForWindowActive(w)
        for _ in range(3):
            qapp.processEvents()
        criadas.append(w)
        return w

    yield nova
    limpar_raizes(qapp, criadas)


# ---------- N4c.2 e N4c.3: FocusOut no voo por direito e foco em _focar_no_voo ----------

@pytest.mark.parametrize("voou", [True, False])
def test_n4c_2_focus_out_encerra_voo_por_direito_e_desbloqueia_atalhos(qapp, motor, ambiente, voou):
    w = nova_mw(qapp, ambiente)
    v, nav = w.viewport_3d, w.viewport_3d.navegacao
    sup_w = next(s for s in v._superficies if isinstance(s, QWidget))
    alvo_wh = JANELAS[-1] if motor == "obimcore" else w.windowHandle()
    pt = QPoint(60, 60) if motor == "obimcore" else sup_w.mapTo(w, QPoint(60, 60))
    cmds = []
    w.despachante_atalhos.comando_acionado.connect(cmds.append)
    b = QPushButton("outro", w)
    b.show()
    pressionado_r = pressionado_w = False
    try:
        QTest.mousePress(alvo_wh, R, SEM, pt)
        pressionado_r = True
        if voou:
            QTest.keyPress(w.windowHandle(), Qt.Key_W), qapp.processEvents()
            pressionado_w = True
            assert nav.em_voo()
        b.setFocus(), qapp.processEvents()
        assert not nav.em_voo() and not nav.teclas_voo_ativas() and not nav.botao_direito_pressionado()  # M-N4c-3
        cam = v.estado_camera()
        QApplication.sendEvent(sup_w, QMouseEvent(QEvent.MouseMove, QPointF(90, 80), QPointF(90, 80), NB, NB, SEM))
        assert v.estado_camera() == cam
        QTest.keyClick(w.windowHandle(), K("W")), QTest.keyClick(w.windowHandle(), K("A"))
        assert cmds == ["parede"]
    finally:
        if pressionado_w:
            QTest.keyRelease(w.windowHandle(), Qt.Key_W)
        if pressionado_r:
            QTest.mouseRelease(alvo_wh, R, SEM, pt)
        qapp.processEvents()
    assert not (QApplication.mouseButtons() & R)


def test_n4c_2_focus_out_em_voo_teclado_limpa_teclas_mas_mantem_voo(qapp, motor, ambiente):
    w = nova_mw(qapp, ambiente)
    nav = w.viewport_3d.navegacao
    b = QPushButton("outro", w)
    b.show()
    nav.iniciar_voo_teclado()
    assert nav.em_voo() and not nav.botao_direito_pressionado()
    pressionado_w = False
    try:
        QTest.keyPress(w.windowHandle(), Qt.Key_W), qapp.processEvents()
        pressionado_w = True
        assert nav.teclas_voo_ativas()
        b.setFocus(), qapp.processEvents()
        assert nav.em_voo() and not nav.teclas_voo_ativas()  # navegacao_3d.py:165,170
    finally:
        if pressionado_w:
            QTest.keyRelease(w.windowHandle(), Qt.Key_W)
        nav.sair_voo(), qapp.processEvents()


def test_n4c_3_sair_voo_ou_painel_fechado_nao_rouba_foco(qapp, ambiente):
    w = nova_mw(qapp, ambiente)
    v, nav = w.viewport_3d, w.viewport_3d.navegacao
    sup_w = next(s for s in v._superficies if isinstance(s, QWidget))
    b = QPushButton("editor", w)
    b.show()
    b.setFocus()
    assert QApplication.focusWidget() is b
    nav.iniciar_voo_teclado()
    assert QApplication.focusWidget() is sup_w  # caso positivo de _focar_no_voo
    b.setFocus(), nav.sair_voo()  # M-N4c-8
    assert QApplication.focusWidget() is b
    v.fechar(), nav.iniciar_voo_teclado()  # N4c.3
    assert QApplication.focusWidget() is b


# ---------- N5b: subjanela com owner/minimizar, borda transparente (menu/roda/repasse), vazamento e menu Vista ----------

def test_n5b_1_owner_minimizar_orfa_no_obimcore_e_raise_no_qrhi(qapp, motor, ambiente):
    if motor == "qrhi":
        p = novo_painel(qapp, ambiente)
        cv = p.cubo_vistas
        irmao = QWidget(p)
        irmao.setGeometry(0, 0, 400, 300), irmao.show()
        p.resize(420, 310), rodar(qapp, 0.02)
        assert p.childAt(cv.geometry().center()) is cv  # M-N5b-2
        return
    w = nova_mw(qapp, ambiente)
    cv = w.viewport_3d.cubo_vistas
    assert cv.isWindow() and cv.window() is not w and cv.isVisible()
    assert cv.parentWidget() is not None and cv.windowHandle().transientParent() is w.windowHandle()
    w.showMinimized(), rodar(qapp, 0.03)
    assert w.isMinimized() and not cv.isVisible()
    w.showNormal(), rodar(qapp, 0.03)
    assert not w.isMinimized() and cv.isVisible()
    w2 = MainWindow()
    w2.show_error_dialogs = False
    w2.show(), rodar(qapp, 0.02)
    cv2 = w2.viewport_3d.cubo_vistas
    shiboken6.delete(w2), limpar_fila(qapp)
    assert not shiboken6.isValid(cv2)


def test_n5b_2_borda_cubo_sem_context_menu_com_wheel_repasse_e_sinc_transicao(qapp, motor, ambiente, monkeypatch):
    p = novo_painel(qapp, ambiente)
    cv = p.cubo_vistas
    menus, vigia = vigiar_menus(p)
    try:
        x, y = canto_transparente(cv)
        g = cv.mapToGlobal(QPoint(x, y))
        QApplication.sendEvent(cv, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(x, y), g))
        rodar(qapp, 0.02)
        assert menus == []
        fx, fy = next((a, b) for a in range(20, 100, 4) for b in range(20, 100, 4) if cv.regiao_em(a, b) in FACES_PT)
        QApplication.sendEvent(cv, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(fx, fy), cv.mapToGlobal(QPoint(fx, fy))))
        rodar(qapp, 0.02)
        assert len(menus) == 1
    finally:
        vigia.stop()

    cam_face = p.estado_camera()
    QApplication.sendEvent(cv, QWheelEvent(QPointF(fx, fy), QPointF(cv.mapToGlobal(QPoint(fx, fy))),
                                           QPoint(0, 0), QPoint(0, 120), NB, SEM, Qt.NoScrollPhase, False))
    assert p.estado_camera() == cam_face  # roda sobre face opaca nao repassa ao viewport

    cam0, alvo = p.estado_camera(), p.mapFromGlobal(g)
    QApplication.sendEvent(cv, QWheelEvent(QPointF(x, y), QPointF(g), QPoint(0, 0), QPoint(0, 120),
                                           NB, SEM, Qt.NoScrollPhase, False))
    esp = aproximar_no_ponteiro(cam0, 1.0, alvo.x(), alvo.y(), p.width(), p.height())
    assert np.allclose(p.estado_camera().alvo, esp.alvo, atol=1e-4) and abs(p.estado_camera().distancia - esp.distancia) < 1e-4

    topo = cv.window()
    QTest.mouseClick(topo.windowHandle(), L, SEM, cv.mapTo(topo, QPoint(x, y)))  # M-N5b-6
    p.navegacao.iniciar_voo_teclado()
    QApplication.sendEvent(p._superficies[0], QMouseEvent(QEvent.MouseMove, QPointF(50, 50), QPointF(50, 50), NB, NB, SEM))
    cam_voo = p.estado_camera()
    QApplication.sendEvent(cv, QMouseEvent(QEvent.MouseMove, QPointF(fx, fy), QPointF(cv.mapToGlobal(QPoint(fx, fy))), NB, NB, SEM))
    assert p.estado_camera() == cam_voo
    p.navegacao.sair_voo()

    relogio = [1000.0]
    with monkeypatch.context() as m:
        m.setattr(time, "perf_counter", lambda: relogio[0])
        p.aplicar_camera(dataclasses.replace(CAM0, azimute=-90.0, elevacao=0.0))  # M-N5b-4
        centro_cv = (cv.width() / 2.0, cv.height() / 2.0)
        assert cv.regiao_em(*centro_cv) == "Frente"
        p.transicionar_camera(dataclasses.replace(CAM0, azimute=90.0, elevacao=0.0), duracao_ms=260)
        assert timers16(p)
        relogio[0] = 1000.052  # t = 0.2 -> face intermediaria (Direita)
        assert esperar(qapp, lambda: cv.regiao_em(*centro_cv) not in ("Frente", "Trás", None), seg=1.0)
        relogio[0] = 1000.300  # t > 1.0 -> conclui
        assert esperar(qapp, lambda: not timers16(p), seg=1.0)
        assert cv.regiao_em(*centro_cv) == "Trás"


def test_n5b_3_fechar_remove_filtro_de_topo_e_destroi_cubo(qapp, motor, ambiente, monkeypatch):
    w = nova_mw(qapp, ambiente)
    v, cv = w.viewport_3d, w.viewport_3d.cubo_vistas
    assert cv.isVisible()
    orig, vistos = v.eventFilter, []
    monkeypatch.setattr(v, "eventFilter", lambda obj, ev: (vistos.append((obj, ev.type())), orig(obj, ev))[1])
    w.resize(810, 605), QApplication.sendEvent(cv, QEvent(QEvent.Type.User)), rodar(qapp, 0.02)
    assert any(o is cv and t == QEvent.Type.User for o, t in vistos)
    if motor == "obimcore":
        assert any(o is w for o, _ in vistos)
    v.fechar(), limpar_fila(qapp)
    assert not shiboken6.isValid(cv) and v._obter_topo() is None  # M-N5b-5 e N5b.3
    vistos.clear()
    w.resize(830, 620), w.move(w.pos() + QPoint(15, 15)), w.hide(), w.show()
    rodar(qapp, 0.02)
    assert [o for o, _ in vistos if o is w] == []


def test_m_n5b_7_menu_vista_enquadrar_tudo_com_distantes_nao_passa_bool(janelas, qapp, excecoes):
    w = janelas(dialogos=False)
    v = w.viewport_3d
    v.adicionar_lote(lote((GA, GB))), v.adicionar_lote(lote((GC,)))
    v.aplicar_camera(CAM0)
    avisos = []
    v.aviso_estado.connect(lambda t, ms: avisos.append((t, ms)))
    vista = next(a.menu() for a in w.menuBar().actions() if a.menu() and a.text().replace("&", "") == "Vista")
    acao = next(a for a in vista.actions() if a.text().replace("&", "") == "Enquadrar tudo")
    antes = v.estado_camera()
    acao.trigger()
    assert excecoes == [] and len(avisos) == 1 and avisos[0][1] == 4000
    esp, fim = enquadrar_caixa(antes, *AN3.caixa_nucleo), time.monotonic() + 2.5
    while time.monotonic() < fim and not np.allclose(v.estado_camera().alvo, esp.alvo, atol=1e-4):
        qapp.processEvents(), time.sleep(0.004)
    assert np.allclose(v.estado_camera().alvo, esp.alvo, atol=1e-4)


# ---------- N6a: dialogo inicial, validacao JSON, conferencia e sessao ----------

def _sem_acentos(texto: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", texto) if unicodedata.category(ch) != "Mn").lower()


def _partes_modo(texto_norm: str, modo: str) -> list[str]:
    m_a, m_b = texto_norm.find("modo a"), texto_norm.find("modo b")
    assert m_a >= 0 and m_b >= 0
    bloco = (texto_norm[m_a:m_b] if m_a < m_b else texto_norm[m_a:]) if modo == "a" else (
        texto_norm[m_b:m_a] if m_b < m_a else texto_norm[m_b:])
    sep = r"(?:[;,]|\.(?!\d)|\be\b(?=\s+(?:shift|ctrl|botao|direito|esquerdo|meio)))"
    return [p.strip() for p in re.split(sep, bloco.split("\n")[0]) if p.strip()]


def _diz_mover(t: str) -> bool: return any(r in t for r in ("mov", "desloc")) and not any(r in t for r in ("gir", "orbit"))  # noqa: E704
def _diz_girar(t: str) -> bool: return any(r in t for r in ("gir", "orbit")) and not any(r in t for r in ("mov", "desloc"))  # noqa: E704


def _efeito_arrasto(modo: str, botao, mods) -> str:
    class _AlvoSimples:
        cam = EstadoCamera(alvo=(0.0, 0.0, 0.0), distancia=10.0, azimute=-45.0, elevacao=30.0)
        def estado_camera(self): return self.cam  # noqa: E704
        def aplicar_camera(self, c, *a, **k): self.cam = c  # noqa: E704
        def pivo_atual(self): return (0.0, 0.0, 0.0)  # noqa: E704

    alvo = _AlvoSimples()
    c0, nav = alvo.cam, ControladorNavegacao3D(alvo)
    nav.definir_modo(modo)
    nav.processar_evento(QMouseEvent(QEvent.MouseButtonPress, QPointF(50, 50), QPointF(50, 50), botao, botao, mods), 400, 300)
    nav.processar_evento(QMouseEvent(QEvent.MouseMove, QPointF(80, 65), QPointF(80, 65), NB, botao, mods), 400, 300)
    nav.processar_evento(QMouseEvent(QEvent.MouseButtonRelease, QPointF(80, 65), QPointF(80, 65), botao, NB, mods), 400, 300)
    if alvo.cam.azimute != c0.azimute or alvo.cam.elevacao != c0.elevacao:
        return "girar"
    return "mover" if alvo.cam.alvo != c0.alvo and alvo.cam.distancia == c0.distancia else "outro"


def test_n6a_1_dialogo_mouse_inicial_bate_com_gestos_reais(qapp):
    assert _efeito_arrasto("A", Qt.MiddleButton, SEM) == "mover"
    assert _efeito_arrasto("A", Qt.MiddleButton, Qt.ShiftModifier) == "girar"
    assert _efeito_arrasto("B", Qt.RightButton, SEM) == "mover"
    assert _efeito_arrasto("B", Qt.LeftButton, Qt.ShiftModifier) == "girar"
    d = DialogoEscolhaMouseInicial()
    try:
        norm = _sem_acentos("\n".join(lb.text() for lb in d.findChildren(QLabel)))
    finally:
        shiboken6.delete(d)
    pa, pb = _partes_modo(norm, "a"), _partes_modo(norm, "b")
    meio_a, shift_a = [t for t in pa if "meio" in t and "shift" not in t], [t for t in pa if "shift" in t]
    assert meio_a and all(_diz_mover(t) for t in meio_a), f"Modo A meio != mover: {pa!r}"
    assert shift_a and all(_diz_girar(t) for t in shift_a), f"Modo A Shift != girar: {pa!r}"
    dir_b, se_b = [t for t in pb if "direito" in t], [t for t in pb if "shift" in t and "esquerdo" in t]
    assert dir_b and all(_diz_mover(t) for t in dir_b), f"Modo B direito != mover: {pb!r}"
    assert se_b and all(_diz_girar(t) for t in se_b), f"Modo B Shift+esquerdo != girar: {pb!r}"


@pytest.mark.parametrize(("json_bruto", "campo"), [
    ('{"atalhos": {"voar": ""}}', "atalhos"), ('{"atalhos": {"voar": "vo"}}', "atalhos"),
    ('{"atalhos": {"voar": "V"}}', "atalhos"), ('{"atalhos": {"voar": "VOO"}}', "atalhos"),
    ('{"atalhos": {"voar": "1A"}}', "atalhos"), ('{"atalhos": {"voar": "ZE"}}', "atalhos"),
    (json.dumps({"atalhos": {**ATALHOS_FABRICA, "voar": "WA"}}), "atalhos"),
    ('{"velocidade_voo": 0}', "velocidade_voo"), ('{"velocidade_voo": -5.0}', "velocidade_voo"),
    ('{"velocidade_voo": true}', "velocidade_voo"), ('{"velocidade_voo": false}', "velocidade_voo"),
    ('{"velocidade_voo": NaN}', "velocidade_voo"), ('{"velocidade_voo": Infinity}', "velocidade_voo"),
    ('{"velocidade_voo": -Infinity}', "velocidade_voo"), ('{"vista_inicial": [NaN, 30.0]}', "vista_inicial"),
    ('{"vista_inicial": [0.0, Infinity]}', "vista_inicial"), ('{"vista_inicial": [true, 30.0]}', "vista_inicial"),
    ('{"vista_inicial": [0.0, 95.0]}', "vista_inicial"), ('{"vista_inicial": [0.0, -89.5]}', "vista_inicial"),
])
def test_n6a_2_carregar_rejeita_valores_invalidos_com_warning(cfg, caplog, json_bruto, campo):
    cfg.mkdir(parents=True, exist_ok=True)
    extras = []
    if campo != "modo_mouse":
        extras.append('"modo_mouse": "B"')
    if campo != "velocidade_voo":
        extras.append('"velocidade_voo": 12.5')
    if campo != "vista_inicial":
        extras.append('"vista_inicial": [120.0, 15.0]')
    json_completo = "{" + ", ".join(extras) + ", " + json_bruto.lstrip()[1:]
    arquivo_preferencias().write_text(json_completo, "utf-8")
    with caplog.at_level(logging.WARNING, logger="openbim"):
        p = carregar_preferencias()
    assert getattr(p, campo) == getattr(Preferencias(), campo)
    if campo != "modo_mouse":
        assert p.modo_mouse == "B"
    if campo != "velocidade_voo":
        assert p.velocidade_voo == 12.5
    if campo != "vista_inicial":
        assert p.vista_inicial == (120.0, 15.0)
    assert math.isfinite(p.velocidade_voo) and p.velocidade_voo > 0
    assert all(math.isfinite(v) for v in p.vista_inicial) and -89.0 <= p.vista_inicial[1] <= 89.0
    assert len(set(p.atalhos.values())) == len(ATALHOS_FABRICA) == 21  # +PL, VG, PO, JA (PO, F2-S06b/S07), LI, HA (F2-S11)
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_n6a_2_atalhos_parciais_e_atalho_vazio_em_disco(cfg, janelas, excecoes):
    cfg.mkdir(parents=True, exist_ok=True)
    arquivo_preferencias().write_text(
        json.dumps({"modo_mouse": "B", "atalhos": {"voar": "VA"}, "velocidade_voo": 0.5, "vista_inicial": [180.0, -89.0]}),
        "utf-8",
    )
    p = carregar_preferencias()
    assert p.atalhos == {**ATALHOS_FABRICA, "voar": "VA"} and (p.modo_mouse, p.velocidade_voo, p.vista_inicial) == ("B", 0.5, (180.0, -89.0))
    arquivo_preferencias().write_text('{"atalhos": {"voar": ""}}', "utf-8")
    w = janelas(dialogos=False)
    for ch in "XVO":
        QTest.keyClick(w.windowHandle(), K(ch))
    assert excecoes == [] and w.viewport_3d.navegacao.em_voo()


@pytest.mark.parametrize("ruim", [
    Preferencias(velocidade_voo=float("nan")), Preferencias(velocidade_voo=float("inf")),
    Preferencias(vista_inicial=(float("nan"), 10.0)), Preferencias(vista_inicial=(0.0, float("-inf"))),
])
def test_n6a_2_salvar_recusa_nan_ou_inf_preservando_disco(cfg, ruim):
    salvar_preferencias(Preferencias(modo_mouse="A", velocidade_voo=4.0))
    antigo = arquivo_preferencias().read_bytes()
    with pytest.raises((ValueError, FalhaGravacao)):
        salvar_preferencias(ruim)
    assert arquivo_preferencias().read_bytes() == antigo


@pytest.mark.parametrize("corrupcao", [b"{truncado", b'{"modo_mouse": "B", "velocidade_voo": NaN}'])
def test_m_n6a_2_salvar_conferir_rejeita_tmp_corrompido_ou_nan(cfg, monkeypatch, corrupcao):
    salvar_preferencias(Preferencias(modo_mouse="A", velocidade_voo=4.0))
    antigo = arquivo_preferencias().read_bytes()
    tmp_alvo, fsync_real = arquivo_preferencias().with_name("preferencias.json.tmp"), os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (fsync_real(fd), tmp_alvo.write_bytes(corrupcao) if tmp_alvo.exists() else None))
    with pytest.raises(FalhaGravacao) as exc_info:
        salvar_preferencias(Preferencias(modo_mouse="B", velocidade_voo=9.0))
    assert exc_info.value.etapa == "conferir" and exc_info.value.motivo == "conferencia"
    assert arquivo_preferencias().read_bytes() == antigo


def _botao_cfg(d, rotulo): return next(b for b in d.findChildren(QAbstractButton) if b.isCheckable() and rotulo in b.text())  # noqa: E704
def _spin_cfg(d):
    # guarda: os spins "casas_*" da pagina Unidades (C8b2) nao sao a velocidade
    (spin,) = [s for s in d.findChildren(QAbstractSpinBox) if not s.objectName().startswith("casas_")]
    return spin


def test_n6a_3_abrir_configuracoes_preserva_sessao_suja_e_rele_disco_limpo(janelas, monkeypatch):
    w = janelas(dialogos=False)
    salvar_preferencias(Preferencias(modo_mouse="B", velocidade_voo=11.0))
    d1 = w.abrir_configuracoes()
    assert _botao_cfg(d1, "Modo B").isChecked() and _spin_cfg(d1).value() == pytest.approx(11.0)
    d1.close()

    monkeypatch.setenv("OBIM_S05_FALHA_EM", "escrever")
    w.viewport_3d.navegacao.definir_velocidade_voo(16.5), w._modo_escolhido("A")
    d2 = w.abrir_configuracoes()
    assert w.preferencias.velocidade_voo == pytest.approx(16.5) and w.preferencias.modo_mouse == "A"
    assert _spin_cfg(d2).value() == pytest.approx(16.5) and _botao_cfg(d2, "Modo A").isChecked()
    d2.close()

    monkeypatch.delenv("OBIM_S05_FALHA_EM")
    w.viewport_3d.cubo_vistas.redefinir_vista_inicial(15.0, 25.0)
    assert carregar_preferencias().velocidade_voo == pytest.approx(16.5)
    salvar_preferencias(Preferencias(modo_mouse="B", velocidade_voo=6.0))
    d3 = w.abrir_configuracoes()
    assert _botao_cfg(d3, "Modo B").isChecked() and _spin_cfg(d3).value() == pytest.approx(6.0)


def test_m_n6a_6_close_event_fecha_dialogo_escolha_mouse_inicial(janelas, qapp):
    w = janelas(dialogos=True)
    (d,) = [x for x in w.findChildren(DialogoEscolhaMouseInicial) if x.isVisible()]
    w.close()
    for _ in range(3):
        qapp.processEvents()
    assert not d.isVisible()
