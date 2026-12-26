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


def test_c4_equivalencia_bit_a_bit_4_ops(monkeypatch):
    mod = _mod_nativo()
    P, Tw = _malha_sintetica(seed=2026, n=30)
    prep = visib_base._preparar_triangulos_py(P, Tw)
    A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, tv, _ = prep
    mn_x, mx_x = float(tx0.min()), float(tx1.max())
    mn_y, mx_y = float(ty0.min()), float(ty1.max())
    dx_dom, dy_dom = max(mx_x - mn_x, 0.0), max(mx_y - mn_y, 0.0)
    res_c = 0.05

    # 1. mapa_z_conservador
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    zf_py, wc_py, hc_py = visib_mapa._mapa_z_conservador(
        A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, mn_x, mn_y, mx_x, mx_y, res_c
    )
    assert visib_nativo.obter_chamadas_py()["mapa_z_conservador"] == 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", mod)
    visib_nativo.zerar_chamadas_py()
    zf_nat, wc_nat, hc_nat = visib_mapa._mapa_z_conservador(
        _nc_ro(A, True), _nc_ro(gx, True), _nc_ro(gy, True),
        _nc_ro(nx_, True), _nc_ro(ny_, True), _nc_ro(cc_, True),
        _nc_ro(tx0, True), _nc_ro(tx1, True), _nc_ro(ty0, True), _nc_ro(ty1, True),
        mn_x, mn_y, mx_x, mx_y, res_c,
    )
    # Reverte inversao: testa tambem contiguo + nao-contiguo sem inversao
    zf_nat2, wc_nat2, hc_nat2 = visib_mapa._mapa_z_conservador(
        _nc_ro(A), _nc_ro(gx), _nc_ro(gy), _nc_ro(nx_), _nc_ro(ny_), _nc_ro(cc_),
        _nc_ro(tx0), _nc_ro(tx1), _nc_ro(ty0), _nc_ro(ty1),
        mn_x, mn_y, mx_x, mx_y, res_c,
    )
    assert visib_nativo.obter_chamadas_py()["mapa_z_conservador"] == 0
    assert (wc_nat2, hc_nat2) == (wc_py, hc_py)
    _igual_arr(zf_nat2, zf_py, tag="mapa_z")
    assert zf_nat.shape == zf_py.shape

    # 2. varrer_cels_triangulos
    cand = np.arange(0, len(A), 2, dtype=np.int64)
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    var_py = visib_mapa._varrer_cels_triangulos(
        cand, nx_, ny_, cc_, tx0, tx1, ty0, ty1, mn_x, mn_y, res_c, wc_py, hc_py
    )
    assert visib_nativo.obter_chamadas_py()["varrer_cels_triangulos"] == 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    visib_nativo.zerar_chamadas_py()
    var_nat = visib_mapa._varrer_cels_triangulos(
        _nc_ro(cand), _nc_ro(nx_), _nc_ro(ny_), _nc_ro(cc_),
        _nc_ro(tx0), _nc_ro(tx1), _nc_ro(ty0), _nc_ro(ty1),
        mn_x, mn_y, res_c, wc_py, hc_py,
    )
    assert visib_nativo.obter_chamadas_py()["varrer_cels_triangulos"] == 0
    for idx, (o, e) in enumerate(zip(var_nat, var_py)):
        _igual_arr(o, e, tag=f"varrer[{idx}]")

    # 3. cull_tris
    kept = np.arange(0, len(A), dtype=np.int64)
    ea_ = P[tv[:10, 0]]
    eb_ = P[tv[:10, 1]]
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    cull_py = visibilidade._cull_tris(kept, ea_, eb_, tx0, tx1, ty0, ty1, mn_x, mn_y, dx_dom, dy_dom)
    assert visib_nativo.obter_chamadas_py()["cull_tris"] == 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    visib_nativo.zerar_chamadas_py()
    cull_nat = visibilidade._cull_tris(
        _nc_ro(kept), _nc_ro(ea_), _nc_ro(eb_),
        _nc_ro(tx0), _nc_ro(tx1), _nc_ro(ty0), _nc_ro(ty1),
        mn_x, mn_y, dx_dom, dy_dom,
    )
    assert visib_nativo.obter_chamadas_py()["cull_tris"] == 0
    _igual_arr(cull_nat, cull_py, tag="cull_tris")

    # 4. recortar_semi_espaco (cruzamento, all_zer com only_pos, all_in, all_out, plane_w)
    V_rec = np.array([
        [-1.0, -1.0, -1.0], [1.0, -1.0, 1.0], [1.0, 1.0, 0.0], [-1.0, 1.0, 0.0],
        [0.0, 0.0, 0.0], [0.5, 0.0, 0.0], [0.5, 0.5, 0.0], [2.0, 0.0, 2.0],
        [-2.0, 0.0, -2.0], [0.0, -2.0, -0.5],
    ], dtype=np.float64)
    T_rec = np.array([
        [0, 1, 2], [0, 2, 3], [2, 4, 5], [4, 5, 6], [5, 6, 7], [0, 8, 9], [8, 9, 1],
    ], dtype=np.int64)
    for pw in (None, 0.0, -1.5):
        s_rec = V_rec[:, 2] - (pw if pw is not None else 0.0)
        monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
        visib_nativo.zerar_chamadas_py()
        v_py, t_py = visib_base._recortar_semi_espaco(V_rec, T_rec, s_rec, plane_w=pw)
        assert visib_nativo.obter_chamadas_py()["recortar_semi_espaco"] == 1

        monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
        visib_nativo.zerar_chamadas_py()
        v_nat, t_nat = visib_base._recortar_semi_espaco(_nc_ro(V_rec), _nc_ro(T_rec), _nc_ro(s_rec), plane_w=pw)
        assert visib_nativo.obter_chamadas_py()["recortar_semi_espaco"] == 0
        _igual_arr(v_nat, v_py, tag=f"recorte_V_{pw}")
        _igual_arr(t_nat, t_py, tag=f"recorte_T_{pw}")


