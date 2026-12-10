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


@_SO_LINUX
def test_nao_pergunta_fora_appimage_windows_ou_selftest(qapp, ambiente_xdg, monkeypatch):
    _, tmp_path = ambiente_xdg
    salvar_preferencias(Preferencias(modo_mouse="A"))

    # 1. Fora do AppImage
    monkeypatch.delenv("APPIMAGE", raising=False)
    w = MainWindow()
    w.show()
    assert w.action_menu_linux is None
    assert w.findChildren(QMessageBox) == []
    w.close()

    # 2. Windows mesmo com APPIMAGE definido
    appimg = tmp_path / "OpenBIM.AppImage"
    appimg.write_text("x", encoding="utf-8")
    monkeypatch.setenv("APPIMAGE", str(appimg))
    monkeypatch.setattr(sys, "platform", "win32")
    assert menu_linux.rodando_como_appimage() is False
    w_win = MainWindow()
    w_win.show()
    assert w_win.action_menu_linux is None
    assert w_win.findChildren(QMessageBox) == []
    w_win.close()

    # 3. --selftest no Linux com APPIMAGE
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", ["openbim", "--selftest"])
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "0")
    try:
        assert mod_main.main(["openbim", "--selftest"]) == 0
    finally:
        registro.parar()
    assert carregar_preferencias().integracao_menu_linux is None


@_SO_LINUX
def test_primeira_abertura_sim_grava_desktop_icone_mime_e_nao_repete(qapp, ambiente_xdg, monkeypatch):
    xdg, tmp_path = ambiente_xdg
    salvar_preferencias(Preferencias(modo_mouse="A"))
    appimg = tmp_path / "Minha Pasta" / "OpenBIM Studio.AppImage"
    appimg.parent.mkdir()
    appimg.write_text("appimage", encoding="utf-8")
    monkeypatch.setenv("APPIMAGE", str(appimg))
    monkeypatch.setattr(sys, "argv", ["openbim"])

    w = MainWindow()
    w.show()
    caixas = [b for b in w.findChildren(QMessageBox) if b.isVisible()]
    assert len(caixas) == 1
    assert caixas[0].text() == "Colocar o OpenBIM Studio no menu de aplicativos?"
    _clicar_botao(caixas[0], "Sim")
    qapp.processEvents()

    desktop = xdg / "applications" / "openbim-studio.desktop"
    icone = xdg / "icons" / "hicolor" / "256x256" / "apps" / "openbim-studio.png"
    mime_xml = xdg / "mime" / "packages" / "openbim-studio.xml"
    assert desktop.is_file()
    assert icone.is_file()
    assert mime_xml.is_file()
    assert not (xdg / "applications" / "mimeapps.list").exists()

    txt = desktop.read_text(encoding="utf-8")
    assert f"Exec={menu_linux._escapar_exec(str(appimg))}" in txt
    assert "Icon=openbim-studio" in txt
    assert "MimeType=application/x-openbim-obim;application/x-extension-ifc;" in txt

    raiz_xml = ET.fromstring(mime_xml.read_text(encoding="utf-8"))
    tipos = [el.attrib.get("type") for el in raiz_xml.iter() if el.tag.endswith("mime-type")]
    globs = [el.attrib.get("pattern") for el in raiz_xml.iter() if el.tag.endswith("glob")]
    assert menu_linux.MIME_OBIM in tipos
    assert menu_linux.MIME_IFC in tipos
    assert "*.obim" in globs
    assert "*.ifc" in globs
    assert carregar_preferencias().integracao_menu_linux is True
    w.close()

    # Segunda abertura: nao pergunta de novo
    w2 = MainWindow()
    w2.show()
    assert [b for b in w2.findChildren(QMessageBox) if b.isVisible()] == []
    w2.close()


@_SO_LINUX
def test_primeira_abertura_nao_grava_preferencia_e_nao_cria_arquivos(qapp, ambiente_xdg, monkeypatch):
    xdg, tmp_path = ambiente_xdg
    salvar_preferencias(Preferencias(modo_mouse="A"))
    appimg = tmp_path / "OpenBIM.AppImage"
    appimg.write_text("appimage", encoding="utf-8")
    monkeypatch.setenv("APPIMAGE", str(appimg))
    monkeypatch.setattr(sys, "argv", ["openbim"])

    w = MainWindow()
    w.show()
    caixas = [b for b in w.findChildren(QMessageBox) if b.isVisible()]
    assert len(caixas) == 1
    _clicar_botao(caixas[0], "Não")
    qapp.processEvents()

    assert not (xdg / "applications" / "openbim-studio.desktop").exists()
    assert not (xdg / "icons" / "hicolor" / "256x256" / "apps" / "openbim-studio.png").exists()
    assert carregar_preferencias().integracao_menu_linux is False
    w.close()

    w2 = MainWindow()
    w2.show()
    assert [b for b in w2.findChildren(QMessageBox) if b.isVisible()] == []
    w2.close()


