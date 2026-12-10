# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes do cartao F1-S09-C2: icone e versao unica."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

import openbim_app
from openbim_app import main as mod_main
from openbim_app.main_window import MainWindow, caminho_icone

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_versao_unica_e_aplicacao(tmp_path):
    assert openbim_app.__version__ == "0.1.0"
    env = os.environ.copy()
    env.pop("APPIMAGE", None)
    env["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "app"), str(RAIZ / "geometria")])
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["LC_ALL"] = "C"
    env["OBIM_VISIB_NATIVO"] = "0"
    env["OPENBIM_LOG_DIR"] = str(tmp_path / "logs-openbim")
    env["OBIM_PASTA_CONFIG"] = str(tmp_path / "config-openbim")
    env["XDG_CONFIG_HOME"] = str(tmp_path / "xdg-config")
    env["XDG_DATA_HOME"] = str(tmp_path / "xdg-data")
    env["XDG_STATE_HOME"] = str(tmp_path / "xdg-state")
    env["XDG_CACHE_HOME"] = str(tmp_path / "xdg-cache")
    codigo = """
from PySide6.QtWidgets import QApplication
from openbim_app import registro
from openbim_app.main import main

try:
    assert main(["openbim", "--selftest"]) == 0
    app = QApplication.instance()
    assert app is not None
    assert app.applicationName() == "OpenBIM Studio"
    assert app.applicationVersion() == "0.1.0"
    assert not app.windowIcon().isNull()
finally:
    registro.parar()
"""
    proc = subprocess.run(
        [sys.executable, "-c", codigo],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr


def test_janela_tem_icone(qapp):
    w = MainWindow()
    try:
        assert not w.windowIcon().isNull()
    finally:
        w.close()


def test_caminho_icone_dev_e_pacotes(tmp_path):
    assert caminho_icone("linux") == RAIZ / "packaging/linux/openbim-studio.png"
    assert caminho_icone("win32") == RAIZ / "packaging/windows/openbim-studio.ico"

    appimage = tmp_path / "AppDir"
    (appimage / "app/openbim_app").mkdir(parents=True)
    (appimage / "openbim-studio.png").write_bytes(b"png")
    assert caminho_icone("linux", appimage / "app/openbim_app") == appimage / "openbim-studio.png"

    win = tmp_path / "WinPkg"
    (win / "app/openbim_app").mkdir(parents=True)
    (win / "app/openbim-studio.ico").write_bytes(b"ico")
    assert caminho_icone("win32", win / "app/openbim_app") == win / "app/openbim-studio.ico"


def test_ico_windows_valido(qapp):
    ico = RAIZ / "packaging/windows/openbim-studio.ico"
    assert ico.is_file()
    ic = QIcon(str(ico))
    assert not ic.isNull()
    assert len(ic.availableSizes()) >= 3


def test_app_user_model_id_windows(monkeypatch):
    chamadas = []
    falso_shell32 = SimpleNamespace(
        SetCurrentProcessExplicitAppUserModelID=lambda v: chamadas.append(v)
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=falso_shell32), raising=False)
    mod_main._definir_app_user_model_id()
    assert chamadas == ["OpenBIM.Studio"]


def test_scripts_empacotamento_usam_versao_e_icone():
    win_sh = (RAIZ / "packaging/windows/build_installer.sh").read_text(encoding="utf-8")
    lin_sh = (RAIZ / "packaging/linux/build_appimage.sh").read_text(encoding="utf-8")
    nsi = (RAIZ / "packaging/windows/openbim-studio.nsi").read_text(encoding="utf-8")
    assert "0.0.1-f0" not in win_sh
    assert "app/openbim_app/__init__.py" in win_sh
    assert "app/openbim_app/__init__.py" in lin_sh
    assert "X-AppImage-Version=" in lin_sh
    assert '!define MUI_ICON "${PASTA_PACOTE}\\app\\openbim-studio.ico"' in nsi
    assert '!define MUI_UNICON "${PASTA_PACOTE}\\app\\openbim-studio.ico"' in nsi
    assert '"$INSTDIR\\app\\openbim-studio.ico"' in nsi
    assert '"DisplayIcon" "$INSTDIR\\app\\openbim-studio.ico"' in nsi
