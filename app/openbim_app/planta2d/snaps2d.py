# SPDX-License-Identifier: AGPL-3.0-or-later
"""Snaps 2D da planta (motor puro, sem Qt): final, meio, intersecao, perpendicular, centro e paralelo.
Coordenadas em metros do mundo; o raio de captura vem em px e converte por `metros_por_px`."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import NamedTuple

import numpy as np

from openbim_app.viewport import captura as _cap
from openbim_app.viewport.captura import RAIO_CAPTURA_PX
from openbim_app.viewport.captura_geometria import GeometriaCaptura

LETRAS = {"E": "final", "M": "meio", "I": "intersecao", "P": "perpendicular", "C": "centro", "L": "paralelo"}
_TIPO_CAPTURA = {"vertice": "final", "meio": "meio", "intersecao": "intersecao"}
_ORDEM = {"final": 0, "intersecao": 1, "meio": 2, "perpendicular": 3, "centro": 4, "paralelo": 5}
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
        if guid in ocultos or getattr(p, "eh_rodape", False):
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


def _centros(pecas: Mapping, ocultos) -> list:
    """Como `_segmentos`: usa o cache da camada quando houver."""
    if hasattr(pecas, "centros"):
        return pecas.centros(ocultos)
    from openbim_app.planta2d.leve import centros_de  # tardio: leve puxa a geometria
    esc = set(ocultos)
    return [c for g, p in pecas.items() if g not in esc for c in centros_de((*p.aneis, *getattr(p, "aneis_vista", ())))]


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


def _paralelos(seg, cursor, inicio, raio_m) -> list[tuple[tuple[float, float], tuple[float, float, float, float]]]:
    """Pontos na reta que passa por `inicio` paralela a algum segmento de `seg` (dentro de `raio_m`)."""
    ini = np.asarray(inicio, float)
    v = cursor - ini
    if float(np.hypot(v[0], v[1])) <= 1e-9 or not len(seg):
        return []
    # filtro barato por colunas (folga 1e-6 m): a conta exata abaixo so ve quem pode entrar no raio
    ax, ay, bx, by = seg.T
    abx, aby = bx - ax, by - ay
    seg = seg[np.abs(v[0] * aby - v[1] * abx) <= (raio_m + 1e-6) * np.sqrt(abx * abx + aby * aby)]
    a, b = seg[:, :2], seg[:, 2:]
    ab = b - a
    l2 = np.sum(ab * ab, axis=1)
    ok = l2 > 1e-12
    if not np.any(ok):
        return []
    seg_ok, ab_ok = seg[ok], ab[ok]
    u = ab_ok / np.sqrt(l2[ok])[:, None]
    d = u * np.where(u @ v >= 0.0, 1.0, -1.0)[:, None]
    t_proj = np.sum(v * d, axis=1)
    pes = ini + t_proj[:, None] * d
    dist = np.linalg.norm(cursor - pes, axis=1)
    sel = (t_proj > 1e-9) & (dist <= raio_m)
    if not np.any(sel):
        return []
    idxs = np.argsort(dist[sel], kind="stable")
    pes, seg_ok = pes[sel][idxs], seg_ok[sel][idxs]
    chave = np.round(pes / _TOL_COINCIDE)  # grade ortogonal: milhares de retas dao o mesmo pe; tira antes do laco
    primeiros = np.sort(np.unique(chave[:, 0] + 1j * chave[:, 1], return_index=True)[1])
    out = []
    for p, s in zip(pes[primeiros], seg_ok[primeiros]):
        pt = (float(p[0]), float(p[1]))
        if all(np.hypot(pt[0] - q[0], pt[1] - q[1]) >= _TOL_COINCIDE for q, _ in out):
            out.append((pt, tuple(float(x) for x in s)))
    return out


def _segmentos_perto(seg, cursor, raio_m) -> np.ndarray:
    """Descarta segmentos longe do cursor: nenhum vertice, meio, intersecao ou pe cai fora do raio."""
    ax, ay, bx, by = seg.T  # primeiro a caixa de cada segmento, bem mais barata que a distancia
    x, y, r = float(cursor[0]), float(cursor[1]), raio_m + 1e-9
    seg = seg[(np.minimum(ax, bx) <= x + r) & (np.maximum(ax, bx) >= x - r)
              & (np.minimum(ay, by) <= y + r) & (np.maximum(ay, by) >= y - r)]
    a, b = seg[:, :2], seg[:, 2:]
    ab = b - a
    l2 = np.sum(ab * ab, axis=1)
    t = np.sum((cursor - a) * ab, axis=1) / np.where(l2 > 1e-24, l2, 1.0)
    np.clip(t, 0.0, 1.0, out=t)
    dif = cursor - (a + t[:, None] * ab)
    return seg[np.sum(dif * dif, axis=1) <= raio_m * raio_m]


def candidatos(pecas, cursor, metros_por_px, inicio=None, ocultos=(), ativos=None, letra=None) -> list[Snap]:
    """Candidatos dentro do raio: final, intersecao, meio, perpendicular, centro e paralelo; empate pela menor dist_px."""
    ativos_set = None if ativos is None else frozenset(ativos)
    if ativos_set is not None and not ativos_set:
        return []
    seg_todos = _segmentos(pecas, ocultos)
    if not len(seg_todos):
        return []
    cur = np.asarray(cursor, float)
    mpp = float(metros_por_px)
    raio_m = RAIO_CAPTURA_PX * mpp
    seg = _segmentos_perto(seg_todos, cur, (RAIO_CAPTURA_PX + 1.0) * mpp + 1e-9)
    out = []
    if len(seg):
        if ativos_set is None or any(t in ativos_set for t in ("final", "intersecao", "meio")):
            a3 = np.zeros((len(seg), 2, 3))
            a3[:, 0, :2], a3[:, 1, :2] = seg[:, :2], seg[:, 2:]
            geo = GeometriaCaptura(a3.reshape(-1, 3), a3, (), ())
            res = _cap.candidatos(
                [geo], tuple(cur / mpp), ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), None,
                lambda p: np.asarray(p)[:, :2] / mpp, lambda p: np.ones(len(p), bool),
            )
            for c in res:
                tipo = _TIPO_CAPTURA.get(c.tipo)
                if tipo and (ativos_set is None or tipo in ativos_set):
                    out.append(Snap(tipo, (c.ponto[0], c.ponto[1]), c.dist_px))
        if inicio is not None and (ativos_set is None or "perpendicular" in ativos_set):
            for p in _perpendiculares(seg, cur, inicio, raio_m):
                dist_m = float(np.hypot(*(cur - p)))
                if letra != "P" and dist_m > raio_m:  # sem P digitado, pe longe do cursor nao puxa (PO, 22/12/2026)
                    continue
                if all(np.hypot(p[0] - s.ponto[0], p[1] - s.ponto[1]) >= _TOL_COINCIDE for s in out):
                    out.append(Snap("perpendicular", p, dist_m / mpp))
    if ativos_set is None or "centro" in ativos_set:
        x, y = float(cur[0]), float(cur[1])
        for cx, cy in _centros(pecas, ocultos):
            if abs(cx - x) > raio_m or abs(cy - y) > raio_m:
                continue
            dist_m = float(np.hypot(cur[0] - cx, cur[1] - cy))
            if dist_m <= raio_m and all(np.hypot(cx - s.ponto[0], cy - s.ponto[1]) >= _TOL_COINCIDE for s in out):
                out.append(Snap("centro", (cx, cy), dist_m / mpp))
    if inicio is not None and (ativos_set is None or "paralelo" in ativos_set):
        for p, _ref in _paralelos(seg_todos, cur, inicio, raio_m):
            if all(np.hypot(p[0] - s.ponto[0], p[1] - s.ponto[1]) >= _TOL_COINCIDE for s in out):
                out.append(Snap("paralelo", p, float(np.hypot(*(cur - p))) / mpp))
    out.sort(key=lambda s: (_ORDEM[s.tipo], s.dist_px))
    return out


def _alinhamentos(seg, pt, raio_m, *, finais=True, meios=True) -> tuple:
    """Fontes (final/meio) da guia vertical e da horizontal por `pt`, a qualquer distancia no outro eixo; None sem fonte."""
    partes = ([seg[:, :2], seg[:, 2:]] if finais else []) + ([(seg[:, :2] + seg[:, 2:]) / 2] if meios else [])
    if not partes or not len(seg):
        return None, None
    v = np.vstack(partes)
    d = np.abs(v - pt)
    out = []
    for eixo in (0, 1):
        ok = np.flatnonzero((d[:, eixo] <= raio_m) & (d[:, 1 - eixo] > _TOL_COINCIDE))
        if not len(ok):
            out.append(None)
            continue
        i = ok[np.lexsort((d[ok, 1 - eixo], np.round(d[ok, eixo], 6)))[0]]  # mais alinhada; empate: a mais perto
        out.append((float(v[i, 0]), float(v[i, 1])))
    return tuple(out)


def guias_alinhamento(pecas, cursor, metros_por_px, *, inicio=None, ocultos=(), snap=None) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Guias visuais de alinhamento: eixos H/V de vertices proximos e reta paralela do snap paralelo."""
    seg = _segmentos(pecas, ocultos)
    if not len(seg):
        return []
    cur = np.asarray(cursor, float)
    pt = np.asarray(snap.ponto if snap is not None else cur, float)
    raio_m = RAIO_CAPTURA_PX * float(metros_por_px)
    guias = []
    if inicio is not None and snap is not None and snap.tipo == "paralelo":
        guias.append(("paralelo", (float(inicio[0]), float(inicio[1]), float(snap.ponto[0]), float(snap.ponto[1]))))
        for p_par, ref in _paralelos(seg, cur, inicio, raio_m):
            if np.hypot(p_par[0] - snap.ponto[0], p_par[1] - snap.ponto[1]) < _TOL_COINCIDE:
                guias.append(("paralelo", ref))
                break
    fonte_v, fonte_h = _alinhamentos(seg, pt, raio_m)
    if fonte_v is not None:
        guias.append(("alinhamento", (*fonte_v, fonte_v[0], float(pt[1]))))
    if fonte_h is not None:
        guias.append(("alinhamento", (*fonte_h, float(pt[0]), fonte_h[1])))
    return guias


