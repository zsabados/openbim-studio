# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S05-N3a: ocultar pecas no motor nativo `obimcore`. Nao editar na implementacao (so a guarda).

API exigida (nomes fixados aqui; ponte C++/Python e painel):
- `Cena.definir_ocultos(guids: list[str])`: TROCA o conjunto de pecas ocultas; lista vazia mostra tudo. GUID que nao
  esta em nenhum lote da cena (desconhecido, ou sumido com `limpar`) levanta ValueError e NADA muda (valida tudo antes).
  GUID repetido na lista: aceito. Aplica no proximo quadro (defasagem de 1 quadro aceita; os testes esperam 3).
- `Cena.limpar()` esvazia os ocultos (nao vazam entre cenas).
- Peca oculta: NAO e desenhada (no lugar aparece o fundo ou a peca que estava atras), NAO entra no pick
  (`selecionar(x, y)` no ponto dela devolve a peca de tras ou None) e, se estiver selecionada, nao recebe destaque
  nem contorno. Peca partida em varios lotes com o mesmo GUID: todas as partes somem.
- Pecas nao ocultas ficam IDENTICAS pixel a pixel as da imagem sem ocultos (mesma camera), exceto onde a oculta
  cobria algo (a peca de tras aparece).
- Sem ocultos: bytes da captura IGUAIS aos de antes da API nova (custo extra zero).
- `estatisticas()["triangulos_na_placa"]` nao muda ao ocultar (a malha fica na placa; so o desenho pula).
- `PainelViewport3D.definir_ocultos(guids)`: repassa a `Cena` (teste com GUID valido); sem motor `obimcore`, o metodo
  existe e guarda o conjunto sem erro.

Guarda: pula so sem o modulo `obimcore` (ou sem tela virtual: nunca na tela real); com OBIM_S04_OBRIGATORIO=1 vira
falha. Metodo novo ausente = FALHA (nao pula). Cada caso grafico roda em subprocesso xvfb (como `test_f1_s02_n9c_oraculo`).

Mutantes que este oraculo mata:
- so validacao sem desenho -> test_api_validacao_troca_limpar_e_custo, test_frente_oculta_revela_atras_e_pick
- pick ainda acerta peca oculta -> test_pick_ignora_oculta, test_frente_oculta_revela_atras_e_pick
- destaque/contorno ainda aparece em peca oculta selecionada -> test_oculta_selecionada_sem_destaque
- so a 1a parte da peca partida some -> test_peca_partida_em_varios_lotes
- ocultar muda `triangulos_na_placa` -> test_api_validacao_troca_limpar_e_custo
- `limpar()` sem esvaziar os ocultos -> test_api_validacao_troca_limpar_e_custo
- validacao nao atomica (muda estado antes do ValueError) -> test_api_validacao_troca_limpar_e_custo
- `definir_ocultos` soma em vez de trocar -> test_api_validacao_troca_limpar_e_custo
- imagem sem ocultos alterada ou mostrar de volta nao restaura bytes -> test_api_validacao_troca_limpar_e_custo
- `PainelViewport3D.definir_ocultos` ausente ou nao repassa a `Cena` -> test_painel_*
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
                                     _destaque, _falhas, _lote, _mascaras, _paleta)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: ocultar pecas no motor nativo (N3a) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N3a NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_api_validacao_troca_limpar_e_custo(nativo):
    """Casos 1, 3, 7 e 8: sem ocultos = bytes iguais, troca, repetido, ValueError atomico, vizinha intacta,
    triangulos_na_placa inalterado, mostrar de volta byte a byte e limpar sem vazar."""
    assert _caso("api")["ok"]


def test_frente_oculta_revela_atras_e_pick(nativo):
    """Casos 2 e 4: peca da frente oculta revela a de tras (identica a ela sozinha) e pick acerta a de tras."""
    assert _caso("frente")["ok"]


def test_pick_ignora_oculta(nativo):
    """Caso 4: selecionar(x, y) no ponto da peca oculta sem nada atras devolve None."""
    assert _caso("pick")["ok"]


