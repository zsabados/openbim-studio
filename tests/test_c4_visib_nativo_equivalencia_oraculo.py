# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo C4: equivalencia bit a bit entre _py e C++ nativo nas 4 ops do Bloco 3b."""
from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from obim_geometria import visib_base, visib_mapa, visib_nativo, visibilidade
from openbim_app.planta2d import corte2d, leve
from openbim_app.vistas_ifc import QuadroCorte

RAIZ = Path(__file__).resolve().parent.parent
VISIB_PY = RAIZ / "geometria" / "obim_geometria" / "visibilidade.py"
_NOVAS_CHAVES = ("mapa_z_conservador", "varrer_cels_triangulos", "cull_tris", "recortar_semi_espaco")


def _bits(a: np.ndarray) -> np.ndarray:
    assert a.dtype == np.float64
    return np.ascontiguousarray(a).view(np.uint64)


def _igual_arr(obt: np.ndarray, esp: np.ndarray, *, tag: str = "") -> None:
    assert isinstance(obt, np.ndarray) and obt.shape == esp.shape and obt.dtype == esp.dtype, (
        f"{tag}: {obt.shape}/{obt.dtype} != {esp.shape}/{esp.dtype}"
    )
    if esp.dtype == np.float64:
        assert np.array_equal(_bits(obt), _bits(esp)), f"{tag}: divergencia bit a bit"
    else:
        assert np.array_equal(obt, esp), f"{tag}: divergencia inteira"


def _nc_ro(x: np.ndarray, inv: bool = False) -> np.ndarray:
    if x.ndim == 1:
        arr = (x[::-1] if inv else x).repeat(2)
        out = arr[::-2] if inv else arr[::2]
    else:
        arr = np.asfortranarray((x[::-1, ::-1] if inv else x).repeat(2, 0).repeat(2, 1))
        out = arr[::-2, ::-2] if inv else arr[::2, ::2]
    out.setflags(write=False)
    return out


def _mod_nativo():
    try:
        mod = importlib.import_module("obimvisib")
    except ImportError:
        pytest.skip("obimvisib nao compilado em PYTHONPATH")
    if getattr(mod, "versao", lambda: None)() != visib_nativo.VERSAO_ESPERADA:
        pytest.skip("versao obimvisib incompativel")
    return mod


def _malha_sintetica(seed: int = 42, n: int = 12):
    rng = np.random.default_rng(seed)
    P = rng.uniform(-5.0, 5.0, (n * 4, 3))
    P[0] = [-0.0, -0.0, -0.0]
    P[1] = [1.0, -0.0, 0.0]
    P[2] = [0.0, 1.0, -0.0]
    Tw = rng.integers(0, len(P), (n * 3, 3), dtype=np.int64)
    Tw[0] = [0, 1, 2]
    return P, Tw


def test_c4_ast_visibilidade_limpa_e_chaves():
    cod = VISIB_PY.read_text(encoding="utf-8")
    for no in ast.walk(ast.parse(cod)):
        nomes = (
            [al.name for al in no.names]
            if isinstance(no, ast.Import)
            else ([no.module or "", *(al.name for al in no.names)] if isinstance(no, ast.ImportFrom) else [])
        )
        assert all("visib_nativo" not in n and "obimvisib" not in n for n in nomes), f"import proibido: {nomes}"
    assert "_mapa_z_conservador" in cod
    chaves = visib_nativo.obter_chamadas_py()
    assert all(k in chaves for k in _NOVAS_CHAVES)


