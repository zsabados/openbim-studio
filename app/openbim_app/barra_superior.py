# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra superior v4 (03): monograma, desfazer/refazer, nome do projeto e busca, em volta do QMenuBar de sempre."""
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget

from openbim_app.icones import icone
from openbim_app.tema import TOKENS as T

ALTURA = 36


def _botao(codigo: str, tamanho: int, dica: str) -> QToolButton:
    b = QToolButton()
    b.setIcon(icone(codigo, tamanho))
    b.setIconSize(QSize(tamanho, tamanho))
    b.setToolTip(dica)
    b.setAutoRaise(True)
    b.setFixedSize(26, 26)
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


class BarraSuperior:
    def __init__(self, janela):
        self.janela = janela
        mb = janela.menuBar()
        mb.setFixedHeight(ALTURA)
        mb.setStyleSheet(
            f"QMenuBar {{ background: {T['bg-canvas']}; border-bottom: 1px solid {T['border-frame']}; }}"
            f"QMenuBar::item {{ padding: 3px 10px; margin: 5px 2px; border-radius: 6px; background: transparent; }}"
            f"QMenuBar::item:selected {{ background: {T['bg-hover']}; }}"
            f"QMenuBar::item:pressed {{ background: {T['bg-active-subtle']}; }}"
        )
        # monograma: botão no canto esquerdo com o menu grande (mesmas ações do menu Arquivo)
        self.monograma = _botao("brand", 20, janela.tr("Menu do programa"))
        self.monograma.setObjectName("monograma")
        self.monograma.setFixedSize(40, ALTURA - 1)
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
        mb.setCornerWidget(self.monograma, Qt.Corner.TopLeftCorner)
        # canto direito: desfazer, refazer, nome (com ponto azul se há mudança) e busca
        self.desfazer = _botao("undo", 13, janela.tr("Desfazer"))
        self.refazer = _botao("redo", 13, janela.tr("Refazer"))
        self.desfazer.clicked.connect(lambda _c=False: janela.desfazer_global())
        self.refazer.clicked.connect(lambda _c=False: janela.desfazer_global(refazer=True))
        self.ponto = QLabel()
        self.ponto.setFixedSize(6, 6)
        self.ponto.setStyleSheet(f"background: {T['accent-solid']}; border-radius: 3px;")
        self.nome = QLabel()
        self.busca = QToolButton()
        self.busca.setText(janela.tr("Buscar comando") + "   Ctrl+K")
        self.busca.setIcon(icone("search", 12))
        self.busca.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.busca.setStyleSheet(f"QToolButton {{ border: 1px solid {T['border-divider']}; border-radius: 6px; padding: 3px 8px; color: {T['text-muted']}; }}")
        self.busca.clicked.connect(lambda _c=False: self.abrir_busca())
        QShortcut(QKeySequence("Ctrl+K"), janela, activated=self.abrir_busca)
        dir_ = self.canto_direito = QWidget()  # referência: o PySide apaga o widget se ninguém o guarda
        lay = QHBoxLayout(dir_)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(6)
        for w in (self.desfazer, self.refazer, self.ponto, self.nome, self.busca):
            lay.addWidget(w)
        mb.setCornerWidget(dir_, Qt.Corner.TopRightCorner)
        self.atualizar()

    def atualizar(self) -> None:
        j = self.janela
        self.desfazer.setEnabled(j.action_desfazer.isEnabled())
        self.refazer.setEnabled(j.action_refazer.isEnabled())
        self.desfazer.setToolTip(j.action_desfazer.text())
        self.refazer.setToolTip(j.action_refazer.text())
        self.ponto.setVisible(bool(j._caminho_ifc) and j._titulo_modificado)
        self.nome.setText(Path(j._caminho_ifc).stem if j._caminho_ifc else j.tr("nenhum projeto aberto"))

    def abrir_busca(self) -> None:
        self.dialogo = BuscaComando(self.janela)
        self.dialogo.show()
