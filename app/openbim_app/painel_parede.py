# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel da parede (F2-S04-C8a, spec §5.1): campos da parede selecionada, 1 passo por edicao."""
from PySide6.QtCore import QEvent, QT_TR_NOOP, Qt, Signal
from PySide6.QtWidgets import QComboBox, QDialog, QFrame, QGridLayout, QLabel, QHBoxLayout, QLineEdit, QMenu, QPushButton, QRadioButton, QToolButton, QWidget

from openbim_app import niveis as N
from openbim_app.icones import PASTA as _ICONES, icone
from openbim_app import paredes, unidades
from openbim_app.dialogo_tipo_parede import DialogoTipoParede
from openbim_app.estado_projeto import EstadoProjetoInvalido, codificar_guid_id
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS
from openbim_app.viewport import parede_opcoes as PO

_MOTIVO = {"abertura": QT_TR_NOOP("Tem porta ou janela: tipo, linha e topo não editam aqui.")}
_GERAL = QT_TR_NOOP("A forma desta parede não é editável aqui: só mover e apagar.")


_COL_ROTULO = 88


class PainelParede(QWidget):
    editou = Signal(object)
    seta_mudou = Signal(object)
    editar_tipo_pedido = Signal(str)
    novo_tipo_pedido = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ctx, self._edit, self._txt = None, False, None
        self.cmb_tipo, self.cmb_linha = QComboBox(self), QComboBox(self)
        self.btn_editar_tipo = QPushButton(self.tr("Editar tipo…"), self)
        self.btn_novo_tipo = QPushButton(self.tr("Novo tipo…"), self)
        self.rad_fixa, self.rad_nivel = QRadioButton(self.tr("Altura fixa"), self), QRadioButton(self)
        self.edt_altura = QLineEdit(self)
        self.btn_inverter = QPushButton(self)
        self.btn_inverter.setIcon(icone("mi"))  # "mi" (espelho): o icone mais proximo de inverter lado
        self.btn_inverter.setToolTip(self.tr("Inverter lado"))
        self.btn_inverter.setFixedSize(26, 26)
        self.lbl_motivo, self.lbl_aviso = QLabel(self), QLabel(self)
        for r, t in PO._ROT.items():
            self.cmb_linha.addItem(self.tr(t), r)
        g = QGridLayout(self)
        g.setColumnMinimumWidth(0, _COL_ROTULO)  # rótulos em coluna fixa (design v4)
        g.setContentsMargins(0, 4, 0, 4)
        g.setSpacing(4)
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
        )  # foco: o anel #E8F5FF não existe em QSS; aproximado só pela borda azul
        for b in (self.btn_editar_tipo, self.btn_novo_tipo):
            b.setObjectName("LinkTipo")
            b.setFlat(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_novo_tipo.hide()  # oculto: o menu da seta chama este botao; mantido porque os oraculos o clicam
        self.btn_mais_tipo = QToolButton(self)
        self.btn_mais_tipo.setObjectName("LinkTipo")
        self.btn_mais_tipo.setIcon(icone("down", 10, "repouso"))
        self.btn_mais_tipo.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_mais_tipo.setToolTip(self.tr("Mais opções de tipo"))
        self.menu_tipo = QMenu(self.btn_mais_tipo)
        self.act_novo_tipo = self.menu_tipo.addAction(self.tr("Novo tipo…"), self.btn_novo_tipo.click)
        self.btn_mais_tipo.setMenu(self.menu_tipo)
        self.cont_tipo = QFrame(self)  # caixa unica do design: nome do tipo a esquerda, "Editar tipo…" + seta a direita
        self.cont_tipo.setObjectName("CaixaTipo")
        self.cmb_tipo.setObjectName("ComboTipo")
        h = QHBoxLayout(self.cont_tipo)
        h.setContentsMargins(4, 0, 6, 0)
        h.setSpacing(0)
        h.addWidget(self.cmb_tipo, 1)
        h.addWidget(self.btn_editar_tipo)
        h.addWidget(self.btn_mais_tipo)
        # (widget, linha, coluna, colunas): colunas 1 (estica) e 2 (fixa) ao lado dos rótulos
        for w, r, c, n in ((self.cont_tipo, 0, 0, 3),
                           (self.rad_fixa, 2, 0, 1), (self.edt_altura, 2, 1, 2), (self.rad_nivel, 3, 0, 3),
                           (QLabel(self.tr("Linha"), self), 4, 0, 1), (self.cmb_linha, 4, 1, 1), (self.btn_inverter, 4, 2, 1),
                           (self.lbl_motivo, 5, 0, 3), (self.lbl_aviso, 6, 0, 3)):
            g.addWidget(w, r, c, 1, n)
            if c == 0 and isinstance(w, QLabel) and n == 1:
                w.setFixedWidth(_COL_ROTULO)
        g.setColumnStretch(1, 1)
        self.cmb_tipo.activated.connect(lambda i: self._aplicar(tipo=self.cmb_tipo.itemData(i)))
        self.cmb_linha.activated.connect(lambda i: self._aplicar(linha=self.cmb_linha.itemData(i)))
        self.edt_altura.returnPressed.connect(self._altura)
        self.rad_nivel.clicked.connect(lambda: self._aplicar(topo_preso=True))
        self.rad_fixa.clicked.connect(lambda: self._aplicar(topo_preso=False))
        self.btn_inverter.clicked.connect(lambda: self._aplicar(inverter=True))
        self.btn_editar_tipo.clicked.connect(lambda: self.editar_tipo_pedido.emit(self.cmb_tipo.currentData() or ""))
        self.btn_novo_tipo.clicked.connect(self.novo_tipo_pedido.emit)
        self.editar_tipo_pedido.connect(lambda g: g and self._abrir_tipo(g))
        self.novo_tipo_pedido.connect(lambda: self._abrir_tipo(None))
        self.edt_altura.installEventFilter(self)
        self.hide()

    def eventFilter(self, obj, ev):
        if obj is self.edt_altura and ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape and self._txt is not None:
            self.edt_altura.setText(self._txt)  # Esc: volta ao valor gravado
            self.edt_altura.setStyleSheet("")
            self.edt_altura.setProperty("invalido", False)
            return True
        return super().eventFilter(obj, ev)

    def _ctl(self):
        return [self.cmb_tipo, self.btn_editar_tipo, self.btn_novo_tipo, self.btn_mais_tipo, self.rad_fixa, self.edt_altura, self.rad_nivel,
                self.cmb_linha, self.btn_inverter]

    def limpar(self):
        self._ctx = None
        self.hide()
        self.seta_mudou.emit(None)

    def mostrar(self, guid, sessao, historico, unidade=None):
        try:
            return self._mostrar(guid, sessao, historico, unidade)
        except (N.NivelInvalido, paredes.ParedeInvalida, ModeloOcupado):
            return self._nada()

    def _mostrar(self, guid, sessao, historico, unidade):
        self._ctx, self._edit = (guid, sessao, historico, unidade), False
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        with sessao.ler(espera=0.5) as f:  # espera curta: nao trava a tela; tipos lidos aqui (sem ler dentro de ler)
            tipos = []
            for t in f.by_type("IfcWallType"):
                try:
                    tipos.append(PO.TipoParede(t.GlobalId, t.Name or "", float(paredes._esp(f, t))))
                except paredes.ParedeInvalida:
                    pass
            tipos.sort(key=lambda t: t.nome)
            try:
                w = f.by_guid(guid)
                ok = w.is_a("IfcWall")
            except (RuntimeError, TypeError, ValueError):
                ok = False
            if not ok:
                return self._nada()
            rec = paredes.reconhecer_editavel(f, guid)
            self.lbl_aviso.setText("")
            self.edt_altura.setProperty("invalido", False)
            self.cmb_tipo.clear()
            for t in tipos:
                self.cmb_tipo.addItem(t.nome, t.guid)
            if rec.estado != "editavel":
                for c in self._ctl():
                    c.setEnabled(False)
                self.cmb_tipo.setCurrentIndex(-1)
                self.edt_altura.setText("")
                self.cmb_linha.setCurrentIndex(-1)
                for r in (self.rad_fixa, self.rad_nivel):
                    r.setAutoExclusive(False)
                    r.setChecked(False)
                    r.setAutoExclusive(True)
                self.rad_nivel.setText(self.tr("Até o nível de cima"))
                self.lbl_motivo.setText(self.tr(_MOTIVO.get(rec.motivo, _GERAL)))
                self.show()
                self.seta_mudou.emit(None)
                return True
            self.lbl_motivo.setText("")
            self._edit = True
            ns, k = N.ler_niveis(f), paredes._k(f)
            g = paredes.ler(f, guid)
            try:
                r = historico._lat.obter("paredes", codificar_guid_id(guid))
            except EstadoProjetoInvalido:
                r = None
            presa = paredes._presa(f, guid, r) is not None
            cota = next(n.cota for n in ns if n.guid == g.nivel) / k
            acima = next((n for n in ns if n.cota / k > cota), None)
            topo = next((n for n in ns if r and n.guid == r.get("topo_nivel")), None) if presa else acima
            for c in self._ctl():
                c.setEnabled(True)
            self.cmb_tipo.setCurrentIndex(self.cmb_tipo.findData(g.tipo))
            self.cmb_linha.setCurrentIndex(self.cmb_linha.findData(g.linha))
            self.btn_inverter.setEnabled(g.linha != "eixo")
            self.rad_nivel.setText(self.tr("Até o nível de cima: ") + (topo.nome if topo else ""))
            self.rad_nivel.setEnabled(acima is not None)
            self.rad_nivel.setChecked(presa)
            self.rad_fixa.setChecked(not presa)
            self.edt_altura.setEnabled(not presa)
            self._txt = unidades.numero(g.altura / mpu, simbolo, casas)
            self.edt_altura.setText(self._txt)
            if acima is None:
                self.lbl_aviso.setText(self.tr("Não há nível acima."))
            if r and r.get("invertida"):
                self.lbl_aviso.setText(self.tr("O topo ficou abaixo da base; altura mantida."))
            z = cota + g.base
        self.show()
        self.seta_mudou.emit(((*g.p1, z), (*g.p2, z)))
        return True

    def _nada(self):
        self.hide()
        self.seta_mudou.emit(None)
        return False

    def _altura(self):
        if self._ctx is None:
            return
        if self.edt_altura.text() == self._txt:  # texto exibido: nada a gravar (a exibicao arredonda)
            self.edt_altura.setStyleSheet("")
            self.mostrar(*self._ctx)
            return
        simbolo, mpu, _ = self._ctx[3] or ("m", 1.0, 2)
        try:
            self._aplicar(altura=unidades.ler_comprimento(self.edt_altura.text(), simbolo) * mpu, _campo=True)
        except ValueError:
            self._invalido()

    def _invalido(self):
        self.edt_altura.setProperty("invalido", True)
        self.edt_altura.setStyleSheet(f"border: 1px solid {TOKENS['danger']}; color: {TOKENS['danger']}")

    def _aplicar(self, _campo=False, **kw):
        if self._ctx is None or not self._edit:
            return
        guid, sessao, historico, unidade = self._ctx
        try:
            r = paredes.mudar(sessao, historico, guid, **kw)
        except paredes.ParedeInvalida:
            if _campo:
                self._invalido()  # altura: fica o texto vermelho; os outros controles voltam ao gravado
            else:
                self.mostrar(*self._ctx)
            return
        except ModeloOcupado:
            self.mostrar(*self._ctx)
            return
        self.edt_altura.setStyleSheet("")
        if r is not None:
            self.editou.emit(r)
        self.mostrar(*self._ctx)

    def _abrir_tipo(self, tipo):
        if self._ctx is None or not self._edit:
            return
        guid, sessao, historico, unidade = self._ctx
        d = DialogoTipoParede(sessao, historico, unidade, tipo=tipo, parent=self)
        if d.exec() == QDialog.DialogCode.Accepted and d.resumo is not None:
            self.editou.emit(d.resumo)
        if self._ctx is not None:
            self.mostrar(*self._ctx)
