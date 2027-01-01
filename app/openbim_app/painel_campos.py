# SPDX-License-Identifier: AGPL-3.0-or-later
"""Campos de uma ou várias peças no painel Propriedades (F2-S10): tipo, nível, altura e textos."""
import ifcopenshell.util.element
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMenu, QPushButton, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from openbim_app import esquadrias as ES, juncoes, niveis as N, paredes as PA, propriedades_edicao as PE, tipos_projeto as TP, unidades
from openbim_app.estado_projeto import EstadoProjetoInvalido, codificar_guid_id
from openbim_app.icones import icone
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import CheckV4, TOKENS
from openbim_app.painel_parede import _ICONES


class DialogoAjuste(QDialog):
    def __init__(self, problemas, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Ajustar peças"))
        self.lista = QListWidget(self)
        for p in problemas:
            self.lista.addItem(p.texto if p.nome in p.texto else f"{p.nome}: {p.texto}")
        self.btn_cancelar = QPushButton(self.tr("Cancelar"), self)
        self.btn_continuar = QPushButton(self.tr("Continuar"), self)
        self.btn_continuar.setAutoDefault(False)
        self.btn_cancelar.setDefault(True)  # um Enter repetido não confirma sem querer
        self.btn_cancelar.clicked.connect(self.reject)
        self.btn_continuar.clicked.connect(self.accept)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(self.tr("Para aplicar, o programa precisa ajustar estas peças:"), self))
        v.addWidget(self.lista)
        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(self.btn_cancelar)
        h.addWidget(self.btn_continuar)
        v.addLayout(h)
        self.resize(420, 240)


_CANCELOU = object()


class _Lista(QComboBox):
    # a roda rola o painel, nunca troca (e grava) o valor
    def wheelEvent(self, ev):
        ev.ignore()


