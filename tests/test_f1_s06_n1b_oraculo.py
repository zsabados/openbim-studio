# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S06-N1b: corte 3D nos 4 passes do destaque de selecao (opaco e transparente) no `obimcore`.

Nao editar na implementacao (so a guarda).

Comportamento exigido (spec F1-S06 secoes 1, 2 e 7 caso N1b):
- Peca selecionada (opaca) cortada:
  * preenchimento laranja apenas na parte mantida;
  * nenhum pixel laranja ou branco na regiao removida (alem da faixa do contorno na borda mantida);
  * contorno branco presente ao longo da borda cortada e da silhueta mantida.
- Peca selecionada transparente cortada (regra N6 da S05 + corte):
  * preenchimento laranja misturado com o fundo/peca de tras pelo alfa apenas na parte mantida;
  * nenhum pixel laranja ou branco na regiao removida (alem da faixa do contorno na borda mantida);
  * contorno branco presente ao longo da borda cortada e da silhueta mantida.
- Sem corte (nunca ligado, desligado com `[]` ou caixa que envolve toda a cena com folga):
  * nada muda, igual byte a byte contra referencia sem corte (tanto selecionada opaca quanto selecionada transparente).

Guarda: pula so sem `obimcore` ou sem tela virtual (`xvfb-run`; Windows so no CI); com `OBIM_S04_OBRIGATORIO=1`
vira falha. Cada caso grafico roda em subprocesso xvfb.

Mutantes que este oraculo mata:
- mascara sem corte (`pip_mask` em vez de `pip_mask_c`: contorno some na borda cortada)
  -> test_selecionada_opaca_cortada, test_selecionada_transparente_cortada
- contorno sem corte (`pip_ring` em vez de `pip_ring_c`: anel branco aparece na parte removida)
  -> test_selecionada_opaca_cortada, test_selecionada_transparente_cortada
- preenchimento sem corte (`pip_fill`/`pip_fill_t` em vez de `pip_fill_c`/`pip_fill_t_c`: laranja na parte removida)
  -> test_selecionada_opaca_cortada, test_selecionada_transparente_cortada
- variante com corte usada com corte desligado ou em caixa intacta -> test_sem_corte_nada_muda_byte_a_byte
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
from test_f1_s02_n9b_oraculo import (CAM_FRENTE, CAM_SEP, FRENTE, GA, GB, GC, SEPARADAS,
                                     _borda, _cobertura, _contorno, _cos, _destaque,
                                     _dilatar, _erodir, _lote, _mascaras, _paleta)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"
SOBREPOSTA = {GA: FRENTE[GB], GB: FRENTE[GA]}  # GA na frente de GB em CAM_FRENTE


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: corte no destaque (F1-S06-N1b) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N1b NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_selecionada_opaca_cortada(nativo):
    """Peca selecionada cortada: laranja so na parte mantida, nada na removida e contorno na borda cortada."""
    assert _caso("opaca_cortada")["ok"]


def test_selecionada_transparente_cortada(nativo):
    """Peca selecionada transparente cortada (N6): mistura so na mantida, nada na removida e contorno na borda."""
    assert _caso("transparente_cortada")["ok"]


def test_sem_corte_nada_muda_byte_a_byte(nativo):
    """Sem corte (nunca ligado, [] ou caixa com folga), selecionada opaca e transparente sao iguais byte a byte."""
    assert _caso("sem_corte")["ok"]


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


def _sem_laranja_nem_branco(img, mascara, cd, cc, contexto):
    px = img[mascara].astype(float)
    laranja = _cos(px, cd * 255) >= 0.90
    branco = np.abs(px - cc * 255).max(axis=1) <= 8
    assert not np.any(laranja), f"{contexto}: {int(laranja.sum())} pixels laranja na regiao removida"
    assert not np.any(branco), f"{contexto}: {int(branco.sum())} pixels brancos na regiao removida"


