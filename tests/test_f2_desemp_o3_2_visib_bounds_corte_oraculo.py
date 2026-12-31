# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP-O3-2: cache de bounds, _ja_limpa, _soldar O(N), STRtree e ThreadPoolExecutor."""
from __future__ import annotations

import ast
import math
import os
from pathlib import Path
from unittest import mock

import numpy as np
import pytest
import shapely

from obim_geometria import visib_base, visibilidade as VIS
from openbim_app.planta2d import corte2d, leve
from test_f2_desemp_corte_oraculo import espiar
from test_f2_v2d_b2_oraculo import cx, malha, quadro, rodar

RAIZ = Path(__file__).resolve().parent.parent
VISIB_PY = RAIZ / "geometria" / "obim_geometria" / "visibilidade.py"


def _bits(a: np.ndarray) -> np.ndarray:
    assert a.dtype == np.float64
    return np.ascontiguousarray(a).view(np.uint64)


def _igual_linhas_bits(obt: list[np.ndarray], esp: list[np.ndarray], tag: str = "") -> None:
    assert len(obt) == len(esp), f"{tag}: len {len(obt)} != {len(esp)}"
    for i, (a, b) in enumerate(zip(obt, esp)):
        assert a.shape == b.shape and a.dtype == b.dtype, f"{tag}[{i}]: {a.shape}/{a.dtype} != {b.shape}/{b.dtype}"
        assert np.array_equal(_bits(a), _bits(b)), f"{tag}[{i}]: divergencia bit a bit"


def _igual_corte_bits(obt: dict, esp: dict) -> None:
    assert set(obt) == set(esp)
    for g in esp:
        if esp[g] is None:
            assert obt[g] is None, g
            continue
        assert obt[g] is not None, g
        do, de = obt[g], esp[g]
        for k in ("nivel", "outro", "eixo", "prov", "eh_viga", "eh_rodape", "z_topo", "aberta"):
            assert do[k] == de[k], f"{g}.{k}"
        for k in ("segs", "ar"):
            assert np.array_equal(_bits(do[k]), _bits(de[k])), f"{g}.{k}"
        assert np.array_equal(_bits(np.asarray(do["caixa"], np.float64)), _bits(np.asarray(de["caixa"], np.float64))), f"{g}.caixa"
        for k in ("aneis", "aneis_vista"):
            _igual_linhas_bits(list(do[k]), list(de[k]), f"{g}.{k}")


# --- Bloco 1: Bounds cache + AST + compat ---
def test_o3_2_visibilidade_ast_sem_visib_nativo_e_preparar_tuple():
    src = VISIB_PY.read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert "visib_nativo" not in alias.name and "obimvisib" not in alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert "visib_nativo" not in node.module and "obimvisib" not in node.module

    v, t = cx(0, 2, 1, 3, 0, 2)
    prep_raw = visib_base._preparar_triangulos(v.astype(np.float64), t.astype(np.int64))
    assert type(prep_raw) is tuple and len(prep_raw) == 13
    prep_lim = VIS._com_limites(prep_raw)
    assert isinstance(prep_lim, tuple) and len(prep_lim) == 13
    tx0, tx1, ty0, ty1 = prep_raw[6], prep_raw[7], prep_raw[8], prep_raw[9]
    assert prep_lim.limites_t == (float(tx0.min()), float(ty0.min()), float(tx1.max()), float(ty1.max()))

    # A vazio (so triangulos verticais)
    v_vert = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    t_vert = np.array([[0, 1, 2]], dtype=np.int64)
    prep_vazio = VIS._com_limites(visib_base._preparar_triangulos(v_vert, t_vert))
    assert prep_vazio.limites_t == (math.inf, math.inf, -math.inf, -math.inf)


