# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N4a: voo puro e controlador de navegacao 3D (Modo A, Modo B, voo, duplo clique).

Contrato fixado (alem do cartao): `selecionar_em(x, y) -> bool` (clique simples chama `limpar_selecao()` se False);
movimento = posicao do evento menos a do anterior; 1 passo de roda = angleDelta 120; Ctrl+esquerdo no Modo B: dy < 0
aproxima; olhar de voo: az - dx*g, el + dy*g (g = 0.25, elevacao +-89, posicao fixa); `avancar_voo` devolve True so
se moveu a camera; o clique que sai do `VO` nao seleciona; cursor_mudou emite None (repouso) ou Qt.CursorShape;
dica_mudou emite str.

Mutantes (cada um deve derrubar o teste indicado):
 M1 direito sozinho gira no Modo A ............ test_modo_a_direito_sozinho_inerte
 M2 direito sozinho desloca no Modo A ......... test_modo_a_direito_sozinho_inerte
 M3 roda aplica zoom durante o voo ............ test_roda_em_voo_muda_velocidade
 M4 clique esquerdo nao sai do VO ............. test_vo_clique_esquerdo_sai
 M5 Modo B orbita na origem, nao no pivo ...... test_modo_b_shift_esquerdo_orbita_no_pivo
 M6 W/S invertidos ............................ test_passo_voar_eixos, test_teclas_movem_camera
 M7 E/Q na vertical da camera ou invertidos ... test_passo_voar_eixos, test_teclas_movem_camera
 M8 olhar do voo orbita (posicao muda) ........ test_girar_olhar_voar, test_direito_mais_tecla_voa
 M9 FocusOut nao limpa teclas ................. test_focus_out_limpa_teclas
 M10 no Modo B o voo nao interrompe o deslocar  test_direito_mais_tecla_voa
 M11 teclas voam sem botao direito ............ test_teclas_sem_direito_nao_voam
 M12 roda em voo altera distancia ............. test_roda_em_voo_muda_velocidade
 M13 duplo meio nao enquadra tudo ............. test_duplo_clique_meio_enquadra_tudo
 M13b duplo esquerdo no fundo enquadra tudo ... test_duplo_clique
 M13c duplo meio so no Modo A ................. test_duplo_clique_meio_enquadra_tudo
 M13d duplo meio sobre peca enquadra a peca ... test_duplo_clique_meio_enquadra_tudo
 M13e duplo meio em voo enquadra .............. test_duplo_clique_meio_ignorado_em_voo
 M14 soltar direito nao encerra voo ........... test_soltar_direito_encerra_voo
 M15 Esc nao sai do VO ........................ test_vo_esc_sai
 M16 barra de espaco desloca/voa .............. test_modo_b_direito_desloca_e_espaco_ignorado
 M17 passo_voar ignora dt ..................... test_passo_voar_eixos
 M18 clique simples nao limpa selecao no vazio  test_clique_simples
 M19 cursor/dica iguais entre estados ......... test_cursor_e_dica_por_estado
