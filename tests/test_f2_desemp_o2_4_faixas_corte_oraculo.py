# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP-O2-4: equivalencia bit a bit de passagem_faixas_orientadas e otimizacoes em corte2d."""
from __future__ import annotations

import ast
import importlib
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import shapely

from obim_geometria import visib_base, visib_faixas, visib_mapa, visib_nativo, visibilidade
from openbim_app.planta2d import corte2d, leve
from test_f2_desemp_corte_oraculo import espiar, folha, junta, silhueta, vao
from test_f2_v2d_b2_oraculo import cx, iguais, malha, quadro, ret, rodar, solido
from test_s06_t22a_visibilidade_equivalencia_oraculo import tiras

RAIZ = Path(__file__).resolve().parent.parent
VISIB_PY = RAIZ / "geometria" / "obim_geometria" / "visibilidade.py"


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


def _prep_cena_faixas(P, Tw, a, b, ea, eb):
    prep = visib_base._preparar_triangulos_py(P, Tw)
    A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, tv, _ = prep
    d = b - a
    ex0 = np.minimum(a[:, 0], b[:, 0])
    ex1 = np.maximum(a[:, 0], b[:, 0])
    ey0 = np.minimum(a[:, 1], b[:, 1])
    ey1 = np.maximum(a[:, 1], b[:, 1])
    ezmin = np.minimum(a[:, 2], b[:, 2])
    ctx = (A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, ea, eb, ex0, ex1, ey0, ey1, ezmin)
    return tv, d, ctx


def _cena_tiras_orientadas(angulos_deg=(0.0, 37.0, 90.0, 135.0), n_por_ang=240):
    ps, ts = [], []
    n_tot = 0
    for idx, ang_d in enumerate(angulos_deg):
        v_i, t_i = tiras(
            idx * 2.0, idx * 1.5, 8.0, 0.015, n_por_ang,
            math.radians(ang_d), z0=0.2 * idx, incl=0.01,
        )
        ps.append(v_i)
        ts.append(t_i + n_tot)
        n_tot += len(v_i)
    # Arestas que cruzam as tiras em varias direcoes e alturas
    P = np.vstack(ps)
    Tw = np.vstack(ts)
    xs = np.linspace(-2.0, 12.0, 30)
    a = np.column_stack([xs, np.full_like(xs, -3.0), np.full_like(xs, -0.5)])
    b = np.column_stack([xs + 1.5, np.full_like(xs, 12.0), np.full_like(xs, 0.15)])
    ea = np.full(len(a), -1, dtype=np.int64)
    eb = np.full(len(a), -1, dtype=np.int64)
    return P, Tw, a, b, ea, eb


# --- Bloco 1: Chaves, AST, contador e ImportError ---
def test_o2_4_chaves_ast_visibilidade_limpa_e_sem_fallback(monkeypatch):
    cod = VISIB_PY.read_text(encoding="utf-8")
    for no in ast.walk(ast.parse(cod)):
        nomes = (
            [al.name for al in no.names]
            if isinstance(no, ast.Import)
            else ([no.module or "", *(al.name for al in no.names)] if isinstance(no, ast.ImportFrom) else [])
        )
        assert all("visib_nativo" not in n and "obimvisib" not in n for n in nomes), f"import proibido: {nomes}"
    assert "passagem_faixas_orientadas" in visib_nativo.obter_chamadas_py()

    P, Tw, a, b, ea, eb = _cena_tiras_orientadas((0.0,), n_por_ang=120)
    tv, d, ctx = _prep_cena_faixas(P, Tw, a, b, ea, eb)
    rem_t = np.arange(len(tv), dtype=np.int64)
    ek_idx = np.arange(len(a), dtype=np.int64)

    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    H_py = []
    visib_faixas._passagem_faixas_orientadas(P, tv, rem_t, ek_idx, a, b, d, 0.005, 1e-6, 1e-9, ctx, H_py)
    assert visib_nativo.obter_chamadas_py()["passagem_faixas_orientadas"] == 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    fake = SimpleNamespace(versao=lambda: visib_nativo.VERSAO_ESPERADA, flags_fp=lambda: "")
    for broken in (None, fake):
        monkeypatch.setitem(sys.modules, "obimvisib", broken)
        visib_nativo.zerar_chamadas_py()
        with pytest.raises(ImportError):
            visib_faixas._passagem_faixas_orientadas(P, tv, rem_t, ek_idx, a, b, d, 0.005, 1e-6, 1e-9, ctx, [])
        assert visib_nativo.obter_chamadas_py()["passagem_faixas_orientadas"] == 0


