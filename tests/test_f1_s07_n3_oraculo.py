# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N3: escolha do ponto de captura (`captura.py`). Nao editar na implementacao. Spec F1-S07 secao 1.4.

Python puro (numpy, sem Qt, sem `Cena`): nao precisa de tela nem de `obimcore`. Falha se o modulo faltar. A camera e um
furo de agulha montado aqui (`projetar` e `raio` da mesma base); `visiveis` e um duble que esconde pontos escolhidos.

API exigida (nomes fixados aqui):
- `openbim_app.viewport.captura`: `RAIO_CAPTURA_PX == 10`, `TOL_INTERSECAO == 1e-4`.
- `Captura(tipo, ponto, dist_px)` (campos com esses nomes; `ponto` = 3 floats; `dist_px` = distancia na tela entre o
  cursor e a projecao do candidato); `tipo` em {"vertice", "intersecao", "meio", "centro", "aresta", "face"}.
- `candidatos(geoms, cursor_px, raio_cursor, ponto_face, projetar, visiveis, raio_px=RAIO_CAPTURA_PX) -> list[Captura]`
  `geoms`: sequencia de `captura_geometria.GeometriaCaptura`; `cursor_px` (x, y); `raio_cursor` = (origem, direcao
  unitaria), como `Cena.raio`; `ponto_face` = (x, y, z) do acerto do pixel do cursor ou None; `projetar(pontos (N, 3))
  -> (N, 2)` (NaN atras da camera); `visiveis(pontos (N, 3)) -> sequencia de bool`.
  Pilha: candidatos dentro de `raio_px`, visiveis, ordenados por (prioridade, dist_px); prioridade vertice > intersecao >
  meio > centro > aresta > face (face = `ponto_face`, sempre por ultimo). Candidatos a menos de 1e-4 m um do outro viram
  um so (fica o de maior prioridade). So os 16 primeiros vao ao `visiveis` (os outros saem).
  Aresta: ponto da aresta mais perto do RAIO do cursor (limitado ao segmento). Meio: meio da aresta juntada. Centro: centro
  de arco com o cursor perto de um segmento do arco (ou do centro); centroide de face plana com o cursor perto dele (o
  `dist_px` do centro nao e fixado aqui). Intersecao: pares de arestas (de uma ou varias pecas) cujos pontos mais proximos
  distam <= TOL_INTERSECAO, com o ponto no interior de pelo menos uma; ponto = media dos dois.
- `proximo_indice(indice, pilha_antiga, pilha_nova) -> int` (chamada a cada Tab): mesma lista de pontos (dist_px pode
  mudar) -> (indice + 1) % len; lista diferente ou vazia -> 0.
- `escolher_eixo(p0, cursor_px, projetar) -> int` (0, 1, 2): eixo cuja direcao PROJETADA a partir de p0 mais se alinha
  (|cos|) com o vetor projecao(p0) -> cursor.
- `ponto_travado(p0, eixo, captura_ou_none, raio_cursor) -> tuple | None`: com captura, p0 + e*((c - p0).e); sem, ponto
  da reta do eixo mais perto do raio; raio quase paralelo ao eixo (|cos| > 0,98) sem captura: None.

Mutantes que este oraculo mata:
- prioridade trocada / ordem so por distancia -> test_meio_antes_de_aresta, test_pilha_no_canto_e_tab, test_centro_do_cilindro
- distancia medida em metros, nao em pixels -> test_limite_do_raio
- ponto da aresta pelo cursor no plano da tela (nao pelo raio) -> test_aresta_ponto_mais_perto_do_raio
- tolerancia de intersecao grande (reversas a 1 cm aceitas) ou sem exigir ponto interior -> test_intersecao
- visivel ignorado / mais de 16 ao visiveis -> test_visivel_falso_tira_o_candidato, test_so_16_ao_visiveis
- Tab sem voltar ao inicio, sem zerar com pilha nova -> test_pilha_no_canto_e_tab
- eixo escolhido pelo mundo, nao pela tela -> test_escolher_eixo
- sem juntar candidatos iguais (vertice de duas pecas duas vezes) -> test_vertice_comum_aparece_uma_vez
- centro so pela distancia ao centro (cursor na borda do cilindro nao acha) -> test_centro_do_cilindro
- ponto travado fora da reta do eixo, sem None no raio paralelo -> test_ponto_travado
Mutantes novos (reforco OR3, revisao Neon 01):
- arestas atras da camera (NaN na projecao) entram no laco O(n^2) de intersecoes -> test_custo_arestas_atras_da_camera
- intersecao: parametros t e s fora de [0, 1] ao mesmo tempo travam so um (T obliquo perdido)
  -> test_intersecao_em_t_obliquo
