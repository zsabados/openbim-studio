# SPDX-License-Identifier: AGPL-3.0-or-later
"""Nome e cota do nível clicado, no painel Ajustes (F2-S13-V05); quem grava e pergunta é a janela Níveis, sem abrir."""
import ifcopenshell.util.unit as ifc_unit
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from openbim_app import niveis, registro, unidades
from openbim_app.dialogo_niveis import COTA, NOME, DialogoNiveis
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS


class PainelNivel(QWidget):
    editou = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gid, self._ctx, self._base, self._ocupado = None, None, {}, False
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(2)
        grupo = QLabel(self.tr("Nível"), self)
        grupo.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {TOKENS['text-secondary']};")
        v.addWidget(grupo)
        g = QGridLayout()
        g.setSpacing(2)
        g.setColumnMinimumWidth(0, 88)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        self.edt_nome, self.edt_cota = QLineEdit(self), QLineEdit(self)
        self.campos = {"nome": self.edt_nome, "cota": self.edt_cota}
        for i, (nome, texto) in enumerate((("nome", self.tr("Nome")), ("cota", self.tr("Cota")))):
            rotulo, ed = QLabel(texto, self), self.campos[nome]
            rotulo.setStyleSheet(f"color: {TOKENS['text-secondary']}")
            rotulo.setBuddy(ed)
            ed.setAccessibleName(texto)
            ed.setAlignment(Qt.AlignmentFlag.AlignRight)
            ed.installEventFilter(self)
            ed.editingFinished.connect(lambda n=nome: self._gravar(n))
            g.addWidget(rotulo, i, 0)
            g.addWidget(ed, i, 1)
        self.lbl_unidade, self.lbl_erro = QLabel(self), QLabel(self)
        self.lbl_unidade.setStyleSheet(f"color: {TOKENS['text-muted']}")
        g.addWidget(self.lbl_unidade, 1, 2)
        self.lbl_erro.setWordWrap(True)
        self.lbl_erro.setStyleSheet(f"color: {TOKENS['danger']}")
        v.addWidget(self.lbl_erro)
        self.hide()

    def mostrar(self, gid, sessao, historico, editavel, unidade=None) -> None:
        """Mostra o painel se `gid` é um nível que a janela Níveis aceita; senão esconde."""
        if gid != self.gid:  # o que estava digitado é do nível anterior
            self.gravar_pendente()
        pendentes = {n: e.text() for n, e in self.campos.items() if gid == self.gid and e.text() != self._base.get(n, "")}
        simbolo, mpu, _ = unidade or ("m", 1.0, 2)
        try:
            with sessao.ler(espera=0) as f:
                escala, todos = ifc_unit.calculate_unit_scale(f), niveis.ler_niveis(f)
        except ModeloOcupado:
            if gid != self.gid:
                self.descartar()
            return
        except niveis.NivelInvalido:  # arquivo que a janela Níveis recusa: fica só a ficha
            return self.descartar()
        nivel = next((n for n in todos if n.guid == gid), None)
        if nivel is None:
            return self.descartar()
        if gid != self.gid:
            self.lbl_erro.hide()
        self.gid, self._ctx = gid, (sessao, historico, simbolo, mpu)
        antes, self._ocupado = self._ocupado, True
        for campo, texto in (("nome", nivel.nome or ""), ("cota", self._cota(nivel.cota * escala / mpu, simbolo))):
            ed = self.campos[campo]
            self._base[campo] = texto
            ed.setText(pendentes.get(campo, texto))
            ed.setEnabled(editavel)
        self.lbl_unidade.setText(simbolo)
        self.show()
        self._ocupado = antes

    @staticmethod
    def _cota(v, simbolo) -> str:  # com sinal, como na janela Níveis
        t = unidades.numero(v, simbolo)
        return "+" + t if not t.startswith("-") and t.strip("0,") else t

    def limpar(self) -> None:
        self.gravar_pendente()
        self.descartar()

    def descartar(self) -> None:
        """Esquece o nível sem gravar."""
        antes, self._ocupado = self._ocupado, True  # esconder campo com foco dispara editingFinished
        self.gid, self._ctx = None, None
        self.lbl_erro.hide()
        self.hide()
        self._ocupado = antes

    def gravar_pendente(self, reverter=True) -> bool:
        """False se foi recusado. Sem `reverter`, o texto recusado fica no campo, com a frase do erro."""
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
            base = self._base.get("nome" if obj is self.edt_nome else "cota", "")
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

    def _gravar(self, campo) -> bool:
        ed = self.campos[campo]
        if self._ocupado or self._ctx is None or not ed.isEnabledTo(self) or ed.text() == self._base.get(campo, ""):
            return True
        texto = ed.text().strip()
        if campo == "cota":
            try:  # "4" é o "+4,00" que já está
                if self._cota(unidades.ler_comprimento(texto, self._ctx[2]), self._ctx[2]) == self._base[campo]:
                    texto = self._base[campo]
            except ValueError:
                pass  # a janela Níveis diz o motivo
        if texto == self._base[campo]:
            ed.setText(texto)
            self.lbl_erro.hide()
            return True
        self._ocupado = True  # a pergunta tira o foco do campo: não pode gravar duas vezes
        try:
            resultado = self._pela_janela(campo, texto)
        except ModeloOcupado:
            return self._erro(self.tr("Modelo ocupado, tente de novo."))
        except Exception as exc:
            registro.log.warning("Falha ao mudar o nível: %s", exc)
            return self._erro(self.tr("Não foi possível alterar este nível."))
        finally:
            self._ocupado = False
        if isinstance(resultado, str):
            return self._erro(resultado)
        self.lbl_erro.hide()
        if not resultado:  # respondeu não à pergunta
            ed.setText(self._base[campo])
            return True
        self._base[campo] = ed.text()  # o gravado vira a base antes do aviso, que relê o painel
        self.editou.emit()
        return True

    def _pela_janela(self, campo, texto):
        """Edita a célula na janela Níveis sem abri-la: True gravou, False recusou a pergunta, str é o motivo."""
        sessao, historico, simbolo, mpu = self._ctx
        with sessao.ler(espera=0.2):  # a janela lê sem prazo ao abrir
            pass
        avisos = []
        janela = DialogoNiveis(sessao, historico, simbolo, mpu, selecionado=self.gid, parent=self.window(), avisar=avisos.append)
        janela.setGeometry(self.window().geometry())  # nunca mostrada: sem isto a pergunta abre no canto da tela
        try:
            tabela = janela.tabela_niveis
            linha = tabela.currentRow()  # `selecionado` marca a linha do nível
            if linha < 0:
                return self.tr("Não foi possível alterar este nível.")
            tabela.item(linha, NOME if campo == "nome" else COTA).setText(texto)
            if not janela.btn_ok.isEnabled():
                return janela.rotulo_motivo.text()
            janela.btn_ok.click()
            return avisos[0] if avisos else janela.result() == DialogoNiveis.DialogCode.Accepted
        finally:
            janela.deleteLater()
