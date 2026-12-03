# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F1-S02-N2: matemática pura da câmera 3D (numpy, sem Qt, sem tela).

Convenção (igual a viewport_qrhi/camera.py e camera.cpp): Z para cima, ângulos em graus,
posicao = alvo + distancia * (cos el cos az, cos el sin az, sin el), FOV vertical, projeção
OpenGL. Pixel de tela: (x, y) com origem no canto superior esquerdo, y para baixo.

Mutantes e quem os mata (o autor rodou todos contra a referência mínima):
- M1 azimute interpolado linearmente sem menor arco: test_interpolacao_menor_arco_*.
- M2 aproximar desloca o alvo quando a distância já saturou: test_zoom_saturado_*.
- M3 orbitar ignora o pivô (gira em torno do alvo): test_orbita_em_pivo_preserva_pixel.
- M4 aproximar ignora o ponteiro (zoom no centro): test_zoom_no_ponteiro_mantem_ponto_focal.
- M5 enquadrar sem folga de 5%: test_enquadrar_caixa_formula_e_folga.
- M6 interpolação linear em vez de ease-out cúbico: test_interpolacao_ease_out_cubico.
- M7 elevação sem limite de 89 graus: test_orbita_limita_elevacao_e_polo.
- M8 distante com limite fixo (ignora 10 x raio mediano): test_distantes_limite_proporcional_ao_raio.
- M9 distante sem piso de 500 m: test_distantes_piso_de_500_m.
- M10 sem exigir 2 peças no núcleo: test_distantes_exige_dois_no_nucleo.
- M11 sem limitar passos (OverflowError/inf): test_extremos_nunca_geram_nan.
- M15 distância só em XY: test_distantes_conta_altura.
- M12 sinal do deslocar invertido: test_deslocar_acompanha_mouse.
"""
import dataclasses
import math

import numpy as np
import pytest
from openbim_app import camera_3d as c3

E = c3.EstadoCamera
PERTO, LONGE = 0.05, 20000.0


def _circ(a, b):
    """Distância angular (graus) entre dois azimutes, módulo 360."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _ndc(cam, p):
    h = cam.matriz_projecao(PERTO, LONGE) @ cam.matriz_vista() @ np.append(np.asarray(p, float), 1.0)
    return h[:2] / h[3]


def _igual(a, b, tol=1e-9):
    assert np.allclose(a.alvo, b.alvo, atol=tol, rtol=tol)
    assert a.distancia == pytest.approx(b.distancia, abs=tol, rel=tol)
    assert _circ(a.azimute, b.azimute) < 1e-7
    assert a.elevacao == pytest.approx(b.elevacao, abs=1e-7)
    assert a.fov == pytest.approx(b.fov) and a.proporcao == pytest.approx(b.proporcao)


CAMS = [
    E((0.0, 0.0, 0.0), 10.0, -45.0, 30.0),
    E((5.0, -3.0, 2.0), 50.0, 120.0, 10.0),
    E((100.0, 200.0, 5.0), 300.0, 350.0, 60.0, fov=60.0, proporcao=16 / 9),
]


def _pivo(cam):
    return np.asarray(cam.alvo) + 0.3 * cam.distancia * np.array([0.5, -0.7, 0.3])


# ---------- base do estado ----------
def test_constantes_e_padroes():
    assert (c3.DIST_MIN, c3.DIST_MAX, c3.ELEVACAO_MAX) == (0.1, 10000.0, 89.0)
    assert (c3.FOV_PADRAO, c3.DURACAO_TRANSICAO_MS) == (45.0, 150)
    cam = E((0.0, 0.0, 0.0), 3.0, 0.0, 0.0)
    assert cam.fov == 45.0 and cam.proporcao == pytest.approx(4 / 3)
    with pytest.raises(dataclasses.FrozenInstanceError):
        cam.distancia = 5.0


