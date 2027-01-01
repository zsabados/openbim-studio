# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel do piso em Ajustes (F2-S05-C12, D1/D2/D5): tipo, espessura, topo, solo, estado contorno e furos."""
import math

from PySide6.QtCore import QEvent, Qt, Signal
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

from openbim_app import niveis as N
from openbim_app import paredes, pisos, unidades
from openbim_app.dialogo_tipo_piso import DialogoTipoPiso
from openbim_app.icones import PASTA as _ICONES, icone
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import CheckV4, TOKENS, check_linha_v4, desenhar_divisorias_grade, estilo_classe_v4

_COL_ROTULO = 88


class PainelPiso(QWidget):
    alterado = Signal(object)
    furo_pedido = Signal(str)
    dividir_pedido = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ctx, self._edit, self._txt, self._geo = None, False, None, None
        self.cmb_tipo = QComboBox(self)
        self.btn_editar_tipo = QPushButton(self.tr("Editar tipo…"), self)
        self.btn_novo_tipo = QPushButton(self.tr("Novo tipo…"), self)
        self.lbl_esp = QLabel(self)
        self.lbl_esp.setObjectName("val_ro")
        self.edt_topo = QLineEdit(self)
        self._lbl_solo, self.ck_solo = check_linha_v4(self, self.tr("Sobre o solo"))
        self.lbl_contorno = QLabel(self)
        self.lbl_contorno.setObjectName("val_ro")
        self.lbl_contorno.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.btn_add_furo = QPushButton(self.tr("Adicionar furo"), self)
        self.btn_tirar_furos = QPushButton(self.tr("Tirar furos"), self)
        self.btn_dividir = QPushButton(self.tr("Dividir piso"), self)
        for b in (self.btn_add_furo, self.btn_tirar_furos, self.btn_dividir):
            b.setObjectName("btn_sec_v4")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_motivo = QLabel(self)
        self.lbl_motivo.setWordWrap(True)
        self.lbl_motivo.hide()
        self.lbl_aviso = QLabel(self)
        self.lbl_aviso.setWordWrap(True)
        self.lbl_aviso.setStyleSheet(f"color:{TOKENS['danger']}; font-size:11px; padding:4px 0;")
        self.lbl_aviso.hide()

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
        self.act_novo_tipo = self.menu_tipo.addAction(self.tr("Novo tipo…"), self.btn_novo_tipo.click)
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

        self._box_acoes = QWidget(self)
        hb_acoes = QHBoxLayout(self._box_acoes)
        hb_acoes.setContentsMargins(0, 6, 0, 6)
        hb_acoes.setSpacing(4)
        hb_acoes.addWidget(self.btn_add_furo)
        hb_acoes.addWidget(self.btn_tirar_furos)
        hb_acoes.addWidget(self.btn_dividir)

        g = QGridLayout(self)
        estilo_classe_v4(self, g, (_ICONES / "down.svg").as_posix(), edits=(self.lbl_esp, self.edt_topo))
        for w, r, c, n in (
            (self.cont_tipo, 0, 0, 3),
            (QLabel(self.tr("Espessura"), self), 1, 0, 1), (self.lbl_esp, 1, 1, 2),
            (QLabel(self.tr("Topo"), self), 2, 0, 1), (self.edt_topo, 2, 1, 2),
            (self._lbl_solo, 3, 0, 1), (self.ck_solo, 3, 2, 1),
            (QLabel(self.tr("Contorno"), self), 4, 0, 1), (self.lbl_contorno, 4, 1, 2),
            (self._box_acoes, 5, 0, 3),
            (self.lbl_motivo, 6, 0, 3),
            (self.lbl_aviso, 7, 0, 3),
        ):
            al = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter if w is self.ck_solo else Qt.AlignmentFlag(0)
            g.addWidget(w, r, c, 1, n, al)
            if c == 0 and isinstance(w, QLabel) and n == 1:
                w.setFixedWidth(_COL_ROTULO)
                w.setMinimumHeight(28)

        self.cmb_tipo.activated.connect(lambda i: self._aplicar(tipo=self.cmb_tipo.itemData(i)))
        self.edt_topo.returnPressed.connect(self._topo_enter)
        self.ck_solo.clicked.connect(lambda v: self._aplicar(solo=bool(v)))
        self.btn_tirar_furos.clicked.connect(self._tirar_furos)
        self.btn_add_furo.clicked.connect(lambda: self._ctx and self.furo_pedido.emit(self._ctx[0]))
        self.btn_dividir.clicked.connect(lambda: self._ctx and self.dividir_pedido.emit(self._ctx[0]))
        self.btn_editar_tipo.clicked.connect(lambda: self._abrir_tipo(self.cmb_tipo.currentData()))
        self.btn_novo_tipo.clicked.connect(lambda: self._abrir_tipo(None))
        self.edt_topo.installEventFilter(self)
        self.hide()

    def paintEvent(self, _ev) -> None:
        desenhar_divisorias_grade(self, self.layout())

    def eventFilter(self, obj, ev):
        if obj is self.edt_topo and ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape and self._txt is not None:
            self.edt_topo.setText(self._txt)
            self.edt_topo.setStyleSheet("")
            return True
        return super().eventFilter(obj, ev)

    def _ctl(self):
        return [
            self.cmb_tipo, self.btn_editar_tipo, self.btn_novo_tipo, self.btn_mais_tipo,
            self.edt_topo, self.ck_solo, self.btn_add_furo, self.btn_tirar_furos, self.btn_dividir,
        ]

    def _nada(self):
        self._ctx, self._edit, self._geo = None, False, None
        self.hide()
        return False

    def limpar(self):
        self._nada()

    def mostrar(self, guid, sessao, historico, unidade=None):
        try:
            return self._mostrar(guid, sessao, historico, unidade)
        except (N.NivelInvalido, pisos.PisoInvalido, ModeloOcupado):
            return self._nada()

    def _mostrar(self, guid, sessao, historico, unidade):
        self._ctx, self._edit = (guid, sessao, historico, unidade), False
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        with sessao.ler(espera=0.5) as f:
            try:
                el = f.by_guid(guid)
                ok = el.is_a() in ("IfcSlab", "IfcSlabStandardCase")
            except (RuntimeError, TypeError, ValueError):
                ok = False
            if not ok:
                return self._nada()
            k = paredes._k(f)
            tipos = []
            for t in f.by_type("IfcSlabType"):
                try:
                    cs = pisos._camadas_tp(f, t, k)
                    tipos.append((t.GlobalId, t.Name or "", math.fsum(c.espessura for c in cs)))
                except pisos.PisoInvalido:
                    pass
            tipos.sort(key=lambda x: x[1])
            rec = pisos.reconhecer_editavel(f, guid)
            self.lbl_aviso.setText("")
            self.lbl_aviso.hide()
            self.edt_topo.setStyleSheet("")
            self.cmb_tipo.clear()
            for tg, tn, _ in tipos:
                self.cmb_tipo.addItem(tn, tg)
            if rec.estado != "editavel":
                for c in self._ctl():
                    c.setEnabled(False)
                self.cmb_tipo.setCurrentIndex(-1)
                self.lbl_esp.setText("—")
                self.edt_topo.setText("")
                self.ck_solo.setChecked(False)
                self.lbl_contorno.setText("—")
                self.lbl_motivo.setText(self.tr("Piso travado ({m}): só mover e apagar.").format(m=rec.motivo or "importado"))
                self.lbl_motivo.show()
                self.show()
                return True
            geo = pisos.ler(f, guid)
            self._geo = geo
            esp_tot = next((e for tg, _, e in tipos if tg == geo.tipo), 0.0)
        self._edit = True
        self.lbl_motivo.setText("")
        self.lbl_motivo.hide()
        for c in self._ctl():
            c.setEnabled(True)
        self.cmb_tipo.setCurrentIndex(next((i for i, (tg, _, _) in enumerate(tipos) if tg == geo.tipo), -1))
        self.lbl_esp.setText(unidades.formatar(esp_tot / mpu, simbolo, casas) if esp_tot > 0 else "—")
        self._txt = unidades.numero(geo.deslocamento / mpu, simbolo, casas)
        self.edt_topo.setText(self._txt)
        self.ck_solo.setChecked(bool(geo.solo))
        vin = pisos.ler_vinculo(historico, guid)
        if vin is None:
            self.lbl_contorno.setText(self.tr("Contorno livre"))
            self.lbl_contorno.setStyleSheet("")
        elif vin.solto:
            self.lbl_contorno.setText(self.tr("Solto (parede removida ou aberta)"))
            self.lbl_contorno.setStyleSheet("color:#C92A2A")
        else:
            self.lbl_contorno.setText(self.tr("Vinculado às paredes"))
            self.lbl_contorno.setStyleSheet("")
        tem_furos = any(bool(rg.furos) for rg in geo.regioes)
        self.btn_tirar_furos.setEnabled(tem_furos)
        self.show()
        return True

    def _topo_enter(self):
        if not self._ctx or not self._edit:
            return
        simbolo, mpu, _ = self._ctx[3] or ("m", 1.0, 2)
        try:
            v = unidades.ler_comprimento(self.edt_topo.text(), simbolo) * mpu
            if not math.isfinite(v) or abs(v) > 1000.0:
                raise ValueError
        except ValueError:
            self.edt_topo.setStyleSheet("color:#C92A2A")
            self.lbl_aviso.setText(self.tr("Deslocamento de topo inválido."))
            self.lbl_aviso.show()
            return
        self.edt_topo.setStyleSheet("")
        self._aplicar(deslocamento=float(v))

    def _tirar_furos(self):
        if not self._ctx or not self._edit or self._geo is None:
            return
        self._aplicar(furos=tuple(() for _ in self._geo.regioes))

    def _aplicar(self, **kw):
        if not self._ctx or not self._edit:
            return
        guid, sessao, historico, unidade = self._ctx
        try:
            res = self._mudar(guid, sessao, historico, **kw)
        except (pisos.PisoInvalido, ModeloOcupado) as e:
            self.lbl_aviso.setText(str(e))
            self.lbl_aviso.show()
            return
        self._mostrar(guid, sessao, historico, unidade)
        self.alterado.emit(res)

    def _mudar(self, guid, sessao, historico, **kw):
        return pisos.mudar(sessao, historico, guid, **kw)

    def _dialogo(self, sessao, historico, unidade, tipo):
        return DialogoTipoPiso(sessao, historico, unidade, tipo=tipo, parent=self)

    def _abrir_tipo(self, tipo):
        if not self._ctx:
            return
        guid, sessao, historico, unidade = self._ctx
        d = self._dialogo(sessao, historico, unidade or ("m", 1.0, 2), tipo)
        if d.valido and d.exec() and d.guid_tipo:
            if tipo is None:
                self._aplicar(tipo=d.guid_tipo)
            else:
                self._mostrar(guid, sessao, historico, unidade)
                self.alterado.emit(d.resumo)
