# SPDX-License-Identifier: AGPL-3.0-or-later
"""Coluna de ferramentas (esquerda): Selecionar e Medir, formato icone + nome (148 px; v4 formato 3)."""
from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QPainter, QPolygon
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QLabel, QMenu, QToolBar, QToolButton, QWidget

from openbim_app.icones import icone
from openbim_app.tema import TOKENS as T

LARGURA_PADRAO = 148
LARGURAS = (44, 76, 148)  # so icones / 2 colunas so icones / icone e nome (design v4)
LARGURA_ALCA = 5
MOTIVO_SEM_MEDIR = "A medição precisa do desenho acelerado."
DICA_SELECIONAR = "Selecionar · Esc"
DICA_MEDIR = "Medir · ME · Mede distância rápida entre pontos."
DICA_MOVER = "Mover · MM · Move os elementos selecionados."
DICA_COPIAR = "Copiar · CC · Copia os elementos selecionados."
DICA_GIRAR = "Girar · RR · Gira os elementos selecionados."
DICA_ESPELHAR = "Espelhar · MI · Espelha em torno de um eixo."
DICA_ALINHAR = "Alinhar · AL · Alinha uma peça a uma referência."
DICA_APARAR = "Aparar/Estender · TR · Apara ou estende duas peças."
DICA_PAREDE = "Parede · WA · Desenha paredes no 3D."
DICA_PORTA = "Porta · PO · Insere portas em paredes na planta."
DICA_JANELA = "Janela · JA · Insere janelas em paredes na planta."
DICA_PISO = "Piso · PI · Desenha pisos na planta."
DICA_FORRO = "Forro · FO · Desenha forros na planta de forro."
DICA_RODAPE = "Rodapé · RD · Desenha rodapés na planta."
DICA_ESTRUTURA = "Estrutura · PL (Pilar) / VG (Viga)"
DICA_LINHA = "Linha · LI · Desenha linhas de detalhe na planta."
DICA_AREA = "Área · HA · Desenha áreas preenchidas na planta."
MODOS_MEDIR = (("dois_pontos", "Dois pontos"), ("somar", "Somar trechos"))
MODOS_ESTRUTURA = (("pilar", "Pilar · PL", "pl"), ("viga", "Viga · VG", "vg"))

def formato_para_largura(px: float) -> int:
    """Encaixa uma largura arrastada no formato: <60 = 44, 60 a 110 = 76, acima = 148."""
    return 44 if px < 60 else 76 if px <= 110 else 148


_ESTILO = f"""
QToolBar#ColunaFerramentas {{ background: {T['bg-canvas']}; border: 0; border-right: 1px solid {T['border-frame']}; spacing: 2px; padding: 6px 4px; }}
QToolBar#ColunaFerramentas::separator:vertical {{ background: {T['border-divider']}; height: 1px; margin: 3px 2px; }}
QToolBar#ColunaFerramentas QToolButton {{ border: 0; border-radius: 4px; padding: 4px 7px; color: {T['text-primary']}; text-align: left; }}
QToolBar#ColunaFerramentas QToolButton:enabled:hover {{ background: {T['bg-field']}; }}
QToolBar#ColunaFerramentas QToolButton:checked {{ background: {T['accent-solid']}; color: {T['text-on-accent']}; }}
QToolBar#ColunaFerramentas QToolButton:checked:hover {{ background: {T['accent-solid']}; }}
QToolBar#ColunaFerramentas QToolButton:disabled {{ color: {T['text-disabled']}; background: transparent; }}
QToolBar#ColunaFerramentas QToolButton:disabled:hover {{ background: transparent; }}
QToolBar#ColunaFerramentas QToolButton::menu-button {{ border: 0; background: transparent; image: none; width: 10px; height: 10px; subcontrol-origin: padding; subcontrol-position: bottom right; }}
QToolBar#ColunaFerramentas QToolButton::menu-arrow {{ image: none; width: 0; height: 0; }}
QToolBar#ColunaFerramentas QToolButton::menu-indicator {{ image: none; width: 0; height: 0; }}
QLabel#TituloGrupo {{ color: {T['text-muted']}; font-size: 10px; font-weight: 600; padding: 1px 6px 2px; background: transparent; }}
"""


