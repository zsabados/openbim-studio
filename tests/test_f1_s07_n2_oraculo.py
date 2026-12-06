# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N2: primitivas de captura de uma peca (`captura_geometria.py`). Nao editar na implementacao.

Python puro (numpy, sem Qt, sem `Cena`): nao precisa de tela nem de `obimcore`. Falha se o modulo faltar.

API exigida (nomes fixados aqui; spec F1-S07 secao 1.3):
- `openbim_app.viewport.captura_geometria.analisar(pontos, triangulos) -> GeometriaCaptura`
  `pontos` float64 (n, 3) em metros; `triangulos` uint32 (m, 3). Os vertices vem REPETIDOS por face (como o
  carregador); a solda (grade de 1e-5 m) e do modulo.
- `MAX_TRIANGULOS_CAPTURA == 200_000` e `ANGULO_VIVO` existem (valor de `ANGULO_VIVO` nao fixado: 30 graus).
- `GeometriaCaptura`: dataclass CONGELADA com
  - `vertices`: ndarray (j, 3);
  - `arestas`: ndarray (k, 2, 3), arestas vivas ja juntadas (colineares com vertice do meio de 2 arestas);
  - `arcos`: lista de objetos com `centro` (3,), `raio` (float), `normal` (3, unitaria, sinal livre) e `segmentos`
    (sequencia; no circulo fechado, 1 por aresta do poligono);
  - `faces`: lista de objetos com `centroide` (3,) (por area) e `triangulos` (indices de triangulo da entrada);
  - `grande_demais`: bool (peca acima do teto: so isto vale, as outras listas vazias).
- Aresta viva: borda (1 triangulo), nao variedade (3 ou mais), ou 2 triangulos com normais a mais de 30 graus;
  diagonal interna de face plana nunca e viva. Vertice de captura: onde a direcao muda mais de 30 graus ou o numero
  de arestas vivas nao e 2. Arco: cadeia de pelo menos 4 arestas vivas, mesmo comprimento e giro entre 0,5 e 45 graus
  por segmento, coplanar, centro por 3 pontos. Face: triangulos ligados por aresta nao viva e coplanares.

Mutantes que este oraculo mata:
- limite de angulo invertido (diagonais aparecem) -> test_cubo_basico, test_cubo_grade_2x2, test_leque_e_laje_com_furo
- sem juntar colineares (meio em 0,25; contagem de arestas) -> test_cubo_grade_2x2, test_parede, test_laje_com_furo
- sem teste de giro (borda do cilindro de 24 lados vira vertice) -> test_cilindro_24_lados
- cilindro de 8 lados acha circulo ou deixa de ter vertices -> test_cilindro_8_lados
- quadrado solto vira arco -> test_quadrado_solto
- centroide pela media dos vertices -> test_face_em_l, test_laje_com_furo
- sem solda (ou solda com tolerancia errada) -> test_solda, test_cubo_basico
- float32 mal tratado (tolerancia absoluta apertada demais) -> test_float32_longe_da_origem
- teto ignorado ou processado -> test_peca_grande
- estrutura mutavel (nao congelada) -> test_resultado_congelado
Mutantes novos (reforco OR3, revisao Neon 01):
- face por BFS so de aresta nao viva, sem coplanaridade (lateral curva vira face; duas faces a 20 graus viram uma)
  -> test_faces_so_coplanares, test_rampa_curva_nao_e_uma_face, test_cilindro_24_lados
- arco exigido na cadeia inteira entre vertices de grau != 2 (janela em arco nao acha arco) -> test_janela_em_arco
- anel fechado quase reto (giro < 0,5 grau) sem vertice de corte: arestas somem -> test_anel_quase_reto
- filtro de area minima desligado (_AREA_MINIMA < 0): triangulos de area 0 viram bordas -> test_degenerados_e_vazio
- NaN/inf convertidos para inteiro na solda (RuntimeWarning) ou excecao -> test_nan_sem_aviso
- checagem de coplanaridade do arco desligada (_TOL_PLANO_ARCO enorme): anel levemente torto vira arco
  -> test_arco_nao_coplanar
