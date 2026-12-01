# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atalho de desenvolvimento para `openbim_app.viewport.formato_malha`.

Troca `sys.modules[__name__]` pelo modulo real para nao duplicar o formato (DTYPE_VERTICE, LoteMalha).
Poe `app/` e `geometria/` no caminho so quando faltam, uma vez cada."""
import importlib
import sys
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]
for _p in (str(_RAIZ / "app"), str(_RAIZ / "geometria")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

if __name__ == "__main__":
    import runpy
    runpy.run_module("openbim_app.viewport.formato_malha", run_name="__main__", alter_sys=True)
else:
    sys.modules[__name__] = importlib.import_module("openbim_app.viewport.formato_malha")