# --- Bloco 2: passagem_faixas_orientadas bit-a-bit e limites ---
def _comparar_faixas(monkeypatch, mod, P, tv, rem_t, ek_idx, a, b, d, g, tol_z, d_eps, ctx, *, tag):
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    H_py = []
    rem_py = visib_faixas._passagem_faixas_orientadas(P, tv, rem_t, ek_idx, a, b, d, g, tol_z, d_eps, ctx, H_py)
    assert visib_nativo.obter_chamadas_py()["passagem_faixas_orientadas"] == 1
    he_py, hlo_py, hhi_py = visib_mapa._compactar_H(H_py, limpar=True)

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", mod)
    visib_nativo.zerar_chamadas_py()
    H_nat = []
    rem_nat = visib_faixas._passagem_faixas_orientadas(P, tv, rem_t, ek_idx, a, b, d, g, tol_z, d_eps, ctx, H_nat)
    assert visib_nativo.obter_chamadas_py()["passagem_faixas_orientadas"] == 0
    he_nat, hlo_nat, hhi_nat = visib_mapa._compactar_H(H_nat, limpar=True)

    _igual_arr(rem_nat, rem_py, tag=f"{tag}_rem")
    _igual_arr(he_nat, he_py, tag=f"{tag}_he")
    _igual_arr(hlo_nat, hlo_py, tag=f"{tag}_hlo")
    _igual_arr(hhi_nat, hhi_py, tag=f"{tag}_hhi")
    return rem_nat, he_nat


@pytest.mark.parametrize("inv", [False, True], ids=["stride_pos", "stride_neg"])
def test_o2_4_faixas_bit_a_bit_cenas_e_strides(monkeypatch, inv):
    mod = _mod_nativo()
    P, Tw, a, b, ea, eb = _cena_tiras_orientadas((0.0, 37.0, 90.0, 135.0), n_por_ang=220)
    tv, d, ctx = _prep_cena_faixas(P, Tw, a, b, ea, eb)
    rem_t = np.arange(len(tv), dtype=np.int64)
    ek_idx = np.arange(len(a), dtype=np.int64)

    P_i = _nc_ro(P, inv)
    tv_i = _nc_ro(tv, inv)
    rem_i = _nc_ro(rem_t, inv)
    ek_i = _nc_ro(ek_idx, inv)
    a_i, b_i, d_i = _nc_ro(a, inv), _nc_ro(b, inv), _nc_ro(d, inv)
    ctx_i = tuple(_nc_ro(arr, inv) for arr in ctx)

    rem_out, he_out = _comparar_faixas(
        monkeypatch, mod, P_i, tv_i, rem_i, ek_i, a_i, b_i, d_i, 0.005, 1e-6, 1e-9, ctx_i, tag=f"multi_{inv}",
    )
    assert len(rem_out) < len(rem_t) and len(he_out) > 0