"""
from __future__ import annotations

import dataclasses
import math
import warnings

import numpy as np
import pytest

CAMINHO = "openbim_app.viewport.captura_geometria"


def _analisar(tris):
    mod = __import__(CAMINHO, fromlist=["analisar"])
    pontos, tri = _malha(tris)
    return mod.analisar(pontos, tri)


# ---------- construtores de malha (vertices repetidos por triangulo, como o carregador) ----------
def _malha(tris):
    pontos = np.asarray(tris, dtype=np.float64).reshape(-1, 3)
    tri = np.arange(len(pontos), dtype=np.uint32).reshape(-1, 3)
    return pontos, tri


def _quad(a, b, c, d, n=1):
    """Quadrilatero a-b-c-d (antihorario visto de fora) em n x n celulas, 2 triangulos por celula."""
    a, b, c, d = (np.asarray(p, dtype=np.float64) for p in (a, b, c, d))
    ponto = lambda u, v: (a * (1 - u) + b * u) * (1 - v) + (d * (1 - u) + c * u) * v  # noqa: E731
    saida = []
    for i in range(n):
        for j in range(n):
            p00, p10 = ponto(i / n, j / n), ponto((i + 1) / n, j / n)
            p11, p01 = ponto((i + 1) / n, (j + 1) / n), ponto(i / n, (j + 1) / n)
            saida += [(p00, p10, p11), (p00, p11, p01)]
    return saida


_FACES_CUBO = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]  # normais p/ fora


def _cantos(dx, dy, dz, origem=(0.0, 0.0, 0.0)):
    o = np.asarray(origem, dtype=np.float64)
    return [o + np.array(p) * (dx, dy, dz) for p in
            [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]]


def _caixa(dx, dy, dz, n=1, origem=(0.0, 0.0, 0.0)):
    v = _cantos(dx, dy, dz, origem)
    return [t for f in _FACES_CUBO for t in _quad(*(v[i] for i in f), n=n)]


def _centros_caixa(dx, dy, dz, origem=(0.0, 0.0, 0.0)):
    v = _cantos(dx, dy, dz, origem)
    return [np.mean([v[i] for i in f], axis=0) for f in _FACES_CUBO]


def _girar(tris, rz, rx):
    cz, sz, cx, sx = math.cos(rz), math.sin(rz), math.cos(rx), math.sin(rx)
    r = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]) @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    return r, [tuple(r @ np.asarray(p) for p in t) for t in tris]


def _cilindro(raio, altura, lados, x0=0.0, y0=0.0):
    ang = [2 * math.pi * i / lados for i in range(lados)]
    base = [np.array([x0 + raio * math.cos(a), y0 + raio * math.sin(a), 0.0]) for a in ang]
    topo = [p + (0, 0, altura) for p in base]
    cb, ct = np.array([x0, y0, 0.0]), np.array([x0, y0, altura])
    tris = []
    for i in range(lados):
        j = (i + 1) % lados
        tris += [(base[i], base[j], topo[j]), (base[i], topo[j], topo[i])]  # lateral, normal para fora
        tris.append((ct, topo[i], topo[j]))  # tampa de cima em leque, normal +z
        tris.append((cb, base[j], base[i]))  # tampa de baixo em leque, normal -z
    return tris


# ---------- comparacoes ----------
def _casa(obtidos, esperados, tol):
    """Cada esperado tem exatamente um obtido a menos de tol e as contagens batem."""
    obtidos = [np.asarray(o, dtype=np.float64) for o in obtidos]
    esperados = [np.asarray(e, dtype=np.float64) for e in esperados]
    assert len(obtidos) == len(esperados), f"contagem {len(obtidos)} != {len(esperados)}"
    for e in esperados:
        achados = [o for o in obtidos if np.linalg.norm(o - e) < tol]
        assert len(achados) == 1, f"esperado {e}: {len(achados)} correspondencias"


def _comprimentos(g):
    return np.sort(np.linalg.norm(g.arestas[:, 1] - g.arestas[:, 0], axis=1))


def _tem_aresta(g, a, b, tol=1e-9):
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    for p, q in g.arestas:
        if (np.linalg.norm(p - a) < tol and np.linalg.norm(q - b) < tol) or \
           (np.linalg.norm(p - b) < tol and np.linalg.norm(q - a) < tol):
            return True
    return False


# ---------- testes ----------
def test_modulo_e_constantes():
    mod = __import__(CAMINHO, fromlist=["analisar"])
    assert mod.MAX_TRIANGULOS_CAPTURA == 200_000
    assert hasattr(mod, "ANGULO_VIVO") and callable(mod.analisar)


def test_resultado_congelado():
    g = _analisar(_caixa(1, 1, 1))
    assert dataclasses.is_dataclass(g)
    with pytest.raises(dataclasses.FrozenInstanceError):
        g.vertices = None
    for campo in ("vertices", "arestas", "arcos", "faces", "grande_demais"):
        assert hasattr(g, campo), campo
    assert g.grande_demais is False


def test_cubo_basico():
    """Cubo 1 m: 8 vertices, 12 arestas de comprimento 1, 6 faces com centroide no centro, nenhum arco."""
    g = _analisar(_caixa(1, 1, 1))
    _casa(g.vertices, _cantos(1, 1, 1), 1e-9)
    assert g.arestas.shape == (12, 2, 3)
    assert np.allclose(_comprimentos(g), 1.0, atol=1e-9)
    assert len(g.faces) == 6
    _casa([f.centroide for f in g.faces], _centros_caixa(1, 1, 1), 1e-9)
    assert len(g.arcos) == 0


def test_cubo_grade_2x2():
    """Cada face partida em 2x2: continua 8 vertices e 12 arestas juntadas; meio de cada aresta em 0,5."""
    g = _analisar(_caixa(1, 1, 1, n=2))
    assert len(g.vertices) == 8 and g.arestas.shape == (12, 2, 3)
    assert np.allclose(_comprimentos(g), 1.0, atol=1e-9)
    meios = g.arestas.mean(axis=1)
    for m in meios:  # um eixo em 0,5 e os outros dois nas pontas (0 ou 1)
        meio = np.isclose(m, 0.5, atol=1e-9)
        assert meio.sum() == 1 and np.all(np.isclose(m[~meio], 0.0, atol=1e-9) | np.isclose(m[~meio], 1.0, atol=1e-9))
    assert len(g.faces) == 6
    _casa([f.centroide for f in g.faces], _centros_caixa(1, 1, 1), 1e-9)
    assert len(g.arcos) == 0


def test_parede():
    """Parede 6,0 x 0,15 x 2,8: 4 arestas de cada comprimento; meio da aresta longa a 3,0 do canto."""
    g = _analisar(_caixa(6.0, 0.15, 2.8, n=2))
    assert g.arestas.shape == (12, 2, 3) and len(g.vertices) == 8
    esperado = np.sort([6.0] * 4 + [0.15] * 4 + [2.8] * 4)
    assert np.allclose(_comprimentos(g), esperado, atol=1e-9)
    longas = [a for a in g.arestas if abs(np.linalg.norm(a[1] - a[0]) - 6.0) < 1e-9]
    assert len(longas) == 4
    for p, q in longas:
        assert min(p[0], q[0]) == pytest.approx(0.0, abs=1e-9)
        assert (p[0] + q[0]) / 2 == pytest.approx(3.0, abs=1e-9)


def test_cilindro_24_lados():
    """r 0,3, h 2,8, 24 lados (15 graus): 2 circulos; lateral nao viva; borda nao vira vertice; 26 faces (2 tampas +
    24 facetas planas com centroide a r*cos(7,5 graus) do eixo). Obs.: a expectativa antiga (3 faces) e a de 2 faces
    escritas no reforco estavam erradas pela spec 1.3 (face = ligada por aresta nao viva E coplanar), nao e afrouxamento."""
    x0, y0 = 2.0, -1.5
    g = _analisar(_cilindro(0.3, 2.8, 24, x0, y0))
    assert len(g.arcos) == 2
    arcos = sorted(g.arcos, key=lambda a: a.centro[2])
    _casa([a.centro for a in arcos], [(x0, y0, 0.0), (x0, y0, 2.8)], 1e-6)
    for a in arcos:
        assert a.raio == pytest.approx(0.3, abs=1e-6)
        assert abs(abs(float(np.dot(a.normal, (0, 0, 1)))) - 1.0) < 1e-6
        assert len(a.segmentos) == 24
    assert len(g.arestas) == 48  # so os dois aneis; nenhuma aresta lateral
    assert np.allclose(g.arestas[:, 0, 2], g.arestas[:, 1, 2], atol=1e-9)
    assert len(g.vertices) == 0
    # spec 1.3: face = triangulos ligados por aresta nao viva E coplanares (normal < 0,5 grau). Cada faceta plana da
    # lateral (24 quadrilateros) e uma face propria: 2 tampas + 24 facetas = 26.
    assert len(g.faces) == 26
    centroides = sorted((np.asarray(f.centroide) for f in g.faces), key=lambda c: (round(c[2], 6), c[2]))
    _casa([c for c in centroides if abs(c[2]) < 1e-6 or abs(c[2] - 2.8) < 1e-6 and np.hypot(c[0] - x0, c[1] - y0) < 1e-6],
          [(x0, y0, 0.0), (x0, y0, 2.8)], 1e-6)
    facetas = [c for c in centroides if abs(c[2] - 1.4) < 1e-6]
    assert len(facetas) == 24
    apotema = 0.3 * math.cos(math.radians(7.5))
    assert all(abs(np.hypot(c[0] - x0, c[1] - y0) - apotema) < 1e-6 for c in facetas)
    angulos = sorted(round(math.degrees(math.atan2(c[1] - y0, c[0] - x0)) % 360, 4) for c in facetas)
    assert np.allclose(angulos, [7.5 + 15 * k for k in range(24)], atol=1e-3)


def test_cilindro_8_lados():
    """8 lados (45 graus): laterais vivas, cada vertice da borda tem 3 arestas vivas e vira vertice; sem circulo."""
    g = _analisar(_cilindro(0.3, 2.8, 8))
    assert len(g.arcos) == 0
    assert len(g.vertices) == 16
    assert len(g.arestas) == 24


def test_cubo_girado():
    """Cubo girado 37 graus em Z e 10 em X: mesmas contagens e comprimentos."""
    r, tris = _girar(_caixa(1, 1, 1, n=2), math.radians(37), math.radians(10))
    g = _analisar(tris)
    assert len(g.vertices) == 8 and g.arestas.shape == (12, 2, 3) and len(g.faces) == 6 and len(g.arcos) == 0
    assert np.allclose(_comprimentos(g), 1.0, atol=1e-9)
    _casa(g.vertices, [r @ p for p in _cantos(1, 1, 1)], 1e-9)
    _casa([f.centroide for f in g.faces], [r @ c for c in _centros_caixa(1, 1, 1)], 1e-9)


def test_leque_e_laje_com_furo():
    """Face em leque de 6 vertices: diagonais nao vivas. (A laje com furo tem teste proprio.)"""
    hexa = [np.array([math.cos(a), math.sin(a), 0.0]) for a in (2 * math.pi * i / 6 for i in range(6))]
    g = _analisar([(hexa[0], hexa[i], hexa[i + 1]) for i in range(1, 5)])
    assert g.arestas.shape == (6, 2, 3)
    assert np.allclose(_comprimentos(g), 1.0, atol=1e-9)
    assert len(g.vertices) == 6 and len(g.faces) == 1 and len(g.arcos) == 0  # giro de 60 graus: nao e circulo
    _casa([g.faces[0].centroide], [(0.0, 0.0, 0.0)], 1e-9)


def _laje_com_furo():
    xs, ys, esp = [0.0, 1.5, 2.5, 4.0], [0.0, 1.0, 2.0, 3.0], 0.2
    tris = []
    for i in range(3):
        for j in range(3):
            if (i, j) == (1, 1):
                continue
            p = lambda z: [(xs[i], ys[j], z), (xs[i + 1], ys[j], z), (xs[i + 1], ys[j + 1], z), (xs[i], ys[j + 1], z)]  # noqa: E731
            tris += _quad(*p(esp))  # topo, normal +z
            tris += _quad(*reversed(p(0.0)))  # fundo, normal -z
    externo = [(0, 0), (1.5, 0), (2.5, 0), (4, 0), (4, 1), (4, 2), (4, 3), (2.5, 3), (1.5, 3), (0, 3), (0, 2), (0, 1)]
    furo = [(1.5, 1), (1.5, 2), (2.5, 2), (2.5, 1)]  # horario: a normal da parede aponta para dentro do furo
    for anel in (externo, furo):
        for k, (x, y) in enumerate(anel):
            x2, y2 = anel[(k + 1) % len(anel)]
            tris += _quad((x, y, 0), (x2, y2, 0), (x2, y2, esp), (x, y, esp))
    return tris


def test_laje_com_furo():
    """Laje 4 x 3 x 0,2 com furo 1 x 1: as 4 arestas do furo (em cima e embaixo) sao vivas; 24 arestas, 16 vertices."""
    g = _analisar(_laje_com_furo())
    assert g.arestas.shape == (24, 2, 3) and len(g.vertices) == 16 and len(g.arcos) == 0
    for z in (0.0, 0.2):
        furo = [(1.5, 1, z), (1.5, 2, z), (2.5, 2, z), (2.5, 1, z)]
        for k in range(4):
            assert _tem_aresta(g, furo[k], furo[(k + 1) % 4]), (z, k)
        assert _tem_aresta(g, (0, 0, z), (4, 0, z))  # aresta externa juntada (3 trechos viram 1)
    assert len(g.faces) == 10  # topo, fundo, 4 paredes externas e 4 do furo
    topo = [f for f in g.faces if abs(f.centroide[2] - 0.2) < 1e-9 and abs(f.centroide[0] - 2.0) < 1e-9]
    assert len(topo) == 1  # centroide do topo (com furo central) no centro da laje
    assert topo[0].centroide[1] == pytest.approx(1.5, abs=1e-9)


def test_quadrado_solto():
    """Malha aberta de um quadrado: 4 arestas de borda, diagonal nao viva, nenhum arco (giro de 90 graus)."""
    g = _analisar(_quad((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)))
    assert g.arestas.shape == (4, 2, 3) and len(g.vertices) == 4
    assert np.allclose(_comprimentos(g), 1.0, atol=1e-9)
    assert len(g.arcos) == 0 and len(g.faces) == 1


def test_face_em_l():
    """Face em L (3 quadrados de 1 m): centroide por area (5/6, 5/6), nao a media dos vertices (7/8)."""
    um = lambda x, y: _quad((x, y, 0), (x + 1, y, 0), (x + 1, y + 1, 0), (x, y + 1, 0))  # noqa: E731
    g = _analisar(um(0, 0) + um(1, 0) + um(0, 1))
    assert len(g.faces) == 1
    _casa([g.faces[0].centroide], [(5 / 6, 5 / 6, 0.0)], 1e-9)
    assert g.arestas.shape == (6, 2, 3) and len(g.vertices) == 6
    assert np.allclose(_comprimentos(g), [1, 1, 1, 1, 2, 2], atol=1e-9)


def test_solda():
    """Vertices a 5e-6 m viram um (quadrado de 2 triangulos: 1 face, 4 arestas); a 5e-4 m nao viram."""
    # deslocamento 5e-6 entre as copias, ambas dentro da mesma celula da grade (A em -3e-6, A' em +2e-6)
    a1, a2 = (-3e-6, 0.0, 0.0), (2e-6, 0.0, 0.0)
    c1, c2 = (1.0 - 3e-6, 1.0, 0.0), (1.0 + 2e-6, 1.0, 0.0)
    b, d = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    g = _analisar([(a1, b, c1), (a2, c2, d)])
    assert len(g.faces) == 1 and g.arestas.shape == (4, 2, 3)
    deslocado = 5e-4
    g2 = _analisar([((0, 0, 0), b, (1, 1, 0)), ((deslocado, 0, 0), (1 + deslocado, 1, 0), d)])
    assert len(g2.faces) == 2 and g2.arestas.shape == (6, 2, 3)


def test_float32_longe_da_origem():
    """Cubo de 1,3 m em float32 a cerca de 1000 m: comprimentos com erro < 1e-3 e mesma topologia."""
    tris = _caixa(1.3, 1.3, 1.3, n=2, origem=(1000.123, 1000.456, 1000.789))
    pontos, tri = _malha(tris)
    mod = __import__(CAMINHO, fromlist=["analisar"])
    g = mod.analisar(pontos.astype(np.float32).astype(np.float64), tri)
    assert len(g.vertices) == 8 and g.arestas.shape == (12, 2, 3) and len(g.faces) == 6 and len(g.arcos) == 0
    assert np.all(np.abs(_comprimentos(g) - 1.3) < 1e-3)


def test_peca_grande():
    """Acima de MAX_TRIANGULOS_CAPTURA: marcada grande_demais e sem primitivas."""
    mod = __import__(CAMINHO, fromlist=["analisar"])
    n = mod.MAX_TRIANGULOS_CAPTURA + 1
    pontos = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float64)
    g = mod.analisar(pontos, np.tile(np.array([[0, 1, 2]], dtype=np.uint32), (n, 1)))
    assert g.grande_demais is True
    assert len(g.vertices) == 0 and len(g.arestas) == 0 and len(g.arcos) == 0 and len(g.faces) == 0


# ---------- reforco OR3: faces so coplanares, arco aberto, anel quase reto, degenerados, NaN, arco torto ----------
def test_faces_so_coplanares():
    """Duas folhas a 20 graus (aresta nao viva, < 30): continuam DUAS faces; cada centroide no seu plano."""
    a = math.radians(20)
    folha1 = _quad((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))
    c, s = math.cos(a), math.sin(a)
    folha2 = _quad((1, 0, 0), (1 + c, 0, s), (1 + c, 1, s), (1, 1, 0))
    g = _analisar(folha1 + folha2)
    assert len(g.faces) == 2
    _casa([f.centroide for f in g.faces], [(0.5, 0.5, 0.0), (1 + c / 2, 0.5, s / 2)], 1e-9)
    assert g.arestas.shape == (6, 2, 3)  # 2 folhas soltas: so a borda; a dobra (aresta nao viva) nao entra


def test_rampa_curva_nao_e_uma_face():
    """Tira curva: 10 trechos de 0,2 m, cada um 5 graus mais inclinado. Nenhuma aresta e viva, mas sao 10 faces."""
    perfil, ang = [(0.0, 0.0)], 0.0
    for _ in range(10):
        perfil.append((perfil[-1][0] + 0.2 * math.cos(math.radians(ang)), perfil[-1][1] + 0.2 * math.sin(math.radians(ang))))
        ang += 5.0
    tris = []
    for (x0, z0), (x1, z1) in zip(perfil, perfil[1:]):
        tris += _quad((x0, 0, z0), (x1, 0, z1), (x1, 1, z1), (x0, 1, z0))
    g = _analisar(tris)
    assert len(g.faces) == 10
    _casa([f.centroide for f in g.faces],
          [((x0 + x1) / 2, 0.5, (z0 + z1) / 2) for (x0, z0), (x1, z1) in zip(perfil, perfil[1:])], 1e-9)


def test_janela_em_arco():
    """Folha: base 1 m, lados de 1 m e topo em semicirculo (12 lados de 15 graus, centro (0,5; 1), raio 0,5), tangente
    aos lados. Acha 1 arco com centro e raio certos; os 3 trechos retos continuam arestas; o semicirculo nao e reta."""
    raio, centro = 0.5, np.array([0.5, 1.0, 0.0])
    arco = [centro + raio * np.array([math.cos(math.radians(15 * k)), math.sin(math.radians(15 * k)), 0.0]) for k in range(13)]
    anel = [np.array([0.0, 0.0, 0.0]), np.array([1.0, 0.0, 0.0])] + arco  # arco[12] = (0, 1): fecha com o lado esquerdo
    meio = np.array([0.5, 0.5, 0.0])
    g = _analisar([(meio, anel[i], anel[(i + 1) % len(anel)]) for i in range(len(anel))])
    assert len(g.arcos) == 1
    a = g.arcos[0]
    assert np.linalg.norm(np.asarray(a.centro) - centro) < 1e-6 and a.raio == pytest.approx(raio, abs=1e-6)
    assert abs(abs(float(np.dot(a.normal, (0, 0, 1)))) - 1.0) < 1e-6 and len(a.segmentos) == 12
    assert g.arestas.shape == (15, 2, 3)  # 3 retas + 12 trechos do arco
    for p, q in (((0, 0, 0), (1, 0, 0)), ((1, 0, 0), (1, 1, 0)), ((0, 1, 0), (0, 0, 0))):
        assert _tem_aresta(g, p, q), (p, q)
    assert any(np.linalg.norm(v - (0, 0, 0)) < 1e-9 for v in g.vertices)  # canto de 90 graus continua vertice
    assert any(np.linalg.norm(v - (1, 0, 0)) < 1e-9 for v in g.vertices)


def test_anel_quase_reto():
    """Folha de 800 lados (giro 0,45 grau, abaixo de 0,5): nao e arco, mas as arestas NAO podem sumir (anel fechado
    sem canto). Pontas sobre o anel e comprimento total passa da metade do perimetro (6,28 m)."""
    n = 800
    ang = [2 * math.pi * i / n for i in range(n)]
    anel = [np.array([math.cos(t), math.sin(t), 0.0]) for t in ang]
    centro = np.zeros(3)
    g = _analisar([(centro, anel[i], anel[(i + 1) % n]) for i in range(n)])
    assert len(g.arcos) == 0
    assert len(g.arestas) >= 1, "o anel fechado quase reto fez todas as arestas sumirem"
    assert np.allclose(np.linalg.norm(g.arestas.reshape(-1, 3), axis=1), 1.0, atol=1e-9)
    assert _comprimentos(g).sum() > 3.0


def test_degenerados_e_vazio():
    """Triangulos de area 0 (colineares ou pontos repetidos) sao ignorados: nada de bordas falsas; peca vazia nao cai."""
    mod = __import__(CAMINHO, fromlist=["analisar"])
    ruins = [((0, 0, 0), (0.5, 0, 0), (1, 0, 0)), ((0, 0, 0), (0, 0, 0), (1, 1, 1)), ((2, 2, 2), (2, 2, 2), (2, 2, 2))]
    g = _analisar(ruins)
    assert g.vertices.shape == (0, 3) and g.arestas.shape == (0, 2, 3) and len(g.arcos) == 0 and len(g.faces) == 0
    g = _analisar(_caixa(1, 1, 1) + ruins)  # junto de um cubo (um dos ruins corre sobre a aresta do cubo)
    assert len(g.vertices) == 8 and g.arestas.shape == (12, 2, 3) and len(g.faces) == 6 and len(g.arcos) == 0
    for pontos, tri in ((np.empty((0, 3)), np.empty((0, 3), dtype=np.uint32)),
                        (np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]]), np.empty((0, 3), dtype=np.uint32))):
        g = mod.analisar(pontos, tri)
        assert g.grande_demais is False
        assert len(g.vertices) == 0 and len(g.arestas) == 0 and len(g.arcos) == 0 and len(g.faces) == 0


def test_nan_sem_aviso():
    """NaN e inf em `pontos`: o triangulo some, o resto da peca sai igual; sem excecao e sem RuntimeWarning."""
    nan, inf = float("nan"), float("inf")
    sujos = [((nan, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 0, 0), (inf, 0, 0), (0, 1, 0)), ((nan, nan, nan),) * 3]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        g = _analisar(_caixa(1, 1, 1) + sujos)
        g2 = _analisar(sujos)
    assert len(g.vertices) == 8 and g.arestas.shape == (12, 2, 3) and len(g.faces) == 6 and len(g.arcos) == 0
    assert np.all(np.isfinite(g.vertices)) and np.all(np.isfinite(g.arestas))
    assert len(g2.vertices) == 0 and len(g2.arestas) == 0 and len(g2.faces) == 0


def test_arco_nao_coplanar():
    """Cilindro de 24 lados com UM vertice do anel de cima erguido 1 mm: comprimentos e giros ainda dentro da tolerancia,
    mas o anel nao e coplanar (1e-3 > 1e-4): so o anel de baixo e circulo."""
    r, h = 0.3, 2.8
    pontos, tri = _malha(_cilindro(r, h, 24))
    alvo = np.array([r * math.cos(2 * math.pi * 5 / 24), r * math.sin(2 * math.pi * 5 / 24), h])
    pontos[np.linalg.norm(pontos - alvo, axis=1) < 1e-9, 2] += 1e-3
    g = __import__(CAMINHO, fromlist=["analisar"]).analisar(pontos, tri)
    assert len(g.arcos) == 1 and g.arcos[0].centro[2] == pytest.approx(0.0, abs=1e-6)
    assert g.arcos[0].raio == pytest.approx(r, abs=1e-6)
