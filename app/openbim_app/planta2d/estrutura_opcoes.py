# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barras de opcoes de Pilar (PL) e Viga (VG) na planta 2D (F2-S06b-UI1, D3/D4)."""
import math
from collections import namedtuple

from PySide6.QtCore import QT_TR_NOOP, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QWidget

from openbim_app import estrutura as E, niveis as N, opcoes_v4, paredes, unidades

NivelEstrutura = namedtuple("NivelEstrutura", "guid nome cota")
FABRICA_PILAR = (QT_TR_NOOP("Pilar 20x20"), "Concreto")
SECAO_FABRICA_PILAR = ("retangular", 0.20, 0.20, None)
FABRICA_VIGA = (QT_TR_NOOP("Viga 15x40"), "Concreto")
SECAO_FABRICA_VIGA = (0.15, 0.40)
ALTURA_PILAR_PADRAO = 2.80

ANCORAS = ("centro", "se", "sd", "ie", "id")
_ROT_ANCORA = {
    "centro": QT_TR_NOOP("Centro"),
    "se": QT_TR_NOOP("Canto sup-esq"),
    "sd": QT_TR_NOOP("Canto sup-dir"),
    "ie": QT_TR_NOOP("Canto inf-esq"),
    "id": QT_TR_NOOP("Canto inf-dir"),
}
_SINAIS_ANCORA = {"centro": (0.0, 0.0), "se": (0.5, -0.5), "sd": (-0.5, -0.5), "ie": (0.5, 0.5), "id": (-0.5, 0.5)}


def deslocamento_insercao(largura, profundidade, rotacao_graus, ancora) -> tuple[float, float]:
    """Deslocamento (dx, dy) do ponto clicado ate o centro do pilar."""
    sx, sy = _SINAIS_ANCORA.get(ancora, (0.0, 0.0))
    if sx == 0.0 and sy == 0.0:
        return (0.0, 0.0)
    lx, ly = sx * float(largura), sy * float(profundidade)
    a = math.radians(float(rotacao_graus))
    ca, sa = math.cos(a), math.sin(a)
    return (lx * ca - ly * sa, lx * sa + ly * ca)


def ler_niveis_validos(sessao):
    with sessao.ler() as f:
        if not f.by_type("IfcBuildingStorey") or not N.niveis_ok(f):
            return []
        import ifcopenshell.util.placement as U
        k = paredes._k(f)
        ns = [
            NivelEstrutura(n.GlobalId, n.Name or "", float(U.get_local_placement(n.ObjectPlacement)[2, 3]) / k)
            for n in f.by_type("IfcBuildingStorey")
        ]
    return sorted(ns, key=lambda n: n.cota)


def ler_tipos_pilar(sessao):
    with sessao.ler() as f:
        return [t for t in E.listar_tipos_pilar(f) if t.editavel]


def ler_tipos_viga(sessao):
    with sessao.ler() as f:
        return [t for t in E.listar_tipos_viga(f) if t.editavel]


