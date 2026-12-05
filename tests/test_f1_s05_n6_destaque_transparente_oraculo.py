# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S05-N6: destaque de peca transparente selecionada no `obimcore`. Nao editar na implementacao (so a guarda).

Decisao do PO (05/12): peca TRANSPARENTE e SELECIONADA deve ser destacada em laranja TRANSPARENTE
(preenchimento de destaque misturado com o fundo pelo mesmo alfa da peca), mantendo o contorno branco.
Nota: o caso 9 (`test_destaque_peca_transparente_selecionada` / `destaque_transp`) foi removido de
`tests/test_f1_s05_n3c2_oraculo.py`, pois fixava o comportamento antigo de preenchimento cheio/opaco.

Casos (referencia gerada pelo proprio motor, sem constantes de cor; cada caso grafico em subprocesso xvfb):
1. Peca A transparente (alfa 0.5) selecionada na frente de peca B opaca: pixel interior de A (fora do contorno,
   onde A cobre B) = alfa * cor_do_destaque_opaco + (1 - alfa) * pixel_de_fundo (tolerancia <= 5.0 como no N3b),
   provando que B continua visivel atras (pixel != destaque opaco).
2. Mesma verificacao para alfas 0.25 e 0.75 (alfas diferentes produzem misturas diferentes).
3. Peca opaca selecionada: coerencia interna no proprio motor novo (preenchimento cheio com cor de
   destaque sombreada e bytes identicos entre sem transparencia, {} e alfa 1.0; nao compara com motor antigo).
4. Contorno branco mantido: pixels do contorno fora da peca iguais aos do contorno da peca opaca selecionada.
5. Selecionada transparente e depois oculta: sem destaque nem contorno (igual a cena sem A).
6. Ordem e troca:
   6a. Selecionar A e depois `definir_transparencias({GA: 0.5})` -> preenchimento misturado.
   6b. Transparente primeiro e depois selecionar A -> mesmo resultado misturado.
   6c. Voltar `definir_transparencias({})` com A ainda selecionada -> volta ao preenchimento cheio (bytes = caso 3).
7. Selecao de duas pecas (uma transparente e uma opaca): cada uma com o seu comportamento.
8. Vizinha transparente nao selecionada ao lado de selecionada opaca: sem destaque na vizinha; opaca = caso 3.
9. Selecao de duas pecas transparentes ao mesmo tempo com alfas diferentes (GA 0.25 e GB 0.75, separadas):
   cada uma bate com a mistura do seu proprio alfa (tolerancia <= 5.0).

Guarda: `nativo` pula sem `obimcore` ou sem tela virtual (xvfb-run; Windows so no CI); com OBIM_S04_OBRIGATORIO=1
vira falha. Metodo novo ausente = FALHA (nao pula).

Mutantes que este oraculo mata:
- preenchimento sempre cheio/opaco -> test_destaque_transparente_alfa_05, test_destaque_transparente_alfas_025_e_075,
  test_ordem_selecionar_depois_transparente, test_ordem_transparente_depois_selecionar
- alfa fixo -> test_destaque_transparente_alfas_025_e_075
- alfa trocado entre pecas -> test_selecao_duas_pecas_transparentes_alfas_diferentes, test_selecao_duas_pecas_transparente_e_opaca, test_vizinha_transparente_nao_selecionada
- contorno perdido -> test_contorno_branco_mantido
- destaque que ignora oculta -> test_selecionada_transparente_depois_oculta
- troca de transparencia que nao atualiza o destaque -> test_ordem_selecionar_depois_transparente,
  test_ordem_transparente_depois_selecionar, test_troca_voltar_opaca_com_selecao
- coerencia interna em peca opaca selecionada (referencia do proprio motor) -> test_peca_opaca_selecionada_regressao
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
from test_f1_s02_n9b_oraculo import (CAM_FRENTE, CAM_SEP, FRENTE, GA, GB, SEPARADAS,
                                     _borda, _cobertura, _contorno, _cos, _destaque,
                                     _erodir, _lote, _mascaras, _paleta)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"
SOBREPOSTA = {GA: FRENTE[GB], GB: FRENTE[GA]}  # GA na frente de GB em CAM_FRENTE


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: oraculo N6 NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N6 NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_destaque_transparente_alfa_05(nativo):
    """Caso 1: A transparente (0.5) selecionada na frente de B opaca mistura destaque com B atras."""
    assert _caso("alfa_05")["ok"]


def test_destaque_transparente_alfas_025_e_075(nativo):
    """Caso 2: alfas 0.25 e 0.75 misturam com B atras conforme o alfa e produzem imagens distintas."""
    assert _caso("alfas_distintos")["ok"]


