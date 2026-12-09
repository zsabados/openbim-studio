# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C1b1: estado do projeto, preferencias do projeto (parte 1b1b).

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
