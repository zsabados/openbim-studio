# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abas de vista da janela (spec §4): aba 3D fixa e abas de planta e de corte abertas pelo menu Vista."""
from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QMenu, QSizePolicy, QStackedWidget, QTabBar, QToolButton, QVBoxLayout, QWidget

from openbim_app.icones import icone

# Design v4 (página 06): aba plana, traço inferior 2 px #0D99FF na ativa.
_ESTILO_BARRA = """
QTabBar { background: transparent; }
QTabBar::tab {
    background: transparent;
    color: #595959;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 0 10px;
    min-height: 30px;
    border-radius: 0px;
}
QTabBar::tab:selected { border-bottom: 2px solid #0D99FF; color: #1E1E1E; font-weight: 500; }
QTabBar::tab:hover:!selected { color: #1E1E1E; }
"""
# Botoes da faixa de abas: compactos (24 px), borda #DCDCDC, raio 6, icone 16 px centralizado.
_ESTILO_BOTAO = (
    "QToolButton { background: #FFFFFF; border: 1px solid #DCDCDC; border-radius: 6px; padding: 0 8px; color: #1E1E1E; }"
    "QToolButton:hover { background: #F5F5F5; }"
    "QToolButton::menu-indicator { image: none; width: 0px; }"
)


def _botao(texto: str, codigo: str | None, parent) -> QToolButton:
    b = QToolButton(parent)
    b.setText(texto)
    b.setFixedHeight(24)
    b.setFocusPolicy(Qt.NoFocus)
    if codigo:
        b.setIcon(icone(codigo, 16, "repouso"))
        b.setIconSize(QSize(16, 16))
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    b.setStyleSheet(_ESTILO_BOTAO)
    return b



