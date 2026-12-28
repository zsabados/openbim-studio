# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tema global v4 (docs/design/s09/v4/DESIGN.md): tokens, paleta, QSS e fontes opcionais."""
from functools import lru_cache
from html import unescape
from pathlib import Path
import re

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPainter, QPalette, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QStyle, QStyleOptionViewItem, QStyledItemDelegate, QWidget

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

    def __init__(self, parent=None, altura: int = 36):
        super().__init__(parent)
        self.setFixedHeight(altura)
        self._arraste = None
        if isinstance(parent, QDialog):
            parent.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
            if parent.layout() is not None:
                parent.layout().setContentsMargins(1, 1, 1, 1)

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and (win := self.window()) is not None:
            if (wh := win.windowHandle()) is not None and wh.startSystemMove():
                ev.accept()
                return
            self._arraste = ev.globalPosition().toPoint() - win.frameGeometry().topLeft()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:
        if self._arraste is not None and (ev.buttons() & Qt.MouseButton.LeftButton) and (win := self.window()) is not None:
            win.move(ev.globalPosition().toPoint() - self._arraste)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        if self._arraste is not None and ev.button() == Qt.MouseButton.LeftButton:
            self._arraste = None
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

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


ERRO_CELULA_ROLE = Qt.ItemDataRole.UserRole + 10


