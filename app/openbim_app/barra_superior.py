# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra superior v4 (03): monograma, desfazer/refazer, nome do projeto e busca, em volta do QMenuBar de sempre."""
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget

from openbim_app.icones import icone
from openbim_app.tema import TOKENS as T

ALTURA_BARRA = 32


def _botao(codigo: str, tamanho: int, dica: str) -> QToolButton:
    b = QToolButton()
    b.setIcon(icone(codigo, tamanho))
    b.setIconSize(QSize(tamanho, tamanho))
    b.setToolTip(dica)
    b.setAutoRaise(True)
    b.setFixedSize(24, 24)
    return b


class BuscaComando(QDialog):
    """Caixa do Ctrl+K: ainda sem comandos; só fecha com Esc (QDialog trata o Esc)."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("busca_comando")
        self.setModal(True)
        self.setStyleSheet(f"#busca_comando {{ background: {T['bg-canvas']}; border: 1px solid {T['border-control']}; }}")
        lay = QVBoxLayout(self)
        self.campo = QLineEdit()
        self.campo.setPlaceholderText(self.tr("Buscar comando (em breve)"))
        lay.addWidget(self.campo)
        self.setFixedSize(420, 56)


class BarraSuperior(QObject):
    def __init__(self, janela):
        super().__init__(janela)
        self.janela = janela
        mb = janela.menuBar()
        mb.setFixedHeight(ALTURA_BARRA)
        mb.setStyleSheet(
            f"QMenuBar {{ spacing: 0px; background: {T['bg-canvas']}; border-bottom: 1px solid {T['border-frame']}; }}"
            f"QMenuBar::item {{ padding: 2px 5px; margin: 4px 1px; border-radius: 5px; background: transparent; }}"
            f"QMenuBar::item:selected {{ background: {T['bg-hover']}; }}"
            f"QMenuBar::item:pressed {{ background: {T['bg-active-subtle']}; }}"
        )
        # monograma: botão no canto esquerdo com o menu grande (mesmas ações do menu Arquivo)
        self.monograma = _botao("brand", 18, janela.tr("Menu do programa"))
        self.monograma.setObjectName("monograma")
        self.monograma.setFixedSize(34, ALTURA_BARRA - 1)
        self.monograma.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.monograma.setStyleSheet(
            f"QToolButton {{ border: none; border-right: 1px solid {T['border-frame']}; border-radius: 0; }}"
            f"QToolButton:hover {{ background: {T['bg-hover']}; }}"
            f"QToolButton::menu-indicator {{ image: none; }}"
        )
        self.menu_programa = QMenu(self.monograma)
        for a in (janela.action_new, janela.action_open):
            self.menu_programa.addAction(a)
        self.menu_programa.addMenu(janela.menu_recentes)
        self.menu_programa.addSeparator()
        self.menu_programa.addAction(janela.action_preferences)
        self.menu_programa.addSeparator()
        self.menu_programa.addAction(janela.action_quit)
        self.monograma.setMenu(self.menu_programa)
        self.desfazer = _botao("undo", 13, janela.tr("Desfazer"))
        self.refazer = _botao("redo", 13, janela.tr("Refazer"))
        self.desfazer.clicked.connect(lambda _c=False: janela.desfazer_global())
        self.refazer.clicked.connect(lambda _c=False: janela.desfazer_global(refazer=True))
        # container com layout: o QMenuBar reserva o sizeHint do canto, e o do QToolButton ignora o setFixedSize
        self.canto_esquerdo = QWidget()  # referência: o PySide apaga o widget se ninguém o guarda
        QHBoxLayout(self.canto_esquerdo).setContentsMargins(0, 0, 4, 0)  # 4 px de folga até o Arquivo
        self.canto_esquerdo.layout().addWidget(self.monograma)
        mb.setCornerWidget(self.canto_esquerdo, Qt.Corner.TopLeftCorner)
        # desfazer/refazer: filho da barra, logo depois da última ação de menu, com divisor fino
        self.grupo_desfazer = QWidget(mb)
        lg = QHBoxLayout(self.grupo_desfazer)
        lg.setContentsMargins(0, 0, 0, 0)
        lg.setSpacing(2)
        self.divisor = QFrame()
        self.divisor.setFixedSize(1, 16)
        self.divisor.setStyleSheet(f"background: {T['border-divider']};")
        for w in (self.divisor, self.desfazer, self.refazer):
            lg.addWidget(w)
        lg.setSpacing(4)
        # centro: só o nome do projeto, com ponto azul se há mudança; filho da barra, centralizado no resize
        self.ponto = QLabel()
        self.ponto.setFixedSize(6, 6)
        self.ponto.setStyleSheet(f"background: {T['accent-solid']}; border-radius: 3px;")
        self.nome = QLabel()
        self.centro = QWidget(mb)
        lc = QHBoxLayout(self.centro)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.setSpacing(6)
        lc.addWidget(self.ponto)
        lc.addWidget(self.nome)
        mb.installEventFilter(self)
        # canto direito: busca
        self.busca = QToolButton()
        self.busca.setText(janela.tr("Buscar comando") + "  Ctrl+K")
        self.busca.setIcon(icone("search", 12))
        self.busca.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.busca.setStyleSheet(f"QToolButton {{ border: 1px solid {T['border-divider']}; border-radius: 5px; padding: 1px 6px; font-size: 11px; color: {T['text-muted']}; }}")
        self.busca.clicked.connect(lambda _c=False: self.abrir_busca())
        QShortcut(QKeySequence("Ctrl+K"), janela, activated=self.abrir_busca)
        dir_ = self.canto_direito = QWidget()
        ld = QHBoxLayout(dir_)
        ld.setContentsMargins(0, 0, 8, 0)
        ld.addWidget(self.busca)
        mb.setCornerWidget(dir_, Qt.Corner.TopRightCorner)
        self.atualizar()

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._centrar()
        return False

    def _centrar(self) -> None:
        mb = self.janela.menuBar()
        self.centro.adjustSize()
        vis = [a for a in mb.actions() if a.isVisible()]
        self.grupo_desfazer.adjustSize()
        if vis:
            r = mb.actionGeometry(vis[-1])
            self.grupo_desfazer.move(r.right() + 8, (mb.height() - self.grupo_desfazer.height()) // 2)
        self.centro.move((mb.width() - self.centro.width()) // 2, (mb.height() - self.centro.height()) // 2)

    def atualizar(self) -> None:
        j = self.janela
        self.desfazer.setEnabled(j.action_desfazer.isEnabled())
        self.refazer.setEnabled(j.action_refazer.isEnabled())
        self.desfazer.setToolTip(j.action_desfazer.text())
        self.refazer.setToolTip(j.action_refazer.text())
        self.ponto.setVisible(bool(j._caminho_ifc) and j._titulo_modificado)
        self.nome.setText(Path(j._caminho_ifc).stem if j._caminho_ifc else j.tr("nenhum projeto aberto"))
        self._centrar()

    def abrir_busca(self) -> None:
        self.dialogo = BuscaComando(self.janela)
        self.dialogo.show()