class PainelCampos(QWidget):
    editou = Signal(object)
    tipos_pedido = Signal(str)  # guid do tipo mostrado
    editar_tipo_pedido = Signal(str)
    topo_mudou = Signal(bool)
    novo_tipo_pedido = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self._ctx, self._base, self._ocupado = None, {}, False
        self.confirmar = self._perguntar
        self.campos, self.combos, self._linhas = {}, {}, {}
        self._fabrica = {}  # índice na lista de tipo -> tipo de fábrica ainda fora do projeto
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        from openbim_app.painel_vista import QSS_AJUSTE_LINHAS, _fonte_mono
        seta = (_ICONES / "down.svg").as_posix()
        self.setStyleSheet(
            QSS_AJUSTE_LINHAS
            + f"PainelCampos {{ background: {TOKENS['bg-canvas']}; }}\n"
            + f"QLineEdit[invalido=\"true\"], QLineEdit[invalido=\"true\"]:focus {{ background: {TOKENS['danger-bg']};"
            + f" border: 1px solid {TOKENS['danger']}; color: {TOKENS['danger']}; }}\n"
        )
        self.topo = QWidget(self)  # a lista de tipo + "Editar tipo"; PainelPropriedades a põe no cabeçalho
        self.topo.setStyleSheet(
            f"QFrame#CaixaTipo {{ background: #F7F7F7; border: 1px solid {TOKENS['border-control']}; border-radius: 6px; min-height: 30px; }}\n"
            "QComboBox#ComboTipo { background: transparent; border: none; padding: 0 4px 0 0; font-size: 11.5px;"
            f" font-weight: 500; color: {TOKENS['text-primary']}; }}\n"
            "QComboBox#ComboTipo::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 14px; border: none; background: transparent; }\n"
            f"QComboBox#ComboTipo::down-arrow {{ image: url({seta}); width: 9px; height: 9px; }}\n"
            "QToolButton#MaisTipo { background: transparent; border: none; padding: 0; }\n"
            "QToolButton#MaisTipo::menu-indicator { image: none; width: 0; }\n"
            "QPushButton#LinkEditarTipo { background: transparent; border: none; color: #0B7FD4; font-size: 11.5px; font-weight: 600; padding: 0 2px; }\n"
            "QPushButton#LinkEditarTipo:hover { color: #0969B0; text-decoration: underline; }\n"
            f"QPushButton#LinkEditarTipo:disabled {{ color: {TOKENS['text-disabled']}; text-decoration: none; }}\n"
        )
        t = QVBoxLayout(self.topo)
        t.setContentsMargins(0, 0, 0, 0)
        t.setSpacing(4)
        self.botoes_tipo = []  # mantido oculto nos painéis de classe para compatibilidade com testes
        self.lbl_erro = QLabel(self)
        self.lbl_erro.setWordWrap(True)
        self.lbl_erro.setStyleSheet(f"color: {TOKENS['danger']}; font-size: 11px;")
        self.lbl_erro.hide()
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)
        rotulos = {"tipo": self.tr("Tipo"), "nivel": self.tr("Nível"), "altura": self.tr("Altura"), "nome": self.tr("Nome"),
                   "descricao": self.tr("Descrição"), "observacoes": self.tr("Observações")}
        for nome, texto in rotulos.items():
            ed = self._lista(nome) if nome in ("tipo", "nivel") else QLineEdit(self)
            rot, uni, nota = QLabel(texto, self), QLabel(self), QLabel(self)
            rot.setObjectName("rot_prop")
            uni.setObjectName("uni_prop")
            nota.setStyleSheet(f"color: {TOKENS['text-muted']}; font-size: 11px;")
            nota.setWordWrap(True)
            rot.setVisible(False)
            uni.setVisible(False)
            rot.setBuddy(ed)
            ed.setAccessibleName(texto)
            if nome == "tipo":
                ed.setObjectName("ComboTipo")
                ed.setStyleSheet("")
                caixa = QFrame(self.topo)
                caixa.setObjectName("CaixaTipo")
                caixa.setFixedHeight(30)
                hl = QHBoxLayout(caixa)
                hl.setContentsMargins(8, 0, 6, 0); hl.setSpacing(5); hl.addWidget(ed, 1)
                div_v = QFrame(caixa)
                div_v.setFixedSize(1, 16)
                div_v.setStyleSheet(f"background: {TOKENS['border-frame']}; border: none;")
                hl.addWidget(div_v)
                self.btn_editar_tipo = b = QPushButton(self.tr("Editar tipo"), caixa)
                b.setObjectName("LinkEditarTipo"); b.setFlat(True); b.setAutoDefault(False)
                b.setCursor(Qt.CursorShape.PointingHandCursor); b.clicked.connect(self._pedir_editar_tipo)
                hl.addWidget(b)
                self.btn_mais_tipo = m = QToolButton(caixa)
                m.setObjectName("MaisTipo"); m.setAutoRaise(True); m.setIcon(icone("down", 10, "repouso"))
                m.setToolTip(self.tr("Mais opções de tipo")); m.setAccessibleName(m.toolTip())
                m.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                self.menu_tipo = menu = QMenu(m)
                self.act_novo_tipo = menu.addAction(self.tr("Novo tipo…"), self._pedir_novo_tipo)
                m.setMenu(menu); hl.addWidget(m)
                t.addWidget(caixa); t.addWidget(nota)
                self._linhas[nome] = (caixa, rot, ed, uni, nota)
                continue
            if nome == "nome":
                self._div_ident = QFrame(self)
                self._div_ident.setFixedHeight(1)
                self._div_ident.setStyleSheet(f"background: {TOKENS['border-divider']}; border: none;")
                raiz.addWidget(self._div_ident)
            row = QFrame(self)
            row.setObjectName("linha_prop")
            row.setMinimumHeight(28)
            row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            rv = QVBoxLayout(row)
            rv.setContentsMargins(12, 2, 12, 2)
            rv.setSpacing(2)
            hl = QHBoxLayout()
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(6)
            rot.setFixedWidth(88)
            rot.setMinimumHeight(22)
            al_v = Qt.AlignmentFlag.AlignTop if nome == "altura" else Qt.AlignmentFlag.AlignVCenter
            hl.addWidget(rot, 0, al_v)
            dir_box = QWidget(row)
            if nome == "altura":
                self.cmb_modo, self.cmb_ate = self._combo(), self._combo()
                self.cmb_modo.addItems([self.tr("Altura fixa"), self.tr("Até nível")])
                self.cmb_modo.setAccessibleName(self.tr("Modo da altura"))
                self.cmb_ate.setAccessibleName(self.tr("Nível do topo"))
                self.cmb_modo.activated.connect(lambda i: self._topo(topo_preso=i == 1))
                self.cmb_ate.activated.connect(lambda i: self._topo(topo_nivel=self.cmb_ate.itemData(i)))
                ed.setFont(_fonte_mono())
                uni.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
                uni.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                v, h = QVBoxLayout(dir_box), QHBoxLayout()
                v.setContentsMargins(0, 0, 0, 0); v.setSpacing(3)
                h.setContentsMargins(0, 0, 0, 0); h.setSpacing(3)
                h.addWidget(ed, 1); h.addWidget(uni)
                v.addWidget(self.cmb_modo); v.addLayout(h); v.addWidget(self.cmb_ate)
            else:
                hl_dir = QHBoxLayout(dir_box)
                hl_dir.setContentsMargins(0, 0, 0, 0); hl_dir.setSpacing(3)
                hl_dir.addWidget(ed, 1)
                if nome != "nivel":
                    hl_dir.addWidget(uni)
                    pal = ed.palette()
                    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8C8C8C"))
                    ed.setPalette(pal)
            hl.addWidget(dir_box, 1)
            rv.addLayout(hl)
            rv.addWidget(nota)
            raiz.addWidget(row)
            self._linhas[nome] = (row, rot, ed, uni, nota)
            if nome != "nivel":
                al_h = Qt.AlignmentFlag.AlignRight if nome == "altura" else Qt.AlignmentFlag.AlignLeft
                ed.setAlignment(al_h | Qt.AlignmentFlag.AlignVCenter)
                ed.installEventFilter(self)
                ed.editingFinished.connect(lambda n=nome: self._gravar(n))
                self.campos[nome] = ed
        self._row_juntar = QFrame(self)
        self._row_juntar.setObjectName("linha_prop")
        self._row_juntar.setMinimumHeight(28)
        hj = QHBoxLayout(self._row_juntar)
        hj.setContentsMargins(12, 3, 12, 3)
        hj.setSpacing(6)
        lbl_j = QLabel(self.tr("Juntar paredes"), self._row_juntar)
        lbl_j.setObjectName("rot_prop")
        self.ck_juntar = CheckV4("", self._row_juntar)
        self.ck_juntar.setAccessibleName(self.tr("Juntar paredes"))
        lbl_j.setBuddy(self.ck_juntar)
        self.ck_juntar.clicked.connect(self._juntar)
        hj.addWidget(lbl_j, 1)
        hj.addWidget(self.ck_juntar, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        raiz.addWidget(self._row_juntar)
        self._estado_juntar = None
        self.topo.hide()
        self.hide()

    def novo_botao_tipo(self, antigo) -> None:
        """Toma o lugar do "Editar tipo…" do painel de classe; fica ligado em parede com porta."""
        b = QPushButton(antigo.text(), antigo.parentWidget())
        b.setObjectName(antigo.objectName())
        b.setFlat(antigo.isFlat())
        b.setAutoDefault(False)
        b.clicked.connect(self._pedir_tipos)
        layout = antigo.parentWidget().layout()
        layout.insertWidget(layout.indexOf(antigo), b)
        antigo.hide()
        self.botoes_tipo.append(b)

    def _pedir_tipos(self) -> None:
        guid = self.combos["tipo"].currentData()
        if guid and self.gravar_pendente(reverter=False):
            self.tipos_pedido.emit(guid)

    def _pedir_novo_tipo(self) -> None:
        if self.gravar_pendente(reverter=False):
            self.novo_tipo_pedido.emit()

    def _pedir_editar_tipo(self) -> None:
        guid = self.combos["tipo"].currentData()
        if guid and self.gravar_pendente(reverter=False):
            self.editar_tipo_pedido.emit(guid)

    def _marcar_erro(self, ed: QLineEdit, erro: bool) -> None:
        if bool(ed.property("invalido")) != erro:
            ed.setProperty("invalido", erro)
            ed.style().unpolish(ed)
            ed.style().polish(ed)

    def _lista(self, nome) -> QComboBox:
        c = self.combos[nome] = self._combo()
        c.activated.connect(lambda i, n=nome: self._escolher(n, i))
        return c

    def _combo(self) -> QComboBox:
        c = _Lista(self)
        c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)  # nome longo não alarga o painel
        c.setStyleSheet(
            f"QComboBox {{ background: {TOKENS['bg-subtle']}; border: 1px solid {TOKENS['border-control']}; "
            f"border-radius: 5px; padding: 0 6px; min-height: 22px; max-height: 22px; font-size: 11.5px; }}\n"
            f"QComboBox::drop-down {{ border: none; width: 16px; background: transparent; }}\n"
            f"QComboBox::down-arrow {{ image: url({(_ICONES / 'down.svg').as_posix()}); width: 9px; height: 9px; }}")
        return c

    def mostrar(self, guids, sessao, historico, unidade=None) -> bool:
        self.gravar_pendente()
        self._ctx = (tuple(guids), sessao, historico, unidade)
        return self._carregar()

    def limpar(self) -> None:
        self.gravar_pendente()
        self.descartar()

    def descartar(self) -> None:
        """Esquece as peças sem gravar (troca de projeto)."""
        self._ctx = None
        self.topo.hide()
        self.topo_mudou.emit(False)
        self.hide()

    def gravar_pendente(self, reverter=True) -> bool:
        """False se o motor recusou. Sem `reverter`, o texto recusado fica no campo, com a frase do erro."""
        ok = all([self._gravar(n) for n in self.campos])
        if reverter:
            self.reverter()
        return ok

    def reverter(self) -> None:
        for nome, ed in self.campos.items():
            if ed.text() != self._base.get(nome, ""):
                ed.setText(self._base[nome])
                if nome != "altura":
                    ed.setCursorPosition(0)

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and ev.key() == Qt.Key.Key_Escape:
            nome = next(n for n, ed in self.campos.items() if ed is obj)
            if obj.text() != self._base.get(nome, "") or not self.lbl_erro.isHidden():
                if ev.type() == QEvent.Type.KeyPress:
                    obj.setText(self._base.get(nome, ""))
                    if nome != "altura":
                        obj.setCursorPosition(0)
                    self.lbl_erro.hide()
                    self._marcar_erro(obj, False)
                ev.accept()  # o Esc é do campo, não do atalho da janela
                return True
        return super().eventFilter(obj, ev)

    def _carregar(self) -> bool:
        guids, sessao, historico, unidade = self._ctx
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        try:
            with sessao.ler(espera=0.5) as f:
                lido = PE.ler(f, historico, guids)
                opcoes = {n: self._opcoes(f, n, guids, lido[n]) for n in self.combos if n in lido}
                topo = self._ler_topo(f, historico, guids, lido.get("deslocamento")) if "altura" in lido else None
                juntar = self._ler_juntar(f, historico, guids) if lido else None
        except (PE.PropriedadeInvalida, ModeloOcupado):
            lido, opcoes, topo, juntar = {}, {}, None, None
        antes, self._ocupado = self._ocupado, True  # esconder campo com foco dispara editingFinished
        self.lbl_erro.hide()
        for nome, (row, rot, ed, uni, nota) in self._linhas.items():
            c = lido.get(nome)
            fora = {"tipo": (rot, uni), "nivel": (uni,)}.get(nome, ())  # não estão no layout
            row.setVisible(c is not None)
            for w in (rot, ed, uni, nota):
                w.setVisible(c is not None and w not in fora)
            if nome in self.combos:
                if c is not None:
                    self._encher(nome, c, *opcoes[nome])
                    nota.setText("" if not c.motivo else self._motivo(c.motivo))
                    nota.setVisible(bool(nota.text()))
                continue
            self._marcar_erro(ed, False)
            texto = ""
            if c is not None and c.valor is not PE.VARIOS and c.valor is not None:
                texto = unidades.numero(c.valor / mpu, simbolo, casas) if nome == "altura" else c.valor
            ed.setText(texto)
            if nome != "altura":
                ed.setCursorPosition(0)
            self._base[nome] = ed.text()
            if c is None:
                continue
            do_tipo = c.motivo == "do tipo"
            ph = self.tr("vários") if c.valor is PE.VARIOS else (self.tr("—") if nome in ("descricao", "observacoes") else "")
            ed.setPlaceholderText(ph)
            ed.setReadOnly(not c.editavel)
            ed.setToolTip(c.motivo if do_tipo or not c.motivo else self._motivo(c.motivo))
            uni.setText(" ".join(filter(None, (simbolo if nome == "altura" else "", self.tr("do tipo") if do_tipo else ""))))
            uni.setVisible(bool(uni.text()))
            nota.setText("" if do_tipo or not c.motivo else self._motivo(c.motivo))
            nota.setVisible(bool(nota.text()))
        self._topo_lido = topo
        self._mostrar_topo(topo)
        self._estado_juntar = juntar
        self._row_juntar.setVisible(juntar is not None)
        self.ck_juntar.setVisible(juntar is not None)
        if juntar is not None:
            self.ck_juntar.setTristate(juntar == Qt.CheckState.PartiallyChecked)
            self.ck_juntar.setCheckState(juntar)
        tem_tipo = "tipo" in lido and self.combos["tipo"].currentData() is not None
        self.btn_editar_tipo.setEnabled(tem_tipo)
        for b in self.botoes_tipo:
            b.setEnabled(tem_tipo)
        nomes = set(lido) & set(self._linhas)
        self._div_ident.setVisible(
            bool(nomes & {"nivel", "altura"}) and (bool(nomes & {"nome", "descricao", "observacoes"}) or juntar is not None)
        )
        self.topo.setVisible("tipo" in nomes)
        self.topo_mudou.emit("tipo" in nomes)
        self.setVisible(bool(nomes - {"tipo"}))
        self._ocupado = antes
        return bool(nomes)

    def _ler_topo(self, f, historico, guids, base):
        """(nível do topo preso ou None, [(nome, guid)] acima da base, dá para trocar) de UMA parede; None: não é."""
        if len(guids) != 1:  # várias paredes: segue só a altura fixa
            return None
        try:
            w = f.by_guid(guids[0])
            if not w.is_a("IfcWall"):
                return None
            editavel = PA._analisar(f, guids[0], permitir_abertura=True)[0] is None  # porta e janela não travam o modo
            niveis = N.ler_niveis(f)
            r = historico._lat.obter("paredes", codificar_guid_id(guids[0]))
            alvo = r["topo_nivel"] if PA.registro_ok(r) else None
            alvo = alvo if any(n.guid == alvo for n in niveis) else None
            nivel = ifcopenshell.util.element.get_container(w).GlobalId
            z = next(n.cota for n in niveis if n.guid == nivel) + base.valor * PA._k(f)
        except (AttributeError, RuntimeError, TypeError, ValueError, StopIteration, EstadoProjetoInvalido):
            return None
        return alvo, [(n.nome or "", n.guid) for n in niveis if n.cota > z or n.guid == alvo], editavel

    def _mostrar_topo(self, topo) -> None:
        _row, rot, ed, uni, nota = self._linhas["altura"]
        alvo, acima, editavel = topo or (None, [], False)
        self.cmb_modo.setVisible(topo is not None)
        self.cmb_ate.setVisible(alvo is not None)
        if topo is None:
            return
        self.cmb_modo.setCurrentIndex(int(alvo is not None))
        self.cmb_modo.model().item(1).setEnabled(bool(acima))
        self.cmb_ate.clear()
        for nome, guid in acima:
            self.cmb_ate.addItem(nome, guid)
        self.cmb_ate.setCurrentIndex(self.cmb_ate.findData(alvo))
        dica = "" if editavel else self.tr("Forma travada: o modo não troca aqui.")
        dica = dica or ("" if acima else self.tr("Não há nível acima."))
        for c in (self.cmb_modo, self.cmb_ate):
            c.setEnabled(editavel)
            c.setToolTip(dica)
        if alvo is not None:  # o nível manda na altura: sem campo de valor
            ed.hide()
            uni.hide()
            nota.hide()
        _row.updateGeometry()
        self.updateGeometry()

    def _topo(self, **kw) -> None:
        if self._ocupado or self._ctx is None:
            return
        guids, sessao, historico, _ = self._ctx
        if not self.gravar_pendente(reverter=False):  # texto recusado fica no campo, com o erro
            return self._mostrar_topo(self._topo_lido)  # as listas voltam ao gravado
        try:
            r = PA.mudar(sessao, historico, guids[0], **kw)
        except ModeloOcupado:
            self._carregar()
            return self._erro("altura", self.tr("Modelo ocupado, tente de novo."))
        except PA.ParedeInvalida as e:
            self._carregar()
            return self._erro("altura", self.tr("A porta ou janela não cabe nessa altura.") if "porta ou janela" in str(e)
                              else self.tr("Não foi possível prender o topo neste nível."))
        self._carregar()
        if r is not None:
            self.editou.emit(r)

    def _ler_juntar(self, f, historico, guids):
        """Marcado: todas juntam nas pontas e no meio; desmarcado: nenhuma; meio-termo: misto. None: há o que não é parede."""
        try:
            if not all(f.by_guid(g).is_a("IfcWall") for g in guids):
                return None
        except RuntimeError:
            return None
        v = {b for g in guids for b in juncoes.bloqueios(historico._lat, g).values()}
        if len(v) > 1:
            return Qt.CheckState.PartiallyChecked
        return Qt.CheckState.Unchecked if v == {True} else Qt.CheckState.Checked

    def _juntar(self) -> None:
        if self._ocupado or self._ctx is None:
            return
        guids, sessao, historico, _ = self._ctx
        ligar = self._estado_juntar != Qt.CheckState.Checked  # misto ou desligado: liga
        if not self.gravar_pendente(reverter=False):  # texto recusado e erro ficam; a caixa volta ao gravado
            return self.ck_juntar.setCheckState(self._estado_juntar)
        try:
            r = juncoes.juntar_paredes(sessao, historico, list(guids), ligar)
        except (ModeloOcupado, PA.ParedeInvalida):
            self._carregar()
            return self._erro("altura", self.tr("Não foi possível mudar a junção. Tente de novo."))
        self._carregar()
        if r is not None:
            self.editou.emit(r)

    def _opcoes(self, f, nome, guids, campo):
        """([(texto, guid)], tipos de fábrica a oferecer)."""
        fabricas = []
        if nome == "nivel":
            try:
                itens = [(n.nome or "", n.guid) for n in N.ler_niveis(f)]
            except N.NivelInvalido:
                itens = []
        else:
            cl = PE._classe(f.by_guid(guids[0]))
            if cl in ("porta", "janela"):  # tipo sem medida não entra
                tipos = ES.listar_tipos(f, cl)
                itens = [(t.nome, t.guid) for t in tipos if t.editavel]
                if len(guids) == 1 and campo.editavel:  # shortcut: várias peças não criam tipo (seriam dois passos)
                    usados = {(t.nome or "").strip() for t in tipos}
                    fabricas = [x for x in (ES.FABRICA_PORTAS if cl == "porta" else ES.FABRICA_JANELAS) if x[0] not in usados]
            else:
                itens = [(t.nome, t.guid) for t in TP.listar(f) if t.classe == cl]
        atual = campo.valor
        if atual not in (None, PE.VARIOS) and all(g != atual for _t, g in itens):
            itens.append((getattr(f.by_guid(atual), "Name", None) or "", atual))
        return itens, fabricas

    def _encher(self, nome, campo, itens, fabricas) -> None:
        c = self.combos[nome]
        c.clear()
        for texto, guid in itens:
            c.addItem(texto, guid)
        if nome == "tipo":
            self._fabrica = {len(itens) + i: x for i, x in enumerate(fabricas)}
            c.addItems([x[0] for x in fabricas])
        c.setPlaceholderText(self.tr("vários") if campo.valor is PE.VARIOS else "")
        c.setCurrentIndex(c.findData(campo.valor) if campo.valor not in (None, PE.VARIOS) else -1)
        self._base[nome] = c.currentIndex()
        c.setEnabled(campo.editavel)
        c.setToolTip(self._motivo(campo.motivo) if campo.motivo else "")

    def _motivo(self, motivo) -> str:
        if motivo.startswith("topo preso"):
            return self.tr("Topo preso ao nível de cima: solte o topo para editar a altura.")
        if motivo == "é o da parede":
            return self.tr("O nível é o da parede.")
        if motivo == ES.PROPRIO:
            return self.tr("Peça com desenho próprio: o tipo não troca aqui.")
        return self.tr("Esta peça está travada: a medida não edita aqui.")

    def _frase(self, nome, valor, erro) -> str:
        """Erro do motor em frase para a tela; o texto cru não aparece."""
        simbolo, mpu, casas = self._ctx[3] or ("m", 1.0, 2)
        def medida(metros):
            return f"{unidades.numero(metros / mpu, simbolo, casas)} {simbolo}"
        if nome == "nome":
            return self.tr("O nome precisa ter de 1 a 255 caracteres, sem quebra de linha.")
        if nome == "altura" and not 0 < valor <= 100:  # mesma faixa de PE._valor
            return self.tr("A altura precisa ser maior que zero e no máximo {0}.").format(medida(100))
        if "não cabem lado a lado" in erro:
            return self.tr("As portas e janelas não cabem lado a lado na parede.")
        if "baixa demais" in erro:
            return self.tr("Com essa troca a parede fica baixa demais para porta ou janela (mínimo {0}).").format(
                medida(ES.ALTURA_LIM[0])) if nome in self.combos else self.tr("Com essa altura a parede fica baixa demais para porta ou janela (mínimo {0}).").format(
                medida(ES.ALTURA_LIM[0]))
        if "some na unidade" in erro and nome == "altura":
            return self.tr("A altura é pequena demais para a unidade deste arquivo.")
        if "não encontrado" in erro:
            return self.tr("A peça não existe mais.")
        return self.tr("Não foi possível aplicar este valor nas peças selecionadas.")

    def _perguntar(self, problemas) -> bool:
        return DialogoAjuste(problemas, self).exec() == QDialog.DialogCode.Accepted

    def _erro(self, nome, texto) -> None:
        if self.lbl_erro.parentWidget() and self.lbl_erro.parentWidget().layout():
            self.lbl_erro.parentWidget().layout().removeWidget(self.lbl_erro)
        alvo = self.topo if nome == "tipo" else self._linhas[nome][0]
        alvo.layout().addWidget(self.lbl_erro)
        self.lbl_erro.setText(texto)
        self.lbl_erro.show()
        if nome in self.campos:
            self._marcar_erro(self.campos[nome], True)

    def _gravar(self, nome) -> bool:
        ed = self.campos[nome]
        texto = ed.text()
        if self._ocupado or self._ctx is None or ed.isReadOnly() or texto == self._base.get(nome, ""):
            return True
        simbolo, mpu, _ = self._ctx[3] or ("m", 1.0, 2)
        valor = texto
        if nome == "altura":
            try:
                valor = unidades.ler_comprimento(texto, simbolo) * mpu
            except ValueError:
                self._erro(nome, self.tr("Digite um número, por exemplo {0}.").format(unidades.numero(2.8 / mpu, simbolo, 2 if simbolo == "m" else 0)))
                return False
        return self._aplicar(nome, valor, lambda: ed.setText(self._base[nome]))

    def _escolher(self, nome, indice) -> None:
        if self._ocupado or self._ctx is None or indice == self._base.get(nome):
            return
        c = self.combos[nome]
        valor = self._fabrica.get(indice) if nome == "tipo" else None
        valor = valor or c.itemData(indice)  # antes de gravar o pendente, que recarrega a lista

        def voltar():
            c.setCurrentIndex(self._base[nome])
        if not self.gravar_pendente(reverter=False):  # texto recusado fica no campo, com o erro
            voltar()
        elif not self._aplicar(nome, valor, voltar):
            voltar()

    def _mudar(self, nome, valor):
        guids, sessao, historico, _ = self._ctx
        if isinstance(valor, tuple):  # tipo de fábrica: cria no projeto e troca, num passo só
            return ES.mudar(sessao, historico, guids[0], fabrica=valor)
        try:
            return PE.mudar(sessao, historico, guids, **{nome: valor})
        except PE.PrecisaContinuar as e:
            if not self.confirmar(e.problemas):
                return _CANCELOU
            return PE.mudar(sessao, historico, guids, continuar=True, **{nome: valor})

    def _aplicar(self, nome, valor, voltar) -> bool:
        self._ocupado = True  # a janela de pergunta rouba o foco: não gravar de novo
        try:
            r = self._mudar(nome, valor)
        except (PE.PropriedadeInvalida, ES.EsquadriaInvalida) as e:
            self._erro(nome, self._frase(nome, valor, str(e)))
            return False
        except ModeloOcupado:
            self._erro(nome, self.tr("Modelo ocupado, tente de novo."))
            return False
        finally:
            self._ocupado = False
        if r is _CANCELOU:
            voltar()
            return True
        self._carregar()
        if r is not None:
            self.editou.emit(r)  # por último: a janela recarrega o painel
        return True
