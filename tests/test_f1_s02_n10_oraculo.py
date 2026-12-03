# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N10: o clique seleciona a peca VISIVEL sob o pixel (mobiliario pequeno) no motor de reserva qrhi.
Nao editar na implementacao (so a guarda). Contrato minimo (decisao N10a "A restrita", reports/F1-S02/N10a_decisao.md):
- `CuboViewport.pick_objeto(x, y)`: x, y em pixels LOGICOS; devolve `(id_step: int, guid: str)` ou None. Com placa
  (`rhi()` nao None, ja houve quadro): a peca desenhada no pixel fisico do clique; se ele e fundo, a peca desenhada mais
  perto numa janela 5x5 (ate 2 px); senao None. Sem placa (`rhi()` None, offscreen): pick por caixa de hoje.
- `PainelViewport3D.selecionar_em` e `guid_selecionado()` nao mudam (N9a `guids_selecionados`: so se existir).
- Vidro (alfa < 255) e opaco para o pick (PO, 02/12). Peca em varios lotes (mesmo id_step/guid) e uma so; o vao entre
  os pedacos nao e dela. id_step com 32 bits. `deslocamento` nao muda nada. Raio por ~41 700 caixas: mediana < 50 ms.
Verdade = imagem desenhada (cor propria por peca; malha.frag desenha opaco, vidro inclusive): pixel interior (erodido
1 px) seleciona a peca; fundo a 4 px ou mais de toda peca seleciona None; perto de borda, sem regra.
Guardas: pixel exige tela (`pular_sem_tela`; CI so no passo Xvfb; local kwin_wayland --virtual). obimcore: pula sem o
modulo (falha com OBIM_S04_OBRIGATORIO=1); com ele, subprocesso xvfb como test_s04_selecao_c. Sem placa sempre rodam.
Mutantes: M1 so caixa -> test_pick_por_pixel[*]; M2 id = linha do lote, M3 id em 24 bits -> [div]; M4 ID descarta alfa
-> [vidro]; M5 sem tolerancia, M6 tolerancia >= 4 px ou vizinho vence o centro -> test_ripa_fina, [ripa_mesa], [vao];
M7 soma deslocamento -> [sala_georref]; M8 logico como fisico -> test_hidpi; M9 ID sem poda -> test_pior_caso_tempo;
M10 offscreen sem caixa -> test_sem_tela_*; M11 painel -> test_contrato_painel_e_fundo.
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso do obimcore: o modulo entra antes do Qt (ordem de test_s04_selecao_c)
    import ifcopenshell, obimcore  # noqa: E401,F401

import importlib.util, os, statistics, subprocess, sys, time  # noqa: E401
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import shiboken6
from obrigatorio import pular, pular_sem_tela
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from openbim_app.camera_3d import EstadoCamera
from openbim_app.localidade import criar_aplicacao
from openbim_app.viewport import painel_3d as mod_painel
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi.camera import Camera
from openbim_app.viewport.viewport_qrhi.cubo_rhi import CuboViewport
from openbim_app.viewport.viewport_qrhi.selecao import CaixasObjetos, Malha, pick_caixas, pick_raio, raio_da_tela

ESTE = Path(__file__).resolve()
LARG, ALT = 400, 300
FUNDO = np.array((30, 30, 40))  # cor de limpeza de cubo_rhi._render_lotes
VERM, VERDE, AZUL, AMAR = (220, 50, 50, 255), (50, 200, 70, 255), (60, 100, 235, 255), (225, 205, 40, 255)
MAG, CIANO, LAR, ROXO, CINZA = (205, 60, 215, 255), (40, 205, 215, 255), (235, 130, 20, 255), (130, 70, 220, 255), (170, 170, 170, 255)
VIDRO = (40, 205, 215, 60)
GEO = (500000.0, 7500000.0, 800.0)

def G(nome: str) -> str: return f"{nome:-<22}"[:22]  # noqa: E704

