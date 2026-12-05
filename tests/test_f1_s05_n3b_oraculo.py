# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S05-N3b: transparencia por peca no motor nativo `obimcore`. Nao editar na implementacao (so a guarda).

API exigida (nomes fixados aqui; ponte C++/Python e painel):
- `Cena.definir_transparencias(itens: dict[str, float])`: TROCA o conjunto de pecas transparentes (guid -> alfa).
  Alfa em (0, 1): 1.0 = opaco = equivale a nao estar no dict. Alfa fora de (0, 1], NaN, nao numero, ou GUID fora
  de todos os lotes = ValueError e NADA muda (valida tudo antes). `{}` volta tudo opaco. Aplica no proximo quadro
  (defasagem de 1 quadro aceita; os testes esperam 3).
- `Cena.limpar()` esvazia as transparencias (nao vazam entre cenas).
- Peca transparente: desenhada DEPOIS das opacas, com mistura alfa
  (`pixel = alfa * cor_da_peca_sombreada + (1 - alfa) * o_que_ja_estava_atras`), SEM escrever profundidade
  (nao esconde nada que esta atras), SEM bloquear o contorno de destaque. Peca partida em varios lotes com o mesmo
  GUID: todas as partes ficam transparentes.
- Peca oculta E transparente: continua oculta (ocultar vence).
- Pick: peca transparente CONTINUA clicavel (`selecionar(x, y)` acerta ela normalmente).
- Pecas opacas ficam IDENTICAS pixel a pixel as da imagem sem transparencia, exceto onde a transparente cobria algo.
- Sem transparentes: bytes da captura IGUAIS aos de antes da API nova (custo extra zero). `{}` depois de
  transparentes volta byte a byte.
- `estatisticas()["triangulos_na_placa"]` nao muda.
- `PainelViewport3D.definir_transparencias(itens)`: guarda (dict copiado) e repassa a `Cena`; sem motor `obimcore`,
  o metodo existe e guarda o dict copiado sem erro; `limpar()` do painel esvazia.

Guarda: pula so sem o modulo `obimcore` (ou sem tela virtual: nunca na tela real); com OBIM_S04_OBRIGATORIO=1 vira
falha. Metodo novo ausente = FALHA (nao pula). Cada caso grafico roda em subprocesso xvfb (como `test_f1_s02_n9c_oraculo`).

Mutantes que este oraculo mata:
- so validacao sem desenho -> test_api_validacao_troca_limpar_e_custo, test_frente_transparente_mistura_e_pick
- alfa ignorado = opaco -> test_frente_transparente_mistura_e_pick
- escreve profundidade -> test_transparente_nao_escreve_profundidade
- desenha antes das opacas -> test_frente_transparente_mistura_e_pick
- pick ignora transparente -> test_frente_transparente_mistura_e_pick, test_pick_acerta_transparente
- oculta + transparente aparece -> test_oculta_vence_sobre_transparente
- alfa invertido -> test_frente_transparente_mistura_e_pick
- limpar sem esvaziar -> test_api_validacao_troca_limpar_e_custo, test_painel_definir_transparencias_sem_obimcore,
  test_painel_repassa_transparencias_ao_nativo
- so a 1a parte da peca partida fica transparente -> test_peca_partida_em_varios_lotes
- validacao nao atomica ou erro diferente de ValueError -> test_api_validacao_troca_limpar_e_custo
- alfa 1.0 diferente de opaco ou {} nao restaura bytes -> test_api_validacao_troca_limpar_e_custo
- transparente bloqueia contorno de destaque -> test_transparente_nao_escreve_profundidade
- PainelViewport3D.definir_transparencias ausente, nao copia dict ou nao repassa -> test_painel_*
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso: o modulo nativo entra antes do Qt (ordem de test_s04_selecao_c)
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
    import ifcopenshell, obimcore  # noqa: E401,F401

import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest
from obrigatorio import pular
from test_f1_s02_n9b_oraculo import (CAM_FRENTE, CAM_SEP, CAM_SEP2, FRENTE, GA, GB, GC, SEPARADAS,
                                     _contorno, _destaque, _lote, _mascaras, _paleta)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: transparencia por peca no motor nativo (N3b) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N3b NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_api_validacao_troca_limpar_e_custo(nativo):
    """Sem transparentes e alfa 1.0 = bytes iguais, troca, ValueError atomico (GUID, 0, <0, >1, NaN, inf, texto),
    vizinhas intactas, triangulos_na_placa inalterado, {} volta byte a byte e limpar() esvazia."""
    assert _caso("api")["ok"]


