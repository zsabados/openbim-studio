# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes do cartao F1-S09-C4: integracao do AppImage no menu de aplicativos Linux."""
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from openbim_app import main as mod_main, menu_linux, registro
from openbim_app.main_window import MainWindow
from openbim_app.preferencias import Preferencias, carregar_preferencias, salvar_preferencias

_SO_LINUX = pytest.mark.skipif(sys.platform == "win32", reason="Integracao de menu Linux")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ambiente_xdg(tmp_path, monkeypatch):
    xdg = tmp_path / "xdg_data"
    home_falso = tmp_path / "home_falso"
    home_falso.mkdir()
    monkeypatch.setenv("HOME", str(home_falso))
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    monkeypatch.setattr(sys, "platform", "linux")
    return xdg, tmp_path


def _clicar_botao(box: QMessageBox, texto: str):
    for btn in box.buttons():
        if btn.text() == texto:
            btn.click()
            return
    raise AssertionError(f"Botao {texto!r} nao encontrado em {[b.text() for b in box.buttons()]}")


def test_escapar_exec_desktop_entry_e_validacao(tmp_path):
    caminho = r'/tmp/a\b"c$d`e%f/OpenBIM Studio.AppImage'
    esperado = r'"/tmp/a\\\\b\\"c\\$d\\`e%%f/OpenBIM Studio.AppImage" %f'
    assert menu_linux._escapar_exec(caminho) == esperado

    conteudo = menu_linux.conteudo_desktop(caminho)
    assert f"Exec={esperado}\n" in conteudo

    validador = shutil.which("desktop-file-validate")
    if validador:
        desktop = tmp_path / "openbim-studio.desktop"
        desktop.write_text(conteudo, encoding="utf-8")
        res = subprocess.run([validador, str(desktop)], capture_output=True, text=True)
        assert res.returncode == 0, res.stdout + res.stderr
