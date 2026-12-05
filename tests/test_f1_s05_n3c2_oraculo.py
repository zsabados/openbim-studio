# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S05-N3c-2: casos complementares de visibilidade/transparencia no `obimcore` (lote Opus 87).
Nao editar na implementacao (so a guarda).

Complementa `test_f1_s05_n3a_oraculo.py` e `test_f1_s05_n3b_oraculo.py` com os casos apontados na revisao Opus 87:
1. Duas alfas ao mesmo tempo: `definir_transparencias({GA: 0.3, GC: 0.6})` mistura cada peca com o SEU alfa.
2. Ordem inversa: transparente `{GB: 0.5}` depois oculta `[GB]` -> GB some (igual a so oculta).
3. Troca direta: `{GA: 0.5}` -> `{GB: 0.5}` sem `{}` no meio -> A volta opaca e B fica transparente (byte a byte).
4. Selecionar, esperar quadros, depois ocultar `[GA]` -> sem destaque nem contorno de A (igual a cena sem A).
5. Triangulos sem objeto (`preparar` aceita lote com sobra fora de `objetos` como `nao_partido`): ocultar outra peca
   nao pode fazer a sobra sumir.
6. Quantizacao de alfa em 1/255: `0.99999999` equivale a opaco (bytes iguais a `{}`); `1e-50` e `0.001` (< 0.5/255)
   levantam ValueError sem mudar o estado; `0.5` continua aceito.
7. Muitos alfas distintos (`k/255` para `k=1..254`, 254 pecas): nao quebra o desenho e peca opaca fica intacta.
8. Faixa torta (`primeiro_indice` ou `n_indices` nao multiplo de 3): recusado em `adicionar_lote` com ValueError,
   mantendo a cena intacta.
9. Destaque de peca transparente selecionada: comportamento atual fixado — pinta preenchimento de destaque cheio
   (pixel interno da peca vira a cor de destaque).

Guarda: `nativo` pula sem `obimcore` ou sem tela virtual (xvfb-run; Windows so no CI); com OBIM_S04_OBRIGATORIO=1
vira falha. `sem_tela` pula apenas sem `obimcore` (ou falha com OBIM_S04_OBRIGATORIO=1). Metodo novo ausente = FALHA.

Mutantes que este oraculo mata:
- slot de alfa sempre 0 -> test_duas_alfas_ao_mesmo_tempo
- tirar `ocultosv_` da chave de `dtransp` (transparente depois oculta reaparece) -> test_ordem_transparente_depois_oculta
- tirar `transpv_` da chave de `docultos` (troca direta sem `{}` deixa A transparente) -> test_troca_direta_transparencias
- tirar `ocultosv_` da chave de `dsel` (selecionada e depois oculta mantem destaque) -> test_selecionar_esperar_depois_ocultar
- triangulos fora de qualquer objeto somem quando ha ocultos -> test_triangulos_sem_objeto_nao_somem_ao_ocultar_outra
- alfa perto de 1.0 ou 0.0 nao quantizado em 1/255 (1e-50/0.001 aceito, 0.99999999 diferente de opaco) -> test_alfa_em_1_255
- tabela/slots de alfa quebram com muitos valores distintos (254 alfas) -> test_muitos_alfas_distintos
- `preparar` aceita objeto com `pi % 3 != 0` ou `ni % 3 != 0` -> test_faixa_torta_recusada_em_adicionar_lote
- destaque em peca transparente selecionada muda do preenchimento cheio -> test_destaque_peca_transparente_selecionada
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
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from obrigatorio import pular
from test_f1_s02_n9b_oraculo import (CAM_FRENTE, CAM_SEP, FRENTE, GA, GB, GC, SEPARADAS,
                                     _contorno, _cos, _destaque, _erodir, _lote, _mascaras, _paleta)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"


@pytest.fixture(scope="module")
def sem_tela():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: oraculo N3c-2 NAO FOI EXECUTADO !!!\n", CHAVE)


