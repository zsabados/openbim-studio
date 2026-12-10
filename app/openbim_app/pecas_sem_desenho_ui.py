# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela não modal com a lista de peças sem desenho 3D ou mostradas como caixa."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QAbstractItemView, QDialog, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout

from openbim_app.nomes_classes import nome_classe_pt


class DialogoPecasSemDesenho(QDialog):
    peca_escolhida = Signal(str, bool)  # guid, como_caixa

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Peças sem desenho"))
        self.resize(720, 320)
        self._pecas = []
        self.tabela = QTableWidget(0, 3, self)
        self.tabela.setHorizontalHeaderLabels([self.tr("Nome"), self.tr("Tipo"), self.tr("Motivo")])
        self.tabela.setAccessibleName(self.tr("Peças sem desenho"))
        self.tabela.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabela.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabela.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tabela.setTabKeyNavigation(False)
        self.tabela.verticalHeader().hide()
        self.tabela.horizontalHeader().setStretchLastSection(True)
        self.tabela.cellClicked.connect(self._escolher)
        self.tabela.cellActivated.connect(self._escolher)  # Enter
        QVBoxLayout(self).addWidget(self.tabela)

    def definir_pecas(self, pecas) -> None:
        self._pecas = list(pecas)
        self.tabela.setRowCount(len(self._pecas))
        for lin, p in enumerate(self._pecas):
            for col, texto in enumerate((p.nome, nome_classe_pt(p.classe), p.motivo)):
                item = QTableWidgetItem(texto)
                item.setToolTip(texto)
                self.tabela.setItem(lin, col, item)
        for col in (0, 1):
            self.tabela.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

    def _escolher(self, linha: int, _coluna: int) -> None:
        p = self._pecas[linha]
        self.peca_escolhida.emit(p.guid, p.como_caixa)
