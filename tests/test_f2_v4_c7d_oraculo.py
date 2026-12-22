# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C7d: desenho da hachura por material na vista 2D (leve, completo, selecao, outro nivel)."""
import time

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from openbim_app.planta2d import completo, hachura, leve, vista


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _caixa_malha(x0, y0, x1, y1, z0=0.0, z1=3.0):
    v = np.array([
        [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
        [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
    ], dtype=np.float64)
    t = np.array([
        [0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
        [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
        [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7],
    ], dtype=np.int64)
    return v, t


def _camada_com(itens, mats=None, nivel="N1", refs=(), esc=50.0):
    cam = leve.CamadaLeve(nivel, 1.5, (0.0, 3.0), niveis_referencia=refs, escala_denominador=esc)
    prep = cam.preparar(itens, mats or {})
    cam.aplicar(prep)
    return cam


def _render(w, larg=600, alt=400):
    w.resize(larg, alt)
    img = QImage(larg, alt, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    w.render(img)
    return img


def _contar_cor(img, rect_px, fn):
    x0, y0, x1, y1 = rect_px
    n = 0
    for py in range(max(0, y0), min(img.height(), y1)):
        for px in range(max(0, x0), min(img.width(), x1)):
            if fn(img.pixelColor(px, py)):
                n += 1
    return n


def test_1_tres_materiais_visiveis_no_render_leve(app):
    v1, t1 = _caixa_malha(0.0, 0.0, 2.0, 2.0)
    v2, t2 = _caixa_malha(3.0, 0.0, 5.0, 2.0)
    v3, t3 = _caixa_malha(6.0, 0.0, 8.0, 2.0)
    cam = _camada_com(
        {"G1": leve.Malha(v1, t1, "N1"), "G2": leve.Malha(v2, t2, "N1"), "G3": leve.Malha(v3, t3, "N1")},
        mats={"G1": ("Concreto", None), "G2": ("Tijolo", None), "G3": ("Desconhecido", None)},
        esc=50.0,
    )
    w = vista.VistaPlanta(cam)
    w.resize(600, 400)
    w.definir_vista((4.0, 1.0), 0.02)
    cmds = w.comandos_desenho()
    hachs = {g: [c for c in cmds if c.tipo == "hachura" and c.guid == g] for g in ("G1", "G2", "G3")}
    assert all(len(v) > 0 for v in hachs.values())
    assert all(c.cor == vista.COR_HACHURA and c.largura == vista.LARGURA_HACHURA for v in hachs.values() for c in v)
    # Hachura emitida antes do corte de cada peca (contorno fica por cima).
    for g in ("G1", "G2", "G3"):
        idx_h = max(i for i, c in enumerate(cmds) if c.guid == g and c.tipo == "hachura")
        idx_c = min(i for i, c in enumerate(cmds) if c.guid == g and c.tipo == "corte")
        assert idx_h < idx_c
    # Todos os 3 materiais deixam pixels escuros dentro do interior (incluindo pontos do concreto).
    img = _render(w)
    for g, (cx0, cy0, cx1, cy1) in (("G1", (0.2, 0.2, 1.8, 1.8)), ("G2", (3.2, 0.2, 4.8, 1.8)), ("G3", (6.2, 0.2, 7.8, 1.8))):
        px0, py1 = w.mundo_para_tela(cx0, cy0)
        px1, py0 = w.mundo_para_tela(cx1, cy1)
        escuros = _contar_cor(img, (int(px0), int(py0), int(px1), int(py1)), lambda q: q.red() < 200 and q.green() < 200 and q.blue() < 200)
        assert escuros > 0, f"sem pixels de hachura para {g}"


def test_2_vao_sem_hachura(app):
    v, t = _caixa_malha(0.0, 0.0, 4.0, 0.2)
    # Parede com duas pernas e vao aberto entre x=1.5 e x=2.5 (nada desenhado no meio).
    va, ta = _caixa_malha(0.0, 0.0, 1.5, 0.3)
    vb, tb = _caixa_malha(2.5, 0.0, 4.0, 0.3)
    cam = _camada_com(
        {"P1": leve.Malha(va, ta, "N1"), "P2": leve.Malha(vb, tb, "N1")},
        mats={"P1": ("Alvenaria", None), "P2": ("Alvenaria", None)},
    )
    w = vista.VistaPlanta(cam)
    w.resize(600, 400)
    w.definir_vista((2.0, 0.15), 0.01)
    img = _render(w)
    px0, py1 = w.mundo_para_tela(1.6, 0.05)
    px1, py0 = w.mundo_para_tela(2.4, 0.25)
    assert _contar_cor(img, (int(px0), int(py0), int(px1), int(py1)), lambda q: q.red() < 250) == 0


def test_3_leve_para_completo_continuidade(app):
    v, t = _caixa_malha(0.0, 0.0, 3.0, 2.0)
    mats = {"G1": ("Tijolo", None)}
    cam = _camada_com({"G1": leve.Malha(v, t, "N1")}, mats=mats, esc=50.0)
    w = vista.VistaPlanta(cam)
    w.resize(600, 400)
    w.definir_vista((1.5, 1.0), 0.01)
    h_leve = [c.pontos for c in w.comandos_desenho() if c.tipo == "hachura" and c.camada == "leve"]
    assert h_leve
    anel = np.array([[0.0, 0.0], [3.0, 0.0], [3.0, 2.0], [0.0, 2.0], [0.0, 0.0]])
    w.definir_completo({"G1": completo.Grupo("G1", "IfcWall", (anel,), (), (), (0.0, 0.0, 3.0, 2.0))}, materiais=mats)
    h_comp = [c.pontos for c in w.comandos_desenho() if c.tipo == "hachura" and c.camada == "completo"]
    assert len(h_comp) == len(h_leve)
    for (p0, p1), (q0, q1) in zip(h_leve, h_comp):
        # 1 mm em 0.01 m/px = 0.1 px
        assert abs(p0[0] - q0[0]) <= 0.1 and abs(p0[1] - q0[1]) <= 0.1
        assert abs(p1[0] - q1[0]) <= 0.1 and abs(p1[1] - q1[1]) <= 0.1


def test_4_selecao_azul_contorno_e_hachura(app):
    v, t = _caixa_malha(0.0, 0.0, 2.0, 2.0)
    cam = _camada_com({"G1": leve.Malha(v, t, "N1")}, mats={"G1": ("Tijolo", None)}, esc=50.0)
    w = vista.VistaPlanta(cam)
    w.resize(400, 400)
    w.definir_vista((1.0, 1.0), 0.01)
    w.definir_selecao(("G1",))
    cmds = w.comandos_desenho()
    assert any(c.tipo == "selecao" and c.guid == "G1" and c.cor == vista.COR_REALCE for c in cmds)
    assert any(c.tipo == "hachura" and c.guid == "G1" and c.cor == vista.COR_REALCE for c in cmds)
    img = _render(w, 400, 400)
    px0, py1 = w.mundo_para_tela(0.2, 0.2)
    px1, py0 = w.mundo_para_tela(1.8, 1.8)
    azuis = _contar_cor(img, (int(px0), int(py0), int(px1), int(py1)), lambda q: q.blue() > q.red() + 20)
    assert azuis > 0


def test_5_outro_nivel_opacidade_e_referencia_sem_hachura(app):
    v_corte, t_corte = _caixa_malha(0.0, 0.0, 2.0, 2.0, z0=0.0, z1=3.0)
    v_ref, t_ref = _caixa_malha(3.0, 0.0, 5.0, 2.0, z0=0.0, z1=1.0)  # abaixo do plano z_c=1.5
    cam = _camada_com(
        {"OUT": leve.Malha(v_corte, t_corte, "N0"), "REF": leve.Malha(v_ref, t_ref, "N0")},
        mats={"OUT": ("Tijolo", None), "REF": ("Tijolo", None)},
        nivel="N1",
        refs=("N0",),
        esc=50.0,
    )
    w = vista.VistaPlanta(cam)
    cmds = w.comandos_desenho()
    h_out = [c for c in cmds if c.tipo == "hachura" and c.guid == "OUT"]
    h_ref = [c for c in cmds if c.tipo == "hachura" and c.guid == "REF"]
    assert h_out and all(c.opacidade == vista.OPACIDADE_OUTRO_NIVEL for c in h_out)
    assert h_ref == []


def test_6_desempenho_quadro_casa_representativa(app):
    itens, mats = {}, {}
    for i in range(12):
        v, t = _caixa_malha(i * 1.5, 0.0, i * 1.5 + 1.0, 0.2)
        g = f"P{i}"
        itens[g] = leve.Malha(v, t, "N1")
        mats[g] = ("Tijolo" if i % 2 else "Concreto", None)
    cam = _camada_com(itens, mats=mats, esc=50.0)
    w = vista.VistaPlanta(cam)
    w.resize(800, 600)
    w.definir_vista((9.0, 0.1), 0.03)
    img = QImage(800, 600, QImage.Format.Format_ARGB32)
    w.render(img)  # aquecimento
    t0 = time.perf_counter()
    for _ in range(5):
        w.render(img)
    dt_ms = (time.perf_counter() - t0) * 1000.0 / 5.0
    assert dt_ms <= 16.8 * 1.2 * 5  # margem ampla para offscreen CI sem GPU, mede regressao grave
    assert dt_ms < 200.0


def test_7_compatibilidade_definir_completo_sem_materiais(app):
    v, t = _caixa_malha(0.0, 0.0, 2.0, 2.0)
    cam = _camada_com({"G1": leve.Malha(v, t, "N1")}, mats={"G1": ("Tijolo", None)})
    w = vista.VistaPlanta(cam)
    anel = np.array([[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0], [0.0, 0.0]])
    h_pre = np.array([[0.0, 0.5], [2.0, 0.5]])
    w.definir_completo({"G1": completo.Grupo("G1", "IfcWall", (anel,), (), (h_pre,), (0.0, 0.0, 2.0, 2.0))})
    hs = [c for c in w.comandos_desenho() if c.tipo == "hachura" and c.camada == "completo"]
    assert len(hs) == 1 and hs[0].cor == vista.COR_HACHURA