@pytest.fixture(scope="module")
def nativo(sem_tela):
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N3c-2 NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_duas_alfas_ao_mesmo_tempo(nativo):
    """Caso 1: {GA: 0.3, GC: 0.6} mistura cada peca com o seu proprio alfa (mata slot de alfa sempre 0)."""
    assert _caso("duas_alfas")["ok"]


def test_ordem_transparente_depois_oculta(nativo):
    """Caso 2: definir_transparencias({GB: 0.5}) e depois definir_ocultos([GB]) oculta GB por completo."""
    assert _caso("transp_depois_oculta")["ok"]


def test_troca_direta_transparencias(nativo):
    """Caso 3: {GA: 0.5} -> {GB: 0.5} sem {} no meio volta A opaca e deixa B transparente (byte a byte)."""
    assert _caso("troca_direta")["ok"]


def test_selecionar_esperar_depois_ocultar(nativo):
    """Caso 4: definir_selecao([GA]), esperar quadros e depois definir_ocultos([GA]) apaga destaque e contorno."""
    assert _caso("sel_depois_oculta")["ok"]


def test_triangulos_sem_objeto_nao_somem_ao_ocultar_outra(nativo):
    """Caso 5: lote com sobra de triangulos fora de objetos nao perde a sobra ao ocultar outra peca."""
    assert _caso("sobra")["ok"]


def test_alfa_em_1_255(nativo):
    """Caso 6: 0.99999999 equivale a opaco ({}); 1e-50 e 0.001 levantam ValueError sem mudar o estado; 0.5 aceito."""
    assert _caso("alfa_1_255")["ok"]


def test_muitos_alfas_distintos(nativo):
    """Caso 7: 254 pecas com alfas distintos k/255 (k=1..254) nao quebram o desenho e mantem opacas intactas."""
    assert _caso("muitos_alfas")["ok"]


def test_faixa_torta_recusada_em_adicionar_lote(sem_tela):
    """Caso 8: objeto com primeiro_indice ou n_indices nao multiplo de 3 e recusado com ValueError sem mudar cena."""
    import obimcore
    from PySide6.QtWidgets import QApplication
    from openbim_app.localidade import criar_aplicacao

    QApplication.instance() or criar_aplicacao([])
    cores = dict(zip(SEPARADAS, _paleta()))
    base = _lote(SEPARADAS, cores, 0)
    c = obimcore.Cena(True)
    c.adicionar_lote(base)
    st0 = c.estatisticas()

    for campo, valor in (("primeiro_indice", 1), ("n_indices", 5)):
        obs = base.objetos.copy()
        obs[0][campo] = valor
        torto = replace(base, objetos=obs)
        with pytest.raises(ValueError):
            c.adicionar_lote(torto)
        st = c.estatisticas()
        assert st["lotes"] == st0["lotes"], f"{campo}={valor} recusado alterou contagem de lotes"
        assert st["triangulos"] == st0["triangulos"], f"{campo}={valor} recusado alterou triangulos"


def test_destaque_peca_transparente_selecionada(nativo):
    """Caso 9: peca transparente selecionada recebe preenchimento de destaque cheio (cor de destaque no interior)."""
    assert _caso("destaque_transp")["ok"]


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


def c_duas_alfas(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)
    assert ms[GA].sum() >= 150 and ms[GB].sum() >= 150 and ms[GC].sum() >= 150, "regua: pecas quase invisiveis"

    fundo = np.broadcast_to(base[0, 0], base.shape)
    esp_a = _mistura_esperada(base, fundo, 0.3)
    esp_c = _mistura_esperada(base, fundo, 0.6)
    assert np.abs(esp_a[ms[GA]] - _mistura_esperada(base, fundo, 0.6)[ms[GA]]).mean() >= 15.0, "regua: alfas indistintos"
    assert np.abs(esp_c[ms[GC]] - _mistura_esperada(base, fundo, 0.3)[ms[GC]]).mean() >= 15.0, "regua: alfas indistintos"

    c.definir_transparencias({GA: 0.3, GC: 0.6})
    img = yield from _imagem(c, CAM_SEP)
    erro_a = np.abs(img[ms[GA]].astype(float) - esp_a[ms[GA]]).max()
    erro_c = np.abs(img[ms[GC]].astype(float) - esp_c[ms[GC]]).max()
    assert erro_a <= 5.0, f"GA com alfa 0.3 fora da tolerancia ({erro_a:.2f})"
    assert erro_c <= 5.0, f"GC com alfa 0.6 fora da tolerancia ({erro_c:.2f})"
    assert np.array_equal(img[ms[GB]], base[ms[GB]]), "GB opaca mudou com duas pecas transparentes"
    assert np.array_equal(img[~(ms[GA] | ms[GB] | ms[GC])], base[~(ms[GA] | ms[GB] | ms[GC])]), "fundo mudou"

    res["ok"] = True
    c.parar()


