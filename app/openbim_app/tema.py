# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tema global v4 (docs/design/s09/v4/DESIGN.md): tokens, paleta, QSS e fontes opcionais."""
from functools import lru_cache
from pathlib import Path
import xml.etree.ElementTree as ET

import shiboken6
from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDockWidget, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QMenu,
    QMessageBox, QPushButton, QTabBar, QVBoxLayout, QWidget,
)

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
        f"QMainWindow::separator {{ background: {t['border-frame']}; width: 1px; height: 1px; border: none; }}\n"
        f"QMainWindow::separator:hover {{ background: {t['border-hover']}; }}\n"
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


def qss_menu_v4(t: dict[str, str] = TOKENS) -> str:
    """QSS branco puro v4 para menus de contexto e filtro."""
    return (
        f"QMenu {{ background: {t['bg-canvas']}; border: 1px solid {t['border-control']};"
        f" border-radius: 6px; padding: 4px; }}\n"
        f"QMenu::item {{ padding: 5px 12px; border-radius: 4px; color: {t['text-primary']}; background: transparent; }}\n"
        f"QMenu::item:selected {{ background: #F2F2F2; color: {t['text-primary']}; }}\n"
        f"QMenu::item:disabled {{ color: {t['text-disabled']}; }}\n"
        f"QMenu::separator {{ height: 1px; background: {t['border-divider']}; margin: 3px 6px; }}\n"
    )


def _fonte_px(familia: str, px: int) -> QFont:
    f = QFont(familia)
    f.setPixelSize(px)
    return f


@lru_cache(maxsize=1)
def _linhas_ascii() -> tuple[str, ...]:
    raiz = ET.fromstring((Path(__file__).parent / "recursos" / "ascii-art-01.svg").read_text("utf-8"))
    return tuple("".join(el.itertext()) for el in raiz.iter() if el.tag.endswith("text"))


class CabecalhoAscii(QWidget):
    """Faixa de cabeçalho 36 px com arte ASCII oficial e arraste para QDialog sem borda."""

    def __init__(self, parent=None, altura: int = 36, raio: int = 0) -> None:
        super().__init__(parent)
        self.setFixedHeight(altura)
        self._raio = raio
        self._arrasto = None
        if isinstance(parent, QDialog) and not (parent.windowFlags() & Qt.WindowType.FramelessWindowHint):
            parent.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)

    def paintEvent(self, _ev) -> None:
        p, w, h = QPainter(self), self.width(), self.height()
        if self._raio > 0:
            r = float(self._raio)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.moveTo(0.5, h)
            clip.lineTo(0.5, 0.5 + r)
            clip.arcTo(0.5, 0.5, r * 2, r * 2, 180, -90)
            clip.lineTo(w - 0.5 - r, 0.5)
            clip.arcTo(w - 0.5 - r * 2, 0.5, r * 2, r * 2, 90, -90)
            clip.lineTo(w - 0.5, h)
            clip.closeSubpath()
            p.save()
            p.setClipPath(clip)
        p.fillRect(self.rect(), QColor(TOKENS["bg-canvas"]))
        cor = QColor(TOKENS["accent-solid"])
        cor.setAlphaF(0.55)
        p.setPen(cor)
        p.setFont(_fonte_px(FONTE_MONO, 12))
        for i, linha in enumerate(_linhas_ascii()[23:]):
            if (y := 10 + i * 10) - 12 > h:
                break
            p.drawText(0, y, linha)
        if self._raio > 0:
            p.restore()
            p.setPen(QPen(QColor(TOKENS["border-control"]), 1))
            r = float(self._raio)
            borda = QPainterPath()
            borda.moveTo(0.5, h)
            borda.lineTo(0.5, 0.5 + r)
            borda.arcTo(0.5, 0.5, r * 2, r * 2, 180, -90)
            borda.lineTo(w - 0.5 - r, 0.5)
            borda.arcTo(w - 0.5 - r * 2, 0.5, r * 2, r * 2, 90, -90)
            borda.lineTo(w - 0.5, h)
            p.drawPath(borda)
            p.drawLine(0, h - 1, w, h - 1)
        else:
            p.setPen(QPen(QColor(TOKENS["border-control"]), 1))
            p.drawLine(0, h - 1, w, h - 1)
            if isinstance(self.window(), QDialog):
                p.drawLines([QRect(0, 0, w - 1, h - 1).topLeft(), QRect(0, 0, w - 1, h - 1).topRight(),
                             QRect(0, 0, w - 1, h - 1).topLeft(), QRect(0, 0, w - 1, h - 1).bottomLeft(),
                             QRect(0, 0, w - 1, h - 1).topRight(), QRect(0, 0, w - 1, h - 1).bottomRight()])
        p.end()

    def mousePressEvent(self, ev) -> None:
        win = self.window()
        if ev.button() == Qt.MouseButton.LeftButton and isinstance(win, QDialog):
            wh = win.windowHandle()
            if wh is None or not wh.startSystemMove():
                self._arrasto = ev.globalPosition().toPoint() - win.frameGeometry().topLeft()

    def mouseMoveEvent(self, ev) -> None:
        if self._arrasto is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(ev.globalPosition().toPoint() - self._arrasto)

    def mouseReleaseEvent(self, _ev) -> None:
        self._arrasto = None


