# SPDX-License-Identifier: AGPL-3.0-or-later
"""Icones SVG do v4: pinta `currentColor` por estado (repouso, ativo, desativado) e guarda em cache."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from openbim_app.tema import TOKENS

PASTA = Path(__file__).parent / "recursos" / "icones"
CORES = {
    "repouso": TOKENS["text-primary"],
    "ativo": TOKENS["text-on-accent"],
    "desativado": TOKENS["text-disabled"],
    "destaque": TOKENS["accent-solid"],
}


def codigos() -> list[str]:
    return sorted(p.stem for p in PASTA.glob("*.svg"))


@lru_cache(maxsize=None)
def _imagem(codigo: str, tamanho: int = 16, estado: str = "repouso") -> QImage:
    svg = (PASTA / f"{codigo}.svg").read_text(encoding="utf-8").replace("currentColor", CORES[estado])
    img = QImage(tamanho, tamanho, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    return img


def pixmap(codigo: str, tamanho: int = 16, estado: str = "repouso") -> QPixmap:
    return QPixmap.fromImage(_imagem(codigo, tamanho, estado))


def icone(codigo: str, tamanho: int = 16, estado: str | None = None) -> QIcon:
    """Sem `estado`: QIcon com os 3 estados (normal, marcado, desativado). Com `estado`: so aquele."""
    if estado is not None:
        return QIcon(pixmap(codigo, tamanho, estado))
    ic = QIcon()
    ic.addPixmap(pixmap(codigo, tamanho, "repouso"), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(codigo, tamanho, "ativo"), QIcon.Normal, QIcon.On)
    ic.addPixmap(pixmap(codigo, tamanho, "desativado"), QIcon.Disabled, QIcon.Off)
    ic.addPixmap(pixmap(codigo, tamanho, "desativado"), QIcon.Disabled, QIcon.On)
    return ic
