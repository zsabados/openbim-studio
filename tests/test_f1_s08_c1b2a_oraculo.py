# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C1b2a (gravar): estado do projeto, gravar e ler no Lateral.

Escrito antes do codigo: o modulo `openbim_app.estado_projeto` e puro (sem Qt).
So o autor do oraculo edita este arquivo.
"""
import dataclasses
import json

import pytest

from openbim_app import estado_projeto as ep
from openbim_app.camera_3d import EstadoCamera
from openbim_app.lateral import Lateral, json_canonico

MSG = ep.EstadoProjetoInvalido
G1 = "$abcdefghijklmnopqrs0$"
G2 = "ab$cdefghijklmnopqr$st"
G3 = "abcdefghijklmnopqrstu$"
G4 = "AAAAAAAAAAAAAAAAAAAAAA"
G5 = "BBBBBBBBBBBBBBBBBBBBBB"
GLOBAIS = {"cortar": "CT", "ocultar": "OC"}


def _vis(ocultos=(), cats=(), isolados=None, transp=None):
    return {
        "versao": 1,
        "ocultos": sorted(ocultos),
        "categorias_ocultas": sorted(cats),
        "isolados": None if isolados is None else sorted(isolados),
        "transparentes": dict(sorted((transp or {}).items())),
    }


VIS_VAZIA = _vis()
CAMERA = ep.capturar_camera(EstadoCamera(alvo=(1.0, 2.0, 3.0), distancia=10.0, azimute=30.0, elevacao=20.0, fov=45.0))
CORTE = {"versao": 1, "ativo": True, "modo": "caixa", "plano": None,
         "caixa": {"min": [0.0, 0.0, 0.0], "max": [1.0, 2.0, 3.0]}}
PREFS = {"versao": 1, "unidade_comprimento": "cm", "atalhos": {"cortar": "QQ"}}
VIS_RICA = _vis(
    ocultos=[G1, G2, G4], cats=["IfcSlab", "IfcWall"], isolados=[G3, G5], transp={G1: 0.5, G3: 1.0, G4: 0.25}
)


def _estado(**kw):
    base = dict(visibilidade=VIS_RICA, camera=CAMERA, corte=CORTE, preferencias=PREFS)
    base.update(kw)
    return ep.EstadoProjeto(**base)


def _cod(g):
    return ep.codificar_guid_id(g)


def _lat_com(visib=None, **colecoes):
    d = {"visibilidade": visib} if visib else {}
    d.update(colecoes)
    return Lateral(d)


# ------------------------------------------------------------ EstadoProjeto

def test_estado_projeto_padroes_e_imutavel():
    e = ep.EstadoProjeto(visibilidade=VIS_VAZIA, camera=None, corte=None, preferencias=None)
    assert e.guids_fora_modelo == () and e.avisos == ()
    assert e.camera is None and e.corte is None and e.preferencias is None
    assert dataclasses.is_dataclass(e)
    for campo in ("visibilidade", "camera", "corte", "preferencias", "guids_fora_modelo", "avisos"):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(e, campo, None)
    assert e == ep.EstadoProjeto(visibilidade=VIS_VAZIA, camera=None, corte=None, preferencias=None)


# ------------------------------------------------------------------ gravar

def test_gravar_formato_das_colecoes():
    lat = ep.gravar_estado_no_lateral(Lateral(), _estado())
    assert isinstance(lat, Lateral)
    ids = lat.ids("visibilidade")
    assert ids == sorted(
        ["elem_" + _cod(g) for g in (G1, G2, G4)]
        + ["cat_IfcSlab", "cat_IfcWall"]
        + ["transp_" + _cod(g) for g in (G1, G3, G4)]
        + ["isolamento"]
    )
    for g in (G1, G2, G4):
        assert lat.obter("visibilidade", "elem_" + _cod(g)) == {"guid": g}
    assert lat.obter("visibilidade", "cat_IfcSlab") == {"classe": "IfcSlab"}
    assert lat.obter("visibilidade", "transp_" + _cod(G1)) == {"guid": G1, "alfa": 0.5}
    assert lat.obter("visibilidade", "transp_" + _cod(G3)) == {"guid": G3, "alfa": 1.0}
    assert lat.obter("visibilidade", "isolamento") == {"guids": sorted([G3, G5])}
    assert lat.obter("camera", "atual") == CAMERA
    assert lat.obter("corte", "atual") == CORTE
    assert lat.obter("preferencias_projeto", "atual") == PREFS
    assert all("$" not in i for i in ids)


def test_gravar_nao_muda_o_lateral_recebido_e_devolve_novo():
    lat = _lat_com({"elem_" + _cod(G5): {"guid": G5}}, camera={"atual": CAMERA}, outra={"x": {"v": 1}})
    antes = lat.canonico()
    novo = ep.gravar_estado_no_lateral(lat, _estado())
    assert novo is not lat
    assert lat.canonico() == antes
    assert novo.canonico() != antes


def test_gravar_substitui_colecoes_do_estado_e_preserva_as_outras():
    lat = Lateral({
        "visibilidade": {
            "elem_" + _cod(G5): {"guid": G5},
            "cat_IfcDoor": {"classe": "IfcDoor"},
            "transp_" + _cod(G5): {"guid": G5, "alfa": 0.3},
            "isolamento": {"guids": [G5]},
        },
        "camera": {"atual": {"lixo": 1}},
        "corte": {"atual": {"lixo": 1}},
        "preferencias_projeto": {"atual": {"lixo": 1}},
        "paredes": {"p1": {"nome": "A"}, "p2": {"nome": "B"}},
        "notas": {"n1": {"texto": "oi"}},
    })
    novo = ep.gravar_estado_no_lateral(lat, _estado(visibilidade=_vis(ocultos=[G1]), camera=None, corte=None))
    assert novo.ids("visibilidade") == ["elem_" + _cod(G1)]  # nada antigo sobrou
    assert novo.obter("camera", "atual") is None and "camera" not in novo.colecoes()
    assert "corte" not in novo.colecoes()
    assert novo.obter("preferencias_projeto", "atual") == PREFS
    assert novo.obter("paredes", "p2") == {"nome": "B"} and novo.ids("paredes") == ["p1", "p2"]
    assert novo.obter("notas", "n1") == {"texto": "oi"}


def test_gravar_estado_vazio_limpa_so_as_colecoes_do_estado():
    lat = _lat_com({"cat_IfcDoor": {"classe": "IfcDoor"}}, camera={"atual": CAMERA}, outra={"x": {"v": 1}})
    novo = ep.gravar_estado_no_lateral(
        lat, ep.EstadoProjeto(visibilidade=VIS_VAZIA, camera=None, corte=None, preferencias=None)
    )
    assert novo.colecoes() == ["outra"]


def test_isolamento_lista_vazia_difere_de_nao_isolado():
    vazio = ep.gravar_estado_no_lateral(Lateral(), _estado(visibilidade=_vis(isolados=[])))
    assert vazio.obter("visibilidade", "isolamento") == {"guids": []}
    nenhum = ep.gravar_estado_no_lateral(Lateral(), _estado(visibilidade=_vis(isolados=None)))
    assert nenhum.obter("visibilidade", "isolamento") is None
    assert ep.ler_estado_do_lateral(vazio).visibilidade["isolados"] == []
    assert ep.ler_estado_do_lateral(nenhum).visibilidade["isolados"] is None


def test_gravar_e_deterministico_e_idempotente():
    a = ep.gravar_estado_no_lateral(Lateral(), _estado())
    b = ep.gravar_estado_no_lateral(Lateral(), _estado())
    assert a.canonico() == b.canonico()
    duas = ep.gravar_estado_no_lateral(a, _estado())
    assert duas.canonico() == a.canonico()
    assert len(duas.ids("visibilidade")) == len(a.ids("visibilidade"))
    json.loads(a.canonico())  # JSON valido


@pytest.mark.parametrize("classe", ["Ifc Wall", "Ifc$Wall", "IfcWall\n", "Ifc/Wall", "ÍfcWall", "Ifc.Wall", "a" * 61])
def test_gravar_recusa_classe_invalida(classe):
    lat = _lat_com({"elem_" + _cod(G5): {"guid": G5}})
    antes = lat.canonico()
    with pytest.raises(MSG):
        ep.gravar_estado_no_lateral(lat, _estado(visibilidade=_vis(cats=[classe])))
    assert lat.canonico() == antes


def test_gravar_aceita_classe_com_hifen_underscore_e_limite_de_64():
    classes = ["Ifc_Wall-2", "a" * 60]  # "cat_" + 60 = 64
    lat = ep.gravar_estado_no_lateral(Lateral(), _estado(visibilidade=_vis(cats=classes)))
    assert all(lat.obter("visibilidade", "cat_" + c) == {"classe": c} for c in classes)
    assert ep.ler_estado_do_lateral(lat).visibilidade["categorias_ocultas"] == sorted(classes)


@pytest.mark.parametrize("campo,valor", [
    ("ocultos", ["curto"]),
    ("ocultos", ["a" * 21 + "-"]),
    ("ocultos", [5]),
    ("isolados", ["x" * 23]),
])
def test_gravar_recusa_guid_invalido(campo, valor):
    vis = _vis()
    vis[campo] = valor
    with pytest.raises(MSG):
        ep.gravar_estado_no_lateral(Lateral(), _estado(visibilidade=vis))


def test_gravar_recusa_guid_invalido_em_transparentes():
    vis = _vis()
    vis["transparentes"] = {"curto": 0.5}
    with pytest.raises(MSG):
        ep.gravar_estado_no_lateral(Lateral(), _estado(visibilidade=vis))


@pytest.mark.parametrize("vis", [
    None, [], {"versao": 1}, {**VIS_VAZIA, "extra": 1}, {**VIS_VAZIA, "versao": 2},
    {**VIS_VAZIA, "transparentes": {G1: 0.0}}, {**VIS_VAZIA, "transparentes": {G1: 1.5}},
    {**VIS_VAZIA, "transparentes": {G1: True}}, {**VIS_VAZIA, "ocultos": "x"},
])
def test_gravar_recusa_visibilidade_malformada(vis):
    lat = _lat_com({"elem_" + _cod(G5): {"guid": G5}})
    antes = lat.canonico()
    with pytest.raises(MSG):
        ep.gravar_estado_no_lateral(lat, _estado(visibilidade=vis))
    assert lat.canonico() == antes


@pytest.mark.parametrize("campo,valor", [
    ("camera", {**CAMERA, "extra": 1}),
    ("camera", {**CAMERA, "distancia": -1.0}),
    ("corte", {**CORTE, "modo": "x"}),
    ("corte", {**CORTE, "versao": 3}),
    ("preferencias", {**PREFS, "unidade_comprimento": "pol"}),
    ("preferencias", {**PREFS, "atalhos": {"cortar": "q"}}),
])
def test_gravar_recusa_camera_corte_preferencias_malformados(campo, valor):
    lat = _lat_com({"elem_" + _cod(G5): {"guid": G5}}, camera={"atual": CAMERA})
    antes = lat.canonico()
    with pytest.raises(MSG):
        ep.gravar_estado_no_lateral(lat, _estado(**{campo: valor}))
    assert lat.canonico() == antes