def test_o3_2_bounds_cache_1x_multi_arestas_extremas_e_compat_vis_proto(monkeypatch):
    pecas = [cx(i * 1.5, i * 1.5 + 1.0, 1.0 + (i % 3) * 0.5, 2.5 + (i % 3) * 0.5, 0.0, 1.5) for i in range(10)]
    chamadas = espiar(monkeypatch, VIS, "_com_limites", lambda p: len(p))
    r1 = VIS.linhas_visiveis_multi(pecas, trabalhadores=1)
    assert chamadas == [13]
    chamadas.clear()
    r4 = VIS.linhas_visiveis_multi(pecas, trabalhadores=4)
    assert chamadas == [13]
    for i in range(len(pecas)):
        _igual_linhas_bits(r4[i], r1[i], f"1T_vs_4T[{i}]")

    # Arestas extremas fora do bbox dos triangulos + tuple 13 plano + chamada estilo _vis_proto sem **k
    P = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
                  [-10.0, -5.0, 2.0], [-10.0, -5.0, 5.0], [-8.0, -4.0, 2.0]], dtype=np.float64)
    Tw = np.array([[0, 1, 2]], dtype=np.int64)
    a = np.array([[-10.0, -5.0, 2.0], [0.1, 0.1, 1.0]], dtype=np.float64)
    b = np.array([[-8.0, -4.0, 5.0], [0.8, 0.1, 1.0]], dtype=np.float64)
    ea = np.array([3, 0], dtype=np.int64)
    eb = np.array([5, 1], dtype=np.int64)
    prep_t13 = visib_base._preparar_triangulos(P, Tw)
    prep_cache = VIS._com_limites(prep_t13)
    out_t13 = VIS._visibilidade_hibrida(P, Tw, a, b, ea, eb, 1e-4, -1e-6, 1e-4, prep=prep_t13, memo={})
    out_cache = VIS._visibilidade_hibrida(P, Tw, a, b, ea, eb, 1e-4, -1e-6, 1e-4, prep=prep_cache, memo={})
    assert np.array_equal(_bits(out_cache), _bits(out_t13))
    assert len(out_cache) == 2

    # A vazio (triangulo vertical: dois vertices com mesmo XY) com arestas nao-vazias
    Tw_v = np.array([[3, 4, 5]], dtype=np.int64)
    prep_v = VIS._com_limites(visib_base._preparar_triangulos(P, Tw_v))
    assert prep_v.limites_t == (math.inf, math.inf, -math.inf, -math.inf)
    out_v = VIS._visibilidade_hibrida(P, Tw_v, a, b, ea, eb, 1e-4, -1e-6, 1e-4, prep=prep_v, memo={})
    assert len(out_v) == 2


