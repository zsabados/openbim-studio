# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP-O3-1: equivalencia exata O(K) vs O(K^2) em snaps2d, ref paralelo direto, cache de alinhamentos e guarda na barra."""
import math
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QMainWindow

from openbim_app.barra_estado import BarraEstadoStudio
from openbim_app.planta2d import leve, snaps2d
from openbim_app.planta2d.ferramentas import PecasDaCamada
from openbim_app.viewport import captura as _cap
from openbim_app.viewport.captura import RAIO_CAPTURA_PX
from openbim_app.viewport.captura_geometria import GeometriaCaptura
from test_f2_v2d_c3_oraculo import _peca

TOL = snaps2d._TOL_COINCIDE


def _paralelos_ref_ok2(seg, cursor, inicio, raio_m):
    """Referencia pura O(K^2) com `hypot >= _TOL_COINCIDE`."""
    ini = np.asarray(inicio, float)
    cur = np.asarray(cursor, float)
    v = cur - ini
    if float(np.hypot(v[0], v[1])) <= 1e-9 or not len(seg):
        return []
    a, b = seg[:, :2], seg[:, 2:]
    ab = b - a
    l2 = np.sum(ab * ab, axis=1)
    ok = l2 > 1e-12
    if not np.any(ok):
        return []
    seg_ok, ab_ok = seg[ok], ab[ok]
    u = ab_ok / np.sqrt(l2[ok])[:, None]
    d = u * np.where(u @ v >= 0.0, 1.0, -1.0)[:, None]
    t_proj = np.sum(v * d, axis=1)
    pes = ini + t_proj[:, None] * d
    dist = np.linalg.norm(cur - pes, axis=1)
    sel = (t_proj > 1e-9) & (dist <= raio_m)
    if not np.any(sel):
        return []
    idxs = np.argsort(dist[sel], kind="stable")
    out = []
    for p, s in zip(pes[sel][idxs], seg_ok[sel][idxs]):
        pt = (float(p[0]), float(p[1]))
        if all(math.hypot(pt[0] - q[0], pt[1] - q[1]) >= TOL for q, _ in out):
            out.append((pt, tuple(float(x) for x in s)))
    return out


def _candidatos_ref_ok2(pecas, cursor, mpp, inicio=None, ocultos=(), ativos=None, letra=None):
    ativos_set = None if ativos is None else frozenset(ativos)
    if ativos_set is not None and not ativos_set:
        return []
    seg_todos = snaps2d._segmentos(pecas, ocultos)
    if not len(seg_todos):
        return []
    cur = np.asarray(cursor, float)
    raio_m = RAIO_CAPTURA_PX * float(mpp)
    seg = snaps2d._segmentos_perto(seg_todos, cur, (RAIO_CAPTURA_PX + 1.0) * float(mpp) + 1e-9)
    out = []
    if len(seg):
        if ativos_set is None or any(t in ativos_set for t in ("final", "intersecao", "meio")):
            a3 = np.zeros((len(seg), 2, 3))
            a3[:, 0, :2], a3[:, 1, :2] = seg[:, :2], seg[:, 2:]
            geo = GeometriaCaptura(a3.reshape(-1, 3), a3, (), ())
            res = _cap.candidatos(
                [geo], tuple(cur / mpp), ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), None,
                lambda p: np.asarray(p)[:, :2] / mpp, lambda p: np.ones(len(p), bool),
            )
            for c in res:
                tipo = snaps2d._TIPO_CAPTURA.get(c.tipo)
                if tipo and (ativos_set is None or tipo in ativos_set):
                    out.append(snaps2d.Snap(tipo, (c.ponto[0], c.ponto[1]), c.dist_px))
        if inicio is not None and (ativos_set is None or "perpendicular" in ativos_set):
            for p in snaps2d._perpendiculares(seg, cur, inicio, raio_m):
                dist_m = math.hypot(cur[0] - p[0], cur[1] - p[1])
                if letra != "P" and dist_m > raio_m:
                    continue
                if all(math.hypot(p[0] - s.ponto[0], p[1] - s.ponto[1]) >= TOL for s in out):
                    out.append(snaps2d.Snap("perpendicular", p, dist_m / mpp))
    if ativos_set is None or "centro" in ativos_set:
        for cx, cy in snaps2d._centros(pecas, ocultos):
            dist_m = math.hypot(cur[0] - cx, cur[1] - cy)
            if dist_m <= raio_m and all(math.hypot(cx - s.ponto[0], cy - s.ponto[1]) >= TOL for s in out):
                out.append(snaps2d.Snap("centro", (cx, cy), dist_m / mpp))
    if inicio is not None and (ativos_set is None or "paralelo" in ativos_set):
        for p, _ref in _paralelos_ref_ok2(seg_todos, cur, inicio, raio_m):
            if all(math.hypot(p[0] - s.ponto[0], p[1] - s.ponto[1]) >= TOL for s in out):
                out.append(snaps2d.Snap("paralelo", p, math.hypot(cur[0] - p[0], cur[1] - p[1]) / mpp))
    out.sort(key=lambda s: (snaps2d._ORDEM[s.tipo], s.dist_px))
    return out