def icone_cor(codigo: str, tamanho: int, cor_hex: str) -> QIcon:
    """Renderiza SVG com cor exata em escala 2x (HiDPI) como QIcon."""
    svg = (Path(__file__).parent / "recursos" / "icones" / f"{codigo}.svg").read_text(encoding="utf-8").replace("currentColor", cor_hex)
    img = QImage(tamanho * 2, tamanho * 2, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(p)
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def cabecalho_dialogo(pai, titulo: str, codigo_icone: str, ao_fechar) -> CabecalhoAscii:
    """Faixa ASCII de 36 px com pílula de título (ícone HiDPI 2x) e botão Esc."""
    from openbim_app.icones import icone
    cab = CabecalhoAscii(pai, altura=36)
    hl = QHBoxLayout(cab)
    hl.setContentsMargins(14, 0, 14, 0)
    pil = QFrame(cab)
    pil.setObjectName("pilula_titulo")
    pl = QHBoxLayout(pil)
    pl.setContentsMargins(8, 2, 8, 2)
    pl.setSpacing(6)
    ic = QLabel(pil)
    pm = icone(codigo_icone, 28, "repouso").pixmap(28, 28)
    pm.setDevicePixelRatio(2)
    ic.setPixmap(pm)
    lbl = QLabel(titulo, pil)
    lbl.setObjectName("titulo_janela")
    pl.addWidget(ic)
    pl.addWidget(lbl)
    esc = QPushButton(cab.tr("Esc"), cab)
    esc.setObjectName("btn_esc")
    esc.setAutoDefault(False)
    esc.clicked.connect(ao_fechar)
    hl.addWidget(pil, 0, Qt.AlignmentFlag.AlignVCenter)
    hl.addStretch(1)
    hl.addWidget(esc, 0, Qt.AlignmentFlag.AlignVCenter)
    return cab


class DelegateTabelaV4(QStyledItemDelegate):
    """Delegate v4: divisória horizontal #EFEFEF, hover suave, célula com erro #FFF5F5/#C92A2A e edição normal."""

    def __init__(self, parent=None, pad_x: int = 10):
        super().__init__(parent)
        self._pad_x = pad_x

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        rect = option.rect
        is_err = bool(index.data(ERRO_CELULA_ROLE))
        is_sel = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hov = bool(option.state & QStyle.StateFlag.State_MouseOver)
        bg = TOKENS["danger-bg"] if is_err else TOKENS["accent-tint"] if is_sel else TOKENS["bg-hover"] if is_hov else TOKENS["bg-canvas"]
        painter.fillRect(rect, QColor(bg))
        painter.setPen(QPen(QColor(TOKENS["border-divider"]), 1))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        if is_err:
            painter.setPen(QPen(QColor(TOKENS["danger"]), 1))
            painter.drawRect(rect.adjusted(0, 0, -1, -1))
        fonte = index.data(Qt.ItemDataRole.FontRole)
        f = QFont(fonte) if isinstance(fonte, QFont) else QFont(option.font)
        if is_err:
            f.setWeight(QFont.Weight.DemiBold)
            painter.setPen(QColor(TOKENS["danger"]))
        else:
            fg = index.data(Qt.ItemDataRole.ForegroundRole)
            painter.setPen(fg.color() if hasattr(fg, "color") else QColor(fg) if fg is not None else QColor(TOKENS["text-primary"]))
        painter.setFont(f)
        al = index.data(Qt.ItemDataRole.TextAlignmentRole) or (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        painter.drawText(rect.adjusted(self._pad_x, 0, -self._pad_x, 0), int(al), str(index.data(Qt.ItemDataRole.DisplayRole) or ""))
        painter.restore()


def qss_dialogo_v4(t: dict[str, str] = TOKENS) -> str:
    """QSS escopado para diálogos v4: cabeçalho ASCII, botões, tabela limpa, rolagem fina e rodapé."""
    return (
        f"QDialog {{ background: {t['bg-canvas']}; color: {t['text-primary']}; border: 1px solid {t['border-control']}; }}\n"
        f"#pilula_titulo {{ background: rgba(255, 255, 255, 245); border: 1px solid {t['border-divider']}; border-radius: 6px; }}\n"
        f"#pilula_titulo QLabel, #err_row, #err_row QLabel {{ background: transparent; border: none; }}\n"
        f"#titulo_janela {{ font-family: '{FONTE_TEXTO}'; font-size: 12.5px; font-weight: 600; color: {t['text-primary']}; }}\n"
        f"#btn_esc {{ font-family: '{FONTE_MONO}'; font-size: 10.5px; font-weight: 600; color: {t['text-secondary']}; background: rgba(255, 255, 255, 245); border: 1px solid {t['border-control']}; border-radius: 4px; padding: 2px 7px; }}\n"
        f"#btn_esc:hover {{ background: {t['bg-hover']}; }}\n"
        f"#modal_body {{ background: {t['bg-canvas']}; border: none; }}\n"
        f"#modal_body QPushButton {{ height: 28px; min-height: 28px; max-height: 28px; padding: 0 10px; border-radius: 6px; background: {t['bg-canvas']}; border: 1px solid {t['border-control']}; color: {t['text-primary']}; font-size: 12px; }}\n"
        f"#modal_body QPushButton:hover {{ background: {t['bg-hover']}; border-color: {t['border-hover']}; }}\n"
        f"#modal_body QPushButton:disabled, #modal_body QPushButton[classe='danger']:disabled, #btn_ok:disabled {{ background: {t['bg-field']}; border-color: {t['border-frame']}; color: {t['text-disabled']}; }}\n"
        f"#modal_body QPushButton[classe='danger'] {{ background: {t['bg-canvas']}; border: 1px solid #F2B8B5; color: {t['danger']}; }}\n"
        f"#modal_body QPushButton[classe='danger']:hover {{ background: {t['danger-bg']}; border-color: {t['danger']}; }}\n"
        f"#seg_group {{ background: {t['bg-field']}; border: 1px solid {t['border-divider']}; border-radius: 7px; }}\n"
        f"#modal_body #seg_group QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 5px; height: 23px; min-height: 23px; max-height: 23px; padding: 0 10px; font-size: 11.5px; font-weight: 500; color: {t['text-secondary']}; }}\n"
        f"#modal_body #seg_group QPushButton:checked {{ background: {t['bg-canvas']}; border: 1px solid {t['border-control']}; color: {t['text-primary']}; font-weight: 600; }}\n"
        f"#btn_ok {{ height: 30px; min-height: 30px; max-height: 30px; padding: 0 14px; border-radius: 6px; background: {t['accent-solid']}; border: 1px solid {t['accent-solid']}; color: {t['text-on-accent']}; font-size: 12.5px; font-weight: 500; }}\n"
        f"#btn_ok:hover {{ background: {t['accent-pressed']}; border-color: {t['accent-pressed']}; }}\n"
        f"#btn_cancelar {{ height: 30px; min-height: 30px; max-height: 30px; padding: 0 12px; border-radius: 6px; background: transparent; border: 1px solid transparent; color: {t['accent-pressed']}; font-size: 12.5px; font-weight: 500; }}\n"
        f"#btn_cancelar:hover {{ background: {t['accent-tint']}; }}\n"
        f"#modal_foot {{ background: {t['bg-subtle']}; border-top: 1px solid {t['border-divider']}; }}\n"
        f"#modal_foot QLabel {{ background: transparent; border: none; font-size: 11.5px; color: {t['text-secondary']}; }}\n"
        f"#group_hd {{ background: {t['bg-subtle']}; color: {t['text-secondary']}; font-size: 11px; font-weight: 600; border-radius: 4px; padding: 5px 10px; }}\n"
        f"#pref_row {{ background: transparent; border: none; border-bottom: 1px solid {t['border-divider']}; }}\n"
        f"#pref_titulo {{ font-size: 12.5px; font-weight: 600; color: {t['text-primary']}; background: transparent; }}\n"
        f"#pref_desc {{ font-size: 11.5px; color: {t['text-secondary']}; background: transparent; }}\n"
        f"#modal_body QLineEdit {{ font-size: 12px; color: {t['text-primary']}; background: {t['bg-canvas']}; border: 1px solid {t['border-control']}; border-radius: 5px; padding: 0 8px; }}\n"
        f"#modal_body QLineEdit:focus {{ border: 1px solid {t['accent-solid']}; }}\n"
        f"QTableWidget {{ background: {t['bg-canvas']}; border: 1px solid {t['border-frame']}; border-radius: 6px; outline: 0; font-size: 12px; color: {t['text-primary']}; }}\n"
        f"QTableWidget QLineEdit {{ border-radius: 0px; border: 1px solid {t['accent-solid']}; padding: 0 8px; }}\n"
        f"QHeaderView {{ background: {t['bg-subtle']}; border: none; border-bottom: 1px solid {t['border-frame']}; }}\n"
        f"QHeaderView::section {{ background: {t['bg-subtle']}; color: {t['text-secondary']}; font-size: 11px; font-weight: 600; border: none; border-bottom: 1px solid {t['border-frame']}; padding: 0 10px; height: 32px; }}\n"
        f"QScrollBar:vertical {{ width: 8px; background: transparent; margin: 2px 1px; border: none; }}\n"
        f"QScrollBar::handle:vertical {{ background: {t['border-control']}; border-radius: 3px; min-height: 24px; }}\n"
        f"QScrollBar::handle:vertical:hover {{ background: {t['border-hover']}; }}\n"
        f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical, QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ height: 0px; border: none; background: transparent; }}\n"
    )