def test_o2_4_faixas_casos_especiais(monkeypatch):
    mod = _mod_nativo()
    P, Tw, a, b, ea, eb = _cena_tiras_orientadas((0.0, 37.0), n_por_ang=150)
    tv, d, ctx = _prep_cena_faixas(P, Tw, a, b, ea, eb)

    # 1. < 200 triangulos
    _comparar_faixas(
        monkeypatch, mod, P, tv, np.arange(199, dtype=np.int64), np.arange(len(a), dtype=np.int64),
        a, b, d, 0.005, 1e-6, 1e-9, ctx, tag="lt200",
    )
    # 2. ek_idx vazio
    _comparar_faixas(
        monkeypatch, mod, P, tv, np.arange(len(tv), dtype=np.int64), np.zeros(0, dtype=np.int64),
        a, b, d, 0.005, 1e-6, 1e-9, ctx, tag="ek_vazio",
    )
    # 3. Empates argmax (triangulos isosceles com arestas 0 e 1 de mesmo comprimento) + -0.0
    n_iso = 240
    pts_iso = []
    for k in range(n_iso):
        y0 = k * 0.002
        pts_iso.extend([[-0.0, y0, 0.5], [1.0, y0, 0.5], [2.0, y0, 0.5]])  # aresta 0 (1,0) == aresta 1 (1,0)
    # Deixa levemente nao-degenerado no Y para area > 0
    P_iso = np.array(pts_iso, dtype=np.float64)
    P_iso[1::3, 1] += 0.001
    P_iso[1::3, 0] = 0.0
    P_iso[2::3, 0] = 5.0
    P_iso[0::3, 0] = -0.0
    P_iso[0::3, 1] = -0.0
    Tw_iso = np.arange(len(P_iso), dtype=np.int64).reshape(-1, 3)
    a_iso = np.array([[1.0, -1.0, 0.0], [2.0, -1.0, 0.0]], dtype=np.float64)
    b_iso = np.array([[1.0, 2.0, 0.0], [2.0, 2.0, 0.0]], dtype=np.float64)
    ea_iso = np.array([-1, -1], dtype=np.int64)
    eb_iso = np.array([-1, -1], dtype=np.int64)
    tv_iso, d_iso, ctx_iso = _prep_cena_faixas(P_iso, Tw_iso, a_iso, b_iso, ea_iso, eb_iso)
    _comparar_faixas(
        monkeypatch, mod, P_iso, tv_iso, np.arange(len(tv_iso), dtype=np.int64), np.arange(len(a_iso), dtype=np.int64),
        a_iso, b_iso, d_iso, 0.002, 1e-6, 1e-9, ctx_iso, tag="empates_neg0",
    )
    # 4. e_cnt > 4_000_000 (muitas arestas cruzando um dominio alto em y com by pequeno)
    v_t, t_t = tiras(0.0, 0.0, 10.0, 0.001, 220, 0.0, z0=0.5, incl=0.0)
    a_huge = np.tile(np.array([5.0, -50.0, 0.0]), (1100, 1))
    b_huge = np.tile(np.array([5.0, 50.0, 0.0]), (1100, 1))
    ea_h = np.full(1100, -1, dtype=np.int64)
    eb_h = np.full(1100, -1, dtype=np.int64)
    tv_h, d_h, ctx_h = _prep_cena_faixas(v_t, t_t, a_huge, b_huge, ea_h, eb_h)
    rem_huge, he_huge = _comparar_faixas(
        monkeypatch, mod, v_t, tv_h, np.arange(len(tv_h), dtype=np.int64), np.arange(len(a_huge), dtype=np.int64),
        a_huge, b_huge, d_h, 0.001, 1e-6, 1e-9, ctx_h, tag="ecnt_4m",
    )
    assert len(rem_huge) == len(tv_h) and len(he_huge) == 0

    # 5. rem_t embaralhado/invertido e com duplicatas (cur_sorted == false && b0 == b1)
    v_e, t_e = tiras(0.0, 0.0, 10.0, 0.01, 240, 0.0, z0=0.5, incl=0.0)
    a_e = np.array([[2.0, 0.5, 0.0], [5.0, 1.2, 0.0], [8.0, 2.0, 0.0]], dtype=np.float64)
    b_e = np.array([[2.0, 0.501, 0.0], [5.0, 1.201, 0.0], [8.0, 2.001, 0.0]], dtype=np.float64)
    ea_e = np.full(len(a_e), -1, dtype=np.int64)
    eb_e = np.full(len(a_e), -1, dtype=np.int64)
    tv_e, d_e, ctx_e = _prep_cena_faixas(v_e, t_e, a_e, b_e, ea_e, eb_e)
    rem_inv_dup = np.concatenate([np.arange(len(tv_e) - 1, -1, -1, dtype=np.int64), np.arange(0, 40, dtype=np.int64)])
    rem_id_out, he_id_out = _comparar_faixas(
        monkeypatch, mod, v_e, tv_e, rem_inv_dup, np.arange(len(a_e), dtype=np.int64),
        a_e, b_e, d_e, 0.01, 1e-6, 1e-9, ctx_e, tag="rem_inv_dup",
    )
    assert len(rem_id_out) < len(rem_inv_dup) and len(he_id_out) > 0