"""
import types

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from openbim_app.camera_3d import (
    ELEVACAO_MAX, EstadoCamera, aproximar_no_ponteiro, deslocar, orbitar_em_pivo,
)
from openbim_app.navegacao_3d import (
    ControladorNavegacao3D, girar_olhar_voar, passo_voar,
)

LARG, ALT = 800.0, 600.0
CAM0 = EstadoCamera((3.0, 1.0, 0.0), 20.0, 30.0, 25.0, proporcao=LARG / ALT)
PIVO = (10.0, 5.0, 2.0)
E, D_, M_, NB = Qt.LeftButton, Qt.RightButton, Qt.MiddleButton, Qt.NoButton
SH, CT, SEM = Qt.ShiftModifier, Qt.ControlModifier, Qt.NoModifier

@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])

class AlvoFalso:
    """Implementa AlvoNavegacao3D com camera real e registro de chamadas."""

    def __init__(self):
        self.cam, self.pivo, self.acerta = CAM0, PIVO, False
        self.aplicadas, self.sel, self.limpou, self.tudo, self.selecao = [], [], 0, 0, 0

    def estado_camera(self): return self.cam
    def pivo_atual(self): return self.pivo
    def limpar_selecao(self): self.limpou += 1
    def enquadrar_tudo(self): self.tudo += 1
    def enquadrar_selecao(self): self.selecao += 1

    def aplicar_camera(self, cam, *a, **k):
        self.cam = cam
        self.aplicadas.append(cam)

    def selecionar_em(self, x, y, *, somar=False):
        self.sel.append((x, y))
        return self.acerta

@pytest.fixture
def cena(qapp):
    alvo = AlvoFalso()
    ctl = ControladorNavegacao3D(alvo)
    s = types.SimpleNamespace(voo=[], vel=[], dica=[], cursor=[])
    ctl.voo_mudou.connect(lambda v: s.voo.append(v))
    ctl.velocidade_voo_mudou.connect(lambda v: s.vel.append(v))
    ctl.dica_mudou.connect(lambda v: s.dica.append(v))
    ctl.cursor_mudou.connect(lambda v: s.cursor.append(v))
    return alvo, ctl, s

def _m(ctl, tipo, x, y, botao=NB, botoes=NB, mods=SEM):
    return ctl.processar_evento(QMouseEvent(tipo, QPointF(x, y), QPointF(x, y), botao, botoes, mods), LARG, ALT)

def press(ctl, x, y, b, mods=SEM): return _m(ctl, QEvent.MouseButtonPress, x, y, b, b, mods)
def mover(ctl, x, y, b=NB, mods=SEM): return _m(ctl, QEvent.MouseMove, x, y, NB, b, mods)
def soltar(ctl, x, y, b, mods=SEM): return _m(ctl, QEvent.MouseButtonRelease, x, y, b, NB, mods)

def roda(ctl, x, y, delta=120, botoes=NB, mods=SEM):
    ev = QWheelEvent(QPointF(x, y), QPointF(x, y), QPoint(0, 0), QPoint(0, delta), botoes, mods,
                     Qt.NoScrollPhase, False)
    return ctl.processar_evento(ev, LARG, ALT)

def tecla(ctl, k, solto=False):
    return ctl.processar_evento(QKeyEvent(QEvent.KeyRelease if solto else QEvent.KeyPress, k, SEM), LARG, ALT)

def igual(a, b):
    return (np.allclose(a.alvo, b.alvo, atol=1e-9) and abs(a.distancia - b.distancia) < 1e-9
            and abs(((a.azimute - b.azimute + 180) % 360) - 180) < 1e-9 and abs(a.elevacao - b.elevacao) < 1e-9)

@pytest.mark.parametrize("arg,vetor", [
    ((1, 0, 0), lambda d, c, f: f), ((-1, 0, 0), lambda d, c, f: -f),
    ((0, 1, 0), lambda d, c, f: d), ((0, -1, 0), lambda d, c, f: -d),
    ((0, 0, 1), lambda d, c, f: np.array([0, 0, 1.0])), ((0, 0, -1), lambda d, c, f: np.array([0, 0, -1.0])),
])
def test_passo_voar_eixos(arg, vetor):
    nova = passo_voar(CAM0, *arg, 4.0, 0.5)  # M6, M7, M17
    esperado = CAM0.posicao + 2.0 * vetor(*CAM0.eixos())
    assert np.allclose(nova.posicao, esperado, atol=1e-9)
    assert (nova.distancia, nova.azimute, nova.elevacao) == pytest.approx((CAM0.distancia, CAM0.azimute, CAM0.elevacao))
    assert igual(passo_voar(CAM0, 1, 1, 1, 4.0, 0.0), CAM0)

@pytest.mark.parametrize("dx,dy", [(12.0, -7.0), (-30.0, 20.0), (0.0, 0.0)])
def test_girar_olhar_voar(dx, dy):
    nova = girar_olhar_voar(CAM0, dx, dy)  # M8
    assert np.allclose(nova.posicao, CAM0.posicao, atol=1e-9)
    assert nova.distancia == pytest.approx(CAM0.distancia)
    assert nova.azimute % 360 == pytest.approx((CAM0.azimute - dx * 0.25) % 360)
    assert nova.elevacao == pytest.approx(CAM0.elevacao + dy * 0.25)
    assert girar_olhar_voar(CAM0, 0, 1e6).elevacao == pytest.approx(ELEVACAO_MAX)
    assert girar_olhar_voar(CAM0, 0, -1e6).elevacao == pytest.approx(-ELEVACAO_MAX)

def test_padroes_e_modo(cena):
    _, ctl, s = cena
    assert ctl.modo() == "A" and not ctl.em_voo() and not ctl.teclas_voo_ativas()
    ctl.definir_modo("B")
    assert ctl.modo() == "B"
    with pytest.raises(ValueError):
        ctl.definir_modo("C")
    ctl.definir_velocidade_voo(7.5)
    assert ctl.velocidade_voo() == 7.5 and s.vel[-1] == 7.5

def test_modo_a_roda_aproxima_no_ponteiro(cena):
    alvo, ctl, s = cena
    assert roda(ctl, 250.0, 180.0, 120) is True
    assert igual(alvo.cam, aproximar_no_ponteiro(CAM0, 1.0, 250.0, 180.0, LARG, ALT))
    roda(ctl, 250.0, 180.0, -120)
    assert alvo.cam.distancia > aproximar_no_ponteiro(CAM0, 1.0, 250.0, 180.0, LARG, ALT).distancia
    n = len(alvo.aplicadas)
    assert roda(ctl, 250.0, 180.0, 0) is False and len(alvo.aplicadas) == n
    assert s.vel == []  # fora do voo a roda nao mexe na velocidade

def test_modo_a_meio_desloca_e_shift_meio_orbita(cena):
    alvo, ctl, _ = cena
    press(ctl, 100, 100, M_)
    mover(ctl, 130, 90, M_)
    mover(ctl, 135, 95, M_)
    soltar(ctl, 135, 95, M_)
    assert igual(alvo.cam, deslocar(deslocar(CAM0, 30, -10, ALT), 5, 5, ALT))
    alvo.cam = CAM0
    press(ctl, 100, 100, M_, SH)
    mover(ctl, 140, 85, M_, SH)
    soltar(ctl, 140, 85, M_, SH)
    esperado = orbitar_em_pivo(CAM0, 40, -15, PIVO)
    assert igual(alvo.cam, esperado)
    assert not igual(esperado, orbitar_em_pivo(CAM0, 40, -15, CAM0.alvo))

def test_modo_a_direito_sozinho_inerte(cena):
    press(cena[1], 100, 100, D_)
    for p in [(120, 90), (160, 140), (60, 20)]:
        mover(cena[1], *p, D_)  # M1, M2
    soltar(cena[1], 60, 20, D_)
    assert cena[0].aplicadas == [] and not cena[1].em_voo() and cena[2].voo == []
    assert not cena[1].teclas_voo_ativas()

def test_modo_a_shift_ctrl_esquerdo_inertes(cena):
    alvo, ctl, s = cena
    for mods in (SH, CT):
        press(ctl, 100, 100, E, mods)
        mover(ctl, 140, 130, E, mods)
        soltar(ctl, 140, 130, E, mods)
    assert alvo.aplicadas == [] and alvo.sel == [] and alvo.limpou == 0
    assert all(c is None for c in s.cursor) and not ctl.em_voo()

def test_modo_b_shift_esquerdo_orbita_no_pivo(cena):
    alvo, ctl, _ = cena
    ctl.definir_modo("B")
    press(ctl, 100, 100, E, SH)
    mover(ctl, 125, 112, E, SH)
    soltar(ctl, 125, 112, E, SH)
    esperado = orbitar_em_pivo(CAM0, 25, 12, PIVO)
    assert igual(alvo.cam, esperado)  # M5
    assert not igual(esperado, orbitar_em_pivo(CAM0, 25, 12, (0, 0, 0)))
    assert alvo.sel == []

def test_modo_b_ctrl_esquerdo_e_roda_aproximam(cena):
    alvo, ctl, _ = cena
    ctl.definir_modo("B")
    press(ctl, 100, 100, E, CT)
    mover(ctl, 100, 60, E, CT)
    assert igual(alvo.cam, aproximar_no_ponteiro(CAM0, 1.0, 100.0, 60.0, LARG, ALT))
    c1 = alvo.cam
    mover(ctl, 100, 160, E, CT)
    assert igual(alvo.cam, aproximar_no_ponteiro(c1, -2.5, 100.0, 160.0, LARG, ALT))
    soltar(ctl, 100, 160, E, CT)
    alvo.cam = CAM0
    roda(ctl, 400, 300, 120)
    assert igual(alvo.cam, aproximar_no_ponteiro(CAM0, 1.0, 400.0, 300.0, LARG, ALT))

def test_modo_b_direito_desloca_e_espaco_ignorado(cena):
    alvo, ctl, _ = cena
    ctl.definir_modo("B")
    press(ctl, 100, 100, D_)
    mover(ctl, 90, 120, D_)
    esperado = deslocar(CAM0, -10, 20, ALT)
    assert igual(alvo.cam, esperado)
    tecla(ctl, Qt.Key_Space)
    mover(ctl, 80, 125, D_)
    tecla(ctl, Qt.Key_Space, True)
    soltar(ctl, 80, 125, D_)
    assert igual(alvo.cam, deslocar(esperado, -10, 5, ALT))  # M16
    assert not ctl.em_voo() and not ctl.teclas_voo_ativas()

@pytest.mark.parametrize("modo", ["A", "B"])
@pytest.mark.parametrize("k", [Qt.Key_W, Qt.Key_A, Qt.Key_S, Qt.Key_D, Qt.Key_Q, Qt.Key_E])
def test_direito_mais_tecla_voa(cena, modo, k):
    alvo, ctl, s = cena
    ctl.definir_modo(modo)
    press(ctl, 100, 100, D_)
    mover(ctl, 110, 105, D_)
    antes = alvo.cam
    assert tecla(ctl, k) is True
    assert ctl.em_voo() and ctl.teclas_voo_ativas() and s.voo == [True]
    mover(ctl, 130, 125, D_)
    assert igual(alvo.cam, girar_olhar_voar(antes, 20, 20))  # M8, M10
    assert np.allclose(alvo.cam.posicao, antes.posicao)
    assert s.voo == [True]

def test_teclas_movem_camera(cena):
    ctl = cena[1]
    assert ctl.avancar_voo(0.1) is False
    args = {Qt.Key_W: (1, 0, 0), Qt.Key_S: (-1, 0, 0), Qt.Key_D: (0, 1, 0), Qt.Key_A: (0, -1, 0),
            Qt.Key_E: (0, 0, 1), Qt.Key_Q: (0, 0, -1)}
    for k, a in args.items():  # M6, M7
        cena[0].cam = CAM0
        press(ctl, 100, 100, D_)
        tecla(ctl, k)
        assert ctl.avancar_voo(0.1) is True
        assert igual(cena[0].cam, passo_voar(CAM0, *a, ctl.velocidade_voo(), 0.1))
        tecla(ctl, k, True)
        n = len(cena[0].aplicadas)
        assert ctl.avancar_voo(0.1) is False and len(cena[0].aplicadas) == n
        soltar(ctl, 100, 100, D_)
    cena[0].cam = CAM0
    press(ctl, 100, 100, D_)
    tecla(ctl, Qt.Key_W)
    n = len(cena[0].aplicadas)
    assert ctl.avancar_voo(0.0) is False and len(cena[0].aplicadas) == n
    tecla(ctl, Qt.Key_S)
    assert ctl.avancar_voo(0.1) is False and len(cena[0].aplicadas) == n  # W + S se anulam
    tecla(ctl, Qt.Key_S, True)
    tecla(ctl, Qt.Key_D)
    ctl.avancar_voo(0.2)
    assert igual(cena[0].cam, passo_voar(CAM0, 1, 1, 0, ctl.velocidade_voo(), 0.2))

@pytest.mark.parametrize("modo", ["A", "B"])
def test_teclas_sem_direito_nao_voam(cena, modo):
    alvo, ctl, s = cena
    ctl.definir_modo(modo)
    for k in (Qt.Key_W, Qt.Key_A, Qt.Key_S, Qt.Key_D, Qt.Key_Q, Qt.Key_E):
        assert tecla(ctl, k) is False  # M11
        tecla(ctl, k, True)
    assert not ctl.teclas_voo_ativas() and ctl.avancar_voo(0.1) is False
    assert alvo.aplicadas == [] and not ctl.em_voo() and s.voo == []

@pytest.mark.parametrize("modo", ["A", "B"])
def test_soltar_direito_encerra_voo(cena, modo):
    alvo, ctl, s = cena
    ctl.definir_modo(modo)
    press(ctl, 100, 100, D_)
    tecla(ctl, Qt.Key_W)
    soltar(ctl, 100, 100, D_)
    assert not ctl.em_voo() and s.voo == [True, False]  # M14
    assert not ctl.teclas_voo_ativas() and ctl.avancar_voo(0.1) is False
    n = len(alvo.aplicadas)
    mover(ctl, 150, 150)
    assert len(alvo.aplicadas) == n

@pytest.mark.parametrize("via_vo", [False, True])
def test_roda_em_voo_muda_velocidade(cena, via_vo):
    alvo, ctl, s = cena
    if via_vo:
        ctl.iniciar_voo_teclado()
    else:
        press(ctl, 100, 100, D_)
        tecla(ctl, Qt.Key_W)
    v0, n = ctl.velocidade_voo(), len(alvo.aplicadas)
    roda(ctl, 400, 300, 120, D_ if not via_vo else NB)
    v1 = ctl.velocidade_voo()
    assert v1 == pytest.approx(v0 * 1.1) and s.vel == [v1]
    roda(ctl, 400, 300, -120)
    assert ctl.velocidade_voo() == pytest.approx(v0) and len(s.vel) == 2
    assert roda(ctl, 400, 300, 0) is False and len(s.vel) == 2 and ctl.velocidade_voo() == pytest.approx(v0)
    assert alvo.cam.distancia == CAM0.distancia and len(alvo.aplicadas) == n  # M3, M12
    roda(ctl, 400, 300, -120 * 200)
    assert ctl.velocidade_voo() == pytest.approx(0.01)
    roda(ctl, 400, 300, -120)
    assert ctl.velocidade_voo() == pytest.approx(0.01)

def test_vo_olhar_livre_e_teclas(cena):
    alvo, ctl, s = cena
    ctl.iniciar_voo_teclado()
    assert ctl.em_voo() and s.voo == [True]
    mover(ctl, 100, 100)
    c1 = alvo.cam
    mover(ctl, 112, 95)
    assert igual(alvo.cam, girar_olhar_voar(c1, 12, -5))
    assert np.allclose(alvo.cam.posicao, CAM0.posicao)
    tecla(ctl, Qt.Key_W)
    assert ctl.teclas_voo_ativas() and ctl.avancar_voo(0.1) is True
    press(ctl, 100, 100, D_)
    soltar(ctl, 100, 100, D_)
    assert ctl.em_voo() and s.voo == [True]  # soltar direito no VO nao sai do voo
    ctl.iniciar_voo_teclado()
    assert s.voo == [True]

def test_vo_esc_sai(cena):
    alvo, ctl, s = cena
    assert tecla(ctl, Qt.Key_Escape) is False and s.voo == []
    ctl.iniciar_voo_teclado()
    tecla(ctl, Qt.Key_W)
    assert tecla(ctl, Qt.Key_Escape) is True
    assert not ctl.em_voo() and s.voo == [True, False]  # M15
    assert not ctl.teclas_voo_ativas()
    ctl.sair_voo()
    assert s.voo == [True, False]

def test_vo_clique_esquerdo_sai(cena):
    alvo, ctl, s = cena
    ctl.iniciar_voo_teclado()
    press(ctl, 50, 60, E)
    soltar(ctl, 50, 60, E)
    assert not ctl.em_voo() and s.voo == [True, False]  # M4
    assert alvo.sel == []

def test_focus_out_limpa_teclas(cena):
    alvo, ctl, _ = cena
    press(ctl, 100, 100, D_)
    tecla(ctl, Qt.Key_W)
    tecla(ctl, Qt.Key_D)
    ctl.processar_evento(QFocusEvent(QEvent.FocusOut), LARG, ALT)
    assert not ctl.teclas_voo_ativas()  # M9
    n = len(alvo.aplicadas)
    assert ctl.avancar_voo(0.1) is False and len(alvo.aplicadas) == n

def test_clique_simples(cena):
    alvo, ctl, _ = cena
    press(ctl, 50, 60, E)
    soltar(ctl, 50, 60, E)
    assert alvo.sel == [(50.0, 60.0)] and alvo.limpou == 1  # M18
    alvo.acerta = True
    press(ctl, 70, 80, E)
    soltar(ctl, 70, 80, E)
    assert alvo.sel[-1] == (70.0, 80.0) and alvo.limpou == 1
    press(ctl, 50, 60, E)
    mover(ctl, 54, 60, E)  # exatamente LIMITE_ARRASTO = 4.0: ainda e clique
    soltar(ctl, 54, 60, E)
    assert alvo.sel[-1] == (54.0, 60.0) and len(alvo.sel) == 3
    press(ctl, 50, 60, E)
    mover(ctl, 54.1, 60, E)  # > 4.0: vira arrasto e nao seleciona
    soltar(ctl, 54.1, 60, E)
    assert len(alvo.sel) == 3 and alvo.limpou == 1
    # N9a (PO, 02/12): Ctrl+clique soma/tira peca (coberto em n9a); Shift e Alt continuam sem selecionar
    for mods in (SH, Qt.AltModifier):
        press(ctl, 50, 60, E, mods)
        soltar(ctl, 50, 60, E, mods)
    assert len(alvo.sel) == 3 and alvo.limpou == 1

@pytest.mark.parametrize("modo", ["A", "B"])
def test_duplo_clique(cena, modo):
    alvo, ctl, _ = cena
    ctl.definir_modo(modo)
    alvo.acerta = True
    for mods in (SH, CT, Qt.AltModifier):
        _m(ctl, QEvent.MouseButtonDblClick, 200, 150, E, E, mods)
        soltar(ctl, 200, 150, E, mods)
        _m(ctl, QEvent.MouseButtonDblClick, 200, 150, M_, M_, mods)
        soltar(ctl, 200, 150, M_, mods)
    assert (alvo.selecao, alvo.tudo) == (0, 0) and alvo.sel == []
    _m(ctl, QEvent.MouseButtonDblClick, 200, 150, E, E)
    soltar(ctl, 200, 150, E)
    assert (alvo.selecao, alvo.tudo) == (1, 0) and alvo.sel[0] == (200.0, 150.0)
    alvo.acerta = False
    _m(ctl, QEvent.MouseButtonDblClick, 5, 5, E, E)
    soltar(ctl, 5, 5, E)
    # duplo esquerdo no fundo nao faz nada: nem enquadra (M13b), nem muda camera, nem limpa selecao
    assert (alvo.selecao, alvo.tudo) == (1, 0) and alvo.aplicadas == [] and alvo.limpou == 0

@pytest.mark.parametrize("modo", ["A", "B"])
@pytest.mark.parametrize("acerta", [False, True])
def test_duplo_clique_meio_enquadra_tudo(cena, modo, acerta):
    alvo, ctl, _ = cena
    ctl.definir_modo(modo)  # M13c
    alvo.acerta = acerta
    assert _m(ctl, QEvent.MouseButtonDblClick, 200, 150, M_, M_) is True
    soltar(ctl, 200, 150, M_)
    assert alvo.tudo == 1 and alvo.selecao == 0  # M13, M13d
    assert alvo.aplicadas == [] and alvo.limpou == 0
    _m(ctl, QEvent.MouseButtonDblClick, 5, 5, M_, M_)
    soltar(ctl, 5, 5, M_)
    assert alvo.tudo == 2 and alvo.selecao == 0
    # clique meio simples seguido de arrasto continua deslocando, depois do duplo clique
    press(ctl, 100, 100, M_)
    mover(ctl, 130, 90, M_)
    soltar(ctl, 130, 90, M_)
    assert igual(alvo.cam, deslocar(CAM0, 30, -10, ALT)) and alvo.tudo == 2

def test_meio_simples_sem_arrasto_nao_enquadra(cena):
    alvo, ctl, _ = cena
    press(ctl, 100, 100, M_)
    soltar(ctl, 100, 100, M_)
    assert alvo.tudo == 0 and alvo.aplicadas == []

def test_duplo_clique_meio_ignorado_em_voo(cena):
    alvo, ctl, s = cena
    ctl.iniciar_voo_teclado()
    _m(ctl, QEvent.MouseButtonDblClick, 200, 150, M_, M_)
    soltar(ctl, 200, 150, M_)
    assert alvo.tudo == 0 and alvo.selecao == 0 and ctl.em_voo() and s.voo == [True]  # M13e

def test_cursor_e_dica_por_estado(cena):
    alvo, ctl, s = cena
    acoes = [
        ("A", lambda: (press(ctl, 100, 100, M_, SH), mover(ctl, 110, 100, M_, SH)), lambda: soltar(ctl, 110, 100, M_, SH)),
        ("A", lambda: (press(ctl, 100, 100, M_), mover(ctl, 110, 100, M_)), lambda: soltar(ctl, 110, 100, M_)),
        ("B", lambda: (press(ctl, 100, 100, E, CT), mover(ctl, 100, 90, E, CT)), lambda: soltar(ctl, 100, 90, E, CT)),
        ("A", lambda: (press(ctl, 100, 100, D_), tecla(ctl, Qt.Key_W)), lambda: soltar(ctl, 100, 100, D_)),
    ]
    ativos, repousos = [], []
    for modo, abrir, fechar in acoes:
        ctl.definir_modo(modo)
        n = (len(s.cursor), len(s.dica))
        abrir()
        cur, dic = s.cursor[n[0]:], s.dica[n[1]:]
        assert cur and isinstance(cur[-1], Qt.CursorShape) and dic and isinstance(dic[-1], str) and dic[-1] != ""
        ativos.append((cur[-1], dic[-1]))
        fechar()
        assert s.cursor[-1] is None and isinstance(s.dica[-1], str)
        repousos.append(s.dica[-1])
    assert len({a[0] for a in ativos}) == 4 and len({a[1] for a in ativos}) == 4  # M19
    assert len(set(repousos)) == 1 and repousos[0] not in {a[1] for a in ativos}
    n = (len(s.cursor), len(s.dica))
    mover(ctl, 300, 300)
    assert (len(s.cursor), len(s.dica)) == n