@_SO_LINUX
def test_menu_ajuda_coloca_e_remove_so_o_que_criou(qapp, ambiente_xdg, monkeypatch):
    xdg, tmp_path = ambiente_xdg
    salvar_preferencias(Preferencias(modo_mouse="A", integracao_menu_linux=False))
    appimg = tmp_path / "OpenBIM.AppImage"
    appimg.write_text("appimage", encoding="utf-8")
    monkeypatch.setenv("APPIMAGE", str(appimg))
    monkeypatch.setattr(sys, "argv", ["openbim"])

    # Arquivos de terceiros que nunca devem ser tocados
    dir_icones = xdg / "icons" / "hicolor" / "256x256" / "apps"
    (xdg / "applications").mkdir(parents=True)
    dir_icones.mkdir(parents=True)
    (xdg / "mime" / "packages").mkdir(parents=True)
    outro_desktop = xdg / "applications" / "outro.desktop"
    outro_icone = dir_icones / "outro.png"
    outro_xml = xdg / "mime" / "packages" / "outro.xml"
    outro_desktop.write_text("outro", encoding="utf-8")
    outro_icone.write_bytes(b"png")
    outro_xml.write_text("<mime-info/>", encoding="utf-8")

    w = MainWindow()
    assert w.action_menu_linux is not None
    assert w.action_menu_linux.text() == "Colocar no menu de aplicativos"

    w.action_menu_linux.trigger()
    assert menu_linux.esta_no_menu()
    assert w.action_menu_linux.text() == "Remover do menu de aplicativos"
    assert carregar_preferencias().integracao_menu_linux is True

    w.action_menu_linux.trigger()
    assert not menu_linux.esta_no_menu()
    assert not (dir_icones / "openbim-studio.png").exists()
    assert not (xdg / "mime" / "packages" / "openbim-studio.xml").exists()
    assert outro_desktop.is_file()
    assert outro_icone.is_file()
    assert outro_xml.is_file()
    assert w.action_menu_linux.text() == "Colocar no menu de aplicativos"
    assert carregar_preferencias().integracao_menu_linux is False
    w.close()


@_SO_LINUX
def test_appimage_mudou_de_lugar_atualiza_exec(qapp, ambiente_xdg, monkeypatch):
    xdg, tmp_path = ambiente_xdg
    app_a = tmp_path / "v1" / "OpenBIM.AppImage"
    app_b = tmp_path / "v2" / "OpenBIM.AppImage"
    menu_linux.instalar_menu_linux(str(app_a))
    salvar_preferencias(Preferencias(modo_mouse="A", integracao_menu_linux=True))

    monkeypatch.setenv("APPIMAGE", str(app_b))
    monkeypatch.setattr(sys, "argv", ["openbim"])

    w = MainWindow()
    w.show()
    assert [b for b in w.findChildren(QMessageBox) if b.isVisible()] == []
    txt = (xdg / "applications" / "openbim-studio.desktop").read_text(encoding="utf-8")
    assert f"Exec={menu_linux._escapar_exec(str(app_b))}" in txt
    assert str(app_a) not in txt
    w.close()


@_SO_LINUX
def test_falha_escrita_mostra_aviso_e_nao_derruba(qapp, ambiente_xdg, monkeypatch):
    _, tmp_path = ambiente_xdg
    salvar_preferencias(Preferencias(modo_mouse="A", integracao_menu_linux=False))
    monkeypatch.setenv("APPIMAGE", str(tmp_path / "OpenBIM.AppImage"))
    monkeypatch.setattr(sys, "argv", ["openbim"])

    avisos = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        staticmethod(lambda parent, titulo, msg: avisos.append((titulo, msg))),
    )
    monkeypatch.setattr(
        menu_linux,
        "instalar_menu_linux",
        lambda *a, **kw: (_ for _ in ()).throw(PermissionError("somente leitura")),
    )

    w = MainWindow()
    w.action_menu_linux.trigger()
    assert len(avisos) == 1
    assert "somente leitura" in avisos[0][1]
    assert carregar_preferencias().integracao_menu_linux is False

    # Tambem nao derruba ao atualizar Exec na abertura
    salvar_preferencias(Preferencias(modo_mouse="A", integracao_menu_linux=True))
    monkeypatch.setattr(
        menu_linux,
        "atualizar_exec_se_mudou",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("disco cheio")),
    )
    w2 = MainWindow()
    w2.show()
    assert "disco cheio" in w2.statusBar().currentMessage()
    w.close()
    w2.close()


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
