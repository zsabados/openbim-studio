# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel de pilar e viga em Ajustes (F2-S06b-UI2, v4, D3/D4)."""
import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QToolButton,
    QWidget,
)

from openbim_app import estrutura as ES, unidades
from openbim_app.dialogo_tipo_estrutura import DialogoTipoEstrutura
from openbim_app.estado_projeto import EstadoProjetoInvalido, codificar_guid_id
from openbim_app.icones import PASTA as _ICONES, icone
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

_COL_ROTULO = 88


class PainelEstrutura(QWidget):
    alterado = Signal(object)

    sem_altura = False

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ctx, self._classe, self._edit = None, None, False
        self.cmb_tipo = QComboBox(self)
        self.btn_editar_tipo = QPushButton(self.tr("Editar tipo…"), self)
        self.btn_novo_tipo = QPushButton(self.tr("Novo tipo…"), self)
        self.ck_topo_preso = QCheckBox(self.tr("Prender topo ao nível de cima"), self)
        self.lbl_altura = QLabel(self.tr("Altura"), self)
        self.edt_altura = QLineEdit(self)
        self.lbl_base = QLabel(self.tr("Base"), self)
        self.edt_base = QLineEdit(self)
        self.lbl_rotacao = QLabel(self.tr("Rotação (°)"), self)
        self.edt_rotacao = QLineEdit(self)
        self.ck_estrutural = QCheckBox(self.tr("Estrutural"), self)
        self.lbl_topo = QLabel(self.tr("Topo"), self)
        self.edt_topo = QLineEdit(self)
        self.ck_acompanhar = QCheckBox(self.tr("Acompanhar o nível"), self)
        self.lbl_motivo = QLabel(self)
        self.lbl_motivo.setWordWrap(True)
        self.lbl_aviso = QLabel(self)
        self.lbl_aviso.setWordWrap(True)
        self.lbl_aviso.setStyleSheet("color:#C92A2A")

        seta = (_ICONES / "down.svg").as_posix()
        self.setStyleSheet(
            f"QComboBox {{ background: {TOKENS['bg-subtle']}; border: 1px solid {TOKENS['border-control']}; border-radius: 5px; padding: 2px 6px; min-height: 20px; }}\n"
            f"QFrame#CaixaTipo {{ background: {TOKENS['bg-subtle']}; border: 1px solid {TOKENS['border-control']}; border-radius: 5px; }}\n"
            f"QComboBox#ComboTipo {{ background: transparent; border: none; }}\n"
            f"QComboBox::drop-down {{ border: none; width: 18px; }}\n"
            f"QComboBox::down-arrow {{ image: url({seta}); width: 10px; height: 10px; }}\n"
            f"QPushButton#LinkTipo, QToolButton#LinkTipo {{ background: transparent; border: none; color: {TOKENS['accent-pressed']}; padding: 0 2px; }}\n"
            f"QToolButton#LinkTipo::menu-indicator {{ image: none; width: 0; }}\n"
            f"QPushButton#LinkTipo:hover {{ text-decoration: underline; }}\n"
            f"QLabel {{ color: {TOKENS['text-secondary']}; }}\n"
            f"QLineEdit {{ background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 2px 6px; }}\n"
            f"QLineEdit:hover {{ background: {TOKENS['bg-field']}; border: 1px solid {TOKENS['border-control']}; }}\n"
            f"QLineEdit:focus {{ background: {TOKENS['bg-canvas']}; border: 1px solid {TOKENS['accent-solid']}; }}\n"
        )
        for b in (self.btn_editar_tipo, self.btn_novo_tipo):
            b.setObjectName("LinkTipo")
            b.setFlat(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_novo_tipo.hide()
        self.btn_mais_tipo = QToolButton(self)
        self.btn_mais_tipo.setObjectName("LinkTipo")
        self.btn_mais_tipo.setIcon(icone("down", 10, "repouso"))
        self.btn_mais_tipo.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_tipo = QMenu(self.btn_mais_tipo)
        self.menu_tipo.addAction(self.tr("Novo tipo…"), self.btn_novo_tipo.click)
        self.btn_mais_tipo.setMenu(self.menu_tipo)

        self.cont_tipo = QFrame(self)
        self.cont_tipo.setObjectName("CaixaTipo")
        self.cmb_tipo.setObjectName("ComboTipo")
        h = QHBoxLayout(self.cont_tipo)
        h.setContentsMargins(4, 0, 6, 0)
        h.setSpacing(0)
        h.addWidget(self.cmb_tipo, 1)
        h.addWidget(self.btn_editar_tipo)
        h.addWidget(self.btn_mais_tipo)

        g = QGridLayout(self)
        g.setColumnMinimumWidth(0, _COL_ROTULO)
        g.setContentsMargins(0, 4, 0, 4)
        g.setSpacing(4)
        for w, r, c, n in (
            (self.cont_tipo, 0, 0, 3),
            (self.ck_topo_preso, 1, 0, 3),
            (self.lbl_altura, 2, 0, 1), (self.edt_altura, 2, 1, 2),
            (self.lbl_base, 3, 0, 1), (self.edt_base, 3, 1, 2),
            (self.lbl_rotacao, 4, 0, 1), (self.edt_rotacao, 4, 1, 2),
            (self.ck_estrutural, 5, 0, 3),
            (self.lbl_topo, 6, 0, 1), (self.edt_topo, 6, 1, 2),
            (self.ck_acompanhar, 7, 0, 3),
            (self.lbl_motivo, 8, 0, 3),
            (self.lbl_aviso, 9, 0, 3),
        ):
            g.addWidget(w, r, c, 1, n)
        g.setColumnStretch(1, 1)

        self.cmb_tipo.activated.connect(lambda i: self._aplicar(tipo=self.cmb_tipo.itemData(i)))
        self.ck_topo_preso.clicked.connect(lambda v: self._aplicar(topo_preso=bool(v)))
        self.edt_altura.returnPressed.connect(self._altura_enter)
        self.edt_base.returnPressed.connect(self._base_enter)
        self.edt_rotacao.returnPressed.connect(self._rot_enter)
        self.ck_estrutural.clicked.connect(lambda v: self._aplicar(estrutural=bool(v)))
        self.edt_topo.returnPressed.connect(self._topo_enter)
        self.ck_acompanhar.clicked.connect(lambda v: self._aplicar(acompanhar=bool(v)))
        self.btn_editar_tipo.clicked.connect(lambda: self._abrir_tipo(self.cmb_tipo.currentData()))
        self.btn_novo_tipo.clicked.connect(lambda: self._abrir_tipo(None))
        self.hide()

    def _pilar_widgets(self):
        return (self.ck_topo_preso, self.lbl_altura, self.edt_altura, self.lbl_base, self.edt_base,
                self.lbl_rotacao, self.edt_rotacao, self.ck_estrutural)

    def _viga_widgets(self):
        return (self.lbl_topo, self.edt_topo, self.ck_acompanhar)

    def _nada(self):
        self._ctx, self._classe, self._edit = None, None, False
        self.hide()
        return False

    def limpar(self):
        self._nada()

    def mostrar(self, guid, sessao, historico, unidade=None):
        try:
            return self._mostrar(guid, sessao, historico, unidade)
        except (ES.EstruturaInvalida, ModeloOcupado):
            return self._nada()

    def _mostrar(self, guid, sessao, historico, unidade):
        self._ctx, self._edit = (guid, sessao, historico, unidade), False
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        with sessao.ler(espera=0.5) as f:
            try:
                el = f.by_guid(guid)
                cls = el.is_a()
            except (RuntimeError, TypeError, ValueError):
                return self._nada()
            if cls in ("IfcColumn", "IfcColumnStandardCase"):
                self._classe = "pilar"
                tipos = [t for t in ES.listar_tipos_pilar(f) if t.editavel]
                rec = ES.reconhecer_editavel_pilar(f, guid)
            elif cls in ("IfcBeam", "IfcBeamStandardCase"):
                self._classe = "viga"
                tipos = [t for t in ES.listar_tipos_viga(f) if t.editavel]
                rec = ES.reconhecer_editavel_viga(f, guid)
            else:
                return self._nada()
            eh_pilar = self._classe == "pilar"
            for w in self._pilar_widgets():
                w.setVisible(eh_pilar)
            for w in self._viga_widgets():
                w.setVisible(not eh_pilar)
            if self.sem_altura:  # no painel Propriedades a altura vem de PainelCampos
                self.lbl_altura.hide()
                self.edt_altura.hide()
            self.lbl_aviso.setText("")
            self.cmb_tipo.clear()
            for t in tipos:
                self.cmb_tipo.addItem(t.nome, t.guid)
            if rec.estado != "editavel":
                for w in (self.cmb_tipo, self.btn_editar_tipo, self.btn_mais_tipo, *self._pilar_widgets(), *self._viga_widgets()):
                    w.setEnabled(False)
                self.lbl_motivo.setText(self.tr("Peça travada ({m}): só mover e apagar.").format(m=rec.motivo or "importada"))
                self.show()
                return True
            geo = ES.ler_pilar(f, guid) if eh_pilar else ES.ler_viga(f, guid)
        self._edit = True
        self.lbl_motivo.setText("")
        for w in (self.cmb_tipo, self.btn_editar_tipo, self.btn_mais_tipo, *self._pilar_widgets(), *self._viga_widgets()):
            w.setEnabled(True)
        self.cmb_tipo.setCurrentIndex(next((i for i, t in enumerate(tipos) if t.guid == geo.tipo), -1))
        try:
            reg = historico._lat.obter("estrutura", codificar_guid_id(guid))
        except EstadoProjetoInvalido:
            reg = None
        if eh_pilar:
            preso = bool(reg and reg.get("classe") == "pilar")
            self.ck_topo_preso.setChecked(preso)
            self.edt_altura.setText(unidades.numero(geo.altura / mpu, simbolo, casas))
            self.edt_altura.setEnabled(not preso)
            self.edt_base.setText(unidades.numero(geo.base / mpu, simbolo, casas))
            self.edt_rotacao.setText(format(round(math.degrees(geo.rotacao) % 360.0, 2), "g"))
            self.edt_rotacao.setEnabled(geo.forma != "circular")
            self.ck_estrutural.setChecked(bool(geo.estrutural))
        else:
            ac = bool(reg and reg.get("classe") == "viga")
            self.edt_topo.setText(unidades.numero(geo.deslocamento / mpu, simbolo, casas))
            self.ck_acompanhar.setChecked(ac)
        self.show()
        return True

    def _ler_comp(self, ed):
        simbolo, mpu, _ = self._ctx[3] or ("m", 1.0, 2)
        return float(unidades.ler_comprimento(ed.text(), simbolo) * mpu)

    def _altura_enter(self):
        try:
            self._aplicar(altura=self._ler_comp(self.edt_altura))
        except ValueError:
            self.lbl_aviso.setText(self.tr("Altura inválida."))

    def _base_enter(self):
        try:
            self._aplicar(base=self._ler_comp(self.edt_base))
        except ValueError:
            self.lbl_aviso.setText(self.tr("Base inválida."))

    def _rot_enter(self):
        try:
            g = float(self.edt_rotacao.text().replace(",", ".").strip())
            if not math.isfinite(g):
                raise ValueError
            self._aplicar(rotacao=math.radians(g))
        except ValueError:
            self.lbl_aviso.setText(self.tr("Rotação inválida."))

    def _topo_enter(self):
        try:
            self._aplicar(deslocamento=self._ler_comp(self.edt_topo))
        except ValueError:
            self.lbl_aviso.setText(self.tr("Deslocamento inválido."))

    def _aplicar(self, **kw):
        if not self._ctx or not self._edit:
            return
        guid, sessao, historico, unidade = self._ctx
        try:
            fn = ES.mudar_pilar if self._classe == "pilar" else ES.mudar_viga
            res = fn(sessao, historico, guid, **kw)
        except (ES.EstruturaInvalida, ModeloOcupado) as e:
            self.lbl_aviso.setText(str(e))
            return
        self._mostrar(guid, sessao, historico, unidade)
        self.alterado.emit(res)

    def _abrir_tipo(self, tipo):
        if not self._ctx:
            return
        guid, sessao, historico, unidade = self._ctx
        d = DialogoTipoEstrutura(sessao, historico, self._classe, unidade or ("m", 1.0, 2), tipo=tipo, parent=self)
        if d.valido and d.exec() and d.guid_tipo:
            if tipo is None:
                self._aplicar(tipo=d.guid_tipo)
            else:
                self._mostrar(guid, sessao, historico, unidade)
                self.alterado.emit(d.resumo)
