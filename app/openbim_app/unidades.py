# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unidade de comprimento mostrada na tela e conversao (sem Qt). O arquivo IFC nunca muda."""
from __future__ import annotations

import ifcopenshell.util.unit as ifc_unit

_METROS = {"mm": 0.001, "cm": 0.01, "dm": 0.1, "m": 1.0, "km": 1000.0, "ft": 0.3048}
_CASAS = {"m": 2, "cm": 1, "mm": 0}


def unidade_mostrada(preferencia, arquivo) -> tuple[str, float]:
    """(simbolo, metros por unidade): a preferencia do projeto; vazia, a do IFC; sem nenhuma, m."""
    if preferencia in _METROS:
        return preferencia, _METROS[preferencia]
    unidade = ifc_unit.get_project_unit(arquivo, "LENGTHUNIT")
    if unidade is None:
        return "m", 1.0
    return ifc_unit.get_unit_symbol(unidade), ifc_unit.calculate_unit_scale(arquivo)


def converter(valor, escala_arquivo: float, metros_por_unidade: float) -> float:
    return valor * escala_arquivo / metros_por_unidade


def numero(valor: float, simbolo: str, casas: int | None = None) -> str:
    """Numero ja na unidade `simbolo`, com virgula e sem "-0"; fora de m, cm e mm, ate 4 casas."""
    casas = _CASAS.get(simbolo) if casas is None else casas
    texto = f"{valor:.{4 if casas is None else casas}f}"
    if casas is None:
        texto = texto.rstrip("0").rstrip(".")
    if not texto.strip("-0."):
        texto = texto.lstrip("-")
    return texto.replace(".", ",")


def formatar(valor_em_metros: float, simbolo: str, casas: int | None = None) -> str:
    return f"{numero(valor_em_metros / _METROS[simbolo], simbolo, casas)} {simbolo}"
