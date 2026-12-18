# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C7a: padroes de hachura por material e gerador de linhas (sem Qt, so numpy).
Contrato: tests/test_f2_v4_c7a1_oraculo.py (tabela e categoria_de) e tests/test_f2_v4_c7a2_oraculo.py (linhas_hachura).
Valores proprios (ficha docs/research/2026-12-17-hachura-e-material-em-planta.md, secao e), em mm no papel."""
import re
import unicodedata
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Padrao:
    familia: str  # "linhas", "cruzado", "pontos", "cheio" ou "vazio"
    angulos: tuple  # graus, anti-horario a partir de +x do mundo
    espacamento_mm: float  # entre retas, no papel
    passo_mm: float  # entre pontos ao longo da reta (so "pontos")


PADROES = {
    "alvenaria": Padrao("linhas", (45.0,), 2.5, 0.0),
    "concreto": Padrao("pontos", (45.0,), 3.0, 3.0),
    "madeira": Padrao("linhas", (0.0,), 4.0, 0.0),
    "aco": Padrao("cruzado", (45.0, 135.0), 2.5, 0.0),
    "isolante": Padrao("linhas", (135.0,), 3.0, 0.0),  # ondulado fica para o C7d (decisao do PO)
    "vidro": Padrao("linhas", (90.0,), 3.0, 0.0),
    "cheio": Padrao("cheio", (), 0.0, 0.0),
    "generica": Padrao("linhas", (45.0,), 4.0, 0.0),
}

# Ordem importa: alvenaria antes de concreto ("Bloco de concreto" e alvenaria).
# Radicais casam no comeco da palavra; "aco" so a palavra inteira (evita "acordo", "acabamento").
_RADICAIS = (
    ("alvenaria", ("alvenaria", "bloco", "tijolo", "block", "brick")),
    ("concreto", ("concret",)),
    ("madeira", ("madeira", "wood")),
    ("aco", ("steel",)),
    ("isolante", ("isolan", "insulation")),
    ("vidro", ("vidro", "glass")),
)


def _achar(texto):
    if not texto:
        return None
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    palavras = re.findall(r"[a-z0-9]+", t)
    for chave, radicais in _RADICAIS:
        if chave == "aco" and "aco" in palavras:
            return chave
        if any(p.startswith(r) for p in palavras for r in radicais):
            return chave
    return None


def categoria_de(nome, categoria_ifc):
    """Chave de PADROES: categoria IFC reconhecida ganha; senao palavra-chave no nome; senao "generica"."""
    return _achar(categoria_ifc) or _achar(nome) or "generica"


_TOL = 1e-9
_VAZIO = (0, 4)


def _arestas(aneis):
    """Aneis validos (abertos, area > 1e-12, >= 3 pontos) -> arestas (n, 4) na ordem de entrada."""
    out = []
    for a in aneis:
        a = np.asarray(a, float).reshape(-1, 2)
        if len(a) > 1 and np.all(np.abs(a[-1] - a[0]) <= _TOL):
            a = a[:-1]
        if len(a) < 3:
            continue
        b = np.roll(a, -1, axis=0)
        if abs(0.5 * np.sum(a[:, 0] * b[:, 1] - b[:, 0] * a[:, 1])) > 1e-12:
            out.append(np.hstack([a, b]))
    return np.concatenate(out) if out else np.zeros(_VAZIO)


def _cordas(E, ang, s):
    """Retas n.p = k*s recortadas (par-impar): (k, u0, u1, d, n). Semi-aberto [lo, hi): vertice conta 1 vez ou 0."""
    t = np.radians(ang)
    d, n = np.array([np.cos(t), np.sin(t)]), np.array([-np.sin(t), np.cos(t)])
    vp, vq, up, uq = E[:, :2] @ n, E[:, 2:] @ n, E[:, :2] @ d, E[:, 2:] @ d
    k0 = np.ceil(np.minimum(vp, vq) / s).astype(np.int64)
    cnt = np.maximum(np.ceil(np.maximum(vp, vq) / s).astype(np.int64) - k0, 0)  # k0..ceil(hi/s)-1
    tot = int(cnt.sum())
    if tot == 0:
        return None
    i = np.repeat(np.arange(len(E)), cnt)
    k = k0[i] + np.arange(tot) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    u = up[i] + (k * s - vp[i]) * (uq[i] - up[i]) / (vq[i] - vp[i])
    o = np.lexsort((u, k))
    k, u = k[o][::2], u[o].reshape(-1, 2)  # cada reta cruza um numero par de vezes
    return k, u[:, 0], u[:, 1], d, n


def linhas_hachura(aneis, padrao, escala_denominador):
    """Segmentos (n, 4) = x0, y0, x1, y1 da hachura de UMA peca (aneis em metros, par-impar). Ver oraculo C7a-2."""
    fam = padrao.familia
    E = _arestas(aneis)
    if fam == "vazio" or len(E) == 0:
        return np.zeros(_VAZIO)
    if fam == "cheio":
        return E
    s = padrao.espacamento_mm * escala_denominador / 1000.0
    angs = padrao.angulos[:1] if fam == "pontos" else padrao.angulos
    if s <= 0 or fam not in ("linhas", "cruzado", "pontos"):
        return np.zeros(_VAZIO)
    saida = [np.zeros(_VAZIO)]
    for ang in angs:
        r = _cordas(E, ang, s)
        if r is None:
            continue
        k, u0, u1, d, n = r
        if fam == "pontos":
            ps = padrao.passo_mm * escala_denominador / 1000.0
            if ps <= 0:
                continue
            j0 = np.ceil(u0 / ps).astype(np.int64)
            cnt = np.maximum(np.floor(u1 / ps).astype(np.int64) - j0 + 1, 0)
            i = np.repeat(np.arange(len(k)), cnt)
            u = (j0[i] + np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt)) * ps
            ok = (u > u0[i] + _TOL) & (u < u1[i] - _TOL)  # estritamente dentro
            p = u[ok, None] * d + (k[i][ok] * s)[:, None] * n
            saida.append(np.hstack([p, p]))
        else:
            ok = u1 - u0 > _TOL
            c = (k[ok] * s)[:, None] * n
            saida.append(np.hstack([u0[ok, None] * d + c, u1[ok, None] * d + c]))
    return np.concatenate(saida)