# ---------- geometria: paralelepipedos (origem o, arestas E em linhas) ----------
_FACES = (((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (0, 1, 0), (1, 0, 0)), ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
          ((-1, 0, 0), (0, 0, 1), (0, 1, 0)), ((0, 1, 0), (0, 0, 1), (1, 0, 0)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)))
_U = np.array([0.5 + 0.5 * (np.array(n) + su * np.array(u) + sw * np.array(w)) for n, u, w in _FACES
               for su, sw in ((-1, -1), (1, -1), (1, 1), (-1, 1))], float)  # (24, 3) em [0, 1]
_N = np.repeat(np.array([f[0] for f in _FACES], float), 4, axis=0)
_I = np.array([b + k for b in range(0, 24, 4) for k in (0, 1, 2, 0, 2, 3)])
def cx(mn, mx):
    mn = np.array(mn, float)
    return mn, np.diag(np.array(mx, float) - mn)
def barra(p0, p1, s, eixo=(0, 0, 1)):
    """Barra de secao s x s ao longo de p0 -> p1 (viga ou ripa em diagonal)."""
    p0, u = np.array(p0, float), np.array(p1, float) - np.array(p0, float)
    a = np.cross(u, eixo)
    a = a / np.linalg.norm(a) * s
    b = np.cross(a, u)
    b = b / np.linalg.norm(b) * s
    return p0 - a / 2 - b / 2, np.array([u, a, b])
def pernas(x0, y0, x1, y1, h, e):
    return [cx((x, y, 0), (x + e, y + e, h)) for x in (x0, x1 - e) for y in (y0, y1 - e)]
def _lote(pecas, indice=0, desl=(0.0, 0.0, 0.0)) -> LoteMalha:
    """pecas: [(id_step, guid, rgba, [paralelepipedos])], uma linha de objeto por peca, na ordem dada."""
    o, E, cor, quem = [], [], [], []
    for j, (_, _, c, cs) in enumerate(pecas):
        for a, b in cs:
            o.append(a), E.append(b), cor.append(c), quem.append(j)
    o, E, quem, n = np.array(o), np.array(E), np.array(quem), len(o)
    pos = o[:, None, :] + _U @ E
    nor = _N @ E
    v = np.zeros(24 * n, DTYPE_VERTICE)
    v["pos"], v["cor"] = pos.reshape(-1, 3), np.repeat(np.array(cor, np.uint8), 24, axis=0)
    v["normal"] = (nor / np.linalg.norm(nor, axis=2, keepdims=True)).reshape(-1, 3)
    ini = np.flatnonzero(np.r_[True, quem[1:] != quem[:-1]])
    cont = np.diff(np.r_[ini, n])
    ob = np.zeros(len(pecas), DTYPE_OBJETO)
    ob["id_step"], ob["guid"] = [p[0] for p in pecas], [p[1].encode("ascii") for p in pecas]
    ob["primeiro_indice"], ob["n_indices"], ob["primeiro_vertice"], ob["n_vertices"] = 36 * ini, 36 * cont, 24 * ini, 24 * cont
    ob["caixa_min"], ob["caixa_max"] = np.minimum.reduceat(pos.min(1), ini), np.maximum.reduceat(pos.max(1), ini)
    idx = (_I[None, :] + 24 * np.arange(n)[:, None]).ravel().astype(np.uint32)
    return LoteMalha(indice, v, idx, ob, np.array(desl, float), len(pecas), len(pecas))