def test_frente_transparente_mistura_e_pick(nativo):
    """Peca da frente com alfa 0.5 e 0.25 mistura com a de tras (calculado a partir das imagens sozinhas),
    mata alfa invertido e desenho antes das opacas, e pick acerta a peca transparente."""
    assert _caso("frente")["ok"]


def test_transparente_nao_escreve_profundidade(nativo):
    """Transparente nao escreve profundidade (duas transparentes sobrepostas misturam em qualquer ordem de lote)
    e nao bloqueia o contorno de destaque da peca opaca selecionada atras."""
    assert _caso("profundidade")["ok"]


def test_pick_acerta_transparente(nativo):
    """Peca transparente isolada continua clicavel e volta normal ao voltar opaca."""
    assert _caso("pick")["ok"]


def test_oculta_vence_sobre_transparente(nativo):
    """Peca oculta E transparente continua oculta (imagem identica a so oculta; pick a ignora)."""
    assert _caso("oculta")["ok"]


def test_peca_partida_em_varios_lotes(nativo):
    """Peca partida em varios lotes com o mesmo GUID tem todas as partes transparentes."""
    assert _caso("partida")["ok"]


def test_painel_definir_transparencias_sem_obimcore(tmp_path, monkeypatch):
    """Sem motor obimcore: PainelViewport3D.definir_transparencias existe, copia o dict, repassa a Cena e
    limpar() esvazia as transparencias."""
    import shiboken6
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod_painel

    class _CenaFake:
        def __init__(self):
            self.chamadas = []
            self.limpou = 0

        def definir_transparencias(self, itens):
            self.chamadas.append(itens)

        def limpar(self):
            self.limpou += 1

    qapp = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n3b"))
    monkeypatch.setattr(mod_painel, "_nome_plataforma", lambda: "offscreen")
    p = mod_painel.PainelViewport3D()
    try:
        p.mostrar_dialogos = False
        assert p.motor_ativo() == "qrhi"
        assert hasattr(p, "definir_transparencias"), "PainelViewport3D precisa expor definir_transparencias(itens)"
        orig = {GA: 0.5}
        p.definir_transparencias(orig)
        orig[GB] = 0.2  # mutar depois nao pode afetar o painel
        p.definir_transparencias({})
        p.limpar()

        fake = _CenaFake()
        p._cena = fake
        p._caixas = {GA: None, GB: None}  # N3c-3: so GUIDs com desenho vao ao motor
        d = {GA: 0.4}
        p.definir_transparencias(d)
        d[GB] = 0.8
        d.clear()
        assert len(fake.chamadas) == 1 and fake.chamadas[0] == {GA: 0.4}, (
            "PainelViewport3D.definir_transparencias precisa copiar o dict antes de guardar/repassar"
        )
        p.limpar()
        assert fake.limpou == 1
        p._cena = None
    finally:
        p.fechar()
        p.close()
        shiboken6.delete(p)
        qapp.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()


def test_painel_repassa_transparencias_ao_nativo(nativo):
    """Com motor obimcore: PainelViewport3D.definir_transparencias copia o dict, repassa a Cena, restaura
    com {} e limpar() esvazia as transparencias."""
    assert _caso("painel")["ok"]


# ---------- casos (rodam no subprocesso, sob tela virtual) ----------
def _apresentar(c, n=3):  # defasagem de 1 quadro: espera n quadros apresentados depois do pedido
    from test_s04_viewport import agora, esperar, quadros
    t0 = agora()
    ok = yield from esperar(lambda: len(quadros(c, t0)) >= n, 6000)
    assert ok, "regua: a cena parou de apresentar quadros"


def _captura_raw(c, cam):
    c.definir_camera(alvo=cam[0], distancia=cam[1], azimute=cam[2], elevacao=cam[3])
    yield from _apresentar(c)
    w, h, b = c.capturar()
    return (int(w), int(h), bytes(b))


