# SPDX-License-Identifier: AGPL-3.0-or-later
import gc, os, sys, threading
_t = ["?"]
def _cb(fase, info):
    if fase == "stop" and info["collected"] and threading.current_thread() is not threading.main_thread():
        open("gcfora.txt", "a").write(f"GCFORA {threading.current_thread().name} {info['collected']} {_t[0]}\n")
def pytest_runtest_logstart(nodeid, location):
    _t[0] = nodeid
def pytest_collection_finish(session):
    if os.environ.get("GCMAIN"):
        gc.disable()  # o conftest ja coleta na principal a cada teste
    else:
        gc.callbacks.append(_cb)
