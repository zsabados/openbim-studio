# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes do cartao F1-S09-C1: abrir arquivo passado por argumento."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from openbim_app.main import _extrair_arquivo_argumento

RAIZ = Path(__file__).resolve().parents[1]
_TIMEOUT = 60

_SCRIPT_MAIN = """
import json
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from openbim_app import registro
from openbim_app.main import main
from openbim_app.main_window import MainWindow

saida_json = Path(sys.argv[1])
modo = sys.argv[2]
argv = json.loads(sys.argv[3])

eventos = []
chamadas = []
janelas = []
orig_init = MainWindow.__init__
orig_show = MainWindow.show


def init_spy(self, *args, **kwargs):
    orig_init(self, *args, **kwargs)
    self.show_error_dialogs = False
    janelas.append(self)


def show_spy(self):
    eventos.append("show")
    orig_show(self)
    QTimer.singleShot(50, self.close)


MainWindow.__init__ = init_spy
MainWindow.show = show_spy

if modo == "normal":
    MainWindow.abrir_argumento = lambda self, c: chamadas.append(str(c))
elif modo == "abrir_fecha":
    MainWindow.abrir_projeto_ui = lambda self, c: (
        eventos.append(["abrir", str(Path(c))]),
        self.close(),
    )
elif modo == "erro_abrir":
    MainWindow.abrir_projeto_ui = lambda self, c: chamadas.append(str(c))

try:
    rc = main(argv)
finally:
    win = janelas[-1] if janelas else None
    dados = {
        "rc": rc,
        "eventos": eventos,
        "chamadas": chamadas,
        "last_error": win.last_error if win is not None else None,
        "status_msg": win.statusBar().currentMessage() if win is not None else None,
    }
    saida_json.write_text(json.dumps(dados), encoding="utf-8")
    registro.parar()
"""


def _env_subprocesso(tmp_path: Path, **extras: str) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("APPIMAGE", None)
    env["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "app"), str(RAIZ / "geometria")])
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["LC_ALL"] = "C"
    env["OPENBIM_SEM_DIALOGO"] = "1"
    env["OPENBIM_LOG_DIR"] = str(tmp_path / "logs-openbim")
    env["OBIM_PASTA_CONFIG"] = str(tmp_path / "config-openbim")
    env["XDG_CONFIG_HOME"] = str(tmp_path / "xdg-config")
    env["XDG_DATA_HOME"] = str(tmp_path / "xdg-data")
    env["XDG_STATE_HOME"] = str(tmp_path / "xdg-state")
    env["XDG_CACHE_HOME"] = str(tmp_path / "xdg-cache")
    env.update(extras)
    return env


def _rodar_main_subprocesso(tmp_path: Path, modo: str, argv: list[str]) -> dict:
    saida = tmp_path / "resultado.json"
    proc = subprocess.run(
        [sys.executable, "-c", _SCRIPT_MAIN, str(saida), modo, json.dumps(argv)],
        env=_env_subprocesso(tmp_path),
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
    )
    assert proc.returncode == 0, f"subprocesso falhou ({proc.returncode}):\n{proc.stderr}"
    return json.loads(saida.read_text(encoding="utf-8"))


def test_sem_argumento_nao_abre_arquivo(tmp_path):
    res = _rodar_main_subprocesso(tmp_path, "normal", ["openbim"])
    assert res["rc"] == 0
    assert "show" in res["eventos"]
    assert res["chamadas"] == []


def test_opcoes_existentes_continuam_funcionando(tmp_path):
    env = _env_subprocesso(tmp_path, OBIM_VISIB_NATIVO="0")
    proc_ok = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from openbim_app.main import main; sys.exit(main(['openbim', '--selftest']))",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    assert "OK" in proc_ok.stdout

    proc_falha = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from openbim_app.main import main; sys.exit(main(['openbim', '--selftest-falha']))",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
    )
    assert proc_falha.returncode != 0
    assert "RuntimeError" in proc_falha.stderr
    assert "falha provocada" in proc_falha.stderr


@pytest.mark.parametrize("nome", ["Casa João.ifc", "Casa João.obim"])
def test_argumento_ifc_e_obim_com_espaco_e_acento(tmp_path, nome):
    pasta = tmp_path / "Projeto Açúcar & Café"
    pasta.mkdir()
    arq = pasta / nome
    arq.write_text("conteudo", encoding="utf-8")

    res = _rodar_main_subprocesso(tmp_path, "abrir_fecha", ["openbim", str(arq)])
    assert res["rc"] == 0
    assert res["eventos"] == ["show", ["abrir", str(arq)]]


def test_argumento_inexistente_mostra_mensagem_e_continua_aberto(tmp_path):
    arq = tmp_path / "nao_existe.ifc"
    res = _rodar_main_subprocesso(tmp_path, "erro_abrir", ["openbim", str(arq)])
    assert res["rc"] == 0
    assert "show" in res["eventos"]
    assert res["chamadas"] == []
    assert "nao_existe.ifc" in res["last_error"]
    assert "nao_existe.ifc" in res["status_msg"]


def test_argumento_extensao_errada_mostra_mensagem_e_continua_aberto(tmp_path):
    arq = tmp_path / "foto.png"
    arq.write_bytes(b"png")
    res = _rodar_main_subprocesso(tmp_path, "erro_abrir", ["openbim", str(arq)])
    assert res["rc"] == 0
    assert "show" in res["eventos"]
    assert res["chamadas"] == []
    assert "foto.png" in res["last_error"]
    assert "foto.png" in res["status_msg"]


def test_extrair_arquivo_argumento_ignora_flags():
    assert _extrair_arquivo_argumento(["openbim", "--selftest"]) is None
    assert _extrair_arquivo_argumento(["openbim", "-platform", "offscreen", "a.ifc"]) == "a.ifc"
    assert _extrair_arquivo_argumento(["openbim", "-session", "abc123"]) is None
    assert _extrair_arquivo_argumento(["openbim", "--", "-estranho.ifc"]) == "-estranho.ifc"