def test_posicao_eixos_e_matrizes():
    cam = E((1.0, 2.0, 3.0), 10.0, 0.0, 0.0)
    assert np.allclose(cam.posicao, (11.0, 2.0, 3.0))
    assert np.allclose(E((1.0, 2.0, 3.0), 10.0, 90.0, 0.0).posicao, (1.0, 12.0, 3.0))
    d, c, f = cam.eixos()  # olhando de +X para a origem: direita +Y, cima +Z
    assert np.allclose(d, (0, 1, 0)) and np.allclose(c, (0, 0, 1)) and np.allclose(f, (-1, 0, 0))
    for sinal in (1.0, -1.0):
        el = 30.0 * sinal
        ke = E((1.0, 2.0, 3.0), 10.0, 0.0, el)
        c30, s30 = math.cos(math.radians(30.0)), math.sin(math.radians(el))
        assert np.allclose(ke.posicao, (1.0 + 10.0 * c30, 2.0, 3.0 + 10.0 * s30))
        de, ce, fe = ke.eixos()
        assert np.allclose(de, (0.0, 1.0, 0.0))
        assert np.allclose(fe, (-c30, 0.0, -s30))
        assert np.allclose(ce, (-s30, 0.0, c30))
    for k in CAMS:
        d, c, f = k.eixos()
        assert np.allclose([d @ d, c @ c, f @ f, d @ c, d @ f, c @ f], [1, 1, 1, 0, 0, 0], atol=1e-12)
        v = k.matriz_vista() @ np.append(k.alvo, 1.0)  # alvo fica a `distancia` na frente (-Z da vista)
        assert np.allclose(v[:3], (0, 0, -k.distancia), atol=1e-9)
        assert np.allclose((k.matriz_vista() @ np.append(k.posicao, 1.0))[:3], 0, atol=1e-9)
    p = cam.matriz_projecao(0.05, 20000.0)
    t = 1.0 / math.tan(math.radians(22.5))
    assert p.shape == (4, 4) and p[3, 2] == -1.0
    assert p[1, 1] == pytest.approx(t) and p[0, 0] == pytest.approx(t / cam.proporcao)
    for z, z_ndc in ((-0.05, -1.0), (-20000.0, 1.0)):
        h = p @ np.array([0.0, 0.0, z, 1.0])
        assert (h[2] / h[3]) == pytest.approx(z_ndc, abs=1e-9)
    p60 = E((0.0, 0.0, 0.0), 10.0, 0.0, 0.0, fov=60.0, proporcao=2.0).matriz_projecao(0.05, 20000.0)
    t60 = 1.0 / math.tan(math.radians(30.0))
    assert p60[1, 1] == pytest.approx(t60) and p60[0, 0] == pytest.approx(t60 / 2.0)


# ---------- caso 1: órbita em pivô ----------
SEQ = [(50, 0), (0, 30), (-120, 40), (900, 0), (37, -800), (0, 1e5)]


@pytest.mark.parametrize("cam", CAMS)
def test_orbita_em_pivo_preserva_pixel(cam):  # mata M3
    piv = _pivo(cam)
    assert not np.allclose(piv, cam.alvo)
    u0 = _ndc(cam, piv)
    atual = cam
    for dx, dy in SEQ:
        atual = c3.orbitar_em_pivo(atual, dx, dy, piv)
        assert np.allclose(_ndc(atual, piv), u0, atol=1e-7)
        assert atual.distancia == pytest.approx(cam.distancia)


def test_orbita_identidade_e_angulos():
    for cam in CAMS:
        _igual(c3.orbitar_em_pivo(cam, 0, 0, _pivo(cam)), cam)
        _igual(c3.orbitar_em_pivo(cam, 0, 0, cam.alvo), cam)
    cam = E((0.0, 0.0, 0.0), 10.0, 100.0, 20.0)
    r = c3.orbitar_em_pivo(cam, 50, 10, (1.0, 1.0, 0.0))  # esquerda -dx*0.4, elevação +dy*0.4
    assert _circ(r.azimute, 100.0 - 50 * 0.4) < 1e-9 and r.elevacao == pytest.approx(24.0)
    r = c3.orbitar_em_pivo(cam, 10, 10, cam.alvo, graus_por_px=1.0)
    assert _circ(r.azimute, 90.0) < 1e-9 and r.elevacao == pytest.approx(30.0)
    r = c3.orbitar_em_pivo(cam, 50, 10, cam.alvo)  # pivô no alvo: alvo não anda
    assert np.allclose(r.alvo, cam.alvo, atol=1e-9)


