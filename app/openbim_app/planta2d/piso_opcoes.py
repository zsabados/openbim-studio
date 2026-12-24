# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra de opcoes da ferramenta Piso (F2-S05-C9, D1/D3/D5): nivel, tipo, topo, forma, borda, vincular e solo."""
import math
from collections import namedtuple

from PySide6.QtCore import QT_TR_NOOP, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from openbim_app import niveis as N
from openbim_app import paredes, pisos, unidades

NivelPiso = namedtuple("NivelPiso", "guid nome cota")
TipoPisoItem = namedtuple("TipoPisoItem", "guid nome espessura")
FABRICA_PADRAO = (
    QT_TR_NOOP("Piso cerâmico 14 cm"),
    (("Concreto", 0.10, "estrutura"), ("Argamassa", 0.03, "acabamento"), ("Cerâmica", 0.01, "acabamento")),
)
FORMAS = ("comodo", "contorno")
BORDAS = ("face_interna", "eixo")
_ROT_FORMA = {"comodo": QT_TR_NOOP("Cômodo"), "contorno": QT_TR_NOOP("Contorno")}
_ROT_BORDA = {"face_interna": QT_TR_NOOP("Face interna"), "eixo": QT_TR_NOOP("Eixo")}


def ler_niveis_validos(sessao):
    with sessao.ler() as f:
        if not f.by_type("IfcBuildingStorey") or not N.niveis_ok(f):
            return []
        import ifcopenshell.util.placement as U
        k = paredes._k(f)
        ns = [
            NivelPiso(n.GlobalId, n.Name or "", float(U.get_local_placement(n.ObjectPlacement)[2, 3]) / k)
            for n in f.by_type("IfcBuildingStorey")
        ]
    return sorted(ns, key=lambda n: n.cota)


def ler_tipos(sessao):
    saida = []
    with sessao.ler() as f:
        k = paredes._k(f)
        for t in f.by_type("IfcSlabType"):
            try:
                cs = pisos._camadas_tp(f, t, k)
                saida.append(TipoPisoItem(t.GlobalId, t.Name or "", math.fsum(c.espessura for c in cs)))
            except pisos.PisoInvalido:
                pass
    return sorted(saida, key=lambda t: t.nome)


