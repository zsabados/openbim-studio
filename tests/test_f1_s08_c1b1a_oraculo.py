# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C1b1: estado do projeto, corte 3D (parte 1b1a).

Escrito antes do codigo: o modulo `openbim_app.estado_projeto` e puro (sem Qt).
So o autor do oraculo edita este arquivo.
"""
import copy
import json
import math

import pytest

from openbim_app import estado_projeto as ep
from openbim_app.lateral import json_canonico

CAIXA = {"min": [0.0, 0.0, 0.0], "max": [1.0, 2.0, 3.0]}
PLANO = [0.0, 0.0, 1.0, 2.5]
GLOBAIS = {"cortar": "CT", "ocultar": "OC", "isolar": "IS"}
MSG = ep.EstadoProjetoInvalido


def _canon(d):
    return json_canonico(d)


def _tem_menos_zero(x):
    if isinstance(x, float):
        return x == 0.0 and math.copysign(1.0, x) < 0
    if isinstance(x, dict):
        return any(_tem_menos_zero(v) for v in x.values())
    if isinstance(x, (list, tuple)):
        return any(_tem_menos_zero(v) for v in x)
    return False


def _corte_ok(**mudancas):
    d = ep.capturar_corte(True, "caixa", caixa=CAIXA, plano=PLANO)
    d.update(mudancas)
    return d


# ------------------------------------------------------------------ corte

def test_corte_caixa_formato_e_ida_e_volta():
    d = ep.capturar_corte(True, "caixa", caixa=CAIXA)
    assert d == {"versao": 1, "ativo": True, "modo": "caixa", "caixa": CAIXA, "plano": None}
    assert ep.validar_corte(d) == d
    assert json.loads(_canon(d)) == d


def test_corte_plano_formato_e_ida_e_volta():
    d = ep.capturar_corte(False, "plano", plano=PLANO)
    assert d == {"versao": 1, "ativo": False, "modo": "plano", "caixa": None, "plano": PLANO}
    assert ep.validar_corte(d) == d


def test_corte_com_os_dois_blocos():
    for modo in ("caixa", "plano"):
        d = ep.capturar_corte(True, modo, caixa=CAIXA, plano=PLANO)
        assert d["caixa"] == CAIXA and d["plano"] == PLANO
        assert ep.validar_corte(d) == d


def test_corte_arredonda_a_6_casas_e_aceita_inteiros():
    d = ep.capturar_corte(
        True, "caixa", caixa={"min": [0.1234567, 0, -1], "max": [1.9999994, 5, 7]}, plano=[0, 0, 2, 0.12345649]
    )
    assert d["caixa"] == {"min": [0.123457, 0.0, -1.0], "max": [1.999999, 5.0, 7.0]}
    assert d["plano"] == [0.0, 0.0, 2.0, 0.123456]
    assert all(isinstance(v, float) for v in d["caixa"]["min"] + d["caixa"]["max"] + d["plano"])
    assert ep.validar_corte(d) == d


def test_corte_nunca_devolve_menos_zero():
    d = ep.capturar_corte(
        True, "caixa", caixa={"min": [-0.0, -1e-9, -1.0], "max": [1.0, 1.0, 1.0]}, plano=[-0.0, 0.0, 1.0, -1e-12]
    )
    assert not _tem_menos_zero(d)
    assert not _tem_menos_zero(ep.validar_corte(d))
    assert b"-0.0" not in _canon(d)


def test_validar_corte_com_menos_zero_recusa_ou_normaliza():
    d = _corte_ok(plano=[-0.0, 0.0, 1.0, 0.0])
    try:
        saida = ep.validar_corte(d)
    except MSG:
        return
    assert not _tem_menos_zero(saida)


@pytest.mark.parametrize("ativo", [1, 0, None, "sim", 1.0])
def test_capturar_corte_recusa_ativo_nao_bool(ativo):
    with pytest.raises(MSG):
        ep.capturar_corte(ativo, "caixa", caixa=CAIXA)


@pytest.mark.parametrize("modo", ["", "Caixa", "box", None, 1, "caixa "])
def test_capturar_corte_recusa_modo_invalido(modo):
    with pytest.raises(MSG):
        ep.capturar_corte(True, modo, caixa=CAIXA, plano=PLANO)


def test_capturar_corte_bloco_do_modo_nao_pode_faltar():
    with pytest.raises(MSG):
        ep.capturar_corte(True, "caixa", caixa=None, plano=PLANO)
    with pytest.raises(MSG):
        ep.capturar_corte(True, "plano", caixa=CAIXA, plano=None)
    with pytest.raises(MSG):
        ep.capturar_corte(True, "caixa")


@pytest.mark.parametrize("ruim", [float("nan"), float("inf"), float("-inf"), True, "1", None])
def test_capturar_corte_recusa_numero_ruim_na_caixa_e_no_plano(ruim):
    with pytest.raises(MSG):
        ep.capturar_corte(True, "caixa", caixa={"min": [ruim, 0, 0], "max": [1, 1, 1]})
    with pytest.raises(MSG):
        ep.capturar_corte(True, "plano", plano=[0, 0, 1, ruim])
    with pytest.raises(MSG):  # bloco nao exigido tambem e validado
        ep.capturar_corte(True, "plano", caixa={"min": [0, 0, 0], "max": [1, ruim, 1]}, plano=PLANO)
    with pytest.raises(MSG):
        ep.capturar_corte(True, "caixa", caixa=CAIXA, plano=[ruim, 0, 1, 0])


@pytest.mark.parametrize("caixa", [
    {"min": [0, 0, 0], "max": [0, 1, 1]},  # igual em x
    {"min": [0, 0, 0], "max": [1, 1, 0]},  # igual em z
    {"min": [0, 0, 0], "max": [1, -1, 1]},  # invertida
    {"min": [0, 0], "max": [1, 1]},
    {"min": [0, 0, 0, 0], "max": [1, 1, 1, 1]},
    {"min": [0, 0, 0]},
    {"min": [0, 0, 0], "max": [1, 1, 1], "extra": 1},
    {"min": (0, 0, 0), "max": [1, 1, 1], "x": 1},
    [[0, 0, 0], [1, 1, 1]],
    "caixa",
])
def test_capturar_corte_recusa_caixa_invalida(caixa):
    with pytest.raises(MSG):
        ep.capturar_corte(True, "caixa", caixa=caixa)


@pytest.mark.parametrize("plano", [
    [0, 0, 0, 5],  # normal nula
    [0.0, -0.0, 0.0, 1.0],
    [0, 0, 1],
    [0, 0, 1, 2, 3],
    {"n": [0, 0, 1], "d": 1},
    "0010",
    5,
])
def test_capturar_corte_recusa_plano_invalido(plano):
    with pytest.raises(MSG):
        ep.capturar_corte(True, "plano", plano=plano)


def test_validar_corte_recusa_nao_dict():
    for ruim in (None, [], "x", 3, [("versao", 1)]):
        with pytest.raises(MSG):
            ep.validar_corte(ruim)


@pytest.mark.parametrize("chave", ["versao", "ativo", "modo", "caixa", "plano"])
def test_validar_corte_recusa_chave_faltando(chave):
    d = _corte_ok()
    del d[chave]
    with pytest.raises(MSG):
        ep.validar_corte(d)


def test_validar_corte_recusa_chave_extra():
    with pytest.raises(MSG):
        ep.validar_corte(_corte_ok(extra=1))


@pytest.mark.parametrize("versao", [0, 2, True, 1.0, "1", None])
def test_validar_corte_recusa_versao(versao):
    with pytest.raises(MSG):
        ep.validar_corte(_corte_ok(versao=versao))


@pytest.mark.parametrize("mudanca", [
    {"ativo": 1}, {"ativo": None}, {"modo": "x"}, {"modo": None},
    {"caixa": None}, {"plano": [0, 0, 0, 1]}, {"plano": [0, 0, 1]},
    {"caixa": {"min": [0, 0, 0], "max": [0, 0, 0]}},
    {"caixa": {"min": [0, 0, 0], "max": [1, 1, float("nan")]}},
    {"caixa": {"min": [0, 0, 0], "max": [1, 1, True]}},
    {"plano": [0, 0, 1, float("inf")]},
    {"plano": [0, 0, 1, False]},
    {"caixa": {"min": [0, 0, 0], "max": [1, 1, 1], "z": 0}},
    {"caixa": {"min": [0, 0, 0], "max": [1, 1, 1]}, "plano": "x"},
])
def test_validar_corte_recusa_campo_invalido(mudanca):
    if mudanca.get("caixa", 0) is None:  # modo caixa exige caixa
        d = _corte_ok(modo="caixa", **mudanca)
    else:
        d = _corte_ok(**mudanca)
    with pytest.raises(MSG):
        ep.validar_corte(d)


def test_validar_corte_modo_plano_sem_plano_recusa():
    with pytest.raises(MSG):
        ep.validar_corte(_corte_ok(modo="plano", plano=None))


def test_validar_corte_nao_muda_a_entrada_nem_valida():
    bom = _corte_ok()
    antes = copy.deepcopy(bom)
    saida = ep.validar_corte(bom)
    assert bom == antes
    saida["caixa"]["min"][0] = 99.0
    assert bom == antes  # saida nao compartilha listas com a entrada
    ruim = _corte_ok(plano=[0, 0, 0, 1])
    antes = copy.deepcopy(ruim)
    with pytest.raises(MSG):
        ep.validar_corte(ruim)
    assert ruim == antes


def test_capturar_corte_nao_muda_argumentos():
    caixa, plano = copy.deepcopy(CAIXA), list(PLANO)
    ep.capturar_corte(True, "caixa", caixa=caixa, plano=plano)
    assert caixa == CAIXA and plano == PLANO


def test_corte_aceita_valores_negativos_e_grandes():
    d = ep.capturar_corte(
        True, "caixa", caixa={"min": [-1e6, -5.5, -0.000001], "max": [-1e5, 0.0, 1e6]}, plano=[-1, 0, 0, -1e6]
    )
    assert ep.validar_corte(d) == d
    assert _canon(json.loads(_canon(d))) == _canon(d)


# ----------------------------------------------------------------- revisao Neon

def test_inteiro_gigante_vira_erro_do_estado_e_nao_overflow():
    d = ep.capturar_corte(True, "plano", None, (0, 0, 1, 10))
    d["plano"][3] = 10 ** 400
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.validar_corte(d)
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.capturar_corte(True, "plano", None, (0, 0, 1, 10 ** 400))
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.capturar_camera(ep.restaurar_camera.__globals__["EstadoCamera"]((0, 0, 0), 10 ** 400, 0.0, 0.0, 45.0))


def test_chave_extra_de_tipo_misto_levanta_erro_do_estado():
    d = ep.capturar_corte(True, "plano", None, (0, 0, 1, 10))
    d[1] = "a"
    d["extra"] = "b"
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.validar_corte(d)
