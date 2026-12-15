# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela do tipo de parede (F2-S04-C8b, spec §5.2): editar ou criar tipo de 1 camada, 1 passo."""
import ifcopenshell.util.element as E
from PySide6.QtWidgets import QComboBox, QDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout

from openbim_app import paredes, unidades
from openbim_app.sessao_modelo import ModeloOcupado

_ESP_MIN, _ESP_MAX = 0.01, 2.0


class DialogoTipoParede(QDialog):
    """tipo = GlobalId de IfcWallType (editar) ou None (novo). Nunca levanta; `valido` False trava o OK."""

    def __init__(self, sessao, historico, unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None):
        super().__init__(parent)
        unidade = unidade or ("m", 1.0, 2)
        self._s, self._h, self._u, self._tipo = sessao, historico, unidade, tipo
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self.tr("Tipo de parede"), t))
        self._conf = confirmar or self._caixa
        self.resumo = self.guid_tipo = None
        self.setWindowTitle(self.tr("Editar tipo de parede") if tipo is not None else self.tr("Novo tipo de parede"))
        self.edt_nome, self.edt_espessura, self.cmb_material = QLineEdit(self), QLineEdit(self), QComboBox(self)
        self.cmb_material.setEditable(True)
        self.lbl_erro = QLabel(self)
        self.lbl_erro.setStyleSheet("color:#c00")
        self.btn_ok, self.btn_cancelar = QPushButton(self.tr("OK"), self), QPushButton(self.tr("Cancelar"), self)
        simbolo = unidade[0]
        lay = QVBoxLayout(self)
        for x in (QLabel(self.tr("Nome"), self), self.edt_nome, QLabel(self.tr("Espessura (%1)").replace("%1", simbolo), self),
                  self.edt_espessura, QLabel(self.tr("Material"), self), self.cmb_material, self.lbl_erro, self.btn_ok,
                  self.btn_cancelar):
            lay.addWidget(x)
        self.btn_ok.clicked.connect(self.ok)
        self.btn_cancelar.clicked.connect(self.reject)
        self.valido, self._txt, self._esp, self._nomes = True, None, 0.15, set()
        try:
            with sessao.ler(espera=0.5) as f:
                self.cmb_material.addItems(sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name}))
                self._nomes = {(t.Name or "").strip() for t in f.by_type("IfcWallType")}
                if tipo is None:
                    self.cmb_material.setCurrentIndex(-1)
                    self.cmb_material.setEditText("")
                else:
                    t = f.by_guid(tipo)
                    if not t.is_a("IfcWallType"):
                        raise paredes.ParedeInvalida(self.tr("Este não é um tipo de parede."))
                    self._esp = paredes._esp(f, t)  # ParedeInvalida se nao for 1 camada
                    self.edt_nome.setText(t.Name or "")
                    self._nomes.discard((t.Name or "").strip())
                    self.cmb_material.setCurrentText(paredes._camada(t)[1].Material.Name)
            self._txt = unidades.numero(self._esp / unidade[1], simbolo, unidade[2])
            self.edt_espessura.setText(self._txt)
        except Exception as e:  # noqa: BLE001  (tipo ruim, modelo ocupado: janela travada, sem levantar)
            self.valido = False
            self.lbl_erro.setText(str(e) or self.tr("Não foi possível abrir este tipo."))
            self.btn_ok.setEnabled(False)

    def _caixa(self, lista):
        nomes = "\n".join(f"{a} ({b})" for a, b in lista)
        cx = QMessageBox(QMessageBox.Icon.Question, self.tr("Tipo de parede"),
                         self.tr("Estas paredes não editam a forma e ficam com a espessura antiga "
                                 "(passam ao tipo '<nome> (espessura antiga)'):") + "\n\n" + self.tr("Continuar?"), parent=self)
        cx.setDetailedText(nomes)  # lista longa rola no detalhe: os botoes ficam na tela
        sim = cx.addButton(self.tr("Continuar"), QMessageBox.ButtonRole.AcceptRole)
        cx.addButton(self.tr("Desistir"), QMessageBox.ButtonRole.RejectRole)
        cx.exec()
        return cx.clickedButton() is sim

    def _erro(self, campo, txt):
        for c in (self.edt_nome, self.edt_espessura):
            c.setProperty("invalido", False)
            c.setStyleSheet("")
        if campo is not None:
            campo.setProperty("invalido", True)
            campo.setStyleSheet("background:#fdd")
        self.lbl_erro.setText(txt)
        return False

    def ok(self):
        simbolo, mpu, _ = self._u
        nome, mat = self.edt_nome.text().strip(), self.cmb_material.currentText().strip()
        if not nome or len(nome) > 255:
            return self._erro(self.edt_nome, self.tr("Dê um nome ao tipo (até 255 letras)."))
        if nome in self._nomes:
            return self._erro(self.edt_nome, self.tr("Já existe um tipo com este nome."))
        if self.edt_espessura.text() == self._txt:
            esp = self._esp  # texto igual ao exibido: mantem o valor exato do arquivo
        else:
            try:
                esp = unidades.ler_comprimento(self.edt_espessura.text(), simbolo) * mpu
            except ValueError:
                return self._erro(self.edt_espessura, self.tr("Espessura inválida."))
            if not _ESP_MIN <= esp <= _ESP_MAX:
                return self._erro(self.edt_espessura, self.tr("A espessura deve ficar entre 1 cm e 2 m."))
        if not mat:
            return self._erro(None, self.tr("Escolha ou digite um material."))
        self._erro(None, "")
        try:
            if self._tipo is None:
                self.guid_tipo = paredes.criar_tipo(self._s, self._h, nome, esp, mat)
            else:
                self.guid_tipo = self._tipo
                try:
                    self.resumo = paredes.editar_tipo(self._s, self._h, self._tipo, nome, esp, mat)
                except paredes.TipoComTravadas as e:
                    if not self._conf(self._lista(e.lista)):
                        return False
                    self.resumo = paredes.editar_tipo(self._s, self._h, self._tipo, nome, esp, mat, continuar_travadas=True)
        except (ModeloOcupado, paredes.ParedeInvalida) as e:
            self._avisar(str(e))
            return False
        self.accept()
        return True

    def _lista(self, guids):
        with self._s.ler(espera=0.5) as f:
            return [(f.by_guid(g).Name or "", getattr(E.get_container(f.by_guid(g)), "Name", None) or "") for g in guids]
