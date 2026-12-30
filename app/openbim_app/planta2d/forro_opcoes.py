# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra de opcoes da ferramenta Forro (F2-S07b C2): a do piso, com altura no lugar do topo e sem solo."""
import math

from PySide6.QtWidgets import QLabel

from openbim_app import forros
from openbim_app.planta2d.piso_opcoes import BarraOpcoesPiso, TipoPisoItem

ALTURA_PADRAO = 2.6


def ler_tipos(sessao):
    with sessao.ler() as f:
        ts = forros.listar_tipos(f)
    return [TipoPisoItem(t.guid, t.nome, math.fsum(c.espessura for c in t.camadas)) for t in ts if t.editavel]


class BarraOpcoesForro(BarraOpcoesPiso):
    """A escolha do tipo e pelo nome: os de fabrica que faltam no projeto nao tem guid."""

    _nome = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesForro")
        self._pilula.definir("fo", self.tr("Forro"))
        lay = self.layout()
        lay.itemAt(lay.indexOf(self._ed_topo) - 1).widget().setText(self.tr("Altura"))
        self._ck_solo.hide()
        self._cb_t.activated.disconnect()
        self._cb_t.activated.connect(lambda i: self.escolher_tipo(self._tipos[i].nome))
        self._ed_topo.setStyleSheet("")
        self._desl = ALTURA_PADRAO
        self._sync()

    def recarregar(self, niveis, tipos, simbolo="m"):
        usados = {t.nome for t in tipos}
        fabrica = [TipoPisoItem(None, self.tr(n), math.fsum(c[1] for c in cs))
                   for n, cs in forros.TIPOS_FABRICA if self.tr(n) not in usados]
        super().recarregar(niveis, [*tipos, *fabrica], simbolo)
        nomes = self.nomes_tipos()
        self.escolher_tipo(self._nome if self._nome in nomes else nomes[0])

    def _sync(self):
        super()._sync()
        for i, t in enumerate(self._tipos):
            if t.nome == self._nome:
                self._cb_t.setCurrentIndex(i)

    def nomes_tipos(self):
        return [t.nome for t in self._tipos]

    def escolher_tipo(self, nome):
        for t in self._tipos:
            if t.nome == nome:
                self._nome, self._tipo = nome, t.guid
                self._emitir()

    def fabrica(self):
        if self._tipo is not None:
            return None
        return next(((self.tr(n), cs) for n, cs in forros.TIPOS_FABRICA if self.tr(n) == self._nome), None)

    def digitar_topo(self, texto):
        super().digitar_topo(texto)
        if self._desl is not None and self._desl <= 0:
            self._desl = None
            self._ed_topo.setText(texto)
            self._ed_topo.setStyleSheet("color: #C92A2A")
            self.mudou.emit()

    digitar_altura = digitar_topo
    altura = BarraOpcoesPiso.deslocamento
    altura_valida = BarraOpcoesPiso.topo_valido
