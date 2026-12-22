# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel do piso em Ajustes (F2-S05-C12, D1/D2/D5): tipo, espessura, topo, solo, estado contorno e furos."""
import math

from PySide6.QtCore import QEvent, Qt, Signal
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

from openbim_app import niveis as N
from openbim_app import paredes, pisos, unidades
from openbim_app.dialogo_tipo_piso import DialogoTipoPiso
from openbim_app.icones import PASTA as _ICONES, icone
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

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
        self.edt_topo = QLineEdit(self)
        self.ck_solo = QCheckBox(self.tr("Sobre o solo"), self)
        self.lbl_contorno = QLabel(self)
        self.btn_add_furo = QPushButton(self.tr("Adicionar furo"), self)
        self.btn_tirar_furos = QPushButton(self.tr("Tirar furos"), self)
        self.btn_dividir = QPushButton(self.tr("Dividir piso"), self)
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
        self.act_novo_tipo = self.menu_tipo.addAction(self.tr("Novo tipo…"), self.btn_novo_tipo.click)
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

        hb_acoes = QHBoxLayout()
        hb_acoes.addWidget(self.btn_add_furo)
        hb_acoes.addWidget(self.btn_tirar_furos)
        hb_acoes.addWidget(self.btn_dividir)

        g = QGridLayout(self)
        g.setColumnMinimumWidth(0, _COL_ROTULO)
        g.setContentsMargins(0, 4, 0, 4)
        g.setSpacing(4)
        for w, r, c, n in (
            (self.cont_tipo, 0, 0, 3),
            (QLabel(self.tr("Espessura"), self), 1, 0, 1), (self.lbl_esp, 1, 1, 2),
            (QLabel(self.tr("Topo"), self), 2, 0, 1), (self.edt_topo, 2, 1, 2),
            (self.ck_solo, 3, 0, 3),
            (QLabel(self.tr("Contorno"), self), 4, 0, 1), (self.lbl_contorno, 4, 1, 2),
            (self.lbl_motivo, 6, 0, 3),
            (self.lbl_aviso, 7, 0, 3),
        ):
            g.addWidget(w, r, c, 1, n)
        g.addLayout(hb_acoes, 5, 0, 1, 3)
        g.setColumnStretch(1, 1)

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
                self.show()
                return True
            geo = pisos.ler(f, guid)
            self._geo = geo
            esp_tot = next((e for tg, _, e in tipos if tg == geo.tipo), 0.0)
        self._edit = True
        self.lbl_motivo.setText("")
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
