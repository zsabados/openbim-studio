# SPDX-License-Identifier: AGPL-3.0-or-later
"""Analise geometrica de uma peca para primitivas de captura (snap 3D)."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
import math

import numpy as np

MAX_TRIANGULOS_CAPTURA: int = 200_000
ANGULO_VIVO: float = 30.0

_GRADE_SOLDA: float = 1e-5
_AREA_MINIMA: float = 1e-12
_ANGULO_COLINEAR: float = 0.5
_ANGULO_ARCO_MIN: float = 0.5
_ANGULO_ARCO_MAX: float = 45.0
_TOL_COMPRIMENTO_ARCO: float = 0.01
_TOL_GIRO_ARCO: float = 1.0
_TOL_PLANO_ARCO: float = 1e-4
_ANGULO_FACE_PLANA: float = 0.5
_DIST_FACE_PLANA: float = 1e-4


@dataclass(frozen=True)
class ArcoCaptura:
    """Arco ou circulo fechado detectado em uma cadeia de arestas vivas."""

    centro: np.ndarray
    raio: float
    normal: np.ndarray
    segmentos: np.ndarray


@dataclass(frozen=True)
class FaceCaptura:
    """Face continua ligada por arestas nao vivas."""

    centroide: np.ndarray
    triangulos: np.ndarray


@dataclass(frozen=True)
class GeometriaCaptura:
    """Primitivas de captura extraidas de uma malha triangular."""

    vertices: np.ndarray
    arestas: np.ndarray
    arcos: tuple[ArcoCaptura, ...]
    faces: tuple[FaceCaptura, ...]
    grande_demais: bool = False


def _resultado_vazio(*, grande_demais: bool = False) -> GeometriaCaptura:
    return GeometriaCaptura(
        vertices=np.empty((0, 3), dtype=np.float64),
        arestas=np.empty((0, 2, 3), dtype=np.float64),
        arcos=(),
        faces=(),
        grande_demais=grande_demais,
    )


def _soldar_vertices(
    pontos: np.ndarray, triangulos: np.ndarray, mascara_finitos: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Unifica vertices finitos coincidentes na grade de 1e-5 m."""
    idx_finitos = np.flatnonzero(mascara_finitos)
    pts_finitos = pontos[idx_finitos]
    chaves = np.round(pts_finitos / _GRADE_SOLDA).astype(np.int64)
    _, primeiros, inverso = np.unique(chaves, axis=0, return_index=True, return_inverse=True)
    mapa = np.empty(len(pontos), dtype=np.int64)
    mapa[idx_finitos] = inverso
    return pts_finitos[primeiros], mapa[triangulos]


