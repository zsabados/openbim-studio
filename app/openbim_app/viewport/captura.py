# SPDX-License-Identifier: AGPL-3.0-or-later
"""Escolha e filtragem de pontos de captura (snap 3D) na viewport."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import math

import numpy as np

from openbim_app.viewport.captura_geometria import GeometriaCaptura

RAIO_CAPTURA_PX: int = 10
TOL_INTERSECAO: float = 1e-4

_TOL_DEDUP: float = 1e-4
_TOL_INTERIOR: float = 1e-6
_MAX_VISIVEIS: int = 16
_COS_PARALELO_EIXO: float = 0.98

_PRIORIDADE: dict[str, int] = {
    "vertice": 0,
    "intersecao": 1,
    "meio": 2,
    "centro": 3,
    "aresta": 4,
    "face": 5,
}


@dataclass(frozen=True)
class Captura:
    """Candidato de captura 3D com tipo, coordenada local e distancia na tela."""

    tipo: str
    ponto: tuple[float, float, float]
    dist_px: float


def _tupla3(p: np.ndarray) -> tuple[float, float, float]:
    return (float(p[0]), float(p[1]), float(p[2]))


def _projetar_seguro(
    pontos: np.ndarray, projetar: Callable[[np.ndarray], np.ndarray]
) -> np.ndarray:
    if len(pontos) == 0:
        return np.empty((0, 2), dtype=np.float64)
    return np.asarray(projetar(pontos), dtype=np.float64).reshape(-1, 2)


def _dist_seg_2d(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    ab = b - a
    l2 = float(np.dot(ab, ab))
    if l2 < 1e-12:
        return float(np.linalg.norm(p - a))
    t = max(0.0, min(1.0, float(np.dot(p - a, ab)) / l2))
    return float(np.linalg.norm(p - (a + t * ab)))


def _mais_perto_seg_raio(
    arestas: np.ndarray, origem: np.ndarray, direcao: np.ndarray
) -> np.ndarray:
    """Retorna o ponto de cada segmento (M, 2, 3) mais proximo da reta do raio."""
    a = arestas[:, 0]
    u = arestas[:, 1] - a
    w0 = a - origem
    uu = np.sum(u * u, axis=1)
    ud = u @ direcao
    uw = np.sum(u * w0, axis=1)
    dw = w0 @ direcao
    denom = uu - ud * ud

    t = np.zeros(len(arestas), dtype=np.float64)
    valido = (uu > 1e-24) & (denom > 1e-18 * uu)
    t[valido] = (ud[valido] * dw[valido] - uw[valido]) / denom[valido]

    paralelo = (uu > 1e-24) & ~valido
    t[paralelo] = -uw[paralelo] / uu[paralelo]

    t = np.clip(t, 0.0, 1.0)
    return a + t[:, None] * u


def _intersecao_segmentos(
    a1: np.ndarray, b1: np.ndarray, a2: np.ndarray, b2: np.ndarray
) -> np.ndarray | None:
    """Ponto medio dos pontos mais proximos se distarem <= TOL_INTERSECAO e um for interior."""
    u = b1 - a1
    v = b2 - a2
    a = float(np.dot(u, u))
    c = float(np.dot(v, v))
    if a < 1e-24 or c < 1e-24:
        return None

    b = float(np.dot(u, v))
    denom = a * c - b * b
    if denom <= 1e-12 * a * c:
        return None

    w0 = a1 - a2
    d = float(np.dot(u, w0))
    e = float(np.dot(v, w0))

    t = (b * e - c * d) / denom
    s = (a * e - b * d) / denom

    if t < 0.0 or t > 1.0 or s < 0.0 or s > 1.0:
        candidatos_ts: list[tuple[float, float]] = []
        if t < 0.0:
            candidatos_ts.append((0.0, max(0.0, min(1.0, e / c))))
        elif t > 1.0:
            candidatos_ts.append((1.0, max(0.0, min(1.0, (e + b) / c))))
        if s < 0.0:
            candidatos_ts.append((max(0.0, min(1.0, -d / a)), 0.0))
        elif s > 1.0:
            candidatos_ts.append((max(0.0, min(1.0, (-d + b) / a)), 1.0))

        melhor_d2 = math.inf
        for tc, sc in candidatos_ts:
            diff = (a1 + tc * u) - (a2 + sc * v)
            d2 = float(np.dot(diff, diff))
            if d2 < melhor_d2:
                melhor_d2 = d2
                t, s = tc, sc

    interior_1 = _TOL_INTERIOR < t < 1.0 - _TOL_INTERIOR
    interior_2 = _TOL_INTERIOR < s < 1.0 - _TOL_INTERIOR
    if not (interior_1 or interior_2):
        return None

    p1 = a1 + t * u
    p2 = a2 + s * v
    if float(np.linalg.norm(p1 - p2)) > TOL_INTERSECAO:
        return None
    return 0.5 * (p1 + p2)


def _adicionar_lote(
    saida: list[Captura],
    tipo: str,
    pontos: np.ndarray,
    cursor: np.ndarray,
    projetar: Callable[[np.ndarray], np.ndarray],
    raio_px: float,
) -> None:
    if len(pontos) == 0:
        return
    proj = _projetar_seguro(pontos, projetar)
    validos = np.all(np.isfinite(proj), axis=1)
    if not np.any(validos):
        return
    dists = np.linalg.norm(proj[validos] - cursor, axis=1)
    indices = np.flatnonzero(validos)[dists <= raio_px]
    dists_filtradas = dists[dists <= raio_px]
    for idx, dist in zip(indices, dists_filtradas):
        saida.append(Captura(tipo=tipo, ponto=_tupla3(pontos[idx]), dist_px=float(dist)))


def _coletar_centros(
    saida: list[Captura],
    geoms: Sequence[GeometriaCaptura],
    cursor: np.ndarray,
    projetar: Callable[[np.ndarray], np.ndarray],
    raio_px: float,
) -> None:
    centros_faces: list[np.ndarray] = []
    for g in geoms:
        for face in g.faces:
            centros_faces.append(np.asarray(face.centroide, dtype=np.float64))
        for arco in g.arcos:
            centro = np.asarray(arco.centro, dtype=np.float64)
            proj_c = _projetar_seguro(centro.reshape(1, 3), projetar)[0]
            if not np.all(np.isfinite(proj_c)):
                continue
            dist_c = float(np.linalg.norm(proj_c - cursor))
            ativo = dist_c <= raio_px
            if not ativo and len(arco.segmentos) > 0:
                segs = np.asarray(arco.segmentos, dtype=np.float64).reshape(-1, 2, 3)
                pts_seg = segs.reshape(-1, 3)
                proj_seg = _projetar_seguro(pts_seg, projetar).reshape(-1, 2, 2)
                for a2, b2 in proj_seg:
                    if np.all(np.isfinite(a2)) and np.all(np.isfinite(b2)):
                        if _dist_seg_2d(cursor, a2, b2) <= raio_px:
                            ativo = True
                            break
            if ativo:
                saida.append(Captura(tipo="centro", ponto=_tupla3(centro), dist_px=dist_c))

    if centros_faces:
        _adicionar_lote(
            saida, "centro", np.asarray(centros_faces, dtype=np.float64), cursor, projetar, raio_px
        )


def _coletar_intersecoes(
    saida: list[Captura],
    todas_arestas: np.ndarray,
    cursor: np.ndarray,
    projetar: Callable[[np.ndarray], np.ndarray],
    raio_px: float,
) -> None:
    if len(todas_arestas) < 2:
        return
    proj_extremos = _projetar_seguro(todas_arestas.reshape(-1, 3), projetar).reshape(-1, 2, 2)
    candidatas: list[np.ndarray] = []
    margem = raio_px + 1.0
    for seg, (a2, b2) in zip(todas_arestas, proj_extremos):
        fin_a = bool(np.all(np.isfinite(a2)))
        fin_b = bool(np.all(np.isfinite(b2)))
        if not fin_a and not fin_b:
            continue
        if (not fin_a or not fin_b) or _dist_seg_2d(cursor, a2, b2) <= margem:
            candidatas.append(seg)

    n = len(candidatas)
    if n < 2:
        return

    arr_cand = np.asarray(candidatas, dtype=np.float64)
    mins = arr_cand.min(axis=1) - TOL_INTERSECAO
    maxs = arr_cand.max(axis=1) + TOL_INTERSECAO

    pts_inter: list[np.ndarray] = []
    for i in range(n):
        a1, b1 = arr_cand[i, 0], arr_cand[i, 1]
        min_i, max_i = mins[i], maxs[i]
        for j in range(i + 1, n):
            if np.any(maxs[j] < min_i) or np.any(mins[j] > max_i):
                continue
            p = _intersecao_segmentos(a1, b1, arr_cand[j, 0], arr_cand[j, 1])
            if p is not None:
                pts_inter.append(p)

    if pts_inter:
        _adicionar_lote(
            saida, "intersecao", np.asarray(pts_inter, dtype=np.float64), cursor, projetar, raio_px
        )


def candidatos(
    geoms: Sequence[GeometriaCaptura],
    cursor_px: tuple[float, float],
    raio_cursor: tuple[Sequence[float], Sequence[float]],
    ponto_face: Sequence[float] | None,
    projetar: Callable[[np.ndarray], np.ndarray],
    visiveis: Callable[[np.ndarray], Sequence[bool]],
    raio_px: float = RAIO_CAPTURA_PX,
) -> list[Captura]:
    """Retorna a pilha ordenada e visivel de candidatos dentro do raio de captura."""
    cursor = np.asarray(cursor_px, dtype=np.float64)
    origem = np.asarray(raio_cursor[0], dtype=np.float64)
    direcao = np.asarray(raio_cursor[1], dtype=np.float64)
    norma_d = float(np.linalg.norm(direcao))
    if norma_d > 0.0:
        direcao = direcao / norma_d

    brutos: list[Captura] = []

    lista_vertices = [
        np.asarray(g.vertices, dtype=np.float64) for g in geoms if len(g.vertices) > 0
    ]
    if lista_vertices:
        _adicionar_lote(brutos, "vertice", np.vstack(lista_vertices), cursor, projetar, raio_px)

    lista_arestas = [
        np.asarray(g.arestas, dtype=np.float64) for g in geoms if len(g.arestas) > 0
    ]
    if lista_arestas:
        todas_arestas = np.vstack(lista_arestas)
        meios = todas_arestas.mean(axis=1)
        _adicionar_lote(brutos, "meio", meios, cursor, projetar, raio_px)

        pts_aresta = _mais_perto_seg_raio(todas_arestas, origem, direcao)
        _adicionar_lote(brutos, "aresta", pts_aresta, cursor, projetar, raio_px)

        _coletar_intersecoes(brutos, todas_arestas, cursor, projetar, raio_px)

    _coletar_centros(brutos, geoms, cursor, projetar, raio_px)

    if ponto_face is not None:
        pf = np.asarray(ponto_face, dtype=np.float64).reshape(1, 3)
        _adicionar_lote(brutos, "face", pf, cursor, projetar, raio_px)

    if not brutos:
        return []

    brutos.sort(key=lambda c: (_PRIORIDADE[c.tipo], c.dist_px))

    dedup: list[Captura] = []
    aceitos_pts: list[np.ndarray] = []
    for cand in brutos:
        p = np.asarray(cand.ponto, dtype=np.float64)
        if any(float(np.linalg.norm(p - q)) < _TOL_DEDUP for q in aceitos_pts):
            continue
        dedup.append(cand)
        aceitos_pts.append(p)
        if len(dedup) == _MAX_VISIVEIS:
            break

    pts_vis = np.asarray([c.ponto for c in dedup], dtype=np.float64)
    mascara = visiveis(pts_vis)
    return [c for c, vis in zip(dedup, mascara) if vis]


def proximo_indice(
    indice: int, pilha_antiga: Sequence[Captura], pilha_nova: Sequence[Captura]
) -> int:
    """Avanca na pilha (Tab) ou zera o indice se a lista de pontos mudou."""
    if not pilha_nova or len(pilha_antiga) != len(pilha_nova):
        return 0
    for a, b in zip(pilha_antiga, pilha_nova):
        if a.tipo != b.tipo:
            return 0
        if float(np.linalg.norm(np.subtract(a.ponto, b.ponto))) > 1e-9:
            return 0
    return (indice + 1) % len(pilha_nova)


def escolher_eixo(
    p0: Sequence[float],
    cursor_px: tuple[float, float],
    projetar: Callable[[np.ndarray], np.ndarray],
) -> int:
    """Escolhe o eixo X, Y ou Z cuja projecao na tela mais se alinha ao cursor."""
    p0_arr = np.asarray(p0, dtype=np.float64)
    cursor = np.asarray(cursor_px, dtype=np.float64)
    base = _projetar_seguro(p0_arr.reshape(1, 3), projetar)[0]
    if not np.all(np.isfinite(base)):
        return 0
    v_cursor = cursor - base
    norma_c = float(np.linalg.norm(v_cursor))
    if norma_c < 1e-12:
        return 0
    u_cursor = v_cursor / norma_c

    melhor_eixo = 0
    melhor_alinhamento = -1.0
    for eixo in range(3):
        delta = np.zeros(3, dtype=np.float64)
        delta[eixo] = 0.5
        proj_d = _projetar_seguro((p0_arr + delta).reshape(1, 3), projetar)[0]
        if not np.all(np.isfinite(proj_d)):
            proj_d = _projetar_seguro((p0_arr - delta).reshape(1, 3), projetar)[0]
        if not np.all(np.isfinite(proj_d)):
            continue
        v_eixo = proj_d - base
        norma_e = float(np.linalg.norm(v_eixo))
        if norma_e < 1e-12:
            continue
        alinhamento = abs(float(np.dot(v_eixo / norma_e, u_cursor)))
        if alinhamento > melhor_alinhamento:
            melhor_alinhamento = alinhamento
            melhor_eixo = eixo
    return melhor_eixo


def ponto_travado(
    p0: Sequence[float],
    eixo: int,
    captura_ou_none: Captura | None,
    raio_cursor: tuple[Sequence[float], Sequence[float]],
) -> tuple[float, float, float] | None:
    """Projeta a captura ou o raio do cursor na reta do eixo que passa por p0."""
    p0_arr = np.asarray(p0, dtype=np.float64)
    e = np.zeros(3, dtype=np.float64)
    e[eixo] = 1.0

    if captura_ou_none is not None:
        c = np.asarray(captura_ou_none.ponto, dtype=np.float64)
        s = float(np.dot(c - p0_arr, e))
        return _tupla3(p0_arr + s * e)

    o = np.asarray(raio_cursor[0], dtype=np.float64)
    d = np.asarray(raio_cursor[1], dtype=np.float64)
    norma_d = float(np.linalg.norm(d))
    if norma_d < 1e-12:
        return None
    d = d / norma_d

    b = float(np.dot(e, d))
    if abs(b) > _COS_PARALELO_EIXO:
        return None

    w0 = p0_arr - o
    s = (b * float(np.dot(d, w0)) - float(np.dot(e, w0))) / (1.0 - b * b)
    return _tupla3(p0_arr + s * e)
