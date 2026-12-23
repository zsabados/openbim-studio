# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de tipo de rodapé (F2-S07b C3b): nome, perfil, medidas, material e prévia da seção."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPolygonF
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QWidget

from openbim_app import rodapes, unidades
from openbim_app.sessao_modelo import ModeloOcupado

NOMES_PERFIL = {"reto": "Reto", "boleado": "Boleado", "chanfrado": "Chanfrado", "friso": "Com friso"}


class _Previa(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pontos = []
        self.setMinimumSize(80, 120)

    def paintEvent(self, _ev):
        if not self.pontos:
            return
        larg, alt = (max(p[i] for p in self.pontos) for i in (0, 1))
        k = min((self.width() - 8) / larg, (self.height() - 8) / alt)
        x0, y0 = (self.width() - larg * k) / 2, (self.height() + alt * k) / 2
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(self.palette().text().color())
        p.setBrush(self.palette().mid())
        p.drawPolygon(QPolygonF([QPointF(x0 + x * k, y0 - y * k) for x, y in self.pontos]))


class DialogoTipoRodape(QDialog):
    """tipo = GlobalId (editar) ou None (novo)."""

    def __init__(self, sessao, historico, unidade=("m", 1.0, 2), *, tipo=None, parent=None):
        super().__init__(parent)
        simbolo, mpu, casas = unidade or ("m", 1.0, 2)
        casas = None if casas is None else casas + 1  # 1,5 cm não vira "0,02 m"
        self._s, self._h, self._tipo, self._simbolo, self._mpu = sessao, historico, tipo, simbolo, mpu
        self.resumo = self.guid_tipo = None
        self.valido = True
        self.setWindowTitle(self.tr("Editar tipo de rodapé") if tipo else self.tr("Novo tipo de rodapé"))
        self.edt_nome = QLineEdit(self)
        self.cmb_perfil = QComboBox(self)
        for chave, nome in NOMES_PERFIL.items():
            self.cmb_perfil.addItem(self.tr(nome), chave)
        self.edt_altura, self.edt_espessura, self.edt_raio = (
            QLineEdit(unidades.numero(v / mpu, simbolo, casas), self) for v in (0.07, 0.015, 0.01))
        self.cmb_material = QComboBox(self)
        self.cmb_material.setEditable(True)
        self.previa = _Previa(self)
        self.lbl_erro = QLabel(self)
        self.lbl_erro.setStyleSheet("color:#C92A2A")
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)

        botoes.button(QDialogButtonBox.StandardButton.Cancel).setText(self.tr("Cancelar"))

        lay = QFormLayout(self)
        for rotulo, w in ((self.tr("Nome"), self.edt_nome), (self.tr("Perfil"), self.cmb_perfil),
                          (self.tr("Altura ({u})"), self.edt_altura), (self.tr("Espessura ({u})"), self.edt_espessura),
                          (self.tr("Raio ({u})"), self.edt_raio), (self.tr("Material"), self.cmb_material)):
            lay.addRow(rotulo.format(u=simbolo), w)
        lay.addRow(self.previa)
        lay.addRow(self.lbl_erro)
        lay.addRow(botoes)
        lay.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        lay.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        try:
            with sessao.ler(espera=0.5) as f:
                self.cmb_material.addItems(sorted({m.Name for m in f.by_type("IfcMaterial") if m.Name}))
                self.cmb_material.setCurrentText("Madeira")
                if tipo is not None:
                    t = next(t for t in rodapes.listar_tipos(f) if t.guid == tipo and t.editavel)
                    self.edt_nome.setText(t.nome)
                    self.cmb_perfil.setCurrentIndex(self.cmb_perfil.findData(t.perfil))
                    self.cmb_material.setCurrentText(t.material)
                    medidas = [(self.edt_altura, t.altura), (self.edt_espessura, t.espessura)]
                    for w, v in medidas + ([(self.edt_raio, t.raio)] if t.raio else []):
                        w.setText(unidades.numero(v / mpu, simbolo, casas))
        except (ModeloOcupado, StopIteration):
            self.valido = False
            self.lbl_erro.setText(self.tr("Não foi possível abrir este tipo."))
            botoes.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

        self._inicial = self._valores()  # só o que mudar é gravado: abrir e dar OK não arredonda
        botoes.accepted.connect(self.ok)
        botoes.rejected.connect(self.reject)
        self.cmb_perfil.currentIndexChanged.connect(self._sync)
        for w in (self.edt_altura, self.edt_espessura, self.edt_raio):
            w.textChanged.connect(self._sync)
        self._sync()

    def _valores(self):
        return [self.edt_nome.text().strip(), self.cmb_perfil.currentData(), self.edt_altura.text(),
                self.edt_espessura.text(), self.edt_raio.text(), self.cmb_material.currentText().strip()]

    def _metros(self, texto):
        return unidades.ler_comprimento(texto, self._simbolo) * self._mpu

    def _sync(self):
        self.edt_raio.setEnabled(self.cmb_perfil.currentData() != "reto")
        try:
            medidas = (self._metros(w.text()) for w in (self.edt_altura, self.edt_espessura, self.edt_raio))
            self.previa.pontos = rodapes.perfil_pontos(self.cmb_perfil.currentData(), *medidas)
        except (ValueError, rodapes.RodapeInvalido):
            self.previa.pontos = []
        self.previa.update()

    def ok(self):
        v = self._valores()
        nome, perfil, material = v[0], v[1], v[5]
        try:
            medidas = [self._metros(t) for t in v[2:5]]
        except ValueError:
            self.lbl_erro.setText(self.tr("Medida inválida."))
            return False
        try:
            if self._tipo is None:
                self.guid_tipo = rodapes.criar_tipo(self._s, self._h, nome, perfil, *medidas, material)
            else:
                novos = [a if a != b else None for a, b in zip(v, self._inicial)]
                chaves = ("nome", "perfil", "altura", "espessura", "raio", "material")
                kw = dict(zip(chaves, (novos[0], novos[1], *(m if t is not None else None for m, t in zip(medidas, novos[2:5])), novos[5])))
                if novos[1] is not None:  # trocou o perfil: vale o raio que está na tela
                    kw["raio"] = medidas[2]
                self.resumo = rodapes.editar_tipo(self._s, self._h, self._tipo, **kw)
                self.guid_tipo = self._tipo
        except (ModeloOcupado, rodapes.RodapeInvalido) as e:
            self.lbl_erro.setText(str(e))
            return False
        self.accept()
        return True
