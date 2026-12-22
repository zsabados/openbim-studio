# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela do tipo de piso com camadas (F2-S05-C13): exibe de cima para baixo (inverso do IFC), 1 passo."""
import math

import ifcopenshell.util.element as E
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from openbim_app import forros, paredes, pisos, unidades
from openbim_app.sessao_modelo import ModeloOcupado

_FUNCOES = (("Acabamento", "acabamento"), ("Estrutura", "estrutura"))


class DialogoTipoPiso(QDialog):
    """tipo = GlobalId de IfcSlabType (editar) ou None (novo). Camadas na tela: cima -> baixo (IFC: baixo -> cima)."""

    def __init__(self, sessao, historico, unidade=("m", 1.0, 2), *, tipo=None, parent=None, avisar=None, confirmar=None, modulo=pisos):
        super().__init__(parent)
        unidade = unidade or ("m", 1.0, 2)
        self._m, forro = modulo, modulo is not pisos
        classe = "IfcCoveringType" if forro else "IfcSlabType"
        if forro:  # duas casas a mais: abrir e dar OK nao pode arredondar o gesso de 1,25 cm
            unidade = (*unidade[:2], None if unidade[2] is None else unidade[2] + 2)
        self._forro = forro
        self._s, self._h, self._u, self._tipo = sessao, historico, unidade, tipo
        self._titulo = self.tr("Tipo de forro") if forro else self.tr("Tipo de piso")
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self._titulo, t))
        self._conf = confirmar or self._caixa
        self.resumo = self.guid_tipo = None
        if forro:
            self.setWindowTitle(self.tr("Editar tipo de forro") if tipo is not None else self.tr("Novo tipo de forro"))
        else:
            self.setWindowTitle(self.tr("Editar tipo de piso") if tipo is not None else self.tr("Novo tipo de piso"))
        self.edt_nome = QLineEdit(self)
        self._materiais = []
        self._nomes = set()
        self._linhas = []  # lista de (hbox, cmb_mat, edt_esp, cmb_fn) de cima para baixo
        self._lay_camadas = QVBoxLayout()
        self.lbl_total = QLabel(self)
        self.lbl_erro = QLabel(self)
        self.lbl_erro.setStyleSheet("color:#C92A2A")
        self.btn_add = QPushButton(self.tr("Adicionar camada"), self)
        self.btn_rem = QPushButton(self.tr("Remover camada"), self)
        self.btn_subir = QPushButton(self.tr("Subir"), self)
        self.btn_descer = QPushButton(self.tr("Descer"), self)
        self.btn_ok = QPushButton(self.tr("OK"), self)
        self.btn_cancelar = QPushButton(self.tr("Cancelar"), self)
        self._sel_idx = 0

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr("Nome"), self))
        lay.addWidget(self.edt_nome)
        lay.addWidget(QLabel(self.tr("Camadas (a primeira é a face visível, de baixo)") if forro else self.tr("Camadas (de cima para baixo)"), self))
        lay.addLayout(self._lay_camadas)
        hb_ctrl = QHBoxLayout()
        for b in (self.btn_add, self.btn_rem, self.btn_subir, self.btn_descer):
            hb_ctrl.addWidget(b)
        lay.addLayout(hb_ctrl)
        lay.addWidget(self.lbl_total)
        lay.addWidget(self.lbl_erro)
        hb_ok = QHBoxLayout()
        hb_ok.addWidget(self.btn_ok)
        hb_ok.addWidget(self.btn_cancelar)
        lay.addLayout(hb_ok)

        self.btn_add.clicked.connect(lambda: self._add_camada("", 0.02, "acabamento"))
        self.btn_rem.clicked.connect(lambda: self.remover_camada(self._sel_idx))
        self.btn_subir.clicked.connect(lambda: self.mover_camada(self._sel_idx, -1))
        self.btn_descer.clicked.connect(lambda: self.mover_camada(self._sel_idx, 1))
        self.btn_ok.clicked.connect(self.ok)
        self.btn_cancelar.clicked.connect(self.reject)

        self.valido = True
        try:
            with sessao.ler(espera=0.5) as f:
                k = paredes._k(f)
                self._materiais = sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name})
                self._nomes = {(t.Name or "").strip() for t in f.by_type(classe)}
                if tipo is None:
                    camadas_tela = (list(forros.TIPOS_FABRICA[0][1]) if forro else
                                    [("Cerâmica", 0.01, "acabamento"), ("Argamassa", 0.03, "acabamento"), ("Concreto", 0.10, "estrutura")])
                else:
                    t = f.by_guid(tipo)
                    if not t.is_a(classe):
                        raise pisos.PisoInvalido(self.tr("Este não é um tipo de forro.") if forro else self.tr("Este não é um tipo de piso."))
                    cs = pisos._camadas_tp(f, t, k)
                    self.edt_nome.setText(t.Name or "")
                    self._nomes.discard((t.Name or "").strip())
                    camadas_tela = [(c.material, c.espessura, c.funcao) for c in (cs if forro else reversed(cs))]
            for mat, esp, fn in camadas_tela:
                self._add_camada(mat, esp, fn)
            self._atualizar_total()
        except Exception as e:  # noqa: BLE001
            self.valido = False
            self.lbl_erro.setText(str(e) or self.tr("Não foi possível abrir este tipo."))
            self.btn_ok.setEnabled(False)

    def _add_camada(self, material="", espessura=0.02, funcao="acabamento"):
        if len(self._linhas) >= 10:
            return
        simbolo, mpu, casas = self._u
        cmb_mat = QComboBox(self)
        cmb_mat.setEditable(True)
        cmb_mat.addItems(self._materiais)
        cmb_mat.setCurrentText(material)
        edt_esp = QLineEdit(unidades.numero(espessura / mpu, simbolo, casas), self)
        edt_esp.textChanged.connect(self._atualizar_total)
        cmb_fn = QComboBox(self)
        for rot, val in _FUNCOES:
            cmb_fn.addItem(self.tr(rot), val)
        cmb_fn.setCurrentIndex(next((i for i, (_, v) in enumerate(_FUNCOES) if v == funcao), 0))
        hb = QHBoxLayout()
        hb.addWidget(cmb_mat, 2)
        hb.addWidget(edt_esp, 1)
        hb.addWidget(cmb_fn, 1)
        self._lay_camadas.addLayout(hb)
        self._linhas.append((hb, cmb_mat, edt_esp, cmb_fn))
        self._sel_idx = len(self._linhas) - 1
        self._atualizar_total()

    def adicionar_camada(self, material, espessura_m, funcao="acabamento"):
        self._add_camada(material, espessura_m, funcao)

    def remover_camada(self, indice):
        if len(self._linhas) <= 1 or not 0 <= indice < len(self._linhas):
            return
        hb, cmb_mat, edt_esp, cmb_fn = self._linhas.pop(indice)
        self._lay_camadas.removeItem(hb)
        for w in (cmb_mat, edt_esp, cmb_fn):
            w.deleteLater()
        hb.deleteLater()
        self._sel_idx = max(0, min(self._sel_idx, len(self._linhas) - 1))
        self._atualizar_total()

    def mover_camada(self, indice, delta):
        novo = indice + delta
        if not (0 <= indice < len(self._linhas) and 0 <= novo < len(self._linhas)):
            return
        item = self._linhas.pop(indice)
        self._linhas.insert(novo, item)
        for i, (hb, *_rest) in enumerate(self._linhas):
            self._lay_camadas.removeItem(hb)
        for hb, *_rest in self._linhas:
            self._lay_camadas.addLayout(hb)
        self._sel_idx = novo
        self._atualizar_total()

    def camadas_tela(self):
        """Lista exibida de cima para baixo: [(material, espessura_m, funcao)]."""
        simbolo, mpu, _ = self._u
        out = []
        for _, cmb_mat, edt_esp, cmb_fn in self._linhas:
            esp = unidades.ler_comprimento(edt_esp.text(), simbolo) * mpu
            out.append((cmb_mat.currentText().strip(), float(esp), cmb_fn.currentData()))
        return out

    def _atualizar_total(self):
        simbolo, mpu, casas = self._u
        try:
            tot = math.fsum(e for _, e, _ in self.camadas_tela())
            self.lbl_total.setText(self.tr("Espessura total: {v}").format(v=unidades.formatar(tot / mpu, simbolo, casas)))
        except ValueError:
            self.lbl_total.setText(self.tr("Espessura total: —"))

    def _caixa(self, lista):
        nomes = "\n".join(f"{a} ({b})" for a, b in lista)
        cx = QMessageBox(
            QMessageBox.Icon.Question,
            self._titulo,
            self.tr("Estes forros não editam a forma e ficam com a espessura antiga:\n\nContinuar?") if self._forro
            else self.tr("Estes pisos não editam a forma e ficam com a espessura antiga:\n\nContinuar?"),
            parent=self,
        )
        cx.setDetailedText(nomes)
        sim = cx.addButton(self.tr("Continuar"), QMessageBox.ButtonRole.AcceptRole)
        cx.addButton(self.tr("Desistir"), QMessageBox.ButtonRole.RejectRole)
        cx.exec()
        return cx.clickedButton() is sim

    def _erro(self, txt):
        self.lbl_erro.setText(txt)
        return False

    def ok(self):
        nome = self.edt_nome.text().strip()
        if not nome or len(nome) > 255:
            return self._erro(self.tr("Dê um nome ao tipo (até 255 letras)."))
        if nome in self._nomes:
            return self._erro(self.tr("Já existe um tipo com este nome."))
        try:
            tela = self.camadas_tela()
        except ValueError:
            return self._erro(self.tr("Espessura de camada inválida."))
        if not 1 <= len(tela) <= 10:
            return self._erro(self.tr("Use entre 1 e 10 camadas."))
        for mat, esp, _ in tela:
            if not mat:
                return self._erro(self.tr("Escolha ou digite um material em todas as camadas."))
            if not 0.001 <= esp <= 2.0:
                return self._erro(self.tr("Cada camada deve ficar entre 1 mm e 2 m."))
        tot = math.fsum(e for _, e, _ in tela)
        if not 0.01 <= tot <= 3.0:
            return self._erro(self.tr("A espessura total deve ficar entre 1 cm e 3 m."))
        camadas_ifc = tela if self._forro else list(reversed(tela))  # IFC: de baixo para cima
        self._erro("")
        try:
            if self._tipo is None:
                self.guid_tipo = self._m.criar_tipo(self._s, self._h, nome, camadas_ifc)
            else:
                self.guid_tipo = self._tipo
                try:
                    self.resumo = self._m.editar_tipo(self._s, self._h, self._tipo, nome=nome, camadas=camadas_ifc)
                except pisos.TipoComTravadas as e:
                    if not self._conf(self._lista(e.travadas)):
                        return False
                    self.resumo = self._m.editar_tipo(
                        self._s, self._h, self._tipo, nome=nome, camadas=camadas_ifc, continuar_travadas=True
                    )
        except (ModeloOcupado, pisos.PisoInvalido) as e:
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
