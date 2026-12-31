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


def _toca_retangulo(segs, x0, y0, x1, y1):
    """Algum segmento (k,4) tem parte dentro do retangulo (Liang-Barsky em bloco)."""
    a, d = segs[:, :2], segs[:, 2:] - segs[:, :2]
    lo, hi = np.array([x0, y0]) - _TOL, np.array([x1, y1]) + _TOL
    parado = d == 0
    div = np.where(parado, 1.0, d)
    t0, t1 = (lo - a) / div, (hi - a) / div
    fora = (a < lo) | (a > hi)  # so vale no eixo em que o segmento nao anda
    entra = np.where(parado, np.where(fora, np.inf, -np.inf), np.minimum(t0, t1)).max(1)
    sai = np.where(parado, np.inf, np.maximum(t0, t1)).min(1)
    return bool((np.maximum(entra, 0.0) <= np.minimum(sai, 1.0)).any())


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


class Desenhos:
    """Uma lista de desenhos 2D (desenho2d_estilo.Desenho) pronta para o clique, a caixa e o snap."""

    def __init__(self, desenhos):
        self.guids, self.por, caixas, self._areas = [d.guid for d in desenhos], {}, [], {}
        for i, d in enumerate(desenhos):
            a = np.asarray(d.pontos, float)
            if d.classe == "area":
                self._areas[i] = a
                a = np.vstack([a, a[:1]])
            self.por[d.guid] = np.hstack([a[:-1], a[1:]])
            caixas.append((*a.min(0), *a.max(0)))
        self.caixas = np.array(caixas, float).reshape(-1, 4)
        v = np.array([p for d in desenhos for p in d.pontos], float).reshape(-1, 2)
        self.vertices = np.hstack([v, v])  # segmentos de tamanho zero: o snap so ve o vertice

    def caixa_de(self, guid):
        return tuple(self.caixas[self.guids.index(guid)])

    def sob(self, x, y, metros_por_px):
        """(bordas, dentros): a borda mais perto primeiro (empate: o mais novo); dentro, so area, o mais novo primeiro."""
        r, c = RAIO_PX * metros_por_px, self.caixas
        perto = np.flatnonzero((c[:, 0] - r <= x) & (x <= c[:, 2] + r) & (c[:, 1] - r <= y) & (y <= c[:, 3] + r))
        bordas, dentros = [], []
        for i in perto[::-1].tolist():
            g = self.guids[i]
            d = _dist_segmentos(x, y, self.por[g]) / metros_por_px
            item = Candidato(g, d, False, False, 0.0)
            if d <= RAIO_PX:
                bordas.append(item)
            elif i in self._areas and _dentro(x, y, self._areas[i]):
                dentros.append(item)
        return sorted(bordas, key=lambda it: round(it.distancia_px, 6)), dentros

    def na_caixa(self, p0, p1):
        (x0, x1), (y0, y1), c = sorted((p0[0], p1[0])), sorted((p0[1], p1[1])), self.caixas
        if p1[0] >= p0[0]:  # para a direita: so o que cabe inteiro
            ok = (c[:, 0] >= x0 - _TOL) & (c[:, 1] >= y0 - _TOL) & (c[:, 2] <= x1 + _TOL) & (c[:, 3] <= y1 + _TOL)
        else:  # o envolvente so filtra; quem decide e o traco (ou a caixa inteira dentro da area, como o clique)
            ok = (c[:, 0] <= x1) & (c[:, 2] >= x0) & (c[:, 1] <= y1) & (c[:, 3] >= y0)
            for i in np.flatnonzero(ok).tolist():
                ok[i] = (_toca_retangulo(self.por[self.guids[i]], x0, y0, x1, y1)
                         or i in self._areas and _dentro(x0, y0, self._areas[i]))
        return tuple(self.guids[i] for i in np.flatnonzero(ok).tolist())


class Ciclo:
    """Estado do Tab: lista de candidatos sob o cursor e o indice atual."""

    def __init__(self):
        self.candidatos = []
        self.indice = 0
        self._ancora = None
        self.dentro = frozenset()  # candidatos que sao area de desenho pegos por dentro

    @property
    def atual(self):
        return self.candidatos[self.indice].guid if self.candidatos else None

    def atualizar(self, camada, x, y, metros_por_px, escondidos=(), desenhos=None):
        bordas, dentros = desenhos.sob(x, y, metros_por_px) if desenhos is not None else ([], [])
        self.dentro = frozenset(c.guid for c in dentros)
        self.candidatos = [*bordas, *candidatos(camada, x, y, metros_por_px, escondidos), *dentros]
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
        c = camada.caixa_de(g)
        if janela and not (c[0] >= xmin - _TOL and c[1] >= ymin - _TOL and c[2] <= xmax + _TOL and c[3] <= ymax + _TOL):
            continue
        if not janela and not (c[0] >= xmin and c[1] >= ymin and c[2] <= xmax and c[3] <= ymax):  # toda dentro: ja encosta
            segs, ar, aneis = camada.tracos(g)
            # caixa inteira dentro da peca: vale como o clique (corte: aneis do corte; vista: aneis_vista)
            if not (_toca_retangulo(segs, xmin, ymin, xmax, ymax) or _toca_retangulo(ar, xmin, ymin, xmax, ymax)
                    or any(_dentro(xmin, ymin, a) for a in aneis)):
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
