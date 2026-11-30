# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atalho de desenvolvimento para `openbim_app.viewport.viewport_qrhi.selecao`.

Reexporta os nomes publicos (os mesmos objetos) e `malha_de_ifc`, que mora em `obim_geometria`.
Ninguem faz monkeypatch em `selecao`: por isso aqui basta reexportar, sem trocar `sys.modules[__name__]`."""
import sys
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[2]
for _p in (str(_RAIZ / "app"), str(_RAIZ / "geometria")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from openbim_app.viewport.viewport_qrhi.selecao import *  # noqa: F401,F403
from obim_geometria.malha_ifc import malha_de_ifc  # noqa: F401