# ---------- cenas: (lotes, cameras (alvo, distancia, azimute, elevacao), peca foco) ----------
def _sala(desl=(0.0, 0.0, 0.0)):  # banco no meio de sala com muretas (uma em L) e viga diagonal por cima
    return [_lote([(10, G("PISO"), CINZA, [cx((-0.2, -0.2, -0.15), (4.6, 4.6, 0))]),
                   (11, G("MURETA_L"), CIANO, [cx((-0.2, -0.2, 0), (0, 4.6, 0.9)), cx((0, -0.2, 0), (4.6, 0, 0.9))]),
                   (12, G("MURETA_E"), AZUL, [cx((4.4, 0, 0), (4.6, 4.4, 0.9))]),
                   (13, G("MURETA_N"), VERDE, [cx((0, 4.4, 0), (4.4, 4.6, 0.9))]),
                   (14, G("VIGA_DIAG"), LAR, [barra((-0.17, 3.37, 2.29), (3.37, -0.17, 2.29), 0.18)]),
                   (15, G("BANCO"), VERM, [cx((1.8, 1.8, 0), (2.2, 2.2, 0.45))])], 0, desl)]

FORA = [((2.0, 2.0, 0.3), 9.0, float(az), 60.0) for az in range(0, 360, 15)]  # 24 angulos
DENTRO = [((2.0, 2.0, 0.25), 1.4, float(az), 35.0) for az in range(0, 360, 60)]
def _l():  # parede em L alta: a caixa cruza o raio ate o banco sem conte-lo (o banco sai da caixa)
    return [_lote([(20, G("PAREDE_L"), CIANO, [cx((0, 0, 0), (2.2, 0.15, 2.6)), cx((0, 0, 0), (0.15, 3, 2.6))]),
                   (21, G("BANCO"), VERM, [cx((2.0, 1.0, 0), (2.4, 1.4, 0.45))]),
                   (22, G("PISO"), CINZA, [cx((-1, -1, -0.15), (4, 4, 0))])])]
def _ocl():  # objeto dentro de armario (frente tapa) e banco visto pelo vao de um portal
    arm = [cx((0, 0, 0), (1, 0.03, 1)), cx((0, 0.6, 0), (1, 0.63, 1)), cx((0, 0, 0), (0.03, 0.63, 1)),
           cx((0.97, 0, 0), (1, 0.63, 1)), cx((0, 0, 0), (1, 0.63, 0.03))]
    portal = [cx((2, 0, 0), (2.15, 0.15, 2.1)), cx((2.95, 0, 0), (3.1, 0.15, 2.1)), cx((2, 0, 2.1), (3.1, 0.15, 2.35))]
    return [_lote([(30, G("ARMARIO"), AZUL, arm), (31, G("OBJETO"), AMAR, [cx((0.35, 0.2, 0.03), (0.65, 0.45, 0.35))]),
                   (32, G("PORTAL"), MAG, portal), (33, G("BANCO"), VERM, [cx((2.35, 1.0, 0), (2.75, 1.4, 0.45))]),
                   (34, G("PAREDE"), CINZA, [cx((-1, 3, 0), (5, 3.2, 3))])])]
def _cadeira(x0):
    return [cx((x0, 0, 0.42), (x0 + 0.45, 0.45, 0.47)), cx((x0, 0.41, 0.47), (x0 + 0.45, 0.45, 0.9)),
            *pernas(x0, 0, x0 + 0.45, 0.45, 0.42, 0.04)]
def _vao():  # duas cadeiras com vao de 0,10 m na frente de parede; mesa com fundo vazio entre as pernas
    return [_lote([(40, G("CADEIRA1"), VERDE, _cadeira(0.0)), (41, G("CADEIRA2"), LAR, _cadeira(0.55)),
                   (42, G("MESA"), ROXO, [cx((1.5, 0, 0.72), (2.7, 0.8, 0.76)), *pernas(1.5, 0, 2.7, 0.8, 0.72, 0.05)]),
                   (43, G("PAREDE"), CINZA, [cx((-0.5, 1.5, 0), (1.3, 1.6, 1.5))])])]
