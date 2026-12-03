# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N10: o clique seleciona a peca VISIVEL sob o pixel (mobiliario pequeno) no motor de reserva qrhi.

Nao editar na implementacao (so a guarda). Cenas e verdade ficam em `n10_apoio.py` (tambem do oraculo).
Contrato minimo (decisao N10a "A restrita", reports/F1-S02/N10a_decisao.md):
- `CuboViewport.pick_objeto(x, y)`: x, y em pixels LOGICOS; devolve `(id_step: int, guid: str)` ou None.
  Com placa (`rhi()` nao None, ja houve quadro): a peca desenhada no pixel fisico do clique (o centro sempre vence).
  Se esse pixel e fundo, a peca desenhada mais perto numa janela 5x5 (ate 2 px); a 3 px ou mais, None.
  Sem placa (`rhi()` None, offscreen): continua o pick por caixa de hoje (`selecao.pick_caixas`).
- `PainelViewport3D.selecionar_em` e `guid_selecionado()` nao mudam; `guids_selecionados` (N9a) so se existir.
  Ctrl+clique, duplo clique e destaque continuam cobertos pelos oraculos do N9a e do N9b, nao aqui.
- Vidro (alfa < 255) e opaco para o pick (PO, 02/12). Peca em varios lotes (mesmo id_step/guid) e uma so; o vao
  entre os pedacos nao e dela. id_step com 32 bits. `deslocamento` nao muda nada.
  Raio por ~41 700 caixas: < 50 ms em placa (< 100 ms em software, decisao do PO 03/12).
Verdade = imagem desenhada (cor propria por peca; malha.frag desenha opaco, vidro inclusive): pixel interior (erodido
1 px) seleciona a peca; fundo a 3 px ou mais de toda peca seleciona None; de 1 a 2 px sem regra (exceto ripa fina).
Guardas: pixel exige tela (`pular_sem_tela`; local: kwin_wayland --virtual). obimcore: pula sem o modulo (falha com
OBIM_S04_OBRIGATORIO=1); com ele, subprocesso xvfb como test_s04_selecao_c. Os testes sem placa sempre rodam.
CI (pendente, fica no PR do N10b): incluir este arquivo no passo Xvfb do ci.yml (lista explicita de arquivos) e num
passo com o obimcore (out/s04, OBIM_CI=1). Sem isso os casos de pixel e o caso 12 PULAM no CI.
Mutantes: M1 so caixa -> test_pick_por_pixel[*]; M2 id = linha do lote, M3 id em 24 bits -> [div]; M4 ID descarta
alfa -> [vidro]; M5 sem tolerancia, M6 tolerancia 3 ou 4 px -> test_ripa_fina, [sala_*], [vao]; M6b maioria da
janela vence o centro -> test_ripa_fina (ripa sub-pixel na frente da parede); M7 soma deslocamento ->
[sala_georref]; M8 logico como fisico -> test_hidpi; M9 ID sem poda -> test_pior_caso_tempo; M10 offscreen sem
caixa -> test_sem_tela_*; M11 painel -> test_contrato_painel_e_fundo.
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso do obimcore: o modulo entra antes do Qt (ordem de test_s04_selecao_c)
    import ifcopenshell, obimcore  # noqa: E401,F401

import importlib.util
import os
import statistics
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import shiboken6
from n10_apoio import (ALT, AZUL, CAM_RIPA, CENAS, FORA, GEO, LARG, TOL, G, alvos, amostra, classes, conferir,
                       dilatar, dividida, erodir, fileira, ripa_fina, sala, tabela)
from obrigatorio import pular, pular_sem_tela
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent
from PySide6.QtGui import QGuiApplication, QImage, QRhiDriverInfo
from PySide6.QtWidgets import QApplication

from openbim_app.camera_3d import EstadoCamera
from openbim_app.localidade import criar_aplicacao
from openbim_app.viewport import painel_3d as mod_painel
from openbim_app.viewport.viewport_qrhi.camera import Camera
from openbim_app.viewport.viewport_qrhi.cubo_rhi import CuboViewport
from openbim_app.viewport.viewport_qrhi.selecao import CaixasObjetos, Malha, pick_caixas, pick_raio, raio_da_tela

ESTE = Path(__file__).resolve()


