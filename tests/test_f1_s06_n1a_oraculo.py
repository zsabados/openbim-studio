# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S06-N1a: planos de corte 3D na placa no motor nativo `obimcore`. Nao editar na implementacao (so a guarda).

API exigida (nomes fixados aqui; ponte C++/Python `obimcore.Cena`):
- `Cena.definir_corte(planos)`: `planos` = sequencia de ate 6 itens `(nx, ny, nz, d)` em float (espaco local).
  TROCA o conjunto. Ponto `p` e mantido quando `nx*px + ny*py + nz*pz + d >= 0` para TODOS os planos.
  Valida tudo antes (`ValueError` e NADA muda: nem estado de `corte()` nem imagem): mais de 6 planos, item sem 4
  numeros, NaN, infinito, ou normal de comprimento < 1e-9. A normal e normalizada no C++ (e `d` dividido pelo mesmo
  comprimento). `[]` desliga o corte.
- `Cena.corte() -> list[tuple[float, float, float, float]]`: devolve a lista atual ja normalizada (`[]` se desligado).
- Custo zero: corte desligado (nunca ligado ou apos `[]`) e caixa que envolve toda a cena com folga (8 cantos da caixa
  da cena satisfazem todos os planos) produzem captura IGUAL byte a byte a sem corte.
- Passes: o corte vale no passe opaco (sem tampa; face interna visivel porque o passe opaco nao descarta faces de
  tras; fragmento descartado nao escreve profundidade e revela pecas atras) e no passe transparente (parte mantida
  misturada com a mesma formula da S05-N3b, parte removida ausente). Peca oculta continua oculta mesmo no lado
  mantido pelo corte.
- `Cena.limpar()` desliga o corte (`corte() == []`). `Cena.perder_contexto()` mantem o corte.
- `estatisticas()["triangulos_na_placa"]` nao muda com o corte.

Guarda: pula so sem o modulo `obimcore` (ou sem tela virtual: nunca na tela real); com OBIM_S04_OBRIGATORIO=1 vira
falha. Metodo novo ausente = FALHA (nao pula). Cada caso grafico roda em subprocesso xvfb.

Mutantes que este oraculo mata:
- validacao nao atomica, erro != ValueError ou normal sem normalizar -> test_api_validacao_normalizacao_e_troca
- variante com corte usada com corte desligado ou em caixa intacta -> test_custo_zero_byte_a_byte
- lado invertido, sinal de d invertido ou plano inativo sempre descarta -> test_convencao_do_lado_e_corte_ao_meio
- fragmento descartado escreve profundidade (esconde peca atras) -> test_convencao_do_lado_e_corte_ao_meio
- passe opaco descarta faces de tras (parede cortada mostra fundo) -> test_parede_com_face_interna
- corte ressuscita peca oculta -> test_oculta_com_corte
- corte so no passe opaco (esquece transparente) -> test_transparente_cortada
- limpar() sem desligar, perder_contexto() apaga corte ou triangulos_na_placa alterado -> test_limpar_perder_contexto_e_triangulos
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
                                     _cos, _erodir, _lote, _mascaras, _paleta)

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"


