# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C1a: estado do projeto, parte 1b (visibilidade granular).

Escrito antes do codigo: o modulo `openbim_app.estado_projeto` e puro (sem Qt).
So o autor do oraculo edita este arquivo.
"""
import dataclasses
import json
import math

import ifcopenshell.guid
import pytest

from openbim_app import estado_projeto as ep
from openbim_app.lateral import Lateral, json_canonico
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
