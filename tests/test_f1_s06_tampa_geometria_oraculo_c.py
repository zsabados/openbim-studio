# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F1-S06b-C1c-OR: regressões da revisão crítica, desempenho e mutantes para `obimcore.secao_malha`.

Não editar na implementação. Checa apenas comportamento (área, centroide, cobertura, contagem e tempo).

Decisão do dono do produto (1ª versão):
- Um vazio fechado interno (casca interna separada sem contato com a externa) sai PREENCHIDO na
  1ª versão, pois cada casca é processada isoladamente para evitar furos falsos em sólidos sobrepostos.
  Esse contrato é fixado por `test_33_vazio_fechado_interno_preenchido_po`.

Casos que FALHAM hoje no build atual (defeitos da revisão crítica):
- `test_19_degraus_desiguais_8_orientacoes`: 2 de 8 orientações descartam a casca (item 2).
- `test_20_juncoes_t_desempenho[500-5.0]` e `[1000-15.0]`: junção em T quase cúbica estoura prazo (item 1).
- `test_21_anel_na_borda_varios_jeitos[tri_externo_borda]` e `[ilha_tocando_furo]`: 4 de 8 orientações descartam (item 2).
- `test_25_circulo_20000_lados_mantem_forma`: simplificação iterativa degrada para ~48 lados (item 4).
- `test_26_coordenada_grande_peca_pequena_nao_some[1e4_pilar]` e `[1e5_montante]`: área 0 e `descartadas == 0` (item 5).
- `test_27_nao_cortada_200k_triangulos_rapida`: filtro AABB roda depois da separação em cascas (item 6).

