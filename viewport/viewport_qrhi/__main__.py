# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atalho de desenvolvimento para `openbim_app.viewport.viewport_qrhi.__main__`.

Como script (`python -m viewport_qrhi`), executa o modulo real com `runpy`."""
import importlib
import sys
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[2]
for _p in (str(_RAIZ / "app"), str(_RAIZ / "geometria")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

if __name__ == "__main__":
    import runpy
    runpy.run_module("openbim_app.viewport.viewport_qrhi.__main__", run_name="__main__", alter_sys=True)
else:
    sys.modules[__name__] = importlib.import_module("openbim_app.viewport.viewport_qrhi.__main__")