class BarraOpcoesPilar(QWidget):
    mudou = Signal()
    inserir_xy_pedido = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesPilar")
        self._niveis, self._tipos, self._simbolo = [], [], "m"
        self._nivel = self._tipo = self._travado = None
        self._topo_preso = True
        self._altura = ALTURA_PILAR_PADRAO
        self._ancora = "centro"
        self._rotacao = 0.0
        self._estrutural = True

        self._cb_n, self._cb_t = QComboBox(), QComboBox()
        self._cb_topo = QComboBox()
        self._cb_topo.addItems([self.tr("Até o nível de cima"), self.tr("Altura fixa")])
        self._ed_alt = QLineEdit()
        self._ed_alt.setFixedWidth(74)
        self._cb_anc = QComboBox()
        self._cb_anc.addItems([self.tr(_ROT_ANCORA[k]) for k in ANCORAS])
        self._ed_x, self._ed_y = QLineEdit(), QLineEdit()
        for ed in (self._ed_x, self._ed_y):
            ed.setMaximumWidth(60)
            ed.setPlaceholderText("0,00")
        self._ed_rot = QLineEdit("0")
        self._ed_rot.setMaximumWidth(48)
        self._ck_est = QCheckBox(self.tr("Estrutural"))
        self._ck_est.setChecked(True)

        lay = QHBoxLayout(self)
        for rot, w in (
            (self.tr("Nível"), self._cb_n),
            (self.tr("Tipo"), self._cb_t),
            (self.tr("Topo"), self._cb_topo),
            ("", self._ed_alt),
            (self.tr("Inserir"), self._cb_anc),
            ("X", self._ed_x),
            ("Y", self._ed_y),
            (self.tr("Rotação"), self._ed_rot),
            ("", self._ck_est),
        ):
            if rot:
                lay.addWidget(QLabel(rot))
            lay.addWidget(w)
        self._pilula = opcoes_v4.estilo_barra_opcoes(
            self, "pl", self.tr("Pilar"), campos_num=(self._ed_alt, self._ed_x, self._ed_y, self._ed_rot),
        )

        self._cb_n.activated.connect(lambda i: self.definir_nivel(self._niveis[i].guid))
        self._cb_t.activated.connect(lambda i: self.definir_tipo(self._tipos[i].guid if self._tipos else None))
        self._cb_topo.activated.connect(lambda i: self.definir_topo_preso(i == 0))
        self._cb_anc.activated.connect(lambda i: self.definir_ancora(ANCORAS[i]))
        self._ed_alt.editingFinished.connect(lambda: self.digitar_altura(self._ed_alt.text()))
        self._ed_rot.editingFinished.connect(lambda: self.digitar_rotacao(self._ed_rot.text()))
        self._ed_x.returnPressed.connect(self._emitir_xy)
        self._ed_y.returnPressed.connect(self._emitir_xy)
        self._ck_est.clicked.connect(self.definir_estrutural)
        self.digitar_altura("2,80")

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
        self._cb_t.addItems([t.nome for t in self._tipos] if self._tipos else [self.tr(FABRICA_PILAR[0])])
        self._sync()

    def _cota(self):
        return next((n.cota for n in self._niveis if n.guid == self._nivel), 0.0)

    def topo_preso_disponivel(self):
        return any(n.cota > self._cota() + 1e-6 for n in self._niveis) if self._nivel else False

    def topo_preso(self):
        return self._topo_preso and self.topo_preso_disponivel()

    def _sync(self):
        gid_n = self._travado or self._nivel
        self._cb_n.setCurrentIndex(next((i for i, n in enumerate(self._niveis) if n.guid == gid_n), -1))
        self._cb_n.setEnabled(self._travado is None)
        self._cb_t.setCurrentIndex(next((i for i, t in enumerate(self._tipos) if t.guid == self._tipo), 0))
        self._cb_topo.setCurrentIndex(0 if self.topo_preso() else 1)
        self._cb_topo.setEnabled(self.topo_preso_disponivel())
        self._ed_alt.setEnabled(not self.topo_preso())
        if self._altura is not None:
            self._ed_alt.setText(unidades.formatar(self._altura, self._simbolo))
        self._cb_anc.setCurrentIndex(ANCORAS.index(self._ancora))
        self._ed_rot.setText(format(round(self._rotacao, 2), "g"))
        self._ck_est.setChecked(self._estrutural)

    def _emitir(self):
        self._sync()
        self.mudou.emit()

    def _emitir_xy(self):
        try:
            mpu = unidades.metros_por(self._simbolo)
            x = unidades.ler_comprimento(self._ed_x.text(), self._simbolo) * mpu
            y = unidades.ler_comprimento(self._ed_y.text(), self._simbolo) * mpu
        except ValueError:
            return
        self.inserir_xy_pedido.emit(float(x), float(y))

    def travar_nivel(self, g):
        self._travado = g if g in {n.guid for n in self._niveis} else None
        if self._travado is not None:
            self._nivel = self._travado
        self._sync()

    def nivel(self):
        return self._nivel

    def definir_nivel(self, g):
        if self._travado is not None:
            return
        self._nivel = g
        self._emitir()

    def tipo(self):
        return self._tipo

    def definir_tipo(self, g):
        self._tipo = g
        self._emitir()

    def secao(self):
        t = next((x for x in self._tipos if x.guid == self._tipo), None)
        return (t.forma, t.largura, t.profundidade, t.diametro) if t else SECAO_FABRICA_PILAR

    def fabrica(self):
        return (self.tr(FABRICA_PILAR[0]), FABRICA_PILAR[1]) if self._tipo is None else None

    def definir_topo_preso(self, b):
        self._topo_preso = bool(b)
        self._emitir()

    def altura(self):
        return self._altura if self._altura is not None else ALTURA_PILAR_PADRAO

    def digitar_altura(self, texto):
        try:
            v = unidades.ler_comprimento(texto, self._simbolo) * unidades.metros_por(self._simbolo)
            self._altura = float(v) if 0.0 < v <= 100.0 else None
        except ValueError:
            self._altura = None
        self._ed_alt.setStyleSheet("color: #C92A2A" if self._altura is None else "")
        self._emitir()

    def ancora(self):
        return self._ancora

    def definir_ancora(self, a):
        if a in ANCORAS:
            self._ancora = a
            self._emitir()

    def rotacao(self):
        return self._rotacao

    def digitar_rotacao(self, texto):
        try:
            v = float(str(texto).replace(",", ".").strip())
            self._rotacao = v % 360.0 if math.isfinite(v) else self._rotacao
        except ValueError:
            pass
        self._emitir()

    def girar_90(self):
        self._rotacao = (self._rotacao + 90.0) % 360.0
        self._emitir()

    def estrutural(self):
        return self._estrutural

    def definir_estrutural(self, b):
        self._estrutural = bool(b)
        self._emitir()


