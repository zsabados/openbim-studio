# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-FM2: grade grossa no teste de sobreposicao de `recortar_fora_dos_aneis`.
Ref = copia congelada pre-FM2; compara dtype/shape/array_equal e ativa benchmark no codigo FM2.
"""
from __future__ import annotations

import ast, hashlib, inspect, math, time
import numpy as np
import pytest

from obim_geometria import recorte
from obim_geometria.recorte import _BLOCO_SEG, _EPS, _MAX_ELEMS_BLOCO, _cortes_bloco, _dentro_grupos_vetorizado, _eh_lista_plana, _preparar_grupo

_HASH_PRE_FM2 = "52cab1ecb60ae3b1b318315b93b8169c403fe4066b27e7222933c46fa52d5676"


def _codigo_fm2_ativo() -> bool:
    src = inspect.getsource(recorte.recortar_fora_dos_aneis)
    return hashlib.sha256(ast.dump(ast.parse(src)).encode("utf-8")).hexdigest() != _HASH_PRE_FM2


# --- Copia congelada de `recortar_fora_dos_aneis` do main pre-FM2 ---
def _ref_recortar_fora_dos_aneis(polilinhas, aneis, encolher: float = 5e-4):
    aneis_list = list(aneis)
    grupos_raw = [aneis_list] if _eh_lista_plana(aneis_list) else aneis_list
    grupos = [gp for g in grupos_raw if (gp := _preparar_grupo(g)) is not None]
    pad, eps2 = max(0.0, encolher) + 1e-5, _EPS * _EPS
    pols_pts = [arr for poli in polilinhas if len(arr := np.asarray(poli, dtype=float)) >= 2]
    if not pols_pts:
        return []
    if not grupos:
        return [pts.copy() for pts in pols_pts]
    n_pols = len(pols_pts)
    lens = np.fromiter((len(pts) for pts in pols_pts), dtype=np.intp, count=n_pols)
    offsets = np.empty(n_pols + 1, dtype=np.intp)
    offsets[0] = 0
    np.cumsum(lens, out=offsets[1:])
    pts_cat = np.concatenate(pols_pts, axis=0)
    pmin_x, pmax_x = np.minimum.reduceat(pts_cat[:, 0], offsets[:-1]) - pad, np.maximum.reduceat(pts_cat[:, 0], offsets[:-1]) + pad
    pmin_y, pmax_y = np.minimum.reduceat(pts_cat[:, 1], offsets[:-1]) - pad, np.maximum.reduceat(pts_cat[:, 1], offsets[:-1]) + pad
    g_bboxes = np.asarray([g.bbox for g in grupos], dtype=float)
    gmin_x, gmin_y, gmax_x, gmax_y = g_bboxes[:, 0], g_bboxes[:, 1], g_bboxes[:, 2], g_bboxes[:, 3]
    sobrepoe_poli, step_p = np.zeros(n_pols, dtype=bool), max(1, _MAX_ELEMS_BLOCO // max(1, len(grupos)))
    for ini in range(0, n_pols, step_p):
        fim = min(n_pols, ini + step_p)
        sobrepoe_poli[ini:fim] = np.any(
            (gmin_x[None, :] <= pmax_x[ini:fim, None]) & (gmax_x[None, :] >= pmin_x[ini:fim, None])
            & (gmin_y[None, :] <= pmax_y[ini:fim, None]) & (gmax_y[None, :] >= pmin_y[ini:fim, None]), axis=1)
    seg_mask = np.repeat(sobrepoe_poli, lens)[:-1]
    if n_pols > 1:
        seg_mask[offsets[1:-1] - 1] = False
    idx_cand, idx_val = np.flatnonzero(seg_mask), np.empty(0, dtype=np.intp)
    if len(idx_cand) > 0:
        dx_c, dy_c = pts_cat[idx_cand + 1, 0] - pts_cat[idx_cand, 0], pts_cat[idx_cand + 1, 1] - pts_cat[idx_cand, 1]
        aa_c = dx_c * dx_c + dy_c * dy_c
        ok_c = ~(aa_c <= eps2)
        idx_val = idx_cand[ok_c]
    n_tot = len(idx_val)
    seg_intacto, intervs_cortados = np.ones(n_tot, dtype=bool), {}
    n_segs_poli, poli_tem_corte = np.zeros(n_pols, dtype=np.intp), np.zeros(n_pols, dtype=bool)
    if n_tot > 0:
        all_ax, all_ay = pts_cat[idx_val, 0], pts_cat[idx_val, 1]
        all_dx, all_dy, all_aa = dx_c[ok_c], dy_c[ok_c], aa_c[ok_c]
        all_bx, all_by, all_sl = all_ax + all_dx, all_ay + all_dy, np.sqrt(all_aa)
        all_smin_x, all_smax_x = np.minimum(all_ax, all_bx) - pad, np.maximum(all_ax, all_bx) + pad
        all_smin_y, all_smax_y = np.minimum(all_ay, all_by) - pad, np.maximum(all_ay, all_by) + pad
        for b_ini in range(0, n_tot, _BLOCO_SEG):
            b_fim = min(n_tot, b_ini + _BLOCO_SEG)
            ax_b, ay_b, dx_b, dy_b, sl_b = all_ax[b_ini:b_fim], all_ay[b_ini:b_fim], all_dx[b_ini:b_fim], all_dy[b_ini:b_fim], all_sl[b_ini:b_fim]
            tem_g, seg_s, t_s = _cortes_bloco(
                ax_b, ay_b, dx_b, dy_b, all_aa[b_ini:b_fim], sl_b,
                all_smin_x[b_ini:b_fim], all_smin_y[b_ini:b_fim], all_smax_x[b_ini:b_fim], all_smax_y[b_ini:b_fim], grupos, encolher)
            if not np.any(tem_g):
                continue
            sub_seg_l, sub_t0_l, sub_t1_l = [], [], []
            if len(seg_s) > 0:
                cu, cp = np.unique(seg_s, return_index=True)
                cf = np.empty(len(cu), dtype=np.intp)
                cf[:-1], cf[-1] = cp[1:], len(seg_s)
                mapa_cortes = dict(zip(cu.tolist(), zip(cp.tolist(), cf.tolist())))
            else:
                mapa_cortes = {}
            for s_loc in np.flatnonzero(tem_g).tolist():
                rng_c = mapa_cortes.get(s_loc)
                if rng_c is None:
                    sub_seg_l.append(s_loc); sub_t0_l.append(0.0); sub_t1_l.append(1.0)
                else:
                    tol_t, unicos = min(_EPS, _EPS / max(1.0, float(sl_b[s_loc]))), [0.0]
                    for t_val in t_s[rng_c[0]:rng_c[1]].tolist():
                        if t_val - unicos[-1] > tol_t and 1.0 - t_val > tol_t:
                            unicos.append(t_val)
                    unicos.append(1.0)
                    for k in range(len(unicos) - 1):
                        sub_seg_l.append(s_loc); sub_t0_l.append(unicos[k]); sub_t1_l.append(unicos[k + 1])
                s_glob = b_ini + s_loc
                seg_intacto[s_glob], intervs_cortados[s_glob] = False, []
            sub_seg = np.asarray(sub_seg_l, dtype=np.intp)
            sub_t0, sub_t1 = np.asarray(sub_t0_l, dtype=float), np.asarray(sub_t1_l, dtype=float)
            tm = 0.5 * (sub_t0 + sub_t1)
            mx, my = ax_b[sub_seg] + tm * dx_b[sub_seg], ay_b[sub_seg] + tm * dy_b[sub_seg]
            dentro = _dentro_grupos_vetorizado(mx, my, grupos, encolher)
            for idx_k in np.flatnonzero(~dentro).tolist():
                s_glob = b_ini + int(sub_seg[idx_k])
                t0_k, t1_k = float(sub_t0[idx_k]), float(sub_t1[idx_k])
                iv = intervs_cortados[s_glob]
                if iv and iv[-1][1] == t0_k:
                    iv[-1] = (iv[-1][0], t1_k)
                else:
                    iv.append((t0_k, t1_k))
        seg_poli = np.repeat(np.arange(n_pols, dtype=np.intp), lens)[idx_val]
        n_segs_poli = np.bincount(seg_poli, minlength=n_pols)
        if not np.all(seg_intacto):
            poli_tem_corte = np.bincount(seg_poli, weights=(~seg_intacto), minlength=n_pols) > 0
    saida, offset = [], 0
    for p_idx in range(n_pols):
        if not sobrepoe_poli[p_idx]:
            saida.append(pols_pts[p_idx].copy())
            continue
        n_v = int(n_segs_poli[p_idx])
        if n_v == 0:
            continue
        if not poli_tem_corte[p_idx]:
            pts = pols_pts[p_idx]
            if n_v == int(lens[p_idx]) - 1:
                saida.append(pts.copy())
            else:
                vi = idx_val[offset:offset + n_v] - offsets[p_idx]
                pt_idx = np.empty(n_v + 1, dtype=np.intp)
                pt_idx[0], pt_idx[1:] = vi[0], vi + 1
                saida.append(pts[pt_idx])
            offset += n_v
            continue
        atual = None
        for s_glob in range(offset, offset + n_v):
            s_cat = int(idx_val[s_glob])
            ax, ay, bx, by = float(pts_cat[s_cat, 0]), float(pts_cat[s_cat, 1]), float(pts_cat[s_cat + 1, 0]), float(pts_cat[s_cat + 1, 1])
            if seg_intacto[s_glob]:
                atual = [*atual, (bx, by)] if atual is not None else [(ax, ay), (bx, by)]
            else:
                interv, dx, dy = intervs_cortados[s_glob], float(all_dx[s_glob]), float(all_dy[s_glob])
                for t0, t1 in interv:
                    p0 = (ax, ay) if t0 == 0.0 else (ax + t0 * dx, ay + t0 * dy)
                    p1 = (bx, by) if t1 == 1.0 else (ax + t1 * dx, ay + t1 * dy)
                    if atual is not None and t0 == 0.0:
                        atual.append(p1)
                    else:
                        if atual is not None:
                            saida.append(np.asarray(atual, dtype=float))
                        atual = [p0, p1]
                if (not interv or interv[-1][1] != 1.0) and atual is not None:
                    saida.append(np.asarray(atual, dtype=float))
                    atual = None
        if atual is not None:
            saida.append(np.asarray(atual, dtype=float))
        offset += n_v
    return saida


def _quad(x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=float)


def _checar(polilinhas, aneis, *, encolher: float = 5e-4, checar_aliasing: bool = False) -> list[np.ndarray]:
    obt = recorte.recortar_fora_dos_aneis(polilinhas, aneis, encolher=encolher)
    esp = _ref_recortar_fora_dos_aneis(polilinhas, aneis, encolher=encolher)
    assert len(obt) == len(esp), f"n polilinhas divergiu: {len(obt)} != {len(esp)}"
    for i, (ao, ae) in enumerate(zip(obt, esp)):
        assert isinstance(ao, np.ndarray) and ao.dtype == ae.dtype and ao.shape == ae.shape
        assert np.array_equal(ao, ae), f"item {i}: valores divergiram da referencia"
    if checar_aliasing:
        for ao in obt:
            for orig in polilinhas:
                if isinstance(orig, np.ndarray):
                    assert not np.shares_memory(ao, orig), "aliasing indevido entre saida e entrada"
    return obt


# --- Testes ---
def test_vazios_sem_grupos_lista_plana_e_aliasing():
    """Lista vazia, sem grupos, lista plana com furo, polilinhas < 2 pts e sem aliasing."""
    g_furo = [_quad(0.0, 0.0, 4.0, 4.0), _quad(1.0, 1.0, 3.0, 3.0)]
    pols = [np.array([[2.0, 2.0], [2.5, 2.5]]), np.array([[-1.0, 2.0], [5.0, 2.0]]),
            np.array([[10.0, 10.0], [11.0, 11.0]]), np.array([[0.0, 0.0]])]
    assert _checar([], [g_furo]) == []
    _checar(pols, [], checar_aliasing=True)
    _checar(pols, [[]], checar_aliasing=True)
    _checar(pols, g_furo, encolher=5e-4, checar_aliasing=True)
    _checar(pols, [g_furo], encolher=0.0, checar_aliasing=True)


@pytest.mark.parametrize("n_grupos", [1, 7, 8, 9, 721])
@pytest.mark.parametrize("encolher", [0.0, 5e-4])
def test_contagens_grupos_1_7_8_9_721_e_multipontos(n_grupos: int, encolher: float):
    """Grupos 1, 7, 8, 9 (fronteira do limiar) e 721; `encolher` 0 e 5e-4; 2 e mais pontos."""
    rng = np.random.default_rng(1000 + n_grupos)
    cols = max(1, int(math.ceil(math.sqrt(n_grupos))))
    grupos = [[_quad((i % cols) * 2.5, (i // cols) * 2.5, (i % cols) * 2.5 + 1.0, (i // cols) * 2.5 + 1.0)] for i in range(n_grupos)]
    lim = cols * 2.5 + 2.0
    pols = [np.array([[-2.0, 0.5], [lim, 0.5]]), np.array([[0.2, 0.2], [0.8, 0.8]]),
            np.array([[-5.0, -5.0], [-4.0, -4.0]]), np.array([[-1.0, 0.3], [0.5, 0.3], [0.5, 2.8], [3.0, 2.8], [3.0, -1.0]]),
            np.array([[0.2, 0.2], [0.2, 0.2], [3.0, 0.2]])]
    for _ in range(40):
        k = int(rng.integers(2, 6))
        pols.append(rng.uniform(-2.0, lim, (1, 2)) + rng.uniform(-1.5, 1.5, (k, 2)))
    _checar(pols, grupos, encolher=encolher, checar_aliasing=(n_grupos == 9))


def test_sobrepoe_poli_borda_exata_e_1ulp_mata_lt():
    """Prova `sobrepoe_poli` pelo efeito; mata mutante `<` no lugar de `<=` nos 4 lados."""
    for encolher in (0.0, 5e-4):
        pad = encolher + 1e-5
        x_l, x_r, y_b, y_t = 10.0, 12.0, 20.0, 22.0
        gx0, gx1, gy0, gy1 = x_l + pad, x_r - pad, y_b + pad, y_t - pad
        grupos = [[_quad(gx0, gy0, gx1, gy1)]]
        grupos.extend([_quad(float(i * 4), 0.0, float(i * 4) + 1.0, 1.0)] for i in range(11))
        grupos.append([_quad(40.0, 40.0, 41.0, 41.0)])
        xm, ym = 0.5 * (gx0 + gx1), 0.5 * (gy0 + gy1)

        xl_out, xl_in = math.nextafter(x_l, -math.inf), math.nextafter(x_l, math.inf)
        xr_out, xr_in = math.nextafter(x_r, math.inf), math.nextafter(x_r, -math.inf)
        yb_out, yb_in = math.nextafter(y_b, -math.inf), math.nextafter(y_b, math.inf)
        yt_out, yt_in = math.nextafter(y_t, math.inf), math.nextafter(y_t, -math.inf)
        assert xl_out + pad < gx0 and x_l + pad == gx0 and xl_in + pad > gx0
        assert xr_out - pad > gx1 and x_r - pad == gx1 and xr_in - pad < gx1
        assert yb_out + pad < gy0 and y_b + pad == gy0 and yb_in + pad > gy0
        assert yt_out - pad > gy1 and y_t - pad == gy1 and yt_in - pad < gy1

        pts_in = [(x_l, ym), (xl_in, ym), (x_r, ym), (xr_in, ym), (xm, y_b), (xm, yb_in), (xm, y_t), (xm, yt_in), (x_l, y_b)]
        pts_out = [(xl_out, ym), (xr_out, ym), (xm, yb_out), (xm, yt_out)]
        probes = [np.array([[x, y], [x, y]]) for x, y in pts_in + pts_out]
        obt = _checar(probes, grupos, encolher=encolher)
        assert len(obt) == len(pts_out)


def test_borda_celula_grade_64x64_regressao():
    """Regressao de fronteiras `k * L / 64` (exatas e arredondadas).
    Mutante sem margem de 1 celula e equivalente; teste cobre apenas regressao de borda."""
    pad = 5e-4 + 1e-5
    for ux0, L in ((0.3, 13.7), (0.0, 64.0)):
        cell = L / 64.0
        grupos = [[_quad(ux0, ux0, ux0 + 0.05, ux0 + 0.05)], [_quad(ux0 + L - 0.05, ux0 + L - 0.05, ux0 + L, ux0 + L)]]
        pols = []
        for k in (1, 2, 3, 6, 8, 12, 17, 24, 29, 32, 48, 63):
            bx, bx_up = ux0 + k * cell, math.nextafter(ux0 + k * cell, math.inf)
            grupos.append([_quad(bx, ux0 + 0.5 * L, bx + 0.1, ux0 + 0.5 * L + 0.1)])
            grupos.append([_quad(bx_up, ux0 + 0.25 * L, bx_up + 0.1, ux0 + 0.25 * L + 0.1)])
            grupos.append([_quad(ux0 + 0.75 * L, bx, ux0 + 0.75 * L + 0.1, bx + 0.1)])
            pols.extend([
                np.array([[bx - 0.5 * pad, ux0 + 0.5 * L + 0.05], [bx + 0.05, ux0 + 0.5 * L + 0.05]]),
                np.array([[bx - pad, ux0 + 0.5 * L + 0.05], [bx - pad, ux0 + 0.5 * L + 0.05]]),
                np.array([[bx_up - pad, ux0 + 0.25 * L + 0.05], [bx_up - pad, ux0 + 0.25 * L + 0.05]]),
                np.array([[ux0 + 0.75 * L + 0.05, bx - pad], [ux0 + 0.75 * L + 0.05, bx - pad]]),
            ])
        _checar(pols, grupos, encolher=5e-4)


def test_fora_uniao_e_assimetria_xy_mata_clip_e_troca_xy():
    """Fora da uniao e assimetria X/Y; mata mutantes grade sem clip e indice X/Y trocado."""
    grupos = [[_quad(80.0 + i * 2.0, 1.0, 81.2 + i * 2.0, 6.0)] for i in range(10)]
    grupos.append([_quad(0.0, 99.0, 1.0, 100.0)])
    pols = [np.array(seg) for seg in (
        [[79.0, 3.5], [102.0, 3.5]], [[84.5, -2.0], [84.5, 8.0]], [[3.5, 80.0], [3.5, 95.0]],
        [[-1e5, 3.5], [-9e4, 3.5]], [[1e5, 3.5], [1.1e5, 3.5]],
        [[85.0, -1e5], [85.0, -9e4]], [[85.0, 1e5], [85.0, 1.1e5]],
        [[-500.0, 99.5], [5.0, 99.5]], [[95.0, -500.0], [95.0, 500.0]],
    )]
    assert len(_checar(pols, grupos, encolher=5e-4)) > len(pols)


def test_coordenadas_extremos_1e19_1e21_mata_sem_clip_interno():
    """Mata mutante sem clip interno (`np.clip` de `pmin`/`pmax` antes de `floor`/int64).
    13 grupos em [0,100]^2 e pols com |x| em 1e19..1e21 evitam overflow para INT64_MIN."""
    grupos = [[_quad(0.0, 0.0, 2.0, 2.0)], [_quad(98.0, 98.0, 100.0, 100.0)],
              *([_quad(10.0 + i * 8.0, 48.0, 12.0 + i * 8.0, 52.0)] for i in range(5)),
              *([_quad(54.0 + i * 7.0, 48.0, 56.0 + i * 7.0, 52.0)] for i in range(6))]
    assert len(grupos) == 13
    pols = [np.array(seg, dtype=float) for seg in (
        [[50.0, 50.0], [1e21, 50.0]], [[-1e21, 50.0], [50.0, 50.0]], [[50.0, 50.0], [-1e21, 50.0]],
        [[50.0, 50.0], [1e19, 50.0]], [[50.0, 50.0], [2e19, 50.0]], [[50.0, 50.0], [1e20, 50.0]],
        [[-2e19, 50.0], [50.0, 50.0]], [[50.0, 50.0], [-2e19, 50.0]], [[50.0, 50.0], [-1e20, 50.0]],
    )]
    obt = _checar(pols, grupos, encolher=5e-4)
    assert len(obt) > len(pols)


def test_grupo_isolado_contagem_um_mata_ge2():
    """Grupos isolados (regressao); sozinho nao mata `soma >= 2` (margem gera soma >= 4).
    Quem mata `soma >= 2` e `test_canto_degenerado_soma_um_mata_ge2`."""
    grupos = [[_quad(0.0, 0.0, 0.2, 0.2)], [_quad(99.8, 99.8, 100.0, 100.0)]]
    grupos.extend([_quad(12.0 + i * 11.0, 15.0 + ((i * 23) % 70), 12.3 + i * 11.0, 15.3 + ((i * 23) % 70))] for i in range(8))
    pad = 5e-4 + 1e-5
    pols = [np.array(seg) for seg in (
        [[-0.5, 0.1], [0.5, 0.1]], [[-pad, -pad], [-pad, -pad]], [[99.5, 99.9], [100.5, 99.9]],
        [[12.0 - pad, 15.0 - pad], [12.0 - pad, 15.0 - pad]], [[11.8, 15.15], [12.5, 15.15]], [[45.0, 45.0], [46.0, 46.0]],
    )]
    _checar(pols, grupos, encolher=5e-4)


def test_canto_degenerado_soma_um_mata_ge2():
    """Mata mutante candidata exigindo `soma >= 2` em vez de `> 0`.
    Segmento em x=64 e ponto (64+pad,64+pad) dao soma==1 em (63,63); ref descarta, mutante copia."""
    encolher = 5e-4
    pad = max(0.0, encolher) + 1e-5
    grupos = [[_quad(0.0, 0.0, 1.0, 1.0)],
              *([_quad(4.0 + i * 4.0, 4.0 + i * 4.0, 5.0 + i * 4.0, 5.0 + i * 4.0)] for i in range(8)),
              [np.array([[64.0, 60.0], [64.0, 62.0], [64.0, 64.0]], dtype=float)]]
    assert len(grupos) == 10
    pols = [np.array([[64.0 + pad, 64.0 + pad], [64.0 + pad, 64.0 + pad]], dtype=float)]
    obt = _checar(pols, grupos, encolher=encolher)
    assert obt == []


def test_caixas_degeneradas_e_coordenadas_enormes_negativas():
    """Caixa uniao degenerada (largura 0, altura 0, nao finita) e coordenadas enormes/negativas."""
    g_vert = [[np.array([[2.5, float(i)], [2.5, float(i) + 0.5], [2.5, float(i) + 1.0]])] for i in range(10)]
    _checar([np.array([[0.0, 0.5], [5.0, 0.5]]), np.array([[2.5, 3.0], [2.5, 3.0]])], g_vert, encolher=5e-4)
    g_hor = [[np.array([[float(i), -3.0], [float(i) + 0.5, -3.0], [float(i) + 1.0, -3.0]])] for i in range(10)]
    _checar([np.array([[1.5, -5.0], [1.5, 0.0]]), np.array([[4.0, -3.0], [4.0, -3.0]])], g_hor, encolher=0.0)
    c, d = 1e308, 1e294
    g_inf = [[_quad(-c, 0.0, -c + d, d)], [_quad(c - d, 0.0, c, d)], *([_quad(float(i), 0.0, float(i) + 1.0, 1.0)] for i in range(8))]
    with np.errstate(over="ignore", invalid="ignore"):
        _checar([np.array([[0.5, -1.0], [0.5, 2.0]]), np.array([[50.0, 50.0], [51.0, 51.0]])], g_inf, encolher=5e-4)
    for ox, oy in ((-1e9, -1e9), (1e8, -1e8)):
        grupos_big = [[_quad(ox + i * 4.0, oy + (i % 3) * 10.0, ox + i * 4.0 + 1.5, oy + (i % 3) * 10.0 + 1.5)] for i in range(12)]
        pols_big = [np.array([[ox - 2.0, oy + 0.75], [ox + 50.0, oy + 0.75]]),
                    np.array([[ox + 0.5, oy + 0.5], [ox + 1.0, oy + 1.0]]), np.array([[ox - 100.0, oy - 100.0], [ox - 90.0, oy - 90.0]])]
        _checar(pols_big, grupos_big, encolher=5e-4)


@pytest.mark.skipif(not _codigo_fm2_ativo(), reason="codigo FM2 ainda nao aplicado; passa hoje e ativa com FM2")
def test_desempenho_largo_fm2():
    """Desempenho largo da spec: min(novo) <= 0.5 * min(antigo) em 300k pols x 700 grupos.
    F1-CI-TEMPO: 7 pares alternados e o minimo de cada lado (tira pausa do runner); a 1a chamada de cada (equivalencia) aquece."""
    rng = np.random.default_rng(20260413)
    grupos = [[_quad(gx, gy, gx + 0.2, gy + 0.2)] for i in range(175) for t in (i * (99.0 / 175.0),)
              for gx, gy in ((t, 0.0), (t, 99.8), (0.0, t), (99.8, t))]
    pts = np.vstack([rng.uniform(5.0, 95.0, (295_000, 2)), rng.uniform(-1.0, 101.0, (5_000, 2))])
    pols = list(np.stack([pts, pts + np.array([0.05, 0.02])], axis=1))
    assert len(recorte.recortar_fora_dos_aneis(pols, grupos, encolher=5e-4)) == len(_ref_recortar_fora_dos_aneis(pols, grupos, encolher=5e-4))
    t_ant, t_nov = [], []
    for _ in range(7):
        t0 = time.perf_counter()
        _ref_recortar_fora_dos_aneis(pols, grupos, encolher=5e-4)
        t_ant.append(time.perf_counter() - t0)
        t0 = time.perf_counter()
        recorte.recortar_fora_dos_aneis(pols, grupos, encolher=5e-4)
        t_nov.append(time.perf_counter() - t0)
    min_ant, min_nov = min(t_ant), min(t_nov)
    assert min_nov <= 0.5 * min_ant, f"FM2 lento: novo={min_nov:.3f}s > 0.5 * antigo={min_ant:.3f}s (min de 7)"
