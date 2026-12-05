# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S06-N3: linhas de sobreposicao no motor nativo `obimcore`. Nao editar na implementacao.

API exigida (nomes fixados aqui; ponte C++/Python `obimcore.Cena`):
- `Cena.definir_linhas(segmentos, cores)`:
  - `segmentos`: float `(N, 2, 3)` no espaco local; `cores`: float `(N, 3)` em `[0, 1]`.
  - Troca o conjunto atual; `N = 0` limpa as linhas.
  - Validacao atomica antes de alterar o estado (`ValueError` e NADA muda na cena nem na captura):
    forma errada, `N` divergente entre `segmentos` e `cores`, NaN/infinito, cor fora de `[0, 1]`, `N > 4096`.
- Desenho: depois de tudo, topologia de linhas, 1 pixel, SEM teste de profundidade (linha atras de peca opaca
  aparece por cima), SEM corte (linha na regiao cortada continua visivel), sem mistura.
- Nao entra no pick (`selecionar` e `ponto_em`) nem em `estatisticas()["triangulos_na_placa"]`.
- `N = 0` volta a captura byte a byte igual a sem linhas.
- `Cena.limpar()` zera as linhas. `Cena.perder_contexto()` mantem as linhas desenhadas apos recuperar o contexto.

Guarda: pula so sem o modulo `obimcore` (ou sem tela virtual: nunca na tela real); com OBIM_S04_OBRIGATORIO=1 vira
falha. Metodo novo ausente = FALHA (nao pula). Cada caso grafico roda em subprocesso xvfb.

Mutantes que este oraculo mata:
- validacao nao atomica ou aceita N > 4096 / NaN / inf / cor fora de [0, 1] / forma errada -> test_api_validacao_atomica_e_limites
- N=0 sem limpar ou definir_linhas acumula em vez de trocar -> test_n0_volta_byte_a_byte_e_troca
- linha com teste de profundidade (sumindo atras de peca opaca) -> test_linha_sem_profundidade_e_sem_corte
- linha com corte (sumindo na regiao cortada) -> test_linha_sem_profundidade_e_sem_corte
- linhas entram no pick (selecionar / ponto_em) -> test_pick_inalterado_com_linhas
- linhas perdidas na perda de contexto, limpar() nao zera ou triangulos_na_placa alterado -> test_limpar_perder_contexto_e_triangulos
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
from pathlib import Path

import numpy as np
import pytest
from obrigatorio import pular
from test_f1_s02_n9b_oraculo import CAM_SEP, GA, SEPARADAS, _erodir, _lote, _mascaras, _paleta

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"

CAM_ORTO = ((2.0, 1.0, 2.0), 10.0, -90.0, 0.0)
PECA_UNICA = {GA: ((0.0, 0.0, 0.0), (4.0, 2.0, 4.0))}


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: linhas de sobreposicao no motor nativo (F1-S06-N3) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N3 NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_api_validacao_atomica_e_limites(nativo):
    """Aceita N=0 e N=4096; rejeita forma errada, NaN/inf, cor fora de [0,1] e N>4096 atomicamente."""
    assert _caso("api")["ok"]


def test_n0_volta_byte_a_byte_e_troca(nativo):
    """definir_linhas troca o conjunto (nao acumula) e N=0 volta a captura byte a byte igual a sem linhas."""
    assert _caso("n0_troca")["ok"]


def test_linha_sem_profundidade_e_sem_corte(nativo):
    """Linha atras de peca opaca aparece por cima e linha na regiao cortada continua visivel."""
    assert _caso("profundidade_e_corte")["ok"]


def test_pick_inalterado_com_linhas(nativo):
    """selecionar e ponto_em ignoram completamente as linhas de sobreposicao."""
    assert _caso("pick")["ok"]


def test_limpar_perder_contexto_e_triangulos(nativo):
    """triangulos_na_placa nao muda, perder_contexto() mantem linhas e limpar() zera as linhas."""
    assert _caso("ciclo_vida")["ok"]


# ---------- auxiliares (rodam no subprocesso, sob tela virtual) ----------
def _apresentar(c, n=3):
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


def _segs(lista):
    return np.array(lista, dtype=np.float32).reshape((-1, 2, 3))


def _cors(lista):
    return np.array(lista, dtype=np.float32).reshape((-1, 3))