def _ripa_mesa():  # ripa de 0,05 m (>= 3 px) na frente da mesa: so vence onde esta
    return [_lote([(50, G("MESA"), ROXO, [cx((0, 0, 0.72), (1.2, 0.8, 0.76)), *pernas(0, 0, 1.2, 0.8, 0.72, 0.05)]),
                   (51, G("RIPA"), CIANO, [barra((-0.3, -0.5, 0.0), (1.5, -0.5, 1.3), 0.05, (0, 1, 0))])])]
def _div():  # P dividida em 2 lotes (linha 1 do lote 0, linha 0 do lote 1); C atras do vao; Q e R diferem acima do bit 24
    return [_lote([(5, G("Q"), VERM, [cx((-3, 0, 0), (-2.5, 0.5, 0.5))]), (7, G("P"), VERDE, [cx((0, 0, 0), (1, 0.4, 0.8))])], 0),
            _lote([(7, G("P"), VERDE, [cx((2, 0, 0), (3, 0.4, 0.8))]), (5 + 2 ** 24, G("R"), AZUL, [cx((5, 0, 0), (5.5, 0.5, 0.5))]),
                   (9, G("C"), AMAR, [cx((1.2, 2, -0.5), (1.8, 2.3, 1.5))])], 1)]
def _vidro():  # vidro de canto (L) na frente do banco: a caixa do vidro contem o banco
    return [_lote([(60, G("VIDRO"), VIDRO, [cx((0, 0, 0), (2, 0.02, 1.8)), cx((0, 0, 0), (0.02, 2, 1.8))]),
                   (61, G("BANCO"), VERM, [cx((0.6, 0.6, 0), (1.0, 1.0, 0.45))])])]
def _ripa():  # ripa de 0,02 m em diagonal contra o ceu, a 25 m (< 1 px de largura)
    return [_lote([(70, G("RIPA"), AMAR, [barra((-1, 0, -1), (1, 0, 1), 0.02, (0, 1, 0))])])]
def _fileira():  # 41 700 pecas cujas caixas cobrem o eixo da camera (triangulos fora do quadro) e parede no fim
    pecas = [(1000 + i, f"{i:022d}", CINZA, [cx((x - 5e-4, s - 0.1, -1), (x + 5e-4, s + 0.1, 1)) for s in (-50.0, 50.0)])
             for i, x in enumerate(1.0 + 0.002 * np.arange(41_700))]
    return [_lote(pecas + [(99, G("FIM"), AZUL, [cx((90, -60, -40), (90.2, 60, 40))])])]

CENAS = {
    "sala_fora": (_sala, FORA, G("BANCO")), "sala_dentro": (_sala, DENTRO, G("BANCO")),
    "sala_georref": (lambda: _sala(GEO), FORA[::3], G("BANCO")),
    "L": (_l, [((2.2, 1.2, 0.2), 8.0, float(az), 50.0) for az in (100, 120, 140, 160, 180)], G("BANCO")),
    "ocl": (_ocl, [((1.5, 0.5, 0.6), 7.0, az, el) for az, el in ((-90.0, 10.0), (-70.0, 15.0), (-110.0, 15.0), (-90.0, 70.0))],
            G("ARMARIO")),
    "vao": (_vao, [((1.3, 0.4, 0.45), 3.2, az, el) for az, el in ((-90.0, 8.0), (-80.0, 12.0), (-100.0, 12.0))], G("CADEIRA1")),
    "ripa_mesa": (_ripa_mesa, [((0.6, 0.0, 0.6), 3.0, -90.0, 10.0), ((0.6, 0.0, 0.6), 3.0, -75.0, 10.0)], G("MESA")),
    "div": (_div, [((1.25, 1.0, 0.4), 9.0, -90.0, 10.0), ((1.25, 1.0, 0.4), 9.0, -70.0, 10.0)], G("C")),
    "vidro": (_vidro, [((0.8, 0.8, 0.4), 6.0, az, 20.0) for az in (-135.0, -120.0, -150.0)], G("VIDRO")),
}
def _tabela(lotes):
    cores, ids = {}, {}
    for lt in lotes:
        for o in lt.objetos:
            g = o["guid"].decode("ascii")
            cores[g], ids[g] = lt.vertices["cor"][o["primeiro_vertice"], :3].astype(float), int(o["id_step"])
    return cores, ids