def _guias_ref_ok2(pecas, cursor, mpp, *, inicio=None, ocultos=(), snap=None):
    seg = snaps2d._segmentos(pecas, ocultos)
    if not len(seg):
        return []
    cur = np.asarray(cursor, float)
    pt = np.asarray(snap.ponto if snap is not None else cur, float)
    raio_m = RAIO_CAPTURA_PX * float(mpp)
    guias = []
    if inicio is not None and snap is not None and snap.tipo == "paralelo":
        guias.append(("paralelo", (float(inicio[0]), float(inicio[1]), float(snap.ponto[0]), float(snap.ponto[1]))))
        for p_par, ref in _paralelos_ref_ok2(seg, cur, inicio, raio_m):
            if math.hypot(p_par[0] - snap.ponto[0], p_par[1] - snap.ponto[1]) < TOL:
                guias.append(("paralelo", ref))
                break
    fv, fh = snaps2d._alinhamentos(seg, pt, raio_m)
    if fv is not None:
        guias.append(("alinhamento", (*fv, fv[0], float(pt[1]))))
    if fh is not None:
        guias.append(("alinhamento", (*fh, float(pt[0]), fh[1])))
    return guias


def _comparar_snaps(obt, esp):
    assert len(obt) == len(esp)
    for a, b in zip(obt, esp):
        assert a.tipo == b.tipo
        assert a.ponto == pytest.approx(b.ponto, abs=1e-12)
        assert a.dist_px == pytest.approx(b.dist_px, abs=1e-12)


def _comparar_guias(obt, esp):
    assert len(obt) == len(esp)
    for (ta, sa), (tb, sb) in zip(obt, esp):
        assert ta == tb
        assert sa == pytest.approx(sb, abs=1e-12)


def test_grade_fronteira_celula_nao_finito_e_cell_zero():
    g = snaps2d._Grade2D(TOL)
    # Cruzando borda da celula x = 1e-4: distancia 2e-9 < TOL -> 2o rejeitado
    assert g.aceitar(0.99999e-4, 0.0)
    assert not g.aceitar(1.00001e-4, 0.0)
    # Exatamente a distancia >= TOL em outra celula -> aceito
    assert g.aceitar(0.99999e-4 + 1.0001e-4, 0.0)
    # Nao-finitos rejeitados sem erro
    assert not g.aceitar(float("nan"), 0.0)
    assert not g.aceitar(float("inf"), 1.0)
    # cell <= 0 nao divide por zero
    g0 = snaps2d._Grade2D(0.0)
    assert g0.aceitar(1.0, 2.0) and g0.aceitar(1.0, 2.0)