def _imagem(c, cam):
    from test_s04_viewport import captura
    c.definir_camera(alvo=cam[0], distancia=cam[1], azimute=cam[2], elevacao=cam[3])
    yield from _apresentar(c)
    return captura(c)[..., :3].copy()


def _cena(c, lotes):
    from test_s04_viewport import esperar
    c.limpar()
    for lt in lotes:
        c.adicionar_lote(lt)
    n = sum(int(lt.indices.size) // 3 for lt in lotes)
    assert (yield from esperar(lambda: c.estatisticas()["triangulos_na_placa"] == n, 8000)), "regua: lote nao subiu"
    yield from _apresentar(c)


def _recusa(acao, nome):
    try:
        acao()
    except ValueError:
        return
    raise AssertionError(f"{nome}: esperado ValueError")


def _ponto_em(mascara, dpr):
    ys, xs = np.nonzero(mascara)
    assert len(ys) > 0, "regua: mascara vazia para pick"
    cx, cy = xs.mean(), ys.mean()
    k = int(np.argmin((xs - cx) ** 2 + (ys - cy) ** 2))
    return (float(xs[k]) + 0.5) / dpr, (float(ys[k]) + 0.5) / dpr


def _mistura_esperada(img_frente, img_atras, alfa):
    return alfa * img_frente.astype(float) + (1.0 - alfa) * img_atras.astype(float)


def c_api(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    lote_a = _lote({GA: SEPARADAS[GA]}, cores, 0)
    lote_bc = _lote({GB: SEPARADAS[GB], GC: SEPARADAS[GC]}, cores, 1)

    yield from _cena(c, [lote_a, lote_bc])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)
    assert ms[GA].sum() >= 150 and ms[GB].sum() >= 150 and ms[GC].sum() >= 150, "regua: pecas quase invisiveis"
    tri_base = c.estatisticas()["triangulos_na_placa"]
    raw_antes = yield from _captura_raw(c, CAM_SEP)

    c.definir_transparencias({})  # 1a chamada nova: falha com AttributeError enquanto a API nao existe
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_antes, "definir_transparencias({}) mudou os bytes da captura"

    c.definir_transparencias({GA: 1.0})  # 1.0 = opaco = equivale a nao estar no dict
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_antes, "alfa 1.0 difere da captura opaca"

    c.definir_transparencias({GA: 0.5})
    assert c.estatisticas()["triangulos_na_placa"] == tri_base, "transparencia mudou triangulos_na_placa"
    img_a_t = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_a_t[~ms[GA]], base[~ms[GA]]), "pecas vizinhas ou fundo mudaram ao deixar A transparente"
    assert not np.array_equal(img_a_t[ms[GA]], base[ms[GA]]), "A com alfa 0.5 ficou identica a opaca"

    img_a_t_cam2 = yield from _imagem(c, CAM_SEP2)
    base_cam2 = None
    c.definir_transparencias({})
    base_cam2 = yield from _imagem(c, CAM_SEP2)
    assert not np.array_equal(img_a_t_cam2, base_cam2), "transparencia sumiu ao mudar a camera"

    c.definir_transparencias({GB: 0.4})  # troca, nao soma: A volta opaca e B fica transparente
    img_b_t = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_b_t[ms[GA]], base[ms[GA]]), "trocar transparencias para {GB: 0.4} nao voltou A a opaca"
    assert not np.array_equal(img_b_t[ms[GB]], base[ms[GB]]), "B nao ficou transparente"

    # Validacao atomica: qualquer entrada invalida levanta ValueError e NADA muda
    invalidos = [
        ("GUID desconhecido", {GA: 0.5, "Z" * 22: 0.5}),
        ("GUID invalido", {"curto": 0.5}),
        ("alfa 0", {GA: 0.0}),
        ("alfa negativo", {GA: -0.5}),
        ("alfa 1.5", {GA: 1.5}),
        ("alfa NaN", {GA: float("nan")}),
        ("alfa inf", {GA: float("inf")}),
        ("alfa texto", {GA: "0.5"}),
        ("alfa None", {GA: None}),
    ]
    for nome_caso, arg in invalidos:
        _recusa(lambda a=arg: c.definir_transparencias(a), nome_caso)
        assert np.array_equal((yield from _imagem(c, CAM_SEP)), img_b_t), f"{nome_caso} recusado mudou o estado"

    c.definir_transparencias({})
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_antes, "{} nao voltou a captura byte a byte"
    assert c.estatisticas()["triangulos_na_placa"] == tri_base, "{} mudou triangulos_na_placa"

    c.definir_transparencias({GA: 0.3, GC: 0.6})
    yield from _apresentar(c)
    yield from _cena(c, [lote_a, lote_bc])  # limpar() esvazia as transparencias
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_antes, "transparencias vazaram pelo limpar()"

    yield from _cena(c, [lote_bc])  # GA sumiu com limpar()
    _recusa(lambda: c.definir_transparencias({GA: 0.5}), "GUID de cena anterior (sumiu com limpar)")

    res["ok"] = True
    c.parar()