@pytest.fixture(scope="module")
def nativo():
    if importlib.util.find_spec("obimcore") is None:
        pular("\n!!! obimcore ausente: corte 3D no motor nativo (F1-S06-N1a) NAO FOI EXECUTADO !!!\n", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("\n!!! sem tela virtual (xvfb-run; Windows so no CI): N1a NAO EXECUTADO (nunca tela real) !!!\n", CHAVE)


def _caso(nome, *args, extra=()):
    from test_s04_viewport import caso
    return caso(nome, *args, alvo=ESTE, extra=extra)


# ---------- testes (processo do pytest) ----------
def test_api_validacao_normalizacao_e_troca(nativo):
    """[] aceito, normalizacao unitaria em corte(), troca de conjunto, ate 6 planos e ValueError atomico."""
    assert _caso("api")["ok"]


def test_custo_zero_byte_a_byte(nativo):
    """Corte nunca ligado, desligado com [] e caixa envolvendo tudo com folga dao captura igual byte a byte."""
    assert _caso("custo_zero")["ok"]


def test_convencao_do_lado_e_corte_ao_meio(nativo):
    """(1,0,0,-x0) mantem x >= x0; lado mantido igual pixel a pixel; lado removido revela fundo ou peca atras."""
    assert _caso("corte_meio")["ok"]


def test_parede_com_face_interna(nativo):
    """Parede cortada de frente fica aberta (sem tampa) e exibe a face interna com a cor da peca, nao fundo."""
    assert _caso("parede")["ok"]


def test_oculta_com_corte(nativo):
    """Peca oculta continua oculta quando o corte e ligado."""
    assert _caso("oculta")["ok"]


def test_transparente_cortada(nativo):
    """Peca transparente cortada mistura na parte mantida (formula N3b) e some na parte removida."""
    assert _caso("transparente")["ok"]


def test_limpar_perder_contexto_e_triangulos(nativo):
    """limpar() desliga o corte, perder_contexto() mantem o corte e triangulos_na_placa permanece igual."""
    assert _caso("ciclo_vida")["ok"]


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


def _faixas_x(mascara, frac_esq=0.35, frac_dir=0.65):
    """Divide os pixels da mascara em faixa esquerda e faixa direita ao longo da largura da imagem."""
    ys, xs = np.nonzero(mascara)
    assert len(ys) >= 100, f"regua: mascara insuficiente para dividir em faixas ({len(ys)} px)"
    x0, x1 = int(xs.min()), int(xs.max())
    span = x1 - x0
    assert span >= 10, f"regua: largura insuficiente ({span} px)"
    col = np.arange(mascara.shape[1])[None, :]
    esq = mascara & (col <= x0 + frac_esq * span)
    dir_ = mascara & (col >= x0 + frac_dir * span)
    assert esq.sum() >= 25 and dir_.sum() >= 25, "regua: faixas esquerda/direita insuficientes"
    return esq, dir_


def _mistura_esperada(img_frente, img_atras, alfa):
    return alfa * img_frente.astype(float) + (1.0 - alfa) * img_atras.astype(float)


def c_api(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])

    assert c.corte() == [], "estado inicial de corte() deve ser []"
    c.definir_corte([])
    assert c.corte() == [], "definir_corte([]) deve manter corte() == []"

    c.definir_corte([(2.0, 0.0, 0.0, -2.0)])
    pl = c.corte()
    assert len(pl) == 1 and np.allclose(pl[0], (1.0, 0.0, 0.0, -1.0), atol=1e-6), f"normalizacao errada: {pl}"

    c.definir_corte([(3.0, 4.0, 0.0, -10.0), (0.0, -2.0, 0.0, 4.0)])
    pl2 = c.corte()
    assert len(pl2) == 2
    assert np.allclose(pl2[0], (0.6, 0.8, 0.0, -2.0), atol=1e-6), f"normalizacao obliqua errada: {pl2[0]}"
    assert np.allclose(pl2[1], (0.0, -1.0, 0.0, 2.0), atol=1e-6), f"normalizacao negativa errada: {pl2[1]}"

    seis = [(1, 0, 0, 1), (-1, 0, 0, 13), (0, 1, 0, 1), (0, -1, 0, 3), (0, 0, 1, 1), (0, 0, -1, 3)]
    c.definir_corte(seis)
    assert len(c.corte()) == 6, "deveria aceitar 6 planos"

    # Troca (nao acumula) e prepara estado conhecido para testar atomicidade
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    corte_antes = list(c.corte())
    assert len(corte_antes) == 1
    img_antes = yield from _imagem(c, CAM_SEP)

    invalidos = [
        ("7 planos", [(1.0, 0.0, 0.0, 0.0)] * 7),
        ("item com 3 numeros", [(1.0, 0.0, 0.0)]),
        ("item com 5 numeros", [(1.0, 0.0, 0.0, 0.0, 0.0)]),
        ("NaN na normal", [(float("nan"), 0.0, 0.0, 0.0)]),
        ("NaN em d", [(1.0, 0.0, 0.0, float("nan"))]),
        ("infinito positivo", [(float("inf"), 0.0, 0.0, 0.0)]),
        ("infinito negativo em d", [(1.0, 0.0, 0.0, float("-inf"))]),
        ("normal zero", [(0.0, 0.0, 0.0, 1.0)]),
        ("normal menor que 1e-9", [(1e-12, 0.0, 0.0, 1.0)]),
        ("valido seguido de invalido (atomicidade)", [(1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0)]),
    ]
    for nome_caso, arg in invalidos:
        _recusa(lambda a=arg: c.definir_corte(a), nome_caso)
        assert c.corte() == corte_antes, f"{nome_caso} recusado alterou corte()"
        assert np.array_equal((yield from _imagem(c, CAM_SEP)), img_antes), f"{nome_caso} recusado alterou a captura"

    res["ok"] = True
    c.parar()