def test_oculta_selecionada_sem_destaque(nativo):
    """Caso 5: peca oculta e selecionada nao recebe preenchimento nem contorno; ao mostrar de volta, destaque volta."""
    assert _caso("selecao")["ok"]


def test_peca_partida_em_varios_lotes(nativo):
    """Caso 6: peca partida em varios lotes com o mesmo GUID tem todas as partes ocultadas."""
    assert _caso("partida")["ok"]


def test_painel_definir_ocultos_sem_obimcore(tmp_path, monkeypatch):
    """Caso 9 (sem motor obimcore): PainelViewport3D.definir_ocultos existe e guarda o conjunto sem erro."""
    import shiboken6
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod_painel

    qapp = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n3a"))
    monkeypatch.setattr(mod_painel, "_nome_plataforma", lambda: "offscreen")
    p = mod_painel.PainelViewport3D()
    try:
        p.mostrar_dialogos = False
        assert p.motor_ativo() == "qrhi"
        assert hasattr(p, "definir_ocultos"), "PainelViewport3D precisa expor definir_ocultos(guids)"
        p.definir_ocultos([GA, GB])
        p.definir_ocultos((g for g in (GA,)))
        p.definir_ocultos([])
    finally:
        p.fechar()
        p.close()
        shiboken6.delete(p)
        qapp.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()


def test_painel_repassa_ocultos_ao_nativo(nativo):
    """Caso 9 (com motor obimcore): PainelViewport3D.definir_ocultos repassa a Cena e oculta/mostra a peca."""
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


def _preparar(c, pecas, grupos, cams, sozinhas=(GA,)):
    cores, so, bases = dict(zip(pecas, _paleta())), {}, []
    for g in sozinhas:
        yield from _cena(c, [_lote({g: pecas[g]}, {g: cores[g]})])
        so[g] = []
        for cam in cams:
            so[g].append(_mascaras((yield from _imagem(c, cam)), {g: cores[g]})[g])
    yield from _cena(c, [_lote({g: pecas[g] for g in grupo}, cores, i) for i, grupo in enumerate(grupos)])
    for k, cam in enumerate(cams):
        img = yield from _imagem(c, cam)
        assert np.array_equal(img, (yield from _imagem(c, cam))), "regua: duas capturas da mesma cena diferem"
        ms = _mascaras(img, cores)
        assert ms["resto"].sum() <= 0.02 * sum(int(ms[g].sum()) for g in pecas), "regua: base com pixels sem dono"
        for g in pecas:
            assert ms[g].sum() >= 150, f"regua: peca {g[0]} quase invisivel ({int(ms[g].sum())} px)"
        for g in sozinhas:
            assert (ms[g] & ~so[g][k]).sum() == 0 and so[g][k].sum() >= 150, "regua: silhueta sozinha nao bate"
        bases.append((img, ms))
    return cores, so, bases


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