def test_o2_4_faixas_noconvert_e_limites():
    mod = _mod_nativo()
    P, Tw, a, b, ea, eb = _cena_tiras_orientadas((0.0,), n_por_ang=20)
    tv, d, ctx = _prep_cena_faixas(P, Tw, a, b, ea, eb)
    A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, ea, eb, ex0, ex1, ey0, ey1, ezmin = ctx
    rem_t = np.arange(len(tv), dtype=np.int64)
    ek_idx = np.arange(len(a), dtype=np.int64)
    args = (P, tv, rem_t, ek_idx, a, b, d, ea, eb, A, gx, gy, nx_, ny_, cc_, tx0, tx1, ty0, ty1, tzmax, ex0, ex1, ey0, ey1, ezmin)

    # .noconvert() -> TypeError
    with pytest.raises(TypeError):
        mod.passagem_faixas_orientadas(P.astype(np.float32), *args[1:], 0.01, 1e-6, 1e-9)
    with pytest.raises(TypeError):
        mod.passagem_faixas_orientadas(P, tv.astype(np.int32), *args[2:], 0.01, 1e-6, 1e-9)
    with pytest.raises(TypeError):
        mod.passagem_faixas_orientadas(P, tv, rem_t.astype(np.int32), *args[3:], 0.01, 1e-6, 1e-9)

    # Limites -> ValueError / IndexError
    with pytest.raises(ValueError):
        mod.passagem_faixas_orientadas(*args, 0.0, 1e-6, 1e-9)
    with pytest.raises(ValueError):
        mod.passagem_faixas_orientadas(*args, float("nan"), 1e-6, 1e-9)
    with pytest.raises(ValueError):
        mod.passagem_faixas_orientadas(P[:, :2], *args[1:], 0.01, 1e-6, 1e-9)
    with pytest.raises(IndexError):
        mod.passagem_faixas_orientadas(P, tv, np.array([len(tv)], np.int64), *args[3:], 0.01, 1e-6, 1e-9)
    with pytest.raises(IndexError):
        mod.passagem_faixas_orientadas(P, tv, rem_t, np.array([-1], np.int64), *args[4:], 0.01, 1e-6, 1e-9)
    tv_bad = tv.copy()
    tv_bad[0, 2] = len(P)
    with pytest.raises(IndexError):
        mod.passagem_faixas_orientadas(P, tv_bad, rem_t, ek_idx, *args[4:], 0.01, 1e-6, 1e-9)

    # ny_b nao finito -> ValueError
    v_ny, t_ny = tiras(0.0, 0.0, 10.0, 0.01, 220, 0.0, z0=0.5, incl=0.0)
    a_ny = np.array([[5.0, -1e308, 0.0]], dtype=np.float64)
    b_ny = np.array([[5.0, 1e308, 0.0]], dtype=np.float64)
    ea_ny = np.array([-1], dtype=np.int64)
    eb_ny = np.array([-1], dtype=np.int64)
    tv_ny, d_ny, ctx_ny = _prep_cena_faixas(v_ny, t_ny, a_ny, b_ny, ea_ny, eb_ny)
    A2, gx2, gy2, nx2, ny2, cc2, tx02, tx12, ty02, ty12, tzmax2, ea2, eb2, ex02, ex12, ey02, ey12, ezmin2 = ctx_ny
    with pytest.raises(ValueError):
        mod.passagem_faixas_orientadas(
            v_ny, tv_ny, np.arange(len(tv_ny), dtype=np.int64), np.array([0], dtype=np.int64),
            a_ny, b_ny, d_ny, ea2, eb2, A2, gx2, gy2, nx2, ny2, cc2,
            tx02, tx12, ty02, ty12, tzmax2, ex02, ex12, ey02, ey12, ezmin2,
            0.001, 1e-6, 1e-9,
        )