def c_transp_depois_oculta(res):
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

    c.definir_ocultos([])
    assert np.array_equal((yield from _imagem(c, CAM_FRENTE)), base), "regua: mostrar GB nao voltou base"

    c.definir_transparencias({GB: 0.5})
    img_t = yield from _imagem(c, CAM_FRENTE)
    assert not np.array_equal(img_t, base), "regua: GB nao ficou transparente"

    c.definir_ocultos([GB])
    img_t_depois_oculta = yield from _imagem(c, CAM_FRENTE)
    assert np.array_equal(img_t_depois_oculta, img_so_oculta), "GB transparente depois oculta difere de so oculta"
    assert c.selecionar(*pt_b) != GB, "pick acertou GB transparente depois oculta"

    res["ok"] = True
    c.parar()


def c_troca_direta(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)

    c.definir_transparencias({GB: 0.5})
    ref_b = yield from _captura_raw(c, CAM_SEP)

    c.definir_transparencias({})
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), base), "regua: {} nao restaurou"

    c.definir_transparencias({GA: 0.5})
    img_a = yield from _imagem(c, CAM_SEP)
    assert not np.array_equal(img_a[ms[GA]], base[ms[GA]]), "regua: A nao ficou transparente"

    c.definir_transparencias({GB: 0.5})  # troca direta sem {} no meio
    raw_b_direto = yield from _captura_raw(c, CAM_SEP)
    img_b_direto = yield from _imagem(c, CAM_SEP)
    assert raw_b_direto == ref_b, "troca direta {GA: 0.5} -> {GB: 0.5} difere byte a byte da referencia {GB: 0.5}"
    assert np.array_equal(img_b_direto[ms[GA]], base[ms[GA]]), "troca direta nao voltou A a opaca"
    assert not np.array_equal(img_b_direto[ms[GB]], base[ms[GB]]), "troca direta nao deixou B transparente"

    res["ok"] = True
    c.parar()


def c_sel_depois_oculta(res):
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
    base = yield from _imagem(c, CAM_SEP)

    c.definir_selecao([GA])
    img_sel = yield from _imagem(c, CAM_SEP)
    assert not np.array_equal(img_sel, base), "regua: selecao de A nao mudou a imagem"

    c.definir_ocultos([GA])
    img_oculta = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_oculta, img_sem_a), "A selecionada e depois oculta deixou destaque ou contorno"

    res["ok"] = True
    c.parar()


def c_sobra(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    lote_completo = _lote({GA: SEPARADAS[GA], GB: SEPARADAS[GB]}, cores, 0)
    # Remove GB da tabela de objetos, mantendo seus triangulos no buffer de indices (sobra aceita como nao_partido)
    lote_sobra = replace(lote_completo, objetos=lote_completo.objetos[:1])

    yield from _cena(c, [lote_sobra])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, {GA: cores[GA], GB: cores[GB]})
    assert ms[GA].sum() >= 150 and ms[GB].sum() >= 150, "regua: GA ou sobra GB quase invisivel"

    c.definir_ocultos([GA])
    img = yield from _imagem(c, CAM_SEP)
    assert not _mascaras(img, {GA: cores[GA]})[GA].any(), "GA oculta nao sumiu"
    assert np.array_equal(img[ms[GB]], base[ms[GB]]), "ocultar GA fez a sobra de triangulos sem objeto sumir"

    res["ok"] = True
    c.parar()