class BarraOpcoesViga(QWidget):
    mudou = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BarraOpcoesViga")
        self._niveis, self._tipos, self._simbolo = [], [], "m"
        self._nivel = self._tipo = self._travado = None
        self._desl = 0.0
        self._acompanhar = True

        self._cb_n, self._cb_t = QComboBox(), QComboBox()
        self._ed_topo = QLineEdit()
        self._ed_topo.setFixedWidth(74)
        self._ck_ac = QCheckBox(self.tr("Acompanhar o nível"))
        self._ck_ac.setChecked(True)

        lay = QHBoxLayout(self)
        for rot, w in (
            (self.tr("Nível"), self._cb_n),
            (self.tr("Tipo"), self._cb_t),
            (self.tr("Topo"), self._ed_topo),
            ("", self._ck_ac),
        ):
            if rot:
                lay.addWidget(QLabel(rot))
            lay.addWidget(w)
        self._pilula = opcoes_v4.estilo_barra_opcoes(self, "vg", self.tr("Viga"), campos_num=(self._ed_topo,))

        self._cb_n.activated.connect(lambda i: self.definir_nivel(self._niveis[i].guid))
        self._cb_t.activated.connect(lambda i: self.definir_tipo(self._tipos[i].guid if self._tipos else None))
        self._ed_topo.editingFinished.connect(lambda: self.digitar_topo(self._ed_topo.text()))
        self._ck_ac.clicked.connect(self.definir_acompanhar)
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
        self._cb_t.addItems([t.nome for t in self._tipos] if self._tipos else [self.tr(FABRICA_VIGA[0])])
        self._sync()

    def _sync(self):
        gid_n = self._travado or self._nivel
        self._cb_n.setCurrentIndex(next((i for i, n in enumerate(self._niveis) if n.guid == gid_n), -1))
        self._cb_n.setEnabled(self._travado is None)
        self._cb_t.setCurrentIndex(next((i for i, t in enumerate(self._tipos) if t.guid == self._tipo), 0))
        if self._desl is not None:
            self._ed_topo.setText(unidades.formatar(self._desl, self._simbolo))
        self._ck_ac.setChecked(self._acompanhar)

    def _emitir(self):
        self._sync()
        self.mudou.emit()

    def travar_nivel(self, g):
        self._travado = g if g in {n.guid for n in self._niveis} else None
        if self._travado is not None:
            self._nivel = self._travado
        self._sync()

    def nivel(self):
        return self._nivel

    def definir_nivel(self, g):
        if self._travado is not None:
            return
        self._nivel = g
        self._emitir()

    def tipo(self):
        return self._tipo

    def definir_tipo(self, g):
        self._tipo = g
        self._emitir()

    def secao(self):
        t = next((x for x in self._tipos if x.guid == self._tipo), None)
        return (t.largura, t.altura) if t else SECAO_FABRICA_VIGA

    def fabrica(self):
        return (self.tr(FABRICA_VIGA[0]), FABRICA_VIGA[1]) if self._tipo is None else None

    def deslocamento(self):
        return self._desl

    def digitar_topo(self, texto):
        try:
            v = unidades.ler_comprimento(texto, self._simbolo) * unidades.metros_por(self._simbolo)
            self._desl = float(v) if math.isfinite(v) and abs(v) <= 1000.0 else None
        except ValueError:
            self._desl = None
        self._ed_topo.setStyleSheet("color: #C92A2A" if self._desl is None else "")
        self._emitir()

    def acompanhar(self):
        return self._acompanhar

    def definir_acompanhar(self, b):
        self._acompanhar = bool(b)
        self._emitir()