def _cos(px, cor):
    cor = np.asarray(cor, float)
    return (np.asarray(px, float) @ cor) / (np.linalg.norm(px, axis=-1) * np.linalg.norm(cor) + 1e-9)
def _classes(img, cores, fundo_cor=FUNDO):
    """(fundo, {guid: pixels da peca}): matiz mais proxima com cos >= 0.99; borda misturada fica sem dono."""
    fundo = np.abs(img.astype(int) - np.asarray(fundo_cor, int)).max(axis=2) <= 2
    cs = np.stack([_cos(img, c) for c in cores.values()])
    k, ok = cs.argmax(0), cs.max(0) >= 0.99
    return fundo, {g: ~fundo & ok & (k == i) for i, g in enumerate(cores)}
def _dilatar(m, r):  # quadrado 3x3 repetido r vezes (Chebyshev)
    for _ in range(r):
        p, (h, w) = np.pad(m, 1), m.shape
        m = np.any([p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)], axis=0)
    return m
def _erodir(m, r): return ~_dilatar(~m, r)  # noqa: E704
def _amostra(m, n, rng):
    ys, xs = np.nonzero(m)
    return [(int(xs[j]), int(ys[j])) for j in (rng.choice(len(ys), min(n, len(ys)), replace=False) if len(ys) else [])]
def _alvos(img, cores, foco, fundo_cor=FUNDO, k=0):
    fundo, ms = _classes(img, cores, fundo_cor)
    alvos = {g: _erodir(m, 1) for g, m in ms.items()} | {None: _erodir(fundo, 3)}
    assert alvos[foco].sum() >= 20, f"regua: camera {k}: {foco.strip('-')} quase invisivel ({int(alvos[foco].sum())} px)"
    return alvos
def _conferir(selecionar, alvos, ids, dpr, k, n=6, nfoco=16, foco=None):
    """selecionar(x, y logicos) -> (id_step, guid) | None. Devolve a lista de cliques errados."""
    ruins, rng = [], np.random.default_rng(k)
    for g, m in alvos.items():
        for x, y in _amostra(m, nfoco if g == foco else n, rng):
            r = selecionar((x + 0.5) / dpr, (y + 0.5) / dpr)
            if (None if r is None else (int(r[0]), r[1])) != (None if g is None else (ids[g], g)):
                ruins.append(f"cam {k} px ({x},{y}): esperado {g and g.strip('-')}, veio {r}")
    return ruins

# ---------- sempre rodam (sem placa) ----------
@pytest.mark.parametrize("nome", ["sala_fora", "L", "ocl", "vao", "ripa_mesa", "div", "vidro"])
def test_cena_reproduz_o_defeito_do_pick_por_caixa(nome):
    """Regua: cada cena tem pixels onde o raio exato (triangulos) e a caixa discordam; senao a cena nao prova nada."""
    lotes, cams, _ = CENAS[nome][0](), CENAS[nome][1], None
    m = Malha([(o["guid"].decode(), lt.vertices["pos"], lt.indices[o["primeiro_indice"]:o["primeiro_indice"] + o["n_indices"]])
               for lt in lotes for o in lt.objetos])
    caixas = CaixasObjetos(replace(lt, deslocamento=np.zeros(3)) for lt in lotes)
    al, dist, az, el = cams[0]
    cam, difere = Camera(alvo=al, distancia=dist, azimute=az, elevacao=el), 0
    for y in range(5, ALT, 10):
        for x in range(5, LARG, 10):
            ref = pick_raio(m, *raio_da_tela(cam, x + 0.5, y + 0.5, LARG, ALT))[0]
            cx_ = pick_caixas(caixas, cam, x + 0.5, y + 0.5, LARG, ALT)
            difere += ref != (None if cx_ is None else cx_[1])
    assert difere >= 5, f"cena {nome}: so {difere} pixels onde a caixa erra; nao reproduz o defeito"

