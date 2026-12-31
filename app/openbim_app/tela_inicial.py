# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tela inicial v4 (sem projeto aberto): ações rápidas, recentes e zona de soltar .ifc."""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import weakref

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from openbim_app.icones import icone
from openbim_app.preferencias import MAX_RECENTES, carregar_preferencias
from openbim_app.tema import FONTE_MONO, TOKENS

_SVG_FUNDO = Path(__file__).parent / "recursos" / "ascii-art-01.svg"
_CSS_LBL = "background: transparent; border: none;"


def _abreviar_caminho(caminho: str) -> str:
    home = str(Path.home())
    return "~" + caminho[len(home):] if home and (caminho == home or caminho.startswith(home + os.sep)) else caminho


def _data_relativa(caminho: str) -> str:
    try:
        dia = datetime.fromtimestamp(os.stat(caminho).st_mtime).date()
    except OSError:
        return ""
    diff = (datetime.now().date() - dia).days
    return "hoje" if diff == 0 else ("ontem" if diff == 1 else dia.strftime("%d/%m"))


class _RotuloCaminho(QLabel):
    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().windowText().color())
        txt = QFontMetrics(self.font()).elidedText(self.text(), Qt.TextElideMode.ElideMiddle, max(10, self.width()))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
        p.end()


def _lbl(texto: str, css: str, pai: QWidget, *, cls=QLabel, elide: bool = False) -> QLabel:
    w = cls(texto, pai)
    w.setStyleSheet(f"{css} {_CSS_LBL}")
    w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    if elide:
        w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return w


