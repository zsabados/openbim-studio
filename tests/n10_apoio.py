# SPDX-License-Identifier: AGPL-3.0-or-later
"""Apoio do oraculo F1-S02-N10: cenas sinteticas e verdade pela imagem desenhada.

Faz parte do oraculo (test_f1_s02_n10_oraculo.py): nao editar na implementacao.
"""
from __future__ import annotations

import numpy as np

from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha

LARG, ALT = 400, 300
FUNDO = np.array((30, 30, 40))  # cor de limpeza de cubo_rhi._render_lotes
TOL = 2  # tolerancia do cartao: fundo a ate 2 px de uma peca pode seleciona-la; a 3 px ou mais, None
VERM, VERDE, AZUL, AMAR = (220, 50, 50, 255), (50, 200, 70, 255), (60, 100, 235, 255), (225, 205, 40, 255)
MAG, CIANO, LAR = (205, 60, 215, 255), (40, 205, 215, 255), (235, 130, 20, 255)
ROXO, CINZA = (130, 70, 220, 255), (170, 170, 170, 255)
VIDRO = (40, 205, 215, 60)
GEO = (500000.0, 7500000.0, 800.0)


def G(nome: str) -> str:
    return f"{nome:-<22}"[:22]


# ---------- geometria: paralelepipedos (origem o, arestas E em linhas) ----------
_FACES = (((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (0, 1, 0), (1, 0, 0)),
          ((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
          ((0, 1, 0), (0, 0, 1), (1, 0, 0)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)))
_U = np.array([0.5 + 0.5 * (np.array(n) + su * np.array(u) + sw * np.array(w)) for n, u, w in _FACES
               for su, sw in ((-1, -1), (1, -1), (1, 1), (-1, 1))], float)  # (24, 3) em [0, 1]
_N = np.repeat(np.array([f[0] for f in _FACES], float), 4, axis=0)
_I = np.array([b + k for b in range(0, 24, 4) for k in (0, 1, 2, 0, 2, 3)])


def cx(mn, mx):
    mn = np.array(mn, float)
    return mn, np.diag(np.array(mx, float) - mn)


def barra(p0, p1, s, eixo=(0, 0, 1)):
    """Barra de secao s x s ao longo de p0 -> p1 (viga ou ripa em diagonal)."""
    p0, u = np.array(p0, float), np.array(p1, float) - np.array(p0, float)
    a = np.cross(u, eixo)
    a = a / np.linalg.norm(a) * s
    b = np.cross(a, u)
    b = b / np.linalg.norm(b) * s
    return p0 - a / 2 - b / 2, np.array([u, a, b])


def pernas(x0, y0, x1, y1, h, e):
    return [cx((x, y, 0), (x + e, y + e, h)) for x in (x0, x1 - e) for y in (y0, y1 - e)]


def lote(pecas, indice=0, desl=(0.0, 0.0, 0.0)) -> LoteMalha:
    """pecas: [(id_step, guid, rgba, [paralelepipedos])], uma linha de objeto por peca, na ordem dada."""
    o, E, cor, quem = [], [], [], []
    for j, (_, _, c, cs) in enumerate(pecas):
        for a, b in cs:
            o.append(a), E.append(b), cor.append(c), quem.append(j)
    o, E, quem, n = np.array(o), np.array(E), np.array(quem), len(o)
    pos = o[:, None, :] + _U @ E
    nor = _N @ E
    v = np.zeros(24 * n, DTYPE_VERTICE)
    v["pos"], v["cor"] = pos.reshape(-1, 3), np.repeat(np.array(cor, np.uint8), 24, axis=0)
    v["normal"] = (nor / np.linalg.norm(nor, axis=2, keepdims=True)).reshape(-1, 3)
    ini = np.flatnonzero(np.r_[True, quem[1:] != quem[:-1]])
    cont = np.diff(np.r_[ini, n])
    ob = np.zeros(len(pecas), DTYPE_OBJETO)
    ob["id_step"], ob["guid"] = [p[0] for p in pecas], [p[1].encode("ascii") for p in pecas]
    ob["primeiro_indice"], ob["n_indices"] = 36 * ini, 36 * cont
    ob["primeiro_vertice"], ob["n_vertices"] = 24 * ini, 24 * cont
    ob["caixa_min"], ob["caixa_max"] = np.minimum.reduceat(pos.min(1), ini), np.maximum.reduceat(pos.max(1), ini)
    idx = (_I[None, :] + 24 * np.arange(n)[:, None]).ravel().astype(np.uint32)
    return LoteMalha(indice, v, idx, ob, np.array(desl, float), len(pecas), len(pecas))


# ---------- cenas: (lotes, cameras (alvo, distancia, azimute, elevacao), peca foco) ----------
def sala(desl=(0.0, 0.0, 0.0)):
    """Banco no meio de sala com muretas (uma em L) e viga diagonal por cima."""
    return [lote([(10, G("PISO"), CINZA, [cx((-0.2, -0.2, -0.15), (4.6, 4.6, 0))]),
                  (11, G("MURETA_L"), CIANO, [cx((-0.2, -0.2, 0), (0, 4.6, 0.9)), cx((0, -0.2, 0), (4.6, 0, 0.9))]),
                  (12, G("MURETA_E"), AZUL, [cx((4.4, 0, 0), (4.6, 4.4, 0.9))]),
                  (13, G("MURETA_N"), VERDE, [cx((0, 4.4, 0), (4.4, 4.6, 0.9))]),
                  (14, G("VIGA_DIAG"), LAR, [barra((-0.17, 3.37, 2.29), (3.37, -0.17, 2.29), 0.18)]),
                  (15, G("BANCO"), VERM, [cx((1.8, 1.8, 0), (2.2, 2.2, 0.45))])], 0, desl)]


FORA = [((2.0, 2.0, 0.3), 9.0, float(az), 60.0) for az in range(0, 360, 15)]  # 24 angulos
DENTRO = [((2.0, 2.0, 0.25), 1.4, float(az), 35.0) for az in range(0, 360, 60)]


def parede_l():
    """Parede em L alta: a caixa cruza o raio ate o banco sem conte-lo (o banco sai da caixa)."""
    return [lote([(20, G("PAREDE_L"), CIANO, [cx((0, 0, 0), (2.2, 0.15, 2.6)), cx((0, 0, 0), (0.15, 3, 2.6))]),
                  (21, G("BANCO"), VERM, [cx((2.0, 1.0, 0), (2.4, 1.4, 0.45))]),
                  (22, G("PISO"), CINZA, [cx((-1, -1, -0.15), (4, 4, 0))])])]


def oclusao():
    """Objeto dentro de armario (a frente tapa) e banco visto pelo vao de um portal."""
    arm = [cx((0, 0, 0), (1, 0.03, 1)), cx((0, 0.6, 0), (1, 0.63, 1)), cx((0, 0, 0), (0.03, 0.63, 1)),
           cx((0.97, 0, 0), (1, 0.63, 1)), cx((0, 0, 0), (1, 0.63, 0.03))]
    portal = [cx((2, 0, 0), (2.15, 0.15, 2.1)), cx((2.95, 0, 0), (3.1, 0.15, 2.1)),
              cx((2, 0, 2.1), (3.1, 0.15, 2.35))]
    return [lote([(30, G("ARMARIO"), AZUL, arm),
                  (31, G("OBJETO"), AMAR, [cx((0.35, 0.2, 0.03), (0.65, 0.45, 0.35))]),
                  (32, G("PORTAL"), MAG, portal),
                  (33, G("BANCO"), VERM, [cx((2.35, 1.0, 0), (2.75, 1.4, 0.45))]),
                  (34, G("PAREDE"), CINZA, [cx((-1, 3, 0), (5, 3.2, 3))])])]


def _cadeira(x0):
    return [cx((x0, 0, 0.42), (x0 + 0.45, 0.45, 0.47)), cx((x0, 0.41, 0.47), (x0 + 0.45, 0.45, 0.9)),
            *pernas(x0, 0, x0 + 0.45, 0.45, 0.42, 0.04)]


def vao():
    """Duas cadeiras com vao de 0,10 m na frente de parede; mesa com fundo vazio entre as pernas."""
    mesa = [cx((1.5, 0, 0.72), (2.7, 0.8, 0.76)), *pernas(1.5, 0, 2.7, 0.8, 0.72, 0.05)]
    return [lote([(40, G("CADEIRA1"), VERDE, _cadeira(0.0)), (41, G("CADEIRA2"), LAR, _cadeira(0.55)),
                  (42, G("MESA"), ROXO, mesa), (43, G("PAREDE"), CINZA, [cx((-0.5, 1.5, 0), (1.3, 1.6, 1.5))])])]


def ripa_mesa():
    """Ripa de 0,05 m (>= 3 px) na frente da mesa: so vence onde esta."""
    mesa = [cx((0, 0, 0.72), (1.2, 0.8, 0.76)), *pernas(0, 0, 1.2, 0.8, 0.72, 0.05)]
    return [lote([(50, G("MESA"), ROXO, mesa),
                  (51, G("RIPA"), CIANO, [barra((-0.3, -0.5, 0.0), (1.5, -0.5, 1.3), 0.05, (0, 1, 0))])])]


def dividida():
    """P em 2 lotes (linha 1 do lote 0, linha 0 do lote 1); C atras do vao; Q e R diferem acima do bit 24."""
    return [lote([(5, G("Q"), VERM, [cx((-3, 0, 0), (-2.5, 0.5, 0.5))]),
                  (7, G("P"), VERDE, [cx((0, 0, 0), (1, 0.4, 0.8))])], 0),
            lote([(7, G("P"), VERDE, [cx((2, 0, 0), (3, 0.4, 0.8))]),
                  (5 + 2 ** 24, G("R"), AZUL, [cx((5, 0, 0), (5.5, 0.5, 0.5))]),
                  (9, G("C"), AMAR, [cx((1.2, 2, -0.5), (1.8, 2.3, 1.5))])], 1)]


def vidro():
    """Vidro de canto (L) na frente do banco: a caixa do vidro contem o banco."""
    return [lote([(60, G("VIDRO"), VIDRO, [cx((0, 0, 0), (2, 0.02, 1.8)), cx((0, 0, 0), (0.02, 2, 1.8))]),
                  (61, G("BANCO"), VERM, [cx((0.6, 0.6, 0), (1.0, 1.0, 0.45))])])]


def ripa_fina():
    """Ripa de 0,02 m em diagonal a 25 m (< 1 px): metade contra o ceu, metade na frente de uma parede."""
    return [lote([(70, G("RIPA"), AMAR, [barra((-2, 0, -2), (2, 0, 2), 0.02, (0, 1, 0))]),
                  (71, G("PAREDE"), CINZA, [cx((0.3, 3, -4), (4, 3.2, 4))])])]


CAM_RIPA = ((0.0, 0.0, 0.0), 25.0, -90.0, 0.0)


def fileira():
    """41 700 pecas cujas caixas cobrem o eixo da camera (triangulos fora do quadro) e parede no fim."""
    def par(x):
        return [cx((x - 5e-4, s - 0.1, -1), (x + 5e-4, s + 0.1, 1)) for s in (-50.0, 50.0)]
    pecas = [(1000 + i, f"{i:022d}", CINZA, par(x)) for i, x in enumerate(1.0 + 0.002 * np.arange(41_700))]
    return [lote(pecas + [(99, G("FIM"), AZUL, [cx((90, -60, -40), (90.2, 60, 40))])])]


CENAS = {
    "sala_fora": (sala, FORA, G("BANCO")),
    "sala_dentro": (sala, DENTRO, G("BANCO")),
    "sala_georref": (lambda: sala(GEO), FORA[::3], G("BANCO")),
    "L": (parede_l, [((2.2, 1.2, 0.2), 8.0, float(az), 50.0) for az in (100, 120, 140, 160, 180)], G("BANCO")),
    "ocl": (oclusao, [((1.5, 0.5, 0.6), 7.0, az, el)
                      for az, el in ((-90.0, 10.0), (-70.0, 15.0), (-110.0, 15.0), (-90.0, 70.0))], G("ARMARIO")),
    "vao": (vao, [((1.3, 0.4, 0.45), 3.2, az, el) for az, el in ((-90.0, 8.0), (-80.0, 12.0), (-100.0, 12.0))],
            G("CADEIRA1")),
    "ripa_mesa": (ripa_mesa, [((0.6, 0.0, 0.6), 3.0, az, 10.0) for az in (-90.0, -75.0)], G("MESA")),
    "div": (dividida, [((1.25, 1.0, 0.4), 9.0, az, 10.0) for az in (-90.0, -70.0)], G("C")),
    "vidro": (vidro, [((0.8, 0.8, 0.4), 6.0, az, 20.0) for az in (-135.0, -120.0, -150.0)], G("VIDRO")),
}


# ---------- verdade pela imagem ----------
def tabela(lotes):
    """(guid -> cor RGB, guid -> id_step) lidos dos lotes."""
    cores, ids = {}, {}
    for lt in lotes:
        for o in lt.objetos:
            g = o["guid"].decode("ascii")
            cores[g], ids[g] = lt.vertices["cor"][o["primeiro_vertice"], :3].astype(float), int(o["id_step"])
    return cores, ids


def _cos(px, cor):
    cor = np.asarray(cor, float)
    return (np.asarray(px, float) @ cor) / (np.linalg.norm(px, axis=-1) * np.linalg.norm(cor) + 1e-9)


def classes(img, cores, fundo_cor=FUNDO):
    """(fundo, {guid: pixels da peca}): matiz mais proxima com cos >= 0.99; borda misturada fica sem dono."""
    fundo = np.abs(img.astype(int) - np.asarray(fundo_cor, int)).max(axis=2) <= 2
    cs = np.stack([_cos(img, c) for c in cores.values()])
    k, ok = cs.argmax(0), cs.max(0) >= 0.99
    return fundo, {g: ~fundo & ok & (k == i) for i, g in enumerate(cores)}


def dilatar(m, r):
    """Quadrado 3x3 repetido r vezes (distancia de Chebyshev)."""
    for _ in range(r):
        p, (h, w) = np.pad(m, 1), m.shape
        m = np.any([p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)], axis=0)
    return m


def erodir(m, r):
    return ~dilatar(~m, r)


def amostra(m, n, rng):
    ys, xs = np.nonzero(m)
    i = rng.choice(len(ys), min(n, len(ys)), replace=False) if len(ys) else []
    return [(int(xs[j]), int(ys[j])) for j in i]


def alvos(img, cores, foco, fundo_cor=FUNDO, k=0):
    """{guid: pixels interiores (erodidos 1 px)} | {None: fundo a mais de TOL px de toda peca}."""
    fundo, ms = classes(img, cores, fundo_cor)
    al = {g: erodir(m, 1) for g, m in ms.items()} | {None: erodir(fundo, TOL)}
    assert al[foco].sum() >= 20, f"regua: camera {k}: {foco.strip('-')} quase invisivel ({int(al[foco].sum())} px)"
    return al


def conferir(selecionar, al, ids, dpr, k, n=6, nfoco=16, foco=None):
    """selecionar(x, y logicos) -> (id_step, guid) | None. Devolve a lista de cliques errados."""
    ruins, rng = [], np.random.default_rng(k)
    for g, m in al.items():
        for x, y in amostra(m, nfoco if g == foco else n, rng):
            r = selecionar((x + 0.5) / dpr, (y + 0.5) / dpr)
            if (None if r is None else (int(r[0]), r[1])) != (None if g is None else (ids[g], g)):
                ruins.append(f"cam {k} px ({x},{y}): esperado {g and g.strip('-')}, veio {r}")
    return ruins
