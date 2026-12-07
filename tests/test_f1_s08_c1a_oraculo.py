# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C1a: estado do projeto, parte 1 (ids de GUID, visibilidade granular, camera).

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
from openbim_app.visibilidade import Visibilidade

GUID_INI = "$abcdefghijklmnopqrs0"[:21] + "x"
GUID_MEIO = "ab$cdefghijklmnopqr$st"
GUID_FIM = "abcdefghijklmnopqrstu$"
GUID_VARIOS = "$$ab_cdefghij$klmnop$$"
GUIDS_DOLAR = [GUID_INI, GUID_MEIO, GUID_FIM, GUID_VARIOS, "$" * 22]


def _vis(guids, classe="IfcWall"):
    elementos = {g: (classe if k % 2 == 0 else "IfcSlab") for k, g in enumerate(guids)}
    return Visibilidade(elementos, set(guids))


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


# ----------------------------------------------------------- visibilidade

def _vis_rica():
    guids = [ifcopenshell.guid.new() for _ in range(30)] + GUIDS_DOLAR
    v = _vis(guids)
    v.ocultar_elementos(guids[:3] + [GUIDS_DOLAR[0]])
    v.ocultar_categoria("IfcSlab")
    v.definir_transparencia(guids[5:8], 0.35)
    v.definir_transparencia([GUIDS_DOLAR[1]], 0.5)
    return v, guids


def test_captura_e_json_puro_e_canonico():
    v, _ = _vis_rica()
    d = ep.capturar_visibilidade(v)
    assert isinstance(d, dict)
    assert json.loads(_canon(d)) == d  # so tipos JSON, sem NaN
    assert _canon(ep.capturar_visibilidade(v)) == _canon(d)


def test_visibilidade_estado_vazio_ida_e_volta():
    guids = [ifcopenshell.guid.new() for _ in range(5)]
    v = _vis(guids)
    d = ep.capturar_visibilidade(v)
    v2 = _vis(guids)
    assert ep.aplicar_visibilidade(v2, d) == []
    assert not v2.alterada()
    assert _canon(ep.capturar_visibilidade(v2)) == _canon(d)


def test_visibilidade_ida_e_volta_ocultos_categorias_transparentes():
    v, guids = _vis_rica()
    d = ep.capturar_visibilidade(v)
    v2 = _vis(guids)
    assert ep.aplicar_visibilidade(v2, d) == []
    assert v2.ocultos() == v.ocultos()
    assert v2.transparentes() == v.transparentes()
    assert v2.transparentes()[guids[5]] == pytest.approx(0.35)
    assert _canon(ep.capturar_visibilidade(v2)) == _canon(d)


def test_visibilidade_ida_e_volta_pelo_json_e_pelo_lateral():
    v, guids = _vis_rica()
    d = ep.capturar_visibilidade(v)
    d2 = json.loads(_canon(d).decode())
    v2 = _vis(guids)
    ep.aplicar_visibilidade(v2, d2)
    assert _canon(ep.capturar_visibilidade(v2)) == _canon(d)
    lat = Lateral({"visibilidade": {"atual": d}})  # corpo aceito pelo contêiner
    assert _canon(lat.obter("visibilidade", "atual")) == _canon(d)


def test_isolados_lista_e_none_ida_e_volta():
    guids = [ifcopenshell.guid.new() for _ in range(10)]
    v = _vis(guids)
    v.isolar(guids[2:5])
    d = ep.capturar_visibilidade(v)
    v2 = _vis(guids)
    ep.aplicar_visibilidade(v2, d)
    assert v2.ocultos() == v.ocultos() == frozenset(guids) - set(guids[2:5])
    assert _canon(ep.capturar_visibilidade(v2)) == _canon(d)
    # isolados None: aplicar sobre uma visibilidade que ja tinha isolamento o limpa
    d_sem = ep.capturar_visibilidade(_vis(guids))
    ep.aplicar_visibilidade(v2, d_sem)
    assert v2.ocultos() == frozenset()
    assert not v2.alterada()


def test_aplicar_substitui_estado_anterior():
    guids = [ifcopenshell.guid.new() for _ in range(6)]
    v = _vis(guids)
    v.ocultar_elementos(guids[:2])
    v.definir_transparencia(guids[:1], 0.4)
    outro = _vis(guids)
    outro.ocultar_elementos(guids[4:5])
    ep.aplicar_visibilidade(v, ep.capturar_visibilidade(outro))
    assert v.ocultos() == outro.ocultos()
    assert v.transparentes() == {}


def test_guid_fora_do_modelo_gera_aviso_e_nao_e_apagado():
    guids = [ifcopenshell.guid.new() for _ in range(8)]
    fantasma = ifcopenshell.guid.new()
    cheia = _vis(guids + [fantasma])
    cheia.ocultar_elementos([guids[0], fantasma])
    cheia.definir_transparencia([fantasma, guids[1]], 0.25)
    d = ep.capturar_visibilidade(cheia)
    assert fantasma in _canon(d).decode()

    sem = _vis(guids)  # modelo atual nao tem o GUID
    avisos = ep.aplicar_visibilidade(sem, d)
    assert avisos and all(isinstance(a, str) for a in avisos)
    assert any(fantasma in a for a in avisos)
    assert sem.ocultos() == frozenset({guids[0]})  # o presente foi aplicado
    assert sem.transparentes() == {guids[1]: 0.25}

    novo = ep.capturar_visibilidade(sem)
    assert fantasma in _canon(novo).decode()  # nunca apaga o estado do GUID ausente
    assert _canon(novo) == _canon(d)

    # modelo antigo de volta: o estado preservado reaparece inteiro
    volta = _vis(guids + [fantasma])
    assert ep.aplicar_visibilidade(volta, novo) == []
    assert volta.ocultos() == cheia.ocultos()
    assert volta.transparentes() == cheia.transparentes()