def c_custo_zero(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])

    raw_base = yield from _captura_raw(c, CAM_SEP)

    c.definir_corte([])
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_base, "definir_corte([]) alterou bytes da captura"

    # Controle: corte ativo que corta GA muda a captura
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    assert (yield from _captura_raw(c, CAM_SEP)) != raw_base, "regua: corte em GA nao alterou a imagem"

    # Desligar depois de ligado volta byte a byte
    c.definir_corte([])
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_base, "desligar corte nao voltou byte a byte"

    # Caixa envolvendo toda a cena SEPARADAS ([0..12, 0..2, 0..2]) com folga: 8 cantos satisfazem todos os planos
    caixa_folga = [
        (1.0, 0.0, 0.0, 1.0),
        (-1.0, 0.0, 0.0, 13.0),
        (0.0, 1.0, 0.0, 1.0),
        (0.0, -1.0, 0.0, 3.0),
        (0.0, 0.0, 1.0, 1.0),
        (0.0, 0.0, -1.0, 3.0),
    ]
    c.definir_corte(caixa_folga)
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_base, (
        "caixa que envolve toda a cena com folga deveria manter captura igual byte a byte"
    )

    res["ok"] = True
    c.parar()


def c_corte_meio(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)

    # 1) Convencao do lado em SEPARADAS: GA em [0,2], CAM_SEP olha de -Y para +Y (+X a direita)
    cores_sep = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores_sep, 0)])
    base_sep = yield from _imagem(c, CAM_SEP)
    fundo = base_sep[0, 0]
    ms_sep = _mascaras(base_sep, cores_sep)
    esq_a, dir_a = _faixas_x(ms_sep[GA])

    # (1, 0, 0, -1.0) mantem x >= 1.0: esquerda de GA some (fundo), direita de GA e GB/GC ficam iguais
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    img_dir = yield from _imagem(c, CAM_SEP)
    assert np.all(img_dir[esq_a] == fundo), "lado esquerdo (x < 1.0) de GA deveria ter sido removido"
    assert np.array_equal(img_dir[dir_a], base_sep[dir_a]), "lado direito (x >= 1.0) de GA deveria ser igual pixel a pixel"
    assert np.array_equal(img_dir[ms_sep[GB]], base_sep[ms_sep[GB]]), "GB intacta nao deveria mudar"
    assert np.array_equal(img_dir[ms_sep[GC]], base_sep[ms_sep[GC]]), "GC intacta nao deveria mudar"

    # (-1, 0, 0, 1.0) mantem x <= 1.0: esquerda de GA fica, direita de GA e GB/GC somem
    c.definir_corte([(-1.0, 0.0, 0.0, 1.0)])
    img_esq = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_esq[esq_a], base_sep[esq_a]), "lado esquerdo (x <= 1.0) de GA deveria ficar igual"
    assert np.all(img_esq[dir_a] == fundo), "lado direito (x > 1.0) de GA deveria ter sido removido"
    assert np.all(img_esq[ms_sep[GB]] == fundo), "GB (x >= 5) deveria ter sido removida"

    # 2) Corte em peca da frente revela peca de tras (fragmento descartado nao escreve profundidade)
    cores_fr = dict(zip(FRENTE, _paleta()))
    yield from _cena(c, [_lote({GA: FRENTE[GA]}, cores_fr, 0)])
    img_so_a = yield from _imagem(c, CAM_FRENTE)
    so_a = _mascaras(img_so_a, {GA: cores_fr[GA]})[GA]
    fundo_fr = img_so_a[0, 0]

    yield from _cena(c, [_lote(FRENTE, cores_fr, 0)])
    base_fr = yield from _imagem(c, CAM_FRENTE)
    ms_fr = _mascaras(base_fr, cores_fr)
    sobreposto = so_a & ms_fr[GB]
    col = np.arange(base_fr.shape[1])[None, :]
    meio_x = base_fr.shape[1] // 2
    sob_esq = sobreposto & (col < meio_x - 4)
    sob_dir = sobreposto & (col > meio_x + 4)
    assert sob_esq.sum() >= 25 and sob_dir.sum() >= 25, "regua: faixas sobrepostas insuficientes"

    # GB ocupa y in [0, 2] e GA ocupa y in [4, 8]; plano (0, 1, 0, -2.5) corta so GB e mantem GA inteira
    c.definir_corte([(0.0, 1.0, 0.0, -2.5)])
    img_sem_b = yield from _imagem(c, CAM_FRENTE)
    assert np.array_equal(img_sem_b[sobreposto], img_so_a[sobreposto]), (
        "parte removida da peca da frente nao revelou a peca de tras (escreveu profundidade?)"
    )
    assert np.array_equal(img_sem_b[ms_fr[GA]], base_fr[ms_fr[GA]]), (
        "peca de tras fora da zona cortada difere do sem corte"
    )

    # Corte parcial em x=2.5 (centro da camera): (1, 0, 0, -2.5) mantem x >= 2.5 (sob_dir) e remove x < 2.5 (sob_esq)
    c.definir_corte([(1.0, 0.0, 0.0, -2.5)])
    img_fr = yield from _imagem(c, CAM_FRENTE)
    assert np.all(img_fr[sob_esq] == fundo_fr), "parte removida pelo corte em x deveria mostrar fundo"
    assert np.array_equal(img_fr[sob_dir], base_fr[sob_dir]), (
        "parte mantida da peca da frente difere do sem corte"
    )

    res["ok"] = True
    c.parar()


