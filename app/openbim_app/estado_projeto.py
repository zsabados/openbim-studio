# SPDX-License-Identifier: AGPL-3.0-or-later
"""Serializacao pura do estado do projeto (sem Qt, sem I/O de disco)."""
from __future__ import annotations

import math
import re
from typing import Any

from openbim_app.camera_3d import EstadoCamera

_RE_GUID = re.compile(r"[0-9A-Za-z_$]{22}")
_RE_ID = re.compile(r"[0-9A-Za-z_-]{22}")
_CHAVES_CAMERA = frozenset(
    {"versao", "alvo", "distancia", "azimute", "elevacao", "fov"}
)


class EstadoProjetoInvalido(ValueError):
    """Dado de estado do projeto malformado ou fora do formato esperado."""


def _numero_finito(valor: Any, nome: str) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise EstadoProjetoInvalido(f"{nome} deve ser numero finito")
    num = float(valor)
    if not math.isfinite(num):
        raise EstadoProjetoInvalido(f"{nome} deve ser finito")
    return num


def codificar_guid_id(guid: str) -> str:
    """Codifica um GlobalId IFC (22 chars) em id seguro para o Lateral."""
    if not isinstance(guid, str) or _RE_GUID.fullmatch(guid) is None:
        raise EstadoProjetoInvalido(f"GlobalId invalido: {guid!r}")
    return guid.replace("$", "-")


def decodificar_guid_id(ident: str) -> str:
    """Decodifica um id do Lateral (22 chars, sem '$') de volta para GlobalId IFC."""
    if not isinstance(ident, str) or _RE_ID.fullmatch(ident) is None:
        raise EstadoProjetoInvalido(f"Id de GUID invalido: {ident!r}")
    return ident.replace("-", "$")


def _arredondar_camera(valor: Any, nome: str) -> float:
    return round(_numero_finito(valor, nome), 6) + 0.0


def capturar_camera(estado: EstadoCamera) -> dict[str, Any]:
    """Captura `EstadoCamera` como dict JSON puro (6 casas decimais, sem `proporcao`)."""
    if not isinstance(estado, EstadoCamera):
        raise EstadoProjetoInvalido("estado deve ser EstadoCamera")
    if len(estado.alvo) != 3:
        raise EstadoProjetoInvalido("alvo deve ter 3 coordenadas")

    alvo = [_arredondar_camera(c, "alvo") for c in estado.alvo]
    return {
        "versao": 1,
        "alvo": alvo,
        "distancia": _arredondar_camera(estado.distancia, "distancia"),
        "azimute": _arredondar_camera(estado.azimute, "azimute"),
        "elevacao": _arredondar_camera(estado.elevacao, "elevacao"),
        "fov": _arredondar_camera(estado.fov, "fov"),
    }


def restaurar_camera(dados: dict[str, Any]) -> EstadoCamera:
    """Restaura `EstadoCamera` a partir de dict JSON puro."""
    if not isinstance(dados, dict):
        raise EstadoProjetoInvalido("dados de camera devem ser dict")

    chaves = set(dados.keys())
    if chaves != _CHAVES_CAMERA:
        faltantes = sorted(_CHAVES_CAMERA - chaves)
        extras = sorted(chaves - _CHAVES_CAMERA)
        raise EstadoProjetoInvalido(
            f"chaves de camera invalidas (faltantes={faltantes}, extras={extras})"
        )

    versao = dados["versao"]
    if isinstance(versao, bool) or not isinstance(versao, int) or versao != 1:
        raise EstadoProjetoInvalido(f"versao de camera invalida: {versao!r}")

    alvo_bruto = dados["alvo"]
    if not isinstance(alvo_bruto, list) or len(alvo_bruto) != 3:
        raise EstadoProjetoInvalido("alvo deve ser lista de 3 numeros")
    alvo = (
        _numero_finito(alvo_bruto[0], "alvo[0]"),
        _numero_finito(alvo_bruto[1], "alvo[1]"),
        _numero_finito(alvo_bruto[2], "alvo[2]"),
    )

    distancia = _numero_finito(dados["distancia"], "distancia")
    if distancia <= 0.0:
        raise EstadoProjetoInvalido(f"distancia deve ser > 0: {distancia!r}")

    azimute = _numero_finito(dados["azimute"], "azimute")

    elevacao = _numero_finito(dados["elevacao"], "elevacao")
    if abs(elevacao) >= 90.0:
        raise EstadoProjetoInvalido(f"abs(elevacao) deve ser < 90: {elevacao!r}")

    fov = _numero_finito(dados["fov"], "fov")
    if not (0.0 < fov < 180.0):
        raise EstadoProjetoInvalido(f"fov deve estar em (0, 180): {fov!r}")

    return EstadoCamera(
        alvo=alvo,
        distancia=distancia,
        azimute=azimute,
        elevacao=elevacao,
        fov=fov,
    )
