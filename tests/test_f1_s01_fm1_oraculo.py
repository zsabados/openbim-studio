# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S01-FM1: formatacao em lote de `pols_proj` em `_montar_svg`.

Referencia = copia congelada de `_fmt6`, `_anel_para_d`, `_poli_para_d` e
`_montar_svg` do main pre-FM1. Compara com `==` (byte a byte) o SVG e `n_paths`.
O teste de desempenho usa `skipif` enquanto o AST de `_montar_svg` for identico
ao snapshot pre-FM1, passando hoje e ativando automaticamente no codigo FM1.
"""
from __future__ import annotations

import ast
import hashlib
import html
import inspect
import math
import statistics
import time

import numpy as np
import pytest

from obim_geometria import planta_cache

_HASH_PRE_FM1 = "f0ec55e944481bb6c9fa99f0cd8fc6c5755bc1416989c8c8607a8040b5008c8d"


def _codigo_fm1_ativo() -> bool:
    src = inspect.getsource(planta_cache._montar_svg)
    return hashlib.sha256(ast.dump(ast.parse(src)).encode("utf-8")).hexdigest() != _HASH_PRE_FM1


# --- Copias congeladas do main pre-FM1 ---


def _ref_fmt6(v: float) -> str:
    return f"{round(float(v), 6) + 0.0:.6f}"


def _ref_anel_para_d(
    anel: np.ndarray,
    xs: list[float],
    ys: list[float],
    ox: float = 0.0,
    oy: float = 0.0,
) -> str | None:
    pts = np.asarray(anel, dtype=np.float64)
    if pts.ndim != 2 or len(pts) < 3 or pts.shape[1] < 2:
        return None
    coords_loc = [(float(p[0]), float(p[1])) for p in pts]
    if abs(coords_loc[0][0] - coords_loc[-1][0]) > 1e-12 or abs(coords_loc[0][1] - coords_loc[-1][1]) > 1e-12:
        coords_loc.append(coords_loc[0])
    coords = [(x + ox, -(y + oy)) for x, y in coords_loc]
    for x, y in coords:
        xs.append(x)
        ys.append(y)
    cmds = [f"M {_ref_fmt6(coords[0][0])},{_ref_fmt6(coords[0][1])}"]
    cmds.extend(f"L {_ref_fmt6(x)},{_ref_fmt6(y)}" for x, y in coords[1:])
    return " ".join(cmds)


def _ref_poli_para_d(
    poli: np.ndarray,
    xs: list[float],
    ys: list[float],
    ox: float = 0.0,
    oy: float = 0.0,
) -> str | None:
    pts = np.asarray(poli, dtype=np.float64)
    if pts.ndim != 2 or len(pts) < 2 or pts.shape[1] < 2:
        return None
    coords = [(float(p[0]) + ox, -(float(p[1]) + oy)) for p in pts]
    for x, y in coords:
        xs.append(x)
        ys.append(y)
    cmds = [f"M {_ref_fmt6(coords[0][0])},{_ref_fmt6(coords[0][1])}"]
    cmds.extend(f"L {_ref_fmt6(x)},{_ref_fmt6(y)}" for x, y in coords[1:])
    return " ".join(cmds)


def _ref_montar_svg(
    pav_guid: str,
    pecas_secao: list[tuple[str, str, list[np.ndarray], list[np.ndarray], float, float]],
    pols_proj: list[np.ndarray],
    *,
    ox: float = 0.0,
    oy: float = 0.0,
) -> tuple[str, int]:
    xs: list[float] = []
    ys: list[float] = []
    partes_secao: list[str] = []
    n_paths = 0

    for gid, classe, fechados, abertos, px, py in pecas_secao:
        subpaths: list[str] = []
        for anel in fechados:
            sub = _ref_anel_para_d(anel, xs, ys, ox=px, oy=py)
            if sub:
                subpaths.append(sub)
        for cadeia in abertos:
            sub = _ref_poli_para_d(cadeia, xs, ys, ox=px, oy=py)
            if sub:
                subpaths.append(sub)
        if not subpaths:
            continue
        cls_esc = html.escape(classe, quote=True)
        gid_esc = html.escape(gid, quote=True)
        d_attr = " ".join(subpaths)
        partes_secao.append(f'<g class="{cls_esc}" ifc:guid="{gid_esc}"><path d="{d_attr}"/></g>')
        n_paths += 1

    proj_paths: list[str] = []
    for poli in pols_proj:
        d_proj = _ref_poli_para_d(poli, xs, ys, ox=ox, oy=oy)
        if d_proj:
            proj_paths.append(f'<path d="{d_proj}"/>')
            n_paths += 1

    if xs and ys:
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        vb = f"{_ref_fmt6(min_x)} {_ref_fmt6(min_y)} {_ref_fmt6(max_x - min_x)} {_ref_fmt6(max_y - min_y)}"
    else:
        vb = "0 0 1 1"

    pav_esc = html.escape(pav_guid, quote=True)
    linhas = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'xmlns:ifc="http://www.ifcopenshell.org/ns" viewBox="{vb}">',
        f'<g class="IfcBuildingStorey" ifc:guid="{pav_esc}">',
        *partes_secao,
    ]
    if proj_paths:
        linhas.append('<g class="projection">')
        linhas.extend(proj_paths)
        linhas.append("</g>")
    linhas.append("</g>")
    linhas.append("</svg>")
    return "\n".join(linhas), n_paths


def _igual_svg(obt: str, esp: str) -> None:
    """Compara SVGs potencialmente gigantes fora do assert-rewrite do pytest."""
    if obt == esp:
        return
    n_min = min(len(obt), len(esp))
    idx = n_min
    passo = 4096
    for i in range(0, n_min, passo):
        if obt[i : i + passo] != esp[i : i + passo]:
            for j in range(i, min(i + passo, n_min)):
                if obt[j] != esp[j]:
                    idx = j
                    break
            break
    ini = max(0, idx - 40)
    fim = idx + 40
    pytest.fail(
        f"SVG divergiu no indice {idx} (len obt={len(obt)}, esp={len(esp)}): "
        f"obt={obt[ini:fim]!r} vs esp={esp[ini:fim]!r}"
    )


def _checar(
    pav_guid: str,
    pecas_secao: list,
    pols_proj: list,
    *,
    ox: float = 0.0,
    oy: float = 0.0,
) -> tuple[str, int]:
    obt = planta_cache._montar_svg(pav_guid, pecas_secao, pols_proj, ox=ox, oy=oy)
    esp = _ref_montar_svg(pav_guid, pecas_secao, pols_proj, ox=ox, oy=oy)
    assert obt[1] == esp[1], f"n_paths divergiu: {obt[1]} != {esp[1]}"
    _igual_svg(obt[0], esp[0])
    return obt


# --- Testes ---


def test_contrato_auxiliares_intactos():
    """Contrato: `_fmt6`, `_poli_para_d` e `_anel_para_d` permanecem inalterados."""
    for v in (-0.0, 0.0, -4.9e-7, -5.0000001e-7, 0.0078125, 123.456789):
        assert planta_cache._fmt6(v) == _ref_fmt6(v)
    anel = np.array([[0.0, 0.0], [1.25, 0.0], [1.25, 2.5]], dtype=np.float64)
    poli = np.array([[0.1, -0.2], [3.4, 5.6]], dtype=np.float64)
    xs_o, ys_o, xs_r, ys_r = [], [], [], []
    assert planta_cache._anel_para_d(anel, xs_o, ys_o, ox=1.0, oy=-2.0) == _ref_anel_para_d(anel, xs_r, ys_r, ox=1.0, oy=-2.0)
    assert planta_cache._poli_para_d(poli, xs_o, ys_o, ox=1.0, oy=-2.0) == _ref_poli_para_d(poli, xs_r, ys_r, ox=1.0, oy=-2.0)
    assert xs_o == xs_r and ys_o == ys_r


def test_muitas_2pts_blocos_40k_e_6a_casa():
    """Muitas polilinhas de 2 pts (> 2 blocos de 40k). Mata mutante: `"%.6f"` -> `"%.5f"`."""
    rng = np.random.default_rng(20260410)
    arr = rng.uniform(-500.0, 500.0, (85_003, 2, 2))
    pols = list(arr)
    _, n_paths = _checar("pav-85k", [], pols)
    assert n_paths == 85_003


def test_tamanhos_mistos_ordem_invalidas_e_3_colunas():
    """Tamanhos 2/3/5 intercalados, invalidas no meio e 3 colunas.

    Mata mutante: ordenar grupos por tamanho em vez da ordem original.
    """
    p3_a = np.array([[0.0, 0.0], [1.0, 2.0], [3.0, 1.0]])
    p2_a = np.array([[10.0, 20.0], [11.0, 22.0]])
    p5_a = np.array([[0.1, 0.2], [0.3, 0.4], [0.5, 0.6], [0.7, 0.8], [0.9, 1.0]])
    p2_b = np.array([[-5.0, -6.0], [-7.0, -8.0]])
    p3_3col = np.array([[1.234567, 2.345678, np.nan], [3.456789, 4.567891, 999.0], [5.0, 6.0, -np.inf]])
    p2_3col = np.array([[7.111111, 8.222222, 42.0], [9.333333, 10.444444, -42.0]])

    invalidas = [
        np.array([1.0, 2.0]),                       # ndim == 1
        np.zeros((2, 2, 2)),                        # ndim == 3
        np.empty((0, 2)),                           # < 2 pontos
        np.array([[1.0, 2.0]]),                     # < 2 pontos
        np.array([[1.0], [2.0], [3.0]]),            # < 2 colunas
        np.empty((3, 0)),                           # < 2 colunas
    ]
    pols = [
        invalidas[0], p3_a, invalidas[1], p2_a, invalidas[2],
        p5_a, invalidas[3], p2_b, invalidas[4], p3_3col, invalidas[5], p2_3col,
    ]
    svg, n_paths = _checar("pav-misto", [], pols)
    assert n_paths == 6
    # Confirma que p3_a aparece antes de p2_a e p5_a antes de p2_b
    assert svg.index("3.000000,-1.000000") < svg.index("10.000000,-20.000000")
    assert svg.index("0.900000,-1.000000") < svg.index("-5.000000,6.000000")


def test_zero_negativo_minusculos_empates_e_escalas():
    """-0.0, minusculos negativos, empates de metade em 6 casas e escalas 1e-3..1e11.

    Mata mutantes: `"%.6f"` -> `"%.5f"` e nao trocar `"-0.000000"` por `"0.000000"`.
    """
    vals = [
        -0.0, 0.0,
        -1e-9, -4.9e-7, -5e-7, -5.0000001e-7,
        1e-9, 4.9e-7, 5e-7, 5.0000001e-7,
    ]
    # Empates exatos de metade em 6 casas: m * 0.5 * 2**-6 (1/128 = 0.0078125) e 0.5 * 2**-k
    for m in range(-41, 42, 2):
        vals.append(m * (0.5 * 2.0**-6))
    for k in range(0, 25):
        v = 0.5 * (2.0**-k)
        vals.extend((v, -v))
    # k + 0.0000005 representavel e vizinhos de 1 ulp
    for k in (0.0, 1.0, 2.0, 3.0, 7.0, 10.0, 100.0, -1.0, -2.0, -10.0):
        base = k + 0.0000005
        vals.extend((math.nextafter(base, -math.inf), base, math.nextafter(base, math.inf)))
    # Escalas 1e-3 a 1e11
    for exp in range(-3, 12):
        s = 10.0**exp
        vals.extend((s + 0.123456, -(s + 0.654321), s * 0.1234567))

    if len(vals) % 4 != 0:
        vals.extend([0.0] * (4 - (len(vals) % 4)))
    pols = [np.array([[vals[i], vals[i + 1]], [vals[i + 2], vals[i + 3]]], dtype=np.float64) for i in range(0, len(vals), 4)]
    svg, n_paths = _checar("pav-bordas", [], pols)
    assert n_paths == len(pols)
    assert "-0.000000" not in svg


def test_offsets_ox_oy_e_geracao_zero_negativo():
    """Offsets `ox`/`oy` nao nulos, incluindo combinacoes que geram -0.0.

    Mata mutantes: `Y = -(y) + oy`, esquecer `ox` e nao trocar `"-0.000000"`.
    """
    pols = [
        np.array([[1.0, 2.0], [-3.5, 4.25]]),
        np.array([[-12.345678, 7.654321], [0.0, -7.654321]]),
        np.array([[100.0, -100.0], [100.123456, -99.876544]]),
    ]
    svg1, _ = _checar("pav-off1", [], pols, ox=12.345678, oy=-7.654321)
    assert "-0.000000" not in svg1

    # Casos onde (y + oy) == +0.0 -> -(y + oy) == -0.0 e (x + ox) == -0.0
    pols_z = [
        np.array([[-0.0, -1.5], [1e-9 - 1.5, 1e-9 - 1.5]]),
        np.array([[-1.5 - 4.9e-7, -1.5 + 4.9e-7], [-1.5, -1.5]]),
    ]
    svg2, _ = _checar("pav-off2", [], pols_z, ox=1.5, oy=1.5)
    assert "-0.000000" not in svg2

    pols_negz = [np.array([[-0.0, 0.0], [-1e-9, 1e-9]])]
    svg3, _ = _checar("pav-off3", [], pols_negz, ox=-0.0, oy=-0.0)
    assert "-0.000000" not in svg3


def test_vazios_tudo_invalido_e_pecas_secao_viewbox():
    """Lista vazia, tudo invalido e `pecas_secao` definindo min/max do `viewBox`.

    Mata mutante: min/max do viewBox calculado sem os `pecas_secao`.
    """
    svg_v, n_v = _checar("pav-vazio", [], [])
    assert n_v == 0 and 'viewBox="0 0 1 1"' in svg_v

    so_inv = [np.array([1.0, 2.0]), np.empty((0, 2)), np.array([[3.0, 4.0]]), np.array([[1.0], [2.0]])]
    svg_i, n_i = _checar("pav-inv", [], so_inv)
    assert n_i == 0 and 'viewBox="0 0 1 1"' in svg_i

    anel_grande = np.array([[-500.0, -300.0], [600.0, -300.0], [600.0, 400.0], [-500.0, 400.0]])
    cadeia = np.array([[-520.5, 410.25], [610.75, -315.5]])
    pecas = [("g<1>&\"'", "IfcWall", [anel_grande], [cadeia], 10.0, -5.0)]
    pols_peq = [np.array([[0.0, 0.0], [1.0, 1.0]]), np.array([[2.0, -1.0], [3.0, 2.0], [4.0, 0.0]])]

    # pecas_secao define todos os 4 extremos do viewBox -> mata min/max sem pecas_secao
    _checar("pav-sec-ext", pecas, pols_peq, ox=1.5, oy=-2.5)
    # So pecas_secao (pols_proj vazio e so invalidas)
    _checar("pav-so-sec", pecas, [])
    _checar("pav-sec-inv", pecas, so_inv)
    # pols_proj extrapola pecas_secao
    pols_ext = [np.array([[-999.123456, -888.654321], [1234.567891, 987.654321]])]
    _checar("pav-proj-ext", pecas, pols_ext, ox=-3.0, oy=4.0)


def test_nao_finitos_nan_inf_fallback():
    """NaN, +inf e -inf em `pols_proj` caem no caminho atual com mesma saida."""
    base_ok = [np.array([[0.0, 0.0], [1.5, 2.5]]), np.array([[3.0, -1.0], [4.0, 5.0], [6.0, 7.0]])]
    for ruim in (np.nan, np.inf, -np.inf):
        p_ruim = np.array([[0.5, 0.5], [ruim, 1.0]])
        # Inicio, meio e fim (NaN no inicio muda `min(xs)` em Python!)
        _checar("pav-nf-ini", [], [p_ruim, *base_ok], ox=1.0, oy=-1.0)
        _checar("pav-nf-meio", [], [base_ok[0], p_ruim, base_ok[1]], ox=1.0, oy=-1.0)
        _checar("pav-nf-fim", [], [*base_ok, p_ruim], ox=1.0, oy=-1.0)
    # Overflow em X = col0 + ox
    _checar("pav-ovf", [], [base_ok[0], np.array([[1e308, 0.0], [0.0, 1.0]])], ox=1e308, oy=0.0)


def test_200k_polilinhas_aleatorias_semente_fixa():
    """200k polilinhas aleatorias com semente fixa, escalas amplas e offsets."""
    rng = np.random.default_rng(20260411)
    n2 = 199_000
    exp2 = rng.uniform(-3.0, 11.0, (n2, 1, 1))
    arr2 = rng.uniform(-1.0, 1.0, (n2, 2, 2)) * (10.0**exp2)
    pols: list[np.ndarray] = list(arr2)
    # Intercala 1.000 polilinhas de 3..5 pontos para testar grupos + ordem global em escala
    for i in range(1_000):
        k = 3 + (i % 3)
        pos = (i * 197) % len(pols)
        pols.insert(pos, rng.uniform(-100.0, 100.0, (k, 2)))
    pecas = [("w1", "IfcWall", [np.array([[0.0, 0.0], [5.0, 0.0], [5.0, 5.0], [0.0, 5.0]])], [], 0.0, 0.0)]
    _, n_paths = _checar("pav-200k", pecas, pols, ox=12.5, oy=-8.25)
    assert n_paths == 200_001


@pytest.mark.skipif(not _codigo_fm1_ativo(), reason="codigo FM1 ainda nao aplicado; passa hoje e ativa com FM1")
def test_desempenho_largo_fm1():
    """Desempenho largo da spec: mediana(novo) <= 0.6 * mediana(antigo) em 200k pols de 2 pts."""
    rng = np.random.default_rng(20260412)
    pols = list(rng.uniform(-1000.0, 1000.0, (200_000, 2, 2)))

    # Aquecimento e verificacao funcional
    esp = _ref_montar_svg("pav-perf", [], pols, ox=1.25, oy=-2.5)
    obt = planta_cache._montar_svg("pav-perf", [], pols, ox=1.25, oy=-2.5)
    assert obt[1] == esp[1], f"n_paths divergiu: {obt[1]} != {esp[1]}"
    _igual_svg(obt[0], esp[0])

    t_ant, t_nov = [], []
    for _ in range(3):
        t0 = time.perf_counter()
        _ref_montar_svg("pav-perf", [], pols, ox=1.25, oy=-2.5)
        t_ant.append(time.perf_counter() - t0)

        t0 = time.perf_counter()
        planta_cache._montar_svg("pav-perf", [], pols, ox=1.25, oy=-2.5)
        t_nov.append(time.perf_counter() - t0)

    med_ant, med_nov = statistics.median(t_ant), statistics.median(t_nov)
    assert med_nov <= 0.6 * med_ant, f"FM1 lento: novo={med_nov:.3f}s > 0.6 * antigo={med_ant:.3f}s"
