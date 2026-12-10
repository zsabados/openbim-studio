# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C8: encerramento seguro de openbim_app.main com leitura IFC em thread."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
IFC_AMOSTRA = RAIZ / "tests" / "amostras" / "casa-simples.ifc"

_RUNNER = r"""
import _thread
import atexit
import os
import sys
import threading
import time
from pathlib import Path

import ifcopenshell
from PySide6.QtCore import QTimer

from openbim_app import main as app_main
from openbim_app.main_window import MainWindow

modo = os.environ["C8_MODO"]
ifc_path = os.environ["C8_IFC"]
espera_s = float(os.environ.get("C8_ESPERA_S", "0"))
feito_path = os.environ.get("C8_FEITO", "")
inseguro_path = os.environ.get("C8_INSEGURO", "")
com_fantasma = os.environ.get("C8_FANTASMA") == "1"

entrou = threading.Event()
fechou = threading.Event()
thread_ifc = []


def _checar_atexit():
    if inseguro_path and thread_ifc and thread_ifc[0].is_alive():
        Path(inseguro_path).write_text("THREAD_IFC_VIVA_NO_ATEXIT", encoding="utf-8")


atexit.register(_checar_atexit)

if modo in ("curta", "presa"):
    orig_open = ifcopenshell.open
    usado = [False]

    def _open_gancho(*args, **kwargs):
        if threading.current_thread() is not threading.main_thread() and not usado[0]:
            usado[0] = True
            thread_ifc.append(threading.current_thread())
            entrou.set()
            fechou.wait(timeout=5.0)
            if modo == "curta":
                time.sleep(espera_s)
                res = orig_open(*args, **kwargs)
                if feito_path:
                    tmp = Path(feito_path + ".tmp")
                    with open(tmp, "w", encoding="utf-8") as fh:
                        fh.write("CONCLUIDO")
                        fh.flush()
                        os.fsync(fh.fileno())
                    os.replace(tmp, feito_path)
                return res
            fim = time.monotonic() + espera_s
            while time.monotonic() < fim:
                orig_open(ifc_path)
                time.sleep(0.005)
        return orig_open(*args, **kwargs)

    ifcopenshell.open = _open_gancho

orig_show = MainWindow.show


def _criar_fantasma():
    if not com_fantasma:
        return
    _thread.start_new_thread(threading.current_thread, ())
    prazo_fantasma = time.monotonic() + 2.0
    while not any(isinstance(t, threading._DummyThread) for t in threading.enumerate()):
        if time.monotonic() >= prazo_fantasma:
            raise RuntimeError("nao criou _DummyThread antes de fechar")
        time.sleep(0.005)


def _show_gancho(self):
    orig_show(self)
    if modo == "limpo":
        def _fechar():
            _criar_fantasma()
            print("C8_FECHANDO", flush=True)
            self.close()

        QTimer.singleShot(0, _fechar)
        return

    def _disparar():
        self.abrir_projeto_ui(ifc_path)
        timer = QTimer(self)
        timer.setInterval(15)

        def _poll():
            if entrou.is_set():
                timer.stop()
                _criar_fantasma()
                print("C8_FECHANDO", flush=True)
                self.close()
                fechou.set()

        timer.timeout.connect(_poll)
        timer.start()

    QTimer.singleShot(0, _disparar)


MainWindow.show = _show_gancho
sys.exit(app_main.main(["openbim"]))
"""


def _ambiente_isolado(tmp_path: Path, extras: dict[str, str]) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": f"{RAIZ / 'app'}{os.pathsep}{RAIZ / 'geometria'}",
            "QT_QPA_PLATFORM": "offscreen",
            "OPENBIM_SEM_DIALOGO": "1",
            "LC_ALL": "C",
            "PYTHONUNBUFFERED": "1",
            "OPENBIM_LOG_DIR": str(tmp_path / "logs"),
            "OBIM_PASTA_CONFIG": str(tmp_path / "config"),
            "OBIM_PASTA_PROJETOS": str(tmp_path / "projetos"),
            "OBIM_PASTA_RECUPERACAO": str(tmp_path / "recuperacao"),
            "OBIM_PASTA_LOCAL": str(tmp_path / "local"),
        }
    )
    env.update(extras)
    return env


