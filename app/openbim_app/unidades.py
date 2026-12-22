# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unidade de comprimento mostrada na tela e conversao (sem Qt). O arquivo IFC nunca muda."""
from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Decimal, localcontext

import ifcopenshell.util.unit as ifc_unit

_METROS = {"mm": 0.001, "cm": 0.01, "dm": 0.1, "m": 1.0, "km": 1000.0, "ft": 0.3048, "in": 0.0254}


def metros_por(simbolo: str) -> float:
    if simbolo not in _METROS:
        raise ValueError(f"unidade desconhecida: {simbolo!r}")
    return _METROS[simbolo]
_SUP = {"m²": 1.0, "cm²": 1e-4, "mm²": 1e-6, "m³": 1.0, "cm³": 1e-6, "mm³": 1e-9}  # SI por unidade (m², m³)
_CASAS = {"m": 2, "cm": 1, "mm": 0, "m²": 2, "cm²": 1, "mm²": 0, "m³": 2, "cm³": 1, "mm³": 0}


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
    """Numero ja na unidade `simbolo`, com virgula e sem "-0"; arredonda meio para longe do zero.

    Sem `casas`: padrao da unidade; fora da tabela, ate 4 casas sem zeros a direita.
    """
    casas = _CASAS.get(simbolo) if casas is None else casas
    if not math.isfinite(valor):
        return str(float(valor))
    with localcontext() as ctx:
        ctx.prec = 400  # 1e308 com casas cabe folgado; nunca levanta por tamanho
        d = Decimal(repr(float(valor))).quantize(Decimal(1).scaleb(-(4 if casas is None else casas)), ROUND_HALF_UP)
    texto = format(d, "f")
    if casas is None:
        texto = texto.rstrip("0").rstrip(".")
    if not texto.strip("-0."):
        texto = texto.lstrip("-")
    return texto.replace(".", ",")


def formatar(valor_si: float, simbolo: str, casas: int | None = None) -> str:
    """`valor_si` em m, m² ou m³ (conforme o simbolo); simbolo desconhecido = ValueError."""
    fator = {**_METROS, **_SUP}.get(simbolo)
    if fator is None:
        raise ValueError(f"unidade desconhecida: {simbolo!r}")
    return f"{numero(valor_si / fator, simbolo, casas)} {simbolo}"


def escolhas(preferencias, arquivo) -> dict[str, tuple[str, float, int | None]]:
    """{grandeza: (simbolo, SI por unidade, casas)} para comprimento, area e volume; None vira o padrao."""
    pref = preferencias or {}
    simbolo, metros = unidade_mostrada(pref.get("unidade_comprimento"), arquivo)
    por = {"comprimento": (simbolo, metros)}
    for nome, potencia, sufixo in (("area", 2, "²"), ("volume", 3, "³")):
        s = pref.get(f"unidade_{nome}")
        por[nome] = (s, _SUP[s]) if s in _SUP else (simbolo + sufixo, metros**potencia)
    casas = pref.get("casas") or {}
    ok = lambda c: type(c) is int and 0 <= c <= 6  # noqa: E731
    return {n: (s, f, c if ok(c := casas.get(n)) else _CASAS.get(s)) for n, (s, f) in por.items()}


_NUM_PARTE_RE = re.compile(r"(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?")


def ler_comprimento(texto: str, simbolo: str) -> float:
    """Numero ou soma/subtracao digitado na unidade `simbolo` (virgula ou ponto, sinal, simbolo opcional no fim); invalido = ValueError."""
    t = texto.strip()
    if simbolo and t.endswith(simbolo):
        t = t[: -len(simbolo)].strip()
    if not t:
        raise ValueError(f"numero invalido: {texto!r}")
    pos, total, primeiro = 0, 0.0, True
    while pos < len(t):
        while pos < len(t) and t[pos].isspace():
            pos += 1
        if pos >= len(t):
            break
        if t[pos] in "+-":
            sinal = 1.0 if t[pos] == "+" else -1.0
            pos += 1
            while pos < len(t) and t[pos].isspace():
                pos += 1
            if pos >= len(t) or t[pos] in "+-":
                raise ValueError(f"numero invalido: {texto!r}")
        elif primeiro:
            sinal = 1.0
        else:
            raise ValueError(f"numero invalido: {texto!r}")
        primeiro = False
        m = _NUM_PARTE_RE.match(t, pos)
        if m is None:
            raise ValueError(f"numero invalido: {texto!r}")
        total += sinal * float(m.group(0).replace(",", "."))
        pos = m.end()
    if not math.isfinite(total):
        raise ValueError(f"numero invalido: {texto!r}")
    return total
