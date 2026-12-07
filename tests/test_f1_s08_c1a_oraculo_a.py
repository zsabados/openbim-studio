# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C1a: estado do projeto, parte 1a (ids de GUID e camera).

Escrito antes do codigo: o modulo `openbim_app.estado_projeto` e puro (sem Qt).
So o autor do oraculo edita este arquivo.
"""
import dataclasses
import json
import math

import ifcopenshell.guid
import pytest

from openbim_app import estado_projeto as ep
from openbim_app.camera_3d import EstadoCamera
from openbim_app.lateral import Lateral, ObjetoInvalido, json_canonico

GUID_INI = "$abcdefghijklmnopqrs0"[:21] + "x"
GUID_MEIO = "ab$cdefghijklmnopqr$st"
GUID_FIM = "abcdefghijklmnopqrstu$"
GUID_VARIOS = "$$ab_cdefghij$klmnop$$"
GUIDS_DOLAR = [GUID_INI, GUID_MEIO, GUID_FIM, GUID_VARIOS, "$" * 22]


def _canon(d):
    return json_canonico(d)


# ---------------------------------------------------------------- ids de GUID

@pytest.mark.parametrize("guid", GUIDS_DOLAR)
def test_ida_e_volta_com_dolar_no_inicio_meio_e_fim(guid):
    assert len(guid) == 22
    cod = ep.codificar_guid_id(guid)
    assert "$" not in cod
    assert ep.decodificar_guid_id(cod) == guid


def test_dolar_vira_hifen_e_hifen_volta_dolar():
    assert ep.codificar_guid_id("$a$" + "c" * 19) == "-a-" + "c" * 19
    assert ep.decodificar_guid_id("-a-" + "c" * 19) == "$a$" + "c" * 19


def test_ida_e_volta_com_2000_globalids_reais():
    guids = {ifcopenshell.guid.new() for _ in range(2000)}
    assert len(guids) > 1900
    for g in guids:
        cod = ep.codificar_guid_id(g)
        assert ep.decodificar_guid_id(cod) == g
    # a codificacao e injetiva: ids distintos para GUIDs distintos
    assert len({ep.codificar_guid_id(g) for g in guids}) == len(guids)


def test_globalids_reais_com_dolar_aparecem_no_lote():
    # 2000 GUIDs: a chance de nenhum conter '$' e desprezivel
    com_dolar = [g for g in (ifcopenshell.guid.new() for _ in range(2000)) if "$" in g]
    assert com_dolar
    assert all("$" not in ep.codificar_guid_id(g) for g in com_dolar)


def test_id_codificado_e_aceito_pelo_lateral():
    for g in GUIDS_DOLAR + [ifcopenshell.guid.new() for _ in range(200)]:
        cod = ep.codificar_guid_id(g)
        lat = Lateral({"visibilidade": {"elem_" + cod: {"guid": g}, "transp_" + cod: {"guid": g, "alfa": 0.5}}})
        assert lat.obter("visibilidade", "elem_" + cod) == {"guid": g}
        assert ep.decodificar_guid_id(cod) == g
        assert lat.ids("visibilidade") == sorted(["elem_" + cod, "transp_" + cod])


@pytest.mark.parametrize("ruim", [
    "abc-defghijklmnopqrstu",  # '-' nunca existe em GlobalId
    "a" * 21, "a" * 23, "", "$" * 21, "a" * 64,
    "ab cdefghijklmnopqrstu", "abcdefghijklmnopqrst/", "abcdefghijklmnopqrsté",
])
def test_codificar_recusa_globalid_invalido(ruim):
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.codificar_guid_id(ruim)


@pytest.mark.parametrize("ruim", [None, 5, b"a" * 22, ["a" * 22]])
def test_codificar_recusa_tipo_errado(ruim):
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.codificar_guid_id(ruim)


@pytest.mark.parametrize("ruim", ["", "a" * 21, "a" * 23, "ab$defghijklmnopqrstuv", "a b" + "c" * 19, None, 3])
def test_decodificar_recusa_id_invalido(ruim):
    # id valido tem 22 chars e nao contem '$' (que seria o GUID cru, nao o id)
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.decodificar_guid_id(ruim)


def test_estado_projeto_invalido_e_value_error():
    assert issubclass(ep.EstadoProjetoInvalido, ValueError)


# ----------------------------------------------------------------- camera

CAM = EstadoCamera(alvo=(1.123456789, -2.5, 3.0000004), distancia=12.3456789123, azimute=33.3333333333,
                   elevacao=-20.9999996, fov=45.0, proporcao=1.5)


def test_camera_captura_sem_proporcao_com_6_casas_e_tipos_json():
    d = ep.capturar_camera(CAM)
    assert "proporcao" not in d
    assert {"versao", "alvo", "distancia", "azimute", "elevacao", "fov"} <= set(d)
    assert d["versao"] == 1
    assert isinstance(d["alvo"], list) and len(d["alvo"]) == 3
    assert d["alvo"] == [1.123457, -2.5, 3.0]
    assert d["distancia"] == 12.345679
    assert d["azimute"] == 33.333333
    assert d["elevacao"] == -21.0
    assert d["fov"] == 45.0
    assert json.loads(_canon(d)) == d


def test_camera_ida_e_volta():
    d = ep.capturar_camera(CAM)
    cam = ep.restaurar_camera(d)
    assert isinstance(cam, EstadoCamera)
    assert cam.alvo == (1.123457, -2.5, 3.0)
    assert (cam.distancia, cam.azimute, cam.elevacao, cam.fov) == (12.345679, 33.333333, -21.0, 45.0)
    assert _canon(ep.capturar_camera(cam)) == _canon(d)
    via_json = json.loads(_canon(d).decode())
    assert _canon(ep.capturar_camera(ep.restaurar_camera(via_json))) == _canon(d)


def test_camera_nao_depende_do_tamanho_da_janela():
    d1 = ep.capturar_camera(CAM)
    for prop in (4 / 3, 0.5, 2.5, 16 / 9):
        d2 = ep.capturar_camera(dataclasses.replace(CAM, proporcao=prop))
        assert d2 == d1
        assert _canon(d2) == _canon(d1)


def test_camera_captura_repetida_e_igual_byte_a_byte():
    assert _canon(ep.capturar_camera(CAM)) == _canon(ep.capturar_camera(CAM))
    # valores ja arredondados nao mudam ao capturar de novo (sem deriva)
    cam2 = ep.restaurar_camera(ep.capturar_camera(CAM))
    assert ep.capturar_camera(cam2) == ep.capturar_camera(CAM)


def test_camera_nao_confunde_ruido_de_float():
    a = ep.capturar_camera(dataclasses.replace(CAM, alvo=(0.1 + 0.2, 0.0, 1e-9)))
    b = ep.capturar_camera(dataclasses.replace(CAM, alvo=(0.3, 0.0, 0.0)))
    assert _canon(a) == _canon(b)


def _cam_dado(**mud):
    d = ep.capturar_camera(CAM)
    for k, v in mud.items():
        if v is _FALTA:
            d.pop(k)
        else:
            d[k] = v
    return d


_FALTA = object()
NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize("mud", [
    {"alvo": "1,2,3"}, {"alvo": [1.0, 2.0]}, {"alvo": [1.0, 2.0, 3.0, 4.0]}, {"alvo": [1.0, "2", 3.0]},
    {"alvo": [1.0, NAN, 3.0]}, {"alvo": [1.0, INF, 3.0]}, {"alvo": [True, 2.0, 3.0]}, {"alvo": None},
    {"distancia": "12"}, {"distancia": NAN}, {"distancia": INF}, {"distancia": True}, {"distancia": None},
    {"azimute": "0"}, {"azimute": NAN}, {"elevacao": [1.0]}, {"elevacao": NAN}, {"elevacao": -INF},
    {"fov": "45"}, {"fov": NAN}, {"fov": None},
    {"alvo": _FALTA}, {"distancia": _FALTA}, {"azimute": _FALTA}, {"elevacao": _FALTA}, {"fov": _FALTA},
    {"versao": _FALTA}, {"versao": 999}, {"versao": 0}, {"versao": "1"}, {"versao": None},
])
def test_camera_malformada_levanta(mud):
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.restaurar_camera(_cam_dado(**mud))


@pytest.mark.parametrize("ruim", [None, [], "x", 5, [1, 2, 3]])
def test_camera_nao_dict_levanta(ruim):
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.restaurar_camera(ruim)


def test_camera_captura_recusa_estado_nao_finito():
    for ruim in (dataclasses.replace(CAM, distancia=NAN), dataclasses.replace(CAM, alvo=(INF, 0.0, 0.0))):
        with pytest.raises((ep.EstadoProjetoInvalido, ObjetoInvalido, ValueError)):
            _canon(ep.capturar_camera(ruim))
    assert math.isfinite(ep.capturar_camera(CAM)["distancia"])


def test_camera_nao_grava_zero_negativo():
    d = ep.capturar_camera(dataclasses.replace(CAM, alvo=(-1e-9, -0.0, 1.0), azimute=-1e-9))
    assert "-0.0" not in json.dumps(d)


@pytest.mark.parametrize("campo,valor", [
    ("distancia", 0.0), ("distancia", -5.0), ("fov", 0.0), ("fov", 180.0),
    ("elevacao", 90.0), ("elevacao", -90.0), ("proporcao", 1.5),
])
def test_camera_impossivel_ou_chave_estranha_levanta(campo, valor):
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.restaurar_camera({**ep.capturar_camera(CAM), campo: valor})