@pytest.mark.parametrize("inv", [False, True], ids=["stride_pos", "stride_neg"])
def test_c4_equivalencia_bit_a_bit_4_ops(monkeypatch, inv):
    mod = _mod_nativo()
    P, Tw = _malha_sintetica(seed=2026, n=30)
    prep = visib_base._preparar_triangulos_py(P, Tw)
    A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, tv, _ = prep
    mn_x, mx_x = float(tx0.min()), float(tx1.max())
    mn_y, mx_y = float(ty0.min()), float(ty1.max())
    dx_dom, dy_dom = max(mx_x - mn_x, 0.0), max(mx_y - mn_y, 0.0)
    res_c = 0.05

    A_i, gx_i, gy_i = _nc_ro(A, inv), _nc_ro(gx, inv), _nc_ro(gy, inv)
    nx_i, ny_i, cc_i = _nc_ro(nx_, inv), _nc_ro(ny_, inv), _nc_ro(cc_, inv)
    tx0_i, tx1_i, ty0_i, ty1_i = _nc_ro(tx0, inv), _nc_ro(tx1, inv), _nc_ro(ty0, inv), _nc_ro(ty1, inv)

    # 1. mapa_z_conservador (mesma entrada com stride positivo ou negativo para ambos)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    zf_py, wc_py, hc_py = visib_mapa._mapa_z_conservador(
        A_i, gx_i, gy_i, nx_i, ny_i, cc_i, tx0_i, tx1_i, ty0_i, ty1_i, mn_x, mn_y, mx_x, mx_y, res_c
    )
    assert visib_nativo.obter_chamadas_py()["mapa_z_conservador"] == 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", mod)
    visib_nativo.zerar_chamadas_py()
    zf_nat, wc_nat, hc_nat = visib_mapa._mapa_z_conservador(
        A_i, gx_i, gy_i, nx_i, ny_i, cc_i, tx0_i, tx1_i, ty0_i, ty1_i, mn_x, mn_y, mx_x, mx_y, res_c
    )
    assert visib_nativo.obter_chamadas_py()["mapa_z_conservador"] == 0
    assert (wc_nat, hc_nat) == (wc_py, hc_py)
    _igual_arr(zf_nat, zf_py, tag=f"mapa_z_{inv}")

    # 2. varrer_cels_triangulos
    cand_i = _nc_ro(np.arange(0, len(A), 2, dtype=np.int64), inv)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    var_py = visib_mapa._varrer_cels_triangulos(
        cand_i, nx_i, ny_i, cc_i, tx0_i, tx1_i, ty0_i, ty1_i, mn_x, mn_y, res_c, wc_py, hc_py
    )
    assert visib_nativo.obter_chamadas_py()["varrer_cels_triangulos"] == 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    visib_nativo.zerar_chamadas_py()
    var_nat = visib_mapa._varrer_cels_triangulos(
        cand_i, nx_i, ny_i, cc_i, tx0_i, tx1_i, ty0_i, ty1_i, mn_x, mn_y, res_c, wc_py, hc_py
    )
    assert visib_nativo.obter_chamadas_py()["varrer_cels_triangulos"] == 0
    for idx, (o, e) in enumerate(zip(var_nat, var_py)):
        _igual_arr(o, e, tag=f"varrer[{idx}]_{inv}")

    # 3. cull_tris
    kept_i = _nc_ro(np.arange(0, len(A), dtype=np.int64), inv)
    ea_i = _nc_ro(P[tv[:10, 0]], inv)
    eb_i = _nc_ro(P[tv[:10, 1]], inv)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    cull_py = visibilidade._cull_tris(kept_i, ea_i, eb_i, tx0_i, tx1_i, ty0_i, ty1_i, mn_x, mn_y, dx_dom, dy_dom)
    assert visib_nativo.obter_chamadas_py()["cull_tris"] == 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    visib_nativo.zerar_chamadas_py()
    cull_nat = visibilidade._cull_tris(kept_i, ea_i, eb_i, tx0_i, tx1_i, ty0_i, ty1_i, mn_x, mn_y, dx_dom, dy_dom)
    assert visib_nativo.obter_chamadas_py()["cull_tris"] == 0
    _igual_arr(cull_nat, cull_py, tag=f"cull_tris_{inv}")

    # 4. recortar_semi_espaco (cruzamento, all_zer com only_pos, all_in, all_out, plane_w)
    V_rec = np.array([
        [-1.0, -1.0, -1.0], [1.0, -1.0, 1.0], [1.0, 1.0, 0.0], [-1.0, 1.0, 0.0],
        [0.0, 0.0, 0.0], [0.5, 0.0, 0.0], [0.5, 0.5, 0.0], [2.0, 0.0, 2.0],
        [-2.0, 0.0, -2.0], [0.0, -2.0, -0.5],
    ], dtype=np.float64)
    T_rec = np.array([
        [0, 1, 2], [0, 2, 3], [2, 4, 5], [4, 5, 6], [5, 6, 7], [0, 8, 9], [8, 9, 1],
    ], dtype=np.int64)
    V_ri, T_ri = _nc_ro(V_rec, inv), _nc_ro(T_rec, inv)
    for pw in (None, 0.0, -1.5):
        s_ri = _nc_ro(V_rec[:, 2] - (pw if pw is not None else 0.0), inv)
        monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
        visib_nativo.zerar_chamadas_py()
        v_py, t_py = visib_base._recortar_semi_espaco(V_ri, T_ri, s_ri, plane_w=pw)
        assert visib_nativo.obter_chamadas_py()["recortar_semi_espaco"] == 1

        monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
        visib_nativo.zerar_chamadas_py()
        v_nat, t_nat = visib_base._recortar_semi_espaco(V_ri, T_ri, s_ri, plane_w=pw)
        assert visib_nativo.obter_chamadas_py()["recortar_semi_espaco"] == 0
        _igual_arr(v_nat, v_py, tag=f"recorte_V_{pw}_{inv}")
        _igual_arr(t_nat, t_py, tag=f"recorte_T_{pw}_{inv}")


