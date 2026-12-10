# SPDX-License-Identifier: AGPL-3.0-or-later
"""Integracao do AppImage no menu de aplicativos do Linux (XDG)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from openbim_app.registro import log

NOME_DESKTOP = "openbim-studio.desktop"
NOME_ICONE = "openbim-studio.png"
NOME_MIME_XML = "openbim-studio.xml"
MIME_OBIM = "application/x-openbim-obim"
MIME_IFC = "application/x-extension-ifc"

_XML_MIME = f"""<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="{MIME_OBIM}">
    <comment>Projeto OpenBIM Studio</comment>
    <comment xml:lang="pt_BR">Projeto OpenBIM Studio</comment>
    <glob pattern="*.obim"/>
  </mime-type>
  <mime-type type="{MIME_IFC}">
    <comment>Modelo IFC</comment>
    <comment xml:lang="pt_BR">Modelo IFC</comment>
    <glob pattern="*.ifc"/>
  </mime-type>
</mime-info>
"""


def rodando_como_appimage(plataforma: str | None = None, env=None) -> bool:
    """Retorna True apenas no Linux quando executado a partir de um AppImage."""
    plat = sys.platform if plataforma is None else plataforma
    ambiente = os.environ if env is None else env
    return plat == "linux" and bool(ambiente.get("APPIMAGE"))


def caminho_appimage(env=None) -> str | None:
    """Retorna o caminho do AppImage atual, se definido."""
    ambiente = os.environ if env is None else env
    valor = ambiente.get("APPIMAGE")
    return valor if valor else None


def pasta_xdg_dados(env=None) -> Path:
    """Retorna XDG_DATA_HOME ou ~/.local/share."""
    ambiente = os.environ if env is None else env
    xdg = ambiente.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg).expanduser()
    return Path.home() / ".local" / "share"


def caminhos_instalacao(env=None) -> dict[str, Path]:
    """Retorna os caminhos dos arquivos criados pela integracao no menu Linux."""
    base = pasta_xdg_dados(env)
    return {
        "desktop": base / "applications" / NOME_DESKTOP,
        "icone": base / "icons" / "hicolor" / "256x256" / "apps" / NOME_ICONE,
        "mime_xml": base / "mime" / "packages" / NOME_MIME_XML,
        "dir_applications": base / "applications",
        "dir_mime": base / "mime",
    }


def esta_no_menu(env=None) -> bool:
    """Retorna True se o arquivo .desktop do OpenBIM Studio existir."""
    return caminhos_instalacao(env)["desktop"].is_file()


def _escapar_exec(caminho: str) -> str:
    escapado = (
        caminho.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "\\$")
        .replace("`", "\\`")
    )
    # A regra geral de strings do .desktop roda antes das aspas de Exec (escape duplo no arquivo).
    escapado = escapado.replace("\\", "\\\\").replace("%", "%%")
    return f'"{escapado}" %f'


def conteudo_desktop(appimage: str) -> str:
    """Gera o conteudo do arquivo .desktop com Exec entre aspas e %f."""
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=OpenBIM Studio\n"
        "Name[pt_BR]=OpenBIM Studio\n"
        "Comment=Programa BIM aberto\n"
        "Comment[pt_BR]=Programa BIM aberto para projeto de arquitetura\n"
        f"Exec={_escapar_exec(appimage)}\n"
        "Icon=openbim-studio\n"
        "Terminal=false\n"
        "Categories=Graphics;Engineering;\n"
        f"MimeType={MIME_OBIM};{MIME_IFC};\n"
    )


def _atualizar_bancos_xdg(dir_applications: Path, dir_mime: Path) -> None:
    for cmd, alvo in (
        ("update-desktop-database", dir_applications),
        ("update-mime-database", dir_mime),
    ):
        exe = shutil.which(cmd)
        if exe and alvo.is_dir():
            try:
                subprocess.run(
                    [exe, str(alvo)],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                )
            except Exception as exc:
                log.debug("Falha nao critica ao rodar %s: %s", cmd, exc)


def instalar_menu_linux(
    appimage: str,
    icone_origem: Path | None = None,
    env=None,
) -> dict[str, Path]:
    """Grava .desktop, icone e MIME de .obim em XDG_DATA_HOME."""
    alvos = caminhos_instalacao(env)
    alvos["dir_applications"].mkdir(parents=True, exist_ok=True)
    alvos["icone"].parent.mkdir(parents=True, exist_ok=True)
    alvos["mime_xml"].parent.mkdir(parents=True, exist_ok=True)

    alvos["desktop"].write_text(conteudo_desktop(appimage), encoding="utf-8")
    if icone_origem is not None and icone_origem.is_file():
        shutil.copyfile(icone_origem, alvos["icone"])
    alvos["mime_xml"].write_text(_XML_MIME, encoding="utf-8")
    _atualizar_bancos_xdg(alvos["dir_applications"], alvos["dir_mime"])
    return alvos


def remover_menu_linux(env=None) -> list[Path]:
    """Remove apenas os arquivos criados pela integracao do OpenBIM Studio."""
    alvos = caminhos_instalacao(env)
    removidos: list[Path] = []
    for chave in ("desktop", "icone", "mime_xml"):
        caminho = alvos[chave]
        if caminho.exists() or caminho.is_symlink():
            caminho.unlink()
            removidos.append(caminho)
    _atualizar_bancos_xdg(alvos["dir_applications"], alvos["dir_mime"])
    return removidos


def atualizar_exec_se_mudou(
    appimage: str,
    icone_origem: Path | None = None,
    env=None,
) -> bool:
    """Atualiza o Exec do .desktop se o AppImage mudou de lugar. Retorna True se atualizou."""
    alvos = caminhos_instalacao(env)
    desktop = alvos["desktop"]
    if not desktop.is_file():
        return False
    esperado = f"Exec={_escapar_exec(appimage)}"
    linhas = desktop.read_text(encoding="utf-8").splitlines()
    if esperado in linhas:
        return False
    novas = [esperado if linha.startswith("Exec=") else linha for linha in linhas]
    if not any(linha.startswith("Exec=") for linha in novas):
        novas.append(esperado)
    desktop.write_text("\n".join(novas) + "\n", encoding="utf-8")
    if icone_origem is not None and icone_origem.is_file() and not alvos["icone"].is_file():
        alvos["icone"].parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(icone_origem, alvos["icone"])
    _atualizar_bancos_xdg(alvos["dir_applications"], alvos["dir_mime"])
    return True
