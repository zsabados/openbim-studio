# SPDX-License-Identifier: AGPL-3.0-or-later
"""Campos da vista no painel Ajustes, sem peça selecionada (F2-S13-V04): nome, escala e, no corte, profundidade.
Na planta, altura do corte e fundo (V09).
Na vista 3D salva (V11): nome e o botão de regravar o ângulo."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from openbim_app import registro, unidades, vistas_ifc, vistas_painel
from openbim_app.painel_campos import PainelCampos
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

def _ler_faixa(f, gid):
    from openbim_app.planta2d import leve  # tardio: a janela abre sem planta2d
    return leve.ler_faixa(f, gid)


_ESCALAS = ("1:20", "1:25", "1:50", "1:75", "1:100", "1:200", "1:500")


class PainelVista(QWidget):
    editou = Signal(object)  # o Resumo do passo gravado
    atualizar_3d = Signal(str)  # gid: quem sabe o ângulo atual é a janela

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gid, self._ctx, self._base, self._ocupado = None, None, {}, False
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(2)
        grupo = QLabel(self.tr("Vista"), self)
        grupo.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {TOKENS['text-secondary']};")
        v.addWidget(grupo)
        g = QGridLayout()
        g.setSpacing(2)
        g.setColumnMinimumWidth(0, 88)
        g.setColumnStretch(1, 1)
        v.addLayout(g)

        def linha(i, texto, campo):
            rotulo = QLabel(texto, self)
            rotulo.setStyleSheet(f"color: {TOKENS['text-secondary']}")
            rotulo.setBuddy(campo)
            campo.setAccessibleName(texto)
            g.addWidget(rotulo, i, 0)
            g.addWidget(campo, i, 1)
            return rotulo, campo

        self.edt_nome = linha(0, self.tr("Nome"), QLineEdit(self))[1]
        self._l_pav, self.lbl_pavimento = linha(1, self.tr("Pavimento"), QLabel(self))
        self._l_escala, self.cmb_escala = linha(2, self.tr("Escala"), PainelCampos._combo(self))
        self._l_prof, self.edt_profundidade = linha(3, self.tr("Profundidade"), QLineEdit(self))
        self.lbl_unidade = QLabel(self)
        self.lbl_unidade.setStyleSheet(f"color: {TOKENS['text-muted']}")
        g.addWidget(self.lbl_unidade, 3, 2)
        self._l_corte, self.edt_corte = linha(4, self.tr("Altura do corte"), QLineEdit(self))
        self._l_fundo, self.edt_fundo = linha(5, self.tr("Fundo"), QLineEdit(self))
        self.edt_fundo.setPlaceholderText(self.tr("sem limite"))
        self._unidades_faixa = QLabel(self), QLabel(self)
        for i, rotulo in enumerate(self._unidades_faixa, 4):
            rotulo.setStyleSheet(f"color: {TOKENS['text-muted']}")
            g.addWidget(rotulo, i, 2)
        self.btn_atualizar_3d = QPushButton(self.tr("Atualizar com o ângulo atual"), self)
        self.btn_atualizar_3d.clicked.connect(lambda: self.atualizar_3d.emit(self.gid))
        v.addWidget(self.btn_atualizar_3d, 0, Qt.AlignmentFlag.AlignLeft)
        self.lbl_nota, self.lbl_erro = QLabel(self), QLabel(self)
        for rotulo, cor in ((self.lbl_nota, "text-muted"), (self.lbl_erro, "danger")):
            rotulo.setWordWrap(True)
            rotulo.setStyleSheet(f"color: {TOKENS[cor]}")
            v.addWidget(rotulo)
        self.campos = {"nome": self.edt_nome, "profundidade": self.edt_profundidade,
                       "corte": self.edt_corte, "fundo": self.edt_fundo}
        for nome, ed in self.campos.items():
            ed.setAlignment(Qt.AlignmentFlag.AlignRight)
            ed.installEventFilter(self)
            ed.editingFinished.connect(lambda n=nome: self._gravar(n))
        self.cmb_escala.activated.connect(self._escolher_escala)
        self.hide()

    def mostrar(self, gid, sessao, historico, editavel, unidade=None, na_3d=False):
        """(nome, tipo) da vista, ou None se ela não existe. ModeloOcupado sobe para quem chamou."""
        if gid != self.gid:  # o que estava digitado é da vista anterior
            self.gravar_pendente()
        pendentes = {n: e.text() for n, e in self.campos.items() if gid == self.gid and e.text() != self._base.get(n, "")}
        with sessao.ler(espera=0) as f:
            try:
                vista = vistas_ifc.ler_vista(f, gid)
            except KeyError:
                return None
            contido = f.by_guid(gid).ContainedInStructure
            pavimento = contido[0].RelatingStructure.Name if contido else None
            try:
                quadro = vistas_ifc.ler_quadro(f, gid) if vista["tipo"] == "CORTE" else None
            except ValueError:  # corte sem volume (IFC de fora)
                quadro = None
            try:
                faixa = _ler_faixa(f, gid) if vista["tipo"] == "PLANTA" else None
            except Exception:  # CutHeight estragado (IFC de fora): sem campos
                faixa = None
        novo = gid != self.gid
        self.gid, self._ctx = gid, (sessao, historico, editavel, unidade)
        antes, self._ocupado = self._ocupado, True  # esconder campo com foco dispara editingFinished
        if novo:
            self.lbl_erro.hide()
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        planta = vista["tipo"] in ("PLANTA", "FORRO")
        textos = {"nome": vistas_painel._nome(vista),
                  "profundidade": unidades.numero(quadro.profundidade / mpu, simbolo, casas) if quadro else ""}
        for nome, valor in zip(("corte", "fundo"), faixa or (None, None)):
            textos[nome] = "" if valor is None else unidades.numero(valor / mpu, simbolo, casas)
        for nome, ed in self.campos.items():
            self._base[nome] = textos[nome]
            ed.setText(pendentes.get(nome, textos[nome]))
            ed.setEnabled(editavel)
        self.edt_profundidade.setReadOnly(bool(quadro) and not quadro.vertical)
        for w in (self._l_prof, self.edt_profundidade, self.lbl_unidade):
            w.setVisible(quadro is not None)
        for w in (self._l_corte, self.edt_corte, self._l_fundo, self.edt_fundo, *self._unidades_faixa):
            w.setVisible(faixa is not None)
        for w in self._unidades_faixa:
            w.setText(simbolo)
        for w in (self._l_pav, self.lbl_pavimento):
            w.setVisible(planta and pavimento is not None)
        self.lbl_pavimento.setText(pavimento or "")
        self.lbl_unidade.setText(simbolo)
        c, escala = self.cmb_escala, vista["escala"]
        c.clear()
        c.addItems(_ESCALAS if escala in (None, *_ESCALAS) else (escala, *_ESCALAS))
        c.setCurrentIndex(c.findText(escala) if escala else -1)
        self._base["escala"] = c.currentText()
        c.setEnabled(editavel)
        tres_d = vista["tipo"] == "3D"
        for w in (self._l_escala, c):
            w.setVisible(not tres_d)
        sem_lugar = tres_d and vista["origem"] is None  # só IFC de fora
        self.btn_atualizar_3d.setVisible(tres_d)
        self.btn_atualizar_3d.setEnabled(editavel and na_3d and not sem_lugar)
        nota = "" if quadro is None or quadro.vertical else self.tr("Corte de outro programa: só dá para ver.")
        self.lbl_nota.setText(self.tr("Vista sem posição, de outro programa: não dá para abrir.") if sem_lugar else nota)
        self.lbl_nota.setVisible(bool(self.lbl_nota.text()))
        self.show()
        self._ocupado = antes
        return textos["nome"], vista["tipo"]

    def limpar(self) -> None:
        self.gravar_pendente()
        self.descartar()

    def descartar(self) -> None:
        """Esquece a vista sem gravar."""
        antes, self._ocupado = self._ocupado, True
        self.gid, self._ctx = None, None
        self.lbl_erro.hide()
        self.hide()
        self._ocupado = antes

    def gravar_pendente(self, reverter=True) -> bool:
        """False se o motor recusou. Sem `reverter`, o texto recusado fica no campo, com a frase do erro."""
        ok = all([self._gravar(n) for n in self.campos])
        if reverter:
            self.reverter()
        return ok

    def reverter(self) -> None:
        for nome, ed in self.campos.items():
            if ed.text() != self._base.get(nome, ""):
                ed.setText(self._base.get(nome, ""))

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and ev.key() == Qt.Key.Key_Escape:
            base = self._base.get(next(n for n, e in self.campos.items() if e is obj), "")
            if obj.text() != base or not self.lbl_erro.isHidden():
                if ev.type() == QEvent.Type.KeyPress:
                    obj.setText(base)
                    self.lbl_erro.hide()
                ev.accept()  # o Esc é do campo, não do atalho da janela
                return True
        return super().eventFilter(obj, ev)

    def _erro(self, texto) -> bool:
        self.lbl_erro.setText(texto)
        self.lbl_erro.show()
        return False

    def _gravar(self, nome) -> bool:
        ed = self.campos[nome]
        if self._ocupado or self._ctx is None or ed.isReadOnly() or not ed.isEnabledTo(self) or ed.text() == self._base.get(nome, ""):
            return True
        if nome == "nome":
            return self._gravar_nome(ed.text().strip())
        simbolo, mpu, casas = self._ctx[3] or ("m", 1.0, 2)
        if nome == "fundo" and not ed.text().strip():
            if not self._base[nome]:
                ed.clear()
                self.lbl_erro.hide()
                return True
            return self._gravar_faixa(nome, None)
        try:
            valor = unidades.ler_comprimento(ed.text(), simbolo)
        except ValueError:
            return self._erro(self.tr("Digite um número, por exemplo {0}.").format(unidades.numero(4 / mpu, simbolo, casas)))
        if unidades.numero(valor, simbolo, casas) == self._base[nome]:  # "4" é o "4,00" que já está
            ed.setText(self._base[nome])
            self.lbl_erro.hide()
            return True
        if nome != "profundidade":
            return self._gravar_faixa(nome, valor * mpu)
        if not 0 < valor * mpu < float("inf"):
            return self._erro(self.tr("A profundidade precisa ser maior que zero."))
        gid = self.gid
        return self._passo("profundidade", "Mudar profundidade do corte",
                           lambda f: vistas_ifc.mudar_profundidade(f, gid, valor * mpu))

    def _gravar_faixa(self, nome, valor) -> bool:
        gid = self.gid

        def passo(f):
            corte, fundo = _ler_faixa(f, gid)
            corte, fundo = (valor, fundo) if nome == "corte" else (corte, valor)
            if not 0 < corte < float("inf") or (fundo is not None and not float("-inf") < fundo < corte):
                raise _Faixa
            if nome == "corte" and fundo is None:  # nao apaga BottomHeight ilegivel, de fora
                vistas_ifc._gravar_props(f, f.by_guid(gid), "OBIM_View", {"CutHeight": ("IfcReal", corte)})
            else:
                vistas_ifc.mudar_faixa(f, gid, corte, fundo)
        return self._passo(nome, "Mudar faixa da vista", passo)

    def _gravar_nome(self, novo) -> bool:
        if novo == self._base["nome"]:
            self.edt_nome.setText(novo)
            return True
        if not novo:
            return self._erro(self.tr("Dê um nome à vista."))

        gid = self.gid

        def passo(f):
            if any(v["gid"] != gid and vistas_painel._nome(v).strip().casefold() == novo.casefold()
                   for v in vistas_ifc.listar_vistas(f)):
                raise _Repetido
            vistas_ifc.renomear_vista(f, gid, novo)
        return self._passo("nome", "Renomear vista", passo)

    def _escolher_escala(self, indice) -> None:
        escala = self.cmb_escala.itemText(indice)  # antes de gravar o pendente, que recarrega a lista
        if self._ocupado or self._ctx is None or escala == self._base["escala"]:
            return
        gid = self.gid
        if not (self.gravar_pendente(reverter=False)
                and self._passo("escala", "Mudar escala da vista", lambda f: vistas_ifc.mudar_escala(f, gid, escala))):
            self.cmb_escala.setCurrentIndex(self.cmb_escala.findText(self._base["escala"]))

    def _passo(self, campo, rotulo, mudar) -> bool:
        """Um passo de desfazer. O campo recusado fica como está, com a frase do erro."""
        sessao, historico, *_ = self._ctx
        try:
            with sessao.escrever(espera=0.2) as esc, historico.transacao(esc, rotulo=rotulo) as t:
                mudar(t.ifc)
        except ModeloOcupado:
            return self._erro(self.tr("Modelo ocupado, tente de novo."))
        except _Faixa:
            return self._erro(self.tr("O corte precisa ser maior que zero e ficar acima do fundo."))
        except _Repetido:
            return self._erro(self.tr("Já existe uma vista com este nome."))
        except Exception as exc:
            registro.log.warning("Falha ao mudar a vista: %s", exc)
            return self._erro(self.tr("Não foi possível alterar esta vista."))
        self.lbl_erro.hide()
        # o gravado vira a base antes do aviso, que relê o painel
        self._base[campo] = self.cmb_escala.currentText() if campo == "escala" else self.campos[campo].text()
        self.editou.emit(t.resumo)
        return True


class _Repetido(ValueError):
    pass


class _Faixa(ValueError):
    pass