def test_c4_extremos_noconvert_validacoes_e_import_error(monkeypatch):
    mod = _mod_nativo()
    P, Tw = _malha_sintetica(seed=7, n=6)
    A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, _, tv, _ = visib_base._preparar_triangulos_py(P, Tw)

    # noconvert: TypeError em dtypes/ndims errados
    with pytest.raises(TypeError):
        mod.mapa_z_conservador(A.astype(np.float32), gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 5.0, 5.0, 0.1)
    with pytest.raises(TypeError):
        mod.varrer_cels_triangulos(np.array([0], np.int32), nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 0.1, 20, 20)
    with pytest.raises(TypeError):
        mod.cull_tris(np.array([0], np.int32), P[:2], P[2:4], tx0[:1], tx1[:1], ty0[:1], ty1[:1], -5.0, -5.0, 10.0, 10.0, 512)
    with pytest.raises(TypeError):
        mod.recortar_semi_espaco(P.astype(np.float32), Tw, P[:, 2], None, 1e-12)
    with pytest.raises(TypeError):
        mod.recortar_semi_espaco(P, Tw.astype(np.int32), P[:, 2], None, 1e-12)

    # Validacoes e extremos: mapa_z_conservador (nt=0 e invalidos)
    zf0 = mod.mapa_z_conservador(
        np.zeros((0, 3), np.float64), np.zeros(0), np.zeros(0),
        np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3)),
        np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0),
        0.0, 0.0, 1.0, 1.0, 0.5,
    )
    zf0_py, _, _ = visib_mapa._mapa_z_conservador_py(
        np.zeros((0, 3), np.float64), np.zeros(0), np.zeros(0),
        np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3)),
        np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0),
        0.0, 0.0, 1.0, 1.0, 0.5,
    )
    _igual_arr(zf0, zf0_py, tag="mapa_z_nt0")
    with pytest.raises(ValueError):
        mod.mapa_z_conservador(A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 5.0, 5.0, 0.0)
    with pytest.raises(ValueError):
        mod.mapa_z_conservador(A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, 5.0, -5.0, 0.0, 5.0, 0.1)
    with pytest.raises(ValueError):
        mod.mapa_z_conservador(A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, 0.0, 0.0, 1e9, 1e9, 0.001)

    # Extremos varrer_cels_triangulos: cand vazio e negativo
    v_emp = mod.varrer_cels_triangulos(np.zeros(0, np.int64), nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 0.1, 20, 20)
    assert all(len(x) == 0 for x in v_emp)
    with pytest.raises(IndexError):
        mod.varrer_cels_triangulos(np.array([-1], np.int64), nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 0.1, 20, 20)
    with pytest.raises(IndexError):
        mod.varrer_cels_triangulos(np.array([len(A)], np.int64), nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 0.1, 20, 20)

    # Extremos cull_tris: vazio, (ne, 2), dx=dy=0, n<=0, NaN em ea_
    assert len(mod.cull_tris(np.zeros(0, np.int64), P[:2, :2], P[2:4, :2], np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0), 0.0, 0.0, 0.0, 0.0, 512)) == 0
    assert len(mod.cull_tris(np.array([0], np.int64), np.zeros((0, 2)), np.zeros((0, 2)), tx0[:1], tx1[:1], ty0[:1], ty1[:1], 0.0, 0.0, 0.0, 0.0, 512)) == 0
    c_2d = mod.cull_tris(np.array([0], np.int64), np.array([[0.0, 0.0]]), np.array([[0.0, 0.0]]),
                         np.array([0.0]), np.array([0.0]), np.array([0.0]), np.array([0.0]), 0.0, 0.0, 0.0, 0.0, 512)
    c_2d_py = visib_mapa._cull_tris_py(np.array([0], np.int64), np.array([[0.0, 0.0]]), np.array([[0.0, 0.0]]),
                                       np.array([0.0]), np.array([0.0]), np.array([0.0]), np.array([0.0]), 0.0, 0.0, 0.0, 0.0, 512)
    _igual_arr(c_2d, c_2d_py, tag="cull_dx0_dy0_ne2")
    ea_nan = np.array([[np.nan, 0.0], [0.0, 0.0]], np.float64)
    eb_nan = np.array([[1.0, 1.0], [1.0, 1.0]], np.float64)
    _igual_arr(
        mod.cull_tris(np.array([0], np.int64), ea_nan, eb_nan, np.array([0.0]), np.array([1.0]), np.array([0.0]), np.array([1.0]), 0.0, 0.0, 1.0, 1.0, 512),
        visib_mapa._cull_tris_py(np.array([0], np.int64), ea_nan, eb_nan, np.array([0.0]), np.array([1.0]), np.array([0.0]), np.array([1.0]), 0.0, 0.0, 1.0, 1.0, 512),
        tag="cull_nan",
    )
    with pytest.raises(ValueError):
        mod.cull_tris(np.array([0], np.int64), P[:2], P[2:4], tx0[:1], tx1[:1], ty0[:1], ty1[:1], -5.0, -5.0, 10.0, 10.0, 0)
    with pytest.raises(ValueError):
        mod.cull_tris(np.array([0], np.int64), P[:2], P[2:4], tx0[:2], tx1[:2], ty0[:2], ty1[:2], -5.0, -5.0, 10.0, 10.0, 512)

    # Extremos recortar_semi_espaco: NaN em s, all-zero |s|<=eps, plane_w=NaN/inf, s.shape!=(nV,)
    V_z = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 1]], np.float64)
    T_z = np.array([[0, 1, 2], [1, 2, 3]], np.int64)
    s_nan = np.array([0.0, np.nan, 0.0, 1.0], np.float64)
    v_n, t_n = mod.recortar_semi_espaco(V_z, T_z, s_nan, None, 1e-12)
    v_np, t_np = visib_base._recortar_semi_espaco_py(V_z, T_z, s_nan, plane_w=None, eps=1e-12)
    _igual_arr(v_n, v_np, tag="recorte_nan_V")
    _igual_arr(t_n, t_np, tag="recorte_nan_T")
    s_az = np.array([5e-13, -5e-13, 0.0, 0.0], np.float64)
    v_az, t_az = mod.recortar_semi_espaco(V_z, T_z, s_az, None, 1e-12)
    v_azp, t_azp = visib_base._recortar_semi_espaco_py(V_z, T_z, s_az, plane_w=None, eps=1e-12)
    _igual_arr(v_az, v_azp, tag="recorte_allzero_V")
    _igual_arr(t_az, t_azp, tag="recorte_allzero_T")
    for bad_pw in (np.nan, np.inf, -np.inf):
        with pytest.raises(ValueError):
            mod.recortar_semi_espaco(V_z, T_z, s_az, bad_pw, 1e-12)
    with pytest.raises(ValueError):
        mod.recortar_semi_espaco(V_z, T_z, np.zeros(len(V_z) - 1, np.float64), None, 1e-12)
    with pytest.raises(IndexError):
        mod.recortar_semi_espaco(P, np.array([[0, 1, len(P)]], np.int64), P[:, 2], None, 1e-12)
    with pytest.raises(ValueError):
        mod.recortar_semi_espaco(P, Tw, P[:, 2], None, -1.0)

    # OBIM_VISIB_NATIVO=1 sem simbolo -> ImportError sem fallback Python
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    fake = SimpleNamespace(versao=lambda: visib_nativo.VERSAO_ESPERADA, flags_fp=lambda: "")
    for broken in (None, fake):
        monkeypatch.setitem(sys.modules, "obimvisib", broken)
        visib_nativo.zerar_chamadas_py()
        with pytest.raises(ImportError):
            visib_mapa._mapa_z_conservador(A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 5.0, 5.0, 0.1)
        with pytest.raises(ImportError):
            visib_mapa._varrer_cels_triangulos(np.array([0], np.int64), nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 0.1, 20, 20)
        with pytest.raises(ImportError):
            visib_mapa._cull_tris_dispatch(np.array([0], np.int64), P[:2], P[2:4], tx0[:1], tx1[:1], ty0[:1], ty1[:1], -5.0, -5.0, 10.0, 10.0)
        with pytest.raises(ImportError):
            visib_base._recortar_semi_espaco(np.array([[0, 0, -1], [1, 0, 1], [0, 1, 0]], np.float64), np.array([[0, 1, 2]], np.int64), np.array([-1.0, 1.0, 0.0]))
        assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())