class TelaInicialV4(QWidget):
    """Overlay v4 exibido sobre o corpo da janela quando `janela.projeto is None`."""

    def __init__(self, janela) -> None:
        super().__init__(janela)
        self._janela_ref = weakref.ref(janela)
        self.setObjectName("tela_inicial_v4")
        self.setAcceptDrops(True)
        self._arrastando = False
        self._svg_fundo = QSvgRenderer(str(_SVG_FUNDO), self)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(24, 24, 24, 24)
        raiz.addStretch(1)
        linha = QHBoxLayout()
        linha.setSpacing(24)
        linha.addStretch(1)
        linha.addWidget(self._construir_cartao_acoes(), 0, Qt.AlignmentFlag.AlignTop)
        linha.addWidget(self._construir_cartao_recentes(), 0, Qt.AlignmentFlag.AlignTop)
        linha.addStretch(1)
        raiz.addLayout(linha)
        raiz.addStretch(2)
        self.atualizar()

    @property
    def janela(self):
        return self._janela_ref()

    def _novo_cartao(self, largura: int) -> QFrame:
        c = QFrame(self)
        c.setObjectName("cartao_inicio")
        c.setFixedWidth(largura)
        c.setStyleSheet("QFrame#cartao_inicio { background: #FFFFFF; border: 1px solid #E0E0E0; border-radius: 12px; }")
        ef = QGraphicsDropShadowEffect(c)
        ef.setBlurRadius(24); ef.setOffset(0, 4); ef.setColor(QColor(0, 0, 0, 18))
        c.setGraphicsEffect(ef)
        return c

    def _construir_cartao_acoes(self) -> QFrame:
        c = self._novo_cartao(276)
        lay = QVBoxLayout(c)
        lay.setContentsMargins(20, 20, 20, 18); lay.setSpacing(0)

        cab = QHBoxLayout(); cab.setSpacing(10)
        logo = QLabel(c)
        pm = icone("brand", 26, "repouso").pixmap(26, 26)
        if pm.isNull() and not self.janela.windowIcon().isNull():
            pm = self.janela.windowIcon().pixmap(26, 26)
        logo.setPixmap(pm); logo.setStyleSheet(_CSS_LBL)
        cab.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        titulos = QVBoxLayout(); titulos.setSpacing(1)
        titulos.addWidget(_lbl(self.tr("OpenBIM Studio"), f"font-size: 14px; font-weight: 700; color: {TOKENS['text-primary']};", c))
        titulos.addWidget(_lbl(self.tr("Início · Escolha um projeto"), f"font-size: 11.5px; color: {TOKENS['text-muted']};", c))
        cab.addLayout(titulos, 1); lay.addLayout(cab); lay.addSpacing(18)

        self.btn_novo = QPushButton(icone("plus", 14, "ativo"), " " + self.tr("Novo projeto"), c)
        self.btn_novo.setObjectName("btn_novo_projeto"); self.btn_novo.setFixedHeight(36)
        self.btn_novo.setIconSize(QSize(14, 14)); self.btn_novo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_novo.setStyleSheet(
            f"QPushButton {{ background: {TOKENS['accent-solid']}; color: #FFFFFF; border: none; border-radius: 8px; font-size: 12.5px; font-weight: 600; padding: 0 14px; }}"
            f"QPushButton:hover {{ background: {TOKENS['accent-hover']}; }} QPushButton:pressed {{ background: {TOKENS['accent-pressed']}; }}"
        )
        self.btn_novo.clicked.connect(self.janela.action_new.trigger)
        lay.addWidget(self.btn_novo); lay.addSpacing(8)

        self.btn_abrir = QPushButton(icone("open", 15, "repouso"), " " + self.tr("Abrir arquivo .ifc..."), c)
        self.btn_abrir.setObjectName("btn_abrir_projeto"); self.btn_abrir.setFixedHeight(36)
        self.btn_abrir.setIconSize(QSize(15, 15)); self.btn_abrir.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_abrir.setStyleSheet(
            f"QPushButton {{ background: #FFFFFF; color: {TOKENS['text-primary']}; border: 1px solid {TOKENS['border-control']}; border-radius: 8px; font-size: 12.5px; font-weight: 500; padding: 0 14px; }}"
            f"QPushButton:hover {{ background: {TOKENS['bg-field']}; border-color: {TOKENS['border-hover']}; }} QPushButton:pressed {{ background: {TOKENS['accent-tint']}; border-color: {TOKENS['accent-solid']}; }}"
        )
        self.btn_abrir.clicked.connect(self.janela.action_open.trigger)
        lay.addWidget(self.btn_abrir); lay.addSpacing(14)

        div = QFrame(c); div.setFixedHeight(1); div.setStyleSheet("background: #EFEFEF; border: none;")
        lay.addWidget(div); lay.addSpacing(8)

        self.btn_config = QPushButton(c); self.btn_config.setObjectName("btn_configuracoes")
        self.btn_config.setFixedHeight(32); self.btn_config.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_config.setStyleSheet(f"QPushButton {{ background: transparent; border: none; border-radius: 6px; }} QPushButton:hover {{ background: {TOKENS['bg-field']}; }}")
        lc = QHBoxLayout(self.btn_config); lc.setContentsMargins(8, 0, 8, 0); lc.setSpacing(8)
        ic_cfg = QLabel(self.btn_config); ic_cfg.setPixmap(icone("gear", 14, "repouso").pixmap(14, 14))
        ic_cfg.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True); ic_cfg.setStyleSheet(_CSS_LBL)
        kbd_cfg = QLabel("Ctrl+,", self.btn_config); kbd_cfg.setFixedHeight(20); kbd_cfg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kbd_cfg.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        kbd_cfg.setStyleSheet(f"font-family: '{FONTE_MONO}'; font-size: 10.5px; color: #8C8C8C; background: {TOKENS['bg-subtle']}; border: 1px solid {TOKENS['border-frame']}; border-radius: 4px; padding: 0 6px;")
        lc.addWidget(ic_cfg, 0, Qt.AlignmentFlag.AlignVCenter)
        lc.addWidget(_lbl(self.tr("Configurações"), f"font-size: 12.5px; font-weight: 500; color: {TOKENS['text-primary']};", self.btn_config), 0, Qt.AlignmentFlag.AlignVCenter)
        lc.addStretch(1); lc.addWidget(kbd_cfg, 0, Qt.AlignmentFlag.AlignVCenter)
        self.btn_config.clicked.connect(self.janela.action_preferences.trigger)
        lay.addWidget(self.btn_config); lay.addSpacing(10)
        lay.addWidget(_lbl(self.tr("Ctrl+N novo · Ctrl+O abrir"), f"font-size: 11px; color: {TOKENS['text-muted']}; padding-left: 8px;", c))
        return c

    def _construir_cartao_recentes(self) -> QFrame:
        c = self._novo_cartao(512)
        lay = QVBoxLayout(c); lay.setContentsMargins(20, 18, 20, 18); lay.setSpacing(12)
        cab = QHBoxLayout()
        cab.addWidget(_lbl(self.tr("Projetos recentes"), f"font-size: 13.5px; font-weight: 700; color: {TOKENS['text-primary']};", c))
        cab.addStretch(1)
        cab.addWidget(_lbl(self.tr("Clique para abrir"), f"font-size: 11.5px; color: {TOKENS['text-muted']};", c))
        lay.addLayout(cab)

        self._scroll = QScrollArea(c); self._scroll.setFrameShape(QFrame.Shape.NoFrame); self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }\n"
            "QScrollBar:vertical { width: 6px; background: transparent; margin: 2px 0; border: none; }\n"
            "QScrollBar::handle:vertical { background: #D4D4D4; border-radius: 3px; min-height: 28px; }\n"
            "QScrollBar::handle:vertical:hover { background: #A8A8A8; }\n"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; border: none; background: transparent; }\n"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; border: none; }\n"
        )
        self._lista_box = QWidget(); self._lista_box.setStyleSheet("background: transparent;")
        self._lista_lay = QVBoxLayout(self._lista_box); self._lista_lay.setContentsMargins(0, 0, 0, 0); self._lista_lay.setSpacing(8)
        self._scroll.setWidget(self._lista_box); lay.addWidget(self._scroll)

        self.zona_soltar = QFrame(c); self.zona_soltar.setObjectName("zona_soltar_ifc"); self.zona_soltar.setFixedHeight(44)
        lz = QHBoxLayout(self.zona_soltar); lz.setContentsMargins(12, 0, 12, 0); lz.setSpacing(8); lz.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic_up = QLabel(self.zona_soltar); ic_up.setPixmap(icone("imp", 15, "repouso").pixmap(15, 15)); ic_up.setStyleSheet(_CSS_LBL)
        lz.addWidget(ic_up)
        lz.addWidget(_lbl(self.tr("Solte um arquivo .ifc aqui para abrir na hora"), f"font-size: 12px; color: {TOKENS['text-secondary']};", self.zona_soltar))
        self._aplicar_estilo_zona_soltar(False); lay.addWidget(self.zona_soltar)
        return c

    def _aplicar_estilo_zona_soltar(self, ativo: bool) -> None:
        self._arrastando = ativo
        bg = TOKENS["accent-tint"] if ativo else TOKENS["bg-subtle"]
        borda = TOKENS["accent-solid"] if ativo else "#CCCCCC"
        self.zona_soltar.setStyleSheet(f"QFrame#zona_soltar_ifc {{ background: {bg}; border: 1px dashed {borda}; border-radius: 8px; }}")

    def _preencher_cartao_item(self, box: QWidget, caminho: str, existe: bool) -> None:
        hl = QHBoxLayout(box); hl.setContentsMargins(12, 8, 14 if existe else 12, 8); hl.setSpacing(10)
        ic = QLabel(box); ic.setPixmap(icone("sheet" if existe else "info", 16 if existe else 15, "repouso" if existe else "desativado").pixmap(16, 16))
        ic.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True); ic.setStyleSheet(_CSS_LBL)
        hl.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout(); col.setSpacing(2)
        cor_t = TOKENS["text-primary"] if existe else "#777777"
        cor_s = TOKENS["text-muted"] if existe else "#888888"
        col.addWidget(_lbl(Path(caminho).name or caminho, f"font-size: 12.5px; font-weight: 600; color: {cor_t};", box, elide=True))
        col.addWidget(_lbl(_abreviar_caminho(caminho), f"font-family: '{FONTE_MONO}'; font-size: 11px; color: {cor_s};", box, cls=_RotuloCaminho, elide=True))
        hl.addLayout(col, 1)
        if existe:
            dl = _lbl(_data_relativa(caminho), f"font-family: '{FONTE_MONO}'; font-size: 11px; color: #8C8C8C;", box)
            dl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            hl.addWidget(dl, 0, Qt.AlignmentFlag.AlignTop)

    def _item_existente(self, caminho: str) -> QPushButton:
        btn = QPushButton(self._lista_box); btn.setObjectName("item_recente_existente")
        btn.setProperty("caminho", caminho); btn.setCursor(Qt.CursorShape.PointingHandCursor); btn.setFixedHeight(56)
        btn.setStyleSheet("QPushButton#item_recente_existente { background: #FFFFFF; border: 1px solid #EAEAEA; border-radius: 8px; } QPushButton#item_recente_existente:hover { background: #F8FBFF; border-color: #9AD3FF; }")
        self._preencher_cartao_item(btn, caminho, True)
        btn.clicked.connect(lambda _=False, c=caminho: self.janela._abrir_recente(c))
        return btn

    def _item_ausente(self, caminho: str) -> QWidget:
        row = QWidget(self._lista_box); row.setObjectName("item_recente_ausente")
        row.setProperty("caminho", caminho); row.setFixedHeight(56)
        hl = QHBoxLayout(row); hl.setContentsMargins(0, 0, 0, 0); hl.setSpacing(8)
        caixa = QFrame(row); caixa.setMinimumWidth(0)
        caixa.setStyleSheet("QFrame { background: #FFFFFF; border: 1px solid #EAEAEA; border-radius: 8px; }")
        self._preencher_cartao_item(caixa, caminho, False); hl.addWidget(caixa, 1)

        badge = QLabel(self.tr("ausente"), row); badge.setObjectName("badge_ausente")
        badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        badge.setStyleSheet(f"font-family: '{FONTE_MONO}'; font-size: 10.5px; color: #777777; background: {TOKENS['bg-subtle']}; border: 1px dashed #999999; border-radius: 5px; padding: 3px 8px;")
        hl.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

        for obj, texto, cor, borda, fn in (
            ("btn_localizar_recente", self.tr("Localizar"), TOKENS["text-primary"], TOKENS["border-control"], self._localizar_ausente),
            ("btn_tirar_recente", self.tr("Tirar"), TOKENS["text-secondary"], "#E0E0E0", self._tirar_ausente),
        ):
            b = QPushButton(texto, row); b.setObjectName(obj); b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"QPushButton {{ background: #FFFFFF; color: {cor}; border: 1px solid {borda}; border-radius: 5px; font-size: 11.5px; font-weight: 500; padding: 4px 10px; }} QPushButton:hover {{ background: {TOKENS['bg-field']}; }}")
            b.clicked.connect(lambda _=False, c=caminho, acao=fn: acao(c))
            hl.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _localizar_ausente(self, caminho_antigo: str) -> None:
        pasta = Path(caminho_antigo).parent
        escolhido, _ = QFileDialog.getOpenFileName(
            self, self.tr("Localizar projeto"), str(pasta if pasta.exists() else Path.home()),
            self.tr("Projetos IFC (*.ifc *.obim);;Todos (*.*)"),
        )
        if not escolhido:
            return
        self.janela._remover_recente(caminho_antigo)
        self.janela.abrir_projeto_ui(escolhido)
        self.atualizar()

    def _tirar_ausente(self, caminho: str) -> None:
        self.janela._remover_recente(caminho)
        self.atualizar()

    def atualizar(self) -> None:
        while self._lista_lay.count():
            if (w := self._lista_lay.takeAt(0).widget()) is not None:
                w.hide(); w.setParent(None); w.deleteLater()
        recentes = list(carregar_preferencias().recentes)[:MAX_RECENTES]
        if not recentes:
            self._lista_lay.setContentsMargins(0, 0, 0, 0)
            vazio = _lbl(self.tr("Nenhum projeto recente ainda"), f"font-size: 12px; color: {TOKENS['text-muted']};", self._lista_box)
            vazio.setObjectName("lbl_sem_recentes"); vazio.setAlignment(Qt.AlignmentFlag.AlignCenter); vazio.setFixedHeight(104)
            self._lista_lay.addWidget(vazio); self._scroll.setFixedHeight(104); return
        tem_scroll = len(recentes) > 4
        self._lista_lay.setContentsMargins(0, 0, 10 if tem_scroll else 0, 0)
        for caminho in recentes:
            self._lista_lay.addWidget(self._item_existente(caminho) if os.path.exists(caminho) else self._item_ausente(caminho))
        n = min(len(recentes), 4)
        self._scroll.setFixedHeight(n * 56 + max(0, n - 1) * 8)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self); p.fillRect(self.rect(), QColor(TOKENS["bg-canvas"]))
        if self._svg_fundo.isValid():
            vb, w, h = self._svg_fundo.viewBoxF(), float(self.width()), float(self.height())
            if vb.width() > 0 and vb.height() > 0 and w > 0 and h > 0:
                escala = max(w / vb.width(), h / vb.height())
                dw, dh = vb.width() * escala, vb.height() * escala
                p.setOpacity(0.55); self._svg_fundo.render(p, QRectF((w - dw) / 2.0, 0.0, dw, dh))
        p.end()

    def dragEnterEvent(self, event) -> None:
        from openbim_app.main_window import _ifc_paths
        if _ifc_paths(event.mimeData()):
            self._aplicar_estilo_zona_soltar(True); event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self._aplicar_estilo_zona_soltar(False)

    def dropEvent(self, event) -> None:
        self._aplicar_estilo_zona_soltar(False); self.janela.dropEvent(event)
