# SPDX-License-Identifier: AGPL-3.0-or-later
"""Estilo visual v4 unificado (faixa 34 px, pílula da ferramenta e controles) para barras de opções contextuais."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QFont, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QToolBar, QWidget,
)

from openbim_app.icones import PASTA as _PASTA_ICONES
from openbim_app.tema import FONTE_MONO, TOKENS as T

ALTURA_FAIXA = 34
_COR_PILULA = T["accent-solid"]
_CHECK_BRANCO = (_PASTA_ICONES.parent / "check_branco.svg").as_posix()


@lru_cache(maxsize=32)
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
        "QCheckBox::indicator { width: 13px; height: 13px; border: 1px solid #CCCCCC; border-radius: 4px;"
        f" background: {T['bg-canvas']}; }}\n"
        "QCheckBox::indicator:hover:enabled { border-color: #999999; }\n"
        f"QCheckBox::indicator:disabled {{ background: {T['bg-field']}; border-color: {T['border-control']}; }}\n"
        f"QCheckBox::indicator:checked {{ background: {_COR_PILULA}; border-color: {_COR_PILULA};"
        f" image: url({_CHECK_BRANCO}); }}\n"
        f"QCheckBox::indicator:checked:disabled {{ background: {T['text-disabled']};"
        f" border-color: {T['text-disabled']}; image: url({_CHECK_BRANCO}); }}\n"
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
    for w in barra.findChildren(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly):
        w.setMinimumWidth(1)  # idem para os rótulos: em tela estreita cedem antes dos botões
    barra.setStyleSheet(_qss_barra(barra.objectName()))
    return pilula
