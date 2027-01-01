# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pecas flutuantes de interface para visibilidade: Camadas e menu."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache

from PySide6.QtCore import QAbstractItemModel, QByteArray, QEvent, QModelIndex, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QPushButton, QStyle, QStyleOptionViewItem, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from openbim_app.icones import PASTA as _PASTA_ICONES
from openbim_app.nomes_classes import nome_camada_pt
from openbim_app.propriedades_painel import _normalizar
from openbim_app.tema import FONTE_MONO, FONTE_TEXTO, TOKENS, qss_menu_v4
from openbim_app.visibilidade import Visibilidade

_ESTILO_POPOVER_V4 = f"""
QFrame#PopoverCamadas {{
    background-color: {TOKENS["bg-canvas"]};
    border: 1px solid {TOKENS["border-control"]};
    border-radius: 8px;
    color: #1A1A1A;
}}
QLabel {{ color: #1A1A1A; background: transparent; border: none; }}
QLabel#TituloPainel {{ font-weight: 600; font-size: 13px; color: #1A1A1A; }}
QLabel#SepCabecalho {{ color: {TOKENS["text-disabled"]}; font-size: 11px; padding: 0 2px; }}
QPushButton#LinkMostrarTodas, QPushButton#LinkOcultarTodas {{
    background: transparent; border: none; padding: 0; font-size: 11px; font-weight: 500;
}}
QPushButton#LinkMostrarTodas {{ color: #0B7FD4; }}
QPushButton#LinkMostrarTodas:hover:enabled {{ color: {TOKENS["accent-pressed"]}; text-decoration: underline; }}
QPushButton#LinkOcultarTodas {{ color: {TOKENS["text-secondary"]}; }}
QPushButton#LinkOcultarTodas:hover:enabled {{ color: #1A1A1A; text-decoration: underline; }}
QPushButton#LinkMostrarTodas:disabled, QPushButton#LinkOcultarTodas:disabled {{ color: {TOKENS["text-disabled"]}; }}
QLineEdit {{
    background-color: {TOKENS["bg-field"]};
    border: 1px solid {TOKENS["border-divider"]};
    border-radius: 5px;
    padding: 0 8px;
    color: #1A1A1A;
    font-size: 12px;
}}
QLineEdit:focus {{
    background-color: {TOKENS["bg-canvas"]};
    border: 1px solid {TOKENS["accent-solid"]};
}}
QListWidget {{ background-color: transparent; border: none; outline: 0; color: #1A1A1A; }}
QScrollBar:vertical {{ width: 8px; background: transparent; margin: 2px 0; border: none; }}
QScrollBar::handle:vertical {{ background: {TOKENS["border-control"]}; border-radius: 3px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {TOKENS["text-disabled"]}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    width: 0px; height: 0px; border: none; background: transparent;
}}
"""

_ROLE_SELO = Qt.ItemDataRole.UserRole + 1
_ROLE_OCULTA = Qt.ItemDataRole.UserRole + 2
_ROLE_CONTAGEM = Qt.ItemDataRole.UserRole + 3


@lru_cache(maxsize=8)
def _imagem_cor(codigo: str, tamanho: int, cor: str) -> QImage:
    svg = (_PASTA_ICONES / f"{codigo}.svg").read_text(encoding="utf-8").replace("currentColor", cor)
    img = QImage(tamanho, tamanho, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    return img


def _pixmap_cor(codigo: str, tamanho: int, cor: str) -> QPixmap:
    return QPixmap.fromImage(_imagem_cor(codigo, tamanho, cor))


class _ListaCamadas(QListWidget):
    """Lista que ajusta altura ao numero de camadas sem crescer alem do teto."""

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), min(max(self.count(), 1) * 30 + 2, 300))