def test_guid_fora_do_modelo_em_isolamento_e_preservado():
    guids = [ifcopenshell.guid.new() for _ in range(6)]
    fantasma = ifcopenshell.guid.new()
    cheia = _vis(guids + [fantasma])
    cheia.isolar([guids[0], fantasma])
    d = ep.capturar_visibilidade(cheia)
    sem = _vis(guids)
    avisos = ep.aplicar_visibilidade(sem, d)
    assert any(fantasma in a for a in avisos)
    assert fantasma in _canon(ep.capturar_visibilidade(sem)).decode()


def test_categoria_fora_do_modelo_e_preservada_com_aviso():
    guids = [ifcopenshell.guid.new() for _ in range(4)]
    cheia = Visibilidade({**{g: "IfcWall" for g in guids}, "x" * 22: "IfcRoof"}, guids)
    cheia.ocultar_categoria("IfcRoof")
    d = ep.capturar_visibilidade(cheia)
    sem = Visibilidade({g: "IfcWall" for g in guids}, guids)
    avisos = ep.aplicar_visibilidade(sem, d)
    assert any("IfcRoof" in a for a in avisos)
    assert "IfcRoof" in _canon(ep.capturar_visibilidade(sem)).decode()


@pytest.mark.parametrize("ruim", [None, [], "x", 5, 1.5, True])
def test_visibilidade_malformada_levanta(ruim):
    v = _vis([ifcopenshell.guid.new()])
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.aplicar_visibilidade(v, ruim)
    assert not v.alterada()


def test_visibilidade_malformada_nao_altera_estado_atual():
    guids = [ifcopenshell.guid.new() for _ in range(4)]
    v = _vis(guids)
    v.ocultar_elementos(guids[:1])
    antes = (v.ocultos(), v.transparentes())
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.aplicar_visibilidade(v, [])
    assert (v.ocultos(), v.transparentes()) == antes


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


def test_isolamento_so_com_guids_ausentes_nao_esconde_o_modelo():
    guid, fantasma = "A" * 22, "B" * 22
    vis = Visibilidade({guid: "IfcWall"}, [guid])
    dados = ep.capturar_visibilidade(vis)
    dados["isolados"] = [fantasma]
    avisos = ep.aplicar_visibilidade(vis, dados)
    assert vis.ocultos() == frozenset()
    assert any(fantasma in a for a in avisos)
    assert ep.capturar_visibilidade(vis)["isolados"] == [fantasma]


def test_isolamento_vazio_de_proposito_continua_escondendo_tudo():
    guid = "A" * 22
    vis = Visibilidade({guid: "IfcWall"}, [guid])
    dados = ep.capturar_visibilidade(vis)
    dados["isolados"] = []
    ep.aplicar_visibilidade(vis, dados)
    assert vis.ocultos() == frozenset([guid])


# ----------------------------------------------------------------- revisao Neon

_VIS_OK = {"versao": 1, "ocultos": [], "categorias_ocultas": [], "isolados": None, "transparentes": {}}


@pytest.mark.parametrize("ruim", [
    *({k: v for k, v in _VIS_OK.items() if k != falta} for falta in _VIS_OK),
    {**_VIS_OK, "isolado": []}, {**_VIS_OK, "versao": 2}, {**_VIS_OK, "ocultos": [1]},
    *({**_VIS_OK, "transparentes": {"A" * 22: a}} for a in (0.0, -0.5, 1.5, float("nan"), True)),
])
def test_dict_de_visibilidade_malformado_levanta_sem_alterar(ruim):
    v = Visibilidade({"A" * 22: "IfcWall"}, ["A" * 22])
    v.isolar([])
    antes = ep.capturar_visibilidade(v)
    with pytest.raises(ep.EstadoProjetoInvalido):
        ep.aplicar_visibilidade(v, ruim)
    assert ep.capturar_visibilidade(v) == antes


def test_alfa_opaco_some_tambem_para_guid_ausente():
    v = Visibilidade({"A" * 22: "IfcWall"}, ["A" * 22])
    ep.aplicar_visibilidade(v, {**_VIS_OK, "transparentes": {"A" * 22: 1.0, "B" * 22: 1.0}})
    assert ep.capturar_visibilidade(v)["transparentes"] == {}


def test_segunda_aplicacao_substitui_o_preservado():
    v = Visibilidade({"A" * 22: "IfcWall"}, ["A" * 22])
    ep.aplicar_visibilidade(v, {**_VIS_OK, "ocultos": ["B" * 22]})
    ep.aplicar_visibilidade(v, _VIS_OK)
    assert ep.capturar_visibilidade(v) == _VIS_OK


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