class _Canto(QWidget):
    """Triangulo pequeno colado ao canto inferior direito do botao (indica menu); nao pega o mouse."""

    def __init__(self, botao):
        super().__init__(botao)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        botao.installEventFilter(self)
        botao.toggled.connect(lambda _=False: self.update())
        self.setGeometry(botao.rect())

    def eventFilter(self, o, e):
        if e.type() == QEvent.Resize:
            self.setGeometry(o.rect())
        elif e.type() == QEvent.EnabledChange:
            self.update()
        return False

    def paintEvent(self, e):
        btn = self.parentWidget()
        if btn is not None and not btn.isEnabled():
            cor = T["text-disabled"]
        elif btn is not None and btn.isChecked():
            cor = T["text-on-accent"]
        else:
            cor = T["text-muted"]
        p = QPainter(self)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(cor))
        x, y = self.width() - 2, self.height() - 2  # margem 2 px
        p.drawPolygon(QPolygon([QPoint(x, y - 5), QPoint(x, y), QPoint(x - 5, y)]))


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
        self._titulos, self._divisorias, self._grupos_acoes = [], [], []
        grupos = {"selecionar": self.tr("Seleção"), "medir": self.tr("Modificar"), "parede": self.tr("Modelar"),
                  "linha": self.tr("Desenho 2D")}
        for nome, rotulo, dica, codigo in (("selecionar", "Selecionar", DICA_SELECIONAR, "sel"),
                                            ("medir", "Medir", DICA_MEDIR, "me"),
                                            ("mover", "Mover", DICA_MOVER, "mm"),
                                            ("copiar", "Copiar", DICA_COPIAR, "cc"),
                                            ("girar", "Girar", DICA_GIRAR, "rr"),
                                            ("espelhar", "Espelhar", DICA_ESPELHAR, "mi"),
                                            ("alinhar", "Alinhar", DICA_ALINHAR, "al"),
                                            ("aparar_estender", "Aparar/Estender", DICA_APARAR, "tr"),
                                            ("parede", "Parede", DICA_PAREDE, "wa"),
                                            ("porta", "Porta", DICA_PORTA, "po"),
                                            ("janela", "Janela", DICA_JANELA, "ja"),
                                            ("piso", "Piso", DICA_PISO, "pi"),
                                            ("forro", "Forro", DICA_FORRO, "fo"),
                                            ("rodape", "Rodapé", DICA_RODAPE, "rd"),
                                            ("estrutura", "Estrutura", DICA_ESTRUTURA, "pl"),
                                            ("linha", "Linha", DICA_LINHA, "ld"),
                                            ("area", "Área", DICA_AREA, "ha")):
            if nome in grupos:
                if nome != "selecionar":
                    self._divisorias.append(self.addSeparator())
                titulo = QLabel(grupos[nome])
                titulo.setObjectName("TituloGrupo")
                self._titulos.append(self.addWidget(titulo))
                self._grupos_acoes.append([])
            a = QAction(icone(codigo), self.tr(rotulo), self)
            a.setObjectName("Ferramenta" + rotulo)
            a.setCheckable(True)
            a.setToolTip(self.tr(dica))
            a.setActionGroup(grupo)
            self.addAction(a)
            self._acoes[nome] = a
            self._grupos_acoes[-1].append(a)
        self._acoes["selecionar"].setChecked(True)
        grupo.triggered.connect(self._ao_clicar_acao)
        self._modo = MODOS_MEDIR[0][0]
        self._modo_estrutura = MODOS_ESTRUTURA[0][0]
        self._montar_menu_medir()
        self._montar_menu_estrutura()
        self._medir_disponivel = True
        self._projeto_aberto = True
        self.definir_medir_disponivel(True)
        self._aplicar()

    def _ao_clicar_acao(self, acao):
        nome = self._nome(acao)
        self.ferramenta_escolhida.emit(self._modo_estrutura if nome == "estrutura" else nome)

    def _montar_menu_estrutura(self):
        menu = QMenu(self)
        grupo = QActionGroup(menu)
        self._acoes_estrutura = {}
        for chave, rotulo, cod in MODOS_ESTRUTURA:
            a = menu.addAction(icone(cod), self.tr(rotulo))
            a.setCheckable(True)
            a.setChecked(chave == self._modo_estrutura)
            a.setActionGroup(grupo)
            a.triggered.connect(lambda _=False, k=chave: self.escolher_ferramenta(k))
            self._acoes_estrutura[chave] = a
        self._acoes["estrutura"].setMenu(menu)
        btn = self.widgetForAction(self._acoes["estrutura"])
        btn.setPopupMode(QToolButton.MenuButtonPopup)
        self._canto_estrutura = _Canto(btn)
        btn.setContextMenuPolicy(Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(lambda pos, b=btn, m=menu: m.popup(b.mapToGlobal(pos)))

    def _nome(self, acao):
        return next(n for n, a in self._acoes.items() if a is acao)

    def _escolher_medir(self, modo):
        """Menu do Medir: troca o modo; se ja esta medindo, rearma (planta ou 3D) com o modo novo."""
        self._modo = modo
        if self._acoes["medir"].isChecked():
            self.ferramenta_escolhida.emit("medir")

    def _montar_menu_medir(self):
        menu = QMenu(self)
        grupo = QActionGroup(menu)
        for chave, rotulo in MODOS_MEDIR:
            a = menu.addAction(rotulo)
            a.setCheckable(True)
            a.setChecked(chave == self._modo)
            a.setActionGroup(grupo)
            a.triggered.connect(lambda _=False, k=chave: self._escolher_medir(k))
        self._acoes["medir"].setMenu(menu)
        btn = self.widgetForAction(self._acoes["medir"])
        btn.setPopupMode(QToolButton.MenuButtonPopup)
        self._canto = _Canto(btn)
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
        for a in self._titulos:
            a.setVisible(self._largura == 148)  # titulo de grupo so no formato largo
        for a in self._divisorias:
            a.setVisible(True)
        for a in self._acoes.values():
            b = self.widgetForAction(a)
            b.setFixedWidth(33 if self._largura == 76 else self._largura - 8)
            b.setFixedHeight(28 if self._largura == 148 else 31)
        self.updateGeometry()
        self._arrumar()

    def _arrumar(self):
        """A barra vertical empilha tudo; no formato 76 organiza 2 colunas por grupo com divisórias."""
        self._alca.setGeometry(self.width() - LARGURA_ALCA, 0, LARGURA_ALCA, self.height())
        self._alca.raise_()
        if self._largura == 76 and self._grupos_acoes:
            y = 6
            for idx_g, grupo_acoes in enumerate(self._grupos_acoes):
                if idx_g > 0:
                    sep = self.widgetForAction(self._divisorias[idx_g - 1])
                    if sep is not None:
                        sep.setGeometry(4, y, self.width() - 8, 7)
                    y += 7
                btns = [self.widgetForAction(a) for a in grupo_acoes]
                for idx, btn in enumerate(btns):
                    col, lin = idx % 2, idx // 2
                    btn.move(4 + col * (btn.width() + 2), y + lin * (btn.height() + 2))
                if btns:
                    linhas = (len(btns) + 1) // 2
                    y += linhas * btns[0].height() + max(0, linhas - 1) * 2 + 2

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

    def modo_estrutura(self) -> str:
        return self._modo_estrutura

    def definir_modo_estrutura(self, modo: str) -> None:
        for chave, _rot, cod in MODOS_ESTRUTURA:
            if chave == modo:
                self._modo_estrutura = modo
                self._acoes["estrutura"].setIcon(icone(cod))
                if hasattr(self, "_acoes_estrutura") and modo in self._acoes_estrutura:
                    self._acoes_estrutura[modo].setChecked(True)
                return

    def definir_ferramenta(self, nome: str) -> None:
        """Acompanha o painel (ou o codigo): troca a ferramenta sem emitir o sinal."""
        if nome in ("pilar", "viga"):
            if not self._projeto_aberto:
                return
            self.definir_modo_estrutura(nome)
            self._acoes["estrutura"].setChecked(True)
            return
        if nome in self._acoes and (nome == "selecionar" or (self._projeto_aberto and (nome != "medir" or self._medir_disponivel))):
            self._acoes[nome].setChecked(True)

    def escolher_ferramenta(self, nome: str) -> None:
        """Como um clique do usuario (usado pelos atalhos ME/PL/VG): troca e emite."""
        if nome in ("pilar", "viga"):
            if not self._acoes["estrutura"].isEnabled():
                return
            self.definir_modo_estrutura(nome)
            self._acoes["estrutura"].setChecked(True)
            self.ferramenta_escolhida.emit(nome)
            return
        a = self._acoes.get(nome)
        if a is not None and a.isEnabled() and not a.isChecked():
            a.trigger()

    def definir_projeto_aberto(self, aberto: bool) -> None:
        self._projeto_aberto = bool(aberto)
        for nome, a in self._acoes.items():
            a.setEnabled(True if nome == "selecionar" else (self._projeto_aberto and (self._medir_disponivel if nome == "medir" else True)))
        if not self._projeto_aberto and self.ferramenta() != "selecionar":
            self._acoes["selecionar"].setChecked(True)

    def definir_medir_disponivel(self, disponivel: bool) -> None:
        self._medir_disponivel = disponivel
        a = self._acoes["medir"]
        a.setEnabled(disponivel and self._projeto_aberto)
        a.setToolTip(DICA_MEDIR if disponivel else f"{DICA_MEDIR}\n{MOTIVO_SEM_MEDIR}")
        if not disponivel and a.isChecked():
            self._acoes["selecionar"].trigger()
