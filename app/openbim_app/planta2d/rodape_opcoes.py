# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra de opções da ferramenta Rodapé (F2-S07b C3a): tipo e forma."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from openbim_app import opcoes_v4, rodapes

FORMAS = ("comodo", "parede")


def ler_tipos(sessao):
    with sessao.ler() as f:
        return [t for t in rodapes.listar_tipos(f) if t.editavel]


class BarraOpcoesRodape(QWidget):
    """A escolha do tipo é pelo nome: os de fábrica que faltam no projeto não têm guid."""

    mudou = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesRodape")
        self._tipos, self._nome, self._simbolo, self._forma = [], None, "m", "comodo"
        self._cb_t, self._cb_forma = QComboBox(), QComboBox()
        lay = QHBoxLayout(self)
        for rotulo, w in ((self.tr("Tipo"), self._cb_t), (self.tr("Forma"), self._cb_forma)):
            lay.addWidget(QLabel(rotulo))
            lay.addWidget(w)
        self._pilula = opcoes_v4.estilo_barra_opcoes(self, "rd", self.tr("Rodapé"))
        self._cb_forma.addItems([self.tr("Cômodo"), self.tr("Parede")])
        self._cb_t.activated.connect(lambda i: self.escolher_tipo(self._tipos[i][0]))
        self._cb_forma.activated.connect(lambda i: self.definir_forma(FORMAS[i]))

    def recarregar(self, tipos, simbolo="m"):
        self._simbolo = simbolo
        usados = {t.nome for t in tipos}
        self._tipos = [(t.nome, t.guid, None) for t in tipos]  # (nome, guid, fábrica)
        self._tipos += [(self.tr(n), None, (self.tr(n), *resto)) for n, *resto in rodapes.TIPOS_FABRICA if self.tr(n) not in usados]
        self._cb_t.clear()
        self._cb_t.addItems(self.nomes_tipos())
        nomes = self.nomes_tipos()
        self.escolher_tipo(self._nome if self._nome in nomes else nomes[0])

    def nomes_tipos(self):
        return [t[0] for t in self._tipos]

    def escolher_tipo(self, nome):
        if nome in self.nomes_tipos():
            self._nome = nome
            self._cb_t.setCurrentIndex(self.nomes_tipos().index(nome))
            self.mudou.emit()

    def tipo(self):
        return next((g for n, g, _ in self._tipos if n == self._nome), None)

    def fabrica(self):
        return next((f for n, _, f in self._tipos if n == self._nome), None)

    def forma(self):
        return self._forma

    def definir_forma(self, forma):
        if forma in FORMAS:
            self._forma = forma
            self._cb_forma.setCurrentIndex(FORMAS.index(forma))
            self.mudou.emit()
