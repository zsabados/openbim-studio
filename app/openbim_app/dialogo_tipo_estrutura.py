# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de tipo de pilar/viga (F2-S06b-UI2, v4): retangular/circular e tratamento de travadas."""
import ifcopenshell.util.element as E
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout

from openbim_app import estrutura as ES, unidades
from openbim_app.sessao_modelo import ModeloOcupado


class DialogoTipoEstrutura(QDialog):
    """classe = 'pilar' | 'viga'; tipo = GlobalId (editar) ou None (novo)."""

    def __init__(self, sessao, historico, classe="pilar", unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None):
        super().__init__(parent)
        self._s, self._h, self._classe = sessao, historico, classe
        self._u = unidade or ("m", 1.0, 2)
        self._tipo = tipo
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self.tr("Tipo estrutural"), t))
        self._conf = confirmar or self._caixa
        self.resumo = self.guid_tipo = None
        eh_pilar = classe == "pilar"
        self.setWindowTitle(
            (self.tr("Editar tipo de pilar") if tipo else self.tr("Novo tipo de pilar")) if eh_pilar
            else (self.tr("Editar tipo de viga") if tipo else self.tr("Novo tipo de viga"))
        )
        simbolo, mpu, casas = self._u
        self.edt_nome = QLineEdit(self)
        self.cmb_forma = QComboBox(self)
        self.cmb_forma.addItem(self.tr("Retangular"), "retangular")
        self.cmb_forma.addItem(self.tr("Circular"), "circular")
        self.lbl_larg = QLabel(self.tr("Largura (%1)").replace("%1", simbolo), self)
        self.edt_larg = QLineEdit(unidades.numero(0.20 / mpu if eh_pilar else 0.15 / mpu, simbolo, casas), self)
        self.lbl_prof = QLabel(self.tr("Profundidade (%1)").replace("%1", simbolo) if eh_pilar else self.tr("Altura (%1)").replace("%1", simbolo), self)
        self.edt_prof = QLineEdit(unidades.numero(0.20 / mpu if eh_pilar else 0.40 / mpu, simbolo, casas), self)
        self.lbl_diam = QLabel(self.tr("Diâmetro (%1)").replace("%1", simbolo), self)
        self.edt_diam = QLineEdit(unidades.numero(0.20 / mpu, simbolo, casas), self)
        self.cmb_material = QComboBox(self)
        self.cmb_material.setEditable(True)
        self.lbl_erro = QLabel(self)
        self.lbl_erro.setStyleSheet("color:#C92A2A")
        self.btn_ok = QPushButton(self.tr("OK"), self)
        self.btn_cancelar = QPushButton(self.tr("Cancelar"), self)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr("Nome"), self))
        lay.addWidget(self.edt_nome)
        if eh_pilar:
            lay.addWidget(QLabel(self.tr("Forma"), self))
            lay.addWidget(self.cmb_forma)
        else:
            self.cmb_forma.hide()
        for w in (self.lbl_larg, self.edt_larg, self.lbl_prof, self.edt_prof, self.lbl_diam, self.edt_diam,
                  QLabel(self.tr("Material"), self), self.cmb_material, self.lbl_erro):
            lay.addWidget(w)
        hb = QHBoxLayout()
        hb.addWidget(self.btn_ok)
        hb.addWidget(self.btn_cancelar)
        lay.addLayout(hb)

        self.cmb_forma.currentIndexChanged.connect(self._sync_forma)
        self.btn_ok.clicked.connect(self.ok)
        self.btn_cancelar.clicked.connect(self.reject)

        self.valido, self._nomes = True, set()
        cls_tipo = "IfcColumnType" if eh_pilar else "IfcBeamType"
        try:
            with sessao.ler(espera=0.5) as f:
                self.cmb_material.addItems(sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name}))
                self._nomes = {(t.Name or "").strip() for t in f.by_type(cls_tipo)}
                if tipo is None:
                    self.cmb_material.setCurrentText("Concreto")
                else:
                    t = f.by_guid(tipo)
                    if not t.is_a(cls_tipo):
                        raise ES.EstruturaInvalida(self.tr("Tipo incompatível."))
                    forma, l, p, d, mat = ES._ler_secao_tipo(f, t)
                    self.edt_nome.setText(t.Name or "")
                    self._nomes.discard((t.Name or "").strip())
                    self.cmb_material.setCurrentText(mat)
                    if eh_pilar:
                        self.cmb_forma.setCurrentIndex(0 if forma == "retangular" else 1)
                    if forma == "retangular":
                        self.edt_larg.setText(unidades.numero(l / mpu, simbolo, casas))
                        self.edt_prof.setText(unidades.numero(p / mpu, simbolo, casas))
                    else:
                        self.edt_diam.setText(unidades.numero(d / mpu, simbolo, casas))
        except Exception as e:  # noqa: BLE001
            self.valido = False
            self.lbl_erro.setText(str(e) or self.tr("Não foi possível abrir este tipo."))
            self.btn_ok.setEnabled(False)
        self._sync_forma()

    def _sync_forma(self):
        circ = self._classe == "pilar" and self.cmb_forma.currentData() == "circular"
        self.lbl_larg.setVisible(not circ)
        self.edt_larg.setVisible(not circ)
        self.lbl_prof.setVisible(not circ)
        self.edt_prof.setVisible(not circ)
        self.lbl_diam.setVisible(circ)
        self.edt_diam.setVisible(circ)

    def _caixa(self, lista):
        nomes = "\n".join(f"{a} ({b})" for a, b in lista)
        cx = QMessageBox(
            QMessageBox.Icon.Question,
            self.tr("Tipo estrutural"),
            self.tr("Algumas peças travadas ficam com a seção antiga:\n\nContinuar?"),
            parent=self,
        )
        cx.setDetailedText(nomes)
        sim = cx.addButton(self.tr("Continuar"), QMessageBox.ButtonRole.AcceptRole)
        cx.addButton(self.tr("Desistir"), QMessageBox.ButtonRole.RejectRole)
        cx.exec()
        return cx.clickedButton() is sim

    def _erro(self, msg):
        self.lbl_erro.setText(msg)
        return False

    def ok(self):
        simbolo, mpu, _ = self._u
        nome = self.edt_nome.text().strip()
        mat = self.cmb_material.currentText().strip()
        if not nome or len(nome) > 255:
            return self._erro(self.tr("Dê um nome ao tipo (até 255 letras)."))
        if nome in self._nomes:
            return self._erro(self.tr("Já existe um tipo com este nome."))
        if not mat:
            return self._erro(self.tr("Escolha ou digite um material."))
        try:
            if self._classe == "pilar":
                forma = self.cmb_forma.currentData()
                if forma == "circular":
                    diam = unidades.ler_comprimento(self.edt_diam.text(), simbolo) * mpu
                    larg = prof = None
                else:
                    larg = unidades.ler_comprimento(self.edt_larg.text(), simbolo) * mpu
                    prof = unidades.ler_comprimento(self.edt_prof.text(), simbolo) * mpu
                    diam = None
            else:
                forma = "retangular"
                larg = unidades.ler_comprimento(self.edt_larg.text(), simbolo) * mpu
                prof = unidades.ler_comprimento(self.edt_prof.text(), simbolo) * mpu
                diam = None
        except ValueError:
            return self._erro(self.tr("Medida de seção inválida."))
        self._erro("")
        try:
            if self._tipo is None:
                if self._classe == "pilar":
                    self.guid_tipo = ES.criar_tipo_pilar(self._s, self._h, nome, forma, mat, largura=larg, profundidade=prof, diametro=diam)
                else:
                    self.guid_tipo = ES.criar_tipo_viga(self._s, self._h, nome, larg, prof, mat)
            else:
                self.guid_tipo = self._tipo
                try:
                    if self._classe == "pilar":
                        self.resumo = ES.editar_tipo_pilar(self._s, self._h, self._tipo, nome=nome, forma=forma,
                                                           largura=larg, profundidade=prof, diametro=diam, material=mat)
                    else:
                        self.resumo = ES.editar_tipo_viga(self._s, self._h, self._tipo, nome=nome,
                                                          largura=larg, altura=prof, material=mat)
                except ES.TipoComTravadas as e:
                    if not self._conf(self._lista(e.travadas)):
                        return False
                    if self._classe == "pilar":
                        self.resumo = ES.editar_tipo_pilar(self._s, self._h, self._tipo, nome=nome, forma=forma,
                                                           largura=larg, profundidade=prof, diametro=diam, material=mat,
                                                           continuar_travadas=True)
                    else:
                        self.resumo = ES.editar_tipo_viga(self._s, self._h, self._tipo, nome=nome,
                                                          largura=larg, altura=prof, material=mat, continuar_travadas=True)
        except (ModeloOcupado, ES.EstruturaInvalida) as e:
            self._avisar(str(e))
            return False
        self.accept()
        return True

    def _lista(self, itens):
        with self._s.ler(espera=0.5) as f:
            saida = []
            for item in itens:
                g = item[0] if isinstance(item, tuple) else item
                el = f.by_guid(g)
                saida.append((el.Name or "", getattr(E.get_container(el), "Name", None) or ""))
            return saida
