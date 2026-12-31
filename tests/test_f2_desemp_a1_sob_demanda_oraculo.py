# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-DESEMP-F4-A1: render 3D sob demanda no obimcore (0 quadros parado, acordar < 150 ms).
Roda em subprocesso (xvfb-run se disponível, senão DISPLAY com xcb + software GL; pula se não houver display)."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

ESTE = Path(__file__).resolve()
RAIZ = ESTE.parent.parent


def _pode_janela():
    if importlib.util.find_spec("obimcore") is None:
        return "obimcore ausente"
    if sys.platform == "win32":
        if not (os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"):
            return "sem tela virtual no Windows"
    elif not shutil.which("xvfb-run") and not os.environ.get("DISPLAY"):
        return "sem xvfb-run nem DISPLAY"
    return None


def _rodar(caso, limite=120, continuo=False):
    env = dict(os.environ)
    if continuo:
        env["OBIM_RENDER_CONTINUO"] = "1"
    else:
        env.pop("OBIM_RENDER_CONTINUO", None)  # garante modo padrão sob demanda
    env["LC_ALL"] = "C"
    win = sys.platform == "win32"
    if win:
        env.update(QT_QPA_PLATFORM="windows", RHI="d3d11")
        pre = []
    elif shutil.which("xvfb-run"):
        env.pop("DISPLAY", None)
        env.pop("WAYLAND_DISPLAY", None)
        env.update(QT_QPA_PLATFORM="xcb", LIBGL_ALWAYS_SOFTWARE="1")
        pre = ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24"]
    else:
        env.update(QT_QPA_PLATFORM="xcb", LIBGL_ALWAYS_SOFTWARE="1")
        pre = []
    p = subprocess.run([*pre, sys.executable, str(ESTE), caso], env=env, capture_output=True, text=True, timeout=limite)
    linhas = [x for x in p.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert p.returncode == 0 and linhas, f"{caso} falhou ({p.returncode}):\n{p.stdout[-1500:]}\n{p.stderr[-1500:]}"
    r = json.loads(linhas[-1][10:])
    assert "erro" not in r, r["erro"]
    return r


def _cubo(c, r, i, cor):
    from viewport_qrhi.carregador import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
    p, nr, idx = [], [], []
    for eixo in range(3):
        for s in (-1, 1):
            n, u, v = np.zeros(3), np.zeros(3), np.zeros(3)
            n[eixo], u[(eixo + 1) % 3], v[(eixo + 2) % 3] = s, 1, 1
            b = len(p)
            p += [np.array(c, float) + r * (n + a * u + k * v) for a, k in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            nr += [n] * 4
            idx += [b, b + 1, b + 2, b, b + 2, b + 3] if s > 0 else [b, b + 2, b + 1, b, b + 3, b + 2]
    p_arr = np.array(p, float)
    v = np.empty(len(p), DTYPE_VERTICE)
    v["pos"], v["normal"], v["cor"] = p_arr, np.array(nr, float), cor
    o = np.empty(1, DTYPE_OBJETO)
    o[0] = (i, f"{i:022d}".encode(), 0, len(idx), 0, len(p), p_arr.min(0), p_arr.max(0))
    return LoteMalha(0, v, np.array(idx, np.uint32), o, np.zeros(3), 1, 1)


def _juntar_lotes(*lotes):
    from viewport_qrhi.carregador import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
    vs, inds, objs = [], [], []
    pv = pi = 0
    for l in lotes:
        vs.append(l.vertices)
        inds.append(l.indices + pv)
        o = l.objetos.copy()
        o["primeiro_vertice"] += pv
        o["primeiro_indice"] += pi
        objs.append(o)
        pv += len(l.vertices)
        pi += len(l.indices)
    return LoteMalha(0, np.concatenate(vs), np.concatenate(inds), np.concatenate(objs), np.zeros(3), len(objs), len(objs))


def _executar_subproc(caso):
    sys.path.insert(0, str(RAIZ / "viewport"))
    import ifcopenshell  # noqa: F401
    import obimcore
    import shiboken6
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

    app = QApplication(sys.argv[:1])
    c = obimcore.Cena(os.environ.get("RHI", "d3d11" if sys.platform == "win32" else "gl") == "gl")
    w = QWidget()
    cont = shiboken6.wrapInstance(c.viewport_ptr(), QWidget)
    cont.setMinimumSize(320, 240)
    QVBoxLayout(w).addWidget(cont)
    w.resize(400, 320)
    c.definir_camera(alvo=(0.0, 0.0, 0.0), distancia=14.0, azimute=-60.0, elevacao=25.0)
    g0, g1 = f"{0:022d}", f"{1:022d}"
    l0 = _cubo((-2, 0, 0), 1.0, 0, (220, 40, 40, 255))
    l1 = _cubo((2, 0, 0), 1.0, 1, (40, 180, 40, 255))
    c.adicionar_lote(_juntar_lotes(l0, l1))
    w.show()
    c.iniciar()

    def bombear_ate(cond, limite_s=5.0):
        fim = time.perf_counter() + limite_s
        while not cond() and time.perf_counter() < fim:
            app.processEvents()
            time.sleep(0.005)
        return cond()

    def medir_acordar(fn):
        n_antes = len(c.relogio())
        t0 = time.perf_counter()
        fn()
        while len(c.relogio()) == n_antes and time.perf_counter() - t0 < 1.0:
            app.processEvents()
            time.sleep(0.002)
        return (time.perf_counter() - t0) * 1000.0, len(c.relogio()) - n_antes

    assert bombear_ate(lambda: c.estatisticas()["triangulos_na_placa"] == 24 and len(c.relogio()) >= 1)
    # estabiliza eventuais exposicoes iniciais do WM
    bombear_ate(lambda: False, 0.25)

    res = {}
    if caso == "parado_e_acordar":
        n0 = len(c.relogio())
        bombear_ate(lambda: False, 1.5)
        n1 = len(c.relogio())
        res["cresceu_parado"] = n1 - n0

        res["camera_def_ms"], _ = medir_acordar(lambda: c.definir_camera(azimute=-40.0))
        res["orbitar_ms"], _ = medir_acordar(lambda: c.orbitar(5.0, 2.0))
        res["mover_ms"], _ = medir_acordar(lambda: c.mover(4.0, 0.0))
        res["aproximar_ms"], _ = medir_acordar(lambda: c.aproximar(1.2))
        res["enquadrar_ms"], _ = medir_acordar(lambda: c.enquadrar())
        res["selecao_ms"], _ = medir_acordar(lambda: c.definir_selecao([g0]))
        res["estilo_ms"], _ = medir_acordar(lambda: c.definir_estilo_destaque([1.0, 0.8, 0.0], [1.0, 0.2, 0.0], 3))
        res["ocultos_ms"], _ = medir_acordar(lambda: c.definir_ocultos([g1]))
        res["transp_ms"], _ = medir_acordar(lambda: c.definir_transparencias({g0: 0.5}))
        res["ocultos_limpa_ms"], _ = medir_acordar(lambda: c.definir_ocultos([]))
        res["transp_limpa_ms"], _ = medir_acordar(lambda: c.definir_transparencias({}))
        res["selecao_limpa_ms"], _ = medir_acordar(lambda: c.definir_selecao([]))
        res["linhas_ms"], _ = medir_acordar(lambda: c.definir_linhas(
            np.array([[[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]]], np.float32),
            np.array([[1.0, 1.0, 0.0]], np.float32),
        ))
        res["add_lote_ms"], _ = medir_acordar(lambda: c.adicionar_lote(_cubo((0, 3, 0), 0.5, 2, (40, 40, 220, 255))))
        res["atualizar_ms"], _ = medir_acordar(lambda: c.atualizar(_cubo((0, 3, 0), 0.6, 2, (200, 200, 40, 255)), [f"{2:022d}"]))
        res["resize_ms"], _ = medir_acordar(lambda: w.resize(460, 360))
        t_cap = time.perf_counter()
        larg, alt, raw = c.capturar()
        res["capturar_ms"] = (time.perf_counter() - t_cap) * 1000.0
        res["capturar_ok"] = larg > 0 and alt > 0 and len(raw) == larg * alt * 4

        # expose (hide + show)
        w.hide()
        bombear_ate(lambda: False, 0.15)
        n_hid0 = len(c.relogio())
        bombear_ate(lambda: False, 0.4)
        res["cresceu_escondida"] = len(c.relogio()) - n_hid0
        res["expose_ms"], _ = medir_acordar(w.show)

        # soltar_superficie (destruicao da QWindow nativa interna)
        from PySide6.QtGui import QGuiApplication, QSurface
        js = [x for x in QGuiApplication.allWindows() if x.parent() is not None and x.surfaceType() != QSurface.SurfaceType.RasterSurface]
        assert len(js) == 1
        ss0 = c.estatisticas()["superficies_soltas"]
        js[0].destroy()
        assert bombear_ate(lambda: c.estatisticas()["superficies_soltas"] > ss0, 2.0)
        res["solta_viva"] = c.viva()
        n_sol0 = len(c.relogio())
        bombear_ate(lambda: False, 0.3)
        res["cresceu_solta"] = len(c.relogio()) - n_sol0
        w.hide()
        n_rec0 = len(c.relogio())
        t_rec = time.perf_counter()
        w.show()
        cont.setVisible(True)
        res["recriou_ok"] = bombear_ate(lambda: len(c.relogio()) > n_rec0, 2.0)
        res["recriou_ms"] = (time.perf_counter() - t_rec) * 1000.0

        # perder_contexto
        ctx0 = c.estatisticas()["contextos"]
        t_ctx = time.perf_counter()
        c.perder_contexto()
        ok_ctx = bombear_ate(lambda: c.estatisticas()["contextos"] > ctx0 and c.estatisticas()["triangulos_na_placa"] == 36, 5.0)
        res["perder_ctx_ms"] = (time.perf_counter() - t_ctx) * 1000.0
        res["perder_ctx_ok"] = ok_ctx

        # limpar
        res["limpar_ms"], _ = medir_acordar(c.limpar)
        res["tri_apos_limpar"] = c.estatisticas()["triangulos"]

        # parar sem atraso (estando parado em espera)
        bombear_ate(lambda: False, 0.1)
        t_parar = time.perf_counter()
        c.parar()
        res["parar_ms"] = (time.perf_counter() - t_parar) * 1000.0

    elif caso == "corte_tampa_e_animacao":
        # corte + tampa (debounce 200 ms)
        res["tampa_on_ms"], _ = medir_acordar(lambda: c.definir_tampa_corte(True))
        t_corte0 = time.perf_counter()
        res["corte_ms"], _ = medir_acordar(lambda: c.definir_corte([(1.0, 0.0, 0.0, 2.0)]))
        # durante debounce (< 180 ms) nao deve disparar tampa ainda nem rodar a 60 Hz
        n_deb0 = len(c.relogio())
        ok_tampa = bombear_ate(lambda: (st := c.estatisticas())["tampa_versao"] == st["versao_corte"] and st["triangulos_tampa"] > 0, 2.0)
        res["tampa_pronta_ms"] = (time.perf_counter() - t_corte0) * 1000.0
        st = c.estatisticas()
        res["tampa_ok"] = ok_tampa
        res["tampa_tri"] = st["triangulos_tampa"]
        res["quadros_ate_tampa"] = len(c.relogio()) - n_deb0
        # apos estabilizar tampa, parado fica em 0 quadros
        bombear_ate(lambda: False, 0.1)
        n_est0 = len(c.relogio())
        bombear_ate(lambda: False, 0.6)
        res["cresceu_apos_tampa"] = len(c.relogio()) - n_est0

        # desligar tampa + toggle True -> False -> True
        res["tampa_off_ms"], _ = medir_acordar(lambda: c.definir_tampa_corte(False))
        res["tampa_off_tri"] = c.estatisticas()["triangulos_tampa"]
        c.definir_tampa_corte(True)
        c.definir_tampa_corte(False)
        c.definir_tampa_corte(True)
        res["tampa_toggle_ok"] = bombear_ate(
            lambda: (s2 := c.estatisticas())["tampa_versao"] == s2["versao_corte"] and s2["triangulos_tampa"] > 0,
            2.0,
        )

        # troca dinamica definir_sob_demanda(False / True)
        n_dyn0 = len(c.relogio())
        c.definir_sob_demanda(False)
        bombear_ate(lambda: False, 0.4)
        res["dyn_continuo_quadros"] = len(c.relogio()) - n_dyn0
        c.definir_sob_demanda(True)
        bombear_ate(lambda: False, 0.1)
        n_dyn1 = len(c.relogio())
        bombear_ate(lambda: False, 0.6)
        res["dyn_sob_demanda_cresceu"] = len(c.relogio()) - n_dyn1

        # animar_orbita + parar_animacao
        n_an0 = len(c.relogio())
        c.animar_orbita(120.0)
        bombear_ate(lambda: False, 0.4)
        res["quadros_animacao"] = len(c.relogio()) - n_an0
        c.parar_animacao()
        bombear_ate(lambda: False, 0.1)
        n_ap0 = len(c.relogio())
        bombear_ate(lambda: False, 0.6)
        res["cresceu_apos_parar_anim"] = len(c.relogio()) - n_ap0
        c.parar()

    elif caso == "continuo":
        n0 = len(c.relogio())
        bombear_ate(lambda: False, 0.6)
        res["quadros_continuo"] = len(c.relogio()) - n0
        c.parar()

    print("RESULTADO " + json.dumps(res), flush=True)


@pytest.fixture(scope="module", autouse=True)
def _precisa_tela():
    mot = _pode_janela()
    if mot:
        pytest.skip(f"aguarda janela virtual ({mot})")


def test_a1_parado_zero_quadros_e_acordar_rapido():
    r = _rodar("parado_e_acordar")
    assert r["cresceu_parado"] == 0, f"desenhou parado: {r['cresceu_parado']}"
    assert r["cresceu_escondida"] == 0, f"desenhou escondida: {r['cresceu_escondida']}"
    assert r["cresceu_solta"] == 0, f"desenhou solta: {r['cresceu_solta']}"
    assert r["solta_viva"] and r["recriou_ok"]
    chaves = (
        "camera_def_ms", "orbitar_ms", "mover_ms", "aproximar_ms", "enquadrar_ms",
        "selecao_ms", "estilo_ms", "ocultos_ms", "transp_ms", "ocultos_limpa_ms",
        "transp_limpa_ms", "selecao_limpa_ms", "linhas_ms", "add_lote_ms",
        "atualizar_ms", "resize_ms", "capturar_ms", "expose_ms", "recriou_ms", "perder_ctx_ms",
        "limpar_ms", "parar_ms",
    )
    for k in chaves:
        assert r[k] < 150.0, f"{k} demorou {r[k]:.1f} ms (>= 150 ms)"
    assert r["capturar_ok"] and r["perder_ctx_ok"] and r["tri_apos_limpar"] == 0


def test_a1_corte_tampa_debounce_e_animacao():
    r = _rodar("corte_tampa_e_animacao")
    assert r["tampa_on_ms"] < 150.0 and r["corte_ms"] < 150.0 and r["tampa_off_ms"] < 150.0
    assert r["tampa_ok"] and r["tampa_tri"] > 0 and r["tampa_off_tri"] == 0 and r["tampa_toggle_ok"]
    assert 180.0 <= r["tampa_pronta_ms"] < 1000.0, f"tampa_pronta_ms fora da faixa: {r['tampa_pronta_ms']}"
    assert r["quadros_ate_tampa"] <= 4, f"busy-wait no debounce: {r['quadros_ate_tampa']} quadros"
    assert r["cresceu_apos_tampa"] == 0, f"desenhou apos tampa pronta: {r['cresceu_apos_tampa']}"
    assert r["dyn_continuo_quadros"] >= 10 and r["dyn_sob_demanda_cresceu"] == 0
    assert r["quadros_animacao"] >= 10, f"animacao lenta/parada: {r['quadros_animacao']} quadros"
    assert r["cresceu_apos_parar_anim"] == 0, f"animacao nao parou: {r['cresceu_apos_parar_anim']}"


def test_a1_obim_render_continuo_env():
    r = _rodar("continuo", continuo=True)
    assert r["quadros_continuo"] >= 20, f"OBIM_RENDER_CONTINUO=1 gerou so {r['quadros_continuo']} quadros"


if __name__ == "__main__":
    try:
        _executar_subproc(sys.argv[1])
    except Exception as exc:
        import traceback
        print("RESULTADO " + json.dumps({"erro": traceback.format_exc()}), flush=True)
        sys.exit(0 if isinstance(exc, AssertionError) else 1)