def c_frente(res):
    from test_s04_viewport import novo
    c, w, cont = novo(0)
    dpr = cont.devicePixelRatioF()
    cores = dict(zip(FRENTE, _paleta()))

    yield from _cena(c, [_lote({GA: FRENTE[GA]}, cores, 0)])
    img_so_a = yield from _imagem(c, CAM_FRENTE)
    so_a = _mascaras(img_so_a, {GA: cores[GA]})[GA]

    yield from _cena(c, [_lote({GB: FRENTE[GB]}, cores, 0)])
    img_so_b = yield from _imagem(c, CAM_FRENTE)
    so_b = _mascaras(img_so_b, {GB: cores[GB]})[GB]

    yield from _cena(c, [_lote(FRENTE, cores, 0)])
    base = yield from _imagem(c, CAM_FRENTE)
    ms = _mascaras(base, cores)
    sobreposto = so_a & ms[GB]
    assert so_a.sum() >= 150 and so_b.sum() >= 150, "regua: A ou B sozinha quase invisivel"
    assert sobreposto.sum() >= 50, f"regua: B nao cobre A suficientemente ({int(sobreposto.sum())} px)"
    dif_cor = np.abs(img_so_b[sobreposto].astype(int) - img_so_a[sobreposto].astype(int)).max(axis=1)
    assert dif_cor.mean() >= 40, "regua: A e B pouco distintas na sobreposicao"

    pt = _ponto_em(sobreposto, dpr)
    assert c.selecionar(*pt) == GB, "regua: pick base deveria acertar B (na frente)"

    for alfa in (0.5, 0.25):  # 0.25 tambem mata alfa invertido (0.25 vs 0.75)
        c.definir_transparencias({GB: alfa})
        img = yield from _imagem(c, CAM_FRENTE)
        assert np.array_equal(img[~so_b], img_so_a[~so_b]), f"alfa {alfa}: fora de B alterou A ou fundo"
        esp = _mistura_esperada(img_so_b, img_so_a, alfa)
        erro_sob = np.abs(img[sobreposto].astype(float) - esp[sobreposto]).max()
        erro_b = np.abs(img[so_b].astype(float) - esp[so_b]).max()
        assert erro_sob <= 5.0 and erro_b <= 5.0, (
            f"alfa {alfa}: mistura fora da tolerancia (sobreposto={erro_sob:.2f}, B={erro_b:.2f})"
        )
        assert c.selecionar(*pt) == GB, f"alfa {alfa}: pick deveria continuar acertando B transparente"

    res["ok"] = True
    c.parar()


