# SPDX-License-Identifier: AGPL-3.0-or-later
"""Coluna de ferramentas (esquerda): Selecionar e Medir, formato icone + nome (148 px; v4 formato 3)."""
from PySide6.QtCore import QEvent, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QToolBar, QToolButton, QWidget

LARGURA_PADRAO = 148
LARGURAS = (44, 76, 148)  # so icones / 2 colunas so icones / icone e nome (design v4)
LARGURA_ALCA = 5
MOTIVO_SEM_MEDIR = "A medição precisa do desenho acelerado."
DICA_SELECIONAR = "Selecionar · Esc"
DICA_MEDIR = "Medir · ME · Mede distância rápida entre pontos."
DICA_PAREDE = "Parede · WA · Desenha paredes no 3D."
MODOS_MEDIR = (("dois_pontos", "Dois pontos"), ("somar", "Somar trechos"))

def formato_para_largura(px: float) -> int:
    """Encaixa uma largura arrastada no formato: <60 = 44, 60 a 110 = 76, acima = 148."""
    return 44 if px < 60 else 76 if px <= 110 else 148


_ESTILO = """
QToolBar#ColunaFerramentas { background: #FFFFFF; border: 0; border-right: 1px solid #E6E6E6; spacing: 2px; padding: 6px 4px; }
QToolBar#ColunaFerramentas QToolButton { border: 0; padding: 6px 8px; color: #1E1E1E; text-align: left; }
QToolBar#ColunaFerramentas QToolButton:hover { background: #F5F5F5; }
QToolBar#ColunaFerramentas QToolButton:checked { background: #0D99FF; color: #FFFFFF; }
QToolBar#ColunaFerramentas QToolButton:disabled { color: #C2C2C2; background: transparent; }
"""


class _Alca(QWidget):
    """Alca na borda direita: durante o arrasto (botao esquerdo) manda a largura (em px da borda esquerda da coluna) a `definir_largura`."""

    def __init__(self, coluna):
        super().__init__(coluna)
        self.setObjectName("AlcaColuna")
        self.setCursor(Qt.SizeHorCursor)
        self._arrastando = False

    def mousePressEvent(self, e):
        self._arrastando = e.button() == Qt.LeftButton

    def mouseMoveEvent(self, e):
        if not (e.buttons() & Qt.LeftButton):
            self._arrastando = False  # soltou fora da alca ou perdeu o foco: nao deixa o arrasto preso
        elif self._arrastando:
            pai = self.parentWidget()
            pai.definir_largura(round(pai.mapFromGlobal(e.globalPosition()).x()))

    def mouseReleaseEvent(self, e):
        if self._arrastando and e.button() == Qt.LeftButton:
            self._arrastando = False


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


def _desenho_parede(p):
    p.drawRect(2, 6, 12, 4)
    p.drawLine(2, 6, 14, 10)


def _desenho_regua(p):
    p.drawRect(1, 5, 14, 6)
    for x in (4, 7, 10, 13):
        p.drawLine(x, 5, x, 8)


class ColunaFerramentas(QToolBar):
    """Dois botoes exclusivos. `ferramenta_escolhida` so sai quando o USUARIO escolhe; `definir_ferramenta` nao reemite."""

    ferramenta_escolhida = Signal(str)
    largura_mudou = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ColunaFerramentas")
        self.setOrientation(Qt.Vertical)
        self.setMovable(False)
        self.setFloatable(False)
        self.setIconSize(QSize(16, 16))
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._largura = LARGURA_PADRAO
        self.setFixedWidth(LARGURA_PADRAO)
        self.setStyleSheet(_ESTILO)
        self._alca = _Alca(self)
        grupo = QActionGroup(self)
        grupo.setExclusive(True)
        self._acoes = {}
        for nome, rotulo, dica, desenho in (("selecionar", "Selecionar", DICA_SELECIONAR, _desenho_seta),
                                            ("medir", "Medir", DICA_MEDIR, _desenho_regua),
                                            ("parede", "Parede", DICA_PAREDE, _desenho_parede)):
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
        self._aplicar()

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
        btn = self.widgetForAction(self._acoes["medir"])
        btn.setPopupMode(QToolButton.MenuButtonPopup)
        btn.setContextMenuPolicy(Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(
            lambda pos, b=btn, m=menu: m.popup(b.mapToGlobal(pos)) if self._medir_disponivel else None
        )

    def largura_formato(self) -> int:
        return self._largura

    def definir_largura(self, px: float) -> None:
        """Encaixa no formato mais proximo; emite `largura_mudou` so quando o formato muda."""
        novo = formato_para_largura(px)
        if novo == self._largura:
            return
        self._largura = novo
        self._aplicar()
        self.largura_mudou.emit(novo)

    def _aplicar(self):
        self.setFixedWidth(self._largura)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if self._largura == 148 else Qt.ToolButtonIconOnly)
        for a in self._acoes.values():
            self.widgetForAction(a).setFixedWidth(33 if self._largura == 76 else self._largura - 8)  # 76: 2 por linha
        self.updateGeometry()
        self._arrumar()

    def _arrumar(self):
        """A barra vertical empilha tudo; no formato 76 sobe o 2o botao para a linha do 1o (2 colunas)."""
        self._alca.setGeometry(self.width() - LARGURA_ALCA, 0, LARGURA_ALCA, self.height())
        self._alca.raise_()
        if self._largura == 76:
            a, b, c = (self.widgetForAction(x) for x in self._acoes.values())
            a.move(4, a.y())
            b.move(4 + a.width() + 2, a.y())
            c.move(4, a.y() + a.height() + 2)

    def sizeHint(self):  # a janela dimensiona a coluna pela dica; sem isso o 76 abre com 41 px
        return QSize(self._largura, super().sizeHint().height())

    def minimumSizeHint(self):
        return QSize(self._largura, super().minimumSizeHint().height())

    def event(self, e):
        r = super().event(e)  # o layout ja rodou (QLayout.widgetEvent vem antes)
        if e.type() in (QEvent.LayoutRequest, QEvent.Resize, QEvent.Show):
            self._arrumar()
        return r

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
