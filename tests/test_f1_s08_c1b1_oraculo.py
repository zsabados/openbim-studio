# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C1b1: estado do projeto, corte e preferencias do projeto.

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


# ------------------------------------------------------ preferencias do projeto

def _pref_ok(**mudancas):
    d = ep.capturar_preferencias_projeto("cm", {"cortar": "QQ"})
    d.update(mudancas)
    return d


def test_preferencias_formato_e_ida_e_volta():
    d = ep.capturar_preferencias_projeto("cm", {"cortar": "QQ", "isolar": "IS"})
    assert d == {"versao": 1, "unidade_comprimento": "cm", "atalhos": {"cortar": "QQ", "isolar": "IS"}}
    assert ep.validar_preferencias_projeto(d, globais=GLOBAIS) == d
    assert json.loads(_canon(d)) == d


def test_preferencias_unidade_none_segue_o_ifc_e_atalhos_vazios():
    d = ep.capturar_preferencias_projeto(None, {})
    assert d == {"versao": 1, "unidade_comprimento": None, "atalhos": {}}
    assert ep.validar_preferencias_projeto(d, globais=GLOBAIS) == d


@pytest.mark.parametrize("un", ["mm", "cm", "dm", "m", "km"])
def test_preferencias_unidades_validas(un):
    d = ep.capturar_preferencias_projeto(un, {})
    assert d["unidade_comprimento"] == un
    assert ep.validar_preferencias_projeto(d, globais=GLOBAIS) == d


@pytest.mark.parametrize("un", ["", "MM", "Cm", "pol", "ft", "metro", " m", "m\n", 1, True, 1.0, ["m"]])
def test_preferencias_recusa_unidade_invalida(un):
    with pytest.raises(MSG):
        ep.capturar_preferencias_projeto(un, {})
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(_pref_ok(unidade_comprimento=un), globais=GLOBAIS)


@pytest.mark.parametrize("cod", ["qq", "Qq", "Q", "QQQ", "", "ZE\n", "Q1", "1Q", "ÇÇ", "Q ", None, 5, b"QQ", ["Q", "Q"]])
def test_preferencias_recusa_codigo_invalido(cod):
    with pytest.raises(MSG):
        ep.capturar_preferencias_projeto(None, {"cortar": cod})
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(_pref_ok(atalhos={"cortar": cod}), globais=GLOBAIS)


def test_preferencias_recusa_comando_inexistente_nos_globais():
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(_pref_ok(atalhos={"voar": "VV"}), globais=GLOBAIS)


@pytest.mark.parametrize("atalhos", [None, [], [("cortar", "QQ")], "cortar", {1: "QQ"}, {None: "QQ"}])
def test_preferencias_recusa_atalhos_nao_dict_ou_chave_nao_str(atalhos):
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(_pref_ok(atalhos=atalhos), globais=GLOBAIS)


def test_conflito_com_global_de_outro_comando_recusa():
    # "ocultar" continua com OC global; "cortar" nao pode tomar OC
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(_pref_ok(atalhos={"cortar": "OC"}), globais=GLOBAIS)


def test_conflito_entre_duas_sobrescritas_recusa():
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(_pref_ok(atalhos={"cortar": "XX", "ocultar": "XX"}), globais=GLOBAIS)


def test_sobrescrita_pode_reusar_o_proprio_codigo_global():
    d = _pref_ok(atalhos={"cortar": "CT"})
    assert ep.validar_preferencias_projeto(d, globais=GLOBAIS) == d


def test_trocar_dois_comandos_entre_si_e_valido():
    d = _pref_ok(atalhos={"cortar": "OC", "ocultar": "CT"})
    assert ep.validar_preferencias_projeto(d, globais=GLOBAIS) == d


def test_sobrescrita_que_libera_codigo_global_permite_outro_comando_usa_lo():
    d = _pref_ok(atalhos={"cortar": "ZZ", "ocultar": "CT"})
    assert ep.validar_preferencias_projeto(d, globais=GLOBAIS) == d


def test_capturar_preferencias_tambem_recusa_conflito_quando_valida():
    # a captura devolve dict; a checagem com globais e da validacao
    d = ep.capturar_preferencias_projeto(None, {"cortar": "OC"})
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(d, globais=GLOBAIS)


def test_validar_preferencias_exige_globais_nomeado():
    with pytest.raises(TypeError):
        ep.validar_preferencias_projeto(_pref_ok(), GLOBAIS)


def test_validar_preferencias_recusa_nao_dict():
    for ruim in (None, [], "x", 3):
        with pytest.raises(MSG):
            ep.validar_preferencias_projeto(ruim, globais=GLOBAIS)


@pytest.mark.parametrize("chave", ["versao", "unidade_comprimento", "atalhos"])
def test_validar_preferencias_recusa_chave_faltando(chave):
    d = _pref_ok()
    del d[chave]
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(d, globais=GLOBAIS)


def test_validar_preferencias_recusa_chave_extra():
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(_pref_ok(extra=1), globais=GLOBAIS)


@pytest.mark.parametrize("versao", [0, 2, True, 1.0, "1", None])
def test_validar_preferencias_recusa_versao(versao):
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(_pref_ok(versao=versao), globais=GLOBAIS)


def test_validar_preferencias_nao_muda_entrada_nem_globais():
    d = _pref_ok(atalhos={"cortar": "OC", "ocultar": "CT"})
    glob = dict(GLOBAIS)
    antes = copy.deepcopy(d)
    saida = ep.validar_preferencias_projeto(d, globais=glob)
    assert d == antes and glob == GLOBAIS
    saida["atalhos"]["cortar"] = "ZZ"
    assert d == antes
    ruim = _pref_ok(atalhos={"cortar": "oc"})
    antes = copy.deepcopy(ruim)
    with pytest.raises(MSG):
        ep.validar_preferencias_projeto(ruim, globais=glob)
    assert ruim == antes and glob == GLOBAIS


def test_capturar_preferencias_nao_muda_argumento_e_canonico_estavel():
    atalhos = {"isolar": "IS", "cortar": "QQ"}
    d1 = ep.capturar_preferencias_projeto("m", atalhos)
    assert atalhos == {"isolar": "IS", "cortar": "QQ"}
    d2 = ep.capturar_preferencias_projeto("m", {"cortar": "QQ", "isolar": "IS"})
    assert _canon(d1) == _canon(d2)
    d1["atalhos"]["cortar"] = "ZZ"
    assert atalhos["cortar"] == "QQ"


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
