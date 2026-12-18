# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C7a-2: gerador de linhas de hachura `linhas_hachura` (planta2d/hachura.py).
Divisao do oraculo original (C7a) sem mudar assercoes; Padrao/PADROES/categoria_de estao em test_f2_v4_c7a1_oraculo.py.

CONTRATO (Padrao: dataclass `Padrao(familia, angulos, espacamento_mm, passo_mm)`, angulos em GRAUS):
- `linhas_hachura(aneis, padrao, escala_denominador) -> np.ndarray float (n, 4)`, sempre 2D, vazio = (0, 4).
  `aneis` = sequencia de arrays (k, 2) ABERTOS (sem repetir o 1o ponto) de UMA peca, em metros no mundo,
  em qualquer ordem e qualquer sentido; dentro = regra par-impar (furo de mesmo sentido continua furo).
  Anel FECHADO (ultimo ponto == primeiro, tol 1e-9, como as polilinhas de Grupo.corte do completo) e aceito:
  o ponto repetido e descartado antes de tudo, e o resultado e igual ao do anel aberto.
  Aneis com menos de 3 pontos ou |area| <= 1e-12 m2 sao ignorados (sem erro).
  s = espacamento_mm * escala_denominador / 1000 (metros no mundo).
  * linhas: para cada angulo a, d = (cos a, sin a), n = (-sin a, cos a); retas {p : n.p = k*s, k inteiro}
    (ancoradas na ORIGEM do mundo); cada reta recortada pelos aneis vira segmentos x0,y0,x1,y1.
    Reta que passa por vertice: conta uma vez (cruza) ou nenhuma (tangente); sem duplicar nem perder.
    Segmento de comprimento <= 1e-9 e descartado. Ordem e sentido dos segmentos sao livres.
    Reta colinear com uma aresta (ex.: 0 graus sobre borda horizontal): livre emitir ou nao o trecho sobre a
    borda; o oraculo nao testa esse caso (evita coordenadas multiplas de s nas bordas).
  * cruzado: o mesmo que linhas, para cada angulo da tupla (uniao).
  * pontos: so angulos[0]; pontos da grade {n.p = k*s, d.p = j*passo} (passo = passo_mm*escala/1000),
    ESTRITAMENTE dentro; cada ponto vira linha (x, y, x, y) (unica excecao ao "sem comprimento zero").
  * cheio: as arestas dos aneis validos, na ordem de entrada, cada anel fechado (ultimo -> primeiro);
    (n, 4) para o desenho reconstruir os poligonos e preencher par-impar.
  * vazio: np.zeros((0, 4)).