def test_orbita_limita_elevacao_e_polo():  # mata M7
    cam = CAMS[0]
    for dy, esperado in ((1e5, 89.0), (-1e5, -89.0)):
        r = c3.orbitar_em_pivo(cam, 0, dy, _pivo(cam))
        assert r.elevacao == pytest.approx(esperado)
        for v in r.eixos():
            assert np.all(np.isfinite(v))
        assert np.all(np.isfinite(r.matriz_vista()))


# ---------- caso 2: zoom no ponteiro ----------
def _focal(cam, x, y, larg, alt):
    nx, ny = 2 * x / larg - 1, 1 - 2 * y / alt
    d, c, _ = cam.eixos()
    tv = math.tan(math.radians(cam.fov) / 2)
    return np.asarray(cam.alvo) + cam.distancia * (nx * tv * cam.proporcao * d + ny * tv * c), (nx, ny)


@pytest.mark.parametrize("cam", [
    E((5.0, -3.0, 2.0), 50.0, 120.0, 10.0),
    E((0.0, 0.0, 0.0), 8.0, -45.0, 30.0, fov=60.0, proporcao=2.0),
])
@pytest.mark.parametrize("passos", [1.0, 3.0, -2.0, 0.5])
@pytest.mark.parametrize("pt", [(100.0, 80.0), (700.0, 500.0), (400.0, 300.0)])
def test_zoom_no_ponteiro_mantem_ponto_focal(cam, passos, pt):  # mata M4
    larg, alt = 400.0 * cam.proporcao * 1.5, 400.0 * 1.5
    pt = (pt[0] * larg / 800, pt[1] * alt / 600)
    f, ndc = _focal(cam, *pt, larg, alt)
    r = c3.aproximar_no_ponteiro(cam, passos, *pt, larg, alt)
    assert r.distancia == pytest.approx(cam.distancia * 0.9**passos)  # cada passo = 10%
    assert np.allclose(_ndc(r, f), ndc, atol=1e-9)
    assert (r.azimute, r.elevacao) == (cam.azimute, cam.elevacao)
    if pt == (larg / 2, alt / 2):
        assert np.allclose(r.alvo, cam.alvo)


@pytest.mark.parametrize("dist,passos,limite", [(0.1, 5.0, 0.1), (10000.0, -5.0, 10000.0), (0.15, 40.0, 0.1), (9000.0, -40.0, 10000.0)])
def test_zoom_saturado_nao_escorrega(dist, passos, limite):  # mata M2
    cam = E((3.0, 4.0, 1.0), dist, 30.0, 20.0)
    larg, alt = 800.0, 600.0
    f, ndc = _focal(cam, 650.0, 120.0, larg, alt)
    r = c3.aproximar_no_ponteiro(cam, passos, 650.0, 120.0, larg, alt)
    assert r.distancia == pytest.approx(limite)
    if dist == limite:  # já no batente: nada muda
        assert np.allclose(r.alvo, cam.alvo, atol=1e-12)
    assert np.allclose(_ndc(r, f), ndc, atol=1e-9)  # o ponto focal nunca escorrega


def test_deslocar_acompanha_mouse():  # mata M12
    cam = E((0.0, 0.0, 0.0), 10.0, 0.0, 0.0)  # direita = +Y, cima = +Z
    por_px = 2 * 10.0 * math.tan(math.radians(22.5)) / 480.0
    r = c3.deslocar(cam, 10, 0, 480.0)
    assert np.allclose(r.alvo, (0, -10 * por_px, 0), atol=1e-12)
    r = c3.deslocar(cam, 0, 10, 480.0)
    assert np.allclose(r.alvo, (0, 0, 10 * por_px), atol=1e-12)
    assert (r.distancia, r.azimute, r.elevacao) == (10.0, 0.0, 0.0)
    for k in CAMS:
        _igual(c3.deslocar(k, 0, 0, 480.0), k)
        r = c3.deslocar(k, 30, -20, 600.0)  # o ponto sob o mouse acompanha o arrasto: alvo anda no plano da tela
        _, _, f = k.eixos()
        assert (r.alvo - np.asarray(k.alvo)) @ f == pytest.approx(0.0, abs=1e-9)


