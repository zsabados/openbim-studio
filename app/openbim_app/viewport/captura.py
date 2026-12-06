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
MAX_PROJETAR: int = 4096

_TOL_DEDUP: float = 1e-4
_TOL_INTERIOR: float = 1e-6
_MAX_VISIVEIS: int = 16
_MAX_ARESTAS_INTERSECAO: int = 200
_PASSOS_RECORTE_CAMERA: int = 18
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
    """Projeta `pontos` em lotes de ate `MAX_PROJETAR` pontos, preservando a ordem."""
    n = len(pontos)
    if n == 0:
        return np.empty((0, 2), dtype=np.float64)
    if n <= MAX_PROJETAR:
        return np.asarray(projetar(pontos), dtype=np.float64).reshape(-1, 2)
    lotes = [
        np.asarray(projetar(pontos[i : i + MAX_PROJETAR]), dtype=np.float64).reshape(-1, 2)
        for i in range(0, n, MAX_PROJETAR)
    ]
    return np.vstack(lotes)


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


def _dist_seg_2d_lote(
    p: np.ndarray, a: np.ndarray, b: np.ndarray
) -> np.ndarray:
    """Distancia 2D do ponto `p` a cada segmento (N, 2) definido por `a` e `b`."""
    ab = b - a
    l2 = np.sum(ab * ab, axis=1)
    t = np.zeros(len(ab), dtype=np.float64)
    valido = l2 >= 1e-12
    t[valido] = np.clip(
        np.sum((p - a[valido]) * ab[valido], axis=1) / l2[valido], 0.0, 1.0
    )
    return np.linalg.norm(p - (a + t[:, None] * ab), axis=1)


def _recortar_projetar_arestas(
    arestas: np.ndarray,
    projetar: Callable[[np.ndarray], np.ndarray],
) -> tuple[np.ndarray, np.ndarray]:
    """Projeta extremos e recorta por busca binaria arestas com uma ponta atras da camera."""
    proj_extremos = _projetar_seguro(arestas.reshape(-1, 3), projetar).reshape(-1, 2, 2)
    fin = np.all(np.isfinite(proj_extremos), axis=2)

    misto = fin[:, 0] ^ fin[:, 1]
    if np.any(misto):
        idx_misto = np.flatnonzero(misto)
        a_vis = np.where(fin[idx_misto, 0:1], arestas[idx_misto, 0], arestas[idx_misto, 1])
        b_nan = np.where(fin[idx_misto, 0:1], arestas[idx_misto, 1], arestas[idx_misto, 0])
        t_lo = np.zeros(len(idx_misto), dtype=np.float64)
        t_hi = np.ones(len(idx_misto), dtype=np.float64)
        for _ in range(_PASSOS_RECORTE_CAMERA):
            t_mid = 0.5 * (t_lo + t_hi)
            pts_mid = a_vis + t_mid[:, None] * (b_nan - a_vis)
            proj_mid = _projetar_seguro(pts_mid, projetar)
            ok_mid = np.all(np.isfinite(proj_mid), axis=1)
            t_lo = np.where(ok_mid, t_mid, t_lo)
            t_hi = np.where(ok_mid, t_hi, t_mid)
        pts_clip = a_vis + t_lo[:, None] * (b_nan - a_vis)
        proj_clip = _projetar_seguro(pts_clip, projetar)
        subst_0 = ~fin[idx_misto, 0]
        proj_extremos[idx_misto[subst_0], 0] = proj_clip[subst_0]
        proj_extremos[idx_misto[~subst_0], 1] = proj_clip[~subst_0]

    vis_mask = np.all(np.isfinite(proj_extremos), axis=(1, 2))
    return arestas[vis_mask], proj_extremos[vis_mask]


def _intersecao_segmentos_lote(
    a1: np.ndarray, b1: np.ndarray, a2: np.ndarray, b2: np.ndarray
) -> np.ndarray:
    """Pontos medios das intersecoes validas (distancia <= TOL_INTERSECAO e um interior)."""
    u = b1 - a1
    v = b2 - a2
    a = np.sum(u * u, axis=1)
    c = np.sum(v * v, axis=1)
    b = np.sum(u * v, axis=1)
    denom = a * c - b * b

    valido = (a >= 1e-24) & (c >= 1e-24) & (denom > 1e-12 * a * c)
    if not np.any(valido):
        return np.empty((0, 3), dtype=np.float64)

    a1, u = a1[valido], u[valido]
    a2, v = a2[valido], v[valido]
    a, b, c, denom = a[valido], b[valido], c[valido], denom[valido]

    w0 = a1 - a2
    d = np.sum(u * w0, axis=1)
    e = np.sum(v * w0, axis=1)

    t = (b * e - c * d) / denom
    s = (a * e - b * d) / denom

    fora = (t < 0.0) | (t > 1.0) | (s < 0.0) | (s > 1.0)
    if np.any(fora):
        tf, sf = t[fora], s[fora]
        af, bf, cf, df, ef = a[fora], b[fora], c[fora], d[fora], e[fora]
        a1f, u_f, a2f, v_f = a1[fora], u[fora], a2[fora], v[fora]

        t_a = np.where(tf < 0.0, 0.0, 1.0)
        s_a = np.clip(np.where(tf < 0.0, ef, ef + bf) / cf, 0.0, 1.0)
        diff_a = (a1f + t_a[:, None] * u_f) - (a2f + s_a[:, None] * v_f)
        d2_a = np.where((tf < 0.0) | (tf > 1.0), np.sum(diff_a * diff_a, axis=1), np.inf)

        s_b = np.where(sf < 0.0, 0.0, 1.0)
        t_b = np.clip(np.where(sf < 0.0, -df, -df + bf) / af, 0.0, 1.0)
        diff_b = (a1f + t_b[:, None] * u_f) - (a2f + s_b[:, None] * v_f)
        d2_b = np.where((sf < 0.0) | (sf > 1.0), np.sum(diff_b * diff_b, axis=1), np.inf)

        usa_a = d2_a <= d2_b
        t[fora] = np.where(usa_a, t_a, t_b)
        s[fora] = np.where(usa_a, s_a, s_b)

    interior_1 = (_TOL_INTERIOR < t) & (t < 1.0 - _TOL_INTERIOR)
    interior_2 = (_TOL_INTERIOR < s) & (s < 1.0 - _TOL_INTERIOR)
    ok_int = interior_1 | interior_2
    if not np.any(ok_int):
        return np.empty((0, 3), dtype=np.float64)

    p1 = a1[ok_int] + t[ok_int, None] * u[ok_int]
    p2 = a2[ok_int] + s[ok_int, None] * v[ok_int]
    ok_tol = np.linalg.norm(p1 - p2, axis=1) <= TOL_INTERSECAO
    if not np.any(ok_tol):
        return np.empty((0, 3), dtype=np.float64)
    return 0.5 * (p1[ok_tol] + p2[ok_tol])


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