Oraculo independente: o esperado sai de formula (cordas de retangulo, extensao/espacamento,
area ~ comprimento total * s), nao do algoritmo. O modulo FALSO no fim existe so para provar que as
checagens pegam os mutantes da spec (e que uma implementacao correta passa).
"""
import importlib
import math
import time
import types
from dataclasses import dataclass

import numpy as np
import pytest

TOL = 1e-9
FAMILIAS = {"linhas", "cruzado", "pontos", "cheio", "vazio"}


@pytest.fixture
def real():
    # sem skip: se o modulo nao existe, os testes do modulo real FALHAM (ImportError)
    return importlib.import_module("openbim_app.planta2d.hachura")


def P(mod, familia, angulos, esp, passo=0.0):
    return mod.Padrao(familia=familia, angulos=tuple(angulos), espacamento_mm=esp, passo_mm=passo)


def ret(x0, y0, x1, y1, horario=False):
    r = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)
    return r[::-1].copy() if horario else r


# ---------------- ferramentas do oraculo (geometria de conferencia, nao o algoritmo) ----------------
def _arestas(aneis):
    return np.concatenate([np.hstack([a, np.roll(a, -1, axis=0)]) for a in aneis])


def _dist_borda(p, E):
    a, b = E[:, :2], E[:, 2:]
    ab = b - a
    t = np.clip(((p - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-300), 0, 1)
    return float(np.min(np.hypot(*(a + t[:, None] * ab - p).T)))


def _dentro(p, aneis):  # par-impar por raio horizontal
    c = False
    for a in aneis:
        for (x0, y0), (x1, y1) in zip(a, np.roll(a, -1, axis=0)):
            if (y0 > p[1]) != (y1 > p[1]) and p[0] < x0 + (p[1] - y0) * (x1 - x0) / (y1 - y0):
                c = not c
    return c


def _conferir_geral(S, aneis, angulos):
    """Forma, dentro do anel e fora do furo (tol 1e-9), direcao em graus, sem sobreposicao, sem tamanho zero."""
    assert isinstance(S, np.ndarray) and S.ndim == 2 and S.shape[1] == 4 and np.all(np.isfinite(S))
    E = _arestas(aneis)
    dirs = [(math.cos(math.radians(a)), math.sin(math.radians(a))) for a in angulos]
    chaves = []
    for x0, y0, x1, y1 in S:
        L = math.hypot(x1 - x0, y1 - y0)
        assert L > TOL, "segmento de comprimento zero"
        for q in ((x0, y0), (x1, y1)):
            assert _dist_borda(np.array(q), E) <= TOL, f"ponta fora da borda {q}"
        for t in (0.25, 0.5, 0.75):
            assert _dentro((x0 + t * (x1 - x0), y0 + t * (y1 - y0)), aneis), "trecho fora do anel ou no furo"
        ux, uy = (x1 - x0) / L, (y1 - y0) / L
        i = [j for j, (dx, dy) in enumerate(dirs) if abs(ux * dy - uy * dx) <= 1e-9]
        assert i, f"direcao fora dos angulos {angulos} (graus)"
        dx, dy = dirs[i[0]]
        u0, u1 = sorted((x0 * dx + y0 * dy, x1 * dx + y1 * dy))
        chaves.append((i[0], round(-x0 * dy + y0 * dx, 7), u0, u1))  # reta arredondada: agrupa a mesma reta
    chaves.sort()
    for (a, c, _, f), (b, c2, i2, _) in zip(chaves, chaves[1:]):
        assert not (a == b and c == c2 and i2 < f - TOL), "segmentos sobrepostos (duplicado)"


def _igual_conjunto(S, esperado):
    def norm(M):
        M = np.asarray(M, float).reshape(-1, 4)
        M = np.array([r if tuple(np.round(r[:2], 7)) <= tuple(np.round(r[2:], 7)) else np.r_[r[2:], r[:2]] for r in M])
        return M[np.lexsort(np.round(M, 7).T[::-1])] if len(M) else M.reshape(0, 4)
    A, B = norm(S), norm(esperado)
    assert A.shape == B.shape, f"{len(A)} segmentos, esperado {len(B)}"
    assert np.allclose(A, B, atol=TOL, rtol=0), "segmentos diferentes do esperado"


def _area(a):
    x, y = a[:, 0], a[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _horiz(ys, xa, xb):
    return [(xa, y, xb, y) for y in ys]


# ---------------- checagens (cada uma recebe um modulo; real ou falso) ----------------
def checar_retangulo(m):
    r = ret(0.1, 0.1, 3.1, 1.1)
    S = m.linhas_hachura([r], P(m, "linhas", [0], 5.0), 100)  # s = 0.5 m, retas y = 0.5 e 1.0
    _conferir_geral(S, [r], [0])
    _igual_conjunto(S, _horiz([0.5, 1.0], 0.1, 3.1))
    # 45 graus: comprimento total * s ~ area (Riemann); contagem = extensao perpendicular / s
    S = m.linhas_hachura([r], P(m, "linhas", [45], 1.0), 10)  # s = 0.01
    _conferir_geral(S, [r], [45])
    v = (-r[:, 0] + r[:, 1]) / math.sqrt(2)
    assert len(S) == math.floor(v.max() / 0.01) - math.ceil(v.min() / 0.01) + 1
    assert abs(np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1]).sum() * 0.01 - 3.0) <= 0.01 * 4


def checar_escala(m):  # 1:50 e 1:100: s = mm * escala / 1000
    r = ret(0.1, 0.1, 3.1, 1.1)
    _igual_conjunto(m.linhas_hachura([r], P(m, "linhas", [0], 5.0), 50), _horiz([0.25, 0.5, 0.75, 1.0], 0.1, 3.1))
    _igual_conjunto(m.linhas_hachura([r], P(m, "linhas", [0], 5.0), 100), _horiz([0.5, 1.0], 0.1, 3.1))
    _igual_conjunto(m.linhas_hachura([r], P(m, "linhas", [90], 5.0), 50),
                    [(x, 0.1, x, 1.1) for x in np.arange(1, 13) * 0.25])


def checar_l(m):
    L = np.array([[0.1, 0.1], [3.1, 0.1], [3.1, 1.1], [1.1, 1.1], [1.1, 3.1], [0.1, 3.1]])
    S = m.linhas_hachura([L], P(m, "linhas", [0], 5.0), 100)
    _conferir_geral(S, [L], [0])
    _igual_conjunto(S, _horiz([0.5, 1.0], 0.1, 3.1) + _horiz([1.5, 2.0, 2.5, 3.0], 0.1, 1.1))
    S = m.linhas_hachura([L], P(m, "linhas", [45], 1.0), 10)  # concavo a 45: nada atravessa o recorte
    _conferir_geral(S, [L], [45])
    assert abs(np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1]).sum() * 0.01 - 5.0) <= 0.01 * 6


def checar_furo(m):  # vao: furo no mesmo sentido do contorno, e listado ANTES do contorno
    fora, furo = ret(0.1, 0.1, 4.1, 2.1), ret(1.1, 0.6, 2.1, 1.6)
    fech = lambda a: np.vstack([a, a[:1]])  # anel fechado (ponto repetido), como Grupo.corte
    for aneis in ([fora, furo], [furo, fora], [fora, furo[::-1].copy()], [fech(fora), fech(furo)]):
        S = m.linhas_hachura(aneis, P(m, "linhas", [0], 5.0), 100)
        _conferir_geral(S, aneis, [0])
        _igual_conjunto(S, _horiz([0.5, 2.0], 0.1, 4.1) + _horiz([1.0, 1.5], 0.1, 1.1) + _horiz([1.0, 1.5], 2.1, 4.1))
    S = m.linhas_hachura([fora, furo], P(m, "linhas", [45], 1.0), 10)
    _conferir_geral(S, [fora, furo], [45])
    assert abs(np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1]).sum() * 0.01 - (8.0 - 1.0)) <= 0.01 * 8


def checar_girado(m):  # retangulo 3 x 1 girado 30 graus, hachura a 30: cordas = lado longo, exatas
    t = math.radians(30)
    d, n = np.array([math.cos(t), math.sin(t)]), np.array([-math.sin(t), math.cos(t)])
    r = np.array([u * d + v * n for u, v in [(0.2, 0.1), (3.2, 0.1), (3.2, 1.1), (0.2, 1.1)]])
    S = m.linhas_hachura([r], P(m, "linhas", [30], 5.0), 100)
    _conferir_geral(S, [r], [30])
    _igual_conjunto(S, [np.r_[0.2 * d + v * n, 3.2 * d + v * n] for v in (0.5, 1.0)])
    S = m.linhas_hachura([r], P(m, "linhas", [-60], 5.0), 50)  # -60 == 120 mod 180: perpendicular ao lado longo
    _conferir_geral(S, [r], [-60])
    _igual_conjunto(S, [np.r_[u * d + 0.1 * n, u * d + 1.1 * n] for u in np.arange(1, 13) * 0.25])


def checar_vertice(m):
    # y = 0.5 passa EXATO por dois vertices que cruzam; y = 1.5 so toca o pico (tangente)
    a = np.array([[-0.5, 0.5], [0, 0.25], [2, 0.25], [2.5, 0.5], [2, 0.75], [1, 1.5], [0, 0.75]])
    S = m.linhas_hachura([a], P(m, "linhas", [0], 5.0), 100)
    _conferir_geral(S, [a], [0])
    _igual_conjunto(S, [(-0.5, 0.5, 2.5, 0.5), (1 / 3, 1.0, 5 / 3, 1.0)])


def checar_cruzado_e_pontos(m):
    r = ret(0.1, 0.1, 3.1, 1.1)
    S = m.linhas_hachura([r], P(m, "cruzado", [0, 90], 5.0), 100)
    _conferir_geral(S, [r], [0, 90])
    _igual_conjunto(S, _horiz([0.5, 1.0], 0.1, 3.1) + [(x, 0.1, x, 1.1) for x in (0.5, 1, 1.5, 2, 2.5, 3)])
    r = ret(0.25, 0.25, 2.25, 1.25)  # pontos (x, y), x em 0.5..2.0, y em 0.5..1.0
    S = m.linhas_hachura([r], P(m, "pontos", [0], 5.0, 5.0), 100)
    _igual_conjunto(S, [(x, y, x, y) for x in (0.5, 1, 1.5, 2) for y in (0.5, 1.0)])


def checar_cheio_vazio_degenerado(m):
    fora, furo = ret(0.1, 0.1, 4.1, 2.1), ret(1.1, 0.6, 2.1, 1.6)
    risco = np.array([[0, 0], [1, 0], [2, 0]], float)
    S = m.linhas_hachura([fora, risco, furo], P(m, "cheio", [], 0.0), 100)
    assert S.shape == (8, 4) and np.allclose(S, _arestas([fora, furo]), atol=0)
    S = m.linhas_hachura([np.vstack([fora, fora[:1]]), furo], P(m, "cheio", [], 0.0), 100)  # fechado = aberto
    assert S.shape == (8, 4) and np.allclose(S, _arestas([fora, furo]), atol=0)
    assert m.linhas_hachura([fora, furo], P(m, "vazio", [], 0.0), 100).shape == (0, 4)
    quase = np.array([[0, 0], [1, 1e-14], [2, 0]])
    for fam, ang in (("linhas", [0]), ("cruzado", [45, -45]), ("pontos", [0]), ("cheio", [])):
        for aneis in ([], [risco], [quase], [risco[:2]]):
            S = m.linhas_hachura(aneis, P(m, fam, ang, 5.0, 5.0), 100)
            assert isinstance(S, np.ndarray) and S.shape == (0, 4), (fam, len(aneis))


CHECAGENS = [checar_retangulo, checar_escala, checar_l, checar_furo, checar_girado, checar_vertice,
             checar_cruzado_e_pontos, checar_cheio_vazio_degenerado]


@pytest.mark.parametrize("checar", CHECAGENS, ids=lambda f: f.__name__)
def test_geometria_modulo_real(real, checar):
    checar(real)



def _paredes(qtd=1000, semente=7):
    g = np.random.default_rng(semente)
    out = []
    for _ in range(qtd):
        L, t, c = g.uniform(3, 6), math.radians(g.uniform(0, 180)), g.uniform(-50, 50, 2)
        d, n = np.array([math.cos(t), math.sin(t)]), np.array([-math.sin(t), math.cos(t)])
        out.append([np.array([c, c + L * d, c + L * d + 0.15 * n, c + 0.15 * n])])
    return out


def test_desempenho_1000_paredes(real):
    # meta da spec: 1000 aneis de parede (uma chamada por peca, como no C7c) em <= 100 ms no Linux do CI.
    # Limite 300 ms = meta x 3 de margem para CI lento (decisao do oraculo: modulo real ainda nao medido).
    # Medido 2026-12-18: referencia falsa deste arquivo (laco Python por segmento, ~15 linhas/parede) = ~150 ms.
    paredes, pad = _paredes(), P(real, "linhas", [45], 2.0)
    for a in paredes[:20]:
        real.linhas_hachura(a, pad, 100)
    melhor = min(_tempo(real, paredes, pad) for _ in range(3))
    assert melhor <= 0.300, f"{melhor * 1000:.0f} ms para 1000 paredes (meta 100 ms)"


def _tempo(m, paredes, pad):
    t0 = time.perf_counter()
    for a in paredes:
        m.linhas_hachura(a, pad, 100)
    return time.perf_counter() - t0


# ---------------- modulo FALSO: referencia correta + mutantes da spec ----------------
@dataclass(frozen=True)
class _PadraoFalso:
    familia: str
    angulos: tuple
    espacamento_mm: float
    passo_mm: float


def _falso(aneis, padrao, escala, mut=None):
    R = [np.asarray(a, float) for a in aneis]
    R = [a[:-1] if len(a) > 1 and np.allclose(a[-1], a[0], rtol=0, atol=TOL) else a for a in R]
    R = [a for a in R if len(a) >= 3 and abs(_area(a)) > 1e-12]
    if mut == "furo" and R:
        R = [max(R, key=lambda a: abs(_area(a)))]
    if padrao.familia == "vazio" or not R:
        return np.zeros((0, 4))
    E = _arestas(R)
    if padrao.familia == "cheio":
        return E
    s = padrao.espacamento_mm * (1 if mut == "escala" else escala) / 1000
    out = []
    for ang in padrao.angulos[:1] if padrao.familia == "pontos" else padrao.angulos:
        t = ang if mut == "radianos" else math.radians(ang)
        d, n = np.array([math.cos(t), math.sin(t)]), np.array([-math.sin(t), math.cos(t)])
        vp, vq, up, uq = E[:, :2] @ n, E[:, 2:] @ n, E[:, :2] @ d, E[:, 2:] @ d
        c = np.arange(math.ceil(min(vp.min(), vq.min()) / s), math.floor(max(vp.max(), vq.max()) / s) + 1)[:, None] * s
        lo, hi = np.minimum(vp, vq), np.maximum(vp, vq)
        mk = (lo <= c) & ((c <= hi) & (vp != vq) if mut == "vertice" else (c < hi))
        with np.errstate(divide="ignore", invalid="ignore"):
            U = np.where(mk, up + (c - vp) * (uq - up) / (vq - vp), np.inf)
        U.sort(axis=1)
        for i, cc in enumerate(c[:, 0]):
            for u0, u1 in zip(U[i, 0::2], U[i, 1::2]):
                if not np.isfinite(u1):
                    break
                if padrao.familia == "pontos":
                    ps = padrao.passo_mm * escala / 1000
                    out += [np.r_[j * ps * d + cc * n, j * ps * d + cc * n]
                            for j in range(math.ceil(u0 / ps), math.floor(u1 / ps) + 1) if u0 + TOL < j * ps < u1 - TOL]
                elif u1 - u0 > TOL:
                    out.append(np.r_[u0 * d + cc * n, u1 * d + cc * n])
    return np.array(out, float).reshape(-1, 4)


def _modulo_falso(mut=None):
    return types.SimpleNamespace(Padrao=_PadraoFalso, linhas_hachura=lambda a, p, e: _falso(a, p, e, mut))


@pytest.mark.parametrize("checar", CHECAGENS, ids=lambda f: f.__name__)
def test_referencia_correta_passa(checar):
    checar(_modulo_falso())  # prova que o oraculo e satisfazivel (nao e estrito demais)


@pytest.mark.parametrize("mut, checar", [
    ("furo", checar_furo), ("escala", checar_escala), ("radianos", checar_girado), ("vertice", checar_vertice),
])
def test_oraculo_pega_mutante(mut, checar):
    with pytest.raises(AssertionError):
        checar(_modulo_falso(mut))
