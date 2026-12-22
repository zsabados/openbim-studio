# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo do cartao F2-V2D de consertos, parte b: snap nao recopia as pecas a cada movimento e nao serve cache velho.
(a) resultado identico ao atual (candidatos, ordem de desempate, distancia) em camada sintetica pequena;
(b) 3000 pecas sinteticas (30 arestas cada), camada sem mudanca: mediana de 7 resolucoes < 25 ms e a segunda
    chamada nao chama camada.peca (0 chamadas); (c) adicionar/remover/transladar peca invalida o cache."""
import statistics
import time

import numpy as np
import pytest
from openbim_app.planta2d import leve, snaps2d
from openbim_app.planta2d.ferramentas import PecasDaCamada
from openbim_app.viewport import captura as _cap
from openbim_app.viewport.captura import RAIO_CAPTURA_PX
from openbim_app.viewport.captura_geometria import GeometriaCaptura

NIVEL = "niv"
MPP = 0.02
_ORDEM = {"final": 0, "intersecao": 1, "meio": 2, "perpendicular": 3}
_TIPO = {"vertice": "final", "meio": "meio", "intersecao": "intersecao"}
_TOL_COINCIDE = 1e-4


def _camada():
    return leve.CamadaLeve(NIVEL, 0.0, (-1e9, 1e9))


def _ret(x0, y0, x1, y1):
    return np.array([(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)], float)


def _anel(cx, cy, r=0.5, n=30):
    th = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    x, y = cx + r * np.cos(th), cy + r * np.sin(th)
    return np.stack([x, y, np.roll(x, -1), np.roll(y, -1)], axis=1)


def _malha(x0, y0, x1, y1):
    v = np.array([(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)], float)
    t = np.array([[0, 1, 2], [0, 2, 3]])
    return leve.Malha(v, t, NIVEL, (*v.min(axis=0), *v.max(axis=0)))


# --- referencia congelada: algoritmo atual de snaps2d sobre uma copia das pecas ---
def _segmentos_ref(pecas, ocultos):
    partes = []
    for guid, p in pecas.items():
        if guid in ocultos:
            continue
        for anel in p.aneis:
            a = np.asarray(anel, float).reshape(-1, 2)
            if len(a) > 1 and np.allclose(a[0], a[-1]):
                a = a[:-1]
            if len(a) >= 2:
                partes.append(np.hstack([a, np.roll(a, -1, axis=0)]))
        if len(p.arestas):
            partes.append(np.asarray(p.arestas, float).reshape(-1, 4))
        if p.eixo is not None:
            partes.append(np.asarray(p.eixo, float).reshape(1, 4))
    return np.vstack(partes) if partes else np.empty((0, 4))


def _perpendiculares_ref(seg, cursor, inicio, raio_m):
    a, b = seg[:, :2], seg[:, 2:]
    ab = b - a
    l2 = np.sum(ab * ab, axis=1)
    ok = l2 > 1e-12
    t_inicio = np.where(ok, np.sum((np.asarray(inicio) - a) * ab, axis=1) / np.where(ok, l2, 1), -1)
    t_cursor = np.clip(np.where(ok, np.sum((cursor - a) * ab, axis=1) / np.where(ok, l2, 1), 0), 0, 1)
    perto = np.linalg.norm(cursor - (a + t_cursor[:, None] * ab), axis=1) <= raio_m
    sel = ok & perto & (t_inicio > 1e-9) & (t_inicio < 1 - 1e-9)
    pes = a[sel] + t_inicio[sel, None] * ab[sel]
    return [(float(x), float(y)) for x, y in pes if np.hypot(x - cursor[0], y - cursor[1]) <= raio_m]  # PO, 22/12/2026


def _candidatos_ref(pecas, cursor, mpp, inicio=None, ocultos=()):
    seg = _segmentos_ref(pecas, ocultos)
    if not len(seg):
        return []
    cur = np.asarray(cursor, float)
    a3 = np.zeros((len(seg), 2, 3))
    a3[:, 0, :2], a3[:, 1, :2] = seg[:, :2], seg[:, 2:]
    geo = GeometriaCaptura(a3.reshape(-1, 3), a3, (), ())
    res = _cap.candidatos([geo], tuple(cur / mpp), ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), None,
                         lambda p: np.asarray(p)[:, :2] / mpp, lambda p: np.ones(len(p), bool))
    out = [(_TIPO[c.tipo], (float(c.ponto[0]), float(c.ponto[1])), float(c.dist_px))
           for c in res if c.tipo in _TIPO]
    if inicio is not None:
        for p in _perpendiculares_ref(seg, cur, inicio, RAIO_CAPTURA_PX * float(mpp)):
            if all(np.hypot(p[0] - s[1][0], p[1] - s[1][1]) >= _TOL_COINCIDE for s in out):
                out.append(("perpendicular", p, float(np.hypot(*(cur - p))) / float(mpp)))
    out.sort(key=lambda s: (_ORDEM[s[0]], s[2]))
    return out


def _camada_pequena():
    c = _camada()
    c.trocar_provisoria("A", _ret(0.0, 0.0, 4.0, 4.0))
    c.trocar_provisoria("B", _ret(2.0, -1.0, 6.0, 3.0))
    c.adicionar({"C": _malha(8.0, 0.0, 10.0, 2.0)})
    c.trocar_provisoria("D", _ret(0.0, 6.0, 2.0, 8.0))
    c.eixos("D", [(0.0, 7.0), (4.0, 7.0)])
    c.trocar_provisoria("E", _ret(-4.0, 0.0, -2.0, 2.0))
    return c


def _tuplas(snaps):
    return [(s.tipo, (float(s.ponto[0]), float(s.ponto[1])), float(s.dist_px)) for s in snaps]


# F2-S08 D1 somou centro e paralelo; a referencia compara os 4 tipos que ela calcula
_TIPOS_REF = ("final", "intersecao", "meio", "perpendicular")


def test_01_resultado_identico_ao_atual_em_camada_sintetica():
    c = _camada_pequena()
    pecas = {g: c.peca(g) for g in c.guids()}
    casos = [((0.02, 0.03), None, ()), ((2.0, 4.01), (2.0, 1.0), ()), ((4.01, 3.01), None, ()),
             ((8.02, 0.02), None, ()), ((2.01, 7.01), None, ()), ((-1.99, 0.02), None, ()),
             ((3.96, 1.3), (5.0, 1.3), ()), ((3.99, 0.6), (5.0, 1.4), ()), ((-1.99, 0.02), None, ("E",))]
    tipos = set()
    for cursor, inicio, ocultos in casos:
        esperado = _candidatos_ref(pecas, cursor, MPP, inicio, ocultos)
        obtido = _tuplas(snaps2d.candidatos(PecasDaCamada(c), cursor, MPP, inicio, ocultos, ativos=_TIPOS_REF))
        assert len(obtido) == len(esperado), (cursor, obtido, esperado)
        for a, b in zip(obtido, esperado):
            assert a[0] == b[0], (cursor, obtido, esperado)
            assert np.allclose(a[1], b[1], atol=1e-9, rtol=0), (cursor, obtido, esperado)
            assert a[2] == pytest.approx(b[2], abs=1e-9), (cursor, obtido, esperado)
        tipos.update(x[0] for x in esperado)
        r = snaps2d.SnapsPlanta(PecasDaCamada(c), ocultos, ativos=_TIPOS_REF).resolver(cursor, MPP, inicio=inicio)
        if esperado:
            assert r.snap is not None and r.snap.tipo == esperado[0][0], (cursor, r, esperado[0])
            assert np.allclose(r.snap.ponto, esperado[0][1], atol=1e-9, rtol=0)
            assert r.ponto == pytest.approx(esperado[0][1], abs=1e-9)
        else:
            assert r.snap is None and r.ponto == pytest.approx(cursor, abs=1e-9)
    assert {"final", "intersecao", "meio", "perpendicular"} <= tipos, tipos


def _camada_grande():
    c = _camada()
    for i in range(3000):
        x, y = (i % 60) * 2.0, (i // 60) * 2.0
        c.trocar_provisoria(f"P{i:020d}", _anel(x, y))
    return c


def _cursor(i):
    col, row = (i * 37) % 60, ((i * 37) // 60) % 50
    return col * 2.0 + 0.52, row * 2.0 + 0.03


def test_02_sem_recopia_e_mediana_de_resolver_menor_que_25_ms(monkeypatch):
    c = _camada_grande()
    orig = c.peca
    chamadas = []

    def espiao(guid):
        chamadas.append(guid)
        return orig(guid)

    monkeypatch.setattr(c, "peca", espiao)
    snaps = snaps2d.SnapsPlanta(PecasDaCamada(c))
    x, y = _cursor(0)
    primeiro = snaps.resolver((x, y), MPP, inicio=(x - 1.0, y - 0.3))
    assert primeiro.snap is not None, "a camada grande precisa produzir snap no cursor medido"
    chamadas.clear()
    x, y = _cursor(1)
    segundo = snaps.resolver((x, y), MPP, inicio=(x - 1.0, y - 0.3))
    assert segundo.snap is not None
    segunda = len(chamadas)
    chamadas.clear()
    tempos = []
    for k in range(7):
        x, y = _cursor(k + 2)
        t0 = time.perf_counter()
        r = snaps.resolver((x, y), MPP, inicio=(x - 1.0, y - 0.3))
        tempos.append(time.perf_counter() - t0)
        assert r.snap is not None, f"resolver sem snap no cursor {k} da camada grande"
    mediana = statistics.median(tempos) * 1000.0
    assert segunda == 0, f"segunda chamada copiou {segunda} pecas sem a camada mudar"
    assert mediana < 25.0, f"mediana de resolver = {mediana:.2f} ms"


def test_03_mudanca_da_camada_invalida_o_snap():
    c = _camada()
    c.adicionar({"g0": _malha(0.0, 0.0, 4.0, 4.0)})
    snaps = snaps2d.SnapsPlanta(PecasDaCamada(c))

    def resolver(x, y):
        return snaps.resolver((x, y), MPP)

    s0 = resolver(0.02, 0.02).snap
    assert s0 is not None and s0.tipo == "final" and np.allclose(s0.ponto, (0.0, 0.0), atol=1e-9)
    c.transladar(["g0"], (10.0, 0.0))
    vazio = resolver(0.02, 0.02)
    assert vazio.snap is None and np.allclose(vazio.ponto, (0.02, 0.02), atol=1e-12), "cache velho na posicao antiga"
    s1 = resolver(10.02, 0.02).snap
    assert s1 is not None and np.allclose(s1.ponto, (10.0, 0.0), atol=1e-9), "snap nao ve a peca transladada"
    c.adicionar({"g1": _malha(0.0, 0.0, 2.0, 2.0)})
    s2 = resolver(0.02, 0.02).snap
    assert s2 is not None and s2.tipo == "final" and np.allclose(s2.ponto, (0.0, 0.0), atol=1e-9), "snap nao ve peca nova"
    c.remover(["g1"])
    assert resolver(0.02, 0.02).snap is None, "snap ainda ve peca removida"
    s3 = resolver(10.02, 0.02).snap
    assert s3 is not None and np.allclose(s3.ponto, (10.0, 0.0), atol=1e-9)