def _mascara_verde(img):
    r, g, b = img[..., 0].astype(int), img[..., 1].astype(int), img[..., 2].astype(int)
    return (g >= 180) & (r <= 40) & (b <= 40)


def _mascara_ciano(img):
    r, g, b = img[..., 0].astype(int), img[..., 1].astype(int), img[..., 2].astype(int)
    return (g >= 180) & (b >= 180) & (r <= 40)


# ---------- casos (rodam no subprocesso, sob tela virtual) ----------
def c_api(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = {GA: _paleta()[0]}
    yield from _cena(c, [_lote(PECA_UNICA, cores, 0)])

    raw_base = yield from _captura_raw(c, CAM_ORTO)

    # N=0 aceito
    c.definir_linhas(_segs([]), _cors([]))
    assert (yield from _captura_raw(c, CAM_ORTO)) == raw_base, "N=0 inicial alterou a captura"

    # Erros com conjunto vazio nao devem alterar a captura
    invalidos_base = [
        ("N > 4096", np.zeros((4097, 2, 3), np.float32), np.zeros((4097, 3), np.float32)),
        ("segmentos 2D", np.zeros((1, 6), np.float32), np.zeros((1, 3), np.float32)),
        ("segmentos (1, 3, 3)", np.zeros((1, 3, 3), np.float32), np.zeros((1, 3), np.float32)),
        ("cores (1, 4)", np.zeros((1, 2, 3), np.float32), np.zeros((1, 4), np.float32)),
        ("cores (1, 2)", np.zeros((1, 2, 3), np.float32), np.zeros((1, 2), np.float32)),
        ("N divergente", np.zeros((2, 2, 3), np.float32), np.zeros((1, 3), np.float32)),
        ("NaN em segmento", np.array([[[float("nan"), 0, 0], [1, 0, 0]]], np.float32), _cors([[1, 0, 0]])),
        ("infinito em segmento", np.array([[[0, float("inf"), 0], [1, 0, 0]]], np.float32), _cors([[1, 0, 0]])),
        ("-infinito em segmento", np.array([[[0, 0, float("-inf")], [1, 0, 0]]], np.float32), _cors([[1, 0, 0]])),
        ("NaN em cor", _segs([[[0, 0, 0], [1, 0, 0]]]), np.array([[float("nan"), 0, 0]], np.float32)),
        ("infinito em cor", _segs([[[0, 0, 0], [1, 0, 0]]]), np.array([[0, float("inf"), 0]], np.float32)),
        ("cor negativa", _segs([[[0, 0, 0], [1, 0, 0]]]), np.array([[-0.01, 0.5, 0.5]], np.float32)),
        ("cor > 1", _segs([[[0, 0, 0], [1, 0, 0]]]), np.array([[0.5, 1.01, 0.5]], np.float32)),
    ]
    for nome_caso, s_inv, c_inv in invalidos_base:
        _recusa(lambda s=s_inv, cr=c_inv: c.definir_linhas(s, cr), nome_caso)
        assert (yield from _captura_raw(c, CAM_ORTO)) == raw_base, f"{nome_caso} alterou captura vazia"

    # N=4096 (limite maximo exato) aceito
    seg_max = np.zeros((4096, 2, 3), np.float32)
    seg_max[:, 0, :] = (-2.0, -1.0, 2.0)
    seg_max[:, 1, :] = (6.0, -1.0, 2.0)
    cor_max = np.tile(np.array([[0.0, 1.0, 0.0]], np.float32), (4096, 1))
    c.definir_linhas(seg_max, cor_max)
    img_max = yield from _imagem(c, CAM_ORTO)
    assert _mascara_verde(img_max).sum() >= 10, "N=4096 nao desenhou a linha"

    # Define conjunto A conhecido e verifica atomicidade: erro apos conjunto valido mantem A intacto
    seg_a = _segs([[[-3.0, -1.0, 2.0], [7.0, -1.0, 2.0]]])
    cor_a = _cors([[0.0, 1.0, 0.0]])
    c.definir_linhas(seg_a, cor_a)
    img_a = yield from _imagem(c, CAM_ORTO)
    assert _mascara_verde(img_a).sum() >= 10, "regua: conjunto A nao desenhou"

    # Caso com primeiro segmento valido e segundo invalido (atomicidade)
    seg_misto = _segs([[[-3.0, -1.0, 1.0], [7.0, -1.0, 1.0]], [[-3.0, -1.0, 3.0], [7.0, -1.0, 3.0]]])
    cor_misto_err = _cors([[0.0, 0.0, 1.0], [0.0, 1.2, 0.0]])
    _recusa(lambda: c.definir_linhas(seg_misto, cor_misto_err), "valido seguido de cor > 1")
    assert np.array_equal((yield from _imagem(c, CAM_ORTO)), img_a), "validacao nao atomica apagou/alterou conjunto A"

    for nome_caso, s_inv, c_inv in invalidos_base:
        _recusa(lambda s=s_inv, cr=c_inv: c.definir_linhas(s, cr), f"{nome_caso} com A ativo")
        assert np.array_equal((yield from _imagem(c, CAM_ORTO)), img_a), f"{nome_caso} alterou conjunto A"

    res["ok"] = True
    c.parar()


def c_n0_troca(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = {GA: _paleta()[0]}
    yield from _cena(c, [_lote(PECA_UNICA, cores, 0)])

    raw_base = yield from _captura_raw(c, CAM_ORTO)

    # Conjunto A: linha verde em z = 2.8
    c.definir_linhas(_segs([[[-3.0, -1.0, 2.8], [7.0, -1.0, 2.8]]]), _cors([[0.0, 1.0, 0.0]]))
    assert (yield from _captura_raw(c, CAM_ORTO)) != raw_base, "regua: linha A nao alterou a imagem"
    img_a = yield from _imagem(c, CAM_ORTO)
    assert _mascara_verde(img_a).sum() >= 10, "regua: linha verde A ausente"

    # Troca para conjunto B: linha ciano em z = 1.2 (A deve sumir, B deve aparecer)
    c.definir_linhas(_segs([[[-3.0, -1.0, 1.2], [7.0, -1.0, 1.2]]]), _cors([[0.0, 1.0, 1.0]]))
    img_b = yield from _imagem(c, CAM_ORTO)
    assert _mascara_verde(img_b).sum() == 0, "linha A permaneceu apos trocar para B (acumulou em vez de trocar)"
    assert _mascara_ciano(img_b).sum() >= 10, "linha ciano B nao apareceu apos troca"

    # N=0 limpa e volta byte a byte
    c.definir_linhas(_segs([]), _cors([]))
    assert (yield from _captura_raw(c, CAM_ORTO)) == raw_base, "N=0 nao voltou a captura byte a byte"

    res["ok"] = True
    c.parar()


def c_profundidade_e_corte(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = {GA: _paleta()[0]}
    yield from _cena(c, [_lote(PECA_UNICA, cores, 0)])

    base = yield from _imagem(c, CAM_ORTO)
    ms = _mascaras(base, cores)
    interior = _erodir(ms[GA], 4)
    assert interior.sum() >= 100, "regua: interior de GA insuficiente"
    assert _mascara_verde(base)[interior].sum() == 0, "regua: peca opaca nao deve ter verde"

    # 1) Linha em y = 5.0 (ATRAS de GA que ocupa y in [0, 2]), passando pelo meio em z = 2.0
    c.definir_linhas(_segs([[[-3.0, 5.0, 2.0], [7.0, 5.0, 2.0]]]), _cors([[0.0, 1.0, 0.0]]))
    img_linha = yield from _imagem(c, CAM_ORTO)
    verdes = _mascara_verde(img_linha)
    assert verdes[interior].sum() >= 10, (
        "linha atras da peca opaca nao apareceu por cima (teste de profundidade ligado?)"
    )
    assert verdes[~ms[GA]].sum() >= 10, "regua: linha nao apareceu sobre o fundo fora da peca"

    # 2) Corte em x = 2.5: (1, 0, 0, -2.5) mantem x >= 2.5 e REMOVE x < 2.5 (metade esquerda de GA)
    col = np.arange(base.shape[1])[None, :]
    meio_x = base.shape[1] // 2
    regiao_removida = interior & (col < meio_x - 6)
    regiao_mantida = interior & (col > meio_x + 6)
    assert regiao_removida.sum() >= 25 and regiao_mantida.sum() >= 25, "regua: regioes esquerda/direita insuficientes"

    c.definir_corte([(1.0, 0.0, 0.0, -2.5)])
    img_cort = yield from _imagem(c, CAM_ORTO)
    verdes_cort = _mascara_verde(img_cort)
    assert verdes_cort[regiao_removida].sum() >= 10, (
        "linha desapareceu na regiao removida pelo corte (corte aplicado as linhas?)"
    )
    assert verdes_cort[regiao_mantida].sum() >= 10, "linha desapareceu na regiao mantida pelo corte"

    res["ok"] = True
    c.parar()


def c_pick(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    dpr = float(w.devicePixelRatio())
    cores = {GA: _paleta()[0]}
    yield from _cena(c, [_lote(PECA_UNICA, cores, 0)])

    base = yield from _imagem(c, CAM_ORTO)
    ms = _mascaras(base, cores)
    interior = _erodir(ms[GA], 4)
    fundo = _erodir(np.abs(base.astype(int) - base[0, 0].astype(int)).max(axis=2) <= 6, 4)

    # Coloca linhas na frente (y=-1) e atras (y=5) cobrindo centro de GA e o fundo ao redor
    segs = [
        [[-3.0, -1.0, 2.0], [7.0, -1.0, 2.0]],
        [[-3.0, 5.0, 1.5], [7.0, 5.0, 1.5]],
        [[2.0, -1.0, -1.0], [2.0, -1.0, 5.0]],
    ]
    cors = [[0.0, 1.0, 0.0]] * len(segs)
    c.definir_linhas(_segs(segs), _cors(cors))
    img_lin = yield from _imagem(c, CAM_ORTO)
    verdes = _mascara_verde(img_lin)

    sobre_peca = verdes & interior
    sobre_fundo = verdes & fundo
    assert sobre_peca.sum() >= 10 and sobre_fundo.sum() >= 10, "regua: pixels de linha insuficientes sobre peca e fundo"

    ys_f, xs_f = np.nonzero(sobre_fundo)
    for x, y in zip(xs_f[::3], ys_f[::3]):
        lx, ly = (float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr
        assert c.selecionar(lx, ly) is None, f"pick sobre linha no fundo ({x}, {y}) nao retornou None"
        assert c.ponto_em(lx, ly) is None, f"ponto_em sobre linha no fundo ({x}, {y}) nao retornou None"

    ys_p, xs_p = np.nonzero(sobre_peca)
    for x, y in zip(xs_p[::3], ys_p[::3]):
        lx, ly = (float(x) + 0.5) / dpr, (float(y) + 0.5) / dpr
        assert c.selecionar(lx, ly) == GA, f"pick sobre linha em cima de GA ({x}, {y}) nao retornou GA"
        pt = c.ponto_em(lx, ly)
        assert pt is not None, f"ponto_em sobre linha em cima de GA ({x}, {y}) retornou None"
        # Face frontal de GA fica em y = 0.0
        assert abs(pt[1] - 0.0) <= 1e-4 and -1e-4 <= pt[0] <= 4.0 + 1e-4 and -1e-4 <= pt[2] <= 4.0 + 1e-4, (
            f"ponto_em sobre linha em cima de GA ({x}, {y}) acertou fora da face frontal de GA: {pt}"
        )

    res["ok"] = True
    c.parar()


def c_ciclo_vida(res):
    from test_s04_viewport import esperar, novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    lote = _lote(SEPARADAS, cores, 0)
    yield from _cena(c, [lote])

    tri_base = c.estatisticas()["triangulos_na_placa"]
    raw_base = yield from _captura_raw(c, CAM_SEP)

    c.definir_linhas(_segs([[[-1.0, -1.0, 1.0], [13.0, -1.0, 1.0]]]), _cors([[0.0, 1.0, 0.0]]))
    assert c.estatisticas()["triangulos_na_placa"] == tri_base, "definir_linhas mudou triangulos_na_placa"
    img_linhas = yield from _imagem(c, CAM_SEP)
    assert (yield from _captura_raw(c, CAM_SEP)) != raw_base, "regua: definir_linhas nao alterou a imagem"

    # perder_contexto() mantem as linhas desenhadas
    n0 = c.estatisticas()["contextos"]
    c.perder_contexto()
    assert (yield from esperar(
        lambda: c.estatisticas()["contextos"] > n0 and c.estatisticas()["triangulos_na_placa"] == tri_base,
        12000,
    )), "regua: contexto nao recuperou"
    yield from _apresentar(c)
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), img_linhas), (
        "apos perder_contexto() as linhas nao continuaram desenhadas"
    )

    # limpar() zera as linhas
    c.limpar()
    yield from _cena(c, [lote])
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_base, "linhas vazaram apos limpar()"

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
