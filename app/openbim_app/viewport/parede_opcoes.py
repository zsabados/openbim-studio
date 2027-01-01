# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra de opcoes da ferramenta Parede (F2-S04-C7c, spec §4.1): nivel, tipo, topo, altura, linha e encadear."""
import math
from collections import namedtuple

from PySide6.QtCore import QT_TR_NOOP, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QWidget

from openbim_app import niveis as N
from openbim_app import opcoes_v4, paredes, unidades

NivelParede = namedtuple("NivelParede", "guid nome cota")
TipoParede = namedtuple("TipoParede", "guid nome espessura")
ALTURA_PADRAO = 2.80
ESPESSURA_FABRICA = 0.15
FABRICA = (QT_TR_NOOP("Parede 15 cm"), QT_TR_NOOP("Alvenaria"))
LINHAS = ("eixo", "esquerda", "direita")
_ROT = {"eixo": QT_TR_NOOP("Eixo"), "esquerda": QT_TR_NOOP("Face esquerda"), "direita": QT_TR_NOOP("Face direita"),
        "nucleo_eixo": QT_TR_NOOP("Eixo do núcleo"), "nucleo_esquerda": QT_TR_NOOP("Núcleo, face esquerda"),
        "nucleo_direita": QT_TR_NOOP("Núcleo, face direita")}
_TODAS = tuple(_ROT)  # as 6 da barra e do painel; LINHAS = as 3 que valem sem camadas


def nivel_padrao(niveis):
    if not niveis:
        return None
    pos = [n for n in niveis if n.cota >= 0]
    return min(pos or niveis, key=lambda n: n.cota).guid


def ler_niveis_validos(sessao):
    with sessao.ler() as f:
        if not f.by_type("IfcBuildingStorey") or not N.niveis_ok(f):
            return []
        import ifcopenshell.util.placement as U
        k = paredes._k(f)
        ns = [NivelParede(n.GlobalId, n.Name, float(U.get_local_placement(n.ObjectPlacement)[2, 3]) / k) for n in f.by_type("IfcBuildingStorey")]
    return sorted(ns, key=lambda n: n.cota)


def tipos_do_arquivo(f):
    saida = []
    for t in f.by_type("IfcWallType"):
        try:
            saida.append(TipoParede(t.GlobalId, t.Name or "", math.fsum(c[1] for c in paredes._camadas(f, t)[1])))
        except paredes.ParedeInvalida:
            pass
    return sorted(saida, key=lambda t: t.nome)


def ler_tipos(sessao):
    with sessao.ler() as f:
        return tipos_do_arquivo(f)