def test_c4_noconvert_validacoes_e_import_error(monkeypatch):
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

    # Validacoes ValueError / IndexError
    with pytest.raises(ValueError):
        mod.mapa_z_conservador(A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 5.0, 5.0, 0.0)
    with pytest.raises(ValueError):
        mod.mapa_z_conservador(A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, 0.0, 0.0, 1e9, 1e9, 0.001)
    with pytest.raises(IndexError):
        mod.varrer_cels_triangulos(np.array([len(A)], np.int64), nx_, ny_, cc_, tx0, tx1, ty0, ty1, -5.0, -5.0, 0.1, 20, 20)
    with pytest.raises(ValueError):
        mod.cull_tris(np.array([0], np.int64), P[:2], P[2:4], tx0[:2], tx1[:2], ty0[:2], ty1[:2], -5.0, -5.0, 10.0, 10.0, 512)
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


def test_c4_pipeline_corte_bit_a_bit_nativo_vs_py(monkeypatch):
    mod = _mod_nativo()
    P1 = np.array([[0, 1, 0], [3, 1, 0], [3, 1, 2.5], [0, 1, 2.5], [0, 1.2, 0], [3, 1.2, 0], [3, 1.2, 2.5], [0, 1.2, 2.5]], np.float64)
    T = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6], [0, 4, 5], [0, 5, 1], [3, 2, 6], [3, 6, 7], [0, 3, 7], [0, 7, 4], [1, 5, 6], [1, 6, 2]], np.int64)
    P2 = P1 + np.array([1.0, 1.5, 0.0])
    P3 = P1 + np.array([0.5, -1.1, 0.0])
    malhas = {
        "frente": leve.Malha(P1, T, None, (P1.min(0), P1.max(0))),
        "tras": leve.Malha(P2, T, None, (P2.min(0), P2.max(0))),
        "corte": leve.Malha(P3, T, None, (P3.min(0), P3.max(0))),
    }
    q = QuadroCorte(origem=(0.0, 0.0, 0.0), u=(1.0, 0.0, 0.0), v=(0.0, 0.0, 1.0), w=(0.0, -1.0, 0.0),
                    janela=(-1.0, 5.0, -1.0, 4.0), profundidade=4.0, vertical=True)

    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    out_py = corte2d.preparar_corte(malhas, q)
    assert visib_nativo.obter_chamadas_py()["mapa_z_conservador"] >= 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", mod)
    visib_nativo.zerar_chamadas_py()
    out_nat = corte2d.preparar_corte(malhas, q)
    assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())
    for g in malhas:
        _igual_arr(out_nat[g]["segs"], out_py[g]["segs"], tag=f"{g}_segs")
        _igual_arr(out_nat[g]["ar"], out_py[g]["ar"], tag=f"{g}_ar")