def cabecalho_dialogo(pai, titulo: str, codigo_icone: str | None, ao_fechar, *, raio: int = 0) -> CabecalhoAscii:
    """Faixa 36 px com arte ASCII, pílula #pilula_titulo e botão #btn_esc."""
    cab = CabecalhoAscii(pai, altura=36, raio=raio)
    hl = QHBoxLayout(cab); hl.setContentsMargins(10, 5, 10, 5); hl.setSpacing(8)
    pilula = QFrame(cab); pilula.setObjectName("pilula_titulo")
    pilula.setStyleSheet(f"QFrame#pilula_titulo {{ background: rgba(255,255,255,245); border: 1px solid {TOKENS['border-divider']}; border-radius: 6px; padding: 2px 8px; }}")
    pl = QHBoxLayout(pilula); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(6)
    if codigo_icone:
        from openbim_app.icones import icone
        ic = QLabel(pilula); ic.setPixmap(icone(codigo_icone, 14, "repouso").pixmap(14, 14)); ic.setStyleSheet("background: transparent; border: none;")
        pl.addWidget(ic)
    lbl = QLabel(titulo, pilula); lbl.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #1A1A1A; background: transparent; border: none;")
    pl.addWidget(lbl); hl.addWidget(pilula); hl.addStretch(1)
    esc = QPushButton("Esc", cab); esc.setObjectName("btn_esc"); esc.setFocusPolicy(Qt.FocusPolicy.NoFocus); esc.setCursor(Qt.CursorShape.PointingHandCursor)
    esc.setStyleSheet(f"QPushButton#btn_esc {{ font-family: '{FONTE_MONO}'; font-size: 10.5px; font-weight: 500; color: {TOKENS['text-secondary']}; background: rgba(255,255,255,245); border: 1px solid {TOKENS['border-control']}; border-radius: 4px; padding: 2px 6px; }} QPushButton#btn_esc:hover {{ background: {TOKENS['bg-field']}; color: #1A1A1A; }}")
    if ao_fechar is not None:
        esc.clicked.connect(ao_fechar)
    hl.addWidget(esc)
    return cab


