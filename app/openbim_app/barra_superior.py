# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra superior v4 (36 px): faixa ASCII, pílulas brancas, controles de janela e paleta Ctrl+K."""
from pathlib import Path
import unicodedata

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QMenuBar, QPushButton, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget,
)

from openbim_app.icones import icone
from openbim_app.tema import FONTE_MONO, FONTE_TEXTO, TOKENS as T, _linhas_ascii, qss_menu_v4

ALTURA_BARRA, _MARGEM = 36, 5
_ICONES_ACAO = {
    "action_new": "plus", "action_open": "open", "action_save": "save", "action_save_as": "save",
    "action_export_2x3": "exp", "action_preferences": "gear", "action_quit": "exit",
    "action_desfazer": "undo", "action_refazer": "redo", "acao_niveis": "level",
    "acao_eixos": "layers", "acao_tipos": "type", "action_about": "info", "action_logs": "folder",
}


def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).casefold()


def _fonte(familia: str, px: int, peso: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(familia); f.setPixelSize(px); f.setWeight(peso)
    return f


def _sep(horiz: bool = False, parent=None) -> QFrame:
    f = QFrame(parent)
    f.setFixedHeight(1) if horiz else f.setFixedSize(1, 16)
    f.setStyleSheet(f"background: {T['border-divider' if horiz else 'border-control']};")
    return f


def _botao(codigo: str, tamanho: int, dica: str) -> QToolButton:
    b = QToolButton()
    b.setIcon(icone(codigo, tamanho)); b.setIconSize(QSize(tamanho, tamanho))
    b.setToolTip(dica); b.setCursor(Qt.CursorShape.PointingHandCursor); b.setFixedSize(24, 24)
    b.setStyleSheet(
        f"QToolButton {{ background: rgba(255,255,255,245); border: 1px solid {T['border-control']}; border-radius: 6px; }}"
        f"QToolButton:hover:!disabled {{ background: {T['bg-field']}; }}"
        f"QToolButton:pressed:!disabled {{ background: {T['accent-tint']}; border-color: {T['accent-solid']}; }}"
        "QToolButton:disabled { background: rgba(255,255,255,215); border: 1px solid #EAEAEA; }"
    )
    return b


class _BotaoJanela(QPushButton):
    """Botão integrado (minimizar, maximizar/restaurar, fechar) na faixa de 36 px."""

    def __init__(self, tipo: str, dica: str, parent=None) -> None:
        super().__init__(parent)
        self._tipo = tipo; self.setFixedSize(24, 22); self.setToolTip(dica)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True); self.setStyleSheet("background: transparent; border: none;")

    def paintEvent(self, _ev) -> None:
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover, press = self.underMouse(), self.isDown()
        if hover or press:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(T["danger-bg"] if self._tipo == "close" else T["bg-field"]))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 4, 4)
        cor = T["danger"] if (self._tipo == "close" and (hover or press)) else (T["text-primary"] if hover else T["text-secondary"])
        p.setPen(QPen(QColor(cor), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)); p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = self.width() // 2, self.height() // 2
        if self._tipo == "min":
            p.drawLine(cx - 4, cy + 1, cx + 4, cy + 1)
        elif self._tipo == "max":
            p.drawRect(QRectF(cx - 4.0, cy - 4.0, 8.0, 8.0))
            if self.window().isMaximized():
                p.drawPolyline([QPoint(cx - 2, cy - 6), QPoint(cx + 6, cy - 6), QPoint(cx + 6, cy + 2)])
        else:
            p.drawLine(cx - 4, cy - 4, cx + 4, cy + 4); p.drawLine(cx + 4, cy - 4, cx - 4, cy + 4)
        p.end()