def c_alfa_1_255(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    base = yield from _imagem(c, CAM_SEP)
    raw_opaco = yield from _captura_raw(c, CAM_SEP)

    c.definir_transparencias({GA: 0.99999999})
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_opaco, "alfa 0.99999999 difere de opaco ({})"

    c.definir_transparencias({GA: 0.5})
    img_05 = yield from _imagem(c, CAM_SEP)
    assert not np.array_equal(img_05, base), "regua: alfa 0.5 nao mudou a imagem"

    for alfa in (1e-50, 0.001):
        _recusa(lambda a=alfa: c.definir_transparencias({GA: a}), f"alfa {alfa}")
        assert np.array_equal((yield from _imagem(c, CAM_SEP)), img_05), f"alfa {alfa} recusado mudou o estado"

    res["ok"] = True
    c.parar()


def c_muitos_alfas(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    pecas = {}
    cores_m = {GC: cores[GC]}
    pecas[GC] = SEPARADAS[GC]
    # 254 pecas pequenas em grade 16x16 na regiao de GA/GB para exercer todos os alfas k/255 (k=1..254)
    for k in range(1, 255):
        g = f"M{k:021d}"
        ix, iy = (k - 1) % 16, (k - 1) // 16
        x0, y0 = 0.0 + ix * 0.45, 0.0 + iy * 0.12
        pecas[g] = ((x0, y0, 0.0), (x0 + 0.35, y0 + 0.08, 0.8))
        cores_m[g] = cores[GA]

    yield from _cena(c, [_lote(pecas, cores_m, 0)])
    base = yield from _imagem(c, CAM_SEP)
    ms_gc = _mascaras(base, {GC: cores[GC]})[GC]
    assert ms_gc.sum() >= 150, "regua: peca opaca GC quase invisivel"

    transp = {f"M{k:021d}": k / 255.0 for k in range(1, 255)}
    c.definir_transparencias(transp)
    img = yield from _imagem(c, CAM_SEP)
    assert c.viva(), "cena caiu com 254 alfas distintos"
    assert img.shape == base.shape
    assert np.array_equal(img[ms_gc], base[ms_gc]), "peca opaca GC mudou com 254 alfas distintos"
    assert not np.array_equal(img[~ms_gc], base[~ms_gc]), "pecas transparentes nao mudaram"

    c.definir_transparencias({})
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), base), "{} nao restaurou apos 254 alfas"

    res["ok"] = True
    c.parar()


def c_destaque_transp(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    cd, cc, esp = _destaque()
    c.definir_estilo_destaque(tuple(float(x) for x in cd), tuple(float(x) for x in cc), int(esp))

    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])
    base = yield from _imagem(c, CAM_SEP)
    ms = _mascaras(base, cores)
    dentro = _erodir(ms[GA], esp + 2)
    assert dentro.sum() >= 50, "regua: interior de GA pequeno"

    c.definir_transparencias({GA: 0.4})
    img_t = yield from _imagem(c, CAM_SEP)
    c.definir_selecao([GA])
    img_t_sel = yield from _imagem(c, CAM_SEP)

    px = img_t_sel[dentro].astype(float)
    frac = float(np.mean(_cos(px, cd * 255) > _cos(px, cores[GA])))
    assert frac >= 0.70, f"peca transparente selecionada nao recebeu preenchimento de destaque ({frac:.0%})"
    cheio = float(np.mean(_cos(px, cd * 255) >= 0.98))
    assert cheio >= 0.90, f"interior da peca transparente selecionada nao virou cor de destaque cheia ({cheio:.0%})"

    from test_f1_s02_n9b_oraculo import _borda, _cobertura
    contorno = _contorno(img_t, img_t_sel, np.array(cc, float))
    cob = _cobertura(contorno, _borda(ms[GA]), esp)
    assert cob >= 0.80, f"contorno da peca transparente selecionada cobriu so {cob:.0%}"

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