# --- Bloco 2: _ja_limpa ---
def test_o3_2_ja_limpa_spy_validacao_e_bit_a_bit(monkeypatch):
    pecas = {
        "parede": cx(0, 4, -1, 1, 0, 3),  # corta plano w=0 (y=0)
        "pilar": cx(1, 1.5, 3, 3.5, 0, 2),
        "fundo": cx(2, 3, 4, 4.5, 0, 2),
    }
    chamadas_limpa = espiar(monkeypatch, VIS, "_limpar_malha", lambda v, t: len(v))
    rodar(pecas)
    assert len(chamadas_limpa) == len(pecas)

    # Default _ja_limpa=False continua validando NaN / >1e12
    q = quadro()
    v_nan = np.array([[0.0, 0.0, np.nan], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    v_big = np.array([[0.0, 0.0, 0.0], [2e12, 0.0, 0.0], [0.0, 1.0, 0.0]])
    t_ok = np.array([[0, 1, 2]], dtype=np.int64)
    with pytest.raises(ValueError):
        VIS.secao_plana(v_big, t_ok, q)
    with pytest.raises(ValueError):
        VIS.linhas_visiveis_vista([(v_big, t_ok)], q, profundidade=5.0)
    assert VIS.secao_plana(v_nan, t_ok, q) == []

    # quadro.origem > 1e12 rejeita peca limpa em preparar_corte
    q_longe = quadro(origem=(2e12, 0.0, 0.0))
    out_longe = corte2d.preparar_corte({"p": malha(cx(0, 2, -1, 1, 0, 2))}, q_longe, memo={})
    assert out_longe == {"p": None}

    # _ja_limpa=True == _ja_limpa=False bit-a-bit
    v_p, t_p = cx(0, 3, -1, 1, 0, 3)
    v64, t64 = v_p.astype(np.float64), t_p.astype(np.int64)
    s_f = VIS.secao_plana(v64, t64, q, janela=q.janela, _ja_limpa=False)
    s_t = VIS.secao_plana(v64, t64, q, janela=q.janela, _ja_limpa=True)
    assert len(s_f) == len(s_t) == 1 and s_f[0].symmetric_difference(s_t[0]).area == 0.0

    v2, t2 = cx(0.5, 2.0, 3.0, 4.0, 0.0, 2.0)
    lv_f = VIS.linhas_visiveis_vista([(v64, t64), (v2.astype(np.float64), t2.astype(np.int64))],
                                     q, profundidade=q.profundidade, janela=q.janela, celula_min=0.05, _ja_limpa=False)
    lv_t = VIS.linhas_visiveis_vista([(v64, t64), (v2.astype(np.float64), t2.astype(np.int64))],
                                     q, profundidade=q.profundidade, janela=q.janela, celula_min=0.05, _ja_limpa=True)
    for a, b in zip(lv_f, lv_t):
        _igual_linhas_bits(a, b, "_ja_limpa")


# --- Bloco 3: _soldar ---
def _soldar_ref(v: np.ndarray):
    r = np.round(v / leve._GRADE_SOLDA)
    if len(v) == 0:
        return np.empty(0, np.int64), np.empty(0, np.int64)
    ordem = np.lexsort(r.T[::-1])
    rs = r[ordem]
    novo = np.r_[True, (rs[1:] != rs[:-1]).any(axis=1)]
    inv = np.empty(len(v), np.int64)
    inv[ordem] = np.cumsum(novo) - 1
    return ordem[novo], inv


def test_o3_2_soldar_equivalencia_e_fallbacks():
    rng = np.random.default_rng(42)
    base_pts = rng.uniform(-5.0, 5.0, (40, 3))
    dup = np.vstack([base_pts, base_pts[::-1], base_pts[::2]])
    dup = dup[rng.permutation(len(dup))]

    casos = [
        ("duplicatas_embaralhadas", dup),
        ("todos_unicos", rng.uniform(-10.0, 10.0, (50, 3))),
        ("neg_zero", np.array([[-0.0, 0.0, -0.0], [0.0, -0.0, 0.0], [1.0, 0.0, 0.0]])),
        ("um_vertice", np.array([[1.23, -4.56, 7.89]])),
        ("vazio", np.zeros((0, 3), dtype=np.float64)),
        ("plano_2d", np.column_stack([rng.uniform(0, 5, 30), rng.uniform(0, 5, 30), np.full(30, 2.5)])),
        ("utm_10m", rng.uniform(0.0, 10.0, (60, 3)) + np.array([300_000.0, 7_400_000.0, 50.0])),
        ("float32", rng.uniform(-3.0, 3.0, (45, 3)).astype(np.float32)),
        ("span_ge_2p63", np.array([[0.0, 0.0, 0.0], [1e10, 1e10, 1e10], [0.0, 0.0, 0.0]])),
        ("nan_fallback", np.array([[0.0, 0.0, 0.0], [np.nan, 1.0, 2.0], [0.0, 0.0, 0.0]])),
        ("inf_fallback", np.array([[0.0, 0.0, 0.0], [np.inf, 0.0, 0.0], [-np.inf, 0.0, 0.0], [0.0, 0.0, 0.0]])),
        ("gt_2p62_fallback", np.array([[0.0, 0.0, 0.0], [1e15, 0.0, 0.0], [0.0, 0.0, 0.0]])),
    ]
    for nome, v in casos:
        p_obt, i_obt = corte2d._soldar(v)
        p_esp, i_esp = _soldar_ref(v)
        assert np.array_equal(p_obt, p_esp), f"{nome}: prim divergiu"
        assert np.array_equal(i_obt, i_esp), f"{nome}: inv divergiu"
        if len(v):
            r = np.round(v / leve._GRADE_SOLDA)
            assert np.array_equal(np.isnan(r[p_obt[i_obt]]), np.isnan(r))


# --- Bloco 4: STRtree (Sites 1, 2, 3) ---
def _cena_uniao_grande(n_cx=35, offset_xy=(0.0, 0.0)):
    """Grade de triangulos unicos (point_on_surface estritamente interno) com >2M pares face*tri."""
    ox, oy = offset_xy
    tris = []
    # Cada quadrado dividido em 3 triangulos por um vertice assimetrico (0.15, 0.25):
    # o centroide/point_on_surface fica fora das arestas internas.
    for ix in range(n_cx):
        for iy in range(n_cx):
            x0, x1 = ox + ix, ox + ix + 0.8
            y0, y1 = oy + iy, oy + iy + 0.8
            xm, ym = x0 + 0.15, y0 + 0.25
            tris.append([[x0, y0, 0.0], [x1, y0, 0.0], [xm, ym, 0.0]])
            tris.append([[x1, y0, 0.0], [x1, y1, 0.0], [xm, ym, 0.0]])
            tris.append([[x1, y1, 0.0], [x0, y1, 0.0], [xm, ym, 0.0]])
            tris.append([[x0, y1, 0.0], [x0, y0, 0.0], [xm, ym, 0.0]])
    return np.array(tris, dtype=np.float64)


def test_o3_2_strtree_site1_uniao_grande_sem_ambiguo_e_utm(monkeypatch):
    # 35x35 = 1225 quadrados -> 4900 tris, 1225 faces -> 1225 * 4900 = 6_002_500 > 2_000_000
    for tag, off in (("origem", (0.0, 0.0)), ("utm", (300_000.0, 7_400_000.0))):
        tri = _cena_uniao_grande(35, offset_xy=off)
        with monkeypatch.context() as mp:
            chamadas_poly = espiar(mp, shapely, "polygons", lambda *a, **k: len(a[0]))
            chamadas_tree = espiar(mp, shapely, "STRtree", lambda *a, **k: len(a[0]))
            u = corte2d._uniao(tri)
        assert len(chamadas_tree) == 1, tag
        assert len(chamadas_poly) == 0, f"{tag}: nao deveria materializar polygons sem ambiguos"
        esp = shapely.union_all(shapely.polygons(tri[..., :2]), grid_size=1e-6)
        assert u.symmetric_difference(esp).area < 1e-6, tag

    # Caso >2_000_000 COM par ambiguo na aresta compartilhada x=0 (origem e UTM 7.4e6 m)
    for tag, off in (("origem", (0.0, 0.0)), ("utm", (300_000.0, 7_400_000.0))):
        ox, oy = off
        tri_base = _cena_uniao_grande(35, offset_xy=(ox + 2.0, oy))
        tri_amb = np.array([
            [[ox, oy - 1.0, 0.0], [ox + 1.0, oy, 0.0], [ox, oy + 1.0, 0.0]],
            [[ox, oy - 1.0, 0.0], [ox, oy + 1.0, 0.0], [ox - 1.0, oy, 0.0]],
        ], dtype=np.float64)
        tri_misto = np.vstack([tri_base, tri_amb])
        with monkeypatch.context() as mp:
            chamadas_int = espiar(mp, shapely, "intersects", lambda *a, **k: 1)
            u_misto = corte2d._uniao(tri_misto)
        esp_misto = shapely.union_all(shapely.polygons(tri_misto[..., :2]), grid_size=1e-6)
        assert len(chamadas_int) >= 1, tag
        assert u_misto.symmetric_difference(esp_misto).area < 1e-6, tag

    # Multi-chunk (>500_000 pares em STRtree.query): 35x35 quadrados + 350 triangulos concentricos
    tri_g = _cena_uniao_grande(35)
    tri_nest = np.array([
        [[-100.0 - k * 0.01, -100.0 - k * 0.01, 0.0],
         [200.0 + k * 0.02, -100.0 - k * 0.01, 0.0],
         [35.0, 200.0 + k * 0.02, 0.0]]
        for k in range(350)
    ], dtype=np.float64)
    tri_mc = np.vstack([tri_g, tri_nest])
    u_mc = corte2d._uniao(tri_mc)
    esp_mc = shapely.Polygon(tri_nest[-1, :, :2])
    assert u_mc.symmetric_difference(esp_mc).area < 1e-4


def test_o3_2_strtree_site2_e_site3_corte(monkeypatch):
    # Site 2a: ar auto-intersectante cuja bbox toca `parte` [0,1]x[0,1] mas e disjunto dela -> sem difference em `atras`
    p_tapado = cx(0, 1, -1, 1, 0, 1)  # corta w=0, tapado em u=[0,1], v=[0,1]
    # Triangulo com arestas fora de [0,1]x[0,1] e cruzamento interno em (1.1, 1.1) cuja bbox [0.6,1.5]x[0.6,1.5] toca `parte`
    v_atras = np.array([
        [0.6, 3.0, 1.5], [1.5, 3.0, 0.6], [1.5, 3.0, 1.5],
        [0.8, 3.5, 1.3], [1.4, 3.5, 1.1], [1.4, 3.5, 1.4],
    ], dtype=np.float64)
    t_atras = np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64)
    chamadas_diff = espiar(monkeypatch, shapely, "difference", lambda *a, **k: 1)
    out = corte2d.preparar_corte({"tap": malha(p_tapado), "atras": malha((v_atras, t_atras))}, quadro(), memo={})
    assert out["atras"] is not None and len(out["atras"]["ar"]) >= 1
    # Apenas `tap` encosta em `tapado`; `atras` (bbox sobreposta, geometria disjunta) nao chama shapely.difference
    assert len(chamadas_diff) == 1

    # Site 2b: partes vazio, fora da janela (ar_j vazio / _fora), peca ruim isolada
    v_fora, t_fora = cx(20, 21, 3, 4, 0, 1)
    v_bad = np.array([[0.0, 3.0, 0.0], [1.0, 3.0, 0.0], [0.0, 3.0, 1.0]], dtype=np.float64)
    t_bad = np.array([[0, 1, 99]], dtype=np.int64)
    out2 = corte2d.preparar_corte({
        "atras_livre": malha((v_atras, t_atras)),
        "fora_janela": malha((v_fora, t_fora)),
        "ruim": malha((v_bad, t_bad)),
    }, quadro(), memo={})
    assert out2["atras_livre"] is not None and len(out2["atras_livre"]["ar"]) >= 1
    assert out2["fora_janela"] is None
    assert out2["ruim"] is None

    # Site 3: esquadria com partes vazio vs cheio (pula query quando partes vazio)
    esq_m = malha(cx(1, 2, 2.5, 3.0, 0.5, 1.5), eh_esquadria=True)
    queries = espiar(monkeypatch, shapely.STRtree, "query", lambda *a, **k: 1)
    out_esq_vazio = corte2d.preparar_corte({"esq": esq_m}, quadro(), memo={})
    assert out_esq_vazio["esq"] is not None
    assert len(queries) == 0

    queries.clear()
    out_esq_cheio = corte2d.preparar_corte({"parede": malha(cx(0, 1.5, -1, 1, 0, 3)), "esq": esq_m}, quadro(), memo={})
    assert out_esq_cheio["esq"] is not None
    assert len(queries) >= 1

    # Site 2c: multiplas pecas atingindo multiplas `partes` distintas (lims + ord_h) + isolamento de falha no batch
    cena_multi = {
        "tap_a": malha(cx(0, 1, -1, 1, 0, 2)),
        "tap_b": malha(cx(3, 4, -1, 1, 0, 2)),
        "atras_1": malha(cx(0.5, 3.5, 2.0, 2.5, 0.5, 1.5)),
        "atras_2": malha(cx(0.2, 3.8, 3.0, 3.5, 0.8, 1.8)),
    }
    out_batch = corte2d.preparar_corte(cena_multi, quadro(), memo={})
    assert all(out_batch[k] is not None for k in cena_multi)
    # Atras_1 deve ter os trechos de [1, 3] livres e [0.5, 1] / [3, 3.5] recortados
    ar1 = out_batch["atras_1"]["ar"]
    assert len(ar1) >= 2 and ar1[:, [0, 2]].min() >= 1.0 - 1e-4 and ar1[:, [0, 2]].max() <= 3.0 + 1e-4

    # Simula falha apenas no batch (array) e apenas em `atras_1` no fallback por peca
    orig_intersects = shapely.intersects
    alvo_atras1 = out_batch["atras_1"]
    assert alvo_atras1 is not None
    chamadas_fb = []

    def _intersects_falha(a, b, *args, **kwargs):
        if isinstance(b, np.ndarray) and b.ndim == 1 and len(b) >= 2 and getattr(b[0], "geom_type", "") in ("MultiLineString", "LineString"):
            raise RuntimeError("falha simulada no batch")
        chamadas_fb.append(1)
        if len(chamadas_fb) == 3:  # falha isolada na terceira peca do fallback (atras_1)
            raise RuntimeError("falha simulada em peca unica")
        return orig_intersects(a, b, *args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(shapely, "intersects", _intersects_falha)
        out_iso = corte2d.preparar_corte(cena_multi, quadro(), memo={})
    assert out_iso["atras_1"] is None
    assert out_iso["tap_a"] is not None and out_iso["tap_b"] is not None and out_iso["atras_2"] is not None
    _igual_corte_bits({"atras_2": out_iso["atras_2"]}, {"atras_2": out_batch["atras_2"]})


# --- Bloco 5: ThreadPoolExecutor ---
def test_o3_2_threadpool_posicional_limites_e_equivalencia(monkeypatch):
    visto = []
    RealPool = corte2d.ThreadPoolExecutor

    class _SpyPool:
        def __init__(self, n):
            visto.append(n)
            self._real = RealPool(n)

        def __enter__(self):
            self._real.__enter__()
            return self

        def __exit__(self, *a):
            return self._real.__exit__(*a)

        def submit(self, fn, *a, **k):
            return self._real.submit(fn, *a, **k)

    monkeypatch.setattr(corte2d, "ThreadPoolExecutor", _SpyPool)

    # 0 jobs e 0 sobras -> sem pool (parede cortada em w=0 tem segs > 0)
    rodar({"parede": cx(0, 2, -1, 1, 0, 2)})
    assert visto == []

    # 1 job -> n == 1
    rodar({"p0": cx(0, 1, 3, 4, 0, 1)})
    assert visto == [1]

    # >= 8 jobs com cpu_count=16 -> n == 8
    visto.clear()
    muitas = {f"p{i}": cx(i * 0.6, i * 0.6 + 0.4, 3, 4, 0, 1) for i in range(10)}
    with mock.patch.object(os, "cpu_count", return_value=16):
        rodar(muitas)
    assert visto == [8]

    # >= 8 jobs com cpu_count=4 e cpu_count=None -> n == 4
    for cpu_val in (4, None):
        visto.clear()
        with mock.patch.object(os, "cpu_count", return_value=cpu_val):
            rodar(muitas)
        assert visto == [4]

    # Equivalencia bit-a-bit 8T vs 1T (com e sem memo, com esquadria)
    cena_mista = {f"p{i}": malha(cx(i * 0.6, i * 0.6 + 0.4, 3, 4, 0, 1)) for i in range(9)}
    cena_mista["esq"] = malha(cx(1.0, 2.0, 2.5, 2.8, 0.2, 1.2), eh_esquadria=True)
    cena_mista["par"] = malha(cx(0.0, 6.0, -1.0, 1.0, 0.0, 3.0))

    class _SyncPool:
        def __init__(self, n):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def submit(self, fn, *a, **k):
            fut = mock.MagicMock()
            fut.result.return_value = fn(*a, **k)
            return fut

    q = quadro()
    monkeypatch.setattr(corte2d, "ThreadPoolExecutor", _SyncPool)
    out_1t = corte2d.preparar_corte(cena_mista, q, memo={})
    memo_1t = {}
    corte2d.preparar_corte({k: v for k, v in cena_mista.items() if k != "p0"}, q, memo=memo_1t)
    out_1t_memo = corte2d.preparar_corte(cena_mista, q, memo=memo_1t)

    monkeypatch.setattr(corte2d, "ThreadPoolExecutor", lambda n: RealPool(n))
    with mock.patch.object(os, "cpu_count", return_value=16):
        out_8t = corte2d.preparar_corte(cena_mista, q, memo={})
        memo_8t = {}
        corte2d.preparar_corte({k: v for k, v in cena_mista.items() if k != "p0"}, q, memo=memo_8t)
        out_8t_memo = corte2d.preparar_corte(cena_mista, q, memo=memo_8t)

    _igual_corte_bits(out_8t, out_1t)
    _igual_corte_bits(out_8t_memo, out_1t_memo)