class _DelegateComando(QStyledItemDelegate):
    def sizeHint(self, option, _index) -> QSize:
        return QSize(option.rect.width(), 34)

    def paint(self, p: QPainter, option, index) -> None:
        p.save(); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        rr = QRectF(option.rect).adjusted(6, 1, -6, -1)
        if sel or (option.state & QStyle.StateFlag.State_MouseOver):
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(T["accent-tint"] if sel else T["bg-field"])); p.drawRoundedRect(rr, 5, 5)
        if isinstance(ic := index.data(Qt.ItemDataRole.DecorationRole), QIcon) and not ic.isNull():
            ic.paint(p, QRect(int(rr.left() + 9), int(rr.top() + 8), 16, 16), Qt.AlignmentFlag.AlignCenter, QIcon.Mode.Active if sel else QIcon.Mode.Normal)
        rx = rr.right() - 10.0
        if atalho := (index.data(Qt.ItemDataRole.UserRole + 1) or ""):
            fk = _fonte(FONTE_MONO, 10, QFont.Weight.Medium); kw = QFontMetrics(fk).horizontalAdvance(atalho) + 12.0
            kr = QRectF(rx - kw, rr.top() + 6.0, kw, 20.0)
            p.setBrush(QColor("#FFFFFF" if sel else T["bg-subtle"])); p.setPen(QPen(QColor("#BFE4FF" if sel else T["border-frame"]), 1))
            p.drawRoundedRect(kr.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4); p.setFont(fk); p.setPen(QColor("#8C8C8C")); p.drawText(kr, Qt.AlignmentFlag.AlignCenter, atalho)
            rx = kr.left() - 10.0
        if cat := (index.data(Qt.ItemDataRole.UserRole + 2) or ""):
            fc = _fonte(FONTE_TEXTO, 11); cw = QFontMetrics(fc).horizontalAdvance(cat) + 4.0
            p.setFont(fc); p.setPen(QColor(T["text-muted"])); p.drawText(QRectF(rx - cw, rr.top(), cw, rr.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, cat)
            rx -= cw + 8.0
        p.setFont(_fonte(FONTE_TEXTO, 12, QFont.Weight.Medium)); p.setPen(QColor(T["text-primary"]))
        tx = rr.left() + 32.0; w_disp = max(40.0, rx - tx)
        p.drawText(QRectF(tx, rr.top(), w_disp, rr.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QFontMetrics(p.font()).elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideRight, int(w_disp)))
        p.restore()


class BuscaComando(QDialog):
    """Paleta funcional Ctrl+K em branco puro (#FFFFFF): filtra comandos reais e executa com Enter."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("busca_comando"); self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True); self.setFixedWidth(460)
        self._itens, self._filtrados = self._coletar_comandos(parent), []
        raiz = QVBoxLayout(self); raiz.setContentsMargins(1, 1, 1, 1); raiz.setSpacing(0)

        topo = QWidget(self); topo.setFixedHeight(42)
        tl = QHBoxLayout(topo); tl.setContentsMargins(14, 0, 12, 0); tl.setSpacing(8)
        lupa = QLabel(topo); lupa.setPixmap(icone("search", 14, "repouso").pixmap(14, 14)); tl.addWidget(lupa)
        self.campo = QLineEdit(topo); self.campo.setPlaceholderText(self.tr("Digite um comando, ferramenta ou vista…"))
        self.campo.setStyleSheet(f"background: transparent; border: none; font-size: 12px; color: {T['text-primary']};")
        self.campo.textChanged.connect(self._filtrar); self.campo.installEventFilter(self); tl.addWidget(self.campo, 1)
        esc = QPushButton("Esc", topo); esc.setFocusPolicy(Qt.FocusPolicy.NoFocus); esc.setAutoDefault(False)
        esc.setCursor(Qt.CursorShape.PointingHandCursor); esc.clicked.connect(self.reject)
        esc.setStyleSheet(f"QPushButton {{ font-family: '{FONTE_MONO}'; font-size: 10px; font-weight: 500; color: #8C8C8C; background: {T['bg-subtle']}; border: 1px solid {T['border-frame']}; border-radius: 4px; padding: 2px 7px; }} QPushButton:hover {{ background: {T['bg-field']}; color: {T['text-primary']}; }}")
        tl.addWidget(esc); raiz.addWidget(topo); raiz.addWidget(_sep(True, self))

        self.lista = QListWidget(self); self.lista.setFrameShape(QFrame.Shape.NoFrame)
        self.lista.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lista.setItemDelegate(_DelegateComando(self.lista)); self.lista.setMouseTracking(True)
        self.lista.setStyleSheet("background: transparent; border: none; outline: 0; padding: 4px 0;")
        self.lista.itemActivated.connect(lambda _it: self._executar()); self.lista.itemClicked.connect(lambda _it: self._executar())
        self.lista.installEventFilter(self); raiz.addWidget(self.lista)

        self._vazio = QLabel(self.tr("Nenhum comando encontrado"), self)
        self._vazio.setAlignment(Qt.AlignmentFlag.AlignCenter); self._vazio.setFixedHeight(56)
        self._vazio.setStyleSheet(f"color: {T['text-muted']}; font-size: 12px;"); self._vazio.hide(); raiz.addWidget(self._vazio)
        raiz.addWidget(_sep(True, self))

        rodape = QWidget(self); rodape.setFixedHeight(28)
        rodape.setStyleSheet(f"background: {T['bg-subtle']}; border-bottom-left-radius: 7px; border-bottom-right-radius: 7px;")
        rl = QHBoxLayout(rodape); rl.setContentsMargins(14, 0, 14, 0)
        dica = QLabel(self.tr("↑↓ navega    Enter executa    Esc fecha"), rodape)
        dica.setStyleSheet(f"color: {T['text-muted']}; font-size: 11px; background: transparent;"); rl.addWidget(dica)
        raiz.addWidget(rodape); self._filtrar(""); self.campo.setFocus()

    def _coletar_comandos(self, janela) -> list[tuple]:
        if janela is None or not hasattr(janela, "menuBar"):
            return []
        if hasattr(janela, "_atualizar_menu_editar"):
            janela._atualizar_menu_editar()
        atalhos = janela.despachante_atalhos.mapa() if hasattr(janela, "despachante_atalhos") else {}
        ico_acao = {getattr(janela, a, None): c for a, c in _ICONES_ACAO.items() if getattr(janela, a, None) is not None}
        itens, vistos = [], set()

        def _add(nome: str, cat: str, atalho: str, ic: QIcon, fn) -> None:
            if nome and (nome, cat) not in vistos:
                vistos.add((nome, cat)); itens.append((nome, cat, atalho, ic, fn))

        col = getattr(janela, "coluna_ferramentas", None)
        if col is not None and hasattr(col, "_acoes"):
            ed = {"mover", "copiar", "girar", "espelhar", "alinhar", "aparar_estender", "selecionar", "medir"}
            for ch, ac in col._acoes.items():
                if ac.isEnabled():
                    alvos = [(k, s.text().split("·")[0].strip(), s.icon()) for k, s in col._acoes_estrutura.items() if s.isEnabled()] if ch == "estrutura" and hasattr(col, "_acoes_estrutura") else [(ch, ac.text(), ac.icon())]
                    for k, rot, ic in alvos:
                        _add(rot, janela.tr("Editar" if k in ed else "Modelo"), atalhos.get(k, ""), ic, lambda c=k: janela._acionar_comando(c))

        recentes = getattr(janela, "menu_recentes", None)
        for ac_m in janela.menuBar().actions():
            if (menu := ac_m.menu()) is None:
                continue
            cat = ac_m.text().replace("&", "").strip()
            for ac in menu.actions():
                if ac.isSeparator() or not ac.isVisible() or not ac.isEnabled():
                    continue
                if (sub := ac.menu()) is not None:
                    if sub is not recentes:
                        for sa in sub.actions():
                            if not sa.isSeparator() and sa.isVisible() and sa.isEnabled():
                                _add(sa.text().replace("&", "").strip(), cat, sa.shortcut().toString(), sa.icon(), sa.trigger)
                    continue
                nome = ac.text().replace("&", "").strip()
                ic = ac.icon() if not ac.icon().isNull() else (icone(cod, 16) if (cod := ico_acao.get(ac) or ("cube" if cat == janela.tr("Vista") else None)) else QIcon())
                sc = ac.shortcut().toString() or (atalhos.get("enquadrar_tudo", "") if nome == "Enquadrar tudo" else atalhos.get("enquadrar_selecao", "") if nome == "Enquadrar seleção" else "")
                _add(nome, cat, sc, ic, ac.trigger)
        return itens

    def _filtrar(self, texto: str) -> None:
        q = _sem_acento(texto.strip())
        self._filtrados = list(self._itens) if not q else [
            it for _, _, it in sorted(((0 if _sem_acento(it[0]).startswith(q) else 1, i, it) for i, it in enumerate(self._itens)
                                       if q in _sem_acento(it[0]) or q in _sem_acento(it[1]) or q in _sem_acento(it[2])), key=lambda t: (t[0], t[1]))
        ]
        self.lista.clear()
        for nome, cat, atalho, ic, _ in self._filtrados:
            it = QListWidgetItem(ic, nome); it.setData(Qt.ItemDataRole.UserRole + 1, atalho); it.setData(Qt.ItemDataRole.UserRole + 2, cat); self.lista.addItem(it)
        tem = bool(self._filtrados); self.lista.setVisible(tem); self._vazio.setVisible(not tem)
        alt = min(len(self._filtrados), 8) * 34 + 8 if tem else 56
        self.lista.setFixedHeight(alt if tem else 0); self.setFixedHeight(42 + 2 + alt + 28 + 2)
        if tem:
            self.lista.setCurrentRow(0)

    def _executar(self) -> None:
        if 0 <= (idx := self.lista.currentRow()) < len(self._filtrados):
            fn = self._filtrados[idx][4]; self.accept(); fn()

    def keyPressEvent(self, ev) -> None:
        k = ev.key()
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down) and (n := self.lista.count()):
            return self.lista.setCurrentRow((self.lista.currentRow() + (-1 if k == Qt.Key.Key_Up else 1)) % n)
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return self._executar()
        super().keyPressEvent(ev)

    def eventFilter(self, obj, ev) -> bool:
        if not shiboken6.isValid(self) or not shiboken6.isValid(obj):
            return False
        if ev.type() == QEvent.Type.KeyPress and ev.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.keyPressEvent(ev); return True
        return super().eventFilter(obj, ev)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(T["bg-canvas"])); p.setPen(QPen(QColor(T["border-control"]), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8); p.end()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        if (pai := self.parentWidget()) is not None:
            self.move(pai.mapToGlobal(QPoint((pai.width() - self.width()) // 2, ALTURA_BARRA + 14)))
        self.campo.setFocus()


class BarraMenuV4(QMenuBar):
    """QMenuBar 36 px com faixa ASCII oficial e arraste/duplo-clique na área livre."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent); self._arrasto = None
        self.setFixedHeight(ALTURA_BARRA); self.setMouseTracking(True)

    def paintEvent(self, ev) -> None:
        p, w, h = QPainter(self), self.width(), self.height()
        p.fillRect(self.rect(), QColor(T["bg-canvas"]))
        cor = QColor(T["accent-solid"]); cor.setAlphaF(0.55); p.setPen(cor); p.setFont(_fonte(FONTE_MONO, 12))
        for i, linha in enumerate(_linhas_ascii()[23:]):
            if (y := 10 + i * 10) - 12 > h:
                break
            p.drawText(39, y, linha)
        p.setPen(QPen(QColor(T["border-frame"]), 1)); p.drawLine(0, h - 1, w, h - 1); p.end()
        super().paintEvent(ev)

    def _na_area_livre(self, pos: QPoint) -> bool:
        centro = getattr(getattr(self.window(), "barra_superior", None), "centro", None)
        return self.actionAt(pos) is None and all(not w.isVisible() or not w.geometry().contains(pos)
                                                 for w in self.children() if isinstance(w, QWidget) and w is not centro)

    def mouseDoubleClickEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self._na_area_livre(ev.position().toPoint()):
            w = self.window(); w.showNormal() if w.isMaximized() else w.showMaximized(); return
        super().mouseDoubleClickEvent(ev)

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self._na_area_livre(ev.position().toPoint()) and not (w := self.window()).isMaximized():
            wh = w.windowHandle()
            if wh is None or not wh.startSystemMove():
                self._arrasto = ev.globalPosition().toPoint() - w.frameGeometry().topLeft()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:
        if self._arrasto is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(ev.globalPosition().toPoint() - self._arrasto); return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        self._arrasto = None; super().mouseReleaseEvent(ev)


class BarraSuperior(QObject):
    def __init__(self, janela):
        super().__init__(janela)
        self.janela, self._mb, self._redim, self._cursor_borda = janela, janela.menuBar(), None, False
        mb = self._mb; mb.setFixedHeight(ALTURA_BARRA)
        mb.setStyleSheet(
            f"QMenuBar {{ spacing: 4px; background: transparent; border: none; padding: 0px; }}"
            f"QMenuBar::item {{ padding: 3px 9px; margin: 5px 0px; border-radius: 6px; background: rgba(255,255,255,245); border: 1px solid {T['border-control']}; color: {T['text-primary']}; }}"
            f"QMenuBar::item:selected {{ background: {T['bg-field']}; border: 1px solid {T['border-control']}; color: {T['text-primary']}; }}"
            f"QMenuBar::item:pressed {{ background: {T['accent-tint']}; border: 1px solid {T['accent-solid']}; color: #0B7FD4; }}"
            "QMenuBar::item:disabled { color: #B0B0B0; background: rgba(255,255,255,215); border: 1px solid #EAEAEA; }" + qss_menu_v4()
        )
        self.monograma = _botao("brand", 18, janela.tr("Menu do programa"))
        self.monograma.setObjectName("monograma"); self.monograma.setFixedSize(38, ALTURA_BARRA - 1)
        self.monograma.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.monograma.setStyleSheet(f"QToolButton {{ background: {T['bg-canvas']}; border: none; border-right: 1px solid {T['border-frame']}; border-radius: 0; }} QToolButton:hover {{ background: {T['bg-field']}; }} QToolButton::menu-indicator {{ image: none; }}")
        self.menu_programa = QMenu(self.monograma); self.menu_programa.setStyleSheet(qss_menu_v4())
        for it in (janela.action_new, janela.action_open, janela.menu_recentes, None, janela.action_preferences, None, janela.action_quit):
            self.menu_programa.addSeparator() if it is None else (self.menu_programa.addMenu(it) if isinstance(it, QMenu) else self.menu_programa.addAction(it))
        self.monograma.setMenu(self.menu_programa)

        self.desfazer, self.refazer = _botao("undo", 13, janela.tr("Desfazer")), _botao("redo", 13, janela.tr("Refazer"))
        self.desfazer.clicked.connect(lambda _c=False: janela.desfazer_global())
        self.refazer.clicked.connect(lambda _c=False: janela.desfazer_global(refazer=True))

        self.canto_esquerdo = QWidget(); le = QHBoxLayout(self.canto_esquerdo); le.setContentsMargins(0, 0, 8, 0); le.addWidget(self.monograma)
        mb.setCornerWidget(self.canto_esquerdo, Qt.Corner.TopLeftCorner)

        self.grupo_desfazer = QWidget(mb); lg = QHBoxLayout(self.grupo_desfazer); lg.setContentsMargins(0, 0, 0, 0); lg.setSpacing(4); self.divisor = _sep()
        for w in (self.divisor, self.desfazer, self.refazer):
            lg.addWidget(w)

        self.ponto = QLabel(); self.ponto.setFixedSize(6, 6); self.ponto.setStyleSheet(f"background: {T['accent-solid']}; border-radius: 3px; border: none;")
        self.nome = QLabel(); self.nome.setStyleSheet(f"color: {T['text-primary']}; font-size: 12px; font-weight: 500; background: transparent; border: none;")
        self.centro = QFrame(mb); self.centro.setObjectName("pilula_projeto"); self.centro.setFixedHeight(26); self.centro.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.centro.setStyleSheet(f"QFrame#pilula_projeto {{ background: rgba(255,255,255,245); border: 1px solid {T['border-control']}; border-radius: 6px; }}")
        lc = QHBoxLayout(self.centro); lc.setContentsMargins(10, 0, 10, 0); lc.setSpacing(6); lc.addWidget(self.ponto); lc.addWidget(self.nome)

        self.busca = QToolButton(); self.busca.setFixedHeight(26); self.busca.setCursor(Qt.CursorShape.PointingHandCursor)
        self.busca.setStyleSheet(f"QToolButton {{ background: {T['bg-canvas']}; border: 1px solid {T['border-control']}; border-radius: 6px; }} QToolButton:hover {{ background: {T['bg-field']}; }}")
        lb = QHBoxLayout(self.busca); lb.setContentsMargins(8, 0, 6, 0); lb.setSpacing(6)
        lupa = QLabel(self.busca); lupa.setPixmap(icone("search", 13, "repouso").pixmap(13, 13))
        txt_b = QLabel(janela.tr("Buscar comando"), self.busca); txt_b.setStyleSheet(f"color: {T['text-muted']}; font-size: 11px; background: transparent; border: none;")
        kbd_b = QLabel("Ctrl+K", self.busca); kbd_b.setFixedHeight(18); kbd_b.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kbd_b.setStyleSheet(f"font-family: '{FONTE_MONO}'; font-size: 10px; font-weight: 500; color: #8C8C8C; background: {T['bg-subtle']}; border: 1px solid {T['border-frame']}; border-radius: 4px; padding: 0 5px;")
        for w in (lupa, txt_b, kbd_b):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True); lb.addWidget(w)
        self.busca.setFixedWidth(lb.sizeHint().width() + 4); self.busca.clicked.connect(lambda _c=False: self.abrir_busca())
        QShortcut(QKeySequence("Ctrl+K"), janela, activated=self.abrir_busca)

        controles = QFrame(); controles.setFixedHeight(26); controles.setStyleSheet(f"QFrame {{ background: rgba(255,255,255,246); border: 1px solid {T['border-control']}; border-radius: 6px; }}")
        lctrl = QHBoxLayout(controles); lctrl.setContentsMargins(3, 1, 3, 1); lctrl.setSpacing(2)
        self.btn_minimizar = _BotaoJanela("min", janela.tr("Minimizar"), controles); self.btn_minimizar.clicked.connect(janela.showMinimized)
        self.btn_maximizar = _BotaoJanela("max", janela.tr("Maximizar"), controles); self.btn_maximizar.clicked.connect(lambda: janela.showNormal() if janela.isMaximized() else janela.showMaximized())
        self.btn_fechar = _BotaoJanela("close", janela.tr("Fechar"), controles); self.btn_fechar.clicked.connect(janela.close)
        for b in (self.btn_minimizar, self.btn_maximizar, self.btn_fechar):
            lctrl.addWidget(b)

        dir_ = self.canto_direito = QWidget(); dir_.setFixedHeight(ALTURA_BARRA)
        ld = QHBoxLayout(dir_); ld.setContentsMargins(0, 0, 8, 0); ld.setSpacing(8)
        for w in (self.busca, _sep(), controles):
            ld.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        mb.setCornerWidget(dir_, Qt.Corner.TopRightCorner)
        mb.installEventFilter(self); janela.installEventFilter(self); janela.setAttribute(Qt.WidgetAttribute.WA_Hover, True); self.atualizar()

    def _bordas_em(self, gp: QPoint) -> Qt.Edges:
        j = self.janela; p, w, h = j.mapFromGlobal(gp), j.width(), j.height()
        if j.isMaximized() or j.isFullScreen() or not (0 <= p.x() < w and 0 <= p.y() < h):
            return Qt.Edges()
        return ((Qt.Edge.LeftEdge if p.x() < _MARGEM else Qt.Edge.RightEdge if p.x() >= w - _MARGEM else Qt.Edges())
                | (Qt.Edge.TopEdge if p.y() < _MARGEM else Qt.Edge.BottomEdge if p.y() >= h - _MARGEM else Qt.Edges()))

    def _atualizar_cursor_borda(self, edges: Qt.Edges) -> None:
        if not edges:
            if self._cursor_borda:
                QApplication.restoreOverrideCursor(); self._cursor_borda = False
            return
        cur = (Qt.CursorShape.SizeFDiagCursor if edges in (Qt.Edge.LeftEdge | Qt.Edge.TopEdge, Qt.Edge.RightEdge | Qt.Edge.BottomEdge)
               else Qt.CursorShape.SizeBDiagCursor if edges in (Qt.Edge.RightEdge | Qt.Edge.TopEdge, Qt.Edge.LeftEdge | Qt.Edge.BottomEdge)
               else Qt.CursorShape.SizeHorCursor if edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge) else Qt.CursorShape.SizeVerCursor)
        QApplication.changeOverrideCursor(cur) if self._cursor_borda else QApplication.setOverrideCursor(cur); self._cursor_borda = True

    def filtrar_evento(self, obj, ev) -> bool:
        t = ev.type()
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.janela) or not shiboken6.isValid(obj) or not (isinstance(obj, QWidget) and obj.window() is self.janela):
            if t in (QEvent.Type.WindowDeactivate, QEvent.Type.Leave) and self._cursor_borda:
                self._atualizar_cursor_borda(Qt.Edges())
            return False
        if t == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
            if edges := self._bordas_em(gp := ev.globalPosition().toPoint()):
                if (wh := self.janela.windowHandle()) is None or not wh.startSystemResize(edges):
                    self._redim = (edges, gp, QRect(self.janela.geometry()))
                return True
        elif t == QEvent.Type.MouseMove:
            gp = ev.globalPosition().toPoint()
            if self._redim is not None and ev.buttons() & Qt.MouseButton.LeftButton:
                edges, gp0, g0 = self._redim; r, ms = QRect(g0), self.janela.minimumSize().expandedTo(self.janela.minimumSizeHint())
                if edges & Qt.Edge.LeftEdge: r.setLeft(min(g0.right() - ms.width() + 1, g0.left() + gp.x() - gp0.x()))
                elif edges & Qt.Edge.RightEdge: r.setRight(max(g0.left() + ms.width() - 1, g0.right() + gp.x() - gp0.x()))
                if edges & Qt.Edge.TopEdge: r.setTop(min(g0.bottom() - ms.height() + 1, g0.top() + gp.y() - gp0.y()))
                elif edges & Qt.Edge.BottomEdge: r.setBottom(max(g0.top() + ms.height() - 1, g0.bottom() + gp.y() - gp0.y()))
                self.janela.setGeometry(r); return True
            if ev.buttons() == Qt.MouseButton.NoButton:
                self._atualizar_cursor_borda(self._bordas_em(gp))
        elif t == QEvent.Type.HoverMove and self._redim is None:
            self._atualizar_cursor_borda(self._bordas_em(obj.mapToGlobal(ev.position().toPoint())))
        elif t == QEvent.Type.MouseButtonRelease and self._redim is not None:
            self._redim = None; return True
        return False

    def desanexar(self) -> None:
        """So depois do fechamento aceito: "Cancelar" mantem a barra viva."""
        self._atualizar_cursor_borda(Qt.Edges())
        if shiboken6.isValid(self._mb):
            self._mb.removeEventFilter(self)
        self.janela.removeEventFilter(self)

    def eventFilter(self, obj, ev):
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.janela) or not shiboken6.isValid(obj):
            return False
        if obj is self.janela and ev.type() == QEvent.Type.WindowStateChange:
            if shiboken6.isValid(self.btn_maximizar):
                self.btn_maximizar.setToolTip(self.janela.tr("Restaurar") if self.janela.isMaximized() else self.janela.tr("Maximizar"))
                self.btn_maximizar.update()
            self._atualizar_cursor_borda(Qt.Edges())
        elif obj is self._mb and ev.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._centrar()
        return False

    def _centrar(self) -> None:
        mb = self._mb; self.centro.adjustSize(); self.grupo_desfazer.adjustSize()
        if vis := [a for a in mb.actions() if a.isVisible()]:
            self.grupo_desfazer.move(mb.actionGeometry(vis[-1]).right() + 8, (mb.height() - self.grupo_desfazer.height()) // 2)
        self.centro.move((mb.width() - self.centro.width()) // 2, (mb.height() - self.centro.height()) // 2)

    def atualizar(self) -> None:
        j = self.janela; self.desfazer.setEnabled(j.action_desfazer.isEnabled()); self.refazer.setEnabled(j.action_refazer.isEnabled())
        self.desfazer.setToolTip(j.action_desfazer.text()); self.refazer.setToolTip(j.action_refazer.text())
        if hasattr(j, "menu_modelo"):
            j.menu_modelo.menuAction().setEnabled(j.projeto is not None)
        tem_ifc = bool(j._caminho_ifc)
        self.ponto.setVisible(tem_ifc and j._titulo_modificado)
        self.nome.setStyleSheet(
            f"color: {T['text-primary'] if tem_ifc else '#888888'}; font-size: 12px; font-weight: 500; background: transparent; border: none;"
        )
        self.nome.setText(Path(j._caminho_ifc).stem if tem_ifc else j.tr("nenhum projeto aberto")); self._centrar()

    def abrir_busca(self) -> None:
        self.dialogo = BuscaComando(self.janela); self.dialogo.show()