class MenuV4(QMenu):
    """Menu de contexto v4: fundo branco, atalhos mono #8C8C8C e divisor antes de item perigo."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setMouseTracking(True)

    def _layout_itens(self) -> tuple[list[tuple], QSize]:
        fm_t, fm_k = QFontMetrics(_fonte_px(FONTE_TEXTO, 12)), QFontMetrics(_fonte_px(FONTE_MONO, 11))
        pares, tem_key, max_t, max_k = [], False, 0, 0
        for ac in self.actions():
            if not ac.isSeparator() and ac.isVisible():
                txt, _, key = ac.text().partition("\t")
                key = key or ac.shortcut().toString()
                tem_key = tem_key or bool(key)
                max_t, max_k = max(max_t, fm_t.horizontalAdvance(txt)), max(max_k, fm_k.horizontalAdvance(key) if key else 0)
                pares.append((ac, txt, key))
        larg = max(196 if tem_key else 150, max_t + (36 + max_k if tem_key else 0) + 28)
        itens, y, viu_div = [], 5, False
        for idx, (ac, txt, key) in enumerate(pares):
            div_y = None
            if ac.property("perigo") and not viu_div and idx > 0:
                viu_div, div_y, y = True, y + 3, y + 7
            itens.append((ac, QRect(5, y, larg - 10, 26), div_y, txt, key))
            y += 27
        return itens, QSize(larg, max(y + 4, 16))

    def _acao_em(self, pos):
        return next((a for a, r, *_ in self._layout_itens()[0] if r.contains(pos)), None)

    def sizeHint(self) -> QSize:
        return self._layout_itens()[1]

    def actionGeometry(self, ac) -> QRect:
        return next((r for a, r, *_ in self._layout_itens()[0] if a is ac), QRect())

    def paintEvent(self, _ev) -> None:
        itens, _ = self._layout_itens()
        p, w, h = QPainter(self), self.width(), self.height()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(TOKENS["bg-canvas"])); p.setPen(QPen(QColor(TOKENS["border-control"]), 1))
        p.drawRoundedRect(0.5, 0.5, w - 1, h - 1, 6, 6)
        f_txt, f_key = _fonte_px(FONTE_TEXTO, 12), _fonte_px(FONTE_MONO, 11)
        for ac, r, div_y, txt, key in itens:
            if div_y is not None:
                p.setPen(QPen(QColor(TOKENS["border-divider"]), 1)); p.drawLine(8, div_y, w - 8, div_y)
            perigo = bool(ac.property("perigo"))
            if ac is self.activeAction() and ac.isEnabled():
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(TOKENS["danger-bg"] if perigo else "#F2F2F2")); p.drawRoundedRect(r, 4, 4)
            inner = r.adjusted(9, 0, -9, 0)
            p.setFont(f_txt); p.setPen(QColor(TOKENS["text-disabled"] if not ac.isEnabled() else TOKENS["danger"] if perigo else "#1A1A1A"))
            p.drawText(inner, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
            if key:
                p.setFont(f_key); p.setPen(QColor(TOKENS["text-disabled"] if not ac.isEnabled() else "#8C8C8C"))
                p.drawText(inner, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, key)
        p.end()

    def mouseMoveEvent(self, ev) -> None:
        self.setActiveAction(self._acao_em(ev.position().toPoint())); self.update()

    def mouseReleaseEvent(self, ev) -> None:
        if (ac := self._acao_em(ev.position().toPoint())) is not None and ac.isEnabled():
            self.close(); ac.trigger()
        else:
            super().mouseReleaseEvent(ev)

    def leaveEvent(self, _ev) -> None:
        self.setActiveAction(None); self.update()


class _DialogoConfirmarV4(QMessageBox):
    """Diálogo de confirmação v4 sobre QMessageBox para compatibilidade com testes."""

    def __init__(self, titulo: str, texto: str, rotulo_acao: str, parent=None) -> None:
        super().__init__(QMessageBox.Icon.NoIcon, titulo, texto, parent=parent)
        self.sim = self.addButton(rotulo_acao, QMessageBox.ButtonRole.DestructiveRole)
        self.nao = self.addButton(self.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        self.setDefaultButton(self.nao)
        for w in self.findChildren(QWidget):
            w.hide()
        lay = self.layout()
        while lay.count():
            lay.takeAt(0)
        lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0); lay.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self.setStyleSheet(f"QMessageBox {{ background: {TOKENS['bg-canvas']}; }}")
        moldura = QWidget(self); moldura.setFixedWidth(380)
        raiz = QVBoxLayout(moldura); raiz.setContentsMargins(0, 0, 0, 0); raiz.setSpacing(0)
        raiz.addWidget(cabecalho_dialogo(self, titulo, None, self.reject))
        titulo_msg, _, corpo_msg = texto.partition("\n")
        corpo = QFrame(moldura)
        corpo.setStyleSheet(f"QFrame {{ background: {TOKENS['bg-canvas']}; border-left: 1px solid {TOKENS['border-control']}; border-right: 1px solid {TOKENS['border-control']}; }}")
        cl = QVBoxLayout(corpo); cl.setContentsMargins(20, 18, 20, 18); cl.setSpacing(6)
        for msg, css in ((titulo_msg, "font-size: 13px; font-weight: 600; color: #1A1A1A; border: none;"),
                         (corpo_msg, f"font-size: 12px; color: {TOKENS['text-secondary']}; border: none;")):
            if msg:
                lbl = QLabel(msg, corpo); lbl.setWordWrap(True); lbl.setStyleSheet(css); cl.addWidget(lbl)
        raiz.addWidget(corpo)
        rodape = QFrame(moldura)
        rodape.setStyleSheet(f"QFrame {{ background: #F7F7F7; border: 1px solid {TOKENS['border-control']}; border-top: 1px solid {TOKENS['border-divider']}; }}")
        rl = QHBoxLayout(rodape); rl.setContentsMargins(18, 10, 18, 10); rl.setSpacing(8); rl.addStretch(1)
        for alvo, rotulo, css in (
            (self.nao, self.nao.text(), f"QPushButton {{ background: #FFFFFF; color: #1A1A1A; border: 1px solid {TOKENS['border-control']}; border-radius: 6px; padding: 0 14px; font-size: 12px; font-weight: 500; }} QPushButton:hover {{ background: #F5F5F5; }}"),
            (self.sim, rotulo_acao, "QPushButton { background: #C92A2A; color: #FFFFFF; border: none; border-radius: 6px; padding: 0 14px; font-size: 12px; font-weight: 500; } QPushButton:hover { background: #A61E1E; }"),
        ):
            btn = QPushButton(rotulo, rodape)
            btn.setFixedHeight(30); btn.setCursor(Qt.CursorShape.PointingHandCursor); btn.setStyleSheet(css)
            btn.clicked.connect(alvo.click)
            rl.addWidget(btn)
        raiz.addWidget(rodape); lay.addWidget(moldura, 0, 0)

    def showEvent(self, ev) -> None:
        QDialog.showEvent(self, ev)


def faixa_secao(titulo: str, pai, direito=None) -> QFrame:
    """Faixa de seção v4 (#nav_sec_hd, 24 px) com título e widget opcional à direita."""
    faixa = QFrame(pai)
    faixa.setObjectName("nav_sec_hd")
    faixa.setFixedHeight(24)
    hl = QHBoxLayout(faixa)
    hl.setContentsMargins(12, 0, 12, 0)
    hl.setSpacing(6)
    hl.addWidget(QLabel(titulo, faixa))
    hl.addStretch(1)
    if direito is not None:
        hl.addWidget(direito)
    return faixa


def qss_painel(t: dict[str, str] = TOKENS) -> str:
    """QSS local dos painéis direito/esquerdo: busca, árvore compacta, scrollbars e seções v4."""
    return (
        f"QLineEdit {{ background: {t['bg-field']}; border: 1px solid transparent; border-radius: 5px; padding: 2px 6px; }}\n"
        f"QLineEdit:hover {{ border: 1px solid {t['border-control']}; }}\n"
        f"QLineEdit:focus {{ background: {t['accent-tint']}; border: 1px solid {t['accent-solid']}; }}\n"
        f"QTreeView, QTreeWidget {{ background: {t['bg-canvas']}; border: none; outline: 0; }}\n"
        f"QTreeView::item, QTreeWidget::item {{ min-height: 24px; border-radius: 5px; }}\n"
        f"QTreeView::item:hover, QTreeWidget::item:hover {{ background: {t['bg-field']}; }}\n"
        f"QTreeView::item:selected, QTreeWidget::item:selected {{ background: {t['accent-tint']}; color: #1A1A1A; }}\n"
        "QSplitter::handle { height: 1px; background: transparent; }\n"
        f"QFrame#nav_sec_hd {{ background: #F7F7F7; border: none;"
        f" border-top: 1px solid {t['border-divider']}; border-bottom: 1px solid {t['border-divider']}; }}\n"
        f"QFrame#nav_sec_hd QLabel {{ color: {t['text-secondary']}; font-size: 11px; font-weight: 600;"
        f" background: transparent; border: none; }}\n"
        "QScrollBar:vertical { width: 8px; background: transparent; margin: 2px 1px; border: none; }\n"
        "QScrollBar:horizontal { height: 8px; background: transparent; margin: 1px 2px; border: none; }\n"
        "QScrollBar::handle:vertical, QScrollBar::handle:horizontal {"
        f" background: {t['border-control']}; border-radius: 3px; min-height: 24px; min-width: 24px; }}\n"
        f"QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {t['text-disabled']}; }}\n"
        "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,"
        " QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical,"
        " QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,"
        " QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {"
        " width: 0px; height: 0px; border: none; background: transparent; }\n"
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


def aplicar_tema(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setPalette(montar_paleta())
    app.setStyleSheet(montar_qss())
    if FONTE_TEXTO in carregar_fontes():  # sem a Inter empacotada, mantém a fonte do sistema
        fonte = QFont(FONTE_TEXTO)
        fonte.setPixelSize(12)
        app.setFont(fonte)


class CheckV4(QCheckBox):
    """Checkbox v4 (16x16 arredondado azul) quando sem texto."""

    def __init__(self, texto: str = "", parent: QWidget | None = None) -> None:
        super().__init__(texto, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if not texto:
            self.setFixedSize(16, 16)

    def paintEvent(self, ev) -> None:
        if self.text():
            return super().paintEvent(ev)
        p, st = QPainter(self), self.checkState()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ligado = st != Qt.CheckState.Unchecked
        borda = TOKENS["accent-solid"] if ligado else TOKENS["border-control"]
        fundo = TOKENS["accent-solid"] if ligado else TOKENS["bg-canvas"]
        if not self.isEnabled():
            borda, fundo = TOKENS["border-control"], TOKENS["bg-field"] if ligado else TOKENS["bg-subtle"]
        p.setBrush(QColor(fundo)); p.setPen(QPen(QColor(borda), 1))
        p.drawRoundedRect(0.5, 0.5, 14.0, 14.0, 4.0, 4.0)
        if st == Qt.CheckState.Checked:
            from openbim_app.icones import pixmap
            p.drawPixmap(2, 2, pixmap("check", 11, "ativo" if self.isEnabled() else "desativado"))
        elif st == Qt.CheckState.PartiallyChecked:
            p.setPen(QPen(QColor("#FFFFFF" if self.isEnabled() else TOKENS["text-disabled"]), 1.8))
            p.drawLine(4, 8, 12, 8)
        p.end()


def check_linha_v4(pai: QWidget, texto: str) -> tuple[QLabel, CheckV4]:
    lbl, ck = QLabel(texto, pai), CheckV4("", pai)
    ck.setAccessibleName(texto)
    lbl.setBuddy(ck)
    return lbl, ck


def desenhar_divisorias_grade(widget: QWidget, grade: QGridLayout) -> None:
    """Preenche o fundo neutro do painel sem linhas horizontais entre campos."""
    p = QPainter(widget)
    p.fillRect(widget.rect(), QColor(TOKENS["bg-canvas"]))
    p.end()


def estilo_classe_v4(widget: QWidget, grade: QGridLayout, seta: str, edits=(), dir_larg: int = 138, t: dict[str, str] = TOKENS) -> None:
    """Aplica QSS, margens, fonte mono e alinhamento v4 nos paineis de classe."""
    widget.setStyleSheet(
        f"QFrame#CaixaTipo {{ background: #F7F7F7; border: 1px solid {t['border-control']}; border-radius: 6px; min-height: 30px; }}\n"
        f"QComboBox {{ background: {t['bg-subtle']}; border: 1px solid {t['border-control']}; border-radius: 5px; padding: 0 6px; min-height: 22px; max-height: 22px; font-size: 11.5px; }}\n"
        "QComboBox#ComboTipo { background: transparent; border: none; min-height: 22px; padding: 0 4px 0 0; }\n"
        "QComboBox::drop-down { border: none; width: 16px; background: transparent; }\n"
        f"QComboBox::down-arrow {{ image: url({seta}); width: 9px; height: 9px; }}\n"
        f"QPushButton#LinkTipo, QToolButton#LinkTipo {{ background: transparent; border: none; color: {t['accent-pressed']}; padding: 0 2px; }}\n"
        "QToolButton#LinkTipo::menu-indicator { image: none; width: 0; }\nQPushButton#LinkTipo:hover { text-decoration: underline; }\n"
        f"QLabel {{ color: {t['text-secondary']}; font-size: 12px; background: transparent; border: none; }}\n"
        "QLabel#val_ro { color: #1A1A1A; font-size: 12px; padding-right: 4px; }\n"
        "QLineEdit { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0 4px; min-height: 22px; max-height: 22px; color: #1A1A1A; font-size: 12px; }\n"
        f"QLineEdit:hover {{ background: {t['bg-field']}; border: 1px solid {t['border-control']}; }}\n"
        f"QLineEdit:focus {{ background: {t['bg-canvas']}; border: 1px solid {t['accent-solid']}; }}\n"
        "QLineEdit:disabled { color: #8C8C8C; }\n"
        f"QPushButton#BtnIconeCompacto {{ background: {t['bg-subtle']}; border: 1px solid {t['border-control']}; border-radius: 5px; padding: 0; }}\n"
        f"QPushButton#BtnIconeCompacto:hover {{ background: {t['bg-field']}; }}\n"
        f"QPushButton#btn_sec_v4 {{ background: {t['bg-canvas']}; border: 1px solid {t['border-control']}; border-radius: 6px; min-height: 26px; max-height: 26px; padding: 0 8px; font-size: 11.5px; font-weight: 500; color: #1A1A1A; }}\n"
        f"QPushButton#btn_sec_v4:hover {{ background: {t['bg-field']}; }}\n"
        f"QPushButton#btn_sec_v4:disabled {{ color: {t['text-disabled']}; border-color: {t['border-divider']}; }}\n"
    )
    grade.setContentsMargins(12, 0, 12, 0)
    grade.setHorizontalSpacing(6)
    grade.setVerticalSpacing(2)
    grade.setColumnStretch(0, 0)
    grade.setColumnMinimumWidth(0, 88)
    grade.setColumnStretch(1, 1)
    f_mono = QFont(FONTE_MONO)
    f_mono.setPixelSize(12)
    f_mono.setWeight(QFont.Weight.Medium)
    for w in edits:
        w.setFont(f_mono)
        w.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


class _AbasDockV4(QObject):
    """Observa QTabBars de dock do QMainWindow e exibe abas somente-icone no padrao v4."""

    def __init__(self, janela, mapa_icones: dict) -> None:
        super().__init__(janela)
        self._janela = janela
        self._por_ptr = {}
        self._por_titulo = {}
        self._hover: dict[int, int] = {}
        self._estado_icone: dict[tuple[int, int], tuple[str, bool]] = {}
        self._barras: list[QTabBar] = []
        self._sync = False
        for chave, cod in mapa_icones.items():
            if isinstance(chave, QDockWidget):
                self._por_ptr[shiboken6.getCppPointer(chave)[0]] = (chave, cod)
            else:
                self._por_titulo[str(chave)] = cod
        janela.installEventFilter(self)
        for barra in janela.findChildren(QTabBar):
            if barra.parent() is janela:
                self._anexar(barra)

    def _limpar_barra(self, chave_barra: int) -> None:
        self._hover.pop(chave_barra, None)
        for k in [k for k in self._estado_icone if k[0] == chave_barra]:
            self._estado_icone.pop(k, None)

    def _desanexar(self) -> None:
        if shiboken6.isValid(self._janela):
            self._janela.removeEventFilter(self)
        for barra in self._barras:
            if shiboken6.isValid(barra):
                barra.removeEventFilter(self)
        self._barras.clear()
        self._hover.clear()
        self._estado_icone.clear()

    def _resolver(self, barra: QTabBar, indice: int) -> tuple[str, str]:
        dado = barra.tabData(indice)
        if isinstance(dado, int) and dado in self._por_ptr:
            dock, cod = self._por_ptr[dado]
            return (dock.windowTitle() if shiboken6.isValid(dock) else ""), cod
        tit = barra.tabToolTip(indice) or barra.tabText(indice)
        return tit, self._por_titulo.get(tit, "")

    def _anexar(self, barra: QTabBar) -> None:
        if not shiboken6.isValid(barra) or barra.property("_abas_v4"):
            return
        barra.setProperty("_abas_v4", True)
        barra.setDrawBase(False)
        barra.setExpanding(False)
        barra.setIconSize(QSize(15, 15))
        barra.setFixedHeight(34)
        barra.setMouseTracking(True)
        barra.setStyleSheet(
            "QTabBar { background: #FFFFFF; border: none; border-bottom: 1px solid #EFEFEF; }\n"
            "QTabBar::tab { width: 26px; height: 26px; min-width: 26px; max-width: 26px;"
            " min-height: 26px; max-height: 26px; margin: 4px 2px; padding: 0; border: none; }\n"
            "QTabBar::tab:first { margin-left: 8px; }\n"
        )
        self._barras.append(barra)
        barra.installEventFilter(self)
        barra.destroyed.connect(lambda _o=None, k=id(barra): shiboken6.isValid(self) and self._limpar_barra(k))
        barra.currentChanged.connect(lambda _i, b=barra: shiboken6.isValid(self) and shiboken6.isValid(b) and self._sincronizar(b))
        self._sincronizar(barra)

    def _sincronizar(self, barra: QTabBar) -> None:
        if self._sync or not shiboken6.isValid(self) or not shiboken6.isValid(barra):
            return
        self._sync = True
        try:
            from openbim_app.icones import icone
            if barra.height() != 34:
                barra.setFixedHeight(34)
            atual = barra.currentIndex()
            for i in range(barra.count()):
                titulo, cod = self._resolver(barra, i)
                if titulo and barra.tabToolTip(i) != titulo:
                    barra.setTabToolTip(i, titulo)
                chave = (id(barra), i)
                estado = (cod, i == atual)
                if cod and self._estado_icone.get(chave) != estado:
                    self._estado_icone[chave] = estado
                    barra.setTabIcon(i, icone(cod, 15, "ativo" if i == atual else "repouso"))
            barra.update()
        finally:
            self._sync = False

    def _pintar(self, barra: QTabBar) -> None:
        if not shiboken6.isValid(barra):
            return
        from openbim_app.icones import pixmap
        p = QPainter(barra)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = barra.width(), barra.height()
        p.fillRect(barra.rect(), QColor(TOKENS["bg-canvas"]))
        p.setPen(QPen(QColor(TOKENS["border-divider"]), 1))
        p.drawLine(0, h - 1, w, h - 1)
        atual = barra.currentIndex()
        hover = self._hover.get(id(barra), -1)
        for i in range(barra.count()):
            r = barra.tabRect(i)
            box = QRect(r.left() + (8 if i == 0 else 2), (h - 26) // 2, 26, 26)
            ativo = i == atual
            if ativo or i == hover:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(TOKENS["accent-solid"] if ativo else "#F2F2F2"))
                p.drawRoundedRect(box, 6, 6)
            _, cod = self._resolver(barra, i)
            if cod:
                pm = pixmap(cod, 15, "ativo" if ativo else "repouso")
                p.drawPixmap(box.x() + (box.width() - pm.width()) // 2, box.y() + (box.height() - pm.height()) // 2, pm)
        p.end()

    def eventFilter(self, obj, ev) -> bool:
        if not shiboken6.isValid(self) or not shiboken6.isValid(self._janela) or not shiboken6.isValid(obj):
            return False
        if obj is self._janela and ev.type() == QEvent.Type.Close:
            self._desanexar()
            return False
        if obj is self._janela and ev.type() == QEvent.Type.ChildPolished and isinstance(ev.child(), QTabBar):
            self._anexar(ev.child())
        elif obj is self._janela and ev.type() == QEvent.Type.LayoutRequest:
            for barra in self._janela.findChildren(QTabBar):
                if shiboken6.isValid(barra) and barra.parent() is self._janela:
                    self._anexar(barra)
        elif isinstance(obj, QTabBar):
            t = ev.type()
            bid = id(obj)
            if t in (QEvent.Type.Show, QEvent.Type.LayoutRequest):
                self._sincronizar(obj)
            elif t in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
                idx = obj.tabAt(ev.position().toPoint())
                if self._hover.get(bid, -1) != idx:
                    self._hover[bid] = idx
                    obj.update()
            elif t == QEvent.Type.Leave and self._hover.get(bid, -1) != -1:
                self._hover[bid] = -1
                obj.update()
            elif t == QEvent.Type.Paint:
                self._pintar(obj)
                return True
        return super().eventFilter(obj, ev)


def configurar_abas_dock_v4(janela, mapa_icones: dict) -> _AbasDockV4:
    """Mantem as abas de QDockWidget da janela no padrao v4 (so icone, 34 px no topo)."""
    return _AbasDockV4(janela, mapa_icones)