def test_c4_pipeline_corte_memo_e_podas_bit_a_bit(monkeypatch):
    mod = _mod_nativo()
    P1 = np.array([[0, 1, 0], [3, 1, 0], [3, 1, 2.5], [0, 1, 2.5], [0, 1.2, 0], [3, 1.2, 0], [3, 1.2, 2.5], [0, 1.2, 2.5]], np.float64)
    T = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6], [0, 4, 5], [0, 5, 1], [3, 2, 6], [3, 6, 7], [0, 3, 7], [0, 7, 4], [1, 5, 6], [1, 6, 2]], np.int64)
    P2 = P1 + np.array([1.0, 1.5, 0.0])
    P3 = P1 + np.array([-0.5, -1.1, 0.0])
    P_longe_xy = P1 + np.array([20.0, 1.5, 0.0])
    P_atras = P1 + np.array([1.0, 3.0, 0.0])
    P_fora_w = P1 + np.array([0.0, -5.0, 0.0])
    P_fora_prof = P1 + np.array([0.0, 8.0, 0.0])
    P_fora_jan = P1 + np.array([30.0, 1.5, 0.0])

    def _m(P_v):
        return leve.Malha(P_v, T, None, (P_v.min(0), P_v.max(0)))

    malhas1 = {
        "frente": _m(P1), "tras": _m(P2), "corte": _m(P3),
        "longe": _m(P_longe_xy), "atras": _m(P_atras),
        "fora_w": _m(P_fora_w), "fora_prof": _m(P_fora_prof), "fora_jan": _m(P_fora_jan),
    }
    q = QuadroCorte(origem=(0.0, 0.0, 0.0), u=(1.0, 0.0, 0.0), v=(0.0, 0.0, 1.0), w=(0.0, -1.0, 0.0),
                    janela=(-1.0, 5.0, -1.0, 4.0), profundidade=4.0, vertical=True)

    # Passo 1 + Passo 2 com memo (exercita poda corte2d.py:208-225 e visibilidade.py pre-poda)
    malhas2 = {**malhas1, "frente": _m(P1 + np.array([0.5, 0.0, 0.0]))}
    memo_py, memo_nat = {}, {}

    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    corte2d.preparar_corte(malhas1, q, memo=memo_py)
    out_py = corte2d.preparar_corte(malhas2, q, memo=memo_py)
    out_zero = corte2d.preparar_corte(malhas2, q)
    assert visib_nativo.obter_chamadas_py()["mapa_z_conservador"] >= 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", mod)
    visib_nativo.zerar_chamadas_py()
    corte2d.preparar_corte(malhas1, q, memo=memo_nat)
    out_nat = corte2d.preparar_corte(malhas2, q, memo=memo_nat)
    assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())

    for g in ("frente", "tras", "corte"):
        _igual_arr(out_nat[g]["segs"], out_py[g]["segs"], tag=f"{g}_segs")
        _igual_arr(out_nat[g]["ar"], out_py[g]["ar"], tag=f"{g}_ar")
        _igual_arr(out_nat[g]["segs"], out_zero[g]["segs"], tag=f"{g}_zero_segs")
        _igual_arr(out_nat[g]["ar"], out_zero[g]["ar"], tag=f"{g}_zero_ar")
    assert out_nat["fora_w"] is None and out_nat["fora_prof"] is None and out_nat["fora_jan"] is None

    # Pre-poda visibilidade.py diretamente (w > 0, w < -prof, fora janela)
    vis_py_args = ([(P1, T), (P_fora_w, T), (P_fora_prof, T), (P_fora_jan, T)], q)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    lv_py = visibilidade.linhas_visiveis_vista(*vis_py_args, profundidade=4.0, janela=(-1.0, 5.0, -1.0, 4.0))
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    lv_nat = visibilidade.linhas_visiveis_vista(*vis_py_args, profundidade=4.0, janela=(-1.0, 5.0, -1.0, 4.0))
    assert lv_py[1:] == [[], [], []] and lv_nat[1:] == [[], [], []]
    assert len(lv_nat[0]) == len(lv_py[0])
    for s_n, s_p in zip(lv_nat[0], lv_py[0]):
        _igual_arr(s_n, s_p, tag="vista_prepoda")