def c_api(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    lote_a = _lote({GA: SEPARADAS[GA]}, cores, 0)
    lote_bc = _lote({GB: SEPARADAS[GB], GC: SEPARADAS[GC]}, cores, 1)
    yield from _cena(c, [lote_bc])
    img_sem_a = yield from _imagem(c, CAM_SEP)

    yield from _cena(c, [lote_a, lote_bc])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)
    assert ms[GA].sum() >= 150 and ms[GB].sum() >= 150 and ms[GC].sum() >= 150, "regua: pecas quase invisiveis"
    tri_base = c.estatisticas()["triangulos_na_placa"]
    raw_antes = yield from _captura_raw(c, CAM_SEP)

    c.definir_ocultos([])  # 1a chamada nova: falha com AttributeError enquanto a API nao existe
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_antes, "definir_ocultos([]) mudou os bytes da captura"

    c.definir_ocultos([GA])
    assert c.estatisticas()["triangulos_na_placa"] == tri_base, "ocultar mudou triangulos_na_placa"
    img_a_oculta = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_a_oculta, img_sem_a), "ocultar A difere da cena sem A (vizinhas ou fundo alterados)"
    assert np.array_equal(img_a_oculta[~ms[GA]], base[~ms[GA]]), "peca vizinha mudou ao ocultar A"
    img_a_oculta_cam2 = yield from _imagem(c, CAM_SEP2)
    assert np.array_equal(_mascaras(img_a_oculta_cam2, cores)[GA], False), "A reapareceu ao mudar a camera"

    c.definir_ocultos([GB])  # troca, nao soma: A volta e B some
    img_b_oculta = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_b_oculta[ms[GA]], base[ms[GA]]), "trocar ocultos para [GB] nao mostrou A de volta"
    assert np.array_equal(img_b_oculta[ms[GB]], np.broadcast_to(base[0, 0], img_b_oculta[ms[GB]].shape)), "B nao sumiu"

    c.definir_ocultos([GB, GB])  # GUID repetido: aceito, mesmo efeito
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), img_b_oculta), "[GB, GB] desenhou diferente de [GB]"

    _recusa(lambda: c.definir_ocultos([GA, "Z" * 22]), "GUID desconhecido")
    _recusa(lambda: c.definir_ocultos(["curto"]), "GUID invalido")
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), img_b_oculta), "definir_ocultos recusada mudou o estado"

    c.definir_ocultos([])
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_antes, "mostrar de volta nao voltou a captura byte a byte"
    assert c.estatisticas()["triangulos_na_placa"] == tri_base, "mostrar de volta mudou triangulos_na_placa"

    c.definir_ocultos([GA, GC])
    yield from _apresentar(c)
    yield from _cena(c, [lote_a, lote_bc])  # limpar() esvazia os ocultos: mesma cena de volta sem nada oculto
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_antes, "ocultos vazaram pelo limpar()"

    yield from _cena(c, [lote_bc])  # GA sumiu com limpar()
    _recusa(lambda: c.definir_ocultos([GA]), "GUID de cena anterior (sumiu com limpar)")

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
    assert so_a.sum() >= 150, "regua: A sozinha quase invisivel"

    yield from _cena(c, [_lote(FRENTE, cores, 0)])
    base = yield from _imagem(c, CAM_FRENTE)
    ms = _mascaras(base, cores)
    sobreposto = so_a & ms[GB]
    assert sobreposto.sum() >= 50, f"regua: B nao cobre A suficientemente ({int(sobreposto.sum())} px)"

    pt = _ponto_em(sobreposto, dpr)
    assert c.selecionar(*pt) == GB, "regua: pick sem ocultos deveria acertar B (na frente)"

    c.definir_ocultos([GB])
    img_sem_b = yield from _imagem(c, CAM_FRENTE)
    assert np.array_equal(img_sem_b, img_so_a), "ocultar B na frente nao revelou A identica a A sozinha"
    assert c.selecionar(*pt) == GA, "pick no ponto de B oculta deveria acertar A atras"

    res["ok"] = True
    c.parar()


def c_pick(res):
    from test_s04_viewport import novo
    c, w, cont = novo(0)
    dpr = cont.devicePixelRatioF()
    cores, _, [(base, ms)] = yield from _preparar(c, SEPARADAS, [(GA,), (GB, GC)], (CAM_SEP,))
    pt_a = _ponto_em(ms[GA], dpr)
    pt_b = _ponto_em(ms[GB], dpr)

    assert c.selecionar(*pt_a) == GA and c.selecionar(*pt_b) == GB, "regua: pick base falhou"
    c.definir_ocultos([GA])
    yield from _apresentar(c)
    assert c.selecionar(*pt_a) is None, "pick em peca oculta sem nada atras deve devolver None"
    assert c.selecionar(*pt_b) == GB, "pick em peca visivel falhou com outra oculta"

    c.definir_ocultos([])
    yield from _apresentar(c)
    assert c.selecionar(*pt_a) == GA, "pick nao voltou a acertar A apos mostrar de volta"

    res["ok"] = True
    c.parar()


