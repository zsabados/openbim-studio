# SPDX-License-Identifier: AGPL-3.0-or-later
"""Coluna de ferramentas (esquerda): Selecionar e Medir, formato icone + nome (148 px; v4 formato 3)."""
from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QToolBar, QToolButton

LARGURA_PADRAO = 148
MOTIVO_SEM_MEDIR = "A medição precisa do desenho acelerado."
DICA_SELECIONAR = "Selecionar · Esc"
DICA_MEDIR = "Medir · ME · Mede distância rápida entre pontos."
MODOS_MEDIR = (("dois_pontos", "Dois pontos"), ("somar", "Somar trechos"))

_ESTILO = """
QToolBar#ColunaFerramentas { background: #FFFFFF; border: 0; border-right: 1px solid #E6E6E6; spacing: 2px; padding: 6px 4px; }
QToolBar#ColunaFerramentas QToolButton { border: 0; padding: 6px 8px; min-width: 116px; color: #1E1E1E; text-align: left; }
QToolBar#ColunaFerramentas QToolButton:hover { background: #F5F5F5; }
QToolBar#ColunaFerramentas QToolButton:checked { background: #0D99FF; color: #FFFFFF; }
QToolBar#ColunaFerramentas QToolButton:disabled { color: #C2C2C2; background: transparent; }
"""


def _icone(desenho) -> QIcon:
    """Icone de 16 px desenhado em codigo: escuro em repouso, branco quando ativo, cinza quando desativado."""
    icone = QIcon()
    for cor, modo, estado in (("#1E1E1E", QIcon.Normal, QIcon.Off), ("#FFFFFF", QIcon.Normal, QIcon.On),
                              ("#C2C2C2", QIcon.Disabled, QIcon.Off)):
        pix = QPixmap(16, 16)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(cor), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        desenho(p)
        p.end()
        icone.addPixmap(pix, modo, estado)
    return icone


def _desenho_seta(p):
    p.drawPolyline([QPointF(4, 2), QPointF(4, 13), QPointF(7, 10), QPointF(10, 14.5)])
    p.drawPolyline([QPointF(7, 10), QPointF(11.5, 10)])
    p.drawLine(QPointF(4, 2), QPointF(11.5, 10))


def _desenho_regua(p):
    p.drawRect(1, 5, 14, 6)
    for x in (4, 7, 10, 13):
        p.drawLine(x, 5, x, 8)


class ColunaFerramentas(QToolBar):
    """Dois botoes exclusivos. `ferramenta_escolhida` so sai quando o USUARIO escolhe; `definir_ferramenta` nao reemite."""

    ferramenta_escolhida = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ColunaFerramentas")
        self.setOrientation(Qt.Vertical)
        self.setMovable(False)
        self.setFloatable(False)
        self.setIconSize(QSize(16, 16))
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setFixedWidth(LARGURA_PADRAO)
        self.setStyleSheet(_ESTILO)
        grupo = QActionGroup(self)
        grupo.setExclusive(True)
        self._acoes = {}
        for nome, rotulo, dica, desenho in (("selecionar", "Selecionar", DICA_SELECIONAR, _desenho_seta),
                                            ("medir", "Medir", DICA_MEDIR, _desenho_regua)):
            a = QAction(_icone(desenho), rotulo, self)
            a.setObjectName("Ferramenta" + rotulo)
            a.setCheckable(True)
            a.setToolTip(dica)
            a.setActionGroup(grupo)
            self.addAction(a)
            self._acoes[nome] = a
        self._acoes["selecionar"].setChecked(True)
        grupo.triggered.connect(lambda a: self.ferramenta_escolhida.emit(self._nome(a)))
        self._modo = MODOS_MEDIR[0][0]
        self._montar_menu_medir()
        self._medir_disponivel = True
        self.definir_medir_disponivel(True)

    def _nome(self, acao):
        return next(n for n, a in self._acoes.items() if a is acao)

    def _montar_menu_medir(self):
        menu = QMenu(self)
        grupo = QActionGroup(menu)
        for chave, rotulo in MODOS_MEDIR:
            a = menu.addAction(rotulo)
            a.setCheckable(True)
            a.setChecked(chave == self._modo)
            a.setActionGroup(grupo)
            a.triggered.connect(lambda _=False, k=chave: setattr(self, "_modo", k))
        self._acoes["medir"].setMenu(menu)
        self.widgetForAction(self._acoes["medir"]).setPopupMode(QToolButton.MenuButtonPopup)

    def largura_formato(self) -> int:
        return LARGURA_PADRAO  # N5b: passa a depender do formato escolhido

    def ferramenta(self) -> str:
        return self._nome(next(a for a in self._acoes.values() if a.isChecked()))

    def modo_medir(self) -> str:
        return self._modo

    def definir_ferramenta(self, nome: str) -> None:
        """Acompanha o painel (ou o codigo): troca a ferramenta sem emitir o sinal."""
        if nome in self._acoes and (nome != "medir" or self._medir_disponivel):
            self._acoes[nome].setChecked(True)

    def escolher_ferramenta(self, nome: str) -> None:
        """Como um clique do usuario (usado pelo atalho ME): troca e emite. Medir desativada: nao faz nada."""
        a = self._acoes.get(nome)
        if a is not None and a.isEnabled() and not a.isChecked():
            a.trigger()

    def definir_medir_disponivel(self, disponivel: bool) -> None:
        self._medir_disponivel = disponivel
        a = self._acoes["medir"]
        a.setEnabled(disponivel)
        a.setToolTip(DICA_MEDIR if disponivel else f"{DICA_MEDIR}\n{MOTIVO_SEM_MEDIR}")
        if not disponivel and a.isChecked():
            self._acoes["selecionar"].trigger()