def c_profundidade(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(FRENTE, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))

    # 1) Duas pecas transparentes sobrepostas em lotes separados (B na frente, A atras), nas duas ordens
    yield from _cena(c, [_lote({GB: FRENTE[GB]}, cores, 0)])
    img_so_b = yield from _imagem(c, CAM_FRENTE)
    so_b = _mascaras(img_so_b, {GB: cores[GB]})[GB]
    c.definir_transparencias({GB: 0.5})
    img_so_b_t = yield from _imagem(c, CAM_FRENTE)

    yield from _cena(c, [_lote({GA: FRENTE[GA]}, cores, 0)])
    img_so_a = yield from _imagem(c, CAM_FRENTE)
    so_a = _mascaras(img_so_a, {GA: cores[GA]})[GA]
    sobreposto = so_a & so_b
    assert sobreposto.sum() >= 50, "regua: sobreposicao insuficiente"

    for ordem, lotes in (
        ("B_antes_A", [_lote({GB: FRENTE[GB]}, cores, 0), _lote({GA: FRENTE[GA]}, cores, 1)]),
        ("A_antes_B", [_lote({GA: FRENTE[GA]}, cores, 0), _lote({GB: FRENTE[GB]}, cores, 1)]),
    ):
        yield from _cena(c, lotes)
        c.definir_transparencias({GA: 0.5, GB: 0.5})
        img = yield from _imagem(c, CAM_FRENTE)
        # Se B escrevesse profundidade quando desenhada antes de A, A sumiria e `sobreposto` seria igual a so B transparente
        dif = np.abs(img[sobreposto].astype(int) - img_so_b_t[sobreposto].astype(int)).max(axis=1)
        assert (dif >= 10).mean() >= 0.8, f"{ordem}: transparente escreveu profundidade e escondeu a peca de tras"

    # 2) Contorno de destaque da peca opaca A atras nao e bloqueado por B transparente na frente
    yield from _cena(c, [_lote({GA: FRENTE[GA]}, cores, 0)])
    img_a = yield from _imagem(c, CAM_FRENTE)
    c.definir_selecao([GA])
    img_a_sel = yield from _imagem(c, CAM_FRENTE)
    contorno_a = _contorno(img_a, img_a_sel, np.array(cc, float))
    faixa_sob = contorno_a & so_b
    assert faixa_sob.sum() >= 10, f"regua: contorno de A sob B insuficiente ({int(faixa_sob.sum())} px)"

    yield from _cena(c, [_lote(FRENTE, cores, 0)])
    c.definir_transparencias({GB: 0.5})
    img_b_t_sem_sel = yield from _imagem(c, CAM_FRENTE)
    c.definir_selecao([GA])
    img_b_t_com_sel = yield from _imagem(c, CAM_FRENTE)
    mudou = np.abs(img_b_t_com_sel[faixa_sob].astype(int) - img_b_t_sem_sel[faixa_sob].astype(int)).max(axis=1) > 15
    assert mudou.mean() >= 0.8, "transparente na frente bloqueou o contorno de destaque da peca de tras"

    res["ok"] = True
    c.parar()


def c_pick(res):
    from test_s04_viewport import novo
    c, w, cont = novo(0)
    dpr = cont.devicePixelRatioF()
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)
    pt_a = _ponto_em(ms[GA], dpr)
    pt_b = _ponto_em(ms[GB], dpr)

    assert c.selecionar(*pt_a) == GA and c.selecionar(*pt_b) == GB, "regua: pick base falhou"
    c.definir_transparencias({GA: 0.4})
    yield from _apresentar(c)
    assert c.selecionar(*pt_a) == GA, "pick em peca transparente isolada deve devolver GA"
    assert c.selecionar(*pt_b) == GB, "pick em peca opaca vizinha falhou"

    c.definir_transparencias({})
    yield from _apresentar(c)
    assert c.selecionar(*pt_a) == GA, "pick falhou apos voltar A a opaca"

    res["ok"] = True
    c.parar()


def c_oculta(res):
    from test_s04_viewport import novo
    c, w, cont = novo(0)
    dpr = cont.devicePixelRatioF()
    cores = dict(zip(FRENTE, _paleta()))
    yield from _cena(c, [_lote(FRENTE, cores, 0)])
    base = yield from _imagem(c, CAM_FRENTE)
    ms = _mascaras(base, cores)
    pt_b = _ponto_em(ms[GB], dpr)

    c.definir_ocultos([GB])
    img_so_oculta = yield from _imagem(c, CAM_FRENTE)
    c.definir_transparencias({GB: 0.5})
    img_oculta_e_t = yield from _imagem(c, CAM_FRENTE)
    assert np.array_equal(img_oculta_e_t, img_so_oculta), "peca oculta e transparente apareceu"
    assert c.selecionar(*pt_b) != GB, "pick acertou peca oculta e transparente"

    res["ok"] = True
    c.parar()