# ---------- enquadrar ----------
def _dist_esperada(cam, cmin, cmax):
    """Fórmula de camera.cpp:34-47 (cada canto cabe, folga 5%)."""
    alvo = (np.asarray(cmin, float) + np.asarray(cmax, float)) / 2
    az, el = math.radians(cam.azimute), math.radians(cam.elevacao)
    dir_ = np.array([-math.sin(az), math.cos(az), 0.0])
    cima = np.array([-math.sin(el) * math.cos(az), -math.sin(el) * math.sin(az), math.cos(el)])
    para = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
    tv = math.tan(math.radians(cam.fov) / 2)
    th = tv * cam.proporcao
    dist = 0.0
    for m in range(8):
        o = np.array([(cmax if (m >> k) & 1 else cmin)[k] for k in range(3)], float) - alvo
        dist = max(dist, max(abs(o @ dir_) / th, abs(o @ cima) / tv) + o @ para)
    return alvo, dist * 1.05


@pytest.mark.parametrize("cam", CAMS)
def test_enquadrar_caixa_formula_e_folga(cam):  # mata M5
    cmin, cmax = (-10.0, -4.0, 0.0), (30.0, 12.0, 9.0)
    alvo, dist = _dist_esperada(cam, cmin, cmax)
    r = c3.enquadrar_caixa(cam, cmin, cmax)
    assert np.allclose(r.alvo, alvo) and r.distancia == pytest.approx(dist)
    assert (r.azimute, r.elevacao, r.fov, r.proporcao) == (cam.azimute, cam.elevacao, cam.fov, cam.proporcao)
    for m in range(8):  # todos os cantos dentro da tela
        canto = [(cmax if (m >> k) & 1 else cmin)[k] for k in range(3)]
        assert np.all(np.abs(_ndc(r, canto)) <= 1.0 + 1e-9)


def test_enquadrar_caixa_degenerada_e_gigante():
    cam = CAMS[0]
    r = c3.enquadrar_caixa(cam, (7.0, 7.0, 7.0), (7.0, 7.0, 7.0))  # caixa ponto
    assert np.allclose(r.alvo, (7, 7, 7)) and r.distancia == pytest.approx(c3.DIST_MIN)
    r = c3.enquadrar_caixa(cam, (-1e9, -1e9, -1e9), (1e9, 1e9, 1e9))
    assert r.distancia == pytest.approx(c3.DIST_MAX) and np.all(np.isfinite(r.alvo))


# ---------- caso 3: interpolação ----------
def _cam(az, **kw):
    base = dict(alvo=(0.0, 0.0, 0.0), distancia=10.0, azimute=az, elevacao=10.0)
    base.update(kw)
    return E(**base)


def test_interpolacao_extremos_e_limites():
    a = E((0.0, 0.0, 0.0), 10.0, 350.0, 10.0, fov=45.0, proporcao=1.5)
    b = E((10.0, -4.0, 6.0), 50.0, 10.0, 50.0, fov=65.0, proporcao=2.0)
    _igual(c3.interpolar_camera(a, b, 0.0), a)
    _igual(c3.interpolar_camera(a, b, 1.0), b)
    _igual(c3.interpolar_camera(a, b, -3.0), a)  # t limitado a [0, 1]
    _igual(c3.interpolar_camera(a, b, 9.0), b)
    r = c3.interpolar_camera(a, b, 0.5)
    assert min(a.distancia, b.distancia) < r.distancia < max(a.distancia, b.distancia)
    assert min(a.fov, b.fov) < r.fov < max(a.fov, b.fov)
    assert min(a.proporcao, b.proporcao) < r.proporcao < max(a.proporcao, b.proporcao)


def test_interpolacao_ease_out_cubico():  # mata M6
    a = E((0.0, 0.0, 0.0), 10.0, 0.0, 0.0, fov=40.0, proporcao=1.2)
    b = E((10.0, -4.0, 6.0), 50.0, 0.0, 40.0, fov=70.0, proporcao=2.0)
    for t, e in ((0.5, 0.875), (0.2, 0.488)):  # 1 - (1 - t)^3
        r = c3.interpolar_camera(a, b, t)
        assert np.allclose(r.alvo, e * np.asarray(b.alvo), atol=1e-12)
        assert r.distancia == pytest.approx(10.0 + e * 40.0)
        assert r.elevacao == pytest.approx(e * 40.0)
        assert r.fov == pytest.approx(40.0 + e * 30.0)
        assert r.proporcao == pytest.approx(1.2 + e * 0.8)