class AbasVistas(QWidget):
    """Contêiner central: barra de abas acima da pilha (3D fixa na página/aba 0)."""

    aba_fechada = Signal(str)
    camadas_pedido = Signal()

    def __init__(self, viewport_3d, parent=None):
        super().__init__(parent)
        self.setObjectName("AbasVistas")
        self.viewport_3d = viewport_3d
        self.barra = QTabBar(self)
        self.barra.setTabsClosable(True)
        self.barra.setExpanding(False)
        self.barra.setUsesScrollButtons(False)  # sem botoes de rolagem a barra nao impoe largura minima (oraculo n5b)
        self.barra.setDrawBase(False)
        self.barra.setStyleSheet(_ESTILO_BARRA)
        self.pilha = QStackedWidget(self)
        self.pilha.addWidget(viewport_3d)
        self.barra.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.barra.setFixedHeight(32)  # largura minima 0; excesso vira o botao "N abas"
        self.barra.addTab(icone("cube", 16, "repouso"), self.tr("3D"))
        # A aba 3D é fixa: sem × dos dois lados.
        for lado in (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide):
            self.barra.setTabButton(0, lado, None)
        self.barra.currentChanged.connect(self._ao_mudar_aba)
        self.barra.tabCloseRequested.connect(self.fechar_aba)
        self.pilha.setCurrentIndex(0)
        self.barra.setCurrentIndex(0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # Faixa de abas FORA da pilha: a janela nativa do 3D so cobre a pilha, nunca estes botoes.
        faixa = QHBoxLayout()
        faixa.setContentsMargins(0, 0, 6, 0)
        faixa.setSpacing(4)
        self.botao_abas = _botao("", None, self)
        self.botao_abas.setPopupMode(QToolButton.InstantPopup)
        self.botao_abas.setMenu(QMenu(self.botao_abas))
        self.botao_abas.menu().aboutToShow.connect(self._montar_menu_abas)
        self.botao_abas.hide()
        self.botao_camadas = _botao(self.tr("Camadas"), "layers", self)
        self.botao_camadas.setObjectName("BotaoCamadasAbas")
        self.botao_camadas.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.botao_camadas.setFixedSize(26, 26)
        self.botao_camadas.setToolTip(self.tr("Camadas"))
        self.botao_camadas.setAccessibleName(self.tr("Camadas"))
        self.botao_camadas.setStyleSheet(_ESTILO_BOTAO.replace("padding: 0 8px;", "padding: 0px;"))
        self.botao_camadas.clicked.connect(self.camadas_pedido)
        faixa.addWidget(self.barra, 1)
        faixa.addWidget(self.botao_abas, 0, Qt.AlignVCenter)
        faixa.addWidget(self.botao_camadas, 0, Qt.AlignVCenter)
        layout.addLayout(faixa, 0)
        layout.addWidget(self.pilha, 1)

    def definir_camadas_abertas(self, aberto: bool) -> None:
        """Destaca o botao Camadas em #0D99FF com icone branco enquanto o popover esta aberto."""
        self.botao_camadas.setIcon(icone("layers", 16, "ativo" if aberto else "repouso"))
        if aberto:
            self.botao_camadas.setStyleSheet(
                "QToolButton { background: #0D99FF; border: 1px solid #0975C7; border-radius: 6px; padding: 0px; }"
                "QToolButton:hover { background: #0B87E3; }"
            )
        else:
            self.botao_camadas.setStyleSheet(_ESTILO_BOTAO.replace("padding: 0 8px;", "padding: 0px;"))

    def _botao_fechar(self, indice: int) -> None:
        """X plano de 12 px no lugar do botao padrao do Fusion (caixa cinza)."""
        b = QToolButton(self.barra)
        b.setIcon(icone("x", 12, "repouso"))
        b.setIconSize(QSize(12, 12))
        b.setFixedSize(16, 16)
        b.setFocusPolicy(Qt.NoFocus)
        b.setStyleSheet("QToolButton { border: none; border-radius: 3px; background: transparent; }"
                        "QToolButton:hover { background: #F0F4F8; }")
        b.clicked.connect(lambda: self.fechar_aba(next(i for i in range(self.barra.count())
                                                       if self.barra.tabButton(i, QTabBar.ButtonPosition.RightSide) is b)))
        self.barra.setTabButton(indice, QTabBar.ButtonPosition.RightSide, b)

    def _largura_abas(self) -> int:
        return sum(self.barra.tabSizeHint(i).width() for i in range(self.barra.count()))

    def _atualizar_excesso(self) -> None:
        excesso = self.barra.count() > 1 and self._largura_abas() > self.barra.width()
        self.botao_abas.setText(self.tr("%d abas") % self.barra.count())
        self.botao_abas.setVisible(excesso)

    def _montar_menu_abas(self) -> None:
        menu = self.botao_abas.menu()
        menu.clear()
        for i in range(self.barra.count()):
            ac = menu.addAction(self.barra.tabIcon(i), self.barra.tabText(i))
            ac.setCheckable(True)
            ac.setChecked(i == self.barra.currentIndex())
            ac.triggered.connect(lambda _=False, i=i: self._ativar(i))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._atualizar_excesso()

    def _ao_mudar_aba(self, indice):
        if 0 <= indice < self.pilha.count():
            self.pilha.setCurrentIndex(indice)

    def _ativar(self, indice):
        self.barra.setCurrentIndex(indice)
        self.pilha.setCurrentIndex(indice)

    def indice_3d(self) -> int:
        return 0

    def indice_ativo(self) -> int:
        return self.barra.currentIndex()

    def titulo_aba(self, indice: int) -> str:
        return self.barra.tabText(indice)

    def aba_3d_ativa(self) -> bool:
        return self.barra.currentIndex() == 0 and self.pilha.currentWidget() is self.viewport_3d

    def indice_da_vista(self, gid: str):
        for i in range(1, self.barra.count()):
            pagina = self.pilha.widget(i)
            if getattr(pagina, "_gid_vista", None) == gid:
                return i
        return None

    def abrir_planta(self, vista: dict) -> int:
        gid = vista["gid"]
        existente = self.indice_da_vista(gid)
        if existente is not None:
            self._ativar(existente)
            return existente
        pagina = QWidget()
        pagina._gid_vista = gid
        indice = self.pilha.addWidget(pagina)
        tipo = vista.get("tipo")
        self.barra.addTab(icone("cut" if tipo == "CORTE" else "plan", 16, "repouso"), self._titulo(vista))
        self._ativar(indice)
        self._botao_fechar(indice)
        self._atualizar_excesso()
        return indice

    def _titulo(self, vista: dict) -> str:
        nome = vista.get("nome")
        if not isinstance(nome, str) or not nome.strip():
            nome = vista["gid"]
        return nome if vista.get("tipo") in ("FORRO", "CORTE") else self.tr("Planta: %s") % nome

    def atualizar_titulos(self, vistas) -> None:
        """Renomear, desfazer e refazer: o título das abas abertas segue o nome no IFC."""
        for vista in vistas:
            if (i := self.indice_da_vista(vista["gid"])) is not None:
                self.barra.setTabText(i, self._titulo(vista))
        self._atualizar_excesso()

    def trocar_pagina(self, indice: int, pagina) -> None:
        """Troca a página vazia de uma aba de planta pela vista (mesmo índice e mesmo _gid_vista)."""
        velha = self.pilha.widget(indice)
        pagina._gid_vista = velha._gid_vista
        self.pilha.removeWidget(velha)
        velha.deleteLater()
        self.pilha.insertWidget(indice, pagina)
        self.pilha.setCurrentIndex(self.barra.currentIndex())

    def fechar_aba(self, indice: int) -> bool:
        if indice == 0 or not (0 <= indice < self.barra.count()):
            return False
        ativo_antes = self.barra.currentIndex()
        era_ativa = indice == ativo_antes
        pagina = self.pilha.widget(indice)
        gid = getattr(pagina, "_gid_vista", None)
        with QSignalBlocker(self.barra):
            self.barra.removeTab(indice)
            self.pilha.removeWidget(pagina)
            if pagina is not None:
                pagina.deleteLater()
            if not era_ativa:
                self._ativar(ativo_antes - 1 if indice < ativo_antes else ativo_antes)
            else:
                total = self.barra.count()
                if total <= 1:
                    self._ativar(0)
                elif indice < total:
                    self._ativar(indice)
                else:
                    self._ativar(indice - 1)
        self._atualizar_excesso()
        if gid is not None:
            self.aba_fechada.emit(gid)
        return True

    def fechar_plantas(self) -> None:
        while self.barra.count() > 1:
            self.fechar_aba(1)
        self._ativar(0)

    def proxima_aba(self) -> int:
        total = self.barra.count()
        if total <= 0:
            return 0
        indice = (self.barra.currentIndex() + 1) % total
        self._ativar(indice)
        return indice

    def aba_anterior(self) -> int:
        total = self.barra.count()
        if total <= 0:
            return 0
        indice = (self.barra.currentIndex() - 1) % total
        self._ativar(indice)
        return indice
