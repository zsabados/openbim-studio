# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atalho de desenvolvimento para `openbim_app.viewport.viewport_qrhi.foto_arquivo`.

Troca `sys.modules[__name__]` pelo modulo real (o mesmo objeto) para nao duplicar o modulo.
Poe `app/` e `geometria/` no caminho so quando faltam, uma vez cada."""
import importlib
import sys
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[2]
for _p in (str(_RAIZ / "app"), str(_RAIZ / "geometria")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

if __name__ == "__main__":
    import runpy
    runpy.run_module("openbim_app.viewport.viewport_qrhi.foto_arquivo", run_name="__main__", alter_sys=True)
else:
    sys.modules[__name__] = importlib.import_module("openbim_app.viewport.viewport_qrhi.foto_arquivo")
