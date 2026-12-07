# SPDX-License-Identifier: AGPL-3.0-or-later
"""Apoio dos oraculos F1-S06b-C0b: montagem de malhas sinteticas, conferencias numericas e fixture `nativo` (so numpy e `obimcore`; a funcao testada e `obimcore.secao_malha`)."""
from __future__ import annotations

import importlib.util
import math

import numpy as np
import pytest
from obrigatorio import pular

from openbim_app.viewport.formato_malha import DTYPE_VERTICE

CHAVE = "OBIM_S04_OBRIGATORIO"
TOL_AREA = 1e-4
FATOR_TAMPA = 0.68
COR_PADRAO = (200, 100, 50)  # multiplicado por 0.68 -> (136, 68, 34) exatos


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: oráculo F1-S06b-C0b (secao_malha) NÃO FOI EXECUTADO !!!\n", CHAVE)
    import obimcore
    return obimcore


# ---------- helpers de chamada e verificação ----------

def _chamar_secao(nativo, vertices: np.ndarray, indices: np.ndarray, planos):
    assert hasattr(nativo, "secao_malha"), "obimcore.secao_malha ausente"
    res = nativo.secao_malha(
        np.ascontiguousarray(vertices, dtype=DTYPE_VERTICE),
        np.ascontiguousarray(indices, dtype=np.uint32),
        planos,
    )
    assert isinstance(res, tuple) and len(res) == 3, f"retorno esperado (vertices, indices, descartadas), veio {type(res)}"
    vt, it, desc = res
    assert isinstance(vt, np.ndarray) and vt.dtype == DTYPE_VERTICE and vt.ndim == 1
    assert isinstance(it, np.ndarray) and it.dtype == np.uint32 and it.ndim == 1
    assert it.size % 3 == 0, f"indices_tampa deve ser múltiplo de 3, veio {it.size}"
    if it.size:
        assert int(it.max()) < len(vt), "índice fora do intervalo de vertices_tampa"
    assert isinstance(desc, (int, np.integer)) and int(desc) >= 0
    return vt, it, int(desc)


def _triangulos(vt: np.ndarray, it: np.ndarray) -> np.ndarray:
    if it.size == 0:
        return np.zeros((0, 3, 3), dtype=np.float64)
    return vt["pos"][it.reshape(-1, 3)].astype(np.float64)


def _area_total(vt: np.ndarray, it: np.ndarray) -> float:
    tris = _triangulos(vt, it)
    if len(tris) == 0:
        return 0.0
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    return float(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())


def _centroide(vt: np.ndarray, it: np.ndarray) -> np.ndarray:
    tris = _triangulos(vt, it)
    assert len(tris) > 0, "sem triângulos para calcular centroide"
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    areas = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    assert areas.sum() > 0.0
    baricentros = (a + b + c) / 3.0
    return (baricentros * areas[:, None]).sum(axis=0) / areas.sum()


def _normalizar_planos(planos) -> np.ndarray:
    arr = np.asarray(planos, dtype=np.float64).reshape(-1, 4)
    normas = np.linalg.norm(arr[:, :3], axis=1, keepdims=True)
    return arr / normas


def _checar_orientacao_e_normal(vt: np.ndarray, it: np.ndarray, planos, tol_plano: float = 1e-3):
    """Confere que cada triângulo está sobre um dos planos, com normal `-n` e winding positivo para `-n`."""
    tris = _triangulos(vt, it)
    assert len(tris) > 0, "esperado ao menos um triângulo na tampa"
    ps = _normalizar_planos(planos)
    idx_tris = it.reshape(-1, 3)
    normais_v = vt["normal"][idx_tris].astype(np.float64)

    for k in range(len(tris)):
        a, b, c = tris[k]
        # Identifica o plano que contém os 3 vértices do triângulo
        dists = np.abs(ps[:, :3] @ tris[k].T + ps[:, 3:4]).max(axis=1)
        j = int(np.argmin(dists))
        assert dists[j] <= tol_plano, f"triângulo {k} fora do plano {j}: dist={dists[j]}"
        n_esperada = -ps[j, :3]
        for v_idx in range(3):
            assert np.allclose(normais_v[k, v_idx], n_esperada, atol=1e-4), (
                f"normal do vértice divergente: {normais_v[k, v_idx]} != {n_esperada}"
            )
        cruz = np.cross(b - a, c - a)
        area2 = float(np.linalg.norm(cruz))
        assert area2 > 0.0, f"triângulo {k} degenerado"
        assert float(np.dot(cruz, n_esperada)) > 0.0, (
            f"triângulo {k} com orientação invertida em relação a -n={n_esperada}"
        )