def test_equivalencia_exata_paralelos_candidatos_e_guias():
    mpp = 0.01
    # Cena rica: segmentos horizontais, verticais, diagonais (inclusive angulos proximos), degenerados e nulos,
    # e um anel fechado perto do cursor para misturar final/meio/centro/perpendicular/intersecao + paralelo.
    segs = [
        (0.0, 0.0, 0.0, 0.0),          # nulo
        (1.0, 1.0, 1.0 + 1e-10, 1.0),  # degenerado (< 1e-12)
        (0.0, 0.0, 4.0, 0.0),          # horizontal exato
        (0.0, 0.5, 4.0, 0.50002),      # quase horizontal (dentro de _TOL_COINCIDE no pe)
        (0.0, 1.0, 4.0, 1.0015),       # quase horizontal (fora de _TOL_COINCIDE, cria 2o candidato)
        (5.0, -2.0, 5.0, 3.0),         # vertical
        (-2.0, -2.0, 2.0, 2.0),        # diagonal 45 deg
        (-2.0, -2.0, 2.0, 2.0008),     # diagonal levemente inclinada
        (-2.0, -2.0, 2.0, 2.0016),     # outra inclinacao
        (2.0, 3.9, 2.0, 4.1),          # intersecao/final perto do cursor H
        (1.9, 4.0, 2.1, 4.0),
    ]
    pecas = {
        "segs": _peca(arestas=segs),
        "quad": _peca(aneis=[[(2.95, 3.95), (3.05, 3.95), (3.05, 4.05), (2.95, 4.05)]]),
    }

    cenarios = [
        ((0.0, 4.0), (2.0, 4.02)),     # horizontal + finais/intersecao/meio
        ((0.0, 4.0), (3.0, 4.0)),      # colide com centro/meios/finais do quadrado
        ((0.0, 0.0), (2.5, 2.52)),     # diagonal com multiplos paralelos proximos
        ((1.0, 1.0), (1.01, 4.0)),     # vertical
        ((0.0, 0.0), (0.0, 0.0)),      # cursor == inicio (vetor nulo)
    ]
    for ini, cur in cenarios:
        obt_c = snaps2d.candidatos(pecas, cur, mpp, inicio=ini)
        esp_c = _candidatos_ref_ok2(pecas, cur, mpp, inicio=ini)
        _comparar_snaps(obt_c, esp_c)

        obt_p = snaps2d._paralelos(snaps2d._segmentos(pecas, ()), np.asarray(cur, float), ini, RAIO_CAPTURA_PX * mpp)
        esp_p = _paralelos_ref_ok2(snaps2d._segmentos(pecas, ()), cur, ini, RAIO_CAPTURA_PX * mpp)
        assert len(obt_p) == len(esp_p)
        for (pa, ra), (pb, rb) in zip(obt_p, esp_p):
            assert pa == pytest.approx(pb, abs=1e-12)
            assert ra == pytest.approx(rb, abs=1e-12)

        for snap in [s for s in obt_c if s.tipo == "paralelo"][:3]:
            _comparar_guias(
                snaps2d.guias_alinhamento(pecas, cur, mpp, inicio=ini, snap=snap),
                _guias_ref_ok2(pecas, cur, mpp, inicio=ini, snap=snap),
            )


def test_equivalencia_borda_celula_e_arco_diagonal():
    mpp = 0.01
    ini = (0.0, 0.0)
    cur = (1.0, 1.0)
    # Pontos de pe a ~1.0 * sqrt(2) no arco de 45 deg: alguns separados por < TOL atravessando borda de celula,
    # outros com |dx|<TOL e |dy|<TOL mas hypot(dx, dy) >= TOL (onde `np.round` divergia de O(K^2)).
    angs = np.linspace(math.pi / 4 - 0.002, math.pi / 4 + 0.002, 120)
    segs = [(0.0, 0.0, 3.0 * math.cos(a), 3.0 * math.sin(a)) for a in angs]
    pecas = {"arco": _peca(arestas=segs)}
    _comparar_snaps(
        snaps2d.candidatos(pecas, cur, mpp, inicio=ini),
        _candidatos_ref_ok2(pecas, cur, mpp, inicio=ini),
    )


def test_cache_alinhamentos_reutiliza_e_invalida():
    cam = leve.CamadaLeve("N0", 0.0, (-1e9, 1e9))
    cam.trocar_provisoria("A", np.array([(0.0, 0.0, 4.0, 0.0), (4.0, 0.0, 4.0, 3.0), (4.0, 3.0, 0.0, 3.0), (0.0, 3.0, 0.0, 0.0)]))
    pecas = PecasDaCamada(cam)
    sn = snaps2d.SnapsPlanta(pecas, ativos={"final", "meio", "alinhamento"})

    snaps2d._CACHE_ALINH_V = snaps2d._CACHE_ALINH_RES = None

    r = sn.resolver((0.03, 1.0), 0.01)
    assert r.snap is not None and r.snap.tipo == "alinhamento"
    v_cache_1 = snaps2d._CACHE_ALINH_V[2]
    # Mesmo `seg`, novo `pt` (snap.ponto != cursor): reusa `v` do cache (mesmo objeto ndarray)
    g1 = snaps2d.guias_alinhamento(pecas, (0.03, 1.0), 0.01, snap=r.snap)
    assert snaps2d._CACHE_ALINH_V[2] is v_cache_1 and len(g1) >= 1
    res_cache_1 = snaps2d._CACHE_ALINH_RES[2]
    # Mesmo `seg` e mesmo `pt`: hit completo em `_CACHE_ALINH_RES` (mesma tupla resultado)
    g2 = snaps2d.guias_alinhamento(pecas, (0.03, 1.0), 0.01, snap=r.snap)
    assert g2 == g1 and snaps2d._CACHE_ALINH_RES[2] is res_cache_1

    # Alterar a camada invalida `_segs_cache` e `_alinhamentos`
    cam.transladar(["A"], (10.0, 0.0))
    assert sn.resolver((0.03, 1.0), 0.01).snap is None
    assert snaps2d._CACHE_ALINH_V[2] is not v_cache_1
    v_cache_2 = snaps2d._CACHE_ALINH_V[2]
    r2 = sn.resolver((10.03, 1.0), 0.01)
    assert r2.snap is not None and r2.ponto == pytest.approx((10.0, 1.0), abs=1e-6)
    assert snaps2d._CACHE_ALINH_V[2] is v_cache_2


