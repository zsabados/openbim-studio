# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel de pilar e viga em Ajustes (F2-S06b-UI2, v4, D3/D4)."""
import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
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
from openbim_app.tema import CheckV4, TOKENS, check_linha_v4, desenhar_divisorias_grade, estilo_classe_v4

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
        self._lbl_topo_preso, self.ck_topo_preso = check_linha_v4(self, self.tr("Prender topo ao nível de cima"))
        self.lbl_altura, self.edt_altura = QLabel(self.tr("Altura"), self), QLineEdit(self)
        self.lbl_base, self.edt_base = QLabel(self.tr("Base"), self), QLineEdit(self)
        self.lbl_rotacao, self.edt_rotacao = QLabel(self.tr("Rotação (°)"), self), QLineEdit(self)
        self._lbl_estrutural, self.ck_estrutural = check_linha_v4(self, self.tr("Estrutural"))
        self.lbl_topo, self.edt_topo = QLabel(self.tr("Topo"), self), QLineEdit(self)
        self._lbl_acompanhar, self.ck_acompanhar = check_linha_v4(self, self.tr("Acompanhar o nível"))
        self.lbl_motivo, self.lbl_aviso = QLabel(self), QLabel(self)
        self.lbl_motivo.setWordWrap(True); self.lbl_motivo.hide()
        self.lbl_aviso.setWordWrap(True); self.lbl_aviso.setStyleSheet(f"color:{TOKENS['danger']}; font-size:11px; padding:4px 0;"); self.lbl_aviso.hide()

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
        self.btn_mais_tipo.hide()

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
        estilo_classe_v4(self, g, (_ICONES / "down.svg").as_posix(), edits=(self.edt_altura, self.edt_base, self.edt_rotacao, self.edt_topo))
        for w, r, c, n in (
            (self.cont_tipo, 0, 0, 3),
            (self._lbl_topo_preso, 1, 0, 2), (self.ck_topo_preso, 1, 2, 1),
            (self.lbl_altura, 2, 0, 1), (self.edt_altura, 2, 1, 2),
            (self.lbl_base, 3, 0, 1), (self.edt_base, 3, 1, 2),
            (self.lbl_rotacao, 4, 0, 1), (self.edt_rotacao, 4, 1, 2),
            (self._lbl_estrutural, 5, 0, 1), (self.ck_estrutural, 5, 2, 1),
            (self.lbl_topo, 6, 0, 1), (self.edt_topo, 6, 1, 2),
            (self._lbl_acompanhar, 7, 0, 2), (self.ck_acompanhar, 7, 2, 1),
            (self.lbl_motivo, 8, 0, 3),
            (self.lbl_aviso, 9, 0, 3),
        ):
            al = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter if isinstance(w, CheckV4) else Qt.AlignmentFlag(0)
            g.addWidget(w, r, c, 1, n, al)
            if c == 0 and isinstance(w, QLabel) and n <= 2:
                if n == 1:
                    w.setFixedWidth(_COL_ROTULO)
                w.setMinimumHeight(28)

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

    def paintEvent(self, _ev) -> None:
        desenhar_divisorias_grade(self, self.layout())

    def _pilar_widgets(self):
        return (self._lbl_topo_preso, self.ck_topo_preso, self.lbl_altura, self.edt_altura, self.lbl_base,
                self.edt_base, self.lbl_rotacao, self.edt_rotacao, self._lbl_estrutural, self.ck_estrutural)

    def _viga_widgets(self):
        return (self.lbl_topo, self.edt_topo, self._lbl_acompanhar, self.ck_acompanhar)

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
            self.lbl_aviso.hide()
            self.cmb_tipo.clear()
            for t in tipos:
                self.cmb_tipo.addItem(t.nome, t.guid)
            if rec.estado != "editavel":
                for w in (self.cmb_tipo, self.btn_editar_tipo, self.btn_mais_tipo, *self._pilar_widgets(), *self._viga_widgets()):
                    w.setEnabled(False)
                self.lbl_motivo.setText(self.tr("Peça travada ({m}): só mover e apagar.").format(m=rec.motivo or "importada"))
                self.lbl_motivo.show()
                self.show()
                return True
            geo = ES.ler_pilar(f, guid) if eh_pilar else ES.ler_viga(f, guid)
        self._edit = True
        self.lbl_motivo.setText("")
        self.lbl_motivo.hide()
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

    def _aviso(self, msg: str) -> None:
        self.lbl_aviso.setText(msg)
        self.lbl_aviso.setVisible(bool(msg))

    def _altura_enter(self):
        try:
            self._aplicar(altura=self._ler_comp(self.edt_altura))
        except ValueError:
            self._aviso(self.tr("Altura inválida."))

    def _base_enter(self):
        try:
            self._aplicar(base=self._ler_comp(self.edt_base))
        except ValueError:
            self._aviso(self.tr("Base inválida."))

    def _rot_enter(self):
        try:
            g = float(self.edt_rotacao.text().replace(",", ".").strip())
            if not math.isfinite(g):
                raise ValueError
            self._aplicar(rotacao=math.radians(g))
        except ValueError:
            self._aviso(self.tr("Rotação inválida."))

    def _topo_enter(self):
        try:
            self._aplicar(deslocamento=self._ler_comp(self.edt_topo))
        except ValueError:
            self._aviso(self.tr("Deslocamento inválido."))

    def _aplicar(self, **kw):
        if not self._ctx or not self._edit:
            return
        guid, sessao, historico, unidade = self._ctx
        try:
            fn = ES.mudar_pilar if self._classe == "pilar" else ES.mudar_viga
            res = fn(sessao, historico, guid, **kw)
        except (ES.EstruturaInvalida, ModeloOcupado) as e:
            self._aviso(str(e))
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
