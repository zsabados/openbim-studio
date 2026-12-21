# SPDX-License-Identifier: AGPL-3.0-or-later
"""Snaps 2D da planta (motor puro, sem Qt): final, meio, intersecao e perpendicular.
Coordenadas em metros do mundo; o raio de captura vem em px e converte por `metros_por_px`."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import NamedTuple

import numpy as np

from openbim_app.viewport import captura as _cap
from openbim_app.viewport.captura import RAIO_CAPTURA_PX
from openbim_app.viewport.captura_geometria import GeometriaCaptura

LETRAS = {"E": "final", "M": "meio", "I": "intersecao", "P": "perpendicular", "C": "centro"}
_TIPO_CAPTURA = {"vertice": "final", "meio": "meio", "intersecao": "intersecao"}
_ORDEM = {"final": 0, "intersecao": 1, "meio": 2, "perpendicular": 3, "centro": 4}
_TOL_COINCIDE = 1e-4


class Snap(NamedTuple):
    tipo: str
    ponto: tuple
    dist_px: float


class Resultado(NamedTuple):
    ponto: tuple | None
    snap: Snap | None
    bloqueado: bool


def _segmentos_das_pecas(pecas: Mapping, ocultos) -> np.ndarray:
    """Todos os segmentos (n, 4) das pecas visiveis: lados dos aneis, arestas e eixo."""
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


def _segmentos(pecas: Mapping, ocultos) -> np.ndarray:
    """Segmentos da camada; quando `pecas` cacheia a camada, reutiliza o array sem recopiar as pecas."""
    if hasattr(pecas, "segmentos"):
        return pecas.segmentos(ocultos)
    return _segmentos_das_pecas(pecas, ocultos)


def _perpendiculares(seg, cursor, inicio, raio_m) -> list[tuple]:
    a, b = seg[:, :2], seg[:, 2:]
    ab = b - a
    l2 = np.sum(ab * ab, axis=1)
    ok = l2 > 1e-12
    t_inicio = np.where(ok, np.sum((np.asarray(inicio) - a) * ab, axis=1) / np.where(ok, l2, 1), -1)
    t_cursor = np.clip(np.where(ok, np.sum((cursor - a) * ab, axis=1) / np.where(ok, l2, 1), 0), 0, 1)
    perto = np.linalg.norm(cursor - (a + t_cursor[:, None] * ab), axis=1) <= raio_m
    sel = ok & perto & (t_inicio > 1e-9) & (t_inicio < 1 - 1e-9)
    pes = a[sel] + t_inicio[sel, None] * ab[sel]
    return [(float(x), float(y)) for x, y in pes]


def _segmentos_perto(seg, cursor, raio_m) -> np.ndarray:
    """Descarta segmentos longe do cursor: nenhum vertice, meio, intersecao ou pe cai fora do raio."""
    a, b = seg[:, :2], seg[:, 2:]
    ab = b - a
    l2 = np.sum(ab * ab, axis=1)
    t = np.sum((cursor - a) * ab, axis=1) / np.where(l2 > 1e-24, l2, 1.0)
    np.clip(t, 0.0, 1.0, out=t)
    dif = cursor - (a + t[:, None] * ab)
    return seg[np.sum(dif * dif, axis=1) <= raio_m * raio_m]


def candidatos(pecas, cursor, metros_por_px, inicio=None, ocultos=()) -> list[Snap]:
    """Candidatos dentro do raio: final, intersecao, meio, perpendicular; empate pela menor dist_px."""
    seg = _segmentos(pecas, ocultos)
    if not len(seg):
        return []
    cur = np.asarray(cursor, float)
    mpp = float(metros_por_px)
    seg = _segmentos_perto(seg, cur, (RAIO_CAPTURA_PX + 1.0) * mpp + 1e-9)
    if not len(seg):
        return []
    a3 = np.zeros((len(seg), 2, 3))
    a3[:, 0, :2], a3[:, 1, :2] = seg[:, :2], seg[:, 2:]
    geo = GeometriaCaptura(a3.reshape(-1, 3), a3, (), ())
    res = _cap.candidatos(
        [geo], tuple(cur / mpp), ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), None,
        lambda p: np.asarray(p)[:, :2] / mpp, lambda p: np.ones(len(p), bool),
    )
    out = [Snap(_TIPO_CAPTURA[c.tipo], (c.ponto[0], c.ponto[1]), c.dist_px)
           for c in res if c.tipo in _TIPO_CAPTURA]
    if inicio is not None:
        for p in _perpendiculares(seg, cur, inicio, RAIO_CAPTURA_PX * mpp):
            if all(np.hypot(p[0] - s.ponto[0], p[1] - s.ponto[1]) >= _TOL_COINCIDE for s in out):
                out.append(Snap("perpendicular", p, float(np.hypot(*(cur - p))) / mpp))
    raio_m = RAIO_CAPTURA_PX * mpp
    esc = set(ocultos)
    for guid, peca in pecas.items():
        if guid in esc:
            continue
        for anel in (*peca.aneis, *getattr(peca, "aneis_vista", ())):
            a = np.asarray(anel, float).reshape(-1, 2)
            if len(a) > 1 and np.allclose(a[0], a[-1]):
                a = a[:-1]
            if len(a) < 3:
                continue
            cx, cy = float(a[:, 0].mean()), float(a[:, 1].mean())
            dist_m = float(np.hypot(cur[0] - cx, cur[1] - cy))
            if dist_m <= raio_m and all(np.hypot(cx - s.ponto[0], cy - s.ponto[1]) >= _TOL_COINCIDE for s in out):
                out.append(Snap("centro", (cx, cy), dist_m / mpp))
    out.sort(key=lambda s: (_ORDEM[s.tipo], s.dist_px))
    return out


class SnapsPlanta:
    def __init__(self, pecas: Mapping, ocultos: Iterable = ()):
        self.pecas = pecas
        self.ocultos = set(ocultos)
        self.letra: str | None = None

    def definir_letra(self, letra) -> bool:
        letra = str(letra).upper()
        if letra not in LETRAS:
            return False
        self.letra = letra
        return True

    def limpar_letra(self) -> None:
        self.letra = None

    def resolver(self, cursor, metros_por_px, *, inicio=None, shift=False) -> Resultado:
        cands = candidatos(self.pecas, cursor, metros_por_px, inicio, self.ocultos)
        if self.letra:
            cands = [s for s in cands if s.tipo == LETRAS[self.letra]]
            if not cands:
                return Resultado(None, None, True)
        snap = cands[0] if cands else None
        x, y = snap.ponto if snap else (float(cursor[0]), float(cursor[1]))
        if shift and inicio is not None:
            if abs(float(cursor[0]) - inicio[0]) >= abs(float(cursor[1]) - inicio[1]):
                y = float(inicio[1])
            else:
                x = float(inicio[0])
        return Resultado((x, y), snap, False)

    def clique(self, resultado: Resultado):
        if resultado.bloqueado:
            return None
        self.letra = None
        return resultado.ponto
