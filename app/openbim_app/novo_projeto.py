# SPDX-License-Identifier: AGPL-3.0-or-later
"""Modelo de projeto como dado: formato, leitura e validacao (JSON em `modelos_projeto/`).

Um texto do modelo e uma string ou um objeto {idioma: texto} com `en`; `texto` escolhe o idioma.
`elevation` e sempre em metros.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, fields
from pathlib import Path

from openbim_app.estado_projeto import _UNIDADES_COMPRIMENTO
from openbim_app.registro import log

PASTA_MODELOS = Path(__file__).parent / "modelos_projeto"
# lista recomendada de IfcMaterial.Category (buildingSMART)
_CATEGORIAS = ("concrete", "steel", "aluminium", "block", "brick", "stone", "wood", "glass",
               "gypsum", "plastic", "earth")


class ModeloInvalido(ValueError):
    """Arquivo de modelo de projeto ilegivel ou fora do formato."""


@dataclass(frozen=True)
class Modelo:
    format: str
    version: int
    name: str | dict
    region: str | None
    schema: str
    length_unit: str
    display_unit: str
    site: str | dict
    building: str | dict
    storeys: tuple[dict, ...]
    materials: tuple[dict, ...]
    plan_views: dict


def texto(valor: str | dict, idioma: str) -> str:
    """Texto no idioma pedido; senao na lingua (`pt`), senao em `en`."""
    if isinstance(valor, str):
        return valor
    return valor.get(idioma) or valor.get(idioma.split("_")[0]) or valor["en"]


def ler_modelo(caminho: str | Path) -> Modelo:
    caminho = Path(caminho)

    def exigir(ok, campo):
        if not ok:
            raise ModeloInvalido(f"{caminho.name}: campo invalido: {campo}")

    def objeto(valor, chaves, campo):
        exigir(isinstance(valor, dict), campo)
        sobra_ou_falta = set(valor) ^ set(chaves)
        exigir(not sobra_ou_falta, f"{campo}: {', '.join(sorted(sobra_ou_falta))}")

    def textual(valor, campo, contem=""):
        exigir(not isinstance(valor, dict) or "en" in valor, campo)
        for t in valor.values() if isinstance(valor, dict) else [valor]:
            exigir(isinstance(t, str) and t.strip() and contem in t, campo)

    def lista(valor, chaves, campo):
        exigir(isinstance(valor, list), campo)
        for item in valor:
            objeto(item, chaves, campo)
            textual(item["name"], f"{campo}.name")
        nomes = [item["name"] for item in valor]
        # unicidade vale em cada idioma, ja com a queda para `en`
        for idioma in {"en"}.union(*(n for n in nomes if isinstance(n, dict))):
            exigir(len({texto(n, idioma) for n in nomes}) == len(nomes), f"{campo}.name repetido")

    try:
        dados = json.loads(caminho.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as err:
        raise ModeloInvalido(f"{caminho.name}: nao foi possivel ler: {err}") from err
    objeto(dados, [f.name for f in fields(Modelo)], "modelo")
    exigir(dados["format"] == "obim-project-template", "format")
    exigir(type(dados["version"]) is int and dados["version"] == 1, "version")
    exigir(dados["schema"] == "IFC4", "schema")
    exigir(dados["length_unit"] in ("MILLIMETRE", "METRE"), "length_unit")
    unidade = dados["display_unit"]
    exigir(isinstance(unidade, str) and unidade in _UNIDADES_COMPRIMENTO, "display_unit")
    regiao = dados["region"]
    exigir(regiao is None or (isinstance(regiao, str) and re.fullmatch("[A-Z]{2}", regiao)), "region")
    for campo in ("name", "site", "building"):
        textual(dados[campo], campo)

    lista(dados["storeys"], ("name", "elevation"), "storeys")
    exigir(1 <= len(dados["storeys"]) <= 50, "storeys")
    anterior = None
    for pavimento in dados["storeys"]:
        cota = pavimento["elevation"]
        # a faixa recusa tambem nan, inf e inteiro que nao cabe em float
        exigir(type(cota) in (int, float) and -sys.float_info.max <= cota <= sys.float_info.max,
               "storeys.elevation")
        exigir(anterior is None or cota > anterior, "storeys.elevation fora de ordem")
        anterior = cota

    lista(dados["materials"], ("name", "category"), "materials")
    for material in dados["materials"]:
        exigir(material["category"] in _CATEGORIAS, "materials.category")

    plantas = dados["plan_views"]
    objeto(plantas, ("name", "scale"), "plan_views")
    textual(plantas["name"], "plan_views.name", contem="{storey}")
    escala = plantas["scale"]
    exigir(isinstance(escala, str) and re.fullmatch("1:[1-9][0-9]*", escala), "plan_views.scale")

    dados["storeys"] = tuple(dados["storeys"])
    dados["materials"] = tuple(dados["materials"])
    return Modelo(**dados)


def listar_modelos(pasta: str | Path | None = None) -> list[Modelo]:
    """Modelos validos da pasta; arquivo ruim fica de fora e vai ao registro."""
    modelos = []
    for caminho in sorted(Path(pasta or PASTA_MODELOS).glob("*.json")):
        try:
            modelos.append(ler_modelo(caminho))
        except ModeloInvalido as err:
            log.warning("Modelo de projeto ignorado: %s", err)
    return modelos
