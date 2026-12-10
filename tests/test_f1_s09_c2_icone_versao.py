# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes do cartao F1-S09-C2: icone e versao unica."""
import ctypes
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

import openbim_app
from openbim_app import main as mod_main, registro
from openbim_app.main_window import MainWindow, caminho_icone

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_versao_unica_e_aplicacao(qapp, monkeypatch):
    assert openbim_app.__version__ == "0.1.0"
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "0")
    try:
        assert mod_main.main(["openbim", "--selftest"]) == 0
        assert qapp.applicationName() == "OpenBIM Studio"
        assert qapp.applicationVersion() == "0.1.0"
        assert not qapp.windowIcon().isNull()
    finally:
        registro.parar()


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
