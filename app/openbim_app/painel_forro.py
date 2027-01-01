# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel do forro em Ajustes (F2-S07b C2): o do piso, com altura, sem solo nem dividir, e redesenhar contorno."""
import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton

from openbim_app import forros, pisos, unidades
from openbim_app.dialogo_tipo_piso import DialogoTipoPiso
from openbim_app.painel_piso import PainelPiso


class PainelForro(PainelPiso):
    contorno_pedido = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.edt_altura = self.edt_topo
        self._lbl_solo.hide()
        self.ck_solo.hide()
        self.btn_dividir.hide()
        g = self.layout()
        g.itemAtPosition(2, 0).widget().setText(self.tr("Altura"))
        self.btn_contorno = QPushButton(self.tr("Redesenhar contorno"), self)
        self.btn_contorno.setObjectName("btn_sec_v4")
        self.btn_contorno.setCursor(Qt.CursorShape.PointingHandCursor)
        g.addWidget(self.btn_contorno, 3, 0, 1, 3)
        self.btn_contorno.clicked.connect(lambda: self._ctx and self.contorno_pedido.emit(self._ctx[0]))

    def _ctl(self):
        return [*super()._ctl(), self.btn_contorno]

    def _mostrar(self, guid, sessao, historico, unidade):
        self._ctx, self._edit = (guid, sessao, historico, unidade), False
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        with sessao.ler(espera=0.5) as f:
            try:
                ok = pisos._eh(f.by_guid(guid), pisos.FORRO)
            except (RuntimeError, TypeError, ValueError):
                ok = False
            if not ok:
                return self._nada()
            tipos = [t for t in forros.listar_tipos(f) if t.editavel]
            rec = forros.reconhecer_editavel(f, guid)
            geo = forros.ler(f, guid) if rec.estado == "editavel" else None
        self.lbl_aviso.setText("")
        self.lbl_aviso.hide()
        self.edt_topo.setStyleSheet("")
        self.cmb_tipo.clear()
        for t in tipos:
            self.cmb_tipo.addItem(t.nome, t.guid)
        self._edit, self._geo = geo is not None, geo
        for c in self._ctl():
            c.setEnabled(geo is not None)
        if geo is None:
            self.cmb_tipo.setCurrentIndex(-1)
            self.lbl_esp.setText("—")
            self.edt_topo.setText("")
            self.lbl_contorno.setText("—")
            self.lbl_motivo.setText(self.tr("Forro travado ({m}): só mover e apagar.").format(m=rec.motivo or "importado"))
            self.lbl_motivo.show()
            self.show()
            return True
        self.lbl_motivo.setText("")
        self.lbl_motivo.hide()
        self.cmb_tipo.setCurrentIndex(next((i for i, t in enumerate(tipos) if t.guid == geo.tipo), -1))
        esp = next((math.fsum(c.espessura for c in t.camadas) for t in tipos if t.guid == geo.tipo), 0.0)
        # duas casas a mais: o gesso de 1,25 cm nao pode virar "0,01 m"
        self.lbl_esp.setText(unidades.formatar(esp / mpu, simbolo, None if casas is None else casas + 2) if esp > 0 else "—")
        self._txt = unidades.numero(geo.altura / mpu, simbolo, casas)
        self.edt_topo.setText(self._txt)
        vin = forros.ler_vinculo(historico, guid)
        solto = vin is not None and vin.solto
        self.lbl_contorno.setText(self.tr("Contorno livre") if vin is None else
                                  self.tr("Solto (parede removida ou aberta)") if solto else self.tr("Vinculado às paredes"))
        self.lbl_contorno.setStyleSheet("color:#C92A2A" if solto else "")
        self.btn_tirar_furos.setEnabled(any(r.furos for r in geo.regioes))
        self.show()
        return True

    def _topo_enter(self):
        if not self._ctx or not self._edit:
            return
        simbolo, mpu, _ = self._ctx[3] or ("m", 1.0, 2)
        try:
            v = unidades.ler_comprimento(self.edt_topo.text(), simbolo) * mpu
            if not (math.isfinite(v) and 0 < v <= 1000.0):
                raise ValueError
        except ValueError:
            self.edt_topo.setStyleSheet("color:#C92A2A")
            self.lbl_aviso.setText(self.tr("Altura do forro inválida."))
            self.lbl_aviso.show()
            return
        self.edt_topo.setStyleSheet("")
        self._aplicar(altura=float(v))

    def _mudar(self, guid, sessao, historico, **kw):
        return forros.mudar(sessao, historico, guid, **kw)

    def _dialogo(self, sessao, historico, unidade, tipo):
        return DialogoTipoPiso(sessao, historico, unidade, tipo=tipo, parent=self, modulo=forros)