def _checar_cor(vt: np.ndarray, cor_orig_rgb: tuple[int, int, int]):
    assert len(vt) > 0
    esperada = np.round(np.asarray(cor_orig_rgb, dtype=np.float64) * FATOR_TAMPA).astype(int)
    obtida = vt["cor"].astype(int)
    assert np.all(np.abs(obtida[:, :3] - esperada[None, :]) <= 1), (
        f"cor da tampa divergente: esperado ~{esperada.tolist()}, obtido {obtida[0, :3].tolist()}"
    )
    assert np.all(obtida[:, 3] == 255), f"alfa da tampa deve ser 255, obtido {np.unique(obtida[:, 3])}"


def _base_plano(normal: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    n = np.asarray(normal, dtype=np.float64)
    n = n / np.linalg.norm(n)
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, ref)
    u = u / np.linalg.norm(u)
    v = np.cross(n, u)
    return u, v


def _contar_triangulos_cobrindo_ponto(
    vt: np.ndarray,
    it: np.ndarray,
    ponto: tuple[float, float, float],
    normal_plano: tuple[float, float, float],
    tol: float = 1e-6,
) -> int:
    """Conta quantos triângulos da tampa contêm `ponto` no plano definido por `normal_plano`."""
    tris = _triangulos(vt, it)
    if len(tris) == 0:
        return 0
    p = np.asarray(ponto, dtype=np.float64)
    n = np.asarray(normal_plano, dtype=np.float64)
    n = n / np.linalg.norm(n)
    u, v = _base_plano(n)

    contagem = 0
    for a, b, c in tris:
        if max(abs(np.dot(a - p, n)), abs(np.dot(b - p, n)), abs(np.dot(c - p, n))) > 1e-3:
            continue
        pa = np.array([np.dot(a - p, u), np.dot(a - p, v)])
        pb = np.array([np.dot(b - p, u), np.dot(b - p, v)])
        pc = np.array([np.dot(c - p, u), np.dot(c - p, v)])
        c1 = pa[0] * pb[1] - pa[1] * pb[0]
        c2 = pb[0] * pc[1] - pb[1] * pc[0]
        c3 = pc[0] * pa[1] - pc[1] * pa[0]
        if (c1 >= -tol and c2 >= -tol and c3 >= -tol) or (c1 <= tol and c2 <= tol and c3 <= tol):
            contagem += 1
    return contagem


# ---------- helpers de montagem de malhas sintéticas ----------

def _quad(p0, p1, p2, p3, normal, cor=COR_PADRAO, duplicar_por_triangulo: bool = False):
    """Monta 2 triângulos orientados para `normal` cobrindo o quadrilátero (p0, p1, p2, p3)."""
    pts = np.asarray([p0, p1, p2, p3], dtype=np.float64)
    n = np.asarray(normal, dtype=np.float64)
    n = n / np.linalg.norm(n)
    if np.dot(np.cross(pts[1] - pts[0], pts[2] - pts[0]), n) < 0.0:
        pts = pts[[0, 3, 2, 1]]
    rgba = (*cor, 255)
    if duplicar_por_triangulo:
        v = np.zeros(6, dtype=DTYPE_VERTICE)
        for k, idx in enumerate((0, 1, 2, 0, 2, 3)):
            v[k] = (pts[idx].astype(np.float32), n.astype(np.float32), rgba)
        return v, np.arange(6, dtype=np.uint32)
    v = np.zeros(4, dtype=DTYPE_VERTICE)
    for k in range(4):
        v[k] = (pts[k].astype(np.float32), n.astype(np.float32), rgba)
    return v, np.array([0, 1, 2, 0, 2, 3], dtype=np.uint32)


