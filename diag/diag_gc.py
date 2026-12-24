# SPDX-License-Identifier: AGPL-3.0-or-later
import gc, os
def pytest_collection_finish(session):
    if os.environ.get("GCMAIN"):
        gc.disable()  # o conftest ja coleta na principal a cada teste
