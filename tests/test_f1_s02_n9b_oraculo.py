# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N9b: destaque (cor + contorno) das pecas selecionadas no motor de reserva qrhi. Nao editar na implementacao.

API exigida (nomes fixados aqui): modulo `openbim_app.viewport.viewport_qrhi.destaque` com `COR_DESTAQUE` e
`COR_CONTORNO` (3 floats RGB em [0, 1]) e `ESPESSURA_CONTORNO_PX` (int de 1 a 8); os testes leem, nunca copiam numeros.
`CuboViewport.definir_destaque(guids)` aceita qualquer iteravel de str (vazio limpa), copia e chama `update()`;
`CuboViewport.guids_destaque() -> frozenset[str]`. `PainelViewport3D` (motor qrhi) liga `selecao_mudou` ao
`self._cubo.definir_destaque`: clique, Ctrl+clique, fundo, `limpar()` e `limpar_selecao()` refletem no destaque.
Desenho: peca destacada pintada com COR_DESTAQUE (pode ter sombreamento: k * COR_DESTAQUE) e contorno chapado
COR_CONTORNO (+-8) numa faixa de ESPESSURA_CONTORNO_PX px na silhueta (por dentro ou por fora). O contorno segue a
silhueta inteira, mesmo com vizinha na frente ou colada (desenhado por cima); o preenchimento nao atravessa a vizinha.
Fora da faixa das pecas destacadas a imagem fica IGUAL (diferenca zero: mesmo dispositivo, desenho deterministico).
Sem selecao: imagem de hoje (malha.vert: cor * (0.35 + 0.65*|n.frente|), +-2) e as mesmas chamadas por quadro de hoje
(1 beginPass, 1 pipeline, 1 drawIndexed por lote): custo extra zero, provado por contagem, sem relogio.
Sempre rodam (sem placa): constantes, definir/guids_destaque, painel, regua. Pixel (fixture `tela`) exige QRhi; GUARDA de
test_viewport_malha.py: `pular_sem_tela` (falha com OBIM_TELA_OBRIGATORIA=1); no CI, so no passo Xvfb do ci.yml.
Mutantes: C1 lote inteiro destacado -> test_destaque_uma_peca; C2 tinta 10%/sem contorno -> test_regua_*, test_destaque_*;
C3 tirar nao repinta / so o 1o lote -> test_selecao_multipla; C4 contorno com profundidade, preenchimento atravessando ou
cacheado na tela -> test_contorno_vizinha, test_destaque_acompanha_camera; C5 passe sempre ligado ou luz mudada ->
test_custo_sem_selecao, test_sem_selecao_*; C6 destaque cinza -> test_constantes_*; C7 painel solto/sem update() -> test_painel_*.
"""
from __future__ import annotations

import importlib

import numpy as np
import pytest
import shiboken6
from obrigatorio import pular_sem_tela
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent
from PySide6.QtGui import QImage, QRhiCommandBuffer
from PySide6.QtWidgets import QApplication

from openbim_app.camera_3d import EstadoCamera
from openbim_app.localidade import criar_aplicacao
from openbim_app.viewport import painel_3d as mod_painel
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi.camera import Camera
from openbim_app.viewport.viewport_qrhi.carregador import CINZA
from openbim_app.viewport.viewport_qrhi.cubo_rhi import CuboViewport

GA, GB, GC = "A" * 22, "B" * 22, "C" * 22
FUNDO = np.array((30, 30, 40)) / 255.0  # cor de limpeza de cubo_rhi.render (o teste de pixel le o fundo da imagem)
PALETA = ((220, 60, 60), (60, 200, 80), (70, 110, 230), (220, 200, 50), (200, 70, 210), (50, 200, 210))
_FACES = (((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (0, 1, 0), (1, 0, 0)), ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
          ((-1, 0, 0), (0, 0, 1), (0, 1, 0)), ((0, 1, 0), (0, 0, 1), (1, 0, 0)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)))
SEPARADAS = {GA: ((0, 0, 0), (2, 2, 2)), GB: ((5, 0, 0), (7, 2, 2)), GC: ((10, 0, 0), (12, 2, 2))}
CAM_SEP = ((6.0, 1.0, 1.0), 22.0, -90.0, 20.0)  # (alvo, distancia, azimute, elevacao)
CAM_SEP2 = ((6.0, 1.0, 1.0), 17.6, -55.0, 35.0)  # outro azimute e zoom 0.8
FRENTE = {GA: ((0, 4, 0), (4, 8, 4)), GB: ((2, 0, 0), (5, 2, 3))}  # B entre a camera e parte de A
CAM_FRENTE = ((2.5, 4.0, 2.0), 18.0, -90.0, 15.0)
COLADA = {GA: ((0, 0, 0), (2, 2, 2)), GB: ((2, 0, 0), (4, 2, 2))}  # face x=2 comum
CAM_COLADA = ((2.0, 1.0, 1.0), 12.0, -90.0, 20.0)


def _destaque():  # lido tarde: cada teste falha sozinho enquanto o modulo nao existe
    m = importlib.import_module("openbim_app.viewport.viewport_qrhi.destaque")
    return np.array(m.COR_DESTAQUE, float), np.array(m.COR_CONTORNO, float), m.ESPESSURA_CONTORNO_PX


def _cos(px, cor):
    cor = np.asarray(cor, float)
    return (np.asarray(px, float) @ cor) / (np.linalg.norm(px, axis=-1) * np.linalg.norm(cor) + 1e-9)


def _angulo(a, b): return float(np.degrees(np.arccos(np.clip(_cos(a, b), -1, 1))))  # noqa: E704


def _paleta():
    """3 cores de PALETA mais longe (em matiz) do destaque e do contorno; sem o modulo, as 3 primeiras."""
    try:
        cd, cc, _ = _destaque()
    except (ImportError, AttributeError):
        return PALETA[:3]
    return tuple(sorted(PALETA, key=lambda c: -min(_angulo(c, cd), _angulo(c, cc) if cc.any() else 180.0))[:3])


def _lote(pecas: dict, cores: dict, indice: int = 0) -> LoteMalha:
    """Caixas reais (12 triangulos cada), uma linha de objeto por peca com faixa de indices propria."""
    v, ids, objs = np.zeros(24 * len(pecas), DTYPE_VERTICE), [], np.zeros(len(pecas), DTYPE_OBJETO)
    for j, (g, (mn, mx)) in enumerate(pecas.items()):
        mn, mx = np.array(mn, float), np.array(mx, float)
        c, h = (mn + mx) / 2, (mx - mn) / 2
        for f, (n, u, w) in enumerate(np.array(_FACES, float)):
            b = 24 * j + 4 * f
            for k, (su, sw) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
                v[b + k] = (c + h * (n + su * u + sw * w), n, (*cores[g], 255))
            ids += [b, b + 1, b + 2, b, b + 2, b + 3]
        objs[j] = (100 + j, g.encode("ascii"), 36 * j, 36, 24 * j, 24, mn, mx)
    return LoteMalha(indice, v, np.array(ids, np.uint32), objs, np.zeros(3), 1, 1)


def _dilatar(m, r):  # quadrado 3x3 repetido r vezes (distancia de Chebyshev)
    for _ in range(r):
        p, (h, w) = np.pad(m, 1), m.shape
        m = np.any([p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)], axis=0)
    return m


def _erodir(m, r): return ~_dilatar(~m, r)  # noqa: E704
def _borda(m): return m & ~_erodir(m, 1)  # noqa: E704
def _cobertura(contorno, alvo, esp): return float((alvo & _dilatar(contorno, esp + 1)).sum()) / max(int(alvo.sum()), 1)  # noqa: E704,E501


def _mascaras(img, cores: dict):
    """guid -> pixels da peca (matiz mais proxima da cor base, cos >= 0.99); nao-fundo sem dono vai a 'resto'."""
    peca = np.abs(img.astype(int) - img[0, 0].astype(int)).max(axis=2) > 6
    cs = np.stack([_cos(img.astype(float), c) for c in cores.values()])
    ms = {g: peca & (cs.argmax(axis=0) == k) & (cs[k] >= 0.99) for k, g in enumerate(cores)}
    ms["resto"] = peca & ~np.any(list(ms.values()), axis=0)
    return ms


def _contorno(base, img, cc):
    mudou = np.abs(img.astype(int) - base.astype(int)).max(axis=2) > 2
    return mudou & (np.abs(img.astype(float) - cc * 255).max(axis=2) <= 8)


def _falhas(base, img, sel, cd, cc, esp) -> list[str]:
    """sel: [(nome, silhueta sozinha, parte visivel na base, cor base)] das pecas destacadas. Vazia = destaque certo."""
    f, contorno = [], _contorno(base, img, cc)
    perto = np.any([_dilatar(so, esp + 2) for _, so, _, _ in sel], axis=0)
    if n := int(np.any(img[~perto] != base[~perto], axis=1).sum()):
        f.append(f"fora: {n} pixels mudaram longe das pecas destacadas")
    for nome, so, vis, cor in sel:
        dentro = _erodir(vis, esp + 2)
        if dentro.sum() < 50:
            f.append(f"regua: interior de {nome} pequeno ({int(dentro.sum())} px)")
            continue
        px = img[dentro].astype(float)
        if (frac := float(np.mean(_cos(px, cd * 255) > _cos(px, cor)))) < 0.70:
            f.append(f"interior: so {frac:.0%} de {nome} com a cor de destaque predominante (exige 70%)")
        if (cob := _cobertura(contorno, _borda(so), esp)) < 0.80:
            f.append(f"contorno: cobre so {cob:.0%} da silhueta de {nome} (exige 80%)")
        oculto = _erodir(so, esp + 2) & ~_dilatar(vis, esp + 2)
        if n := int(np.any(img[oculto] != base[oculto], axis=1).sum()):
            f.append(f"atravessa: {n} pixels de {nome} pintados atras da vizinha")
    return f


@pytest.fixture(scope="module")
def qapp(): return QApplication.instance() or criar_aplicacao([])  # noqa: E704


@pytest.fixture(autouse=True)
def _isolamento(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n9b"))
    yield
    qapp.sendPostedEvents(None, QEvent.DeferredDelete), qapp.processEvents()


def test_constantes_publicas_tipo_e_distincao():
    cd, cc, esp = _destaque()
    for nome, c in (("COR_DESTAQUE", cd), ("COR_CONTORNO", cc)):
        assert c.shape == (3,) and np.all((c >= 0) & (c <= 1)), f"{nome} deve ser 3 floats RGB em [0, 1]: {c}"
    assert type(esp) is int and 1 <= esp <= 8, f"ESPESSURA_CONTORNO_PX deve ser int de 1 a 8: {esp!r}"
    assert np.abs(cd - cc).max() >= 0.2, "destaque e contorno iguais: o contorno some"
    assert np.abs(cc - FUNDO).max() >= 0.2, "contorno com a cor do fundo"
    assert np.abs(cd - np.array(CINZA[:3]) / 255).max() >= 0.2, "destaque igual ao cinza das pecas normais"
    assert _angulo(cd, (1, 1, 1)) >= 12.0, "destaque cinza: sombreado, confunde com peca normal (CINZA)"


def test_definir_destaque_guarda_copia_e_pede_quadro(qapp, monkeypatch):
    w = CuboViewport(girar=False)
    try:
        pedidos = []
        monkeypatch.setattr(w, "update", lambda *a: pedidos.append(1))
        assert w.guids_destaque() == frozenset()
        lista = [GA]
        for arg, esperado in ((lista, {GA}), ((g for g in (GA, GB)), {GA, GB}), ((), set())):
            n = len(pedidos)
            w.definir_destaque(arg)
            lista.append(GC)  # quem chamou mexe na lista depois: nao pode vazar
            assert w.guids_destaque() == frozenset(esperado) and type(w.guids_destaque()) is frozenset
            assert len(pedidos) > n, "definir_destaque sem update(): o PO nao ve a mudanca ate mexer na camera"
    finally:
        w.close(), shiboken6.delete(w)


def _mirar(p, guid):
    mn, mx = (((-60.0, -2.0, 90.0), (-58.0, 0.0, 92.0)) if guid is None else SEPARADAS[guid])
    alvo = tuple(float(v) for v in (np.array(mn, float) + np.array(mx, float)) / 2)
    p.aplicar_camera(EstadoCamera(alvo=alvo, distancia=25.0, azimute=-90.0, elevacao=30.0, proporcao=4 / 3))
    s = p._superficies[0]
    return s.width() / 2.0, s.height() / 2.0


def test_painel_liga_selecao_ao_destaque(qapp, monkeypatch):
    monkeypatch.setattr(mod_painel, "_nome_plataforma", lambda: "offscreen")  # forca o motor qrhi mesmo com tela
    p = mod_painel.PainelViewport3D()
    try:
        p.mostrar_dialogos = False
        p.resize(400, 300), p.show(), p.layout().activate(), qapp.processEvents()
        assert p.motor_ativo() == "qrhi"
        p.adicionar_lote(_lote(SEPARADAS, dict(zip(SEPARADAS, PALETA))))
        assert p.selecionar_em(*_mirar(p, GA)) == GA and p.guids_selecionados() == (GA,)  # selecao do N9a funciona
        passos = (("clique simples", lambda: None, {GA}),
                  ("Ctrl+clique soma", lambda: p.selecionar_em(*_mirar(p, GB), somar=True), {GA, GB}),
                  ("Ctrl+clique tira", lambda: p.selecionar_em(*_mirar(p, GA), somar=True), {GB}),
                  ("clique no fundo", lambda: p.selecionar_em(*_mirar(p, None)), set()),
                  ("clique em C", lambda: p.selecionar_em(*_mirar(p, GC)), {GC}),
                  ("limpar_selecao", p.limpar_selecao, set()),
                  ("clique em C de novo", lambda: p.selecionar_em(*_mirar(p, GC)), {GC}),
                  ("limpar() (troca de modelo)", p.limpar, set()))
        for nome, acao, esperado in passos:
            acao()
            assert set(p.guids_selecionados()) == esperado, f"regua: selecao do N9a mudou em {nome}"
            assert p._cubo.guids_destaque() == frozenset(esperado), f"{nome}: destaque nao acompanhou a selecao"
    finally:
        p.fechar(), p.window().close()
        if shiboken6.isValid(p.window()):
            shiboken6.delete(p.window())


def _regua():
    """Base sintetica 120x120: A = quadrado 40..79 vermelho; B (vizinha na frente) cobre x >= 60 de A."""
    cd, cc, esp = np.array((0.1, 0.5, 1.0)), np.array((1.0, 1.0, 0.0)), 2
    base = np.zeros((120, 120, 3), np.uint8) + np.array((30, 30, 40), np.uint8)
    so = np.zeros((120, 120), bool)
    so[40:80, 40:80] = True
    vis = so & (np.arange(120)[None, :] < 60)
    base[so], base[30:90, 60:90] = (160, 40, 40), (40, 160, 60)
    anel, certo = _dilatar(so, esp) & ~so, base.copy()
    certo[vis], certo[anel] = np.round(cd * 255 * 0.8), np.round(cc * 255)
    return base, certo, [("A", so, vis, (200, 50, 50))], cd, cc, esp, vis, anel


def test_regua_aceita_destaque_certo():
    base, certo, sel, cd, cc, esp, *_ = _regua()
    assert _falhas(base, certo, sel, cd, cc, esp) == []


_LIN, _COL = np.arange(120)[:, None], np.arange(120)[None, :]
_DEFEITOS = {  # nome -> (pixels trocados, valor posto)
    "tinta10": lambda so, vis, anel: (vis, "tinta"),
    "sem_contorno": lambda so, vis, anel: (anel, "base"),
    "contorno_so_em_cima": lambda so, vis, anel: (anel & (_LIN > 41), "base"),
    "pixel_longe": lambda so, vis, anel: ((_LIN == 5) & (_COL == 5), "quase"),
    "contorno_com_profundidade": lambda so, vis, anel: ((anel | _borda(so)) & (_COL >= 58), "base"),  # some atras de B
    "atravessa": lambda so, vis, anel: (so & ~vis, "destaque"),
}


@pytest.mark.parametrize("defeito, chave", [("tinta10", "interior"), ("sem_contorno", "contorno"),
                                             ("contorno_so_em_cima", "contorno"), ("pixel_longe", "fora"),
                                             ("contorno_com_profundidade", "contorno"), ("atravessa", "atravessa")])
def test_regua_rejeita_defeito(defeito, chave):
    base, img, sel, cd, cc, esp, vis, anel = _regua()
    m, valor = _DEFEITOS[defeito](sel[0][1], vis, anel)
    img[m] = {"base": base[m], "tinta": np.round(0.9 * base[m] + 0.1 * cd * 255), "quase": base[m] + 1,
              "destaque": np.round(cd * 255)}[valor]
    falhas = _falhas(base, img, sel, cd, cc, esp)
    assert any(f.startswith(chave) for f in falhas), f"{defeito} passou pela regua: {falhas}"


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
        self.desenhar(len(lotes) + 2)  # 1 lote por quadro vai a placa; depois a copia na memoria e solta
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
    w.resize(320, 240)
    t = _Tela(w)
    w.show()
    t.desenhar(1)
    if w.rhi() is None or not t.quadros:
        w.close(), shiboken6.delete(w)
        pular_sem_tela("sem QRhi (QT_QPA_PLATFORM offscreen?): N9b pixel precisa de tela virtual (xvfb-run)")
    yield t
    w.close(), shiboken6.delete(w)


def _preparar(t, pecas: dict, grupos, cams, sozinhas=(GA,)):
    """Desenha, ANTES da API nova: silhueta de cada peca sozinha e a base (sem destaque) por camera. Confere a base."""
    cores, so, bases = dict(zip(pecas, _paleta())), {}, []
    for g in sozinhas:
        t.cena([_lote({g: pecas[g]}, {g: cores[g]})])
        so[g] = [_mascaras(t.imagem(c), {g: cores[g]})[g] for c in cams]
    t.cena([_lote({g: pecas[g] for g in grupo}, cores, i) for i, grupo in enumerate(grupos)])
    for k, c in enumerate(cams):
        img = t.imagem(c)
        ms = _mascaras(img, cores)
        assert ms["resto"].sum() <= 0.02 * sum(int(ms[g].sum()) for g in pecas), "base com pixels sem dono"
        for g in pecas:
            assert ms[g].sum() >= 150, f"base: peca {g[0]} quase invisivel ({int(ms[g].sum())} px)"
        for g in sozinhas:
            assert (ms[g] & ~so[g][k]).sum() == 0 and so[g][k].sum() >= 150, "silhueta sozinha nao bate com a base"
        bases.append((img, ms))
    return cores, so, bases


def _sombreamento_ok(img, ms, cores, cam):
    """Sem selecao: cada pixel de peca = cor * (0.35 + 0.65*|n.frente|) de alguma face (+-2), como malha.vert hoje."""
    frente = Camera(alvo=cam[0], distancia=cam[1], azimute=cam[2], elevacao=cam[3]).eixos()[2]  # luz = frente
    for g, cor in cores.items():
        esperadas = np.array([np.array(cor) * (0.35 + 0.65 * abs(np.dot(n, frente))) for n, _, _ in _FACES])
        ok = (np.abs(img[ms[g]].astype(float)[:, None, :] - esperadas[None]).max(axis=2) <= 2.0).any(axis=1)
        assert ok.mean() >= 0.97, f"peca {g[0]}: so {ok.mean():.0%} dos pixels com o sombreamento de hoje"


def test_sem_selecao_imagem_de_hoje(tela):
    cores, _, [(base, ms)] = _preparar(tela, SEPARADAS, [tuple(SEPARADAS)], [CAM_SEP], sozinhas=())
    _sombreamento_ok(base, ms, cores, CAM_SEP)
    tela.w.definir_destaque([])
    assert np.array_equal(tela.imagem(CAM_SEP), base), "definir_destaque([]) mudou a imagem"
    tela.w.definir_destaque([GA, GC])
    assert not np.array_equal(tela.imagem(CAM_SEP), base), "destaque nao muda nada na tela"
    tela.w.definir_destaque([])
    assert np.array_equal(tela.imagem(CAM_SEP), base), "limpar o destaque nao voltou a imagem de hoje"


def test_destaque_uma_peca(tela):
    cores, so, [(base, ms)] = _preparar(tela, SEPARADAS, [tuple(SEPARADAS)], [CAM_SEP])
    cd, cc, esp = _destaque()
    tela.w.definir_destaque([GA])
    img = tela.imagem(CAM_SEP)
    assert _falhas(base, img, [("A", so[GA][0], ms[GA], cores[GA])], cd, cc, esp) == []
    for g in (GB, GC):
        assert np.array_equal(img[_dilatar(ms[g], 2)], base[_dilatar(ms[g], 2)]), f"peca {g[0]} mudou sem estar selecionada"


def test_selecao_multipla_tirar_e_limpar(tela):
    cores, so, [(base, ms)] = _preparar(tela, SEPARADAS, [(GA,), (GB, GC)], [CAM_SEP], sozinhas=(GA, GB))
    cd, cc, esp = _destaque()
    sel = {g: (g[0], so[g][0], ms[g], cores[g]) for g in (GA, GB)}
    tela.w.definir_destaque([GA, GB])  # A no lote 0, B no lote 1
    assert _falhas(base, tela.imagem(CAM_SEP), [sel[GA], sel[GB]], cd, cc, esp) == []
    tela.w.definir_destaque([GB])
    assert _falhas(base, tela.imagem(CAM_SEP), [sel[GB]], cd, cc, esp) == [], "tirar A deixou rastro"
    tela.w.definir_destaque([])
    assert np.array_equal(tela.imagem(CAM_SEP), base), "limpar a selecao nao voltou a imagem original"


@pytest.mark.parametrize("pecas, cam, folga", [(FRENTE, CAM_FRENTE, 0), (COLADA, CAM_COLADA, 2)], ids=["frente", "colada"])
def test_contorno_vizinha(tela, pecas, cam, folga):
    cores, so, [(base, ms)] = _preparar(tela, pecas, [tuple(pecas)], [cam])
    trecho = _borda(so[GA][0]) & _dilatar(ms[GB], folga)  # silhueta de A atras de B (frente) ou encostada nela (colada)
    assert trecho.sum() >= 20, f"cena sem trecho junto da vizinha ({int(trecho.sum())} px)"
    cd, cc, esp = _destaque()
    tela.w.definir_destaque([GA])
    img = tela.imagem(cam)
    assert _falhas(base, img, [("A", so[GA][0], ms[GA], cores[GA])], cd, cc, esp) == []
    cob = _cobertura(_contorno(base, img, cc), trecho, esp)
    assert cob >= 0.60, f"contorno some junto da vizinha: cobre {cob:.0%} do trecho (exige 60%)"


def test_destaque_acompanha_camera(tela):
    cores, so, bases = _preparar(tela, SEPARADAS, [tuple(SEPARADAS)], [CAM_SEP, CAM_SEP2])
    cd, cc, esp = _destaque()
    tela.w.definir_destaque([GA])
    for k, cam in enumerate((CAM_SEP, CAM_SEP2)):  # a 2a camera nao chama a API de novo
        falhas = _falhas(bases[k][0], tela.imagem(cam), [("A", so[GA][k], bases[k][1][GA], cores[GA])], cd, cc, esp)
        assert falhas == [], f"camera {k}: {falhas}"


def test_custo_sem_selecao_mesmas_chamadas(tela, monkeypatch):
    cont = dict.fromkeys(("beginPass", "setGraphicsPipeline", "drawIndexed"), 0)
    for nome in cont:
        def espiao(self, *a, _n=nome, _o=getattr(QRhiCommandBuffer, nome), **k):
            cont[_n] += 1
            return _o(self, *a, **k)
        monkeypatch.setattr(QRhiCommandBuffer, nome, espiao)
    tela.cena([_lote({GA: SEPARADAS[GA]}, {GA: PALETA[0]}, 0), _lote({GB: SEPARADAS[GB]}, {GB: PALETA[1]}, 1)])

    def por_quadro():
        cont.update(dict.fromkeys(cont, 0))
        q0 = len(tela.quadros)
        tela.desenhar(3)
        return {k: v / (len(tela.quadros) - q0) for k, v in cont.items()}
    hoje = {"beginPass": 1, "setGraphicsPipeline": 1, "drawIndexed": 2}  # 1 passe, 1 pipeline, 1 desenho por lote
    assert por_quadro() == hoje, "regua: o desenho de hoje mudou antes da API nova"
    tela.w.definir_destaque([GA])
    por_quadro()
    tela.w.definir_destaque([])
    assert por_quadro() == hoje, "sem selecao o quadro ficou mais caro (chamadas extras sempre ligadas)"