def _juntar_malhas(*malhas: tuple[np.ndarray, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    vs, idxs = [], []
    offset = 0
    for v, i in malhas:
        vs.append(v)
        idxs.append(i.astype(np.uint32) + np.uint32(offset))
        offset += len(v)
    if not vs:
        return np.zeros(0, dtype=DTYPE_VERTICE), np.zeros(0, dtype=np.uint32)
    return np.ascontiguousarray(np.concatenate(vs)), np.ascontiguousarray(np.concatenate(idxs))


def _juntar_compartilhando_vertices(
    *malhas: tuple[np.ndarray, np.ndarray],
    decimais: int = 5,
) -> tuple[np.ndarray, np.ndarray]:
    """Combina malhas soldando vértices com mesma posição (compartilhando índices)."""
    v_all, i_all = _juntar_malhas(*malhas)
    mapa: dict[tuple[float, float, float], int] = {}
    novos_v = []
    remap = np.empty(len(v_all), dtype=np.uint32)
    for k in range(len(v_all)):
        chave = tuple(np.round(v_all["pos"][k].astype(np.float64), decimais).tolist())
        idx = mapa.get(chave)
        if idx is None:
            idx = len(novos_v)
            mapa[chave] = idx
            novos_v.append(v_all[k])
        remap[k] = idx
    return np.ascontiguousarray(np.array(novos_v, dtype=DTYPE_VERTICE)), np.ascontiguousarray(remap[i_all])


def _inverter_malha(v: np.ndarray, i: np.ndarray, metade: bool = False) -> tuple[np.ndarray, np.ndarray]:
    v2 = v.copy()
    i2 = i.copy().reshape(-1, 3)
    limite = len(i2) // 2 if metade else len(i2)
    i2[:limite, [1, 2]] = i2[:limite, [2, 1]]
    if not metade:
        v2["normal"] = -v2["normal"]
    return np.ascontiguousarray(v2), np.ascontiguousarray(i2.ravel())


def _caixa(
    mn: tuple[float, float, float],
    mx: tuple[float, float, float],
    cor: tuple[int, int, int] = COR_PADRAO,
    omitir_faces: tuple[str, ...] = (),
    duplicar_por_triangulo: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Caixa fechada (ou aberta via `omitir_faces` entre '+x','-x','+y','-y','+z','-z')."""
    x0, y0, z0 = mn
    x1, y1, z1 = mx
    faces = {
        "+x": ((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1), (1, 0, 0)),
        "-x": ((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0), (-1, 0, 0)),
        "+y": ((x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (0, 1, 0)),
        "-y": ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (0, -1, 0)),
        "+z": ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (0, 0, 1)),
        "-z": ((x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (0, 0, -1)),
    }
    partes = [
        _quad(p0, p1, p2, p3, n, cor=cor, duplicar_por_triangulo=duplicar_por_triangulo)
        for nome, (p0, p1, p2, p3, n) in faces.items()
        if nome not in omitir_faces
    ]
    return _juntar_malhas(*partes)


def _parede_com_furo(cor: tuple[int, int, int] = COR_PADRAO) -> tuple[np.ndarray, np.ndarray]:
    """Parede [0,4]x[0,1]x[0,4] com furo passante [1,3]x[0,1]x[1,3], sólida e fechada."""
    partes = [
        # Faces externas laterais
        _quad((0, 0, 0), (0, 0, 4), (0, 1, 4), (0, 1, 0), (-1, 0, 0), cor),
        _quad((4, 0, 0), (4, 1, 0), (4, 1, 4), (4, 0, 4), (1, 0, 0), cor),
        _quad((0, 0, 0), (0, 1, 0), (4, 1, 0), (4, 0, 0), (0, 0, -1), cor),
        _quad((0, 0, 4), (4, 0, 4), (4, 1, 4), (0, 1, 4), (0, 0, 1), cor),
        # Faces internas do furo
        _quad((1, 0, 1), (1, 1, 1), (1, 1, 3), (1, 0, 3), (1, 0, 0), cor),
        _quad((3, 0, 1), (3, 0, 3), (3, 1, 3), (3, 1, 1), (-1, 0, 0), cor),
        _quad((1, 0, 1), (3, 0, 1), (3, 1, 1), (1, 1, 1), (0, 0, 1), cor),
        _quad((1, 0, 3), (1, 1, 3), (3, 1, 3), (3, 0, 3), (0, 0, -1), cor),
    ]
    # Molduras em y=0 (normal -y) e y=1 (normal +y)
    faixas = (
        (0, 4, 0, 1),
        (0, 4, 3, 4),
        (0, 1, 1, 3),
        (3, 4, 1, 3),
    )
    for x0, x1, z0, z1 in faixas:
        partes.append(_quad((x0, 0, z0), (x1, 0, z0), (x1, 0, z1), (x0, 0, z1), (0, -1, 0), cor))
        partes.append(_quad((x0, 1, z0), (x0, 1, z1), (x1, 1, z1), (x1, 1, z0), (0, 1, 0), cor))
    return _juntar_malhas(*partes)


def _tubo_oco(
    r_ext: float = 1.0,
    r_int: float = 0.6,
    z0: float = 0.0,
    z1: float = 4.0,
    n_lados: int = 16,
    cor: tuple[int, int, int] = COR_PADRAO,
) -> tuple[np.ndarray, np.ndarray]:
    """Prisma tubular oco fechado de `n_lados` faces com raios `r_ext` e `r_int`."""
    ang = [2.0 * math.pi * k / n_lados for k in range(n_lados)]
    partes = []
    for k in range(n_lados):
        a0, a1 = ang[k], ang[(k + 1) % n_lados]
        c0, s0 = math.cos(a0), math.sin(a0)
        c1, s1 = math.cos(a1), math.sin(a1)
        am = 0.5 * (a0 + (a1 if a1 > a0 else a1 + 2.0 * math.pi))
        nx, ny = math.cos(am), math.sin(am)
        pe00, pe10 = (r_ext * c0, r_ext * s0, z0), (r_ext * c1, r_ext * s1, z0)
        pe01, pe11 = (r_ext * c0, r_ext * s0, z1), (r_ext * c1, r_ext * s1, z1)
        pi00, pi10 = (r_int * c0, r_int * s0, z0), (r_int * c1, r_int * s1, z0)
        pi01, pi11 = (r_int * c0, r_int * s0, z1), (r_int * c1, r_int * s1, z1)
        partes.append(_quad(pe00, pe10, pe11, pe01, (nx, ny, 0.0), cor))
        partes.append(_quad(pi00, pi01, pi11, pi10, (-nx, -ny, 0.0), cor))
        partes.append(_quad(pi00, pe00, pe10, pi10, (0.0, 0.0, -1.0), cor))
        partes.append(_quad(pi01, pi11, pe11, pe01, (0.0, 0.0, 1.0), cor))
    return _juntar_malhas(*partes)


def _bloco_em_l(cor: tuple[int, int, int] = COR_PADRAO) -> tuple[np.ndarray, np.ndarray]:
    """Sólido fechado em L: [0,2]x[0,2]x[0,1] unido a [0,1]x[0,2]x[1,2], com degrau coplanar a z=1."""
    partes = [
        _quad((0, 0, 0), (0, 2, 0), (2, 2, 0), (2, 0, 0), (0, 0, -1), cor),
        _quad((1, 0, 1), (2, 0, 1), (2, 2, 1), (1, 2, 1), (0, 0, 1), cor),
        _quad((0, 0, 2), (1, 0, 2), (1, 2, 2), (0, 2, 2), (0, 0, 1), cor),
        _quad((0, 0, 0), (0, 0, 2), (0, 2, 2), (0, 2, 0), (-1, 0, 0), cor),
        _quad((1, 0, 1), (1, 2, 1), (1, 2, 2), (1, 0, 2), (1, 0, 0), cor),
        _quad((2, 0, 0), (2, 2, 0), (2, 2, 1), (2, 0, 1), (1, 0, 0), cor),
        _quad((0, 0, 0), (1, 0, 0), (1, 0, 2), (0, 0, 2), (0, -1, 0), cor),
        _quad((1, 0, 0), (2, 0, 0), (2, 0, 1), (1, 0, 1), (0, -1, 0), cor),
        _quad((0, 2, 0), (0, 2, 2), (1, 2, 2), (1, 2, 0), (0, 1, 0), cor),
        _quad((1, 2, 0), (1, 2, 1), (2, 2, 1), (2, 2, 0), (0, 1, 0), cor),
    ]
    return _juntar_malhas(*partes)


def _caixa_com_juncao_t(cor: tuple[int, int, int] = COR_PADRAO) -> tuple[np.ndarray, np.ndarray]:
    """Cubo [0,2]^3 cuja face y=0 é subdividida em x=1, criando vértices T sobre as arestas das faces z=0 e z=2."""
    v_base, i_base = _caixa((0, 0, 0), (2, 2, 2), cor=cor, omitir_faces=("-y",))
    fa = _quad((0, 0, 0), (1, 0, 0), (1, 0, 2), (0, 0, 2), (0, -1, 0), cor)
    fb = _quad((1, 0, 0), (2, 0, 0), (2, 0, 2), (1, 0, 2), (0, -1, 0), cor)
    return _juntar_malhas((v_base, i_base), fa, fb)
