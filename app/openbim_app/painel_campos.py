# SPDX-License-Identifier: AGPL-3.0-or-later
"""Campos editáveis de uma ou várias peças no painel Propriedades (F2-S10-F): altura e textos."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout, QWidget

from openbim_app import propriedades_edicao as PE, unidades
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS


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
        aviso = QLabel(self.tr("Para aplicar, o programa precisa ajustar estas peças:"), self)
        v.addWidget(aviso)
        v.addWidget(self.lista)
        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(self.btn_cancelar)
        h.addWidget(self.btn_continuar)
        v.addLayout(h)
        self.resize(420, 240)


class PainelCampos(QWidget):
    editou = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ctx, self._base, self._ocupado = None, {}, False
        self.confirmar = self._perguntar
        self.campos, self._linhas = {}, {}
        self.lbl_erro = QLabel(self)
        self.lbl_erro.setWordWrap(True)
        self.lbl_erro.setStyleSheet(f"color: {TOKENS['danger']}")
        self.lbl_erro.hide()
        self._grade = g = QGridLayout(self)
        g.setContentsMargins(0, 4, 0, 4)
        g.setSpacing(2)
        g.setColumnMinimumWidth(0, 88)
        g.setColumnStretch(1, 1)
        rotulos = {"altura": self.tr("Altura"), "nome": self.tr("Nome"),
                   "descricao": self.tr("Descrição"), "observacoes": self.tr("Observações")}
        for i, (nome, texto) in enumerate(rotulos.items()):  # 3 linhas por campo: campo, motivo, erro
            rot, ed, uni, nota = QLabel(texto, self), QLineEdit(self), QLabel(self), QLabel(self)
            rot.setStyleSheet(f"color: {TOKENS['text-secondary']}")
            uni.setStyleSheet(f"color: {TOKENS['text-muted']}")
            nota.setStyleSheet(f"color: {TOKENS['text-muted']}")
            nota.setWordWrap(True)
            rot.setBuddy(ed)
            ed.setAccessibleName(texto)
            ed.setAlignment(Qt.AlignmentFlag.AlignRight)
            ed.installEventFilter(self)
            ed.editingFinished.connect(lambda n=nome: self._gravar(n))
            g.addWidget(rot, 3 * i, 0)
            g.addWidget(ed, 3 * i, 1)
            g.addWidget(uni, 3 * i, 2)
            g.addWidget(nota, 3 * i + 1, 0, 1, 3)
            self.campos[nome], self._linhas[nome] = ed, (rot, ed, uni, nota, i)
        self.hide()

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
        self.hide()

    def gravar_pendente(self) -> None:
        for nome, ed in self.campos.items():
            self._gravar(nome)
            if ed.text() != self._base.get(nome, ""):  # recusado: não tenta de novo mais tarde
                ed.setText(self._base.get(nome, ""))

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and ev.key() == Qt.Key.Key_Escape:
            nome = next(n for n, ed in self.campos.items() if ed is obj)
            if obj.text() != self._base.get(nome, "") or not self.lbl_erro.isHidden():
                if ev.type() == QEvent.Type.KeyPress:
                    obj.setText(self._base.get(nome, ""))
                    self.lbl_erro.hide()
                ev.accept()  # o Esc é do campo, não do atalho da janela
                return True
        return super().eventFilter(obj, ev)

    def _carregar(self) -> bool:
        guids, sessao, historico, unidade = self._ctx
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        try:
            with sessao.ler(espera=0.5) as f:
                lido = PE.ler(f, historico, guids)
        except (PE.PropriedadeInvalida, ModeloOcupado):
            lido = {}
        antes, self._ocupado = self._ocupado, True  # esconder campo com foco dispara editingFinished
        self.lbl_erro.hide()
        for nome, (rot, ed, uni, nota, _i) in self._linhas.items():
            c = lido.get(nome)
            for w in (rot, ed, uni, nota):
                w.setVisible(c is not None)
            texto = ""
            if c is not None and c.valor is not PE.VARIOS and c.valor is not None:
                texto = unidades.numero(c.valor / mpu, simbolo, casas) if nome == "altura" else c.valor
            ed.setText(texto)
            self._base[nome] = ed.text()
            if c is None:
                continue
            do_tipo = c.motivo == "do tipo"
            ed.setPlaceholderText(self.tr("vários") if c.valor is PE.VARIOS else "")
            ed.setReadOnly(not c.editavel)
            ed.setToolTip(c.motivo)
            uni.setText(" ".join(filter(None, (simbolo if nome == "altura" else "", self.tr("do tipo") if do_tipo else ""))))
            nota.setText("" if do_tipo else c.motivo)
            nota.setVisible(bool(nota.text()))
        self.setVisible(bool(set(lido) & set(self.campos)))
        self._ocupado = antes
        return bool(set(lido) & set(self.campos))

    def _perguntar(self, problemas) -> bool:
        return DialogoAjuste(problemas, self).exec() == QDialog.DialogCode.Accepted

    def _erro(self, nome, texto) -> None:
        self._grade.addWidget(self.lbl_erro, 3 * self._linhas[nome][4] + 2, 0, 1, 3)  # logo abaixo do campo
        self.lbl_erro.setText(texto)
        self.lbl_erro.show()

    def _gravar(self, nome) -> None:
        ed = self.campos[nome]
        texto = ed.text()
        if self._ocupado or self._ctx is None or ed.isReadOnly() or texto == self._base.get(nome, ""):
            return
        guids, sessao, historico, unidade = self._ctx
        simbolo, mpu, _ = unidade or ("m", 1.0, 2)
        valor = texto
        if nome == "altura":
            try:
                valor = unidades.ler_comprimento(texto, simbolo) * mpu
            except ValueError:
                self._erro(nome, self.tr("Número inválido."))
                return
        self._ocupado = True  # a janela de pergunta rouba o foco: não gravar de novo
        try:
            try:
                r = PE.mudar(sessao, historico, guids, **{nome: valor})
            except PE.PrecisaContinuar as e:
                if not self.confirmar(e.problemas):
                    ed.setText(self._base[nome])
                    return
                r = PE.mudar(sessao, historico, guids, continuar=True, **{nome: valor})
        except PE.PropriedadeInvalida as e:
            self._erro(nome, str(e))
            return
        except ModeloOcupado:
            self._erro(nome, self.tr("Modelo ocupado, tente de novo."))
            return
        finally:
            self._ocupado = False
        self._carregar()
        if r is not None:
            self.editou.emit(r)  # por último: a janela recarrega o painel
