# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel de porta e janela em Ajustes (F2-S07-UI, v4)."""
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

from openbim_app import esquadrias as ES, paredes as PA, unidades
from openbim_app.dialogo_tipo_esquadria import DialogoTipoEsquadria
from openbim_app.icones import PASTA as _ICONES, icone
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

_COL_ROTULO = 88


class PainelEsquadria(QWidget):
    alterado = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ctx, self._cat, self._edit = None, None, False
        self._ab_esq, self._dob_ini = True, True
        self._comp, self._larg = 0.0, 0.0
        self._lado_ini = True
        self._fabrica = {}  # indice no combo -> tipo de fabrica ainda fora do projeto

        self.cmb_tipo = QComboBox(self)
        self.btn_editar_tipo = QPushButton(self.tr("Editar tipo…"), self)
        self.btn_novo_tipo = QPushButton(self.tr("Novo tipo…"), self)
        self.lbl_peitoril = QLabel(self.tr("Peitoril"), self)
        self.edt_peitoril = QLineEdit(self)
        self.lbl_boneca = QLabel(self.tr("Boneca"), self)
        self.edt_boneca = QLineEdit(self)
        self.lbl_posicao = QLabel(self.tr("Posição"), self)
        self.edt_posicao = QLineEdit(self)
        self.lbl_giro = QLabel(self.tr("Abertura"), self)
        self.btn_inverter_lado = QPushButton(self.tr("Inverter lado"), self)
        self.btn_inverter_dobradica = QPushButton(self.tr("Inverter dobradiça"), self)
        self.lbl_motivo = QLabel(self)
        self.lbl_motivo.setWordWrap(True)
        self.lbl_motivo.hide()
        self.lbl_aviso = QLabel(self)
        self.lbl_aviso.setWordWrap(True)
        self.lbl_aviso.setStyleSheet("color:#C92A2A")
        self.lbl_aviso.hide()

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

        self._box_giro = QWidget(self)
        hg = QHBoxLayout(self._box_giro)
        hg.setContentsMargins(0, 0, 0, 0)
        hg.setSpacing(4)
        hg.addWidget(self.btn_inverter_lado)
        hg.addWidget(self.btn_inverter_dobradica)

        g = QGridLayout(self)
        g.setColumnMinimumWidth(0, _COL_ROTULO)
        g.setContentsMargins(0, 4, 0, 4)
        g.setSpacing(4)
        for w, r, c, n in (
            (self.cont_tipo, 0, 0, 3),
            (self.lbl_peitoril, 1, 0, 1), (self.edt_peitoril, 1, 1, 2),
            (self.lbl_boneca, 2, 0, 1), (self.edt_boneca, 2, 1, 2),
            (self.lbl_posicao, 3, 0, 1), (self.edt_posicao, 3, 1, 2),
            (self.lbl_giro, 4, 0, 1), (self._box_giro, 4, 1, 2),
            (self.lbl_motivo, 5, 0, 3),
            (self.lbl_aviso, 6, 0, 3),
        ):
            g.addWidget(w, r, c, 1, n)
        g.setColumnStretch(1, 1)

        self.cmb_tipo.activated.connect(self._escolher_tipo)
        self.cmb_tipo.currentIndexChanged.connect(
            lambda _: self.btn_editar_tipo.setEnabled(self.cmb_tipo.currentData() is not None))
        self.edt_peitoril.returnPressed.connect(self._peitoril_enter)
        self.edt_boneca.returnPressed.connect(self._boneca_enter)
        self.edt_posicao.returnPressed.connect(self._posicao_enter)
        self.btn_inverter_lado.clicked.connect(lambda: self._aplicar(abrir_esquerda=not self._ab_esq))
        self.btn_inverter_dobradica.clicked.connect(lambda: self._aplicar(dobradica_inicio=not self._dob_ini))
        self.btn_editar_tipo.clicked.connect(lambda: self._abrir_tipo(self.cmb_tipo.currentData()))
        self.btn_novo_tipo.clicked.connect(lambda: self._abrir_tipo(None))
        self.hide()

    def _porta_widgets(self):
        return (self.lbl_giro, self._box_giro, self.btn_inverter_lado, self.btn_inverter_dobradica)

    def _controles(self):
        return (
            self.cmb_tipo, self.btn_editar_tipo, self.btn_mais_tipo,
            self.edt_peitoril, self.edt_boneca, self.edt_posicao,
            self.btn_inverter_lado, self.btn_inverter_dobradica,
        )

    def _nada(self):
        self._ctx, self._cat, self._edit = None, None, False
        self.hide()
        return False

    def limpar(self):
        self._nada()

    def mostrar(self, guid, sessao, historico, unidade=None):
        try:
            return self._mostrar(guid, sessao, historico, unidade)
        except (ES.EsquadriaInvalida, ModeloOcupado):
            return self._nada()

    def _mostrar(self, guid, sessao, historico, unidade):
        self._ctx, self._edit = (guid, sessao, historico, unidade), False
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        with sessao.ler(espera=0.5) as f:
            try:
                el = f.by_guid(guid)
            except (RuntimeError, TypeError, ValueError):
                return self._nada()
            cat = ES._cat_de_ent(el)
            if cat is None or not (el.is_a("IfcDoor") or el.is_a("IfcWindow")):
                return self._nada()
            self._cat = cat
            tipos = [t for t in ES.listar_tipos(f, cat) if t.editavel]
            rec = ES.reconhecer_editavel(f, guid)
            eh_porta = cat == "porta"
            for w in self._porta_widgets():
                w.setVisible(eh_porta)
            self.lbl_aviso.setText("")
            self.lbl_aviso.hide()
            self.cmb_tipo.clear()
            for t in tipos:
                self.cmb_tipo.addItem(t.nome, t.guid)
            nomes = {(t.nome or "").strip() for t in ES.listar_tipos(f, cat)}
            self._fabrica = {}
            for fab in (ES.FABRICA_PORTAS if eh_porta else ES.FABRICA_JANELAS):
                if fab[0] not in nomes:
                    self._fabrica[self.cmb_tipo.count()] = fab
                    self.cmb_tipo.addItem(fab[0])
            if rec.estado != "editavel":
                for w in self._controles():
                    w.setEnabled(False)
                self.cmb_tipo.setCurrentIndex(-1)
                for ed in (self.edt_peitoril, self.edt_boneca, self.edt_posicao):
                    ed.setText("")
                self.lbl_motivo.setText(self.tr("travada: {m}").format(m=rec.motivo or "importada"))
                self.lbl_motivo.show()
                self.show()
                return True
            geo = ES.ler(f, guid)
            mot_w, base = PA._base_parede(f, f.by_guid(geo.parede))
            if mot_w is not None:
                return self._nada()
            comp = (base[9] - base[7]) / base[0]
            b_esq, b_dir = ES._bonecas(comp, geo.pos_m, geo.largura)
        self._edit = True
        self._ab_esq = True if geo.abrir_esquerda is None else bool(geo.abrir_esquerda)
        self._dob_ini = True if geo.dobradica_inicio is None else bool(geo.dobradica_inicio)
        self._comp, self._larg = comp, geo.largura
        self._lado_ini = b_esq <= b_dir
        self.lbl_motivo.setText("")
        self.lbl_motivo.hide()
        for w in self._controles():
            w.setEnabled(True)
        self._idx_tipo = next((i for i, t in enumerate(tipos) if t.guid == geo.tipo), -1)
        self.cmb_tipo.setCurrentIndex(self._idx_tipo)
        self.btn_editar_tipo.setEnabled(self.cmb_tipo.currentData() is not None)
        self.edt_peitoril.setText(unidades.numero(geo.peitoril / mpu, simbolo, casas))
        self.edt_boneca.setText(unidades.numero(min(b_esq, b_dir) / mpu, simbolo, casas))
        self.edt_posicao.setText(unidades.numero(geo.pos_m / mpu, simbolo, casas))
        self.show()
        return True

    def _ler_comp(self, ed):
        simbolo, mpu, _ = self._ctx[3] or ("m", 1.0, 2)
        return float(unidades.ler_comprimento(ed.text(), simbolo) * mpu)

    def _aviso(self, msg):
        self.lbl_aviso.setText(msg)
        self.lbl_aviso.setVisible(bool(msg))

    def _peitoril_enter(self):
        try:
            self._aplicar(peitoril=self._ler_comp(self.edt_peitoril))
        except ValueError:
            self._aviso(self.tr("Peitoril inválido."))

    def _boneca_enter(self):
        try:
            b = self._ler_comp(self.edt_boneca)
        except ValueError:
            self._aviso(self.tr("Boneca inválida."))
            return
        pos_m = b + self._larg / 2.0 if self._lado_ini else self._comp - b - self._larg / 2.0
        self._aplicar(pos_m=pos_m)

    def _posicao_enter(self):
        try:
            self._aplicar(pos_m=self._ler_comp(self.edt_posicao))
        except ValueError:
            self._aviso(self.tr("Posição inválida."))

    def _escolher_tipo(self, i):
        if i in self._fabrica:
            self._aplicar(fabrica=self._fabrica[i])
        else:
            self._aplicar(tipo=self.cmb_tipo.itemData(i))

    def _aplicar(self, **kw):
        if not self._ctx or not self._edit:
            return
        guid, sessao, historico, unidade = self._ctx
        try:
            res = ES.mudar(sessao, historico, guid, **kw)
        except (ES.EsquadriaInvalida, ModeloOcupado) as e:
            self.cmb_tipo.setCurrentIndex(self._idx_tipo)  # recusado: volta ao tipo da peca
            self._aviso(str(e))
            return
        self._mostrar(guid, sessao, historico, unidade)
        if res is not None:
            self.alterado.emit(res)

    def _abrir_tipo(self, tipo):
        if not self._ctx:
            return
        guid, sessao, historico, unidade = self._ctx
        d = DialogoTipoEsquadria(sessao, historico, self._cat, unidade or ("m", 1.0, 2), tipo=tipo, parent=self)
        if d.valido and d.exec() and d.guid_tipo:
            if tipo is None:
                self._aplicar(tipo=d.guid_tipo)
            else:
                self._mostrar(guid, sessao, historico, unidade)
                if d.resumo is not None:
                    self.alterado.emit(d.resumo)
