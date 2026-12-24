# SPDX-License-Identifier: AGPL-3.0-or-later
"""Selecao 2D (F2-V2D-A-C4): motor puro sobre a CamadaLeve, sem Qt. Coordenadas em metros; px = metros / metros_por_px."""
from collections import namedtuple

import numpy as np

RAIO_PX = 5.0
LIMITE_MOVIMENTO_PX = 3.0
_TOL = 1e-6

Candidato = namedtuple("Candidato", "guid distancia_px corte outro_nivel area")


def _dist_segmentos(x, y, segs):
    """Menor distancia do ponto a um conjunto (k,4) de segmentos."""
    a, d = segs[:, :2], segs[:, 2:] - segs[:, :2]
    l2 = (d * d).sum(1)
    t = np.clip(((x - a[:, 0]) * d[:, 0] + (y - a[:, 1]) * d[:, 1]) / np.where(l2 > 0, l2, 1.0), 0.0, 1.0)
    return float(np.hypot(a[:, 0] + t * d[:, 0] - x, a[:, 1] + t * d[:, 1] - y).min())


def _dentro(x, y, anel):
    """Par-impar (raio para +x)."""
    x0, y0 = anel[:, 0], anel[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    cruza = (y0 > y) != (y1 > y)
    xi = x0 + (y - y0) * (x1 - x0) / np.where(y1 != y0, y1 - y0, 1.0)
    return bool((cruza & (x < xi)).sum() % 2)


def candidatos(camada, x, y, metros_por_px, escondidos=(), referencias=False):
    esc = set(escondidos)
    r = RAIO_PX * metros_por_px
    itens = []
    for g in camada.consultar_caixa(x - r, y - r, x + r, y + r):
        p = None if g in esc else camada.peca(g)
        if p is None:
            continue
        corte = len(p.segmentos) > 0
        if not (corte or referencias) and camada.eh_referencia(g):  # subjacencia: o ima pega, o cursor nao seleciona
            continue
        contorno = p.segmentos if corte else p.arestas
        if len(contorno) == 0:
            continue
        d = _dist_segmentos(x, y, contorno) / metros_por_px
        if corte and len(p.arestas):
            d = min(d, _dist_segmentos(x, y, p.arestas) / metros_por_px)
        fallback = False
        if d > RAIO_PX:
            if corte and any(_dentro(x, y, a) for a in p.aneis):
                pass
            elif not corte and any(_dentro(x, y, a) for a in getattr(p, "aneis_vista", ())):
                fallback = True
            else:
                continue
        c = p.caixa
        z_topo = float(getattr(p, "z_topo", 0.0))
        itens.append((fallback, z_topo, Candidato(g, d, corte, p.outro_nivel, (c[2] - c[0]) * (c[3] - c[1]))))
    itens.sort(key=lambda it: (
        it[0],
        0.0 if it[0] else round(it[2].distancia_px, 6),
        not it[2].corte,
        -round(it[1], 6) if it[0] else 0.0,
        it[2].outro_nivel,
        it[2].area,
        it[2].guid,
    ))
    return [it[2] for it in itens]


class Ciclo:
    """Estado do Tab: lista de candidatos sob o cursor e o indice atual."""

    def __init__(self):
        self.candidatos = []
        self.indice = 0
        self._ancora = None

    @property
    def atual(self):
        return self.candidatos[self.indice].guid if self.candidatos else None

    def atualizar(self, camada, x, y, metros_por_px, escondidos=()):
        self.candidatos = candidatos(camada, x, y, metros_por_px, escondidos)
        if self._ancora is None or np.hypot(x - self._ancora[0], y - self._ancora[1]) / metros_por_px > LIMITE_MOVIMENTO_PX + 1e-9:
            self._ancora, self.indice = (x, y), 0
        self.indice = min(self.indice, max(len(self.candidatos) - 1, 0))

    def proximo(self):
        if self.candidatos:
            self.indice = (self.indice + 1) % len(self.candidatos)

    def anterior(self):
        if self.candidatos:
            self.indice = (self.indice - 1) % len(self.candidatos)


def caixa(camada, p0, p1, escondidos=(), atual=(), ctrl=False):
    xmin, xmax = sorted((p0[0], p1[0]))
    ymin, ymax = sorted((p0[1], p1[1]))
    janela = p1[0] >= p0[0]
    esc = set(escondidos)
    novos = []
    for g in camada.consultar_caixa(xmin, ymin, xmax, ymax):
        if g in esc or camada.eh_referencia(g) and not len(camada.peca(g).segmentos):
            continue
        c = camada.peca(g).caixa
        if janela and not (c[0] >= xmin - _TOL and c[1] >= ymin - _TOL and c[2] <= xmax + _TOL and c[3] <= ymax + _TOL):
            continue
        novos.append(g)
    novos.sort()
    if not ctrl:
        return tuple(novos)
    return tuple(atual) + tuple(g for g in novos if g not in atual)


def clique(atual, guid, ctrl):
    if guid is None:
        return tuple(atual) if ctrl else ()
    if not ctrl:
        return (guid,)
    return tuple(g for g in atual if g != guid) if guid in atual else tuple(atual) + (guid,)
