# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de tipo de porta/janela (F2-S07-UI, v4): nome, largura x altura, material opcional e TipoComTravadas."""
import ifcopenshell.util.element as E
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout

from openbim_app import esquadrias as ES, unidades
from openbim_app.sessao_modelo import ModeloOcupado


class DialogoTipoEsquadria(QDialog):
    """categoria = 'porta' | 'janela'; tipo = GlobalId (editar) ou None (novo)."""

    def __init__(self, sessao, historico, categoria="porta", unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None):
        super().__init__(parent)
        self._s, self._h = sessao, historico
        self._cat = "janela" if categoria == "janela" else "porta"
        self._u = unidade or ("m", 1.0, 2)
        self._tipo = tipo
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self.tr("Tipo de esquadria"), t))
        self._conf = confirmar or self._caixa
        self.resumo = self.guid_tipo = None
        eh_porta = self._cat == "porta"
        self.setWindowTitle(
            (self.tr("Editar tipo de porta") if tipo else self.tr("Novo tipo de porta")) if eh_porta
            else (self.tr("Editar tipo de janela") if tipo else self.tr("Novo tipo de janela"))
        )
        simbolo, mpu, casas = self._u
        self.edt_nome = QLineEdit(self)
        self.lbl_larg = QLabel(self.tr("Largura (%1)").replace("%1", simbolo), self)
        self.edt_larg = QLineEdit(unidades.numero((0.80 if eh_porta else 1.20) / mpu, simbolo, casas), self)
        self.lbl_alt = QLabel(self.tr("Altura (%1)").replace("%1", simbolo), self)
        self.edt_alt = QLineEdit(unidades.numero((2.10 if eh_porta else 1.20) / mpu, simbolo, casas), self)
        self.cmb_material = QComboBox(self)
        self.cmb_material.setEditable(True)
        self.lbl_erro = QLabel(self)
        self.lbl_erro.setStyleSheet("color:#C92A2A")
        self.btn_ok = QPushButton(self.tr("OK"), self)
        self.btn_cancelar = QPushButton(self.tr("Cancelar"), self)

        lay = QVBoxLayout(self)
        for w in (
            QLabel(self.tr("Nome"), self), self.edt_nome,
            self.lbl_larg, self.edt_larg,
            self.lbl_alt, self.edt_alt,
            QLabel(self.tr("Material (opcional)"), self), self.cmb_material,
            self.lbl_erro,
        ):
            lay.addWidget(w)
        hb = QHBoxLayout()
        hb.addWidget(self.btn_ok)
        hb.addWidget(self.btn_cancelar)
        lay.addLayout(hb)

        self.btn_ok.clicked.connect(self.ok)
        self.btn_cancelar.clicked.connect(self.reject)

        self.valido, self._nomes = True, set()
        try:
            with sessao.ler(espera=0.5) as f:
                cls_tipo = ES._cls_tipo(f, self._cat)
                self.cmb_material.addItems(sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name}))
                self._nomes = {(t.Name or "").strip() for t in f.by_type(cls_tipo)}
                if tipo is None:
                    self.cmb_material.setCurrentIndex(-1)
                    self.cmb_material.setEditText("")
                else:
                    t = f.by_guid(tipo)
                    if not t.is_a(cls_tipo):
                        raise ES.EsquadriaInvalida(self.tr("Tipo incompatível."))
                    info = ES._ler_tipo_info(f, t)
                    if info is None or not info.editavel:
                        raise ES.EsquadriaInvalida(self.tr("Tipo não editável."))
                    self.edt_nome.setText(info.nome)
                    self._nomes.discard(info.nome.strip())
                    self.edt_larg.setText(unidades.numero(info.largura / mpu, simbolo, casas))
                    self.edt_alt.setText(unidades.numero(info.altura / mpu, simbolo, casas))
                    if info.material:
                        self.cmb_material.setCurrentText(info.material)
                    else:
                        self.cmb_material.setCurrentIndex(-1)
                        self.cmb_material.setEditText("")
        except Exception as e:  # noqa: BLE001
            self.valido = False
            self.lbl_erro.setText(str(e) or self.tr("Não foi possível abrir este tipo."))
            self.btn_ok.setEnabled(False)

    def _caixa(self, lista):
        nomes = "\n".join(f"{a} ({b})" for a, b in lista)
        cx = QMessageBox(
            QMessageBox.Icon.Question,
            self.tr("Tipo de esquadria"),
            self.tr("Algumas esquadrias travadas ficam com a dimensão antiga:\n\nContinuar?"),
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
        try:
            larg = unidades.ler_comprimento(self.edt_larg.text(), simbolo) * mpu
            alt = unidades.ler_comprimento(self.edt_alt.text(), simbolo) * mpu
        except ValueError:
            return self._erro(self.tr("Dimensão inválida."))
        if not (ES.LARGURA_LIM[0] <= larg <= ES.LARGURA_LIM[1] and ES.ALTURA_LIM[0] <= alt <= ES.ALTURA_LIM[1]):
            return self._erro(self.tr("Dimensão fora da faixa permitida."))
        self._erro("")
        try:
            if self._tipo is None:
                self.guid_tipo = ES.criar_tipo(self._s, self._h, self._cat, nome, larg, alt, mat or None)
            else:
                self.guid_tipo = self._tipo
                try:
                    self.resumo = ES.editar_tipo(self._s, self._h, self._tipo, nome=nome, largura=larg, altura=alt, material=mat)
                except ES.TipoComTravadas as e:
                    if not self._conf(self._lista(e.lista)):
                        return False
                    self.resumo = ES.editar_tipo(
                        self._s, self._h, self._tipo, nome=nome, largura=larg, altura=alt, material=mat,
                        continuar_travadas=True,
                    )
        except (ModeloOcupado, ES.EsquadriaInvalida) as e:
            self._avisar(str(e))
            return False
        self.accept()
        return True

    def _lista(self, guids):
        with self._s.ler(espera=0.5) as f:
            return [(f.by_guid(g).Name or "", getattr(E.get_container(f.by_guid(g)), "Name", None) or "") for g in guids]