def _adicionar_intersecoes_lote(
    saida: list[Captura],
    pontos: np.ndarray,
    cursor: np.ndarray,
    projetar: Callable[[np.ndarray], np.ndarray],
    raio_px: float,
) -> None:
    """Projeta, filtra por raio_px e colapsa intersecoes coincidentes antes de montar Captura."""
    proj = _projetar_seguro(pontos, projetar)
    validos = np.all(np.isfinite(proj), axis=1)
    if not np.any(validos):
        return
    pts_v = pontos[validos]
    dists = np.linalg.norm(proj[validos] - cursor, axis=1)
    dentro = dists <= raio_px
    if not np.any(dentro):
        return
    pts_f = pts_v[dentro]
    dists_f = dists[dentro]
    ordem = np.argsort(dists_f, kind="mergesort")
    pts_ord = pts_f[ordem]
    dists_ord = dists_f[ordem]

    ativos = np.ones(len(pts_ord), dtype=bool)
    aceitas = 0
    for i in range(len(pts_ord)):
        if not ativos[i]:
            continue
        p = pts_ord[i]
        saida.append(Captura(tipo="intersecao", ponto=_tupla3(p), dist_px=float(dists_ord[i])))
        aceitas += 1
        if aceitas == _MAX_VISIVEIS:
            break
        rest = np.flatnonzero(ativos[i + 1 :]) + (i + 1)
        if len(rest) == 0:
            break
        perto = np.sum((pts_ord[rest] - p) ** 2, axis=1) < 1e-12
        ativos[rest[perto]] = False


def _coletar_intersecoes(
    saida: list[Captura],
    todas_arestas: np.ndarray,
    cursor: np.ndarray,
    projetar: Callable[[np.ndarray], np.ndarray],
    raio_px: float,
) -> None:
    """Coleta intersecoes entre arestas visiveis perto do cursor (limite de _MAX_ARESTAS_INTERSECAO)."""
    if len(todas_arestas) < 2:
        return
    segs_vis, p2d = _recortar_projetar_arestas(todas_arestas, projetar)
    if len(segs_vis) < 2:
        return

    margem = raio_px + 1.0
    dists_2d = _dist_seg_2d_lote(cursor, p2d[:, 0], p2d[:, 1])
    idx_perto = np.flatnonzero(dists_2d <= margem)
    if len(idx_perto) < 2:
        return

    # Limita ao teto de candidatas mais proximas do cursor em px para manter custo O(1) em cenas densas.
    if len(idx_perto) > _MAX_ARESTAS_INTERSECAO:
        ordem = np.argpartition(dists_2d[idx_perto], _MAX_ARESTAS_INTERSECAO)[
            :_MAX_ARESTAS_INTERSECAO
        ]
        idx_perto = idx_perto[ordem]

    arr_cand = segs_vis[idx_perto]
    p2d_cand = p2d[idx_perto]

    min2 = p2d_cand.min(axis=1) - margem
    max2 = p2d_cand.max(axis=1) + margem
    min3 = arr_cand.min(axis=1) - TOL_INTERSECAO
    max3 = arr_cand.max(axis=1) + TOL_INTERSECAO

    ii, jj = np.triu_indices(len(arr_cand), k=1)
    sobrepoe_2d = np.all((max2[ii] >= min2[jj]) & (max2[jj] >= min2[ii]), axis=1)
    sobrepoe_3d = np.all((max3[ii] >= min3[jj]) & (max3[jj] >= min3[ii]), axis=1)
    pares = sobrepoe_2d & sobrepoe_3d
    if not np.any(pares):
        return

    ii, jj = ii[pares], jj[pares]
    pts_inter = _intersecao_segmentos_lote(
        arr_cand[ii, 0], arr_cand[ii, 1], arr_cand[jj, 0], arr_cand[jj, 1]
    )
    if len(pts_inter) > 0:
        _adicionar_intersecoes_lote(saida, pts_inter, cursor, projetar, raio_px)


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