def test_peca_opaca_selecionada_regressao(nativo):
    """Caso 3: peca opaca selecionada mantem preenchimento cheio e coerencia interna com a referencia do proprio motor."""
    assert _caso("opaca_regressao")["ok"]


def test_contorno_branco_mantido(nativo):
    """Caso 4: contorno branco fora da peca transparente selecionada igual ao da peca opaca selecionada."""
    assert _caso("contorno")["ok"]


def test_selecionada_transparente_depois_oculta(nativo):
    """Caso 5: peca selecionada e transparente depois oculta fica sem destaque nem contorno (igual sem A)."""
    assert _caso("transp_sel_oculta")["ok"]


def test_ordem_selecionar_depois_transparente(nativo):
    """Caso 6a: selecionar A primeiro e depois definir_transparencias({GA: 0.5}) resulta em destaque misturado."""
    assert _caso("ordem_sel_depois_transp")["ok"]


def test_ordem_transparente_depois_selecionar(nativo):
    """Caso 6b: definir_transparencias({GA: 0.5}) primeiro e depois selecionar A resulta no mesmo misturado."""
    assert _caso("ordem_transp_depois_sel")["ok"]


def test_troca_voltar_opaca_com_selecao(nativo):
    """Caso 6c: voltar definir_transparencias({}) com A ainda selecionada restaura os bytes do caso 3."""
    assert _caso("troca_voltar_opaca")["ok"]


def test_selecao_duas_pecas_transparente_e_opaca(nativo):
    """Caso 7: duas pecas selecionadas (uma transparente, uma opaca) recebem cada qual seu destaque."""
    assert _caso("duas_pecas")["ok"]


def test_vizinha_transparente_nao_selecionada(nativo):
    """Caso 8: vizinha transparente nao selecionada fica sem destaque; selecionada opaca igual ao caso 3."""
    assert _caso("vizinha_transp")["ok"]


def test_selecao_duas_pecas_transparentes_alfas_diferentes(nativo):
    """Caso 9: duas pecas transparentes selecionadas com alfas diferentes (0.25 e 0.75) usam cada qual seu alfa."""
    assert _caso("duas_pecas_transp_alfas")["ok"]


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


def _mistura_esperada(img_frente, img_atras, alfa):
    return alfa * img_frente.astype(float) + (1.0 - alfa) * img_atras.astype(float)


def _referencia_sobreposta(c):
    """Monta cena com GA na frente de GB e devolve referencias geradas pelo proprio motor."""
    cores = dict(zip(SOBREPOSTA, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))
    yield from _cena(c, [_lote(SOBREPOSTA, cores, 0)])

    base = yield from _imagem(c, CAM_FRENTE)
    ms = _mascaras(base, cores)
    so_a = ms[GA]
    assert so_a.sum() >= 150, "regua: peca A quase invisivel"

    c.definir_selecao([GA])
    raw_opaca_sel = yield from _captura_raw(c, CAM_FRENTE)
    img_opaca_sel = yield from _imagem(c, CAM_FRENTE)

    c.definir_selecao([])
    c.definir_ocultos([GA])
    img_sem_a = yield from _imagem(c, CAM_FRENTE)
    ms_sem_a = _mascaras(img_sem_a, {GB: cores[GB]})
    so_b = ms_sem_a[GB]
    c.definir_ocultos([])

    dentro_a = _erodir(so_a, esp + 2)
    sobreposto_int = dentro_a & so_b
    assert dentro_a.sum() >= 50, "regua: interior de A insuficiente"
    assert sobreposto_int.sum() >= 40, f"regua: sobreposicao interior A/B insuficiente ({int(sobreposto_int.sum())} px)"
    dif = np.abs(img_opaca_sel[sobreposto_int].astype(int) - img_sem_a[sobreposto_int].astype(int)).max(axis=1)
    assert dif.mean() >= 30, "regua: destaque opaco e fundo B pouco distintos"

    return {
        "cores": cores,
        "cd": cd,
        "cc": cc,
        "esp": esp,
        "base": base,
        "so_a": so_a,
        "dentro_a": dentro_a,
        "sobreposto_int": sobreposto_int,
        "raw_opaca_sel": raw_opaca_sel,
        "img_opaca_sel": img_opaca_sel,
        "img_sem_a": img_sem_a,
    }