def _extrair_arestas(
    tri_validos: np.ndarray, normais: np.ndarray
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Classifica arestas em vivas (par de vertices) e nao vivas (par de triangulos)."""
    m = len(tri_validos)
    arestas_brutas = np.vstack([tri_validos[:, [0, 1]], tri_validos[:, [1, 2]], tri_validos[:, [2, 0]]])
    arestas_brutas.sort(axis=1)
    tri_ids = np.tile(np.arange(m, dtype=np.int64), 3)

    chaves = (arestas_brutas[:, 0].astype(np.uint64) << 32) | arestas_brutas[:, 1].astype(np.uint64)
    ordem = np.argsort(chaves, kind="mergesort")
    chaves_ord = chaves[ordem]
    arestas_ord = arestas_brutas[ordem]
    tri_ord = tri_ids[ordem]

    quebras = np.flatnonzero(chaves_ord[1:] != chaves_ord[:-1]) + 1
    inicios = np.concatenate(([0], quebras))
    fins = np.concatenate((quebras, [len(chaves_ord)]))
    contagens = fins - inicios

    cos_vivo = math.cos(math.radians(ANGULO_VIVO))
    vivas: list[tuple[int, int]] = []
    pares_nao_vivos: list[tuple[int, int]] = []

    for idx in np.flatnonzero(contagens != 2):
        s = inicios[idx]
        vivas.append((int(arestas_ord[s, 0]), int(arestas_ord[s, 1])))

    internas = np.flatnonzero(contagens == 2)
    if len(internas) > 0:
        s_int = inicios[internas]
        t0, t1 = tri_ord[s_int], tri_ord[s_int + 1]
        eh_viva = np.sum(normais[t0] * normais[t1], axis=1) < cos_vivo
        for k, idx in enumerate(internas):
            if eh_viva[k]:
                s = inicios[idx]
                vivas.append((int(arestas_ord[s, 0]), int(arestas_ord[s, 1])))
            else:
                pares_nao_vivos.append((int(t0[k]), int(t1[k])))

    return vivas, pares_nao_vivos


def _eh_colinear(pts: np.ndarray, a: int, v: int, b: int, cos_lim: float) -> bool:
    d1, d2 = pts[v] - pts[a], pts[b] - pts[v]
    n1, n2 = float(np.linalg.norm(d1)), float(np.linalg.norm(d2))
    if n1 < 1e-12 or n2 < 1e-12:
        return False
    return float(np.dot(d1, d2)) / (n1 * n2) > cos_lim


def _juntar_arestas_colineares(
    pts: np.ndarray, arestas_vivas: list[tuple[int, int]]
) -> tuple[list[tuple[int, int]], dict[int, list[int]]]:
    """Junta cadeias colineares de arestas vivas cujo vertice interno tem grau 2."""
    adj: dict[int, list[int]] = defaultdict(list)
    for u, v in arestas_vivas:
        adj[u].append(v)
        adj[v].append(u)

    cos_col = math.cos(math.radians(_ANGULO_COLINEAR))
    cantos = {v for v, viz in adj.items() if len(viz) != 2 or not _eh_colinear(pts, viz[0], v, viz[1], cos_col)}

    visitadas: set[tuple[int, int]] = set()
    juntadas: list[tuple[int, int]] = []
    chave = lambda a, b: (a, b) if a < b else (b, a)

    for u in cantos:
        for w in adj[u]:
            if chave(u, w) in visitadas:
                continue
            visitadas.add(chave(u, w))
            ant, atual = u, w
            while atual not in cantos:
                viz = adj[atual]
                prox = viz[0] if viz[1] == ant else viz[1]
                visitadas.add(chave(atual, prox))
                ant, atual = atual, prox
            if u != atual:
                juntadas.append((u, atual))

    for u, viz in adj.items():
        if len(viz) != 2 or chave(u, viz[0]) in visitadas:
            continue
        ciclo = [u]
        visitadas.add(chave(u, viz[0]))
        ant, atual = u, viz[0]
        while atual != u:
            ciclo.append(atual)
            v_viz = adj[atual]
            prox = v_viz[0] if v_viz[1] == ant else v_viz[1]
            visitadas.add(chave(atual, prox))
            ant, atual = atual, prox
        n_c = len(ciclo)
        if n_c >= 3:
            p0, p1, p2 = ciclo[0], ciclo[n_c // 3], ciclo[(2 * n_c) // 3]
            juntadas.extend([(p0, p1), (p1, p2), (p2, p0)])

    adj_juntada: dict[int, list[int]] = defaultdict(list)
    for u, v in juntadas:
        adj_juntada[u].append(v)
        adj_juntada[v].append(u)
    return juntadas, adj_juntada


def _extrair_vertices_captura(pts: np.ndarray, adj_juntada: dict[int, list[int]]) -> np.ndarray:
    """Seleciona vertices com grau != 2 ou mudanca de direcao > ANGULO_VIVO."""
    cos_vivo = math.cos(math.radians(ANGULO_VIVO))
    indices: list[int] = []
    for v, viz in adj_juntada.items():
        if len(viz) != 2:
            indices.append(v)
            continue
        d1, d2 = pts[v] - pts[viz[0]], pts[viz[1]] - pts[v]
        n1, n2 = float(np.linalg.norm(d1)), float(np.linalg.norm(d2))
        if n1 < 1e-12 or n2 < 1e-12 or float(np.dot(d1, d2)) / (n1 * n2) < cos_vivo:
            indices.append(v)
    return pts[np.asarray(indices, dtype=np.int64)] if indices else np.empty((0, 3), dtype=np.float64)


def _ajustar_circulo_3_pontos(
    a: np.ndarray, b: np.ndarray, c: np.ndarray
) -> tuple[np.ndarray, float, np.ndarray] | None:
    """Calcula centro, raio e normal unitaria do circulo que passa por a, b, c."""
    va, vb = b - a, c - a
    cruz = np.cross(va, vb)
    norma_cruz = float(np.linalg.norm(cruz))
    denom = 2.0 * norma_cruz * norma_cruz
    if denom < 1e-24:
        return None
    centro = a + (
        float(np.dot(vb, vb)) * np.cross(cruz, va) + float(np.dot(va, va)) * np.cross(vb, cruz)
    ) / denom
    return centro, float(np.linalg.norm(a - centro)), cruz / norma_cruz


def _validar_arco(pts: np.ndarray, cadeia: list[int], fechada: bool) -> ArcoCaptura | None:
    """Valida se uma cadeia de vertices forma um arco ou circulo."""
    n_seg = len(cadeia) if fechada else len(cadeia) - 1
    if n_seg < 4:
        return None

    segs_idx = [(cadeia[i], cadeia[(i + 1) % len(cadeia)]) for i in range(n_seg)]
    comprimentos = np.array([float(np.linalg.norm(pts[b] - pts[a])) for a, b in segs_idx], dtype=np.float64)
    comp_medio = float(np.mean(comprimentos))
    if comp_medio < 1e-12 or np.any(np.abs(comprimentos - comp_medio) > _TOL_COMPRIMENTO_ARCO * comp_medio):
        return None

    if fechada:
        m = len(cadeia)
        p0, p1, p2 = pts[cadeia[0]], pts[cadeia[m // 3]], pts[cadeia[(2 * m) // 3]]
    else:
        p0, p1, p2 = pts[cadeia[0]], pts[cadeia[len(cadeia) // 2]], pts[cadeia[-1]]

    ajuste = _ajustar_circulo_3_pontos(p0, p1, p2)
    if ajuste is None:
        return None
    centro, raio, normal = ajuste

    pts_cadeia = pts[np.asarray(cadeia, dtype=np.int64)]
    if float(np.max(np.abs(np.dot(pts_cadeia - centro, normal)))) >= _TOL_PLANO_ARCO:
        return None

    tol_raio = max(1e-4, 1e-3 * raio)
    if float(np.max(np.abs(np.linalg.norm(pts_cadeia - centro, axis=1) - raio))) > tol_raio:
        return None

    dirs = np.array([(pts[b] - pts[a]) / comprimentos[i] for i, (a, b) in enumerate(segs_idx)], dtype=np.float64)
    n_giros = n_seg if fechada else n_seg - 1
    giros: list[float] = []
    sinal_ref: float | None = None
    for i in range(n_giros):
        d1, d2 = dirs[i], dirs[(i + 1) % n_seg]
        proj = float(np.dot(np.cross(d1, d2), normal))
        if sinal_ref is None:
            sinal_ref = proj
        elif proj * sinal_ref <= 0.0:
            return None
        ang = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(d1, d2))))))
        if not (_ANGULO_ARCO_MIN <= ang < _ANGULO_ARCO_MAX):
            return None
        giros.append(ang)

    if max(giros) - min(giros) > _TOL_GIRO_ARCO:
        return None

    segmentos = np.array([[pts[a], pts[b]] for a, b in segs_idx], dtype=np.float64)
    return ArcoCaptura(centro=centro, raio=raio, normal=normal, segmentos=segmentos)


def _extrair_subarcos_cadeia(pts: np.ndarray, cadeia: list[int], arcos: list[ArcoCaptura]) -> None:
    """Extrai subcadeias maximais de arco dentro de uma cadeia aberta (que pode misturar trechos retos)."""
    n_seg = len(cadeia) - 1
    if n_seg < 4:
        return
    segs = pts[np.asarray(cadeia[1:], dtype=np.int64)] - pts[np.asarray(cadeia[:-1], dtype=np.int64)]
    comps = np.linalg.norm(segs, axis=1)
    i = 0
    while i <= n_seg - 4:
        comp_ref = float(comps[i])
        if comp_ref < 1e-12:
            i += 1
            continue
        j = i + 1
        while j < n_seg:
            if abs(float(comps[j]) - comp_ref) > 2.0 * _TOL_COMPRIMENTO_ARCO * comp_ref:
                break
            d1 = segs[j - 1] / comps[j - 1]
            d2 = segs[j] / comps[j]
            ang = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(d1, d2))))))
            if not (_ANGULO_ARCO_MIN <= ang < _ANGULO_ARCO_MAX):
                break
            j += 1
        if j - i >= 4:
            arco = _validar_arco(pts, cadeia[i : j + 1], fechada=False)
            if arco is not None:
                arcos.append(arco)
        i = j if j > i + 1 else i + 1


def _detectar_arcos(pts: np.ndarray, adj_juntada: dict[int, list[int]]) -> tuple[ArcoCaptura, ...]:
    """Detecta arcos abertos e circulos fechados no grafo de arestas vivas."""
    arcos: list[ArcoCaptura] = []
    visitadas: set[tuple[int, int]] = set()
    chave = lambda a, b: (a, b) if a < b else (b, a)

    for u, viz in adj_juntada.items():
        if len(viz) == 2:
            continue
        for w in viz:
            if chave(u, w) in visitadas:
                continue
            cadeia = [u, w]
            visitadas.add(chave(u, w))
            ant, atual = u, w
            while len(adj_juntada[atual]) == 2:
                v_viz = adj_juntada[atual]
                prox = v_viz[0] if v_viz[1] == ant else v_viz[1]
                if chave(atual, prox) in visitadas:
                    break
                visitadas.add(chave(atual, prox))
                cadeia.append(prox)
                ant, atual = atual, prox
            _extrair_subarcos_cadeia(pts, cadeia, arcos)

    for u, viz in adj_juntada.items():
        if len(viz) != 2:
            continue
        w = viz[0]
        if chave(u, w) in visitadas:
            continue
        cadeia = [u]
        visitadas.add(chave(u, w))
        ant, atual, fechada = u, w, False
        while True:
            cadeia.append(atual)
            v_viz = adj_juntada[atual]
            if len(v_viz) != 2:
                break
            prox = v_viz[0] if v_viz[1] == ant else v_viz[1]
            if prox == u:
                visitadas.add(chave(atual, prox))
                fechada = True
                break
            if chave(atual, prox) in visitadas:
                break
            visitadas.add(chave(atual, prox))
            ant, atual = atual, prox
        if fechada:
            arco = _validar_arco(pts, cadeia, fechada=True)
            if arco is not None:
                arcos.append(arco)
                continue
            n_c = len(cadeia)
            quebra = -1
            for k in range(n_c):
                a, v, b = cadeia[(k - 1) % n_c], cadeia[k], cadeia[(k + 1) % n_c]
                d1, d2 = pts[v] - pts[a], pts[b] - pts[v]
                l1, l2 = float(np.linalg.norm(d1)), float(np.linalg.norm(d2))
                if l1 < 1e-12 or l2 < 1e-12 or abs(l1 - l2) > _TOL_COMPRIMENTO_ARCO * max(l1, l2):
                    quebra = k
                    break
                ang = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(d1, d2)) / (l1 * l2)))))
                if not (_ANGULO_ARCO_MIN <= ang < _ANGULO_ARCO_MAX):
                    quebra = k
                    break
            if quebra >= 0:
                _extrair_subarcos_cadeia(pts, cadeia[quebra:] + cadeia[: quebra + 1], arcos)
        else:
            _extrair_subarcos_cadeia(pts, cadeia, arcos)

    return tuple(arcos)


def _agrupar_faces(
    pts: np.ndarray,
    tri_validos: np.ndarray,
    idx_orig: np.ndarray,
    areas: np.ndarray,
    normais: np.ndarray,
    pares_nao_vivos: list[tuple[int, int]],
) -> tuple[FaceCaptura, ...]:
    """Agrupa triangulos coplanares ligados por arestas nao vivas e calcula centroide por area."""
    m = len(tri_validos)
    adj_tri: list[list[int]] = [[] for _ in range(m)]
    for t0, t1 in pares_nao_vivos:
        adj_tri[t0].append(t1)
        adj_tri[t1].append(t0)

    cos_plana = math.cos(math.radians(_ANGULO_FACE_PLANA))
    centros_tri = (pts[tri_validos[:, 0]] + pts[tri_validos[:, 1]] + pts[tri_validos[:, 2]]) / 3.0
    visitado = np.zeros(m, dtype=bool)
    faces: list[FaceCaptura] = []

    for inicio in range(m):
        if visitado[inicio]:
            continue
        visitado[inicio] = True
        n_ref = normais[inicio]
        p_ref = pts[tri_validos[inicio, 0]]
        fila = deque([inicio])
        comp: list[int] = []
        while fila:
            t = fila.popleft()
            comp.append(t)
            for viz in adj_tri[t]:
                if visitado[viz] or float(np.dot(normais[viz], n_ref)) < cos_plana:
                    continue
                if float(np.max(np.abs(np.dot(pts[tri_validos[viz]] - p_ref, n_ref)))) >= _DIST_FACE_PLANA:
                    continue
                visitado[viz] = True
                fila.append(viz)

        comp_arr = np.asarray(comp, dtype=np.int64)
        areas_comp = areas[comp_arr]
        centroide = np.sum(centros_tri[comp_arr] * areas_comp[:, None], axis=0) / float(np.sum(areas_comp))
        faces.append(FaceCaptura(centroide=centroide, triangulos=idx_orig[comp_arr].astype(np.uint32)))

    return tuple(faces)


def _arestas_juntadas(pontos: np.ndarray, triangulos: np.ndarray, max_triangulos: int | None = None):
    """Parte comum de `analisar` e `arestas_de_malha`; None quando nao ha o que analisar."""
    pontos_arr = np.asarray(pontos, dtype=np.float64)
    tri_arr = np.asarray(triangulos, dtype=np.int64)

    if len(tri_arr) > (MAX_TRIANGULOS_CAPTURA if max_triangulos is None else max_triangulos):
        return None
    if len(pontos_arr) == 0 or len(tri_arr) == 0:
        return None

    pontos_finitos = np.all(np.isfinite(pontos_arr), axis=1)
    tri_finitos_mask = (
        (tri_arr[:, 0] >= 0) & (tri_arr[:, 0] < len(pontos_arr))
        & (tri_arr[:, 1] >= 0) & (tri_arr[:, 1] < len(pontos_arr))
        & (tri_arr[:, 2] >= 0) & (tri_arr[:, 2] < len(pontos_arr))
    )
    if np.any(tri_finitos_mask):
        tri_finitos_mask[tri_finitos_mask] &= np.all(pontos_finitos[tri_arr[tri_finitos_mask]], axis=1)
    if not np.any(tri_finitos_mask):
        return None

    idx_finitos = np.flatnonzero(tri_finitos_mask)
    pts, tri_sold = _soldar_vertices(pontos_arr, tri_arr[idx_finitos], pontos_finitos)
    cruz = np.cross(pts[tri_sold[:, 1]] - pts[tri_sold[:, 0]], pts[tri_sold[:, 2]] - pts[tri_sold[:, 0]])
    normas = np.linalg.norm(cruz, axis=1)
    areas = 0.5 * normas

    mascara = (
        (tri_sold[:, 0] != tri_sold[:, 1])
        & (tri_sold[:, 1] != tri_sold[:, 2])
        & (tri_sold[:, 2] != tri_sold[:, 0])
        & (areas >= _AREA_MINIMA)
    )
    if not np.any(mascara):
        return None

    idx_orig = idx_finitos[mascara]
    tri_validos = tri_sold[mascara]
    normais = cruz[mascara] / normas[mascara, None]

    arestas_vivas, pares_nao_vivos = _extrair_arestas(tri_validos, normais)
    juntadas, adj_juntada = _juntar_arestas_colineares(pts, arestas_vivas)
    arestas = (
        pts[np.asarray(juntadas, dtype=np.int64)]
        if juntadas
        else np.empty((0, 2, 3), dtype=np.float64)
    )
    return pts, tri_validos, idx_orig, areas[mascara], normais, pares_nao_vivos, adj_juntada, arestas


def arestas_de_malha(pontos: np.ndarray, triangulos: np.ndarray, max_triangulos: int | None = None) -> np.ndarray:
    """So as arestas de `analisar` (n, 2, 3), sem vertices, arcos e faces."""
    r = _arestas_juntadas(pontos, triangulos, max_triangulos)
    return np.empty((0, 2, 3), dtype=np.float64) if r is None else r[-1]


def analisar(pontos: np.ndarray, triangulos: np.ndarray) -> GeometriaCaptura:
    """Extrai vertices, arestas vivas juntadas, arcos e faces de uma peca."""
    if len(triangulos) > MAX_TRIANGULOS_CAPTURA:
        return _resultado_vazio(grande_demais=True)
    r = _arestas_juntadas(pontos, triangulos)
    if r is None:
        return _resultado_vazio()
    pts, tri_validos, idx_orig, areas, normais, pares_nao_vivos, adj_juntada, arestas = r
    vertices = _extrair_vertices_captura(pts, adj_juntada)
    arcos = _detectar_arcos(pts, adj_juntada)
    faces = _agrupar_faces(pts, tri_validos, idx_orig, areas, normais, pares_nao_vivos)

    return GeometriaCaptura(vertices=vertices, arestas=arestas, arcos=arcos, faces=faces, grande_demais=False)