def c_opaca_cortada(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])

    img_intacta = yield from _imagem(c, CAM_SEP)
    so_intacta = _mascaras(img_intacta, cores)[GA]

    # Corta GA ao meio: mantem x >= 1.0, remove x < 1.0 (GB e GC ficam intactas)
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    base_cortada = yield from _imagem(c, CAM_SEP)
    ms_cortada = _mascaras(base_cortada, cores)
    so_mantida = ms_cortada[GA]
    dentro_mantida = _erodir(so_mantida, esp + 2)
    removida_longe = so_intacta & ~_dilatar(so_mantida, esp + 2)
    borda_corte = _borda(so_mantida) & _erodir(so_intacta, 1)
    assert dentro_mantida.sum() >= 50, "regua: interior mantido de GA insuficiente"
    assert removida_longe.sum() >= 50, "regua: regiao removida de GA insuficiente"
    assert borda_corte.sum() >= 15, "regua: borda cortada de GA insuficiente"

    c.definir_selecao([GA])
    img_sel_cortada = yield from _imagem(c, CAM_SEP)

    # 1. Laranja presente na parte mantida
    px_mantido = img_sel_cortada[dentro_mantida].astype(float)
    cheio = float(np.mean(_cos(px_mantido, cd * 255) >= 0.98))
    assert cheio >= 0.90, f"parte mantida da peca selecionada sem cor de destaque cheia ({cheio:.0%})"

    # 2. Nenhum pixel laranja ou branco na regiao removida (igual a base_cortada)
    _sem_laranja_nem_branco(img_sel_cortada, removida_longe, cd, cc, "peca opaca")
    assert np.array_equal(img_sel_cortada[removida_longe], base_cortada[removida_longe]), (
        "regiao removida da peca selecionada foi alterada pelo destaque ou contorno"
    )

    # 3. Contorno branco ao longo da borda cortada e da silhueta mantida
    contorno = _contorno(base_cortada, img_sel_cortada, cc)
    cob_corte = _cobertura(contorno, borda_corte, esp)
    assert cob_corte >= 0.80, f"contorno branco ausente na borda cortada (cobertura={cob_corte:.0%})"
    cob_total = _cobertura(contorno, _borda(so_mantida), esp)
    assert cob_total >= 0.80, f"contorno branco insuficiente na silhueta mantida (cobertura={cob_total:.0%})"

    # 4. Vizinhas intactas nao mudam
    assert np.array_equal(img_sel_cortada[ms_cortada[GB]], base_cortada[ms_cortada[GB]]), "GB alterada"
    assert np.array_equal(img_sel_cortada[ms_cortada[GC]], base_cortada[ms_cortada[GC]]), "GC alterada"

    res["ok"] = True
    c.parar()


def c_transparente_cortada(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SOBREPOSTA, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))
    yield from _cena(c, [_lote(SOBREPOSTA, cores, 0)])

    img_intacta = yield from _imagem(c, CAM_FRENTE)
    so_a_intacta = _mascaras(img_intacta, cores)[GA]

    # Corta GA (x in [2, 5]) ao meio em x=3.5: mantem x >= 3.5, remove x < 3.5
    c.definir_corte([(1.0, 0.0, 0.0, -3.5)])
    base_cortada = yield from _imagem(c, CAM_FRENTE)
    so_a_mantida = _mascaras(base_cortada, cores)[GA]

    # Referencias com corte ativo: GA opaca selecionada e cena sem GA
    c.definir_selecao([GA])
    img_opaca_sel_cort = yield from _imagem(c, CAM_FRENTE)

    c.definir_selecao([])
    c.definir_ocultos([GA])
    img_sem_a_cort = yield from _imagem(c, CAM_FRENTE)
    so_b_cort = _mascaras(img_sem_a_cort, {GB: cores[GB]})[GB]
    c.definir_ocultos([])

    dentro_mantida = _erodir(so_a_mantida, esp + 2)
    sobreposto_mantido = dentro_mantida & so_b_cort
    removida_longe = so_a_intacta & ~_dilatar(so_a_mantida, esp + 2)
    borda_corte = _borda(so_a_mantida) & _erodir(so_a_intacta, 1)
    assert sobreposto_mantido.sum() >= 30, f"regua: sobreposicao mantida insuficiente ({int(sobreposto_mantido.sum())})"
    assert removida_longe.sum() >= 50, "regua: regiao removida de GA insuficiente"
    assert borda_corte.sum() >= 15, "regua: borda cortada de GA insuficiente"

    # GA transparente (0.5) e selecionada sob o mesmo corte
    c.definir_transparencias({GA: 0.5})
    img_t_cort = yield from _imagem(c, CAM_FRENTE)
    c.definir_selecao([GA])
    img_t_sel_cort = yield from _imagem(c, CAM_FRENTE)

    # 1. Parte mantida misturada conforme N6 da S05 (alfa * destaque_opaco + (1 - alfa) * fundo_B)
    esp_mist = _mistura_esperada(img_opaca_sel_cort, img_sem_a_cort, 0.5)
    erro = float(np.abs(img_t_sel_cort[sobreposto_mantido].astype(float) - esp_mist[sobreposto_mantido]).max())
    assert erro <= 5.0, f"destaque transparente mantido fora da mistura esperada (max={erro:.2f})"
    dif_opaco = float(
        np.abs(img_t_sel_cort[sobreposto_mantido].astype(float) - img_opaca_sel_cort[sobreposto_mantido].astype(float))
        .max(axis=1)
        .mean()
    )
    assert dif_opaco >= 10.0, f"GB atras nao ficou visivel na parte mantida (dif={dif_opaco:.2f})"

    # 2. Nenhum pixel laranja ou branco na regiao removida (igual a img_sem_a_cort)
    _sem_laranja_nem_branco(img_t_sel_cort, removida_longe, cd, cc, "peca transparente")
    assert np.array_equal(img_t_sel_cort[removida_longe], img_sem_a_cort[removida_longe]), (
        "regiao removida da peca transparente selecionada foi alterada pelo destaque ou contorno"
    )

    # 3. Contorno branco ao longo da borda cortada e da silhueta mantida
    contorno = _contorno(img_t_cort, img_t_sel_cort, cc)
    cob_corte = _cobertura(contorno, borda_corte, esp)
    assert cob_corte >= 0.80, f"contorno branco ausente na borda cortada transparente (cobertura={cob_corte:.0%})"
    cob_total = _cobertura(contorno, _borda(so_a_mantida), esp)
    assert cob_total >= 0.80, f"contorno branco insuficiente na silhueta mantida transparente (cobertura={cob_total:.0%})"

    res["ok"] = True
    c.parar()