def _verificar_mistura(img, ref, alfa):
    sob = ref["sobreposto_int"]
    esp = _mistura_esperada(ref["img_opaca_sel"], ref["img_sem_a"], alfa)
    erro = float(np.abs(img[sob].astype(float) - esp[sob]).max())
    assert erro <= 5.0, f"alfa {alfa}: mistura do destaque fora da tolerancia (max={erro:.2f})"
    dif_opaco = float(np.abs(img[sob].astype(float) - ref["img_opaca_sel"][sob].astype(float)).max(axis=1).mean())
    assert dif_opaco >= 10.0, f"alfa {alfa}: B atras nao ficou visivel (igual ao destaque opaco, dif={dif_opaco:.2f})"


def c_alfa_05(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    ref = yield from _referencia_sobreposta(c)

    c.definir_transparencias({GA: 0.5})
    c.definir_selecao([GA])
    img = yield from _imagem(c, CAM_FRENTE)
    _verificar_mistura(img, ref, 0.5)

    res["ok"] = True
    c.parar()


def c_alfas_distintos(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    ref = yield from _referencia_sobreposta(c)
    sob = ref["sobreposto_int"]

    c.definir_selecao([GA])
    imgs = {}
    for alfa in (0.25, 0.75):
        c.definir_transparencias({GA: alfa})
        imgs[alfa] = yield from _imagem(c, CAM_FRENTE)
        _verificar_mistura(imgs[alfa], ref, alfa)

    dif = float(np.abs(imgs[0.25][sob].astype(float) - imgs[0.75][sob].astype(float)).mean())
    assert dif >= 15.0, f"alfas 0.25 e 0.75 produziram misturas indistintas (dif={dif:.2f})"

    res["ok"] = True
    c.parar()


def c_opaca_regressao(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    ref = yield from _referencia_sobreposta(c)

    px = ref["img_opaca_sel"][ref["dentro_a"]].astype(float)
    cheio = float(np.mean(_cos(px, ref["cd"] * 255) >= 0.98))
    assert cheio >= 0.90, f"interior da peca opaca selecionada nao tem cor de destaque cheia ({cheio:.0%})"

    c.definir_selecao([GA])
    c.definir_transparencias({})
    assert (yield from _captura_raw(c, CAM_FRENTE)) == ref["raw_opaca_sel"], "definir_transparencias({}) alterou opaca selecionada"

    c.definir_transparencias({GA: 1.0})
    assert (yield from _captura_raw(c, CAM_FRENTE)) == ref["raw_opaca_sel"], "alfa 1.0 alterou opaca selecionada"

    res["ok"] = True
    c.parar()


def c_contorno(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    ref = yield from _referencia_sobreposta(c)
    so_a = ref["so_a"]
    cc = np.array(ref["cc"], float)

    contorno_opaco_fora = _contorno(ref["base"], ref["img_opaca_sel"], cc) & ~so_a
    assert contorno_opaco_fora.sum() >= 30, "regua: contorno opaco fora da peca insuficiente"

    c.definir_selecao([])
    c.definir_transparencias({GA: 0.5})
    img_t = yield from _imagem(c, CAM_FRENTE)

    c.definir_selecao([GA])
    img_t_sel = yield from _imagem(c, CAM_FRENTE)

    contorno_t = _contorno(img_t, img_t_sel, cc)
    cob = _cobertura(contorno_t, _borda(so_a), ref["esp"])
    assert cob >= 0.80, f"contorno branco da peca transparente cobriu so {cob:.0%}"
    assert np.array_equal(img_t_sel[contorno_opaco_fora], ref["img_opaca_sel"][contorno_opaco_fora]), (
        "contorno branco fora da peca transparente difere do contorno da peca opaca selecionada"
    )

    res["ok"] = True
    c.parar()


def c_transp_sel_oculta(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    ref = yield from _referencia_sobreposta(c)

    c.definir_selecao([GA])
    c.definir_transparencias({GA: 0.5})
    yield from _apresentar(c)

    c.definir_ocultos([GA])
    img_oculta = yield from _imagem(c, CAM_FRENTE)
    assert np.array_equal(img_oculta, ref["img_sem_a"]), (
        "peca selecionada e transparente depois oculta manteve destaque ou contorno"
    )

    res["ok"] = True
    c.parar()


def c_ordem_sel_depois_transp(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    ref = yield from _referencia_sobreposta(c)

    c.definir_selecao([GA])
    yield from _apresentar(c)
    c.definir_transparencias({GA: 0.5})
    img = yield from _imagem(c, CAM_FRENTE)
    _verificar_mistura(img, ref, 0.5)

    res["ok"] = True
    c.parar()


def c_ordem_transp_depois_sel(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    ref = yield from _referencia_sobreposta(c)

    c.definir_transparencias({GA: 0.5})
    yield from _apresentar(c)
    c.definir_selecao([GA])
    img = yield from _imagem(c, CAM_FRENTE)
    _verificar_mistura(img, ref, 0.5)

    res["ok"] = True
    c.parar()


def c_troca_voltar_opaca(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    ref = yield from _referencia_sobreposta(c)

    c.definir_selecao([GA])
    c.definir_transparencias({GA: 0.5})
    yield from _apresentar(c)

    c.definir_transparencias({})
    raw_volta = yield from _captura_raw(c, CAM_FRENTE)
    assert raw_volta == ref["raw_opaca_sel"], (
        "voltar definir_transparencias({}) com A selecionada nao restaurou bytes do caso 3"
    )

    res["ok"] = True
    c.parar()


def c_duas_pecas(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))

    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)
    dentro_a = _erodir(ms[GA], esp + 2)
    dentro_b = _erodir(ms[GB], esp + 2)
    assert dentro_a.sum() >= 50 and dentro_b.sum() >= 50, "regua: interior de GA ou GB pequeno"

    c.definir_selecao([GA, GB])
    img_ambas_opacas_sel = yield from _imagem(c, CAM_SEP)
    c.definir_selecao([])
    c.definir_ocultos([GA])
    img_sem_a = yield from _imagem(c, CAM_SEP)
    c.definir_ocultos([])

    c.definir_transparencias({GA: 0.5})
    c.definir_selecao([GA, GB])
    img = yield from _imagem(c, CAM_SEP)

    esp_a = _mistura_esperada(img_ambas_opacas_sel, img_sem_a, 0.5)
    erro_a = float(np.abs(img[dentro_a].astype(float) - esp_a[dentro_a]).max())
    assert erro_a <= 5.0, f"GA transparente selecionada fora da mistura esperada ({erro_a:.2f})"
    dif_a_opaco = float(np.abs(img[dentro_a].astype(float) - img_ambas_opacas_sel[dentro_a].astype(float)).mean())
    assert dif_a_opaco >= 10.0, f"GA transparente selecionada ficou igual a opaca selecionada (dif={dif_a_opaco:.2f})"
    assert np.array_equal(img[ms[GB]], img_ambas_opacas_sel[ms[GB]]), (
        "GB opaca selecionada mudou quando GA ficou transparente"
    )

    res["ok"] = True
    c.parar()


def c_vizinha_transp(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))

    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)

    c.definir_selecao([GA])
    img_ga_opaca_sel = yield from _imagem(c, CAM_SEP)
    c.definir_selecao([])

    c.definir_transparencias({GB: 0.5})
    img_gb_so_transp = yield from _imagem(c, CAM_SEP)

    c.definir_selecao([GA])
    img = yield from _imagem(c, CAM_SEP)

    assert np.array_equal(img[ms[GB]], img_gb_so_transp[ms[GB]]), "vizinha transparente nao selecionada recebeu destaque"
    assert np.array_equal(img[ms[GA]], img_ga_opaca_sel[ms[GA]]), "selecionada opaca mudou com vizinha transparente"

    res["ok"] = True
    c.parar()


def c_duas_pecas_transp_alfas(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))

    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)
    dentro_a = _erodir(ms[GA], esp + 2)
    dentro_b = _erodir(ms[GB], esp + 2)
    assert dentro_a.sum() >= 50 and dentro_b.sum() >= 50, "regua: interior de GA ou GB pequeno"

    c.definir_selecao([GA, GB])
    img_ambas_opacas_sel = yield from _imagem(c, CAM_SEP)
    c.definir_selecao([])
    c.definir_ocultos([GA, GB])
    img_sem_ambas = yield from _imagem(c, CAM_SEP)
    c.definir_ocultos([])

    c.definir_transparencias({GA: 0.25, GB: 0.75})
    c.definir_selecao([GA, GB])
    img = yield from _imagem(c, CAM_SEP)

    for nome, dentro, alfa in (("GA", dentro_a, 0.25), ("GB", dentro_b, 0.75)):
        esp_p = _mistura_esperada(img_ambas_opacas_sel, img_sem_ambas, alfa)
        erro = float(np.abs(img[dentro].astype(float) - esp_p[dentro]).max())
        assert erro <= 5.0, f"{nome} transparente (alfa {alfa}) fora da mistura esperada (max={erro:.2f})"
        dif_opaco = float(np.abs(img[dentro].astype(float) - img_ambas_opacas_sel[dentro].astype(float)).mean())
        assert dif_opaco >= 10.0, f"{nome} transparente (alfa {alfa}) igual a opaca selecionada (dif={dif_opaco:.2f})"

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
