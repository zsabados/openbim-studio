# SPDX-License-Identifier: AGPL-3.0-or-later
"""Caminhos padrao e configuraveis para projetos, recuperacao e configuracao do usuario.

Precedencia para projetos e recuperacao: variavel de ambiente (`OBIM_PASTA_PROJETOS`,
`OBIM_PASTA_RECUPERACAO`; vazia equivale a ausente) > `config.json` na pasta de
configuracao > padrao do sistema. A pasta de configuracao usa `OBIM_PASTA_CONFIG` ou
o padrao do sistema. Nenhuma funcao de consulta cria pastas; use `garantir`.
"""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

from openbim_app import diario

_ARQ_CONFIG = "config.json"


class ErroCaminho(OSError):
    """Falha ao ler configuracao de caminhos ou ao garantir uma pasta no disco."""


def _home() -> Path:
    try:
        return Path.home()
    except RuntimeError as err:
        raise ErroCaminho(f"Nao foi possivel determinar a pasta do usuario: {err}") from err


def _normalizar(valor: str) -> Path:
    try:
        return Path(valor).expanduser().absolute()
    except RuntimeError as err:
        raise ErroCaminho(f"Nao foi possivel resolver o caminho {valor}: {err}") from err


def _ler_config() -> tuple[dict, Path]:
    arq = pasta_configuracao() / _ARQ_CONFIG
    try:
        bruto = arq.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, arq
    except (OSError, UnicodeDecodeError) as err:
        raise ErroCaminho(f"Nao foi possivel ler o arquivo de configuracao {arq}: {err}") from err
    try:
        dados = json.loads(bruto)
    except json.JSONDecodeError as err:
        raise ErroCaminho(f"Arquivo de configuracao {arq} contem JSON invalido: {err}") from err
    if not isinstance(dados, dict):
        raise ErroCaminho(f"Arquivo de configuracao {arq} deve conter um objeto JSON.")
    return dados, arq


def _resolver(chave_env: str, chave_cfg: str, padrao: Callable[[], Path]) -> Path:
    da_env = os.environ.get(chave_env)
    if da_env:
        return _normalizar(da_env)
    dados, arq = _ler_config()
    if chave_cfg in dados:
        valor = dados[chave_cfg]
        if not isinstance(valor, str) or not valor.strip():
            raise ErroCaminho(
                f"Valor invalido para a chave '{chave_cfg}' no arquivo de configuracao {arq}: esperado texto."
            )
        return _normalizar(valor)
    return padrao()


def pasta_configuracao() -> Path:
    """Devolve a pasta de configuracao do usuario sem cria-la."""
    forcada = os.environ.get("OBIM_PASTA_CONFIG")
    if forcada:
        return _normalizar(forcada)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        raiz = _normalizar(base) if base else _home() / "AppData" / "Roaming"
        return raiz / "OpenBIM Studio"
    if sys.platform == "darwin":
        return _home() / "Library" / "Application Support" / "OpenBIM Studio"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    raiz = _normalizar(xdg) if xdg else _home() / ".config"
    return raiz / "openbim-studio"


def pasta_projetos() -> Path:
    """Devolve a pasta padrao de projetos sem cria-la."""
    return _resolver("OBIM_PASTA_PROJETOS", "pasta_projetos", lambda: _home() / "OpenBIM Studio")


def pasta_recuperacao() -> Path:
    """Devolve a pasta de recuperacao e diario local sem cria-la."""
    return _resolver("OBIM_PASTA_RECUPERACAO", "pasta_recuperacao", diario.pasta_base)


def pasta_sem_nome() -> Path:
    """Pasta dos projetos sem nome ainda nao salvos; nao a cria."""
    return pasta_recuperacao() / "sem_nome"


def garantir(pasta: str | os.PathLike[str]) -> Path:
    """Garante que `pasta` exista (criando pais se necessario) e devolve o `Path`."""
    alvo = Path(pasta)
    try:
        alvo.mkdir(parents=True, exist_ok=True)
    except OSError as err:
        raise ErroCaminho(f"Nao foi possivel criar a pasta {alvo}: {err}") from err
    return alvo