# ---------- sempre rodam (sem placa) ----------
@pytest.mark.parametrize("nome", ["sala_fora", "L", "ocl", "vao", "ripa_mesa", "div", "vidro"])
def test_cena_reproduz_o_defeito_do_pick_por_caixa(nome):
    """Regua: cada cena tem pixels onde o raio exato (triangulos) e a caixa discordam; senao a cena nao prova nada."""
    lotes, cams = CENAS[nome][0](), CENAS[nome][1]
    m = Malha([(o["guid"].decode(), lt.vertices["pos"],
                lt.indices[o["primeiro_indice"]:o["primeiro_indice"] + o["n_indices"]])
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
def qapp():
    return QApplication.instance() or criar_aplicacao([])


@pytest.fixture(autouse=True)
def _isolamento(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n10"))
    yield
    if (app := QApplication.instance()) is not None:
        app.sendPostedEvents(None, QEvent.DeferredDelete), app.processEvents()


def test_sem_tela_mantem_pick_por_caixa(qapp):
    """Widget nunca mostrado (rhi() None, como offscreen): pick_objeto = pick por caixa de hoje, ponto a ponto."""
    w = CuboViewport(girar=False)
    try:
        w.resize(LARG, ALT)
        lotes = sala(GEO)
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
        for lt in dividida():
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
        linhas = np.frombuffer(img.constBits(), np.uint8, count=h * bpl).reshape(h, bpl)
        return linhas[:, :w * 3].reshape(h, w, 3).copy()


@pytest.fixture
def tela(qapp):
    msg = "sem QRhi (offscreen?): N10 pixel precisa de tela virtual (xvfb-run ou kwin_wayland --virtual)"
    if QGuiApplication.platformName() == "offscreen":  # pula na hora, sem esperar quadro
        pular_sem_tela(msg)
    w = CuboViewport(girar=False)
    w.resize(LARG, ALT)
    t = _Tela(w)
    w.show()
    t.desenhar(1)
    if w.rhi() is None or not t.quadros:
        w.close(), shiboken6.delete(w)
        pular_sem_tela(msg)
    if f := os.environ.get("QT_SCALE_FACTOR"):
        assert abs(w.devicePixelRatioF() - float(f)) < 0.01, "QT_SCALE_FACTOR nao chegou ao widget"
    yield t
    w.close(), shiboken6.delete(w)


def _clicar(t, pontos, esperado, dpr, ruins):
    for x, y in pontos:
        r = t.w.pick_objeto((x + 0.5) / dpr, (y + 0.5) / dpr)
        if (None if r is None else r[1]) != esperado:
            ruins.append(f"px ({x},{y}): esperado {esperado and esperado.strip('-')}, veio {r}")


@pytest.mark.parametrize("nome", list(CENAS))
def test_pick_por_pixel(tela, nome):
    """Casos 1-4, 6-9: pixel interior de cada peca seleciona a peca; fundo longe seleciona None."""
    fazer, cams, foco = CENAS[nome]
    lotes = fazer()
    tela.cena(lotes)
    cores, ids = tabela(lotes)
    ruins, dpr = [], tela.w.devicePixelRatioF()
    for k, cam in enumerate(cams):
        ruins += conferir(tela.w.pick_objeto, alvos(tela.imagem(cam), cores, foco, k=k), ids, dpr, k, foco=foco)
    assert not ruins, f"{nome}: {len(ruins)} cliques errados:\n" + "\n".join(ruins[:12])


def test_ripa_fina_tolerancia_2px(tela):
    """Caso 5: ripa < 1 px. Pixel desenhado dela -> ripa, mesmo na frente da parede e sem erosao (o centro vence a
    maioria da janela). Ceu a ate 2 px dela (longe da parede) -> ripa; ceu a 3 px ou mais -> None."""
    lotes = ripa_fina()
    tela.cena(lotes)
    img, dpr, g = tela.imagem(CAM_RIPA), tela.w.devicePixelRatioF(), G("RIPA")
    fundo, ms = classes(img, tabela(lotes)[0])
    ripa, parede = ms[g], ms[G("PAREDE")]
    na_parede = ripa & dilatar(parede, 1)  # ripa com parede em volta: a parede e maioria na janela 5x5
    assert ripa.sum() >= 10 and na_parede.sum() >= 5, f"regua: ripa {ripa.sum()} px, {na_parede.sum()} na parede"
    ys, xs = np.nonzero(ripa)
    caixa = np.zeros_like(ripa)
    caixa[ys.min():ys.max() + 1, xs.min():xs.max() + 1] = True  # onde a caixa da ripa rouba o clique hoje
    ceu = fundo & ~dilatar(parede, TOL)
    perto, longe = ceu & dilatar(ripa, TOL), ceu & caixa & ~dilatar(ripa, TOL)
    assert perto.sum() >= 10 and longe.sum() >= 30, "regua: pouco ceu perto ou longe da ripa"
    rng, ruins = np.random.default_rng(0), []
    _clicar(tela, [(int(x), int(y)) for y, x in np.argwhere(na_parede)], g, dpr, ruins)  # todos, sem sorteio
    _clicar(tela, amostra(ripa, 20, rng), g, dpr, ruins)
    _clicar(tela, amostra(erodir(parede, 1), 20, rng), G("PAREDE"), dpr, ruins)
    _clicar(tela, amostra(perto, 30, rng), g, dpr, ruins)
    _clicar(tela, amostra(longe, 30, rng), None, dpr, ruins)
    assert not ruins, f"{len(ruins)} cliques errados:\n" + "\n".join(ruins[:12])


@pytest.mark.parametrize("fator", ["1.5", "2"])
def test_hidpi_mesmo_ponto_logico(tela, fator):
    """Caso 10: com escala de tela, o ponto logico seleciona a mesma peca (subprocesso com QT_SCALE_FACTOR)."""
    alvos_ = [f"{ESTE}::test_pick_por_pixel[{n}]" for n in ("ocl", "div", "vidro")]
    alvos_.append(f"{ESTE}::test_ripa_fina_tolerancia_2px")
    env = os.environ | {"QT_SCALE_FACTOR": fator, "OBIM_TELA_OBRIGATORIA": "1"}
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *alvos_], env=env,
                       capture_output=True, text=True, timeout=900, cwd=ESTE.parent.parent)
    assert p.returncode == 0, f"escala {fator}:\n{p.stdout[-3000:]}\n{p.stderr[-1500:]}"


def test_pior_caso_tempo(tela):
    """Caso 11: raio pelo eixo cruza ~41 700 caixas sem tocar triangulo; acerta a parede do fim; mediana < 50 ms."""
    tela.cena(fileira())
    img, dpr = tela.imagem(((40.0, 0.0, 0.0), 40.0, 180.0, 0.0)), tela.w.devicePixelRatioF()
    _, ms = classes(img, {G("FIM"): np.array(AZUL[:3], float)})
    assert ms[G("FIM")].mean() >= 0.99, "regua: a parede do fim nao cobre o quadro"
    h, w = img.shape[:2]
    tempos = []
    for dx, dy in ((0, 0), (3, 0), (-3, 0), (0, 3), (0, -3)) * 2:
        t0 = time.perf_counter()
        r = tela.w.pick_objeto((w / 2 + dx) / dpr, (h / 2 + dy) / dpr)
        tempos.append((time.perf_counter() - t0) * 1000)
        assert r is not None and r[1] == G("FIM"), f"clique ({dx},{dy}) pegou {r}, nao a parede visivel"
    med = statistics.median(tempos)
    # PO (03/12): 50 ms vale em placa de video; sem placa (rasterizacao por CPU do CI) o teto e 100 ms.
    di = tela.w.rhi().driverInfo()
    nome = bytes(di.deviceName).decode(errors="replace").lower()
    soft = di.deviceType == QRhiDriverInfo.DeviceType.CpuDevice or "llvmpipe" in nome
    lim = 100.0 if soft else 50.0
    assert med < lim, f"clique lento: mediana {med:.1f} ms (exige < {lim:.0f}; {'software' if soft else 'placa'})"


# ---------- obimcore (motor nativo): mesma regra, mesmo resultado ----------
@pytest.mark.parametrize("nome", ["ocl", "div", "vidro", "sala_fora"])
def test_obimcore_igual_a_imagem(nome):
    """Caso 12: o nativo segue a mesma verdade nos pixels interiores (e entao concorda com a reserva)."""
    if importlib.util.find_spec("obimcore") is None:
        pular("obimcore ausente: comparacao com o motor nativo NAO executada", "OBIM_S04_OBRIGATORIO")
    from test_s04_viewport import caso
    r = caso("obimcore", nome, alvo=ESTE)
    assert r["n"] >= 40 and not r["ruins"], f"obimcore em {nome}: {r}"


def c_obimcore(res, nome):  # roda no subprocesso (xvfb), como test_s04_selecao_c; 2 cameras por cena
    from test_s04_viewport import captura, esperar, novo
    fazer, cams, foco = CENAS[nome]
    lotes = fazer()
    cores, ids = tabela(lotes)
    c, w, cont = novo(0)
    for lt in lotes:
        c.adicionar_lote(lt)
    n = sum(int(lt.indices.size) // 3 for lt in lotes)

    def sel(x, y):
        g = c.selecionar(x, y)
        return None if g is None else (ids[g], g)
    ruins, total = [], 0
    for k, (al, dist, az, el) in enumerate(cams[:2]):
        c.definir_camera(alvo=al, distancia=dist, azimute=az, elevacao=el)
        yield from esperar(lambda: c.estatisticas()["triangulos_na_placa"] == n)
        yield 500
        a = captura(c)[..., :3]
        al_ = alvos(a, cores, foco, fundo_cor=a[0, 0], k=k)
        ruins += conferir(sel, al_, ids, cont.devicePixelRatioF(), k, foco=foco)
        total += sum(min(int(m.sum()), 16) for m in al_.values())
    res.update(n=total, ruins=ruins[:12])
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