@pytest.fixture(scope="module")
def qapp(): return QApplication.instance() or criar_aplicacao([])  # noqa: E704

@pytest.fixture(autouse=True)
def _isolamento(request, tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n10"))
    yield
    if (app := QApplication.instance()) is not None:
        app.sendPostedEvents(None, QEvent.DeferredDelete), app.processEvents()

def test_sem_tela_mantem_pick_por_caixa(qapp):
    """Widget nunca mostrado (rhi() None, como offscreen): pick_objeto = pick por caixa de hoje, ponto a ponto."""
    w = CuboViewport(girar=False)
    try:
        w.resize(LARG, ALT)
        lotes = _sala(GEO)
        for lt in lotes:
            w.adicionar_lote(lt)
        assert w.rhi() is None
        caixas = CaixasObjetos(replace(lt, deslocamento=np.zeros(3)) for lt in lotes)
        for al, dist, az, el in FORA[:4]:
            c = w.camera
            c.alvo, c.distancia, c.azimute, c.elevacao = np.array(al, float), dist, az, el
            for x, y in ((200.5, 150.5), (100.5, 80.5), (300.5, 220.5), (5.5, 5.5)):
                esperado = pick_caixas(caixas, c, x, y, w.width(), w.height())
                assert w.pick_objeto(x, y) == esperado, f"sem placa o pick mudou em ({x},{y})"
    finally:
        w.close(), shiboken6.delete(w)

def test_contrato_painel_e_fundo(qapp, monkeypatch):
    """selecionar_em devolve guid ou None; fundo limpa; guid_selecionado acompanha (com ou sem placa)."""
    monkeypatch.setattr(mod_painel, "_nome_plataforma", lambda: "offscreen")  # forca o motor qrhi
    p = mod_painel.PainelViewport3D()
    try:
        p.mostrar_dialogos = False
        p.resize(LARG, ALT), p.show(), p.layout().activate(), qapp.processEvents()
        assert p.motor_ativo() == "qrhi"
        for lt in _div():
            p.adicionar_lote(lt)
        s = p._superficies[0]
        p.aplicar_camera(EstadoCamera(alvo=(-2.75, 0.25, 0.25), distancia=6.0, azimute=-90.0, elevacao=20.0,
                                      proporcao=s.width() / max(s.height(), 1)))
        t = QElapsedTimer()
        t.start()
        while t.elapsed() < 300:
            qapp.processEvents()
        assert p.selecionar_em(s.width() / 2, s.height() / 2) == G("Q") and p.guid_selecionado() == G("Q")
        if hasattr(p, "guids_selecionados"):  # N9a
            assert tuple(p.guids_selecionados()) == (G("Q"),)
        assert p.selecionar_em(2.0, 2.0) is None and p.guid_selecionado() is None, "clique no fundo nao limpou"
        assert p.selecionar_em(-1.0, 5.0) is None and p.selecionar_em(float("nan"), 5.0) is None
    finally:
        p.fechar(), p.window().close()
        if shiboken6.isValid(p.window()):
            shiboken6.delete(p.window())

# ---------- pixel (exigem tela) ----------
class _Tela:
    def __init__(self, w):
        self.w, self.quadros = w, []
        w.frameSubmitted.connect(lambda: self.quadros.append(1))

    def desenhar(self, n=1):
        for _ in range(n):
            antes, t = len(self.quadros), QElapsedTimer()
            self.w.update(), t.start()
            while len(self.quadros) == antes and t.elapsed() < 5000:
                QCoreApplication.processEvents()

    def cena(self, lotes):
        self.w.limpar()
        for lt in lotes:
            self.w.adicionar_lote(lt)
        self.desenhar(len(lotes) + 2)
        assert self.w.estatisticas()["pendentes"] == 0

    def imagem(self, cam):
        c = self.w.camera
        c.alvo, c.distancia, c.azimute, c.elevacao = np.array(cam[0], float), cam[1], cam[2], cam[3]
        self.desenhar(2)
        img = self.w.grab_image().convertToFormat(QImage.Format.Format_RGB888)
        h, w, bpl = img.height(), img.width(), img.bytesPerLine()
        return np.frombuffer(img.constBits(), np.uint8, count=h * bpl).reshape(h, bpl)[:, :w * 3].reshape(h, w, 3).copy()

@pytest.fixture
def tela(qapp):
    w = CuboViewport(girar=False)
    w.resize(LARG, ALT)
    t = _Tela(w)
    w.show()
    t.desenhar(1)
    if w.rhi() is None or not t.quadros:
        w.close(), shiboken6.delete(w)
        pular_sem_tela("sem QRhi (offscreen?): N10 pixel precisa de tela virtual (xvfb-run ou kwin_wayland --virtual)")
    if f := os.environ.get("QT_SCALE_FACTOR"):
        assert abs(w.devicePixelRatioF() - float(f)) < 0.01, "QT_SCALE_FACTOR nao chegou ao widget"
    yield t
    w.close(), shiboken6.delete(w)

@pytest.mark.parametrize("nome", list(CENAS))
def test_pick_por_pixel(tela, nome):
    """Casos 1-4, 6-9: pixel interior de cada peca seleciona a peca; fundo longe seleciona None."""
    fazer, cams, foco = CENAS[nome]
    lotes = fazer()
    tela.cena(lotes)
    cores, ids = _tabela(lotes)
    ruins, dpr = [], tela.w.devicePixelRatioF()
    for k, cam in enumerate(cams):
        alvos = _alvos(tela.imagem(cam), cores, foco, k=k)
        ruins += _conferir(tela.w.pick_objeto, alvos, ids, dpr, k, foco=foco)
    assert not ruins, f"{nome}: {len(ruins)} cliques errados:\n" + "\n".join(ruins[:12])

def test_ripa_fina_tolerancia_2px(tela):
    """Caso 5: ripa com menos de 1 px. Ate 2 px dos pixels desenhados dela -> ripa; a 4 px ou mais -> None."""
    lotes = _ripa()
    tela.cena(lotes)
    img, dpr, g = tela.imagem(((0.0, 0.0, 0.0), 25.0, -90.0, 0.0)), tela.w.devicePixelRatioF(), G("RIPA")
    fundo = np.abs(img.astype(int) - FUNDO).max(axis=2) <= 2
    ripa = ~fundo
    assert ripa.sum() >= 5, f"regua: ripa quase invisivel ({int(ripa.sum())} px)"
    ys, xs = np.nonzero(ripa)
    caixa = np.zeros_like(ripa)
    caixa[ys.min():ys.max() + 1, xs.min():xs.max() + 1] = True  # onde a caixa da ripa rouba o clique hoje
    perto, longe = _dilatar(ripa, 2) & ~ripa, caixa & ~_dilatar(ripa, 3)
    assert longe.sum() >= 30, "regua: sem fundo longe da ripa dentro da caixa dela"
    rng, ruins = np.random.default_rng(0), []
    for m, esperado, n in ((ripa, g, 20), (perto, g, 30), (longe, None, 30)):
        for x, y in _amostra(m, n, rng):
            r = tela.w.pick_objeto((x + 0.5) / dpr, (y + 0.5) / dpr)
            if (None if r is None else r[1]) != esperado:
                ruins.append(f"px ({x},{y}): esperado {esperado and 'RIPA'}, veio {r}")
    assert not ruins, f"{len(ruins)} cliques errados:\n" + "\n".join(ruins[:12])

@pytest.mark.parametrize("fator", ["1.5", "2"])
def test_hidpi_mesmo_ponto_logico(tela, fator):
    """Caso 10: com escala de tela, o ponto logico seleciona a mesma peca (subprocesso com QT_SCALE_FACTOR)."""
    alvos = [f"{ESTE}::test_pick_por_pixel[{n}]" for n in ("ocl", "div", "vidro")] + [f"{ESTE}::test_ripa_fina_tolerancia_2px"]
    env = os.environ | {"QT_SCALE_FACTOR": fator, "OBIM_TELA_OBRIGATORIA": "1"}
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *alvos], env=env,
                       capture_output=True, text=True, timeout=900, cwd=ESTE.parent.parent)
    assert p.returncode == 0, f"escala {fator}:\n{p.stdout[-3000:]}\n{p.stderr[-1500:]}"

