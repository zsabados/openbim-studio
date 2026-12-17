# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abas de vista da janela (spec §4): aba 3D fixa e abas de planta abertas por Vista > Plantas."""
from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QStackedWidget, QTabBar, QVBoxLayout, QWidget

# Design v4 (página 06): aba plana, traço inferior 2 px #0D99FF na ativa.
_ESTILO_BARRA = """
QTabBar { background: transparent; }
QTabBar::tab {
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 0 10px;
    min-height: 30px;
    border-radius: 0px;
}
QTabBar::tab:selected { border-bottom: 2px solid #0D99FF; }
"""


class AbasVistas(QWidget):
    """Contêiner central: barra de abas acima da pilha (3D fixa na página/aba 0)."""

    aba_fechada = Signal(str)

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
        self.barra.addTab(self.tr("3D"))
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
        layout.addWidget(self.barra, 0)
        layout.addWidget(self.pilha, 1)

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
        nome = vista.get("nome")
        if not isinstance(nome, str) or not nome.strip():
            nome = gid
        self.barra.addTab(self.tr("Planta: %s") % nome)
        self._ativar(indice)
        return indice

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
