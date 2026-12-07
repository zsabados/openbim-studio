# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F1-S06b-C1d-OR: defeito N1 (múltiplos furos em `conectar_furo`) e lacunas N4 para `obimcore.secao_malha`.

Não editar na implementação. Checa apenas comportamento: área exata (TOL_AREA), 0 cascas descartadas,
cobertura (1 triângulo por ponto sólido, 0 em furos) e orientação/normal.

Casos que FALHAM hoje no build atual (prova do defeito N1 em `conectar_furo`):
- `test_34_parede_10x3_aberturas_orientacoes[porta_e_2_janelas]`
- `test_34_parede_10x3_aberturas_orientacoes[janela_e_basculante]`
- `test_35_laje_12x8_quatro_furos_pontes_colidem`
- `test_36_cinquenta_lajes_ret_e_l_furos_aleatorios`

Casos que PASSAM hoje (lacunas N4):
- `test_37_casca_aberta_3_planos_caixa_descarta_uma`
- `test_38_anel_vazio_e_peca_nao_cortada_sem_erro` (cobre `segs.empty()`, não `aneis.empty()`)
- `test_39_lajes_l_e_u_furos_setor_reflexo` (ramo do setor reflexo em `conectar_furo`)
"""
from __future__ import annotations

import numpy as np
import pytest
from openbim_app.viewport.formato_malha import DTYPE_VERTICE

from apoio_tampa_geometria import (
    COR_PADRAO, TOL_AREA, _area_total, _caixa, _chamar_secao,
    _checar_orientacao_e_normal, _contar_triangulos_cobrindo_ponto,
    _juntar_compartilhando_vertices, _juntar_malhas, nativo,  # noqa: F401
)


def _ret(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _area_poligono(pts: list[tuple[float, float]]) -> float:
    return abs(0.5 * sum(pts[k][0] * pts[(k + 1) % len(pts)][1] - pts[(k + 1) % len(pts)][0] * pts[k][1] for k in range(len(pts))))


def _ponto_3d(a: float, b: float, c: float, eixo: str) -> tuple[float, float, float]:
    if eixo == "z":
        return (a, b, c)
    if eixo == "y":
        return (a, c, b)
    return (c, a, b)


def _prisma_aneis_eixo(
    aneis_2d: list[list[tuple[float, float]]],
    eixo: str = "z",
    c0: float = 0.0,
    c1: float = 1.0,
    cor: tuple[int, int, int] = COR_PADRAO,
) -> tuple[np.ndarray, np.ndarray]:
    """Monta paredes laterais dos anéis 2D numa mesma casca 3D extrudada em `eixo` (conectados em c=c1)."""
    partes: list[tuple[np.ndarray, np.ndarray]] = []
    ancoras: list[tuple[float, float, float]] = []
    for pts_2d in aneis_2d:
        n = len(pts_2d)
        v = np.zeros(n * 2, dtype=DTYPE_VERTICE)
        p0 = [_ponto_3d(x, y, c0, eixo) for x, y in pts_2d]
        p1 = [_ponto_3d(x, y, c1, eixo) for x, y in pts_2d]
        v["pos"][:n] = np.asarray(p0, dtype=np.float32)
        v["pos"][n:] = np.asarray(p1, dtype=np.float32)
        v["normal"][:, 0] = 1.0
        v["cor"][:] = (*cor, 255)
        k = np.arange(n, dtype=np.uint32)
        kn = (k + 1) % n
        idx = np.empty(n * 6, dtype=np.uint32)
        idx[0::6], idx[1::6], idx[2::6] = k, kn, n + kn
        idx[3::6], idx[4::6], idx[5::6] = k, n + kn, n + k
        partes.append((v, idx))
        ancoras.append(p1[0])
    for k in range(1, len(ancoras)):
        pa, pb = ancoras[0], ancoras[k]
        vp = np.zeros(3, dtype=DTYPE_VERTICE)
        vp["pos"][:] = [pa, pb, (0.5 * (pa[0] + pb[0]), 0.5 * (pa[1] + pb[1]), 0.5 * (pa[2] + pb[2]))]
        vp["normal"][:, 2] = 1.0
        vp["cor"][:] = (*cor, 255)
        partes.append((vp, np.array([0, 1, 2], dtype=np.uint32)))
    return _juntar_malhas(*partes)


def _plano_eixo(eixo: str, pos: float, sinal: float) -> np.ndarray:
    if eixo == "z":
        return np.array([[0.0, 0.0, sinal, -sinal * pos]], dtype=np.float64)
    if eixo == "y":
        return np.array([[0.0, sinal, 0.0, -sinal * pos]], dtype=np.float64)
    return np.array([[sinal, 0.0, 0.0, -sinal * pos]], dtype=np.float64)


def _normal_eixo(eixo: str, sinal: float) -> tuple[float, float, float]:
    if eixo == "z":
        return (0.0, 0.0, sinal)
    if eixo == "y":
        return (0.0, sinal, 0.0)
    return (sinal, 0.0, 0.0)


@pytest.mark.parametrize("cenario", ["porta_e_2_janelas", "janela_e_basculante"])
def test_34_parede_10x3_aberturas_orientacoes(nativo, cenario):
    """FALHA HOJE (N1): parede 10x3 cortada pelo eixo nas 2 orientações (x,y trocados) e 2 sentidos."""
    if cenario == "porta_e_2_janelas":
        ext = [
            (0.0, 0.0), (0.8, 0.0), (0.8, 2.1), (1.7, 2.1),
            (1.7, 0.0), (10.0, 0.0), (10.0, 3.0), (0.0, 3.0),
        ]
        # Janela mais alta (verga 2.4) antes da janela mais baixa (verga 2.1): ponte cruza em +z
        furos = [_ret(3.0, 1.0, 5.2, 2.4), _ret(6.5, 0.9, 8.8, 2.1)]
        pts_sol_2d = [(0.31, 1.53), (2.37, 0.41), (5.83, 1.61), (9.41, 2.73)]
        pts_vaz_2d = [(1.25, 1.0), (4.1, 1.7), (7.65, 1.5)]
    else:
        ext = _ret(0.0, 0.0, 10.0, 3.0)
        # Janela (peitoril 1.0, verga 2.0) + basculante alto (peitoril 2.1, verga 2.7): pontes colidem em -z
        furos = [_ret(3.0, 1.0, 5.5, 2.0), _ret(6.0, 2.1, 8.0, 2.7)]
        pts_sol_2d = [(1.13, 1.47), (5.73, 1.51), (7.01, 0.83), (9.37, 2.71)]
        pts_vaz_2d = [(4.25, 1.5), (7.0, 2.4)]

    area_esp = _area_poligono(ext) - sum(_area_poligono(f) for f in furos)
    falhas: list[str] = []
    for eixo in ("y", "x"):
        v, i = _prisma_aneis_eixo([ext] + furos, eixo=eixo, c0=0.0, c1=0.2)
        for sinal in (1.0, -1.0):
            pl = _plano_eixo(eixo, 0.1, sinal)
            vt, it, desc = _chamar_secao(nativo, v, i, pl)
            area = _area_total(vt, it)
            if desc != 0 or abs(area - area_esp) > TOL_AREA:
                falhas.append(f"{cenario} eixo={eixo} sinal={sinal:+.0f}: area={area:.4f} (esp {area_esp:.4f}), desc={desc}")
                continue
            n_pl = _normal_eixo(eixo, sinal)
            for a, b in pts_sol_2d:
                assert _contar_triangulos_cobrindo_ponto(vt, it, _ponto_3d(a, b, 0.1, eixo), n_pl) == 1
            for a, b in pts_vaz_2d:
                assert _contar_triangulos_cobrindo_ponto(vt, it, _ponto_3d(a, b, 0.1, eixo), n_pl) == 0
            _checar_orientacao_e_normal(vt, it, pl)
    assert not falhas, "Cortes da parede com falha:\n" + "\n".join(falhas)


def test_35_laje_12x8_quatro_furos_pontes_colidem(nativo):
    """FALHA HOJE (N1): laje 12x8 com 4 furos retangulares fixos cujas pontes colidem no mesmo vértice externo."""
    ext = _ret(0.0, 0.0, 12.0, 8.0)
    furos = [
        _ret(1.0, 1.0, 3.5, 3.2),
        _ret(4.5, 0.8, 7.0, 4.6),
        _ret(1.2, 4.4, 3.8, 6.8),
        _ret(7.8, 2.2, 10.6, 6.5),
    ]
    area_esp = _area_poligono(ext) - sum(_area_poligono(f) for f in furos)
    v, i = _prisma_aneis_eixo([ext] + furos, eixo="z", c0=0.0, c1=0.3)

    pts_sol = [(0.41, 0.37, 0.15), (4.03, 2.51, 0.15), (7.37, 5.13, 0.15), (11.31, 7.43, 0.15)]
    pts_vaz = [(2.25, 2.1, 0.15), (5.75, 2.7, 0.15), (2.5, 5.6, 0.15), (9.2, 4.35, 0.15)]
    falhas: list[str] = []
    for sinal in (1.0, -1.0):
        pl = _plano_eixo("z", 0.15, sinal)
        vt, it, desc = _chamar_secao(nativo, v, i, pl)
        area = _area_total(vt, it)
        if desc != 0 or abs(area - area_esp) > TOL_AREA:
            falhas.append(f"sinal={sinal:+.0f}: area={area:.4f} (esp {area_esp:.4f}), desc={desc}")
            continue
        n_pl = (0.0, 0.0, sinal)
        for p in pts_sol:
            assert _contar_triangulos_cobrindo_ponto(vt, it, p, n_pl) == 1
        for p in pts_vaz:
            assert _contar_triangulos_cobrindo_ponto(vt, it, p, n_pl) == 0
        _checar_orientacao_e_normal(vt, it, pl)
    assert not falhas, "Cortes da laje 12x8 com falha:\n" + "\n".join(falhas)


def _dentro_laje_l(x0: float, y0: float, x1: float, y1: float, margem: float) -> bool:
    """Confere se o retângulo [x0,x1]x[y0,y1] cabe com `margem` dentro da laje em L (12x8 sem [6.5,12]x[4.5,8])."""
    if x0 < margem or y0 < margem or x1 > 12.0 - margem or y1 > 8.0 - margem:
        return False
    return not (x1 > 6.5 - margem and y1 > 4.5 - margem)


def _gerar_furos_disjuntos(
    rng: np.random.Generator, n_furos: int, em_l: bool, margem: float = 0.25,
) -> list[tuple[float, float, float, float]]:
    caixas: list[tuple[float, float, float, float]] = []
    for _ in range(4000):
        if len(caixas) == n_furos:
            break
        w = float(rng.uniform(0.6, 2.2))
        h = float(rng.uniform(0.6, 1.8))
        x0 = float(rng.uniform(margem, 12.0 - margem - w))
        y0 = float(rng.uniform(margem, 8.0 - margem - h))
        x1, y1 = x0 + w, y0 + h
        if em_l and not _dentro_laje_l(x0, y0, x1, y1, margem):
            continue
        if any(not (x1 + margem <= ax0 or x0 >= ax1 + margem or y1 + margem <= ay0 or y0 >= ay1 + margem)
               for ax0, ay0, ax1, ay1 in caixas):
            continue
        caixas.append((x0, y0, x1, y1))
    assert len(caixas) == n_furos, f"não gerou {n_furos} furos disjuntos"
    return caixas


def test_36_cinquenta_lajes_ret_e_l_furos_aleatorios(nativo):
    """FALHA HOJE (N1): 50 lajes (retangulares e em L) com 2 a 8 furos aleatórios (seed 1234), 2 sentidos."""
    rng = np.random.default_rng(1234)
    cont_ret = _ret(0.0, 0.0, 12.0, 8.0)
    cont_l = [(0.0, 0.0), (12.0, 0.0), (12.0, 4.5), (6.5, 4.5), (6.5, 8.0), (0.0, 8.0)]

    falhas: list[str] = []
    total_cortes = 0
    for idx in range(50):
        em_l = (idx % 2 == 1)
        ext = cont_l if em_l else cont_ret
        n_furos = int(rng.integers(2, 9))
        caixas = _gerar_furos_disjuntos(rng, n_furos, em_l=em_l)
        furos = [_ret(x0, y0, x1, y1) for x0, y0, x1, y1 in caixas]
        area_esp = _area_poligono(ext) - sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in caixas)
        v, i = _prisma_aneis_eixo([ext] + furos, eixo="z", c0=0.0, c1=0.3)

        for sinal in (1.0, -1.0):
            total_cortes += 1
            pl = _plano_eixo("z", 0.15, sinal)
            vt, it, desc = _chamar_secao(nativo, v, i, pl)
            area = _area_total(vt, it)
            if desc != 0 or abs(area - area_esp) > TOL_AREA:
                falhas.append(
                    f"laje#{idx} ({'L' if em_l else 'ret'}, {n_furos} furos) sinal={sinal:+.0f}: "
                    f"area={area:.4f} (esp {area_esp:.4f}), desc={desc}"
                )
                continue
            n_pl = (0.0, 0.0, sinal)
            assert _contar_triangulos_cobrindo_ponto(vt, it, (0.09, 0.11, 0.15), n_pl) == 1
            for x0, y0, x1, y1 in caixas:
                assert _contar_triangulos_cobrindo_ponto(vt, it, (0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.15), n_pl) == 0
            _checar_orientacao_e_normal(vt, it, pl)

    assert not falhas, f"{len(falhas)}/{total_cortes} cortes falharam:\n" + "\n".join(falhas[:12])


def test_37_casca_aberta_3_planos_caixa_descarta_uma(nativo):
    """Lacuna N4: casca aberta (sem tampa +z) cortada por 3 planos da caixa de 6 planos conta 1 descartada."""
    v, i = _caixa((0.0, 0.0, 0.0), (4.0, 4.0, 4.0), omitir_faces=("+z",))
    planos = np.array([
        [1.0, 0.0, 0.0, -1.0],   # corta em x=1 (intercepta borda aberta +z)
        [-1.0, 0.0, 0.0, 3.0],   # corta em x=3 (intercepta borda aberta +z)
        [0.0, 1.0, 0.0, -1.0],   # corta em y=1 (intercepta borda aberta +z)
        [0.0, -1.0, 0.0, 5.0],   # fora da casca (y <= 4)
        [0.0, 0.0, 1.0, 1.0],    # fora da casca (z >= 0)
        [0.0, 0.0, -1.0, 5.0],   # fora da casca (z <= 4)
    ], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, planos)
    assert desc == 1
    assert vt.size == 0 and it.size == 0


def test_38_anel_vazio_e_peca_nao_cortada_sem_erro(nativo):
    """Lacuna N4: malha vazia, peça não cortada e `segs.empty()` (tangência/cancelamento; não alcança `aneis.empty()`)."""
    pl_z = np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64)

    # 1) Malha vazia
    v_vazio = np.zeros(0, dtype=DTYPE_VERTICE)
    i_vazio = np.zeros(0, dtype=np.uint32)
    vt, it, desc = _chamar_secao(nativo, v_vazio, i_vazio, pl_z)
    assert vt.size == 0 and it.size == 0 and desc == 0

    # 2) Peça que o plano não corta (dos dois lados e fora de uma caixa de 6 planos)
    v_cx, i_cx = _caixa((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    for pl in (
        np.array([[0.0, 0.0, 1.0, -5.0]], dtype=np.float64),
        np.array([[0.0, 0.0, -1.0, 5.0]], dtype=np.float64),
        np.array([
            [1.0, 0.0, 0.0, -5.0], [-1.0, 0.0, 0.0, 8.0],
            [0.0, 1.0, 0.0, -5.0], [0.0, -1.0, 0.0, 8.0],
            [0.0, 0.0, 1.0, -5.0], [0.0, 0.0, -1.0, 8.0],
        ], dtype=np.float64),
    ):
        vt, it, desc = _chamar_secao(nativo, v_cx, i_cx, pl)
        assert vt.size == 0 and it.size == 0 and desc == 0

    # 3) Saída por `segs.empty()` (não alcança `aneis.empty()`): tangência sem cruzar e par de caixas idênticas
    vt, it, desc = _chamar_secao(nativo, v_cx, i_cx, np.array([[0.0, 0.0, 1.0, 0.0]], dtype=np.float64))
    assert vt.size == 0 and it.size == 0 and desc == 0

    v_dup, i_dup = _juntar_compartilhando_vertices(_caixa((0.0, 0.0, 0.0), (2.0, 2.0, 2.0)), _caixa((0.0, 0.0, 0.0), (2.0, 2.0, 2.0)))
    vt, it, desc = _chamar_secao(nativo, v_dup, i_dup, pl_z)
    assert vt.size == 0 and it.size == 0 and desc == 0


def _gerar_furos_perto_reflexo(
    rng: np.random.Generator, n_furos: int, tipo: str, margem: float = 0.2,
) -> list[tuple[float, float, float, float]]:
    caixas: list[tuple[float, float, float, float]] = []
    for _ in range(6000):
        if len(caixas) == n_furos:
            break
        w, h = float(rng.uniform(0.45, 1.35)), float(rng.uniform(0.45, 1.15))
        if len(caixas) < n_furos // 2:
            cx, cy = (6.5, 4.5) if tipo == "L" else (3.5 if len(caixas) % 2 == 0 else 8.5, 4.0)
            x0 = float(rng.uniform(max(margem, cx - 3.5), min(12.0 - margem - w, cx + 2.5)))
            y0 = float(rng.uniform(max(margem, cy - 3.5), min(8.0 - margem - h, cy + 2.0)))
        else:
            x0, y0 = float(rng.uniform(margem, 12.0 - margem - w)), float(rng.uniform(margem, 8.0 - margem - h))
        x1, y1 = x0 + w, y0 + h
        cabe = _dentro_laje_l(x0, y0, x1, y1, margem) if tipo == "L" else (
            margem <= x0 and margem <= y0 and x1 <= 12.0 - margem and y1 <= 8.0 - margem
            and not (x1 > 3.5 - margem and x0 < 8.5 + margem and y1 > 4.0 - margem)
        )
        if not cabe or any(not (x1 + margem <= ax0 or x0 >= ax1 + margem or y1 + margem <= ay0 or y0 >= ay1 + margem)
                           for ax0, ay0, ax1, ay1 in caixas):
            continue
        caixas.append((x0, y0, x1, y1))
    assert len(caixas) == n_furos, f"não gerou {n_furos} furos disjuntos ({tipo})"
    return caixas


def test_39_lajes_l_e_u_furos_setor_reflexo(nativo):
    """Setor reflexo de `conectar_furo`: 60 lajes em L e U com 12 a 16 furos perto dos cantos reflexos, 2 sentidos."""
    cont_l = [(0.0, 0.0), (12.0, 0.0), (12.0, 4.5), (6.5, 4.5), (6.5, 8.0), (0.0, 8.0)]
    cont_u = [(0.0, 0.0), (12.0, 0.0), (12.0, 8.0), (8.5, 8.0), (8.5, 4.0), (3.5, 4.0), (3.5, 8.0), (0.0, 8.0)]
    falhas: list[str] = []
    for seed in (4321, 4322, 4323):
        rng = np.random.default_rng(seed)
        for idx in range(20):
            tipo = "L" if idx % 2 == 0 else "U"
            ext = cont_l if tipo == "L" else cont_u
            caixas = _gerar_furos_perto_reflexo(rng, int(rng.integers(12, 17)), tipo)
            area_esp = _area_poligono(ext) - sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in caixas)
            v, i = _prisma_aneis_eixo([ext] + [_ret(*c) for c in caixas], eixo="z", c0=0.0, c1=0.3)
            for sinal in (1.0, -1.0):
                pl = _plano_eixo("z", 0.15, sinal)
                vt, it, desc = _chamar_secao(nativo, v, i, pl)
                area = _area_total(vt, it)
                if desc != 0 or abs(area - area_esp) > TOL_AREA:
                    falhas.append(f"seed={seed} #{idx} ({tipo},{len(caixas)}f) s={sinal:+.0f}: area={area:.4f}/{area_esp:.4f} desc={desc}")
                    continue
                n_pl = (0.0, 0.0, sinal)
                assert _contar_triangulos_cobrindo_ponto(vt, it, (0.09, 0.11, 0.15), n_pl) == 1
                for x0, y0, x1, y1 in caixas:
                    assert _contar_triangulos_cobrindo_ponto(vt, it, (0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.15), n_pl) == 0
                _checar_orientacao_e_normal(vt, it, pl)
    assert not falhas, f"{len(falhas)}/120 cortes falharam:\n" + "\n".join(falhas[:12])