def c_selecao(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))

    lote_a = _lote({GA: SEPARADAS[GA]}, cores, 0)
    lote_bc = _lote({GB: SEPARADAS[GB], GC: SEPARADAS[GC]}, cores, 1)
    yield from _cena(c, [lote_bc])
    img_sem_a = yield from _imagem(c, CAM_SEP)

    yield from _cena(c, [lote_a, lote_bc])
    cores, so, [(base, ms)] = yield from _preparar(c, SEPARADAS, [(GA,), (GB, GC)], (CAM_SEP,), sozinhas=(GA, GB))

    c.definir_selecao([GA])
    c.definir_ocultos([GA])
    img_a_oculta_sel = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_a_oculta_sel, img_sem_a), "peca oculta e selecionada desenhou destaque ou contorno"

    c.definir_selecao([GB])
    img_so_b_sel = yield from _imagem(c, CAM_SEP)
    c.definir_selecao([GA, GB])
    img_ab_sel_a_oculta = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_ab_sel_a_oculta, img_so_b_sel), "A oculta interferiu no destaque de B visivel"

    c.definir_ocultos([])
    img_ambas = yield from _imagem(c, CAM_SEP)
    sel = [(g[0], so[g][0], ms[g], cores[g]) for g in (GA, GB)]
    assert (f := _falhas(base, img_ambas, sel, np.array(cd, float), np.array(cc, float), int(esp))) == [], (
        f"ao mostrar A de volta mantendo selecao, destaque falhou: {f}"
    )

    res["ok"] = True
    c.parar()


def c_partida(res):
    from test_s04_viewport import novo
    c, w, cont = novo(0)
    dpr = cont.devicePixelRatioF()
    cores = dict(zip(SEPARADAS, _paleta()))
    a1, a2 = ((0, 0, 0), (1, 2, 2)), ((1, 0, 0), (2, 2, 2))

    yield from _cena(c, [_lote({GA: a1}, cores, 0)])
    ms_a1 = _mascaras((yield from _imagem(c, CAM_SEP)), {GA: cores[GA]})[GA]
    yield from _cena(c, [_lote({GA: a2}, cores, 0)])
    ms_a2 = _mascaras((yield from _imagem(c, CAM_SEP)), {GA: cores[GA]})[GA]
    pt_a1, pt_a2 = _ponto_em(ms_a1, dpr), _ponto_em(ms_a2, dpr)

    lote_bc = _lote({GB: SEPARADAS[GB], GC: SEPARADAS[GC]}, cores, 1)
    yield from _cena(c, [lote_bc])
    img_sem_a = yield from _imagem(c, CAM_SEP)

    yield from _cena(c, [_lote({GA: a1}, cores, 0), _lote({GA: a2, GB: SEPARADAS[GB], GC: SEPARADAS[GC]}, cores, 1)])
    yield from _apresentar(c)
    assert c.selecionar(*pt_a1) == GA and c.selecionar(*pt_a2) == GA, "regua: pick nas duas partes falhou"

    c.definir_ocultos([GA])
    img = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img, img_sem_a), "peca partida em 2 lotes nao teve todas as partes ocultadas"
    assert c.selecionar(*pt_a1) is None and c.selecionar(*pt_a2) is None, "pick acertou parte de peca partida oculta"

    res["ok"] = True
    c.parar()


def c_painel(res):
    from PySide6.QtWidgets import QApplication
    from test_s04_viewport import captura, esperar

    from openbim_app.camera_3d import EstadoCamera
    from openbim_app.viewport.painel_3d import PainelViewport3D

    os.environ["OBIM_PASTA_CONFIG"] = tempfile.mkdtemp(prefix="n3a-cfg-")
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

    p.definir_ocultos([GA])
    img = yield from foto()
    assert np.array_equal(img[ms[GA]], np.broadcast_to(base[0, 0], img[ms[GA]].shape)), "painel: A nao sumiu"
    assert np.array_equal(img[~ms[GA]], base[~ms[GA]]), "painel: vizinhas mudaram"

    p.definir_ocultos([])
    assert np.array_equal((yield from foto()), base), "painel: mostrar de volta nao restaurou a imagem"

    res["ok"] = True
    p.fechar()
    p.close()
    QApplication.processEvents()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