class SnapsPlanta:
    def __init__(self, pecas: Mapping, ocultos: Iterable = (), ativos: Iterable[str] | None = None):
        self.pecas = pecas
        self.ocultos = set(ocultos)
        self.ativos = None if ativos is None else set(ativos)
        self.letra: str | None = None

    def definir_letra(self, letra) -> bool:
        letra = str(letra).upper()
        if letra not in LETRAS:
            return False
        self.letra = letra
        return True

    def limpar_letra(self) -> None:
        self.letra = None

    def rastrear(self, snap, cursor, metros_por_px, inicio=None):
        """Rastreamento a distancia: sem snap de objeto, alinha H/V a finais/meios (as duas guias = intersecao)."""
        ativos = self.ativos or ()
        if "alinhamento" not in ativos or self.letra or (snap is not None and snap.tipo != "paralelo"):
            return snap
        cur = np.asarray(cursor, float)
        raio_m = RAIO_CAPTURA_PX * float(metros_por_px)
        v, h = _alinhamentos(_segmentos(self.pecas, self.ocultos), cur, raio_m,
                             finais="final" in ativos, meios="meio" in ativos)
        if snap is None:
            if v is None and h is None:
                return None
            p = (float(cur[0]) if v is None else v[0], float(cur[1]) if h is None else h[1])
        else:  # paralelo: onde a reta inicio->ponto cruza a guia
            ini = np.asarray(inicio, float)
            d = np.asarray(snap.ponto, float) - ini
            cruzes = [ini + d * ((fonte[e] - ini[e]) / d[e])
                      for e, fonte in enumerate((v, h)) if fonte is not None and abs(d[e]) > _TOL_COINCIDE]
            cruzes = [c for c in cruzes if np.linalg.norm(c - cur) <= raio_m]
            if not cruzes:
                return snap
            c = min(cruzes, key=lambda c: np.linalg.norm(c - cur))
            p = (float(c[0]), float(c[1]))
        dist_px = float(np.hypot(cur[0] - p[0], cur[1] - p[1])) / float(metros_por_px)
        return Snap("alinhamento" if snap is None else "paralelo", p, dist_px)

    def resolver(self, cursor, metros_por_px, *, inicio=None, shift=False) -> Resultado:
        ativos = (LETRAS[self.letra],) if self.letra else self.ativos
        cands = candidatos(self.pecas, cursor, metros_por_px, inicio, self.ocultos, ativos=ativos, letra=self.letra)
        if self.letra and not cands:
            return Resultado(None, None, True)
        snap = self.rastrear(cands[0] if cands else None, cursor, metros_por_px, inicio)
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