def test_pior_caso_tempo(tela):
    """Caso 11: raio pelo eixo cruza ~41 700 caixas sem tocar triangulo; acerta a parede do fim; mediana < 50 ms."""
    lotes = _fileira()
    tela.cena(lotes)
    img, dpr = tela.imagem(((40.0, 0.0, 0.0), 40.0, 180.0, 0.0)), tela.w.devicePixelRatioF()
    _, ms = _classes(img, {G("FIM"): np.array(AZUL[:3], float)})
    assert ms[G("FIM")].mean() >= 0.99, "regua: a parede do fim nao cobre o quadro"
    h, w = img.shape[:2]
    tempos = []
    for dx, dy in ((0, 0), (3, 0), (-3, 0), (0, 3), (0, -3)) * 2:
        t0 = time.perf_counter()
        r = tela.w.pick_objeto((w / 2 + dx) / dpr, (h / 2 + dy) / dpr)
        tempos.append((time.perf_counter() - t0) * 1000)
        assert r is not None and r[1] == G("FIM"), f"clique ({dx},{dy}) pegou {r}, nao a parede visivel"
    assert statistics.median(tempos) < 50.0, f"clique lento: mediana {statistics.median(tempos):.1f} ms (exige < 50)"

# ---------- obimcore (motor nativo): mesma regra, mesmo resultado ----------
@pytest.mark.parametrize("nome", ["ocl", "div", "vidro", "sala_fora"])
def test_obimcore_igual_a_imagem(nome):
    """Caso 12: o nativo segue a mesma verdade nos pixels interiores (e entao concorda com a reserva)."""
    if importlib.util.find_spec("obimcore") is None:
        pular("obimcore ausente: comparacao com o motor nativo NAO executada", "OBIM_S04_OBRIGATORIO")
    from test_s04_viewport import caso
    r = caso("obimcore", nome, alvo=ESTE)
    assert r["n"] >= 40 and not r["ruins"], f"obimcore em {nome}: {r}"

def c_obimcore(res, nome):  # roda no subprocesso (xvfb), como test_s04_selecao_c
    from test_s04_viewport import captura, esperar, novo
    fazer, cams, foco = CENAS[nome]
    lotes = fazer()
    cores, ids = _tabela(lotes)
    c, w, cont = novo(0)
    for lt in lotes:
        c.adicionar_lote(lt)
    al, dist, az, el = cams[0]
    c.definir_camera(alvo=al, distancia=dist, azimute=az, elevacao=el)
    n = sum(int(lt.indices.size) // 3 for lt in lotes)
    yield from esperar(lambda: c.estatisticas()["triangulos_na_placa"] == n)
    yield 500
    a = captura(c)[..., :3]
    alvos = _alvos(a, cores, foco, fundo_cor=a[0, 0])
    ruins = _conferir(lambda x, y: (lambda g: None if g is None else (ids[g], g))(c.selecionar(x, y)),
                      alvos, ids, cont.devicePixelRatioF(), 0, foco=foco)
    res.update(n=sum(min(int(m.sum()), 16) for m in alvos.values()), ruins=ruins[:12])
    c.parar()

if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
