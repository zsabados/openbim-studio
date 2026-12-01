# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N5a: presets e widget CuboDeVistas (sem tela, offscreen).

Convencao de angulos (camera_3d.py: posicao = alvo + d*(cos el cos az, cos el sin az, sin el); Z para cima; olha para o alvo):
  Frente  = camera em -Y olhando +Y, vendo o plano XZ com +X a direita -> az -90, el 0 (nunca +90: isso e a Tras).
  Tras    = az +90 | Direita = camera em +X -> az 0 | Esquerda = camera em -X -> az 180 (todos el 0).
  Topo = el +89, Base = el -89 (ELEVACAO_MAX=89, nunca 90).
  Quina lateral = media circular das duas faces, el 0. Quina com Topo/Base = az da face lateral, el ~ +-44.5.
  Canto = az diagonal (-135,-45,45,135), el ~ +-45.
Chaves de preset: nomes de FACES_PT unidos por "+", na ordem de FACES_PT (ex.: "Frente+Topo", "Frente+Direita+Topo").
Widget fixo 120x120, cubo centrado, casinha e a regiao "casinha". Limiar de arrasto: 4 px (testes usam 2 px e 30 px).
"""
import itertools
import math

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu

from openbim_app import cubo_vistas as cv
from openbim_app.cubo_vistas import FACES_PT, CuboDeVistas, orientacao_preset

TAM = 120
LIMIAR_PX = 4
_OPOSTAS = [{"Frente", "Trás"}, {"Esquerda", "Direita"}, {"Topo", "Base"}]
_ORD = {n: i for i, n in enumerate(FACES_PT)}


def _chave(*partes):
    return "+".join(sorted(partes, key=_ORD.__getitem__))


FACES = list(FACES_PT)
QUINAS = [_chave(a, b) for a, b in itertools.combinations(FACES, 2) if {a, b} not in _OPOSTAS]
CANTOS = [_chave(*t) for t in itertools.product(("Frente", "Trás"), ("Esquerda", "Direita"), ("Topo", "Base"))]
TODAS = FACES + QUINAS + CANTOS
AZ_FACE = {"Frente": -90.0, "Trás": 90.0, "Esquerda": 180.0, "Direita": 0.0}


def _dang(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _az_ok(obt, esp, tol=1e-6):
    return _dang(obt, esp) <= tol


# ---------- 1. presets puros ----------
def test_contagem_e_validade_dos_presets():
    assert (len(FACES), len(QUINAS), len(CANTOS)) == (6, 12, 8) and cv.FACES_PT == tuple(FACES_PT)
    vistos = []
    for k in TODAS:
        az, el = orientacao_preset(k)
        assert math.isfinite(az) and math.isfinite(el) and -89.0 <= el <= 89.0, k
        vistos.append((round(az % 360.0, 4), round(el, 4)))
    assert len(set(vistos)) == 26


def test_faces_seguem_a_convencao_da_camera():
    for nome, az in AZ_FACE.items():
        a, e = orientacao_preset(nome)
        assert _az_ok(a, az) and e == pytest.approx(0.0, abs=1e-9), nome
    assert orientacao_preset("Topo")[1] == pytest.approx(89.0) and orientacao_preset("Base")[1] == pytest.approx(-89.0)
    assert orientacao_preset("Topo")[1] < 90.0  # mutante Topo=90


def test_quinas_e_cantos_derivam_das_faces():
    for k in QUINAS:
        p = k.split("+")
        az, el = orientacao_preset(k)
        vert = [x for x in p if x in ("Topo", "Base")]
        lat = [x for x in p if x in AZ_FACE]
        if not vert:  # lateral+lateral: media circular, el 0
            x = sum(math.cos(math.radians(AZ_FACE[n])) for n in lat)
            y = sum(math.sin(math.radians(AZ_FACE[n])) for n in lat)
            assert _az_ok(az, math.degrees(math.atan2(y, x)), 1e-4) and el == pytest.approx(0.0, abs=1e-9), k
        else:
            assert _az_ok(az, AZ_FACE[lat[0]], 1e-4), k
            assert abs(el - (44.5 if vert[0] == "Topo" else -44.5)) <= 1.0, k
    for k in CANTOS:
        p = k.split("+")
        az, el = orientacao_preset(k)
        sx = AZ_FACE[p[1]] == 0.0 and 1 or -1  # Direita = +X
        sy = AZ_FACE[p[0]] == 90.0 and 1 or -1  # Trás = +Y
        esp = math.degrees(math.atan2(sy, sx))
        assert _az_ok(az, esp, 1e-4), k
        assert abs(el - (45.0 if p[2] == "Topo" else -45.0)) <= 1.0, k


@pytest.mark.parametrize("ruim", ["", "Foo", "frente", "Frente+Trás", "Topo+Base", "Topo+Frente", "Frente+Direita+Trás"])
def test_chave_invalida_levanta_value_error(ruim):
    with pytest.raises(ValueError):
        orientacao_preset(ruim)


# ---------- helpers de widget ----------
@pytest.fixture(scope="module")
def app():
    from openbim_app.localidade import criar_aplicacao
    return criar_aplicacao([])


@pytest.fixture
def w(app):
    x = CuboDeVistas()
    x.setFixedSize(TAM, TAM)
    x.show()
    x.sincronizar_camera(-50.0, 30.0)
    app.processEvents()
    yield x
    x.close()


class Espia:
    def __init__(self, sinal):
        self.v = []
        sinal.connect(lambda *a: self.v.append(tuple(a)))


def _grade(w):
    r = {}
    for y in range(TAM):
        for x in range(TAM):
            r.setdefault(w.regiao_em(x, y), []).append((x, y))
    return r


def _ponto(pts):
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    return min(pts, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)


def _mouse(w, tipo, pos, botao, botoes):
    p = QPointF(*pos)
    QApplication.sendEvent(w, QMouseEvent(tipo, p, w.mapToGlobal(p), botao, botoes, Qt.NoModifier))


def _clicar(w, pos, botao=Qt.LeftButton):
    _mouse(w, QEvent.MouseButtonPress, pos, botao, botao)
    _mouse(w, QEvent.MouseButtonRelease, pos, botao, Qt.NoButton)


def _arrastar(w, inicio, deltas):
    _mouse(w, QEvent.MouseButtonPress, inicio, Qt.LeftButton, Qt.LeftButton)
    x, y = inicio
    for dx, dy in deltas:
        x, y = x + dx, y + dy
        _mouse(w, QEvent.MouseMove, (x, y), Qt.NoButton, Qt.LeftButton)
    _mouse(w, QEvent.MouseButtonRelease, (x, y), Qt.LeftButton, Qt.NoButton)


# ---------- 2. clique / arrasto ----------
def test_clicar_em_face_quina_e_canto_emite_o_preset(w):
    g = _grade(w)
    por_n = {n: [k for k in g if k and k != "casinha" and len(k.split("+")) == n] for n in (1, 2, 3)}
    assert all(por_n[n] for n in (1, 2, 3)), por_n  # camera de referencia mostra face, quina e canto
    for n in (1, 2, 3):
        for k in por_n[n]:
            assert k in TODAS
            esp = Espia(w.orientacao_escolhida)
            _clicar(w, _ponto(g[k]))
            assert len(esp.v) == 1 and esp.v[0] == pytest.approx(orientacao_preset(k)), k


def test_frente_e_tras_nao_trocadas(w):
    esp = Espia(w.orientacao_escolhida)
    w.sincronizar_camera(-90.0, 0.0)  # camera na frente: o centro do cubo e a face Frente
    _clicar(w, (60, 60))
    w.sincronizar_camera(90.0, 0.0)
    _clicar(w, (60, 60))
    assert _az_ok(esp.v[0][0], -90.0) and esp.v[0][1] == pytest.approx(0.0)
    assert _az_ok(esp.v[1][0], 90.0) and esp.v[1][1] == pytest.approx(0.0)


def test_arrasto_emite_orbita_e_nao_clica_face(w):
    w.sincronizar_camera(-90.0, 0.0)
    orb, esc = Espia(w.orbita_arrastada), Espia(w.orientacao_escolhida)
    _arrastar(w, (60, 60), [(5, 0), (5, 3), (5, 2)])  # termina dentro da mesma face (cubo ocupa ~+-28 px)
    assert esc.v == []
    assert orb.v and sum(v[0] for v in orb.v) == pytest.approx(15.0) and sum(v[1] for v in orb.v) == pytest.approx(5.0)


def test_arrasto_curto_abaixo_do_limiar_conta_como_clique(w):
    w.sincronizar_camera(-90.0, 0.0)
    orb, esc = Espia(w.orbita_arrastada), Espia(w.orientacao_escolhida)
    _arrastar(w, (60, 60), [(LIMIAR_PX // 2, 0)])  # 2 px
    assert orb.v == [] and len(esc.v) == 1 and _az_ok(esc.v[0][0], -90.0)


# ---------- 3. casinha, vista inicial, menu ----------
def test_casinha_e_ir_para_vista_inicial(w):
    w.definir_vista_inicial(-45.0, 30.0)
    mud = Espia(w.vista_inicial_mudou)
    esc = Espia(w.orientacao_escolhida)
    assert tuple(w.vista_inicial()) == pytest.approx((-45.0, 30.0))
    _clicar(w, _ponto(_grade(w)["casinha"]))
    w.ir_para_vista_inicial()
    assert len(esc.v) == 2 and all(v == pytest.approx((-45.0, 30.0)) for v in esc.v)
    assert mud.v == []


def test_definir_silencioso_e_redefinir_emite(w):
    mud = Espia(w.vista_inicial_mudou)
    w.definir_vista_inicial(10.0, 20.0)
    assert mud.v == [] and tuple(w.vista_inicial()) == pytest.approx((10.0, 20.0))
    w.redefinir_vista_inicial(33.0, -12.0)
    assert len(mud.v) == 1 and mud.v[0] == pytest.approx((33.0, -12.0))
    assert tuple(w.vista_inicial()) == pytest.approx((33.0, -12.0))


def _menu_redefinir(w, app, pos=(60, 60)):
    feito = []

    def acionar(tent=0):
        pop = QApplication.activePopupWidget()
        if isinstance(pop, QMenu):
            acao = next((a for a in pop.actions() if a.text().replace("&", "") == "Redefinir vista inicial"), None)
            feito.append(acao is not None)
            if acao:
                acao.trigger()
            pop.close()
        elif tent < 40:
            QTimer.singleShot(50, lambda: acionar(tent + 1))
        else:
            feito.append(False)

    QTimer.singleShot(50, acionar)
    p = QPoint(*pos)
    QApplication.sendEvent(w, QContextMenuEvent(QContextMenuEvent.Mouse, p, w.mapToGlobal(p)))
    for _ in range(100):  # cobre menu bloqueante (exec) e nao bloqueante (popup)
        if feito:
            break
        app.processEvents()
        QTimer.singleShot(0, lambda: None)
    return feito


def test_menu_de_contexto_redefine_vista_inicial_com_a_camera_atual(w, app):
    w.definir_vista_inicial(0.0, 0.0)
    w.sincronizar_camera(123.0, -17.0)
    mud = Espia(w.vista_inicial_mudou)
    assert _menu_redefinir(w, app) == [True]
    assert tuple(w.vista_inicial()) == pytest.approx((123.0, -17.0)) and len(mud.v) == 1
    assert mud.v[0] == pytest.approx((123.0, -17.0))


# ---------- 4. regiao_em ----------
def test_regiao_em_nulo_nos_cantos_e_puro(w):
    esc, orb, mud = Espia(w.orientacao_escolhida), Espia(w.orbita_arrastada), Espia(w.vista_inicial_mudou)
    vi = tuple(w.vista_inicial())
    g = _grade(w)
    assert esc.v == [] and orb.v == [] and mud.v == [] and tuple(w.vista_inicial()) == vi
    cantos = [(0, 0), (TAM - 1, 0), (0, TAM - 1), (TAM - 1, TAM - 1)]
    assert sum(w.regiao_em(*c) is None for c in cantos) >= 3  # casinha ocupa no maximo um canto
    nulos = len(g.get(None, []))
    assert 0.15 * TAM * TAM < nulos < 0.85 * TAM * TAM
    assert w.regiao_em(60, 60) is not None and "casinha" in g and set(g) - {None, "casinha"} <= set(TODAS)


def test_cubo_gira_com_a_camera(w):
    esperado = {(-90.0, 0.0): "Frente", (0.0, 0.0): "Direita", (90.0, 0.0): "Trás", (180.0, 0.0): "Esquerda",
                (-90.0, 89.0): "Topo", (-90.0, -89.0): "Base"}
    for (az, el), nome in esperado.items():
        w.sincronizar_camera(az, el)
        assert w.regiao_em(60, 60) == nome, (az, el)
    w.sincronizar_camera(-50.0, 30.0)
    a = _grade(w)
    w.sincronizar_camera(130.0, 30.0)
    b = _grade(w)
    assert {k: tuple(v) for k, v in a.items()} != {k: tuple(v) for k, v in b.items()}