def c_partida(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    a1, a2 = ((0, 0, 0), (1, 2, 2)), ((1, 0, 0), (2, 2, 2))

    yield from _cena(c, [_lote({GA: a1}, cores, 0)])
    img_a1 = yield from _imagem(c, CAM_SEP)
    ms_a1 = _mascaras(img_a1, {GA: cores[GA]})[GA]
    yield from _cena(c, [_lote({GA: a2}, cores, 0)])
    img_a2 = yield from _imagem(c, CAM_SEP)
    ms_a2 = _mascaras(img_a2, {GA: cores[GA]})[GA]

    lote_a1 = _lote({GA: a1}, cores, 0)
    lote_a2bc = _lote({GA: a2, GB: SEPARADAS[GB], GC: SEPARADAS[GC]}, cores, 1)
    yield from _cena(c, [lote_a1, lote_a2bc])
    base = yield from _imagem(c, CAM_SEP)

    c.definir_transparencias({GA: 0.5})
    img = yield from _imagem(c, CAM_SEP)
    fundo = np.broadcast_to(base[0, 0], img.shape)
    esp_a1 = _mistura_esperada(img_a1, fundo, 0.5)
    esp_a2 = _mistura_esperada(img_a2, fundo, 0.5)
    so1, so2 = ms_a1 & ~ms_a2, ms_a2 & ~ms_a1  # na faixa onde as duas partes se cobrem a mistura e dupla: fora da conferencia
    assert so1.sum() >= 50 and so2.sum() >= 50, "regua: partes quase sem pixels exclusivos"
    assert np.abs(img[so1].astype(float) - esp_a1[so1]).max() <= 5.0, "1a parte da peca partida nao ficou transparente"
    assert np.abs(img[so2].astype(float) - esp_a2[so2]).max() <= 5.0, "2a parte da peca partida nao ficou transparente"

    res["ok"] = True
    c.parar()


def c_painel(res):
    from PySide6.QtWidgets import QApplication
    from test_s04_viewport import captura, esperar

    from openbim_app.camera_3d import EstadoCamera
    from openbim_app.viewport.painel_3d import PainelViewport3D

    os.environ["OBIM_PASTA_CONFIG"] = tempfile.mkdtemp(prefix="n3b-cfg-")
    cores = dict(zip(SEPARADAS, _paleta()))
    p = PainelViewport3D()
    p.mostrar_dialogos = False
    p.resize(480, 400)
    p.show()
    assert p.motor_ativo() == "obimcore", f"regua: painel sem o motor nativo ({p.motor_ativo()})"
    p.adicionar_lote(_lote(SEPARADAS, cores))
    al, dist, az, el = CAM_SEP
    p.aplicar_camera(EstadoCamera(alvo=al, distancia=dist, azimute=az, elevacao=el, proporcao=480 / 400))
    assert (yield from esperar(lambda: p._cena.estatisticas()["triangulos_na_placa"] == 36, 8000))
    yield from _apresentar(p._cena)

    def foto():
        yield from _apresentar(p._cena)
        return captura(p._cena)[..., :3].copy()

    base = yield from foto()
    ms = _mascaras(base, cores)

    d = {GA: 0.5}
    p.definir_transparencias(d)
    d[GB] = 0.2  # copia do dict: nao pode afetar B
    img = yield from foto()
    assert not np.array_equal(img[ms[GA]], base[ms[GA]]), "painel: A nao ficou transparente"
    assert np.array_equal(img[~ms[GA]], base[~ms[GA]]), "painel: vizinhas ou fundo mudaram"

    p.definir_transparencias({})
    assert np.array_equal((yield from foto()), base), "painel: {} nao restaurou a imagem"

    p.definir_transparencias({GA: 0.5})
    yield from foto()
    p.limpar()
    p.adicionar_lote(_lote(SEPARADAS, cores))
    p.aplicar_camera(EstadoCamera(alvo=al, distancia=dist, azimute=az, elevacao=el, proporcao=480 / 400))
    assert (yield from esperar(lambda: p._cena.estatisticas()["triangulos_na_placa"] == 36, 8000))
    assert np.array_equal((yield from foto()), base), "painel: limpar() nao esvaziou as transparencias"

    res["ok"] = True
    p.fechar()
    p.close()
    QApplication.processEvents()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