class BarraOpcoesParede(QWidget):
    mudou = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesParede")
        self._niveis, self._tipos, self._simbolo = [], [], "m"
        self._nivel = self._tipo = self._travado = None
        self._linha, self._topo, self._enc, self._juntar = "eixo", False, True, True
        self._ate, self._acima = None, []  # nível do topo escolhido; os que estão acima do da parede
        self._altura = ALTURA_PADRAO
        self._cb_n, self._cb_t, self._cb_l = QComboBox(), QComboBox(), QComboBox()
        self._cb_topo, self._cb_ate = QComboBox(), QComboBox()
        self._ed = QLineEdit()
        self._ed.setFixedWidth(74)
        self._ck = QCheckBox(self.tr("Em cadeia"))
        self._ck_j = QCheckBox(self.tr("Juntar paredes"))
        lay = QHBoxLayout(self)
        for rot, w in ((self.tr("Nível"), self._cb_n), (self.tr("Tipo"), self._cb_t), (self.tr("Altura"), self._cb_topo), ("", self._ed), ("", self._cb_ate),
                       (self.tr("Linha"), self._cb_l), ("", self._ck), ("", self._ck_j)):
            if rot:
                lay.addWidget(QLabel(rot))
            lay.addWidget(w)
        self._pilula = opcoes_v4.estilo_barra_opcoes(self, "wa", self.tr("Parede"), campos_num=(self._ed,))
        self._cb_topo.addItems([self.tr("Altura fixa"), self.tr("Até nível")])
        self._cb_l.addItems([self.tr(_ROT[k]) for k in _TODAS])
        self._ck.setChecked(True)
        self._cb_n.activated.connect(lambda i: self.definir_nivel(self._niveis[i].guid))
        self._cb_t.activated.connect(lambda i: self.definir_tipo(self._tipos[i].guid))
        self._cb_l.activated.connect(lambda i: self.definir_linha(_TODAS[i]))
        self._cb_topo.activated.connect(lambda i: self.definir_topo_preso(i == 1))
        self._cb_ate.activated.connect(lambda i: self.definir_topo_nivel(self._acima[i].guid))
        self._ck.clicked.connect(self.definir_encadear)
        self._ck_j.clicked.connect(self.definir_juntar)
        self._ed.editingFinished.connect(lambda: self.digitar_altura(self._ed.text()))
        self.digitar_altura("2,80")

    def recarregar(self, niveis, tipos, simbolo="m"):
        self._niveis, self._tipos, self._simbolo = list(niveis), list(tipos), simbolo
        if self._travado in {n.guid for n in niveis}:
            self._nivel = self._travado
        elif self._nivel not in {n.guid for n in niveis}:
            self._nivel = nivel_padrao(self._niveis)
        if self._tipo not in {t.guid for t in tipos}:
            self._tipo = tipos[0].guid if tipos else None
        for cb, itens in ((self._cb_n, [n.nome for n in niveis]), (self._cb_t, [t.nome for t in tipos])):
            cb.clear()
            cb.addItems(itens)
        self._sync()

    def _sync(self):
        self._topo = self.topo_preso()  # nivel sem nivel acima solta o topo
        self._cb_n.setCurrentIndex(next((i for i, n in enumerate(self._niveis) if n.guid == (self._travado or self._nivel)), -1))
        self._cb_n.setEnabled(self._travado is None)
        self._cb_t.setCurrentIndex(next((i for i, t in enumerate(self._tipos) if t.guid == self._tipo), -1))
        self._cb_l.setCurrentIndex(_TODAS.index(self._linha))
        self._cb_topo.setCurrentIndex(int(self.topo_preso()))
        self._ck.setChecked(self._enc)
        self._ck_j.setChecked(self._juntar)
        self._cb_topo.setEnabled(self.topo_preso_disponivel())
        self._cb_topo.setToolTip(self.motivo_topo())
        self._ed.setText(unidades.formatar(self._altura, self._simbolo) if self._altura is not None else self._ed.text())
        preso = self.topo_preso()
        self._ed.setEnabled(not preso)
        self._ed.setVisible(not preso)
        self._cb_ate.setVisible(preso)
        self._acima = [n for n in self._niveis if n.cota > self.cota()] if self._nivel else []
        self._cb_ate.clear()
        self._cb_ate.addItems([n.nome for n in self._acima])
        self._cb_ate.setCurrentIndex(next((i for i, n in enumerate(self._acima) if n.guid == self.topo_nivel()), -1))

    def _emitir(self):
        self._sync()
        self.mudou.emit()

    def nivel(self):
        return self._nivel

    def definir_nivel(self, g):
        if self._travado is not None:
            return
        self._nivel = g
        self._emitir()

    def travar_nivel(self, g):
        """Nivel da planta da frente: a barra segue a vista e o combo fica desligado; `None` volta a habilitar (C9)."""
        self._travado = g if g in {n.guid for n in self._niveis} else None
        if self._travado is not None:
            self._nivel = self._travado
        self._sync()

    def tipo(self):
        return self._tipo

    def definir_tipo(self, g):
        self._tipo = g
        self._emitir()

    def linha(self):
        return self._linha

    def definir_linha(self, k):
        self._linha = k
        self._emitir()

    def encadear(self):
        return self._enc

    def definir_encadear(self, b):
        self._enc = bool(b)
        self._emitir()

    def juntar(self):
        return self._juntar

    def definir_juntar(self, b):
        self._juntar = bool(b)
        self._emitir()

    def topo_preso_disponivel(self):
        return any(n.cota > self.cota() for n in self._niveis) if self._nivel else False

    def motivo_topo(self):
        return "" if self.topo_preso_disponivel() else self.tr("Não há nível acima.")

    def topo_preso(self):
        return self._topo and self.topo_preso_disponivel()

    def definir_topo_preso(self, b):
        self._topo = bool(b)
        self._emitir()

    def topo_nivel(self):
        """Guid do nível do topo, ou None (altura fixa). Sem escolha válida: o de cima."""
        acima = [n.guid for n in self._niveis if n.cota > self.cota()] if self.topo_preso() else []
        return self._ate if self._ate in acima else next(iter(acima), None)

    def opcoes_criar(self):
        """kwargs de `paredes.criar` que vêm da barra."""
        n = self.topo_nivel()
        return {"juntar": self.juntar(), **({"topo_nivel": n} if n else {})}

    def definir_topo_nivel(self, g):
        self._ate = g
        self._emitir()

    def altura(self):
        return self._altura

    def texto_altura(self):
        return self._ed.text()

    def altura_valida(self):
        return self._altura is not None

    def digitar_altura(self, texto):
        try:
            v = unidades.ler_comprimento(texto, self._simbolo) * unidades.metros_por(self._simbolo)
            self._altura = v if v > 0 else None
        except ValueError:
            self._altura = None
        if self._altura is None:
            self._ed.setText(texto)
            self._ed.setStyleSheet("color: #D32F2F")
            self.mudou.emit()
        else:
            self._ed.setStyleSheet("")
            self._emitir()

    def cota(self):
        return next((n.cota for n in self._niveis if n.guid == self._nivel), 0.0)

    def fabrica(self):
        return (self.tr(FABRICA[0]), self.tr(FABRICA[1])) if self._tipo is None else None

    def molde(self):
        if self._nivel is None or (self._altura is None and not self.topo_preso()):
            return None
        t = next((t for t in self._tipos if t.guid == self._tipo), None)
        return paredes.Geo(self._nivel, (0.0, 0.0), (0.0, 0.0), 0.0, self._altura if self._altura is not None else ALTURA_PADRAO,
                           t.espessura if t else ESPESSURA_FABRICA, self._linha, t.guid if t else None)