def test_desempenho_75k_segmentos_horiz_e_diag():
    cam = leve.CamadaLeve("N0", 0.0, (-1e9, 1e9))
    rng = np.random.default_rng(7)
    bg = np.column_stack([
        rng.uniform(-50.0, 50.0, 70000),
        rng.uniform(-50.0, 0.0, 70000),
        rng.uniform(-50.0, 50.0, 70000),
        rng.uniform(-50.0, 0.0, 70000),
    ])
    ang_h = np.linspace(-0.025, 0.025, 3500)
    h = np.column_stack([np.zeros(3500), np.zeros(3500), 4.0 * np.cos(ang_h), 4.0 * np.sin(ang_h)])
    ang_d = math.pi / 4 + np.linspace(-0.025, 0.025, 3500)
    d = np.column_stack([np.full(3500, 10.0), np.full(3500, 10.0), 10.0 + 4.0 * np.cos(ang_d), 10.0 + 4.0 * np.sin(ang_d)])
    segs = np.vstack([bg, h, d])
    cam._por("P0", {
        "nivel": "N0", "outro": False, "eixo": None, "z_topo": 0.0, "eh_viga": False,
        "segs": segs, "aneis": (), "ar": segs, "caixa": (-50.0, -50.0, 50.0, 50.0),
        "prov": False, "hachura": None, "aneis_vista": (),
    })
    pecas = PecasDaCamada(cam)
    sn = snaps2d.SnapsPlanta(pecas)
    mpp = 0.01
    ini = (0.0, 20.0)
    _ = pecas.segmentos(())

    for nome, cur in [("horiz", (3.0, 20.02)), ("diag", (3.0, 23.02))]:
        t0 = time.perf_counter()
        r = sn.resolver(cur, mpp, inicio=ini)
        dt_res_ms = (time.perf_counter() - t0) * 1000.0
        assert r.snap is not None and r.snap.tipo == "paralelo"
        t1 = time.perf_counter()
        g = snaps2d.guias_alinhamento(pecas, cur, mpp, inicio=ini, snap=r.snap)
        dt_guias_ms = (time.perf_counter() - t1) * 1000.0
        assert any(t == "paralelo" for t, _ in g)
        print(f"[{nome}] resolver={dt_res_ms:.2f}ms guias={dt_guias_ms:.2f}ms")
        assert dt_res_ms < 200.0, f"{nome} resolver lento: {dt_res_ms:.2f} ms"
        assert dt_guias_ms < 200.0, f"{nome} guias lento: {dt_guias_ms:.2f} ms"


def test_barra_estado_guarda_definir_snap_ativo(monkeypatch):
    QApplication.instance() or QApplication([])
    j = QMainWindow()
    b = BarraEstadoStudio(j.statusBar(), parent=j)
    chamadas = []
    orig = b._atualizar_snap_btn

    def espiao(tipo):
        chamadas.append(tipo)
        return orig(tipo)

    monkeypatch.setattr(b, "_atualizar_snap_btn", espiao)
    b.definir_snap_ativo(None, False)
    b.definir_snap_ativo("paralelo", False)  # desconhecido vira None == estado inicial
    assert chamadas == []

    b.definir_snap_ativo("final", False)
    assert len(chamadas) == 4
    chamadas.clear()

    b.definir_snap_ativo("final", False)
    assert chamadas == []

    b.definir_snap_ativo("final", True)
    assert len(chamadas) == 4
    chamadas.clear()

    b.definir_snap_ativo(None, False)
    assert len(chamadas) == 4
    chamadas.clear()

    b.definir_snap_ativo(None, False)
    assert chamadas == []
    j.close()