@pytest.mark.parametrize("az0,az1,meio", [(350.0, 10.0, 7.5), (10.0, 350.0, 352.5), (170.0, -170.0, 187.5), (-170.0, 170.0, -187.5)])
def test_interpolacao_menor_arco_azimute(az0, az1, meio):  # mata M1
    a, b = _cam(az0), _cam(az1)
    assert _circ(c3.interpolar_camera(a, b, 0.5).azimute, meio) < 1e-9
    ts = np.linspace(0.0, 1.0, 21)
    arcos = [_circ(c3.interpolar_camera(a, b, t).azimute, az0) for t in ts]
    assert all(x <= 20.0 + 1e-9 for x in arcos)  # nunca dá a volta longa de 340 graus
    assert all(y >= x - 1e-9 for x, y in zip(arcos, arcos[1:]))  # avança monotonicamente
    assert arcos[0] < 1e-9 and arcos[-1] == pytest.approx(20.0)


def test_interpolacao_nao_gera_nan():
    a, b = _cam(0.0, distancia=0.1), _cam(180.0, distancia=10000.0)
    for t in np.linspace(-1.0, 2.0, 13):
        r = c3.interpolar_camera(a, b, float(t))
        assert np.all(np.isfinite([*r.alvo, r.distancia, r.azimute, r.elevacao]))
    for ruim in (float("nan"), float("inf"), -float("inf")):
        with pytest.raises(ValueError):
            c3.interpolar_camera(a, b, ruim)


# ---------- caso 4: extremos e NaN ----------
def test_extremos_nunca_geram_nan():  # mata M11 (passos enormes estouram 0.9**x)
    cam, piv = CAMS[1], _pivo(CAMS[1])
    saidas = [
        c3.orbitar_em_pivo(cam, 1e9, -1e9, piv),
        c3.orbitar_em_pivo(cam, 1e9, 1e9, (1e9, -1e9, 1e9)),
        c3.deslocar(cam, 1e9, -1e9, 480.0),
        c3.deslocar(cam, 5.0, 5.0, 0.0),
        c3.deslocar(cam, 5.0, 5.0, -3.0),
        c3.aproximar_no_ponteiro(cam, 1e9, 1e9, -1e9, 800.0, 600.0),
        c3.aproximar_no_ponteiro(cam, -1e9, 10.0, 10.0, 800.0, 600.0),
        c3.aproximar_no_ponteiro(cam, 2.0, 10.0, 10.0, 0.0, 0.0),
        c3.aproximar_no_ponteiro(cam, 2.0, 10.0, 10.0, 800.0, 0.0),
        c3.enquadrar_caixa(cam, (1e9, 1e9, 1e9), (1e9, 1e9, 1e9)),
        c3.enquadrar_caixa(cam, (-1e9, 0.0, 0.0), (1e9, 0.0, 0.0)),
    ]
    for r in saidas:
        assert np.all(np.isfinite([*r.alvo, r.distancia, r.azimute, r.elevacao]))
        assert c3.DIST_MIN <= r.distancia <= c3.DIST_MAX
        assert abs(r.elevacao) <= c3.ELEVACAO_MAX
        assert np.all(np.isfinite(r.matriz_vista()))
    assert saidas[5].distancia == pytest.approx(c3.DIST_MIN)
    assert saidas[6].distancia == pytest.approx(c3.DIST_MAX)