def _rodar_cenario(
    tmp_path: Path,
    modo: str,
    *,
    espera_s: float = 0.0,
    timeout_s: float = 16.0,
    fantasma: bool = False,
) -> tuple[int, float, str, Path, Path]:
    obra = tmp_path / "obra"
    obra.mkdir(parents=True, exist_ok=True)
    ifc_copia = obra / "casa.ifc"
    shutil.copy2(IFC_AMOSTRA, ifc_copia)

    feito = tmp_path / "feito.txt"
    inseguro = tmp_path / "inseguro.txt"
    env = _ambiente_isolado(
        tmp_path,
        {
            "C8_MODO": modo,
            "C8_IFC": str(ifc_copia),
            "C8_ESPERA_S": str(espera_s),
            "C8_FEITO": str(feito),
            "C8_INSEGURO": str(inseguro),
            "C8_FANTASMA": "1" if fantasma else "0",
        },
    )

    proc = subprocess.Popen(
        [sys.executable, "-c", _RUNNER],
        cwd=str(RAIZ),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    fechando_ev = threading.Event()
    t_fechando = [0.0]
    linhas_out: list[str] = []

    def _ler_stdout() -> None:
        assert proc.stdout is not None
        for linha in proc.stdout:
            linhas_out.append(linha)
            if "C8_FECHANDO" in linha and not fechando_ev.is_set():
                t_fechando[0] = time.monotonic()
                fechando_ev.set()

    leitor = threading.Thread(target=_ler_stdout, daemon=True)
    leitor.start()

    try:
        if not fechando_ev.wait(timeout=15.0):
            proc.kill()
            _, err = proc.communicate(timeout=5.0)
            raise AssertionError(
                f"Subprocesso ({modo}) nao chegou ao fechamento. rc={proc.returncode} "
                f"stdout={''.join(linhas_out)!r} stderr={err!r}"
            )
        try:
            rc = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            proc.kill()
            _, err = proc.communicate(timeout=5.0)
            raise AssertionError(
                f"Encerramento ({modo}) travou alem de {timeout_s:.1f}s. stderr={err!r}"
            )
        duracao = time.monotonic() - t_fechando[0]
        leitor.join(timeout=2.0)
        err = proc.stderr.read() if proc.stderr is not None else ""
        return rc, duracao, err, feito, inseguro
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5.0)


def test_fechar_sem_threads_pendentes_sem_atraso(tmp_path):
    rc, duracao, err, _, _ = _rodar_cenario(tmp_path, "limpo", timeout_s=10.0)
    assert rc == 0, f"saida anormal sem threads pendentes: rc={rc}, stderr={err!r}"
    assert duracao < 2.0, f"fechamento limpo atrasou {duracao:.2f}s (esperado < 2.0s)"


def test_fechar_durante_leitura_ifc_conclui_dentro_do_prazo(tmp_path):
    rc, duracao, err, feito, inseguro = _rodar_cenario(
        tmp_path, "curta", espera_s=0.6, timeout_s=12.0
    )
    assert rc == 0, f"encerramento com leitura curta caiu: rc={rc}, stderr={err!r}"
    assert feito.exists() and feito.read_text(encoding="utf-8") == "CONCLUIDO", (
        "thread dentro do prazo foi cortada antes de concluir gravacao/leitura"
    )
    assert not inseguro.exists(), "interpretador finalizou com thread IFC ainda viva"
    assert duracao < 5.0, f"espera excessiva apos thread curta terminar: {duracao:.2f}s"


def test_fechar_durante_leitura_ifc_presa_espera_limitada_sem_queda(tmp_path):
    rc, duracao, err, _, inseguro = _rodar_cenario(
        tmp_path, "presa", espera_s=60.0, timeout_s=16.0
    )
    assert rc == 0, f"encerramento com leitura IFC ativa caiu ou saiu anormal: rc={rc}, stderr={err!r}"
    assert not inseguro.exists(), (
        "interpretador Python finalizou enquanto thread de leitura IFC ainda estava viva (risco de SIGSEGV)"
    )
    assert duracao <= 15.0, f"espera nao foi limitada a ~10s + folga: {duracao:.2f}s"


def test_fechar_com_thread_fantasma_sai_limpo(tmp_path):
    rc, duracao, err, _, _ = _rodar_cenario(
        tmp_path, "limpo", timeout_s=10.0, fantasma=True
    )
    assert rc == 0, f"saida anormal com _DummyThread: rc={rc}, stderr={err!r}"
    assert "Traceback" not in err, f"excecao inesperada com _DummyThread: stderr={err!r}"
    assert duracao < 2.0, f"fechamento com _DummyThread atrasou {duracao:.2f}s (esperado < 2.0s)"


def test_fechar_com_thread_fantasma_e_leitura_ifc_presa_sem_queda(tmp_path):
    rc, duracao, err, _, inseguro = _rodar_cenario(
        tmp_path, "presa", espera_s=60.0, timeout_s=16.0, fantasma=True
    )
    assert rc == 0, (
        f"encerramento com _DummyThread e leitura IFC presa caiu ou saiu anormal: rc={rc}, stderr={err!r}"
    )
    assert "Traceback" not in err, (
        f"excecao inesperada com _DummyThread e leitura IFC presa: stderr={err!r}"
    )
    assert not inseguro.exists(), (
        "interpretador Python finalizou enquanto thread de leitura IFC ainda estava viva (risco de SIGSEGV)"
    )
    assert duracao <= 15.0, f"espera nao foi limitada a ~10s + folga: {duracao:.2f}s"