def c_parede(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    parede = {GA: ((0.0, 0.0, 0.0), (4.0, 2.0, 3.0))}
    cam_parede = ((2.0, 1.0, 1.5), 9.0, -90.0, 10.0)
    cores = {GA: _paleta()[0]}

    yield from _cena(c, [_lote(parede, cores, 0)])
    base = yield from _imagem(c, cam_parede)
    fundo = base[0, 0]
    so_a = _mascaras(base, cores)[GA]
    dentro = _erodir(so_a, 14)
    assert dentro.sum() >= 150, "regua: interior da parede insuficiente"

    # Corta a face frontal (y = 0) mantendo y >= 0.5: vemos a face interna traseira (y = 2), nao o fundo
    c.definir_corte([(0.0, 1.0, 0.0, -0.5)])
    img_aberta = yield from _imagem(c, cam_parede)
    eh_fundo = np.all(np.abs(img_aberta[dentro].astype(int) - fundo.astype(int)) <= 6, axis=1)
    assert not np.any(eh_fundo), "parede cortada mostrou fundo em vez da face interna"
    assert float(np.mean(_cos(img_aberta[dentro].astype(float), cores[GA]) >= 0.98)) >= 0.95, (
        "pixels na regiao aberta da parede nao tem a cor da peca (face interna)"
    )

    # Controle: cortar alem de toda a parede (y >= 2.5) faz tudo virar fundo
    c.definir_corte([(0.0, 1.0, 0.0, -2.5)])
    img_fora = yield from _imagem(c, cam_parede)
    assert np.all(img_fora[dentro] == fundo), "regua: corte alem da parede deveria mostrar fundo"

    res["ok"] = True
    c.parar()


def c_oculta(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(SEPARADAS, _paleta()))
    yield from _cena(c, [_lote(SEPARADAS, cores, 0)])

    c.definir_ocultos([GA])
    img_so_oculta = yield from _imagem(c, CAM_SEP)

    # Corte mantem x >= 1.0 (metade de GA estaria no lado mantido, GB e GC inteiras no lado mantido)
    c.definir_corte([(1.0, 0.0, 0.0, -1.0)])
    img_oculta_corte = yield from _imagem(c, CAM_SEP)
    assert np.array_equal(img_oculta_corte, img_so_oculta), "peca oculta apareceu com o corte ligado"

    res["ok"] = True
    c.parar()


def c_transparente(res):
    from test_s04_viewport import novo
    c, w, _ = novo(0)
    cores = dict(zip(FRENTE, _paleta()))

    yield from _cena(c, [_lote({GA: FRENTE[GA]}, cores, 0)])
    img_so_a = yield from _imagem(c, CAM_FRENTE)
    so_a = _mascaras(img_so_a, {GA: cores[GA]})[GA]
    fundo = img_so_a[0, 0]

    yield from _cena(c, [_lote({GB: FRENTE[GB]}, cores, 0)])
    img_so_b = yield from _imagem(c, CAM_FRENTE)

    yield from _cena(c, [_lote(FRENTE, cores, 0)])
    base = yield from _imagem(c, CAM_FRENTE)
    ms = _mascaras(base, cores)
    sobreposto = so_a & ms[GB]
    col = np.arange(base.shape[1])[None, :]
    meio_x = base.shape[1] // 2
    sob_esq = sobreposto & (col < meio_x - 4)
    sob_dir = sobreposto & (col > meio_x + 4)
    assert sob_esq.sum() >= 25 and sob_dir.sum() >= 25, "regua: faixas sobrepostas insuficientes"

    c.definir_transparencias({GB: 0.5})

    # Plano (0, 1, 0, -2.5) corta so GB (y in [0,2]) mantendo GA (y in [4,8]): GB transparente some -> GA puro atras
    c.definir_corte([(0.0, 1.0, 0.0, -2.5)])
    img_sem_b = yield from _imagem(c, CAM_FRENTE)
    assert np.array_equal(img_sem_b[sobreposto], img_so_a[sobreposto]), (
        "parte removida da peca transparente nao sumiu"
    )

    # Corte parcial em x=2.5 (centro da camera): (1, 0, 0, -2.5) mantem x >= 2.5 (sob_dir) misturada e remove x < 2.5 (sob_esq)
    c.definir_corte([(1.0, 0.0, 0.0, -2.5)])
    img = yield from _imagem(c, CAM_FRENTE)
    assert np.all(img[sob_esq] == fundo), "parte removida da peca transparente nao sumiu"
    # Parte mantida de GB transparente: misturada com GA conforme formula N3b
    esp = _mistura_esperada(img_so_b, img_so_a, 0.5)
    erro = float(np.abs(img[sob_dir].astype(float) - esp[sob_dir]).max())
    assert erro <= 5.0, f"parte mantida da peca transparente fora da mistura esperada (max={erro:.2f})"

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

    plano = [(1.0, 0.0, 0.0, -1.0)]
    c.definir_corte(plano)
    assert c.estatisticas()["triangulos_na_placa"] == tri_base, "definir_corte mudou triangulos_na_placa"
    img_cort = yield from _imagem(c, CAM_SEP)
    assert (yield from _captura_raw(c, CAM_SEP)) != raw_base, "regua: corte nao alterou a imagem"

    # perder_contexto() mantem o corte e a imagem cortada
    n0 = c.estatisticas()["contextos"]
    c.perder_contexto()
    assert (yield from esperar(
        lambda: c.estatisticas()["contextos"] > n0 and c.estatisticas()["triangulos_na_placa"] == tri_base,
        12000,
    )), "regua: contexto nao recuperou"
    yield from _apresentar(c)
    assert len(c.corte()) == 1, "perder_contexto() apagou o corte"
    assert np.array_equal((yield from _imagem(c, CAM_SEP)), img_cort), (
        "apos perder_contexto() a imagem nao manteve o corte"
    )

    # limpar() desliga o corte
    c.limpar()
    assert c.corte() == [], "limpar() nao desligou o corte"
    yield from _cena(c, [lote])
    assert (yield from _captura_raw(c, CAM_SEP)) == raw_base, "corte vazou apos limpar()"

    res["ok"] = True
    c.parar()


if __name__ == "__main__":
    from test_s04_viewport import rodar
    nome, *resto = sys.argv[1:]
    rodar(lambda r: globals()["c_" + nome](r, *resto))