@pytest.mark.parametrize("ruim", [float("nan"), float("inf"), -float("inf")])
def test_nan_e_inf_na_entrada_levantam_valueerror(ruim):
    cam, piv = CAMS[0], _pivo(CAMS[0])
    chamadas = [
        lambda: c3.orbitar_em_pivo(cam, ruim, 0.0, piv),
        lambda: c3.orbitar_em_pivo(cam, 0.0, ruim, piv),
        lambda: c3.orbitar_em_pivo(cam, 1.0, 1.0, (ruim, 0.0, 0.0)),
        lambda: c3.orbitar_em_pivo(cam, 1.0, 1.0, piv, graus_por_px=ruim),
        lambda: c3.deslocar(cam, ruim, 0.0, 480.0),
        lambda: c3.deslocar(cam, 0.0, ruim, 480.0),
        lambda: c3.deslocar(cam, 0.0, 0.0, ruim),
        lambda: c3.aproximar_no_ponteiro(cam, ruim, 1.0, 1.0, 800.0, 600.0),
        lambda: c3.aproximar_no_ponteiro(cam, 1.0, ruim, 1.0, 800.0, 600.0),
        lambda: c3.aproximar_no_ponteiro(cam, 1.0, 1.0, ruim, 800.0, 600.0),
        lambda: c3.aproximar_no_ponteiro(cam, 1.0, 1.0, 1.0, ruim, 600.0),
        lambda: c3.aproximar_no_ponteiro(cam, 1.0, 1.0, 1.0, 800.0, ruim),
        lambda: c3.interpolar_camera(cam, cam, ruim),
        lambda: c3.enquadrar_caixa(cam, (ruim, 0.0, 0.0), (1.0, 1.0, 1.0)),
        lambda: c3.enquadrar_caixa(cam, (0.0, 0.0, 0.0), (1.0, ruim, 1.0)),
        lambda: c3.analisar_elementos_distantes(np.array([[ruim, 0.0, 0.0], [0.0, 0.0, 0.0]]), np.ones((2, 3))),
        lambda: c3.analisar_elementos_distantes(np.zeros((2, 3)), np.array([[ruim, 1.0, 1.0], [1.0, 1.0, 1.0]])),
    ]
    for f in chamadas:
        with pytest.raises(ValueError):
            f()


# ---------- caso 5: elementos distantes ----------
def _cubos(centros, lado):
    c = np.asarray(centros, float)
    return c - lado / 2, c + lado / 2


def _aglomerado(n=20, espalhar=2.0, centro=(0.0, 0.0, 0.0)):
    rng = np.random.default_rng(7)
    return np.asarray(centro) + rng.uniform(-espalhar, espalhar, (n, 3))


def test_distantes_edificio_continuo_de_300_m_sem_falso_positivo():
    x = np.linspace(0.0, 300.0, 61)
    centros = np.stack([x, np.sin(x) * 10.0, np.zeros_like(x)], axis=1)
    r = c3.analisar_elementos_distantes(*_cubos(centros, 2.0))
    assert r.tem_distantes is False and r.indices_distantes == ()
    assert np.allclose(r.caixa_nucleo[0], r.caixa_total[0]) and np.allclose(r.caixa_nucleo[1], r.caixa_total[1])


@pytest.mark.parametrize("perdida", [(0.0, 0.0, 0.0), (5000.0, 0.0, 0.0), (0.0, 0.0, 5000.0)])
def test_distantes_isola_peca_perdida(perdida):
    centros = np.vstack([_aglomerado(20, 50.0, (1000.0, 2000.0, 20.0)), [perdida]])
    mn, mx = _cubos(centros, 2.0)
    r = c3.analisar_elementos_distantes(mn, mx)
    assert r.tem_distantes is True and tuple(int(i) for i in r.indices_distantes) == (20,)
    assert np.allclose(r.caixa_nucleo[0], mn[:20].min(axis=0)) and np.allclose(r.caixa_nucleo[1], mx[:20].max(axis=0))
    assert np.allclose(r.caixa_total[0], mn.min(axis=0)) and np.allclose(r.caixa_total[1], mx.max(axis=0))
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.tem_distantes = False


def test_distantes_piso_de_500_m():  # mata M9
    base = _aglomerado(10, 2.0)
    for x, esperado in ((400.0, False), (650.0, True)):
        mn, mx = _cubos(np.vstack([base, [[x, 0.0, 0.0]]]), 0.2)
        r = c3.analisar_elementos_distantes(mn, mx)
        assert r.tem_distantes is esperado
        assert tuple(r.indices_distantes) == ((10,) if esperado else ())


def test_distantes_limite_proporcional_ao_raio():  # mata M8
    base = _aglomerado(10, 100.0)  # peças grandes (lado 200 m: raio ~100-173 m, limite ~1000-1700 m)
    for x, esperado in ((800.0, False), (4000.0, True)):
        mn, mx = _cubos(np.vstack([base, [[x, 0.0, 0.0]]]), 200.0)
        r = c3.analisar_elementos_distantes(mn, mx)
        assert r.tem_distantes is esperado


