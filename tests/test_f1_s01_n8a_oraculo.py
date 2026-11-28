# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-N8a: preludio serial em Python puro com equivalencia bit a bit.

Referencia = copia congelada das funcoes do main pre-N8a (`_dedup_triangulos`,
uniao de vertices em `linhas_visiveis_multi`, `_arestas_candidatas`,
`_preparar_triangulos`). Ordem de argumentos assumida: identica as assinaturas
atuais (spec secao 2). Sondas da secao 3 falham se a plataforma divergir.
"""
from __future__ import annotations

import ast
from pathlib import Path

import numpy as np

from obim_geometria import visib_base, visibilidade

VISIB_PY = Path(__file__).resolve().parent.parent / "geometria" / "obim_geometria" / "visibilidade.py"
_NEG0, _POS0 = np.uint64(0x8000000000000000), np.uint64(0x0000000000000000)


def _bits(a: np.ndarray) -> np.ndarray:
    assert a.dtype == np.float64, f"esperava float64, veio {a.dtype}"
    return np.ascontiguousarray(a).view(np.uint64)


def _igual_arr(obt: np.ndarray, esp: np.ndarray, *, c_contig: bool = False, tag: str = "") -> None:
    assert isinstance(obt, np.ndarray) and obt.shape == esp.shape and obt.dtype == esp.dtype, (
        f"{tag}: esperado ndarray {esp.shape}/{esp.dtype}, veio {type(obt)}/{getattr(obt, 'shape', None)}/{getattr(obt, 'dtype', None)}"
    )
    if c_contig:
        assert obt.flags["C_CONTIGUOUS"], f"{tag}: esperado C-contiguo"
    ok = np.array_equal(_bits(obt), _bits(esp)) if esp.dtype == np.float64 else np.array_equal(obt, esp)
    assert ok, f"{tag}: divergencia bit a bit ({esp.dtype})"


def _igual_tupla(obt: tuple, esp: tuple, *, c_contig: bool = False, tag: str = "") -> None:
    assert isinstance(obt, tuple) and len(obt) == len(esp), f"{tag}: tamanho {len(obt)} != {len(esp)}"
    for i, (ao, ae) in enumerate(zip(obt, esp)):
        _igual_arr(ao, ae, c_contig=c_contig, tag=f"{tag}[{i}]")


def _igual_visib(obt: list, esp: list) -> None:
    assert len(obt) == len(esp), f"n pecas {len(obt)} != {len(esp)}"
    for i, (po, pe) in enumerate(zip(obt, esp)):
        assert len(po) == len(pe), f"peca {i}: n segs {len(po)} != {len(pe)}"
        for j, (so, se) in enumerate(zip(po, pe)):
            _igual_arr(so, se, tag=f"visib[{i}][{j}]")


# --- Copias congeladas das funcoes atuais do main pre-N8a ---


def _ref_dedup_triangulos(Tw: np.ndarray) -> np.ndarray:
    Tw = Tw[(Tw[:, 0] != Tw[:, 1]) & (Tw[:, 1] != Tw[:, 2]) & (Tw[:, 0] != Tw[:, 2])]
    if len(Tw) == 0:
        return Tw
    _, u_idx = np.unique(np.sort(Tw, axis=1), axis=0, return_index=True)
    return Tw[np.sort(u_idx)]


def _ref_unir_vertices(V_all: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    _, idx, inv = np.unique(
        np.round(V_all / 1e-6).astype(np.int64), axis=0, return_index=True, return_inverse=True
    )
    return V_all[idx], idx, inv.ravel()


def _ref_arestas_candidatas(P: np.ndarray, Tw: np.ndarray):
    n = np.cross(P[Tw[:, 1]] - P[Tw[:, 0]], P[Tw[:, 2]] - P[Tw[:, 0]])
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-14
    Tw, n = Tw[ok], n[ok] / ln[ok][:, None]
    nt = len(Tw)
    if not nt:
        v0, i0 = np.zeros((0, 3), dtype=np.float64), np.zeros(0, dtype=np.int64)
        return v0, v0, np.zeros(0), np.zeros(0, bool), Tw, i0, i0
    e = np.concatenate([Tw[:, [0, 1]], Tw[:, [1, 2]], Tw[:, [2, 0]]])
    fid, lo, hi = np.tile(np.arange(nt), 3), e.min(1), e.max(1)
    chave = lo.astype(np.int64) * (len(P) + 1) + hi
    ordem = np.argsort(chave, kind="stable")
    chave_o, fid_o = chave[ordem], fid[ordem]
    idx = np.nonzero(np.concatenate([[True], chave_o[1:] != chave_o[:-1]]))[0]
    cont = np.diff(np.concatenate([idx, [len(chave_o)]]))
    m1, m2 = (cont == 1) | (cont > 2), np.nonzero(cont == 2)[0]
    f1, f2 = fid_o[idx[m2]], fid_o[idx[m2] + 1]
    ang = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n[f1], n[f2]), -1.0, 1.0)))
    sel = np.concatenate([idx[m1], idx[m2]])
    ang_all = np.concatenate([np.full(int(m1.sum()), 180.0), ang])
    silh = np.concatenate([np.zeros(int(m1.sum()), bool), n[f1, 2] * n[f2, 2] < 0])
    ea, eb = lo[ordem][sel], hi[ordem][sel]
    return P[ea], P[eb], ang_all, silh, Tw, ea, eb


def _ref_preparar_triangulos(P: np.ndarray, Tw: np.ndarray):
    A, B, C = P[Tw[:, 0]].copy(), P[Tw[:, 1]].copy(), P[Tw[:, 2]].copy()
    D = (B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1]) - (C[:, 0] - A[:, 0]) * (B[:, 1] - A[:, 1])
    ln3 = np.linalg.norm(np.cross(B - A, C - A), axis=1)
    ok = (ln3 > 1e-14) & (np.abs(D) > 1e-8 * ln3)
    A, B, C, D, tv = A[ok], B[ok], C[ok], D[ok], Tw[ok]
    neg = D < 0
    B2, C2, D = np.where(neg[:, None], C, B), np.where(neg[:, None], B, C), np.abs(D)
    gx = ((B2[:, 2] - A[:, 2]) * (C2[:, 1] - A[:, 1]) - (C2[:, 2] - A[:, 2]) * (B2[:, 1] - A[:, 1])) / D
    gy = ((B2[:, 0] - A[:, 0]) * (C2[:, 2] - A[:, 2]) - (C2[:, 0] - A[:, 0]) * (B2[:, 2] - A[:, 2])) / D
    V3 = np.stack([A, B2, C2], axis=1)
    Q3 = np.roll(V3, -1, axis=1)
    dx, dy = Q3[:, :, 0] - V3[:, :, 0], Q3[:, :, 1] - V3[:, :, 1]
    h = np.hypot(dx, dy)
    ln = np.where(h < 1e-12, 1.0, h)
    nx_, ny_, cc_ = -dy / ln, dx / ln, (dy * V3[:, :, 0] - dx * V3[:, :, 1]) / ln
    return (
        A, gx, gy, nx_, ny_, cc_, V3[:, :, 0].min(1), V3[:, :, 0].max(1),
        V3[:, :, 1].min(1), V3[:, :, 1].max(1), V3[:, :, 2].max(1), tv, 0.5 * D,
    )


def _ref_linhas_visiveis_multi_preludio(
    pecas: list[tuple[np.ndarray, np.ndarray]], *, angulo_graus: float = 0.001, tol_z: float = 1e-4, min_len: float = 1e-4
) -> list[list[np.ndarray]]:
    pecas_l = list(pecas)
    if not pecas_l:
        return []
    limpas = [visibilidade._limpar_malha(v, t) for v, t in pecas_l]
    v_parts, offsets, v_off = [], [], 0
    for item in limpas:
        offsets.append(None if item is None else (v_off, item[1]))
        if item is not None:
            v_parts.append(item[0])
            v_off += len(item[0])
    if not v_parts:
        return [[] for _ in pecas_l]
    P, _, inv_flat = _ref_unir_vertices(v_parts[0] if len(v_parts) == 1 else np.vstack(v_parts))
    cands, tw_oks = [None] * len(pecas_l), []
    for i, off_t in enumerate(offsets):
        if off_t is None:
            continue
        Tw_i = _ref_dedup_triangulos(inv_flat[off_t[1] + off_t[0]])
        if len(Tw_i) == 0:
            continue
        a, b, ang, silh, Tw_ok_i, ea, eb = _ref_arestas_candidatas(P, Tw_i)
        if len(Tw_ok_i):
            tw_oks.append(Tw_ok_i)
        m = ((ang >= angulo_graus) | silh) & (np.hypot(*(b - a)[:, :2].T) > min_len)
        if np.any(m):
            cands[i] = (a[m], b[m], ea[m], eb[m])
    ativos = [(i, c) for i, c in enumerate(cands) if c is not None]
    if not tw_oks or not ativos:
        return [[] for _ in pecas_l]
    Tw_comb = tw_oks[0] if len(tw_oks) == 1 else _ref_dedup_triangulos(np.vstack(tw_oks))
    prep, memo, res = _ref_preparar_triangulos(P, Tw_comb), {}, [[] for _ in pecas_l]
    for i, c in ativos:
        res[i] = list(visibilidade._visibilidade_hibrida(P, Tw_comb, *c, tol_z, -1e-6, min_len, prep=prep, memo=memo))
    return res


# --- Sondas de plataforma (spec secao 3): nunca pular; falhar com mensagem clara ---


def test_sondas_secao3_plataforma():
    rng = np.random.default_rng(20260401)
    u, v = rng.uniform(-10.0, 10.0, (50_000, 3)), rng.uniform(-10.0, 10.0, (50_000, 3))

    # Sonda 3.1: einsum("ij,ij->i") em 3 colunas == (p0 + p2) + p1
    p0, p1, p2 = u[:, 0] * v[:, 0], u[:, 1] * v[:, 1], u[:, 2] * v[:, 2]
    d_ein = int(np.sum(_bits(np.einsum("ij,ij->i", u, v)) != _bits((p0 + p2) + p1)))
    assert d_ein == 0, f"Sonda secao 3 (einsum): {d_ein}/50000 divergiram de (p0+p2)+p1 nesta plataforma/numpy"

    # Sonda 3.2: np.linalg.norm(axis=1) == sqrt((a+b)+c) e np.cross == formula explicita
    a, b, c = u[:, 0] * u[:, 0], u[:, 1] * u[:, 1], u[:, 2] * u[:, 2]
    d_norm = int(np.sum(_bits(np.linalg.norm(u, axis=1)) != _bits(np.sqrt((a + b) + c))))
    assert d_norm == 0, f"Sonda secao 3 (norm): {d_norm}/50000 divergiram de sqrt((a+b)+c) nesta plataforma/numpy"
    cr_exp = np.column_stack([
        u[:, 1] * v[:, 2] - u[:, 2] * v[:, 1],
        u[:, 2] * v[:, 0] - u[:, 0] * v[:, 2],
        u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0],
    ])
    d_cr = int(np.sum(_bits(np.cross(u, v)) != _bits(cr_exp)))
    assert d_cr == 0, f"Sonda secao 3 (cross): {d_cr} componentes divergiram da formula explicita"

    # Sonda 3.3: np.minimum/np.maximum e .min(1)/.max(1) em empate -0.0/+0.0 devolvem o segundo argumento
    z1 = np.array([0.0, -0.0, 0.0, -0.0], dtype=np.float64)
    z2 = np.array([-0.0, 0.0, 0.0, -0.0], dtype=np.float64)
    esp_z = np.array([_NEG0, _POS0, _POS0, _NEG0], dtype=np.uint64)
    assert np.array_equal(_bits(np.minimum(z1, z2)), esp_z), f"Sonda secao 3 (minimum -0/+0): veio {_bits(np.minimum(z1, z2)).tolist()}"
    assert np.array_equal(_bits(np.maximum(z1, z2)), esp_z), f"Sonda secao 3 (maximum -0/+0): veio {_bits(np.maximum(z1, z2)).tolist()}"
    vals = np.array([-0.0, 0.0, 1.0, -1.0], dtype=np.float64)
    g = np.stack(np.meshgrid(vals, vals, vals, indexing="ij"), axis=-1).reshape(-1, 3)
    V3 = np.broadcast_to(g[:, :, None], (len(g), 3, 3)).copy()
    for k in range(3):
        m_l = np.minimum(np.minimum(V3[:, 0, k], V3[:, 1, k]), V3[:, 2, k])
        M_l = np.maximum(np.maximum(V3[:, 0, k], V3[:, 1, k]), V3[:, 2, k])
        assert np.array_equal(_bits(V3[:, :, k].min(1)), _bits(m_l)), f"Sonda secao 3 (.min(1) eixo {k}) divergiu"
        assert np.array_equal(_bits(V3[:, :, k].max(1)), _bits(M_l)), f"Sonda secao 3 (.max(1) eixo {k}) divergiu"

    # Sonda 3.4: np.round (meio para o par), /1e-6 != *1e6 e astype(int64) ate +-1e12 sem estouro
    r_meios = np.round(np.array([-2.5, -1.5, -0.5, 0.5, 1.5, 2.5], dtype=np.float64)).astype(np.int64)
    assert r_meios.tolist() == [-2, -2, 0, 0, 2, 2], f"Sonda secao 3 (round): esperava tie-to-even, veio {r_meios.tolist()}"
    v_b = np.array([2.5e-6, -2.5e-6], dtype=np.float64)
    r_div, r_mul = np.round(v_b / 1e-6).astype(np.int64), np.round(v_b * 1e6).astype(np.int64)
    assert r_div.tolist() == [3, -3] and r_mul.tolist() == [2, -2], f"Sonda secao 3 (/1e-6 vs *1e6): {r_div.tolist()} vs {r_mul.tolist()}"
    r_ext = np.round(np.array([-1e12, 1e12], dtype=np.float64) / 1e-6).astype(np.int64)
    assert r_ext.tolist() == [-(10**18), 10**18], f"Sonda secao 3 (astype int64 +-1e12): veio {r_ext.tolist()}"


def test_contrato_secao2_sem_import_nativo_e_assinaturas():
    for no in ast.walk(ast.parse(VISIB_PY.read_text(encoding="utf-8"))):
        nomes = (
            [al.name for al in no.names] if isinstance(no, ast.Import)
            else ([no.module or "", *(al.name for al in no.names)] if isinstance(no, ast.ImportFrom) else [])
        )
        assert all("visib_nativo" not in n and "obimvisib" not in n for n in nomes), f"import proibido: {nomes}"
    for fn in (visibilidade._dedup_triangulos, visibilidade.linhas_visiveis_multi, visib_base._arestas_candidatas, visib_base._preparar_triangulos):
        assert callable(fn)


# --- _dedup_triangulos: mata M1, M2, M3 ---


def test_dedup_triangulos_enrolamento_degenerados_ordem_e_teto_2_21():
    for tw in (np.zeros((0, 3), dtype=np.int64), np.array([[0, 0, 1], [1, 2, 2], [3, 4, 3], [5, 5, 5]], dtype=np.int64)):
        _igual_arr(visibilidade._dedup_triangulos(tw), _ref_dedup_triangulos(tw), tag="dedup_vazio")

    # Mata M1 (ultima ocorrencia: [0,1,2] vs [2,1,0]) e M2 (sem np.sort(u): [5,6,7] antes de [0,1,2])
    tw_m12 = np.array([[5, 6, 7], [0, 1, 2], [9, 9, 8], [2, 1, 0], [4, 5, 3], [7, 5, 6], [3, 4, 5]], dtype=np.int64)
    obt_m12 = visibilidade._dedup_triangulos(tw_m12)
    _igual_arr(obt_m12, _ref_dedup_triangulos(tw_m12), tag="dedup_m1_m2")
    assert obt_m12.tolist() == [[5, 6, 7], [0, 1, 2], [4, 5, 3]]

    # Peca so de duplicatas
    tw_dup = np.array([[2, 0, 1], [1, 0, 2], [0, 1, 2], [2, 0, 1]], dtype=np.int64)
    obt_dup = visibilidade._dedup_triangulos(tw_dup)
    _igual_arr(obt_dup, _ref_dedup_triangulos(tw_dup), tag="dedup_so_dup")
    assert obt_dup.tolist() == [[2, 0, 1]]

    # Mata M3 (sem teto 2**21): n = 2**22 -> diferenca 2**20 * 2**44 = 2**64 colide apos estouro int64
    tw_m3 = np.array([[1, 1 << 21, (1 << 22) - 1], [1 + (1 << 20), 1 << 21, (1 << 22) - 1]], dtype=np.int64)
    obt_m3 = visibilidade._dedup_triangulos(tw_m3)
    _igual_arr(obt_m3, _ref_dedup_triangulos(tw_m3), tag="dedup_m3")
    assert len(obt_m3) == 2

    # Fronteira exata do teto: n = 2**21 (max = 2**21 - 1) e n = 2**21 + 1 (max = 2**21)
    for lim in ((1 << 21) - 1, 1 << 21):
        tw_f = np.array([[lim, 0, 1], [0, 2, lim], [1, lim, 0]], dtype=np.int64)
        _igual_arr(visibilidade._dedup_triangulos(tw_f), _ref_dedup_triangulos(tw_f), tag=f"dedup_lim_{lim}")


# --- Uniao de vertices e preludio via linhas_visiveis_multi: mata M4, M5 ---


def test_uniao_vertices_via_linhas_visiveis_multi_m4_m5_negativos_meia_unidade():
    # Cena 1: coordenadas negativas e sinais mistos com ordens distintas em x/y/z (mata M4 nas 5 permutacoes
    # erradas de lexsort) e vertices brutos diferentes na mesma chave (mata ultima ocorrencia / instabilidade).
    V0 = np.array([
        [-2.0, 3.0, 1.0], [1.0, -3.0, 4.0], [3.0, 0.0, -2.0],
        [-2.0 + 3e-7, 3.0 - 2e-7, 1.0 + 1e-7], [1.0, -3.0, 6.0], [1.0, 2.0, -5.0],
    ], dtype=np.float64)
    T0 = np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64)

    # Cena 2 (z=10.0, acima de V0): meia unidade exata (0.5e-6, 1.5e-6, 2.5e-6, -2.5e-6) e borda 1.0-4e-7.
    # Mata M5 (*1e6 e np.floor): v0=3.0e-6 e v1=2.0e-6 antes de v2=2.5e-6 fundem v2 com v0 (/1e-6) ou v1 (*1e6/floor).
    V1 = np.array([
        [3.0e-6, 0.0, 10.0], [2.0e-6, 0.0, 10.0], [2.5e-6, 0.0, 10.0],
        [1.0, 0.0, 10.0], [0.0, 1.0, 10.0], [1.0, 1.0, 10.0], [0.0, -1.0, 10.0],
        [1.0 - 4e-7, 1.0, 10.0], [0.0, 2.0, 10.0], [0.5e-6, 2.0, 10.0],
        [2.0e-6, 2.0, 10.0], [1.5e-6, 2.0, 10.0],
        [-3.0e-6, 1.0, 10.0], [-2.0e-6, 1.0, 10.0], [-2.5e-6, 1.0, 10.0],
    ], dtype=np.float64)
    T1 = np.array([
        [0, 3, 6], [1, 3, 4], [2, 5, 4], [7, 3, 4],
        [8, 9, 3], [10, 11, 4], [12, 3, 6], [13, 3, 5], [14, 5, 6],
    ], dtype=np.int64)

    # Cena 3: peca so de duplicatas (internas + enrolamento oposto), duplicata entre pecas, degenerados e -0.0.
    V_dup = np.array([[-0.0, -0.0, -0.0], [2.5, -0.0, 0.5], [-0.0, 2.5, 0.5]], dtype=np.float64)
    T_dup = np.array([[0, 1, 2], [2, 1, 0], [1, 2, 0], [0, 1, 2]], dtype=np.int64)
    T_deg = np.array([[0, 0, 1], [1, 1, 1]], dtype=np.int64)

    pecas = [(V0, T0), (V1, T1), (V_dup, T_dup), (V_dup.copy(), T_dup[:1].copy()), (V_dup, T_deg)]
    obt = visibilidade.linhas_visiveis_multi(pecas, trabalhadores=1)
    esp = _ref_linhas_visiveis_multi_preludio(pecas)
    _igual_visib(obt, esp)
    assert len(obt[0]) > 0 and len(obt[1]) > 0 and len(obt[2]) > 0 and len(obt[4]) == 0


# --- _arestas_candidatas: mata M6, M7 ---


def test_arestas_candidatas_1_2_3_4_faces_e_norma_m6_m7():
    P_v = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]], dtype=np.float64)
    for tw in (np.zeros((0, 3), dtype=np.int64), np.array([[0, 1, 2]], dtype=np.int64)):
        _igual_tupla(visib_base._arestas_candidatas(P_v, tw), _ref_arestas_candidatas(P_v, tw), c_contig=True, tag="ar_vazio")

    # Arestas com 1, 2 (silh False/True), 3 (mata M6: sem cont > 2) e 4 faces compartilhadas
    P_f = np.array([
        [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.5, 1.0, 0.2], [0.5, -1.0, 0.3],
        [0.5, 0.3, 1.0], [0.5, -0.4, -1.0], [2.0, 0.0, 0.0], [1.5, 1.0, 0.5],
        [1.5, -1.0, -0.5], [3.0, 0.0, 0.0], [2.5, 0.8, 0.4], [2.5, -0.8, 0.4], [2.5, 0.0, 1.2],
    ], dtype=np.float64)
    Tw_f = np.array([
        [0, 1, 2], [0, 3, 1], [0, 1, 4], [0, 1, 5],  # 4 faces em (0,1)
        [1, 6, 7], [1, 6, 8], [1, 2, 7],             # 2 faces em (1,6) silh=True e (1,2) silh=False
        [6, 9, 10], [6, 9, 11], [6, 9, 12],          # 3 faces em (6,9) -> mata M6
    ], dtype=np.int64)
    obt_f = visib_base._arestas_candidatas(P_f, Tw_f)
    _igual_tupla(obt_f, _ref_arestas_candidatas(P_f, Tw_f), c_contig=True, tag="ar_1234")
    pares = set(zip(obt_f[5].tolist(), obt_f[6].tolist()))
    assert (0, 1) in pares and (6, 9) in pares and np.any(obt_f[3])

    # Mata M7 (norm em x0^2+(x1^2+x2^2) em _arestas_candidatas): bits de ang mudam em pares 3D genericos
    rng = np.random.default_rng(777)
    P7 = rng.uniform(-10.0, 10.0, (200, 3))
    Tw7 = np.array([[i, i + 1, i + 2] for i in range(195)], dtype=np.int64)
    _igual_tupla(visib_base._arestas_candidatas(P7, Tw7), _ref_arestas_candidatas(P7, Tw7), c_contig=True, tag="ar_m7")


# --- _preparar_triangulos: mata M8, M9 ---


def test_preparar_triangulos_neg_zero_quase_verticais_m8_m9():
    P_v = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 2.0]], dtype=np.float64)
    for tw in (np.zeros((0, 3), dtype=np.int64), np.array([[0, 1, 2]], dtype=np.int64)):
        _igual_tupla(visib_base._preparar_triangulos(P_v, tw), _ref_preparar_triangulos(P_v, tw), c_contig=True, tag="prep_vazio")

    # Mata M8 (min/max com primeiro no empate ou ordem de operandos trocada): -0.0/+0.0 em X, Y, Z, D > 0 e D < 0
    tris_z0 = [
        [(0.0, 0.0, 0.0), (-0.0, 1.0, -0.0), (1.0, -0.0, -1.0)],
        [(-0.0, -0.0, -0.0), (0.0, 1.0, 0.0), (1.0, 0.0, -1.0)],
        [(0.0, 1.0, -1.0), (1.0, 0.0, 0.0), (-0.0, -0.0, -0.0)],
        [(-0.0, 1.0, -1.0), (1.0, -0.0, -0.0), (0.0, 0.0, 0.0)],
        [(0.0, 0.0, -0.0), (-1.0, 0.0, 0.0), (-0.0, -1.0, -1.0)],
        [(-0.0, -0.0, 0.0), (-1.0, -0.0, -0.0), (0.0, -1.0, -1.0)],
        [(0.0, -1.0, 0.0), (-1.0, 0.0, -0.0), (-0.0, 0.0, -1.0)],
        [(-0.0, -1.0, -0.0), (-1.0, -0.0, 0.0), (0.0, -0.0, -1.0)],
    ]
    P_z0 = np.array(tris_z0, dtype=np.float64).reshape(-1, 3)
    Tw_z0 = np.arange(len(P_z0), dtype=np.int64).reshape(-1, 3)
    obt_z0 = visib_base._preparar_triangulos(P_z0, Tw_z0)
    _igual_tupla(obt_z0, _ref_preparar_triangulos(P_z0, Tw_z0), c_contig=True, tag="prep_m8_neg0")
    assert len(obt_z0[0]) == len(tris_z0)
    for k in (6, 7, 8, 9, 10):
        bk = _bits(obt_z0[k])
        assert np.any(bk == _NEG0) and np.any(bk == _POS0), f"caixa {k} nao exercitou empate -0/+0"

    # Mata M9 (ln3 com outra ordem de soma: n0^2+(n1^2+n2^2) e (n0^2+n2^2)+n1^2) na borda |D| = 1e-8 * ln3
    rng = np.random.default_rng(12345)
    n_b = 4_000
    cy = rng.uniform(0.99999999, 1.00000001, n_b)
    cx, cz = rng.uniform(-2e-4, 2e-4, n_b), rng.uniform(-2e-4, 2e-4, n_b)
    bx = (1e-8 * np.sqrt(cy * cy + cx * cx)) / cy
    man, exp = np.frexp(bx)
    bx = np.ldexp(man + rng.integers(-3, 4, n_b) * (2.0**-53), exp)
    P_b = np.zeros((3 * n_b, 3), dtype=np.float64)
    P_b[1::3, 0], P_b[1::3, 2] = bx, 1.0
    P_b[2::3, 0], P_b[2::3, 1], P_b[2::3, 2] = cx, cy, cz
    Tw_b = np.arange(3 * n_b, dtype=np.int64).reshape(-1, 3)
    obt_b = visib_base._preparar_triangulos(P_b, Tw_b)
    _igual_tupla(obt_b, _ref_preparar_triangulos(P_b, Tw_b), c_contig=True, tag="prep_m9_borda")
    assert 0 < len(obt_b[0]) < n_b


# --- 200k triangulos aleatorios com semente fixa em escalas 1e-3 a 1e6 ---


def test_200k_triangulos_aleatorios_escalas_1e_3_a_1e6():
    rng = np.random.default_rng(20260408)
    n_v, n_t = 120_000, 200_000
    P = rng.uniform(-1.0, 1.0, (n_v, 3)) * (10.0 ** rng.uniform(-3.0, 6.0, (n_v, 1)))
    Tw = rng.integers(0, n_v, (n_t, 3), dtype=np.int64)
    Tw[:2_000] = Tw[2_000:4_000][:, ::-1]
    Tw[4_000:4_500, 2] = Tw[4_000:4_500, 0]

    Tw_obt, Tw_esp = visibilidade._dedup_triangulos(Tw), _ref_dedup_triangulos(Tw)
    _igual_arr(Tw_obt, Tw_esp, tag="200k_dedup")
    _igual_tupla(visib_base._arestas_candidatas(P, Tw_obt), _ref_arestas_candidatas(P, Tw_esp), c_contig=True, tag="200k_ar")
    _igual_tupla(visib_base._preparar_triangulos(P, Tw_obt), _ref_preparar_triangulos(P, Tw_esp), c_contig=True, tag="200k_prep")