Mutantes sobreviventes de `native/obimcore/nucleo/tampa.cpp` mortos por este arquivo:
- M4 (L37, `ponto_em_tri` estrito) -> `test_24_grade_furos_alinhados_5x5_e_20x20`
- M6 (L379, sem checagem de área) -> `test_30_casca_auto_intersectante_descartada`
- M7 (L96, ponte no extremo de menor x) -> sobrevive; equivalente em segurança (nunca desenha errado, descarta até menos)
- M10 (L464, vizinhança só na própria célula) -> `test_31_divisa_celula_vizinhanca_27`
- M11 (L106, ponte sem teste de vértice no triângulo) -> `test_29_ponte_furo_entalhe_eberly`
- M12 (L344, pai = primeiro anel que contém, não o menor) -> `test_23_ilha_dentro_de_furo_e_quatro_niveis`
- M14 (L440, `tol_fech = eps`) -> `test_32_folga_dois_eps_fecha`
"""
from __future__ import annotations

import math
import multiprocessing
import time

import numpy as np
import pytest
from openbim_app.viewport.formato_malha import DTYPE_VERTICE

from apoio_tampa_geometria import (
    COR_PADRAO, TOL_AREA, _area_total, _caixa, _centroide, _chamar_secao,
    _checar_orientacao_e_normal, _contar_triangulos_cobrindo_ponto,
    _juntar_compartilhando_vertices, _juntar_malhas, _quad, nativo,  # noqa: F401
)


def _area_poligono(pts: list[tuple[float, float]]) -> float:
    return abs(0.5 * sum(pts[k][0] * pts[(k + 1) % len(pts)][1] - pts[(k + 1) % len(pts)][0] * pts[k][1] for k in range(len(pts))))


def _prisma_aneis(
    aneis_2d: list[list[tuple[float, float]]], z0: float = 0.0, z1: float = 1.0, cor: tuple[int, int, int] = COR_PADRAO,
) -> tuple[np.ndarray, np.ndarray]:
    """Monta paredes laterais dos anéis 2D numa mesma casca 3D (conectados em z=z1, fora do corte z=0.5)."""
    partes: list[tuple[np.ndarray, np.ndarray]] = []
    ancoras: list[tuple[float, float, float]] = []
    for pts_2d in aneis_2d:
        n = len(pts_2d)
        v = np.zeros(n * 2, dtype=DTYPE_VERTICE)
        pts = np.asarray(pts_2d, dtype=np.float32)
        v["pos"][:n, :2], v["pos"][:n, 2] = pts, z0
        v["pos"][n:, :2], v["pos"][n:, 2] = pts, z1
        v["normal"][:, 0] = 1.0
        v["cor"][:] = (*cor, 255)
        k = np.arange(n, dtype=np.uint32)
        kn = (k + 1) % n
        idx = np.empty(n * 6, dtype=np.uint32)
        idx[0::6], idx[1::6], idx[2::6] = k, kn, n + kn
        idx[3::6], idx[4::6], idx[5::6] = k, n + kn, n + k
        partes.append((v, idx))
        ancoras.append((float(pts[0, 0]), float(pts[0, 1]), z1))
    for k in range(1, len(ancoras)):
        p0, p1 = ancoras[0], ancoras[k]
        vp = np.zeros(3, dtype=DTYPE_VERTICE)
        vp["pos"][:] = [p0, p1, (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]), z1)]
        vp["normal"][:, 2] = 1.0
        vp["cor"][:] = (*cor, 255)
        partes.append((vp, np.array([0, 1, 2], dtype=np.uint32)))
    return _juntar_malhas(*partes)


def _malha_juncoes_t(n_juncoes: int) -> tuple[np.ndarray, np.ndarray]:
    """Caixa longa [0, N]x[0, 2]x[0, 1] + N caixinhas encostadas em y=2 (N-1 vértices T no corte z=0.5)."""
    partes = [_caixa((0.0, 0.0, 0.0), (float(n_juncoes), 2.0, 1.0))]
    partes.extend(_caixa((float(k), 2.0, 0.0), (float(k + 1), 3.0, 1.0)) for k in range(n_juncoes))
    return _juntar_malhas(*partes)


def _chamar_com_timeout(nativo, v: np.ndarray, i: np.ndarray, planos: np.ndarray, limite_s: float):
    """Executa `secao_malha` em processo isolado com timeout rígido para não travar a suíte."""
    ctx = multiprocessing.get_context("fork")
    conn_pai, conn_filho = ctx.Pipe(duplex=False)

    def _alvo():
        t0 = time.perf_counter()
        vt, it, desc = _chamar_secao(nativo, v, i, planos)
        conn_filho.send((_area_total(vt, it), int(desc), int(it.size // 3), time.perf_counter() - t0))
        conn_filho.close()

    proc = ctx.Process(target=_alvo)
    proc.start()
    conn_filho.close()
    proc.join(timeout=limite_s)
    if proc.is_alive():
        proc.kill()
        proc.join()
        conn_pai.close()
        pytest.fail(f"secao_malha excedeu o limite generoso de {limite_s:.1f} s")
    assert proc.exitcode == 0, f"processo filho encerrou com código {proc.exitcode}"
    res = conn_pai.recv()
    conn_pai.close()
    return res


def test_19_degraus_desiguais_8_orientacoes(nativo):
    """FALHA HOJE (item 2): caixas desiguais encostadas por aresta nas 8 orientações -> área 5.0 e 0 descartadas."""
    cx_a = _caixa((0, 0, 0), (2, 2, 2), cor=COR_PADRAO)
    cantos = [
        ((0, -1, -1), (2, 0, 0), (1.0, -0.5, -0.5)),
        ((0, 2, -1), (2, 3, 0), (1.0, 2.5, -0.5)),
        ((0, -1, 2), (2, 0, 3), (1.0, -0.5, 2.5)),
        ((0, 2, 2), (2, 3, 3), (1.0, 2.5, 2.5)),
    ]
    falhas: list[str] = []
    for mn, mx, pt_b in cantos:
        v, i = _juntar_compartilhando_vertices(cx_a, _caixa(mn, mx, cor=COR_PADRAO))
        for sinal in (1.0, -1.0):
            pl = np.array([[sinal, 0.0, 0.0, -sinal]], dtype=np.float64)
            vt, it, desc = _chamar_secao(nativo, v, i, pl)
            area = _area_total(vt, it)
            if desc != 0 or abs(area - 5.0) > TOL_AREA:
                falhas.append(f"canto={mn} sinal={sinal:+.0f}: area={area:.4f}, desc={desc}")
                continue
            assert _contar_triangulos_cobrindo_ponto(vt, it, (1.0, 1.0, 1.0), (sinal, 0.0, 0.0)) >= 1
            assert _contar_triangulos_cobrindo_ponto(vt, it, pt_b, (sinal, 0.0, 0.0)) >= 1
            _checar_orientacao_e_normal(vt, it, pl)
    assert not falhas, "Orientações com falha:\n" + "\n".join(falhas)


@pytest.mark.parametrize("n_juncoes,limite_s", [(50, 2.0), (500, 5.0), (1000, 15.0)], ids=["50-2.0", "500-5.0", "1000-15.0"])
def test_20_juncoes_t_desempenho(nativo, n_juncoes, limite_s):
    """FALHA HOJE em N=500 e N=1000 (item 1): peça com muitas junções em T conclui em tempo generoso."""
    v, i = _malha_juncoes_t(n_juncoes)
    planos = np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64)
    area, desc, n_tris, dt = _chamar_com_timeout(nativo, v, i, planos, limite_s)
    assert desc == 0 and n_tris > 0
    assert abs(area - 3.0 * n_juncoes) <= 1e-2
    assert dt <= limite_s


@pytest.mark.parametrize("cenario", ["tri_externo_borda", "ilha_tocando_furo", "furo_tocando_externo"])
def test_21_anel_na_borda_varios_jeitos(nativo, cenario):
    """FALHA HOJE em tri_externo_borda e ilha_tocando_furo (item 2): vértice de um anel sobre a borda de outro."""
    planos_z = (np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64), np.array([[0.0, 0.0, -1.0, 0.5]], dtype=np.float64))
    if cenario == "tri_externo_borda":
        ext = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]
        variacoes = {
            "esq": [ext, [(0.0, 2.0), (-1.0, 1.0), (-1.0, 3.0)]],
            "dir": [ext, [(4.0, 2.0), (5.0, 3.0), (5.0, 1.0)]],
            "inf": [ext, [(2.0, 0.0), (1.0, -1.0), (3.0, -1.0)]],
            "sup": [ext, [(2.0, 4.0), (3.0, 5.0), (1.0, 5.0)]],
        }
        area_esp = 17.0
    elif cenario == "ilha_tocando_furo":
        ext6 = [(0.0, 0.0), (6.0, 0.0), (6.0, 6.0), (0.0, 6.0)]
        furo4 = [(1.0, 1.0), (5.0, 1.0), (5.0, 5.0), (1.0, 5.0)]
        variacoes = {
            "esq": [ext6, furo4, [(1.0, 3.0), (3.0, 2.0), (3.0, 4.0)]],
            "dir": [ext6, furo4, [(5.0, 3.0), (3.0, 4.0), (3.0, 2.0)]],
            "inf": [ext6, furo4, [(3.0, 1.0), (4.0, 3.0), (2.0, 3.0)]],
            "sup": [ext6, furo4, [(3.0, 5.0), (2.0, 3.0), (4.0, 3.0)]],
        }
        area_esp = 22.0
    else:
        ext = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]
        variacoes = {"losango_4_lados": [ext, [(2.0, 0.0), (4.0, 2.0), (2.0, 4.0), (0.0, 2.0)]]}
        area_esp = 8.0

    falhas: list[str] = []
    for nome, aneis in variacoes.items():
        v, i = _prisma_aneis(aneis)
        for pl in planos_z:
            vt, it, desc = _chamar_secao(nativo, v, i, pl)
            area = _area_total(vt, it)
            if desc != 0 or abs(area - area_esp) > TOL_AREA:
                falhas.append(f"{nome} n={pl[0, 2]:+.0f}: area={area:.4f} (esp {area_esp}), desc={desc}")
    assert not falhas, "\n".join(falhas)


def test_22_furos_tocando_entre_si(nativo):
    """Dois furos quadrados que se tocam num vértice interno -> área exata e ambos os centros vazios."""
    ext = [(0.0, 0.0), (6.0, 0.0), (6.0, 6.0), (0.0, 6.0)]
    f1 = [(1.0, 1.0), (3.0, 1.0), (3.0, 3.0), (1.0, 3.0)]
    f2 = [(3.0, 3.0), (5.0, 3.0), (5.0, 5.0), (3.0, 5.0)]
    v, i = _prisma_aneis([ext, f1, f2])
    for sinal in (1.0, -1.0):
        pl = np.array([[0.0, 0.0, sinal, -0.5 * sinal]], dtype=np.float64)
        vt, it, desc = _chamar_secao(nativo, v, i, pl)
        assert desc == 0 and abs(_area_total(vt, it) - 28.0) <= TOL_AREA
        assert _contar_triangulos_cobrindo_ponto(vt, it, (2.0, 2.0, 0.5), (0.0, 0.0, sinal)) == 0
        assert _contar_triangulos_cobrindo_ponto(vt, it, (4.0, 4.0, 0.5), (0.0, 0.0, sinal)) == 0
        assert _contar_triangulos_cobrindo_ponto(vt, it, (0.5, 0.5, 0.5), (0.0, 0.0, sinal)) >= 1
        _checar_orientacao_e_normal(vt, it, pl)


def test_23_ilha_dentro_de_furo_e_quatro_niveis(nativo):
    """Ilha dentro de furo (3 níveis) e furo dentro da ilha (4 níveis; mata M12 em L344)."""
    pl = np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64)
    v3, i3 = _prisma_aneis([
        [(0.0, 0.0), (8.0, 0.0), (8.0, 8.0), (0.0, 8.0)],
        [(1.0, 1.0), (7.0, 1.0), (7.0, 7.0), (1.0, 7.0)],
        [(2.5, 2.5), (5.5, 2.5), (5.5, 5.5), (2.5, 5.5)],
    ])
    vt3, it3, d3 = _chamar_secao(nativo, v3, i3, pl)
    assert d3 == 0 and abs(_area_total(vt3, it3) - 37.0) <= TOL_AREA
    assert _contar_triangulos_cobrindo_ponto(vt3, it3, (4.0, 4.0, 0.5), (0.0, 0.0, 1.0)) >= 1
    assert _contar_triangulos_cobrindo_ponto(vt3, it3, (1.5, 4.0, 0.5), (0.0, 0.0, 1.0)) == 0

    v4, i4 = _prisma_aneis([
        [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)],
        [(1.0, 1.0), (9.0, 1.0), (9.0, 9.0), (1.0, 9.0)],
        [(2.0, 2.0), (8.0, 2.0), (8.0, 8.0), (2.0, 8.0)],
        [(3.0, 3.0), (7.0, 3.0), (7.0, 7.0), (3.0, 7.0)],
    ])
    vt4, it4, d4 = _chamar_secao(nativo, v4, i4, pl)
    assert d4 == 0 and abs(_area_total(vt4, it4) - 56.0) <= TOL_AREA
    assert _contar_triangulos_cobrindo_ponto(vt4, it4, (5.0, 5.0, 0.5), (0.0, 0.0, 1.0)) == 0
    assert _contar_triangulos_cobrindo_ponto(vt4, it4, (2.5, 5.0, 0.5), (0.0, 0.0, 1.0)) >= 1
    assert _contar_triangulos_cobrindo_ponto(vt4, it4, (1.5, 5.0, 0.5), (0.0, 0.0, 1.0)) == 0
    _checar_orientacao_e_normal(vt4, it4, pl)


@pytest.mark.parametrize("lado", [5, 20], ids=["grade_5x5", "grade_20x20"])
def test_24_grade_furos_alinhados_5x5_e_20x20(nativo, lado):
    """Grades 5x5 e 20x20 de furos quadrados alinhados (mata M4 em L37): área exata e furos vazios."""
    tam = float(2 * lado + 1)
    ext = [(0.0, 0.0), (tam, 0.0), (tam, tam), (0.0, tam)]
    furos = [
        [(1.0 + 2 * gx, 1.0 + 2 * gy), (2.0 + 2 * gx, 1.0 + 2 * gy),
         (2.0 + 2 * gx, 2.0 + 2 * gy), (1.0 + 2 * gx, 2.0 + 2 * gy)]
        for gx in range(lado) for gy in range(lado)
    ]
    v, i = _prisma_aneis([ext] + furos)
    pl = np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64)
    t0 = time.perf_counter()
    vt, it, desc = _chamar_secao(nativo, v, i, pl)
    dt = time.perf_counter() - t0

    assert desc == 0 and abs(_area_total(vt, it) - (tam * tam - float(lado * lado))) <= 1e-2 and dt <= 5.0
    passo = 1 if lado == 5 else 4
    for gx in range(0, lado, passo):
        for gy in range(0, lado, passo):
            assert _contar_triangulos_cobrindo_ponto(vt, it, (1.5 + 2 * gx, 1.5 + 2 * gy, 0.5), (0.0, 0.0, 1.0)) == 0
    assert _contar_triangulos_cobrindo_ponto(vt, it, (0.5, 0.5, 0.5), (0.0, 0.0, 1.0)) >= 1


def test_25_circulo_20000_lados_mantem_forma(nativo):
    """FALHA HOJE (item 4): círculo de 20.000 lados mantém forma (erro relativo <= 1e-4; hoje vira ~48 lados)."""
    n_lados = 20000
    ang = np.linspace(0.0, 2.0 * math.pi, n_lados, endpoint=False)
    v, i = _prisma_aneis([list(zip(np.cos(ang).tolist(), np.sin(ang).tolist()))])
    pl = np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64)
    t0 = time.perf_counter()
    vt, it, desc = _chamar_secao(nativo, v, i, pl)
    dt = time.perf_counter() - t0

    area_esp = 0.5 * n_lados * math.sin(2.0 * math.pi / n_lados)
    area_obt = _area_total(vt, it)
    erro_rel = abs(area_obt - area_esp) / area_esp
    assert desc == 0
    assert erro_rel <= 1e-4, f"forma degradada: area={area_obt:.6f}, esp={area_esp:.6f}, err_rel={erro_rel:.6f}"
    assert dt <= 5.0


@pytest.mark.parametrize("caso", ["1e4_pilar", "1e5_montante"])
def test_26_coordenada_grande_peca_pequena_nao_some(nativo, caso):
    """FALHA HOJE (item 5): peça pequena em coordenada 1e4/1e5 não some em silêncio (ou gera tampa ou conta descartada)."""
    pl = np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64)
    if caso == "1e4_pilar":
        ang = np.linspace(0.0, 2.0 * math.pi, 64, endpoint=False)
        v, i = _prisma_aneis([[(1e4 + 0.2 * math.cos(a), 1e4 + 0.2 * math.sin(a)) for a in ang]])
    else:
        v, i = _caixa((1e5, 1e5, 0.0), (1e5 + 0.05, 1e5 + 0.05, 1.0))
    vt, it, desc = _chamar_secao(nativo, v, i, pl)
    area = _area_total(vt, it)
    assert area > 0.0 or desc >= 1, f"peça sumiu em silêncio ({caso}): area={area}, desc={desc}"


def test_27_nao_cortada_200k_triangulos_rapida(nativo):
    """FALHA HOJE (item 6): malha de 200k triângulos não cortada pelo plano devolve vazio rapidamente (<= 50 ms)."""
    n_quads = 100000
    v = np.zeros(n_quads * 4, dtype=DTYPE_VERTICE)
    xs = np.linspace(10.0, 11.9, n_quads, dtype=np.float32)
    v["pos"][0::4, 0], v["pos"][0::4, 1], v["pos"][0::4, 2] = xs, 10.0, 10.0
    v["pos"][1::4, 0], v["pos"][1::4, 1], v["pos"][1::4, 2] = xs + 0.01, 10.0, 10.0
    v["pos"][2::4, 0], v["pos"][2::4, 1], v["pos"][2::4, 2] = xs + 0.01, 10.01, 10.0
    v["pos"][3::4, 0], v["pos"][3::4, 1], v["pos"][3::4, 2] = xs, 10.01, 10.0
    v["normal"][:, 2] = 1.0
    v["cor"][:] = (*COR_PADRAO, 255)
    idx = ((np.arange(n_quads, dtype=np.uint32) * 4)[:, None] + np.array([0, 1, 2, 0, 2, 3], dtype=np.uint32)).ravel()
    pl = np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float64)

    t0 = time.perf_counter()
    vt, it, desc = _chamar_secao(nativo, v, idx, pl)
    dt = time.perf_counter() - t0
    assert vt.size == 0 and it.size == 0 and desc == 0
    assert dt <= 0.05, f"retorno sem corte levou {dt * 1000:.1f} ms (limite 50 ms)"


def test_28_ear_clipping_6000_pontos_tempo(nativo):
    """Anel não convexo (estrela) de 6000 vértices triangula com área exata em tempo generoso (<= 2.0 s)."""
    n = 6000
    ang = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    raios = np.where(np.arange(n) % 2 == 0, 10.0, 9.0)
    pts = list(zip((raios * np.cos(ang)).tolist(), (raios * np.sin(ang)).tolist()))
    v, i = _prisma_aneis([pts])
    pl = np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64)

    t0 = time.perf_counter()
    vt, it, desc = _chamar_secao(nativo, v, i, pl)
    dt = time.perf_counter() - t0
    area_esp = _area_poligono(pts)
    assert desc == 0 and abs(_area_total(vt, it) - area_esp) / area_esp <= 1e-4 and dt <= 2.0


def test_29_ponte_furo_entalhe_eberly(nativo):
    """Caso de Eberly (mata M11 em L106; M7 sobrevive e é equivalente em segurança): furo à direita de entalhe com vértice reflexo e vértice escondido."""
    ext_uv = [
        (0.0, 2.0), (2.0, 2.0), (9.0, 8.0), (11.0, 5.0),
        (12.0, 9.5), (9.0, 9.5), (6.0, 5.8), (5.5, 9.5), (0.0, 9.5),
    ]
    furo_uv = [(2.5, 4.2), (4.0, 5.0), (2.5, 5.8)]
    pl = np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64)
    for trocar in (False, True):
        ext = [(y, x) for x, y in ext_uv] if trocar else ext_uv
        furo = [(y, x) for x, y in furo_uv] if trocar else furo_uv
        v, i = _prisma_aneis([ext, furo])
        vt, it, desc = _chamar_secao(nativo, v, i, pl)
        assert desc == 0 and abs(_area_total(vt, it) - (_area_poligono(ext) - _area_poligono(furo))) <= TOL_AREA
        p_furo = (5.0, 3.0, 0.5) if trocar else (3.0, 5.0, 0.5)
        p_ent = (8.0, 6.2, 0.5) if trocar else (6.2, 8.0, 0.5)
        assert _contar_triangulos_cobrindo_ponto(vt, it, p_furo, (0.0, 0.0, 1.0)) == 0
        assert _contar_triangulos_cobrindo_ponto(vt, it, p_ent, (0.0, 0.0, 1.0)) == 0
        _checar_orientacao_e_normal(vt, it, pl)


def test_30_casca_auto_intersectante_descartada(nativo):
    """Casca auto-intersectante onde furo sai para fora do pai (mata M6 em L379): descarta sem tampa falsa."""
    ret_a = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]
    ret_b = [(1.0, 1.0), (3.0, 1.0), (3.0, 6.0), (1.0, 6.0)]
    v, i = _prisma_aneis([ret_a, ret_b])
    vt, it, desc = _chamar_secao(nativo, v, i, np.array([[0.0, 0.0, 1.0, -0.5]], dtype=np.float64))
    assert desc == 1 and it.size == 0 and vt.size == 0


def test_31_divisa_celula_vizinhanca_27(nativo):
    """Vértices a 0,6 eps em lados opostos da divisa x = 0,5 eps (mata M10 em L464): fundem numa casca fechada."""
    v_b, i_b = _caixa((0.8e-5, 0.0, 0.0), (2.0, 2.0, 2.0), omitir_faces=("-x",))
    face_mx = _quad((0.2e-5, 0.0, 0.0), (0.2e-5, 0.0, 2.0), (0.2e-5, 2.0, 2.0), (0.2e-5, 2.0, 0.0), (-1, 0, 0))
    v, i = _juntar_malhas((v_b, i_b), face_mx)
    pl = np.array([[0.0, 0.0, 1.0, -1.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, pl)
    assert desc == 0 and abs(_area_total(vt, it) - 4.0) <= TOL_AREA
    _checar_orientacao_e_normal(vt, it, pl)


def test_32_folga_dois_eps_fecha(nativo):
    """Folga de 2 eps no plano de corte em casca conectada em 3D (mata M14 em L440): fecha com tol_fech = 4 eps."""
    v_b, i_b = _caixa((0.0, 0.0, 0.0), (2.0, 2.0, 2.0), omitir_faces=("+x",))
    pts_px = ((2.0, 0.0, 0.0), (2.0, 2.0, 0.0), (2.0, 2.0, 2.0), (2.0, 0.0, 2.0), (2.0, 2e-5, 1.0))
    v_px = np.zeros(5, dtype=DTYPE_VERTICE)
    for k, p in enumerate(pts_px):
        v_px[k] = (np.array(p, dtype=np.float32), np.array((1.0, 0.0, 0.0), dtype=np.float32), (*COR_PADRAO, 255))
    v, i = _juntar_malhas((v_b, i_b), (v_px, np.array([0, 1, 4, 1, 2, 4, 2, 3, 4], dtype=np.uint32)))
    pl = np.array([[0.0, 0.0, 1.0, -1.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, pl)
    assert desc == 0 and abs(_area_total(vt, it) - 4.0) <= TOL_AREA
    _checar_orientacao_e_normal(vt, it, pl)


def test_33_vazio_fechado_interno_preenchido_po(nativo):
    """Decisão do PO (1ª versão): cavidade fechada interna (casca separada) sai preenchida; área inclui o vazio."""
    v, i = _juntar_malhas(_caixa((0.0, 0.0, 0.0), (4.0, 4.0, 4.0)), _caixa((1.0, 1.0, 1.0), (3.0, 3.0, 3.0)))
    pl = np.array([[1.0, 0.0, 0.0, -2.0]], dtype=np.float64)
    vt, it, desc = _chamar_secao(nativo, v, i, pl)
    assert desc == 0 and abs(_area_total(vt, it) - 20.0) <= TOL_AREA
    assert np.allclose(_centroide(vt, it), (2.0, 2.0, 2.0), atol=1e-4)
    assert _contar_triangulos_cobrindo_ponto(vt, it, (2.0, 2.0, 2.0), (1.0, 0.0, 0.0)) >= 1
    _checar_orientacao_e_normal(vt, it, pl)