- tolerancia de intersecao frouxa (2e-4 ou 1 cm aceitos) -> test_intersecao_em_t_obliquo
- paralelas/colineares sobrepostas viram intersecao -> test_paralelas_sobrepostas_sem_intersecao
Mutantes novos (custo, pedido do lider apos a N6a-OR): resultado CORRETO e mediana de 5 chamadas < 100 ms com
  (a) 500 arestas cruzando o plano da camera (uma ponta com projecao NaN) -> test_custo_500_arestas_cruzando_a_camera
  (b) 500 arestas concorrentes num ponto sob o cursor                      -> test_custo_500_arestas_concorrentes
  (c) 2000 arestas visiveis em grade, ~100 perto do cursor                 -> test_custo_2000_arestas_em_grade
  Medido hoje: (a) ~585 ms, (b) ~200 ms. DICA ao implementador: antes do laco de pares (1) recortar cada segmento pelo
  plano da camera (parte a frente do `perto`; sem parte a frente: descarta) e projetar so o pedaco que fica; (2) descartar
  o segmento cuja caixa envolvente projetada (+ margem do raio) nao toca o disco do cursor; (3) entre os restantes,
  formar pares so com caixa envolvente projetada que se sobrepoe (vetorizado em numpy, sem laco Python por par).
"""
from __future__ import annotations

import dataclasses
import importlib
import math

import numpy as np
import pytest
from test_f1_s07_n2_oraculo import _caixa, _cilindro, _malha

from openbim_app.viewport.captura_geometria import FaceCaptura, GeometriaCaptura, analisar

CAMINHO = "openbim_app.viewport.captura"


def _cap():  # lido tarde: cada teste falha sozinho enquanto o modulo nao existe
    return importlib.import_module(CAMINHO)


class Camera:
    """Furo de agulha: f pixels de distancia focal, centro (cx, cy), y da tela para baixo, Z para cima."""

    def __init__(self, pos, alvo, f=1000.0, cx=400.0, cy=300.0):
        self.o, self.f, self.c = np.array(pos, float), f, np.array((cx, cy))
        fr = np.array(alvo, float) - self.o
        self.fr = fr / np.linalg.norm(fr)
        d = np.cross(self.fr, (0.0, 0.0, 1.0))
        self.dir = d / np.linalg.norm(d)
        self.cima = np.cross(self.dir, self.fr)

    def projetar(self, pts):
        v = np.asarray(pts, float).reshape(-1, 3) - self.o
        z = v @ self.fr
        with np.errstate(all="ignore"):
            out = np.stack([self.c[0] + self.f * (v @ self.dir) / z, self.c[1] - self.f * (v @ self.cima) / z], 1)
        out[z <= 1e-9] = np.nan
        return out

    def p(self, ponto):
        return self.projetar([ponto])[0]

    def raio(self, x, y):
        d = self.fr + (x - self.c[0]) / self.f * self.dir - (y - self.c[1]) / self.f * self.cima
        return tuple(self.o), tuple(d / np.linalg.norm(d))


class Vis:
    """Duble de `visiveis`: falso para os pontos escondidos (1e-6 m); guarda cada chamada."""

    def __init__(self, escondidos=()):
        self.esc, self.chamadas = [np.array(p, float) for p in escondidos], []

    def __call__(self, pts):
        pts = np.asarray(pts, float).reshape(-1, 3)
        self.chamadas.append(pts.copy())
        return [all(np.linalg.norm(p - h) > 1e-6 for h in self.esc) for p in pts]


def _geom(vertices=(), arestas=(), faces=()):
    return GeometriaCaptura(np.array(vertices, float).reshape(-1, 3), np.array(arestas, float).reshape(-1, 2, 3), (),
                            tuple(FaceCaptura(np.array(c, float), np.zeros(1, np.uint32)) for c in faces))


def _pilha(geoms, cam, cursor, ponto_face=None, vis=None, **kw):
    cursor = (float(cursor[0]), float(cursor[1]))
    return _cap().candidatos(geoms, cursor, cam.raio(*cursor), ponto_face, cam.projetar, vis or Vis(), **kw)


def _tipos(pilha):
    return [c.tipo for c in pilha]


def _perto(a, b, tol=1e-9):
    return float(np.linalg.norm(np.asarray(a, float) - np.asarray(b, float))) <= tol


def _mais_perto_seg_raio(a, b, o, d):
    """Ponto do segmento a-b mais perto da reta o + s d (parametro limitado a [0, 1])."""
    a, b, o, d = (np.asarray(x, float) for x in (a, b, o, d))
    u, w0 = b - a, a - o
    uu, ud, uw, dw = u @ u, u @ d, u @ w0, d @ w0
    t = (ud * dw - uw) / (uu - ud * ud)
    return a + min(1.0, max(0.0, t)) * u


def _dist_seg_2d(p, a, b):
    t = np.clip((p - a) @ (b - a) / ((b - a) @ (b - a)), 0.0, 1.0)
    return float(np.linalg.norm(p - (a + t * (b - a))))


def _face_no_raio(cam, cursor, eixo, valor):
    o, d = (np.array(x) for x in cam.raio(*cursor))
    return tuple(o + (valor - o[eixo]) / d[eixo] * d)


# ---------- casos ----------
def test_constantes_e_captura():
    cap = _cap()
    assert cap.RAIO_CAPTURA_PX == 10 and cap.TOL_INTERSECAO == pytest.approx(1e-4, rel=0, abs=1e-12)
    c = cap.Captura(tipo="vertice", ponto=(1.0, 2.0, 3.0), dist_px=2.5)
    assert (c.tipo, tuple(c.ponto), c.dist_px) == ("vertice", (1.0, 2.0, 3.0), 2.5)


def test_regua_camera_de_teste():
    cam = Camera((3.0, -5.0, 2.0), (0.5, 0.5, 0.5))
    for x, y in ((10.0, 20.0), (400.0, 300.0), (777.0, 555.0)):
        o, d = cam.raio(x, y)
        assert np.allclose(cam.p(np.array(o) + 7.3 * np.array(d)), (x, y), atol=1e-9)
    assert np.isnan(cam.p(cam.o - cam.fr)).all()


def test_vertice_no_canto_do_cubo():
    cam = Camera((3.5, -4.0, 2.6), (0.5, 0.5, 0.5))
    g = analisar(*_malha(_caixa(1.0, 1.0, 1.0)))
    canto = (1.0, 0.0, 1.0)
    outros = [v for v in g.vertices if not _perto(v, canto, 1e-9)]
    assert min(np.linalg.norm(cam.projetar(outros) - cam.p(canto), axis=1)) > 20, "regua: outro vertice perto na tela"
    cursor = cam.p(canto) + (2.1, -2.1)
    pilha = _pilha([g], cam, cursor)
    assert pilha and pilha[0].tipo == "vertice", f"1o da pilha deveria ser vertice: {_tipos(pilha)}"
    assert _perto(pilha[0].ponto, canto, 1e-12) and len(pilha[0].ponto) == 3
    assert pilha[0].dist_px == pytest.approx(math.hypot(2.1, 2.1), abs=1e-6)


def _cubo4():
    return Camera((2.0, -10.0, 2.0), (2.0, 0.0, 2.0)), analisar(*_malha(_caixa(4.0, 4.0, 4.0)))


def test_so_face_longe_de_tudo_e_vazio_sem_acerto():
    cam, g = _cubo4()
    alvo = (1.0, 0.0, 2.3)  # na face y = 0, longe de cantos, arestas, meios e centroides (na tela)
    cursor = cam.p(alvo)
    pts = [*g.vertices, *g.arestas.mean(axis=1), *(f.centroide for f in g.faces)]
    longe = min([float(np.linalg.norm(cam.p(q) - cursor)) for q in pts] +
                [_dist_seg_2d(cursor, *cam.projetar(s)) for s in g.arestas])
    assert longe >= 30, f"regua: cursor a {longe:.1f} px de alguma primitiva"
    face = _face_no_raio(cam, cursor, 1, 0.0)
    pilha = _pilha([g], cam, cursor, ponto_face=face)
    assert _tipos(pilha) == ["face"] and _perto(pilha[0].ponto, face, 1e-9), f"so face: {_tipos(pilha)}"
    assert _pilha([g], cam, cursor, ponto_face=None) == [], "sem acerto e sem primitiva perto: pilha vazia"


def test_centroide_de_face():
    """Decisao 13: centro de face plana vale com o cursor perto do centroide (prioridade acima de face)."""
    cam, g = _cubo4()
    cursor = cam.p((2.0, 0.0, 2.0)) + (4.0, -2.0)
    face = _face_no_raio(cam, cursor, 1, 0.0)
    pilha = _pilha([g], cam, cursor, ponto_face=face, vis=Vis([(2.0, 4.0, 2.0)]))  # centroide de tras escondido
    assert _tipos(pilha) == ["centro", "face"], _tipos(pilha)
    assert _perto(pilha[0].ponto, (2.0, 0.0, 2.0), 1e-9)


def _seg_obliquo():
    cam = Camera((3.0, -3.0, 2.5), (0.0, 2.0, 0.0), f=900.0)
    a, b = (0.0, 0.0, 0.0), (0.0, 4.0, 0.0)  # aresta que se afasta da camera (perspectiva forte)
    return cam, a, b, _geom(vertices=[a, b], arestas=[[a, b]])


def _tela(cam, a, b, t):
    pa, pb = cam.p(np.array(a) + t * (np.array(b) - np.array(a))), cam.p(np.array(a) + (t + 1e-3) * (np.array(b) - np.array(a)))
    u = (pb - pa) / np.linalg.norm(pb - pa)
    return pa, u, np.array((-u[1], u[0]))


def test_meio_antes_de_aresta():
    cam, a, b, g = _seg_obliquo()
    meio = (0.0, 2.0, 0.0)
    pm, u, n = _tela(cam, a, b, 0.5)
    cursor = pm + 6.0 * u + 2.0 * n  # mais perto da aresta (2 px) que do meio (6,3 px)
    pilha = _pilha([g], cam, cursor)
    assert _tipos(pilha) == ["meio", "aresta"], f"meio vem antes de aresta: {_tipos(pilha)}"
    assert _perto(pilha[0].ponto, meio, 1e-9)
    assert pilha[0].dist_px == pytest.approx(math.hypot(6.0, 2.0), abs=1e-6) and pilha[1].dist_px < pilha[0].dist_px


def test_aresta_ponto_mais_perto_do_raio():
    cam, a, b, g = _seg_obliquo()
    pt, u, n = _tela(cam, a, b, 0.3)
    cursor = pt + 5.0 * n  # fora da linha: o ponto pelo raio difere do ponto pela tela
    for q in (a, b, (0.0, 2.0, 0.0)):
        assert np.linalg.norm(cam.p(q) - cursor) > 12, "regua: cursor perto de ponta ou meio"
    o, d = cam.raio(*cursor)
    esperado = _mais_perto_seg_raio(a, b, o, d)
    pa, pb = cam.p(a), cam.p(b)
    t2 = (cursor - pa) @ (pb - pa) / ((pb - pa) @ (pb - pa))
    mut = np.array(a) + t2 * (np.array(b) - np.array(a))  # parametro tirado da tela
    assert np.linalg.norm(mut - esperado) > 1e-3, "regua: a vista nao separa raio de tela"
    pilha = _pilha([g], cam, cursor)
    assert _tipos(pilha) == ["aresta"] and _perto(pilha[0].ponto, esperado, 1e-9), (pilha, esperado)
    assert pilha[0].dist_px == pytest.approx(float(np.linalg.norm(cam.p(esperado) - cursor)), abs=1e-6)


def _cam_inter():
    return Camera((5.0, -6.0, 6.0), (2.0, 0.0, 3.0))


def test_intersecao():
    cam = _cam_inter()
    parede = _geom(arestas=[[(0.0, 0.0, 3.0), (5.0, 0.0, 3.0)]])
    x = (1.9, 0.0, 3.0)
    cursor = cam.p(x) + (1.0, 1.0)
    laje = _geom(arestas=[[(1.9, -2.0, 3.0), (1.9, 2.0, 3.0)]])
    pilha = _pilha([parede, laje], cam, cursor)
    assert pilha[0].tipo == "intersecao" and _perto(pilha[0].ponto, x, 1e-9), _tipos(pilha)

    reversa = _geom(arestas=[[(1.9, -2.0, 3.01), (1.9, 2.0, 3.01)]])  # 1 cm acima: nao se tocam
    pilha = _pilha([parede, reversa], cam, cursor)
    assert pilha and "intersecao" not in _tipos(pilha), f"reversas a 1 cm nao se cruzam: {_tipos(pilha)}"
    paralela = _geom(arestas=[[np.add(p, 0.05 * cam.fr) for p in ((0.0, 0.0, 3.0), (5.0, 0.0, 3.0))]])
    pilha = _pilha([parede, paralela], cam, cursor)
    assert pilha and "intersecao" not in _tipos(pilha), f"paralelas nao se cruzam: {_tipos(pilha)}"

    canto = (5.0, 0.0, 3.0)  # L: as duas acabam no mesmo ponto (nenhuma tem o ponto no interior)
    l2 = _geom(arestas=[[canto, (5.0, 3.0, 3.0)]])
    pilha = _pilha([parede, l2], cam, cam.p(canto) + (1.0, 1.0))
    assert pilha and "intersecao" not in _tipos(pilha), f"canto em L nao e intersecao: {_tipos(pilha)}"
    t = (2.0, 0.0, 3.0)  # T: ponta de uma no interior da outra
    t2 = _geom(arestas=[[t, (2.0, 3.0, 3.0)]])
    pilha = _pilha([parede, t2], cam, cam.p(t) + (1.0, 1.0))
    assert pilha[0].tipo == "intersecao" and _perto(pilha[0].ponto, t, 1e-9), _tipos(pilha)


def test_centro_do_cilindro():
    g = analisar(*_malha(_cilindro(0.3, 2.8, 24, x0=1.0, y0=2.0)))
    cam = Camera((3.0, -1.0, 5.5), (1.0, 2.0, 2.8))
    ang = 2 * math.pi * 5.5 / 24
    borda = np.array((1.0 + 0.3 * math.cos(ang), 2.0 + 0.3 * math.sin(ang), 2.8))
    cursor = cam.p(borda) + (1.5, 1.5)
    assert np.linalg.norm(cam.p((1.0, 2.0, 2.8)) - cursor) > 20, "regua: cursor perto do proprio centro"
    pilha = _pilha([g], cam, cursor)
    assert any(c.tipo == "centro" and _perto(c.ponto, (1.0, 2.0, 2.8), 1e-6) for c in pilha), _tipos(pilha)
    t = _tipos(pilha)
    assert "meio" in t and "aresta" in t and t.index("meio") < t.index("centro") < t.index("aresta"), t


def _canto():
    cam = Camera((1.2, -6.0, 1.4), (0.5, 0.0, 0.5))
    v = (0.0, 0.0, 0.0)
    g = _geom(vertices=[v, (3.0, 0.0, 0.0), (0.0, 0.0, 3.0)],
              arestas=[[v, (3.0, 0.0, 0.0)], [v, (0.0, 0.0, 3.0)]], faces=[(1.5, 0.0, 1.5)])
    cursor = cam.p(v) + (4.0, -3.0)  # dentro do angulo (direita e para cima)
    return cam, g, v, cursor, _face_no_raio(cam, cursor, 1, 0.0)


def test_pilha_no_canto_e_tab():
    cap = _cap()
    cam, g, v, cursor, face = _canto()
    pilha = _pilha([g], cam, cursor, ponto_face=face)
    assert _tipos(pilha) == ["vertice", "aresta", "aresta", "face"], _tipos(pilha)
    assert pilha[1].dist_px <= pilha[2].dist_px, "mesma prioridade: mais perto primeiro"
    assert _perto(pilha[0].ponto, v, 1e-12)

    seq, i = [], 0
    for _ in range(5):
        i = cap.proximo_indice(i, pilha, pilha)
        seq.append(i)
    assert seq == [1, 2, 3, 0, 1], f"Tab percorre e volta ao inicio: {seq}"
    mexida = [dataclasses.replace(c, dist_px=c.dist_px + 0.7) for c in pilha]  # mesmos pontos, cursor mexeu
    assert cap.proximo_indice(2, pilha, mexida) == 3, "mesma lista de pontos: Tab avanca"
    outra = _pilha([g], cam, cam.p((3.0, 0.0, 0.0)) + (-3.0, -3.0), ponto_face=face)
    assert outra and cap.proximo_indice(2, pilha, outra) == 0, "pilha nova zera o indice"
    assert cap.proximo_indice(2, pilha, []) == 0


def test_visivel_falso_tira_o_candidato():
    cam, g, v, cursor, face = _canto()
    todos = _pilha([g], cam, cursor, ponto_face=face)
    vis = Vis([v])
    pilha = _pilha([g], cam, cursor, ponto_face=face, vis=vis)
    assert any(_perto(p, v, 1e-12) for ch in vis.chamadas for p in ch), "o vertice nao passou pelo visiveis"
    esperado = [(c.tipo, tuple(c.ponto)) for c in todos if not _perto(c.ponto, v, 1e-6)]
    assert [(c.tipo, tuple(c.ponto)) for c in pilha] == esperado and pilha[0].tipo == "aresta", _tipos(pilha)


def test_vertice_comum_aparece_uma_vez():
    cam = Camera((3.0, -5.0, 2.0), (0.5, 0.5, 0.5))
    p = (1.0, 0.0, 1.0)
    g1, g2 = _geom(vertices=[p, (0.0, 0.0, 0.0)]), _geom(vertices=[p, (2.0, 0.0, 0.0)])
    pilha = _pilha([g1, g2], cam, cam.p(p) + (1.0, 0.0))
    assert [c.tipo for c in pilha if _perto(c.ponto, p, 1e-4)] == ["vertice"], _tipos(pilha)


def test_limite_do_raio():
    cam = Camera((0.0, -5.0, 0.0), (0.0, 0.0, 0.0))  # ~5 mm por pixel: 10 px = 5 cm
    g = _geom(vertices=[(0.0, 0.0, 0.0)])
    c = cam.p((0.0, 0.0, 0.0))
    dentro = _pilha([g], cam, c + (9.9, 0.0))
    assert _tipos(dentro) == ["vertice"] and dentro[0].dist_px == pytest.approx(9.9, abs=1e-6)
    assert _pilha([g], cam, c + (10.1, 0.0)) == [], "a 10,1 px nao entra"
    assert _tipos(_pilha([g], cam, c + (15.0, 0.0), raio_px=20)) == ["vertice"], "raio_px deve valer"


def test_so_16_ao_visiveis():
    cam = Camera((0.0, -5.0, 0.0), (0.0, 0.0, 0.0))
    pts = [(0.002 * k - 0.04, 0.0, 0.0) for k in range(40)]  # 40 vertices em 16 px, 2 mm entre eles
    vis = Vis()
    pilha = _pilha([_geom(vertices=pts)], cam, cam.p((0.0, 0.0, 0.0)), vis=vis)
    assert sum(len(ch) for ch in vis.chamadas) <= 16, "so os 16 primeiros vao ao visiveis"
    assert 1 <= len(pilha) <= 16 and _perto(pilha[0].ponto, (0.0, 0.0, 0.0), 1e-12)


def _direcoes(cam, p0):
    base = cam.p(p0)
    ds = [cam.p(np.add(p0, 0.5 * np.eye(3)[k])) - base for k in range(3)]
    return base, [d / np.linalg.norm(d) for d in ds]


def _girar2(v, graus):
    a = math.radians(graus)
    return np.array((v[0] * math.cos(a) - v[1] * math.sin(a), v[0] * math.sin(a) + v[1] * math.cos(a)))


@pytest.mark.parametrize("pos", [(6.0, -8.0, 5.0), (8.0, 1.5, 4.0)], ids=["obliqua", "direita_e_y"])
def test_escolher_eixo(pos):
    cap = _cap()
    cam = Camera(pos, (0.0, 0.0, 0.0))
    p0 = (0.0, 0.0, 0.0)
    base, ds = _direcoes(cam, p0)
    eixos = (0, 1, 2) if pos[0] < 7 else (1, 2)  # na 2a camera X vem quase na direcao de Z na tela
    for i in eixos:
        for j in eixos:
            assert i == j or abs(ds[i] @ ds[j]) < math.cos(math.radians(25)), "regua: eixos alinhados demais na tela"
    for k in eixos:
        for sinal, giro in ((1, 5.0), (-1, -5.0)):
            cursor = tuple(base + 80.0 * _girar2(sinal * ds[k], giro))
            assert cap.escolher_eixo(p0, cursor, cam.projetar) == k, f"cursor ao longo do eixo {k} na tela"
    if pos[0] > 7:  # camera olhando para -x: Y vai para a direita na tela, Z para cima
        assert cap.escolher_eixo(p0, tuple(base + (90.0, 3.0)), cam.projetar) == 1
        assert cap.escolher_eixo(p0, tuple(base + (2.0, -90.0)), cam.projetar) == 2


def test_ponto_travado():
    cap = _cap()
    p0 = (1.0, 2.0, 3.0)
    c = cap.Captura(tipo="vertice", ponto=(4.5, 7.0, -1.0), dist_px=1.0)
    for eixo, esperado in ((0, (4.5, 2.0, 3.0)), (2, (1.0, 2.0, -1.0))):
        assert _perto(cap.ponto_travado(p0, eixo, c, ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0))), esperado, 1e-12)

    cam = Camera((6.0, -8.0, 5.0), (1.0, 2.0, 3.0))
    o, d = cam.raio(*(cam.p(p0) + (60.0, 25.0)))
    e, w0 = np.array((1.0, 0.0, 0.0)), np.subtract(p0, o)
    b = e @ d
    s = np.add(p0, (b * (np.asarray(d) @ w0) - e @ w0) / (1.0 - b * b) * e)  # reta do eixo X mais perto do raio
    r = cap.ponto_travado(p0, 0, None, (o, d))
    assert r is not None and len(r) == 3 and _perto(r, s, 1e-6) and (r[1], r[2]) == (2.0, 3.0), (r, s)
    quase = tuple(np.array((1.0, 0.15, 0.0)) / np.linalg.norm((1.0, 0.15, 0.0)))  # |cos| = 0,989
    assert cap.ponto_travado(p0, 0, None, ((0.0, -5.0, 0.0), quase)) is None, "raio quase paralelo ao eixo: None"
    ok = tuple(np.array((1.0, 0.35, 0.1)) / np.linalg.norm((1.0, 0.35, 0.1)))  # |cos| = 0,94
    assert cap.ponto_travado(p0, 0, None, ((0.0, -5.0, 0.0), ok)) is not None


# ---------- reforco OR3: custo com arestas atras da camera, T obliquo, paralelas sobrepostas ----------
def test_custo_arestas_atras_da_camera():
    """2000 arestas com os dois extremos atras da camera (projecao NaN): lista vazia e rapido (o laco O(n^2) leva
    segundos; o correto descarta as arestas sem projecao antes de formar pares). Limite 0,5 s = ~10x a folga."""
    import time

    cam = Camera((5.0, -6.0, 6.0), (2.0, 0.0, 3.0))
    rng = np.random.default_rng(7)
    atras = cam.o - 3.0 * cam.fr + rng.uniform(-1, 1, (2000, 2, 3))
    assert np.all(np.isnan(cam.projetar(atras.reshape(-1, 3))))
    t0 = time.perf_counter()
    pilha = _pilha([_geom(arestas=atras)], cam, (400.0, 300.0))
    gasto = time.perf_counter() - t0
    assert pilha == []
    assert gasto < 0.5, f"{gasto:.2f} s para 2000 arestas atras da camera"


def _par_obliquo():
    a = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)]
    b = [(0.6, 5e-5, 0.0), (-0.4, 1.5e-4, 0.0)]  # quase paralela a `a`; reta de `b` cruza `a` fora dos dois segmentos
    return a, b


def test_intersecao_em_t_obliquo():
    """T obliquo: o ponto de `b` mais perto de `a` e a ponta (0,6; 5e-5; 0), distancia 5e-5 <= TOL, interior de `a`
    (t = 0,6). Da intersecao em (0,6; 2,5e-5; 0), em qualquer ordem. A 2e-4 (> TOL) ou 1 cm: nada."""
    cam, esperado = _cam_inter(), (0.6, 2.5e-5, 0.0)
    cursor = cam.p(esperado) + (1.0, 1.0)
    a, b = _par_obliquo()
    for geoms in ([_geom(arestas=[a]), _geom(arestas=[b])], [_geom(arestas=[b]), _geom(arestas=[a])],
                  [_geom(arestas=[a, b[::-1]])], [_geom(arestas=[a[::-1], b])]):
        pilha = _pilha(geoms, cam, cursor)
        assert pilha and pilha[0].tipo == "intersecao" and _perto(pilha[0].ponto, esperado, 1e-9), _tipos(pilha)
    for y0, y1 in ((2e-4, 3e-4), (1e-2, 1.1e-2)):
        longe = [(0.6, y0, 0.0), (-0.4, y1, 0.0)]
        pilha = _pilha([_geom(arestas=[a]), _geom(arestas=[longe])], cam, cursor)
        assert pilha and "intersecao" not in _tipos(pilha), (y0, _tipos(pilha))
    reversa = [(0.5, -1.0, 0.01), (0.5, 1.0, 0.01)]  # reversas a 1 cm
    pilha = _pilha([_geom(arestas=[a]), _geom(arestas=[reversa])], cam, cam.p((0.5, 0.0, 0.0)) + (1.0, 1.0))
    assert pilha and "intersecao" not in _tipos(pilha), _tipos(pilha)


def test_paralelas_sobrepostas_sem_intersecao():
    """Segmentos paralelos que se sobrepõem (mesma reta ou lado a lado) nao se cruzam: nenhuma intersecao."""
    cam = _cam_inter()
    a = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)]
    cursor = cam.p((0.75, 0.0, 0.0)) + (1.0, 1.0)
    for outra in ([(0.5, 0.0, 0.0), (1.5, 0.0, 0.0)], [(1.5, 0.0, 0.0), (0.5, 0.0, 0.0)],
                  [(0.5, 0.0, 1e-5), (1.5, 0.0, 1e-5)]):
        pilha = _pilha([_geom(arestas=[a]), _geom(arestas=[outra])], cam, cursor)
        assert pilha and "intersecao" not in _tipos(pilha), (outra, _tipos(pilha))


# ---------- custo com resultado correto (mediana de 5 chamadas) ----------
def _no_plano(cam, prof, x, y):
    """Ponto na profundidade `prof` da camera, com deslocamentos x (direita) e y (cima)."""
    return cam.o + prof * cam.fr + x * cam.dir + y * cam.cima


def _mediana_de_5(geoms, cam, cursor):
    import time

    tempos, pilha = [], None
    for _ in range(5):
        t0 = time.perf_counter()
        pilha = _pilha(geoms, cam, cursor)
        tempos.append(time.perf_counter() - t0)
    return sorted(tempos)[2], pilha


def test_custo_500_arestas_cruzando_a_camera():
    """498 paralelas com uma ponta ATRAS da camera (NaN) e um X de duas arestas a 4 m: a unica intersecao e o X."""
    cam = Camera((5.0, -6.0, 6.0), (2.0, 0.0, 3.0))
    deriva = 0.3 * cam.dir
    fundo = [(i * 0.05 - 0.55, j * 0.05 - 0.55) for i in range(22) for j in range(23)][:498]
    arestas = [(_no_plano(cam, -2.0, gx, gy), _no_plano(cam, 8.0, gx, gy) + deriva) for gx, gy in fundo]
    p = _no_plano(cam, 4.0, 0.0123, 0.0237)
    arestas += [(p - 0.5 * cam.dir, p + 0.5 * cam.dir), (p - 0.5 * cam.cima, p + 0.5 * cam.cima)]
    arestas = np.array(arestas, float)
    assert len(arestas) == 500 and np.isnan(cam.projetar(arestas[:498, 0])).all()
    cursor = tuple(cam.p(p))
    gasto, pilha = _mediana_de_5([_geom(arestas=arestas)], cam, cursor)
    inter = [c for c in pilha if c.tipo == "intersecao"]
    assert len(inter) == 1 and _perto(inter[0].ponto, p, 1e-6) and pilha[0] is inter[0]
    assert gasto < 0.1, f"{gasto * 1000:.0f} ms (mediana) para 500 arestas cruzando o plano da camera"


def test_custo_500_arestas_concorrentes():
    """500 arestas atravessando o MESMO ponto C sob o cursor: a pilha comeca na intersecao em C (uma so, apos juntar)."""
    cam = Camera((5.0, -6.0, 6.0), (2.0, 0.0, 3.0))
    c = _no_plano(cam, 5.0, 0.0, 0.0)
    rng = np.random.default_rng(11)
    dirs = rng.normal(size=(500, 3))
    dirs /= np.linalg.norm(dirs, axis=1)[:, None]
    arestas = np.stack([c - 0.9 * dirs, c + 0.9 * dirs], 1)
    gasto, pilha = _mediana_de_5([_geom(arestas=arestas)], cam, tuple(cam.p(c)))
    assert pilha and pilha[0].tipo == "intersecao" and _perto(pilha[0].ponto, c, 1e-6)
    assert sum(x.tipo == "intersecao" for x in pilha) == 1
    assert gasto < 0.1, f"{gasto * 1000:.0f} ms (mediana) para 500 arestas concorrentes"


def test_custo_2000_arestas_em_grade():
    """Grade de 1000 horizontais e 1000 verticais (passo 2 mm, a 5 m): ~100 perto do cursor, cursor num cruzamento."""
    cam = Camera((5.0, -6.0, 6.0), (2.0, 0.0, 3.0))
    ks = (np.arange(1000) - 500) * 0.002 + 0.0007  # cruzamentos em (x, y) = (ks[i], ks[j]); nenhum exatamente em 0
    h = np.array([(_no_plano(cam, 5.0, -1.0, y), _no_plano(cam, 5.0, 1.0, y)) for y in ks])
    v = np.array([(_no_plano(cam, 5.0, x, -1.0), _no_plano(cam, 5.0, x, 1.0)) for x in ks])
    arestas = np.concatenate([h, v])
    assert len(arestas) == 2000
    alvo = _no_plano(cam, 5.0, ks[500], ks[500])
    gasto, pilha = _mediana_de_5([_geom(arestas=arestas)], cam, tuple(cam.p(alvo)))
    assert pilha and pilha[0].tipo == "intersecao" and _perto(pilha[0].ponto, alvo, 1e-6) and pilha[0].dist_px < 1e-6
    assert len(pilha) <= 16
    assert gasto < 0.1, f"{gasto * 1000:.0f} ms (mediana) para 2000 arestas em grade"