def c_sem_corte(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores_sep = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores_sep, 0)])
    c.definir_selecao([GA])

    raw_op_base = yield from _captura_raw(c, CAM_SEP)
    c.definir_corte([])
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_op_base, "definir_corte([]) mudou selecionada opaca"

    caixa_sep = [
        (1.0, 0.0, 0.0, 1.0),
        (-1.0, 0.0, 0.0, 13.0),
        (0.0, 1.0, 0.0, 1.0),
        (0.0, -1.0, 0.0, 3.0),
        (0.0, 0.0, 1.0, 1.0),
        (0.0, 0.0, -1.0, 3.0),
    ]
    c.definir_corte(caixa_sep)
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_op_base, "caixa intacta mudou selecionada opaca"

    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    assert (yield from _captura_raw(c, CAM_SEP)) != raw_op_base, "regua: corte em GA nao alterou selecionada opaca"
    c.definir_corte([])
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_op_base, "desligar corte nao restaurou selecionada opaca"

    # Tambem para selecionada transparente
    cores_sob = dict(zip(SOBREPOSTA, _paleta()))
    yield from _cena(c, [_lote(SOBREPOSTA, cores_sob, 0)])
    c.definir_transparencias({GA: 0.5})
    c.definir_selecao([GA])

    raw_tr_base = yield from _captura_raw(c, CAM_FRENTE)
    c.definir_corte([])
    assert (yield from _captura_raw(c, CAM_FRENTE)) == raw_tr_base, "definir_corte([]) mudou selecionada transparente"

    caixa_sob = [
        (1.0, 0.0, 0.0, 1.0),
        (-1.0, 0.0, 0.0, 6.0),
        (0.0, 1.0, 0.0, 1.0),
        (0.0, -1.0, 0.0, 9.0),
        (0.0, 0.0, 1.0, 1.0),
        (0.0, 0.0, -1.0, 5.0),
    ]
    c.definir_corte(caixa_sob)
    assert (yield from _captura_raw(c, CAM_FRENTE)) == raw_tr_base, "caixa intacta mudou selecionada transparente"

    c.definir_corte([(1.0, 0.0, 0.0, -3.5)])
    assert (yield from _captura_raw(c, CAM_FRENTE)) != raw_tr_base, "regua: corte em GA nao alterou selecionada transparente"
    c.definir_corte([])
    assert (yield from _captura_raw(c, CAM_FRENTE)) == raw_tr_base, "desligar corte nao restaurou selecionada transparente"

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