def test_o2_4_linhas_visiveis_multi_ponta_a_ponta_bit_a_bit(monkeypatch):
    mod = _mod_nativo()
    pecas = [
        tiras(0.0, 0.0, 15.0, 0.02, 260, math.radians(0.0), z0=0.0, incl=0.01),
        tiras(1.0, 1.0, 12.0, 0.02, 250, math.radians(37.0), z0=0.5, incl=0.01),
        tiras(2.0, 0.0, 10.0, 0.02, 240, math.radians(90.0), z0=0.8, incl=0.01),
        cx(3.0, 5.0, 2.0, 4.0, -0.2, 1.5),
    ]
    monkeypatch.delenv("OBIM_VISIB_NATIVO", raising=False)
    visib_nativo.zerar_chamadas_py()
    out_py = visibilidade.linhas_visiveis_multi(pecas)
    assert visib_nativo.obter_chamadas_py()["passagem_faixas_orientadas"] >= 1

    monkeypatch.setenv("OBIM_VISIB_NATIVO", "1")
    monkeypatch.setitem(sys.modules, "obimvisib", mod)
    visib_nativo.zerar_chamadas_py()
    out_nat = visibilidade.linhas_visiveis_multi(pecas)
    assert all(v == 0 for v in visib_nativo.obter_chamadas_py().values())

    assert len(out_nat) == len(out_py)
    for ip, (pn, pp) in enumerate(zip(out_nat, out_py)):
        assert len(pn) == len(pp), f"peca {ip}: contagem de polilinhas"
        for il, (ln, lp) in enumerate(zip(pn, pp)):
            _igual_arr(ln, lp, tag=f"multi[{ip}][{il}]")


# --- Bloco 3: _uniao / _silhueta / _sobra / preparar_corte ---
def test_o2_4_uniao_fast_path_aabb_e_sem_strtree(monkeypatch):
    # Caixa e folha(20x20): 0 chamadas a shapely.union_all e 0 a STRtree
    for name, (v, t) in (("caixa", cx(0, 2, 1, 2, 0, 1)), ("folha", folha((0, 2, 0, 1), nx=20, nz=20))):
        tri = v[t][..., [0, 2, 1]]  # (u=x, v=z)
        chamadas_u = espiar(monkeypatch, shapely, "union_all", lambda *a, **k: 1)
        chamadas_t = espiar(monkeypatch, shapely, "STRtree", lambda *a, **k: 1)
        u = corte2d._uniao(tri)
        assert len(chamadas_u) == 0, f"{name}: chamou union_all"
        assert len(chamadas_t) == 0, f"{name}: chamou STRtree"
        assert u.symmetric_difference(shapely.box(0, 0, 2, 1)).area < 1e-12


@pytest.mark.parametrize("nome,peca_,certo", [
    ("parede_L", junta(cx(0, 3, 1, 2, 0, 1), cx(0, 1, 1, 2, 1, 3)),
     shapely.union_all([shapely.box(0, 0, 3, 1), shapely.box(0, 0, 1, 3)])),
    ("furo", solido((0, 1, 2, 3), (1, 2), (0, 1, 2, 3), {(1, 0, 1)}),
     shapely.box(0, 0, 3, 3) - shapely.box(1, 1, 2, 2)),
    ("dobrada", folha((0, 2, 0, 1), dobra=lambda x: np.where(x > 1.5, 3 - x, x)),
     shapely.box(0, 0, 1.5, 1)),
    ("duas", junta(cx(0, 2, 1, 2, 0, 1), cx(1, 3, 2.5, 3, 0.5, 2)),
     shapely.union_all([shapely.box(0, 0, 2, 1), shapely.box(1, 0.5, 3, 2)])),
    ("por_dentro", junta(cx(0, 3, 1, 1.1, 0, 3), cx(1, 2, 2, 3, 1, 2)),
     shapely.box(0, 0, 3, 3)),
    ("encostadas_e_solta", junta(cx(0, 1, 1, 2, 0, 1), cx(1, 2, 1, 2, 0, 1), cx(5, 6, 1, 2, 0, 1)),
     shapely.union_all([shapely.box(0, 0, 2, 1), shapely.box(5, 0, 6, 1)])),
])
def test_o2_4_uniao_geometrias_e_sem_strtree(monkeypatch, nome, peca_, certo):
    v, t = peca_
    tri = v[t][..., [0, 2, 1]]
    chamadas_t = espiar(monkeypatch, shapely, "STRtree", lambda *a, **k: 1)
    u = corte2d._uniao(tri)
    assert len(chamadas_t) == 0, f"{nome}: nao deveria chamar STRtree"
    assert u.symmetric_difference(certo).area < 1e-6