class _DelegateCamada(QStyledItemDelegate):
    """Pinta linha limpa v4 (olho, nome e contagem mono) e alterna ao clicar."""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(option.rect.width(), 30)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        ret = option.rect
        oculta = bool(index.data(_ROLE_OCULTA))
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        fundo = "#F5F5F5" if hover else "#FFFFFF"

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.fillRect(ret, QColor(fundo))

        if ret.top() > 2:
            painter.setPen(QPen(QColor(TOKENS["border-divider"]), 1))
            painter.drawLine(ret.left(), ret.top(), ret.right(), ret.top())

        eye_rect = QRectF(ret.left() + 2, ret.top() + (ret.height() - 15.0) / 2.0, 15.0, 15.0)
        cor_olho = "#8C8C8C" if oculta else TOKENS["text-secondary"]
        painter.drawPixmap(eye_rect.toRect(), _pixmap_cor("eye", 15, cor_olho))
        if oculta:
            p0 = QPointF(eye_rect.left() + 2, eye_rect.bottom() - 2)
            p1 = QPointF(eye_rect.right() - 2, eye_rect.top() + 2)
            painter.setPen(QPen(QColor(fundo), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(p0, p1)
            painter.setPen(QPen(QColor("#8C8C8C"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(p0, p1)

        contagem = index.data(_ROLE_CONTAGEM) or ""
        f_cnt = QFont(FONTE_MONO)
        f_cnt.setPixelSize(11)
        w_cnt = QFontMetrics(f_cnt).horizontalAdvance(contagem) + 6 if contagem else 0

        f_nome = QFont(FONTE_TEXTO)
        f_nome.setPixelSize(12)
        painter.setFont(f_nome)
        painter.setPen(QColor("#8C8C8C" if oculta else "#1A1A1A"))
        nome_rect = ret.adjusted(26, 0, -(w_cnt + 8), 0)
        nome = QFontMetrics(f_nome).elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideRight, nome_rect.width())
        painter.drawText(nome_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, nome)

        if contagem:
            painter.setFont(f_cnt)
            painter.setPen(QColor("#8C8C8C"))
            painter.drawText(ret.adjusted(ret.width() - w_cnt - 4, 0, -2, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, contagem)

        painter.restore()

    def editorEvent(
        self,
        event: QEvent,
        model: QAbstractItemModel,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> bool:
        flags = model.flags(index)
        if not (flags & Qt.ItemFlag.ItemIsUserCheckable) or not (flags & Qt.ItemFlag.ItemIsEnabled):
            return False
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton
            and option.rect.contains(event.position().toPoint())
        ):
            atual = index.data(Qt.ItemDataRole.CheckStateRole)
            marcado = atual == Qt.CheckState.Checked or atual == Qt.CheckState.Checked.value
            novo = Qt.CheckState.Unchecked if marcado else Qt.CheckState.Checked
            return model.setData(index, novo, Qt.ItemDataRole.CheckStateRole)
        return super().editorEvent(event, model, option, index)


class PopoverCamadas(QFrame):
    """Popover flutuante com categorias da vista, busca e ações rápidas."""

    mudou = Signal()
    fechado = Signal()

    def __init__(self, vis: Visibilidade, elementos: Mapping[str, tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("PopoverCamadas")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setFixedWidth(280)
        self.setStyleSheet(_ESTILO_POPOVER_V4)
        self._vis = vis
        self._contagem = Counter(classe for _, classe in elementos.values())
        self._exemplo_guid: dict[str, str] = {}
        for guid, (_, classe) in elementos.items():
            self._exemplo_guid.setdefault(classe, guid)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        cab = QHBoxLayout()
        cab.setContentsMargins(2, 0, 2, 0)
        cab.setSpacing(4)
        titulo = QLabel(self.tr("Camadas"), self)
        titulo.setObjectName("TituloPainel")
        cab.addWidget(titulo)
        cab.addStretch(1)

        self.btn_mostrar_tudo = QPushButton(self.tr("Mostrar todas"), self)
        self.btn_mostrar_tudo.setObjectName("LinkMostrarTodas")
        self.btn_mostrar_tudo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mostrar_tudo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_mostrar_tudo.clicked.connect(self._ao_mostrar_tudo)
        cab.addWidget(self.btn_mostrar_tudo)

        sep = QLabel("·", self)
        sep.setObjectName("SepCabecalho")
        cab.addWidget(sep)

        self.btn_ocultar_todas = QPushButton(self.tr("Ocultar todas"), self)
        self.btn_ocultar_todas.setObjectName("LinkOcultarTodas")
        self.btn_ocultar_todas.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ocultar_todas.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_ocultar_todas.clicked.connect(self._ao_ocultar_todas)
        cab.addWidget(self.btn_ocultar_todas)
        layout.addLayout(cab)

        self.campo_busca = QLineEdit(self)
        self.campo_busca.setFixedHeight(28)
        self.campo_busca.setPlaceholderText(self.tr("Buscar categoria..."))
        self.campo_busca.addAction(QIcon(_pixmap_cor("search", 13, TOKENS["text-muted"])), QLineEdit.ActionPosition.LeadingPosition)
        self.campo_busca.textChanged.connect(self._filtrar)
        layout.addWidget(self.campo_busca)

        self.lista = _ListaCamadas(self)
        self.lista.setMouseTracking(True)
        self.lista.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.lista.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lista.setItemDelegate(_DelegateCamada(self.lista))
        self.lista.itemChanged.connect(self._ao_alternar_item)
        layout.addWidget(self.lista)

        self._montar_lista()
        self.atualizar()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(QColor(TOKENS["bg-canvas"]))
        p.setPen(QPen(QColor(TOKENS["border-control"]), 1))
        p.drawRoundedRect(0.5, 0.5, self.width() - 1, self.height() - 1, 8, 8)
        p.end()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.fechado.emit()

    def _categoria_oculta(self, classe: str) -> bool:
        guid = self._exemplo_guid[classe]
        return any(m.codigo == "categoria_oculta" for m in self._vis.motivos(guid))

    def rotulo_contagem(self, classe: str) -> str:
        """Retorna o texto de contagem da categoria ou 'N ocultos' quando oculta."""
        total = self._contagem.get(classe, 0)
        return f"{total} ocultos" if self._categoria_oculta(classe) else str(total)

    def _montar_lista(self) -> None:
        classes = sorted(
            self._contagem,
            key=lambda c: (-self._contagem[c], _normalizar(nome_camada_pt(c))),
        )
        self.lista.blockSignals(True)
        try:
            self.lista.clear()
            for classe in classes:
                item = QListWidgetItem(nome_camada_pt(classe))
                item.setData(Qt.ItemDataRole.UserRole, classe)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                self.lista.addItem(item)
        finally:
            self.lista.blockSignals(False)

    def _filtrar(self) -> None:
        termo = _normalizar(self.campo_busca.text().strip())
        for i in range(self.lista.count()):
            item = self.lista.item(i)
            item.setHidden(bool(termo) and termo not in _normalizar(item.text()))

    def atualizar(self) -> None:
        """Sincroniza estado de visibilidade, contagens e links do cabecalho."""
        self.lista.blockSignals(True)
        try:
            for i in range(self.lista.count()):
                item = self.lista.item(i)
                classe = item.data(Qt.ItemDataRole.UserRole)
                oculta = self._categoria_oculta(classe)
                item.setCheckState(Qt.CheckState.Unchecked if oculta else Qt.CheckState.Checked)
                item.setData(_ROLE_SELO, self.rotulo_contagem(classe))
                item.setData(_ROLE_OCULTA, oculta)
                item.setData(_ROLE_CONTAGEM, str(self._contagem.get(classe, 0)))
        finally:
            self.lista.blockSignals(False)

        self._filtrar()
        self.btn_mostrar_tudo.setEnabled(bool(self._vis.ocultos()))
        self.btn_ocultar_todas.setEnabled(any(not self._categoria_oculta(c) for c in self._contagem))

    def _ao_alternar_item(self, item: QListWidgetItem) -> None:
        classe = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self._vis.mostrar_categoria(classe)
        else:
            self._vis.ocultar_categoria(classe)
        self.atualizar()
        self.mudou.emit()

    def _ao_mostrar_tudo(self) -> None:
        self._vis.mostrar_tudo()
        self.atualizar()
        self.mudou.emit()

    def _ao_ocultar_todas(self) -> None:
        for classe in self._contagem:
            self._vis.ocultar_categoria(classe)
        self.atualizar()
        self.mudou.emit()


def menu_contexto(
    vis: Visibilidade, elementos: Mapping[str, tuple[str, str]], guids: Sequence[str], *,
    ao_mudar: Callable[[], None], parent: QWidget | None = None,
) -> QMenu:
    """Constroi o menu de contexto de visibilidade para os elementos selecionados."""
    menu = QMenu(parent)
    menu.setObjectName("MenuContextoVisibilidade")
    menu.setStyleSheet(qss_menu_v4())

    def _add(alvo: QMenu, texto: str, fn: Callable[[], None]) -> QAction:
        act = alvo.addAction(texto)
        act._menu_ref = menu  # mantem QMenu vivo enquanto a QAction for referenciada
        act.triggered.connect(lambda: (fn(), ao_mudar()))
        return act

    lista_guids = list(guids)
    if lista_guids:
        sufixo = "elementos" if len(lista_guids) > 1 else "elemento"
        ocultos = vis.ocultos()
        if all(g in ocultos for g in lista_guids):
            _add(menu, f"Mostrar {sufixo}", lambda: vis.mostrar_elementos(lista_guids))
        else:
            _add(menu, f"Ocultar {sufixo}", lambda: vis.ocultar_elementos(lista_guids))

        classes = {elementos[g][1] for g in lista_guids}
        classe_unica = next(iter(classes)) if len(classes) == 1 else None
        if classe_unica is not None:
            _add(menu, f"Ocultar categoria {nome_camada_pt(classe_unica)}",
                 lambda: vis.ocultar_categoria(classe_unica))

        _add(menu, f"Isolar {sufixo}", lambda: vis.isolar(lista_guids))

        if classe_unica is not None:
            _add(menu, f"Isolar categoria {nome_camada_pt(classe_unica)}",
                 lambda: vis.isolar_categoria(classe_unica))

        sub_transp = menu.addMenu("Transparência")
        for rotulo, alfa in (("100% (opaco)", 1.0), ("75%", 0.75), ("50%", 0.5), ("25%", 0.25)):
            _add(sub_transp, rotulo, lambda a=alfa: vis.definir_transparencia(lista_guids, a))

        menu.addSeparator()

    act_tudo = _add(menu, "Mostrar tudo", vis.mostrar_tudo)
    act_tudo.setEnabled(bool(vis.ocultos()))
    return menu
