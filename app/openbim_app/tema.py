# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tema global v4 (docs/design/s09/v4/DESIGN.md): tokens, paleta, QSS e fontes opcionais."""
from functools import lru_cache
from html import unescape
from pathlib import Path
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QWidget

TOKENS = {
    "bg-canvas": "#FFFFFF", "bg-panel": "#FFFFFF", "bg-subtle": "#FAFAFA", "bg-field": "#F5F5F5",
    "bg-hover": "#F0F4F8", "bg-active-subtle": "#E6EFF8",
    "border-frame": "#E6E6E6", "border-divider": "#EFEFEF", "border-control": "#DCDCDC", "border-hover": "#B8C4D0",
    "text-primary": "#1E1E1E", "text-secondary": "#595959", "text-muted": "#757575", "text-disabled": "#C2C2C2",
    "text-on-accent": "#FFFFFF",
    "accent-solid": "#0D99FF", "accent-hover": "#0B87E3", "accent-pressed": "#0975C7", "accent-tint": "#E8F5FF",
    "accent-snap": "#2984CA", "ascii-strong": "#2E9BFF", "ascii-mid": "#5CB6FF", "ascii-soft": "#8FD0FF",
    "cad-cut": "#000000", "cad-navy": "#1D3557", "cad-slate": "#374C69",
    "danger": "#C92A2A", "danger-bg": "#FFF5F5",
}
FONTE_TEXTO = "Inter"
FONTE_MONO = "JetBrains Mono"
_PASTA_FONTES = Path(__file__).parent / "recursos" / "fontes"


def montar_qss(t: dict[str, str] = TOKENS) -> str:
    """QSS global enxuto; QSS local de cada widget vence este (C1 troca as cores locais)."""
    return (
        f"QToolTip {{ background: {t['bg-canvas']}; color: {t['text-primary']}; border: 1px solid {t['border-control']}; }}\n"
        f"QMenu {{ background: {t['bg-canvas']}; border: 1px solid {t['border-control']}; }}\n"
        f"QMenu::item:selected {{ background: {t['bg-hover']}; color: {t['text-primary']}; }}\n"
        f"QMenu::item:disabled {{ color: {t['text-disabled']}; }}\n"
        # sem isto, QComboBox com QSS local pinta o item selecionado branco sobre branco
        f"QComboBox {{ combobox-popup: 0; }}\n"
        f"QComboBox QAbstractItemView {{ background: {t['bg-canvas']}; color: {t['text-primary']};"
        f" selection-background-color: {t['accent-pressed']}; selection-color: {t['text-on-accent']}; }}\n"
    )


def titulo_painel(texto: str, pai, t: dict[str, str] = TOKENS) -> QLabel:
    """Cabeçalho de 36 px dos painéis laterais (usar com QDockWidget.setTitleBarWidget)."""
    lbl = QLabel(texto, pai)
    lbl.setObjectName("TituloPainel")
    lbl.setFixedHeight(36)
    lbl.setStyleSheet(
        f"QLabel#TituloPainel {{ font-weight: 600; font-size: 12px; color: {t['text-primary']}; background: {t['bg-canvas']};"
        f" padding: 0 12px; border-bottom: 1px solid {t['border-divider']}; }}"
    )
    return lbl


def qss_painel(t: dict[str, str] = TOKENS) -> str:
    """QSS local dos painéis direito/esquerdo: busca, árvore compacta, campos silenciosos e erro."""
    return (
        f"QLineEdit {{ background: {t['bg-field']}; border: 1px solid transparent; border-radius: 5px; padding: 2px 6px; }}\n"
        f"QLineEdit:hover {{ border: 1px solid {t['border-control']}; }}\n"
        f"QLineEdit:focus {{ background: {t['accent-tint']}; border: 1px solid {t['accent-solid']}; }}\n"
        f"QTreeView {{ background: {t['bg-canvas']}; border: none; outline: 0; }}\n"
        f"QTreeView::item {{ min-height: 22px; border-radius: 5px; }}\n"
        f"QTreeView::item:hover {{ background: {t['bg-hover']}; }}\n"
        f"QTreeView::item:selected {{ background: {t['accent-pressed']}; color: {t['text-on-accent']}; }}\n"
    )


def montar_paleta(t: dict[str, str] = TOKENS) -> QPalette:
    p = QPalette()
    papeis = {
        QPalette.ColorRole.Window: t["bg-canvas"], QPalette.ColorRole.Base: t["bg-canvas"],
        QPalette.ColorRole.AlternateBase: t["bg-subtle"], QPalette.ColorRole.Button: t["bg-canvas"],
        QPalette.ColorRole.ToolTipBase: t["bg-canvas"], QPalette.ColorRole.ToolTipText: t["text-primary"],
        QPalette.ColorRole.WindowText: t["text-primary"], QPalette.ColorRole.Text: t["text-primary"],
        QPalette.ColorRole.ButtonText: t["text-primary"], QPalette.ColorRole.PlaceholderText: t["text-muted"],
        QPalette.ColorRole.Highlight: t["accent-pressed"], QPalette.ColorRole.HighlightedText: t["text-on-accent"],
    }
    for papel, cor in papeis.items():
        p.setColor(papel, QColor(cor))
    for papel in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, papel, QColor(t["text-disabled"]))
    return p


def carregar_fontes(pasta: Path = _PASTA_FONTES) -> list[str]:
    """Registra os .ttf da pasta, se houver; sem arquivos ou com arquivo ruim, segue com a fonte do sistema."""
    familias: list[str] = []
    for ttf in sorted(pasta.glob("*.ttf")) if pasta.is_dir() else []:
        ident = QFontDatabase.addApplicationFont(str(ttf))
        if ident >= 0:
            familias += QFontDatabase.applicationFontFamilies(ident)
    return familias


@lru_cache(maxsize=1)
def _linhas_ascii() -> tuple[str, ...]:
    svg = (Path(__file__).parent / "recursos" / "ascii-art-01.svg").read_text(encoding="utf-8")
    return tuple(unescape(m) for m in re.findall(r"<text[^>]*>(.*?)</text>", svg))


class CabecalhoAscii(QWidget):
    """Faixa superior com recorte 1:1 da arte ASCII oficial e borda inferior v4."""

    def __init__(self, parent=None, altura: int = 48):
        super().__init__(parent)
        self.setFixedHeight(altura)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(TOKENS["bg-canvas"]))
        fonte = QFont(FONTE_MONO)
        fonte.setPixelSize(12)
        p.setFont(fonte)
        cor = QColor(TOKENS["accent-solid"])
        cor.setAlphaF(0.55)
        p.setPen(cor)
        ascent = p.fontMetrics().ascent()
        for i, linha in enumerate(_linhas_ascii()[23:]):
            y = ascent + i * 12
            if y - ascent >= self.height():
                break
            p.drawText(0, y, linha)
        p.setPen(QColor(TOKENS["border-frame"]))
        p.drawLine(0, self.height() - 1, self.width() - 1, self.height() - 1)
        p.end()


def aplicar_tema(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setPalette(montar_paleta())
    app.setStyleSheet(montar_qss())
    if FONTE_TEXTO in carregar_fontes():  # sem a Inter empacotada, mantém a fonte do sistema
        fonte = QFont(FONTE_TEXTO)
        fonte.setPixelSize(12)
        app.setFont(fonte)
