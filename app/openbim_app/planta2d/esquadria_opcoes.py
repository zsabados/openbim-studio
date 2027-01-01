# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra de opcoes de Porta (PO) e Janela (JA) na planta 2D (F2-S07-UI, D3/D4)."""
import math

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from openbim_app import esquadrias as ES, opcoes_v4, unidades


def ler_tipos(sessao, categoria):
    with sessao.ler() as f:
        return [t for t in ES.listar_tipos(f, categoria) if t.editavel]


class BarraOpcoesEsquadria(QWidget):
    mudou = Signal()
    inverter_lado = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesEsquadria")
        self._categoria = "porta"
        self._simbolo = "m"
        self._opcoes = []  # [(nome, guid|None, largura, altura, material)]
        self._sel = {"porta": None, "janela": None}
        self._peit = {"porta": ES.PEITORIL_PADRAO["porta"], "janela": ES.PEITORIL_PADRAO["janela"]}

        self._cb_t = QComboBox()
        self._ed_peit = QLineEdit()
        self._ed_peit.setFixedWidth(74)
        self._btn_inverter = QPushButton(self.tr("Inverter lado"))

        lay = QHBoxLayout(self)
        for rot, w in ((self.tr("Tipo"), self._cb_t), (self.tr("Peitoril"), self._ed_peit), ("", self._btn_inverter)):
            if rot:
                lay.addWidget(QLabel(rot))
            lay.addWidget(w)
        self._pilula = opcoes_v4.estilo_barra_opcoes(self, "po", self.tr("Porta"), campos_num=(self._ed_peit,))

        self._cb_t.activated.connect(self._ao_escolher_tipo)
        self._ed_peit.editingFinished.connect(lambda: self.digitar_peitoril(self._ed_peit.text()))
        self._btn_inverter.clicked.connect(self.inverter_lado)
        self.recarregar("porta", [], "m")

    def recarregar(self, categoria, tipos, simbolo="m"):
        self._categoria = "janela" if categoria == "janela" else "porta"
        self._simbolo = simbolo
        fab_lista = ES.FABRICA_PORTAS if self._categoria == "porta" else ES.FABRICA_JANELAS
        opcoes = [(t.nome, t.guid, t.largura, t.altura, t.material) for t in tipos]
        nomes_ifc = {(t.nome or "").strip() for t in tipos}
        for nome, larg, alt, mat in fab_lista:
            if nome not in nomes_ifc:
                opcoes.append((nome, None, larg, alt, mat))
        self._opcoes = opcoes

        sel = self._sel[self._categoria]
        idx = self._achar_indice(sel)
        if idx < 0:
            idx = 0
        self._sel[self._categoria] = self._chave(self._opcoes[idx]) if self._opcoes else None

        self._cb_t.clear()
        self._cb_t.addItems([op[0] for op in self._opcoes])
        self._sync()

    @staticmethod
    def _chave(op):
        return ("guid", op[1]) if op[1] is not None else ("fab", op[0])

    def _achar_indice(self, sel):
        if sel is None:
            return -1
        modo, val = sel
        if modo == "guid":
            for i, op in enumerate(self._opcoes):
                if op[1] == val:
                    return i
        else:
            for i, op in enumerate(self._opcoes):
                if op[0] == val:
                    return i
        return -1

    def _atual(self):
        idx = self._achar_indice(self._sel[self._categoria])
        return self._opcoes[idx] if 0 <= idx < len(self._opcoes) else self._opcoes[0]

    def _sync(self):
        eh_janela = self._categoria == "janela"
        self._pilula.definir("ja" if eh_janela else "po", self.tr("Janela") if eh_janela else self.tr("Porta"))
        self._btn_inverter.setVisible(not eh_janela)
        idx = max(0, self._achar_indice(self._sel[self._categoria]))
        self._cb_t.setCurrentIndex(idx)
        v = self._peit[self._categoria]
        if v is not None:
            self._ed_peit.setStyleSheet("")
            self._ed_peit.setText(unidades.formatar(v, self._simbolo))

    def _ao_escolher_tipo(self, i):
        if 0 <= i < len(self._opcoes):
            self._sel[self._categoria] = self._chave(self._opcoes[i])
            self._sync()
            self.mudou.emit()

    def categoria(self):
        return self._categoria

    def tipo(self):
        return self._atual()[1]

    def definir_tipo(self, valor):
        if valor is None:
            idx = next((i for i, op in enumerate(self._opcoes) if op[1] is None), 0)
        else:
            idx = next((i for i, op in enumerate(self._opcoes) if op[1] == valor or op[0] == valor), -1)
        if 0 <= idx < len(self._opcoes):
            self._sel[self._categoria] = self._chave(self._opcoes[idx])
            self._sync()
            self.mudou.emit()

    def dimensoes(self):
        op = self._atual()
        return (float(op[2]), float(op[3]))

    def fabrica(self):
        op = self._atual()
        return (op[0], op[4] or "") if op[1] is None else None

    def peitoril(self):
        return self._peit[self._categoria]

    def peitoril_valido(self):
        return self._peit[self._categoria] is not None

    def digitar_peitoril(self, texto):
        try:
            v = unidades.ler_comprimento(texto, self._simbolo) * unidades.metros_por(self._simbolo)
            val = float(v) if math.isfinite(v) and 0.0 <= v <= 100.0 else None
        except ValueError:
            val = None
        self._peit[self._categoria] = val
        if val is None:
            self._ed_peit.setText(texto)
            self._ed_peit.setStyleSheet("color: #C92A2A")
            self.mudou.emit()
        else:
            self._sync()
            self.mudou.emit()