def test_o2_4_uniao_60_triangulos_aleatorios_e_2km_e_ambiguo(monkeypatch):
    # 60 triangulos aleatorios
    for sem in range(3):
        p = np.random.default_rng(sem).uniform((-3, 1, 0), (3, 4, 5), (60, 3, 3))
        p = p[:, :1] + (p - p[:, :1]) * 0.3
        certo = shapely.union_all(shapely.polygons(p[..., [0, 2]]))
        chamadas_t = espiar(monkeypatch, shapely, "STRtree", lambda *a, **k: 1)
        u = corte2d._uniao(p[..., [0, 2, 1]])
        assert len(chamadas_t) == 0
        assert u.symmetric_difference(certo).area < 1e-4

    # 60 triangulos na grade 1e-6 (symdiff < 1e-6 vs union_all)
    p60 = np.random.default_rng(77).uniform((-3, 1, 0), (3, 4, 5), (60, 3, 3))
    p60 = np.round(p60[:, :1] + (p60 - p60[:, :1]) * 0.08, 6)
    certo60 = shapely.union_all(shapely.polygons(p60[..., [0, 2]]))
    assert corte2d._uniao(p60[..., [0, 2, 1]]).symmetric_difference(certo60).area < 1e-6

    # Caso > 2 km (>= 2**31 em 1e-6 m)
    tri_2km = np.array([
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        [[3000.0, 0.0, 0.0], [3001.0, 0.0, 0.0], [3000.0, 1.0, 0.0]],
    ], dtype=np.float64)
    u_2km = corte2d._uniao(tri_2km)
    certo_2km = shapely.union_all([shapely.Polygon([(0, 0), (1, 0), (0, 1)]),
                                   shapely.Polygon([(3000, 0), (3001, 0), (3000, 1)])])
    assert u_2km.symmetric_difference(certo_2km).area < 1e-6

    # Fallback ambiguo (point_on_surface do losango cai em (0, 0.5), sobre a aresta vertical compartilhada x=0)
    tri_amb = np.array([
        [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        [[0.0, -1.0, 0.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]],
    ], dtype=np.float64)
    chamadas_int = espiar(monkeypatch, shapely, "intersects", lambda *a, **k: 1)
    u_amb = corte2d._uniao(tri_amb)
    certo_amb = shapely.Polygon([(0, -1), (1, 0), (0, 1), (-1, 0)])
    assert len(chamadas_int) >= 1, "deveria exercitar o fallback ambiguo shapely.intersects"
    assert u_amb.symmetric_difference(certo_amb).area < 1e-6


@pytest.mark.parametrize("off_m", [10.0, 1000.0, 7_400_000.0], ids=["10m", "1km", "utm_7400km"])
def test_o2_4_uniao_base_grande_utm_ponto_junto_aresta(off_m):
    # Triangulo de ~10 m com ponto quase sobre a aresta inclinada (inclusive p=[[0,0],[10_000_000,0],[3_000_001,9_999_999]])
    p_rel = np.array([
        [[0, 0], [10_000_000, 0], [3_000_001, 9_999_999]],
        [[10_000_000, 0], [12_000_000, 5_000_000], [3_000_001, 9_999_999]],
    ], dtype=np.int64)
    base_i = np.array([int(round(300_000 * 1e6)), int(round(off_m * 1e6))], dtype=np.int64)
    tri_uv = (p_rel + base_i) / 1e6
    tri = np.zeros((len(tri_uv), 3, 3), dtype=np.float64)
    tri[..., :2] = tri_uv
    u = corte2d._uniao(tri)
    certo = shapely.union_all(shapely.polygons(tri_uv), grid_size=1e-6)
    assert u.symmetric_difference(certo).area < 1e-6

    # Caso com furo estreito e face interna/externa junto a aresta inclinada em UTM
    p_furo = np.array([
        [[0, 0], [10_000_000, 0], [3_000_001, 9_999_999]],
        [[10_000_000, 0], [10_000_000, 9_999_999], [3_000_001, 9_999_999]],
        [[2_000_000, 1_000_000], [4_000_000, 1_000_000], [2_500_000, 2_500_000]],
    ], dtype=np.int64)
    # Adiciona triangulo disjunto perto da aresta para evitar simplificacao trivial
    tri_f = np.zeros((len(p_furo), 3, 3), dtype=np.float64)
    tri_f[..., :2] = (p_furo + base_i) / 1e6
    uf = corte2d._uniao(tri_f)
    certo_f = shapely.union_all(shapely.polygons(tri_f[..., :2]), grid_size=1e-6)
    assert uf.symmetric_difference(certo_f).area < 1e-6


def test_o2_4_uniao_pinch_e_quase_caixa(monkeypatch):
    # Vertice pinch (g_in == 2, g_out == 2 no canto (1, 1))
    v_p, t_p = junta(cx(0, 1, 1, 2, 0, 1), cx(1, 2, 1, 2, 1, 2))
    tri_p = v_p[t_p][..., [0, 2, 1]]
    chamadas_u = espiar(monkeypatch, shapely, "union_all", lambda *a, **k: 1)
    u_p = corte2d._uniao(tri_p)
    certo_p = shapely.union_all([shapely.box(0, 0, 1, 1), shapely.box(1, 1, 2, 2)])
    assert len(chamadas_u) >= 1, "pinch nao pode cair no fast-path shapely.box"
    assert u_p.symmetric_difference(certo_p).area < 1e-12

    # 2 caixas disjuntas dentro do mesmo bbox [0, 3] x [0, 3] e quase-caixa com entalhe
    for peca_q, certo_q in (
        (junta(cx(0, 1, 1, 2, 0, 1), cx(2, 3, 1, 2, 2, 3)),
         shapely.union_all([shapely.box(0, 0, 1, 1), shapely.box(2, 2, 3, 3)])),
        (solido((0, 0.5, 1.5, 2), (1, 2), (0, 0.5, 2), {(1, 0, 0)}),
         shapely.box(0, 0, 2, 2) - shapely.box(0.5, 0, 1.5, 0.5)),
    ):
        vq, tq = peca_q
        chamadas_u.clear()
        uq = corte2d._uniao(vq[tq][..., [0, 2, 1]])
        assert len(chamadas_u) >= 1, "quase-caixa / disjuntas nao podem cair no fast-path shapely.box"
        assert uq.symmetric_difference(certo_q).area < 1e-6


def test_o2_4_esquadria_reusa_uniao_e_preserva_sil_em_falha(monkeypatch):
    # 1. Janela no vao -> _uniao chamada 1x para a janela (nao duplica entre _silhueta e _sobra)
    pecas = {
        "parede": solido((-2, 0, 1, 3), (1.9, 2.2), (0, 1, 2, 2.8), {(1, 0, 1)}),
        "janela": malha(cx(0, 1, 2, 2.1, 1, 2), eh_esquadria=True),
    }
    chamadas_uniao = espiar(monkeypatch, corte2d, "_uniao", lambda tri: len(tri))
    r = rodar(pecas)
    assert chamadas_uniao.count(12) == 1, f"esperava 1 chamada _uniao(janela), obteve {chamadas_uniao}"
    iguais(r["janela"]["ar"], ret(0, 1, 1, 2))

    # Parede cortada pelo plano -> outras vazio, _uniao chamada exatamente 1x no total
    pecas_cortada = {
        "parede": solido((-2, 0, 1, 3), (-0.5, 2.2), (0, 1, 2, 2.8), {(1, 0, 1)}),
        "janela": malha(cx(0, 1, 2, 2.1, 1, 2), eh_esquadria=True),
    }
    chamadas_uniao.clear()
    rodar(pecas_cortada)
    assert len(chamadas_uniao) == 1

    # 2. _sobra com `outras` que nao sobram apos filtro -> pula _uniao de p[t]
    chamadas_uniao.clear()
    tri_j = cx(0, 1, 2, 2.1, 1, 2)
    tri_uv = tri_j[0][tri_j[1]][..., [0, 2, 1]]
    q_o = np.array([[0, 0, -1], [1, 0, -1], [1, 1, -1], [0, 1, -1]], dtype=np.float64)
    t_o = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    corte2d._sobra(tri_uv, [(q_o, t_o)], 0.0, shapely.MultiPolygon(), shapely.MultiPolygon())
    assert len(chamadas_uniao) == 1, "so _uniao(tri) deveria rodar quando `t` fica vazio"

    # 3. Falha simulada em _sobra preserva sil e ar do motor
    pecas_visivel = {
        "parede": cx(-2, 3, 2.5, 2.8, 0, 2.8),
        "janela": malha(cx(0, 1, 2, 2.1, 1, 2), eh_esquadria=True),
    }
    with monkeypatch.context() as mp:
        def _falha_sobra(*a, **k):
            raise RuntimeError("falha simulada em _sobra")
        mp.setattr(corte2d, "_sobra", _falha_sobra)
        memo_f = {}
        r_falha = rodar(pecas_visivel, memo=memo_f)
        assert r_falha["janela"] is not None
        assert len(r_falha["janela"]["aneis_vista"]) >= 1
        assert "sil" in memo_f["pecas"]["janela"]
        iguais(r_falha["janela"]["ar"], ret(0, 1, 1, 2))
        s_falha = silhueta(r_falha["janela"])
        assert s_falha.symmetric_difference(shapely.box(0, 1, 1, 2)).area < 1e-5

    # 4. Falha em _uniao(tri) faz pecas["janela"] virar None
    with monkeypatch.context() as mp:
        orig_uniao = corte2d._uniao

        def _falha_uniao(tri):
            if len(tri) == 12:
                raise RuntimeError("falha simulada em _uniao")
            return orig_uniao(tri)
        mp.setattr(corte2d, "_uniao", _falha_uniao)
        r_sem_u = rodar(pecas)
        assert r_sem_u["janela"] is None


def test_o2_4_preparar_corte_com_vs_sem_memo_bit_a_bit():
    p1 = {
        "parede": solido((-2, 0, 1, 3), (1.9, 2.2), (0, 1, 2, 2.8), {(1, 0, 1)}),
        "janela": malha(cx(0, 1, 2, 2.1, 1, 2), eh_esquadria=True),
        "tampa": cx(0.2, 0.7, 1.0, 1.1, 0.5, 2.5),
    }
    p2 = {**p1, "tampa": cx(0.4, 0.9, 1.0, 1.1, 0.5, 2.5)}
    memo = {}
    rodar(p1, memo=memo)
    com_memo = rodar(p2, memo=memo)
    sem_memo = rodar(p2)
    assert set(com_memo) == set(sem_memo)
    for g in com_memo:
        a, b = com_memo[g], sem_memo[g]
        assert (a is None) == (b is None)
        if a is not None:
            _igual_arr(a["segs"], b["segs"], tag=f"{g}_segs")
            _igual_arr(a["ar"], b["ar"], tag=f"{g}_ar")
            assert len(a["aneis_vista"]) == len(b["aneis_vista"])
            for av, bv in zip(a["aneis_vista"], b["aneis_vista"]):
                _igual_arr(av, bv, tag=f"{g}_aneis_vista")
