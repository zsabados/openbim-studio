# SPDX-License-Identifier: AGPL-3.0-or-later
"""Estilo visual v4 unificado (faixa 34 px, pílula da ferramenta e controles) para barras de opções contextuais."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QProxyStyle, QPushButton, QStyle, QToolBar, QWidget,
)

from openbim_app.icones import PASTA as _PASTA_ICONES
from openbim_app.tema import FONTE_MONO, TOKENS as T

ALTURA_FAIXA = 34
_COR_PILULA = T["accent-solid"]


@lru_cache(maxsize=32)
def _pixmap_cor(codigo: str, tamanho: int, cor: str) -> QPixmap:
    svg = (_PASTA_ICONES / f"{codigo}.svg").read_text(encoding="utf-8").replace("currentColor", cor)
    pm = QPixmap(tamanho, tamanho)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    return pm


class _EstiloCheckV4(QProxyStyle):
    """Pinta caixa 15x15 (raio 4 px, #CCCCCC / #0D99FF com check branco) preservando o texto nativo."""

    def pixelMetric(self, metric, option=None, widget=None) -> int:
        if metric in (QStyle.PixelMetric.PM_IndicatorWidth, QStyle.PixelMetric.PM_IndicatorHeight):
            return 15
        return super().pixelMetric(metric, option, widget)

    def drawPrimitive(self, element, option, painter: QPainter, widget=None) -> None:
        if element != QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            return super().drawPrimitive(element, option, painter, widget)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ligado = bool(option.state & QStyle.StateFlag.State_On)
        ativo = bool(option.state & QStyle.StateFlag.State_Enabled)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        r = QRectF(
            option.rect.x() + (option.rect.width() - 15) / 2.0 + 0.5,
            option.rect.y() + (option.rect.height() - 15) / 2.0 + 0.5,
            14.0,
            14.0,
        )
        if ligado:
            cor = _COR_PILULA if ativo else T["text-disabled"]
            painter.setBrush(QColor(cor))
            painter.setPen(QPen(QColor(cor), 1))
        else:
            painter.setBrush(QColor(T["bg-canvas"] if ativo else T["bg-field"]))
            borda = "#999999" if (hover and ativo) else ("#CCCCCC" if ativo else T["border-control"])
            painter.setPen(QPen(QColor(borda), 1))
        painter.drawRoundedRect(r, 4.0, 4.0)
        if ligado:
            pm = _pixmap_cor("check", 11, "#FFFFFF")
            painter.drawPixmap(int(round(r.x() + 1.5)), int(round(r.y() + 1.5)), pm)
        painter.restore()


_CHECK_STYLE: _EstiloCheckV4 | None = None


def _estilo_check() -> _EstiloCheckV4:
    global _CHECK_STYLE
    if _CHECK_STYLE is None:
        _CHECK_STYLE = _EstiloCheckV4("Fusion")
    return _CHECK_STYLE


class PilulaFerramenta(QFrame):
    """Pílula azul suave à esquerda da faixa contextual com ícone 14 px + nome da ferramenta."""

    def __init__(self, codigo: str, nome: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PilulaFerramenta")
        self.setFixedHeight(24)
        hl = QHBoxLayout(self)
        hl.setContentsMargins(8, 0, 8, 0)
        hl.setSpacing(5)
        self._ic = QLabel(self)
        self._ic.setFixedSize(14, 14)
        self._lbl = QLabel(self)
        hl.addWidget(self._ic, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(self._lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        self.definir(codigo, nome)

    def definir(self, codigo: str, nome: str) -> None:
        self._ic.setPixmap(_pixmap_cor(codigo, 14, _COR_PILULA))
        self._lbl.setText(nome)


def separador_v4(parent: QWidget | None = None) -> QFrame:
    sep = QFrame(parent)
    sep.setObjectName("SepOpcoesV4")
    sep.setFixedSize(1, 16)
    return sep


def _qss_barra(nome_obj: str) -> str:
    seta = (_PASTA_ICONES / "down.svg").as_posix()
    sel = f"QWidget#{nome_obj}" if nome_obj else "QWidget"
    return (
        f"{sel} {{ background: {T['bg-subtle']}; border-style: solid; border-width: 0px 0px 1px 0px; border-color: {T['border-frame']}; }}\n"
        "QFrame#PilulaFerramenta { background: #E8F5FF; border: 1px solid #9AD3FF; border-radius: 6px; }\n"
        "QFrame#PilulaFerramenta QLabel { color: #0D99FF; font-size: 12px; font-weight: 600; background: transparent; border: none; }\n"
        "QFrame#SepOpcoesV4 { background: #E0E0E0; border: none; }\n"
        "QLabel { color: #555555; font-size: 12px; background: transparent; border: none; }\n"
        "QLabel#DicaOpcoesV4 { color: #888888; font-size: 11.5px; }\n"
        "QComboBox { combobox-popup: 0; background: #FFFFFF; border: 1px solid #DCDCDC; border-radius: 6px;"
        " padding: 0 22px 0 8px; min-height: 22px; max-height: 22px; font-size: 12px; color: #1E1E1E; }\n"
        "QComboBox:hover:!disabled { background: #F5F5F5; }\n"
        "QComboBox:focus { border: 1px solid #0D99FF; }\n"
        "QComboBox:disabled { background: #F5F5F5; color: #8C8C8C; }\n"
        "QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 18px; border: none; background: transparent; }\n"
        f"QComboBox::down-arrow {{ image: url({seta}); width: 10px; height: 10px; }}\n"
        f"QComboBox QAbstractItemView {{ background: {T['bg-canvas']}; color: {T['text-primary']};"
        f" selection-background-color: {T['accent-pressed']}; selection-color: {T['text-on-accent']}; }}\n"
        "QLineEdit, QDoubleSpinBox { background: #FFFFFF; border: 1px solid #DCDCDC; border-radius: 6px;"
        " padding: 0 8px; min-height: 22px; max-height: 22px; font-size: 12px; color: #1E1E1E; }\n"
        "QLineEdit:hover:!disabled, QDoubleSpinBox:hover:!disabled { background: #F5F5F5; }\n"
        "QLineEdit:focus, QDoubleSpinBox:focus { background: #FFFFFF; border: 1px solid #0D99FF; }\n"
        "QLineEdit:disabled, QDoubleSpinBox:disabled { background: #F5F5F5; color: #8C8C8C; }\n"
        "QPushButton { background: #FFFFFF; color: #1E1E1E; border: 1px solid #DCDCDC; border-radius: 6px;"
        " padding: 0 10px; min-height: 22px; max-height: 22px; font-size: 12px; font-weight: 500; }\n"
        "QPushButton:hover:!disabled { background: #F5F5F5; }\n"
        "QPushButton:focus { border: 1px solid #0D99FF; }\n"
        "QPushButton[primario=\"true\"]:enabled { background: #0D99FF; color: #FFFFFF; border: 1px solid #0B87E3; }\n"
        "QPushButton[primario=\"true\"]:enabled:hover { background: #0B87E3; }\n"
        "QPushButton[primario=\"true\"]:disabled { background: #F5F5F5; color: #C2C2C2; border: 1px solid #DCDCDC; }\n"
        "QCheckBox { color: #1E1E1E; font-size: 12px; spacing: 6px; background: transparent; }\n"
        "QCheckBox:disabled { color: #8C8C8C; }\n"
    )


def configurar_toolbar_opcoes(tb: QToolBar) -> None:
    """Padroniza a QToolBar de opções contextuais como faixa única de 34 px."""
    tb.setFixedHeight(ALTURA_FAIXA)
    tb.setMovable(False)
    tb.setFloatable(False)
    tb.setContentsMargins(0, 0, 0, 0)
    if (lay := tb.layout()) is not None:
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
    tb.setStyleSheet(
        f"QToolBar {{ background: {T['bg-subtle']}; border-style: solid; border-width: 0px 0px 1px 0px;"
        f" border-color: {T['border-frame']}; padding: 0px; margin: 0px; spacing: 0px; }}"
    )


def estilo_barra_opcoes(
    barra: QWidget,
    codigo: str,
    nome: str,
    *,
    campos_num=(),
    botoes_primarios=(),
    dica: str | None = None,
) -> PilulaFerramenta:
    """Aplica o layout, pílula à esquerda, fonte mono nos campos numéricos e QSS v4 à barra."""
    barra.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    barra.setFixedHeight(ALTURA_FAIXA)
    lay: QHBoxLayout = barra.layout()
    lay.setContentsMargins(8, 0, 8, 1)
    lay.setSpacing(8)
    pilula = PilulaFerramenta(codigo, nome, barra)
    lay.insertWidget(0, pilula, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.insertWidget(1, separador_v4(barra), 0, Qt.AlignmentFlag.AlignVCenter)
    if dica:
        lay.addWidget(separador_v4(barra), 0, Qt.AlignmentFlag.AlignVCenter)
        lbl_dica = QLabel(dica, barra)
        lbl_dica.setObjectName("DicaOpcoesV4")
        lay.addWidget(lbl_dica, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addStretch(1)
    for i in range(lay.count()):
        if (w := lay.itemAt(i).widget()) is not None:
            lay.setAlignment(w, Qt.AlignmentFlag.AlignVCenter)
    f_mono = QFont(FONTE_MONO)
    f_mono.setPixelSize(12)
    for w in campos_num:
        w.setFont(f_mono)
        if isinstance(w, QLineEdit):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
    for b in botoes_primarios:
        b.setProperty("primario", True)
    for w in barra.findChildren(QWidget):
        if isinstance(w, QComboBox):
            w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            w.setMinimumWidth(48)  # a lista encolhe em tela estreita; sem isto a barra alarga a janela e corta Confirmar/Cancelar
        if isinstance(w, (QComboBox, QLineEdit, QDoubleSpinBox, QPushButton)):
            w.setFixedHeight(24)
        if isinstance(w, (QComboBox, QPushButton, QCheckBox)):
            w.setCursor(Qt.CursorShape.PointingHandCursor)
        if isinstance(w, QCheckBox):
            w.setStyle(_estilo_check())
    for w in barra.findChildren(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly):
        w.setMinimumWidth(1)  # idem para os rótulos: em tela estreita cedem antes dos botões
    barra.setStyleSheet(_qss_barra(barra.objectName()))
    return pilula