def test_distantes_exige_dois_no_nucleo():  # mata M10
    for centros in ([[0.0, 0.0, 0.0]], [[0.0, 0.0, 0.0], [5000.0, 0.0, 0.0]]):
        r = c3.analisar_elementos_distantes(*_cubos(centros, 2.0))
        assert r.tem_distantes is False and tuple(r.indices_distantes) == ()
    # só 1 peça no núcleo (as outras duas estão a 3 km do centro mediano): nada é distante
    r = c3.analisar_elementos_distantes(*_cubos([[0.0, 0.0, 0.0], [3000.0, 0.0, 0.0], [6000.0, 0.0, 0.0]], 2.0))
    assert r.tem_distantes is False and tuple(r.indices_distantes) == ()
    # com 2 no núcleo e 1 muito longe, passa a haver distante
    r = c3.analisar_elementos_distantes(*_cubos([[0.0, 0.0, 0.0], [3.0, 0.0, 0.0], [5000.0, 0.0, 0.0]], 2.0))
    assert r.tem_distantes is True and tuple(r.indices_distantes) == (2,)


def test_distantes_conta_altura():  # mata M15 (distância só no plano XY)
    mn, mx = _cubos(np.vstack([_aglomerado(10, 2.0), [[0.0, 0.0, 3000.0]]]), 2.0)
    r = c3.analisar_elementos_distantes(mn, mx)
    assert r.tem_distantes is True and tuple(r.indices_distantes) == (10,)


def test_distantes_multiplos_fronteira_raios_e_forma():
    # 2+ distantes em distancias diferentes (mata argmax)
    centros = np.vstack([_aglomerado(10, 2.0), [[3000.0, 0.0, 0.0], [0.0, 5000.0, 0.0]]])
    mn, mx = _cubos(centros, 2.0)
    r = c3.analisar_elementos_distantes(mn, mx)
    assert r.tem_distantes is True and tuple(r.indices_distantes) == (10, 11)
    assert np.allclose(r.caixa_nucleo[0], mn[:10].min(axis=0)) and np.allclose(r.caixa_nucleo[1], mx[:10].max(axis=0))
    assert np.allclose(r.caixa_total[0], mn.min(axis=0)) and np.allclose(r.caixa_total[1], mx.max(axis=0))

    # Fronteira exata do piso de 500 m (mata 450/600 e > vs >=)
    nucleo_zero = np.zeros((4, 3))
    for x, esperado in ((499.0, False), (500.0, False), (501.0, True)):
        mn_f, mx_f = _cubos(np.vstack([nucleo_zero, [[x, 0.0, 0.0]]]), 0.2)
        rf = c3.analisar_elementos_distantes(mn_f, mx_f)
        assert rf.tem_distantes is esperado and tuple(rf.indices_distantes) == ((4,) if esperado else ())

    # Raios heterogeneos: 11 de raio 100 m + 2 gigantes de raio 1000 m -> mediana 100 m, limite 1000 m
    # Mata mean/max no lugar de median e fator 5/20 no lugar de 10.
    cs = np.array([[-1, 0, 0], [-1, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0],
                   [0, 0, 0], [0, 0, 0], [1, 0, 0], [1, 0, 0], [700, 0, 0], [1500, 0, 0]], float)
    raios = np.array([100, 100, 100, 100, 100, 100, 100, 1000, 1000, 100, 100, 100, 100], float)[:, None]
    mn_h = cs - np.hstack([raios, np.zeros((13, 2))])
    mx_h = cs + np.hstack([raios, np.zeros((13, 2))])
    rh = c3.analisar_elementos_distantes(mn_h, mx_h)
    assert rh.tem_distantes is True and tuple(rh.indices_distantes) == (12,)

    # Forma invalida e vazio (0, 3)
    for bad_mn, bad_mx in (
        (np.zeros((2, 3)), np.zeros((3, 3))),
        (np.zeros(3), np.ones(3)),
        (np.zeros((1, 2, 3)), np.ones((1, 2, 3))),
        (np.zeros((0, 3)), np.zeros((0, 3))),
    ):
        with pytest.raises(ValueError):
            c3.analisar_elementos_distantes(bad_mn, bad_mx)