class BarraOpcoesPiso(QWidget):
    mudou = Signal()
    confirmar = Signal()
    cancelar = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesPiso")
        self._niveis, self._tipos, self._simbolo = [], [], "m"
        self._nivel = self._tipo = self._travado = None
        self._desl = 0.0
        self._forma, self._borda = "comodo", "face_interna"
        self._vincular, self._solo = True, False
        self._pode_confirmar = self._furo = False
        self._cb_n, self._cb_t = QComboBox(), QComboBox()
        self._ed_topo = QLineEdit()
        self._cb_forma, self._cb_borda = QComboBox(), QComboBox()
        self._ck_vinc = QCheckBox(self.tr("Vincular às paredes"))
        self._ck_solo = QCheckBox(self.tr("Sobre o solo"))
        self._btn_confirmar = QPushButton(self.tr("✓ Confirmar"))
        self._btn_cancelar = QPushButton(self.tr("✕ Cancelar"))
        self._btn_confirmar.setStyleSheet(
            "QPushButton { padding: 2px 10px; border-radius: 4px; }"
            "QPushButton:enabled { background: #0D99FF; color: #FFFFFF; border: 1px solid #0B87E3; }"
            "QPushButton:enabled:hover { background: #0B87E3; }"
            "QPushButton:disabled { background: #F5F5F5; color: #C2C2C2; border: 1px solid #DCDCDC; }"
        )
        self._btn_cancelar.setStyleSheet(
            "QPushButton { background: #FFFFFF; color: #1E1E1E; border: 1px solid #DCDCDC; border-radius: 4px; padding: 2px 10px; }"
            "QPushButton:hover { background: #FFF5F5; color: #C92A2A; border-color: #C92A2A; }"
        )
        lay = QHBoxLayout(self)
        for rot, w in (
            (self.tr("Nível"), self._cb_n),
            (self.tr("Tipo"), self._cb_t),
            (self.tr("Topo"), self._ed_topo),
            (self.tr("Forma"), self._cb_forma),
            (self.tr("Borda"), self._cb_borda),
            ("", self._ck_vinc),
            ("", self._ck_solo),
            ("", self._btn_confirmar),
            ("", self._btn_cancelar),
        ):
            if rot:
                lay.addWidget(QLabel(rot))
            lay.addWidget(w)
        self._cb_forma.addItems([self.tr(_ROT_FORMA[k]) for k in FORMAS])
        self._cb_borda.addItems([self.tr(_ROT_BORDA[k]) for k in BORDAS])
        self._ck_vinc.setChecked(True)
        self._cb_n.activated.connect(lambda i: self.definir_nivel(self._niveis[i].guid))
        self._cb_t.activated.connect(lambda i: self.definir_tipo(self._tipos[i].guid if self._tipos else None))
        self._cb_forma.activated.connect(lambda i: self.definir_forma(FORMAS[i]))
        self._cb_borda.activated.connect(lambda i: self.definir_borda(BORDAS[i]))
        self._ck_vinc.clicked.connect(self.definir_vincular)
        self._ck_solo.clicked.connect(self.definir_solo)
        self._ed_topo.editingFinished.connect(lambda: self.digitar_topo(self._ed_topo.text()))
        self._btn_confirmar.clicked.connect(self.confirmar)
        self._btn_cancelar.clicked.connect(self.cancelar)
        self.digitar_topo("0,00")

    def recarregar(self, niveis, tipos, simbolo="m"):
        self._niveis, self._tipos, self._simbolo = list(niveis), list(tipos), simbolo
        n_guids = {n.guid for n in self._niveis}
        if self._travado in n_guids:
            self._nivel = self._travado
        elif self._nivel not in n_guids:
            self._nivel = self._niveis[0].guid if self._niveis else None
        t_guids = {t.guid for t in self._tipos}
        if self._tipo not in t_guids:
            self._tipo = self._tipos[0].guid if self._tipos else None
        self._cb_n.clear()
        self._cb_n.addItems([n.nome for n in self._niveis])
        self._cb_t.clear()
        if self._tipos:
            self._cb_t.addItems([t.nome for t in self._tipos])
        else:
            self._cb_t.addItems([self.tr(FABRICA_PADRAO[0])])
        self._sync()

    def _sync(self):
        gid_n = self._travado or self._nivel
        self._cb_n.setCurrentIndex(next((i for i, n in enumerate(self._niveis) if n.guid == gid_n), -1))
        self._cb_n.setEnabled(self._travado is None)
        if self._tipos:
            self._cb_t.setCurrentIndex(next((i for i, t in enumerate(self._tipos) if t.guid == self._tipo), 0))
        else:
            self._cb_t.setCurrentIndex(0)
        self._cb_forma.setCurrentIndex(FORMAS.index(self._forma))
        self._cb_borda.setCurrentIndex(BORDAS.index(self._borda))
        eh_comodo = self._forma == "comodo"
        eh_contorno = self._forma == "contorno"
        self._cb_borda.setEnabled(eh_comodo)
        self._ck_vinc.setEnabled(eh_comodo)
        self._ck_vinc.setVisible(eh_comodo)
        self._sync_confirmar()
        self._ck_vinc.setChecked(self._vincular)
        self._ck_solo.setChecked(self._solo)
        if self._desl is not None:
            self._ed_topo.setText(unidades.numero(self._desl / unidades.metros_por(self._simbolo), self._simbolo))

    def definir_pode_confirmar(self, ok: bool) -> None:
        self._pode_confirmar = bool(ok)
        self._sync_confirmar()

    def definir_furo(self, ligado: bool) -> None:
        """Furo em desenho: Confirmar/Cancelar aparecem em qualquer forma, sem trocá-la."""
        self._furo = bool(ligado)
        self._sync_confirmar()

    def _sync_confirmar(self):
        desenha = self._forma == "contorno" or self._furo
        self._btn_confirmar.setVisible(desenha)
        self._btn_cancelar.setVisible(desenha)
        self._btn_confirmar.setEnabled(desenha and self._pode_confirmar)

    def _emitir(self):
        self._sync()
        self.mudou.emit()

    def eh_nivel_mais_baixo(self, guid):
        if not self._niveis or guid is None:
            return False
        cota_min = min(n.cota for n in self._niveis)
        n = next((x for x in self._niveis if x.guid == guid), None)
        return bool(n is not None and abs(n.cota - cota_min) <= 1e-6)

    def travar_nivel(self, g):
        novo = g if g in {n.guid for n in self._niveis} else None
        anterior = self._travado
        self._travado = novo
        if novo is not None:
            self._nivel = novo
            if novo != anterior:
                self.definir_solo_automatico(self.eh_nivel_mais_baixo(novo))
        self._sync()

    def definir_solo_automatico(self, eh_mais_baixo):
        self._solo = bool(eh_mais_baixo)
        self._sync()

    def nivel(self):
        return self._nivel

    def definir_nivel(self, g):
        if self._travado is not None:
            return
        self._nivel = g
        self._solo = self.eh_nivel_mais_baixo(g)
        self._emitir()

    def tipo(self):
        return self._tipo

    def definir_tipo(self, g):
        self._tipo = g
        self._emitir()

    def fabrica(self):
        return (self.tr(FABRICA_PADRAO[0]), FABRICA_PADRAO[1]) if self._tipo is None else None

    def deslocamento(self):
        return self._desl

    def topo_valido(self):
        return self._desl is not None

    def digitar_topo(self, texto):
        try:
            v = unidades.ler_comprimento(texto, self._simbolo) * unidades.metros_por(self._simbolo)
            self._desl = float(v) if math.isfinite(v) and abs(v) <= 1000.0 else None
        except ValueError:
            self._desl = None
        if self._desl is None:
            self._ed_topo.setText(texto)
            self._ed_topo.setStyleSheet("color: #C92A2A")
            self.mudou.emit()
        else:
            self._ed_topo.setStyleSheet("")
            self._emitir()

    def forma(self):
        return self._forma

    def definir_forma(self, f):
        if f in FORMAS:
            self._forma = f
            self._emitir()

    def borda(self):
        return self._borda

    def definir_borda(self, b):
        if b in BORDAS:
            self._borda = b
            self._emitir()

    def vincular(self):
        return self._vincular

    def definir_vincular(self, v):
        self._vincular = bool(v)
        self._emitir()

    def solo(self):
        return self._solo

    def definir_solo(self, v):
        self._solo = bool(v)
        self._emitir()
