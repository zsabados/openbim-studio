# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela Eixos: cria ou edita a grade (letras x números) na unidade mostrada; o OK grava num passo só (spec F2-S03 §2.7, §3.2)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from openbim_app import eixos, unidades
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

DIR, NOME, POS = 0, 1, 2
CAMPOS = ("qtd_letras", "esp_letras", "qtd_numeros", "esp_numeros")


class DialogoEixos(QDialog):
    def __init__(self, sessao, historico, simbolo, metros_por_unidade, *, parent=None, avisar=None):
        super().__init__(parent)
        self.setModal(True)
        self._sessao, self._historico, self._simbolo, self._mpu = sessao, historico, simbolo, metros_por_unidade
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self.tr("Eixos"), t))
        self._bloq = False
        with sessao.ler() as f:
            g = eixos.ler_grade(f)
        self.modo = "criar" if g is None else "editar" if g.editavel else "fora"
        self._base = (g.eixos_u[0].posicao, g.eixos_v[0].posicao) if self.modo == "editar" and g.eixos_u and g.eixos_v else (0.0, 0.0)  # posição absoluta do 1º eixo (m)
        self.setWindowTitle(self.tr("Editar grade") if g is not None else self.tr("Criar grade"))

        self.tabela_eixos = QTableWidget(0, 3)
        self.tabela_eixos.setObjectName("tabela_eixos")
        self.tabela_eixos.setHorizontalHeaderLabels([self.tr("Direção"), self.tr("Nome"), self.tr("Posição (%1)").replace("%1", simbolo)])
        self.tabela_eixos.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tabela_eixos.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tabela_eixos.verticalHeader().hide()
        self.tabela_eixos.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabela_eixos.itemChanged.connect(lambda _i: self._atualizar())
        self.btn_acrescentar = self._botao("btn_acrescentar", self.tr("Acrescentar eixo"), self._acrescentar)
        self.btn_apagar_eixo = self._botao("btn_apagar_eixo", self.tr("Apagar eixo"), self._apagar)
        self.btn_renumerar = self._botao("btn_renumerar", self.tr("Renumerar"), self._renumerar)
        self.rotulo_motivo = QLabel()
        self.rotulo_motivo.setObjectName("rotulo_motivo")
        self.rotulo_motivo.setStyleSheet(f"color: {TOKENS['danger']};")
        self.btn_ok = self.btn_criar = self._botao("btn_ok", self.tr("OK"), self._ok)
        self.btn_cancelar = self._botao("btn_cancelar", self.tr("Cancelar"), self.reject)

        lay = QVBoxLayout(self)
        if self.modo == "criar":
            self.tabela_eixos.hide()
            form = QFormLayout()
            numero_m = lambda v: unidades.numero(v / self._mpu, simbolo)
            for campo, rot, txt in zip(CAMPOS, (self.tr("Letras: quantidade"), self.tr("Letras: espaçamento (%1)"), self.tr("Números: quantidade"), self.tr("Números: espaçamento (%1)")), ("3", numero_m(4.0), "3", numero_m(3.5))):
                e = QLineEdit(txt)
                e.setObjectName(campo)
                e.textChanged.connect(lambda _t: self._atualizar())
                setattr(self, campo, e)
                form.addRow(rot.replace("%1", simbolo), e)
            lay.addLayout(form)
            self.btn_acrescentar.hide()
            self.btn_apagar_eixo.hide()
            self.btn_renumerar.hide()
        else:
            lay.addWidget(self.tabela_eixos)
            topo = QHBoxLayout()
            topo.addWidget(self.btn_acrescentar)
            topo.addWidget(self.btn_apagar_eixo)
            topo.addWidget(self.btn_renumerar)
            topo.addStretch()
            lay.addLayout(topo)
            if self.modo == "editar":
                for direcao, lado, base in ((self.tr("Letras"), g.eixos_u, self._base[0]), (self.tr("Números"), g.eixos_v, self._base[1])):
                    for e in lado:
                        self._linha(direcao, e.nome, (e.posicao - base) / self._mpu)
        lay.addWidget(self.rotulo_motivo)
        base = QHBoxLayout()
        base.addStretch()
        base.addWidget(self.btn_ok)
        base.addWidget(self.btn_cancelar)
        lay.addLayout(base)
        self.setMinimumSize(360, 340)
        self.resize(640, 360)
        self.tabela_eixos.setCurrentItem(None)
        self._atualizar()
        if self.modo == "fora":
            self._avisar(self.tr("A grade veio de outro programa e não pode ser editada aqui."))

    def _botao(self, nome, texto, fn):
        b = QPushButton(texto)
        b.setObjectName(nome)
        b.setAutoDefault(False)
        b.clicked.connect(lambda _c=False: fn())
        return b

    # --- tabela ---
    def _linha(self, direcao, nome, valor, onde=None):
        tab, l = self.tabela_eixos, self.tabela_eixos.rowCount() if onde is None else onde
        self._bloq = True
        tab.insertRow(l)
        for c, t in enumerate((direcao, nome, unidades.numero(valor, self._simbolo))):
            it = QTableWidgetItem(t)
            if c == POS:
                it.setData(Qt.ItemDataRole.UserRole, (t, valor))  # texto mostrado e valor exato: só relê o texto se o usuário mexeu
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | (Qt.ItemFlag.ItemIsEditable if c else Qt.ItemFlag(0)))
            tab.setItem(l, c, it)
        self._bloq = False

    def _direcao(self, l):
        return "u" if l < self.tabela_eixos.rowCount() and self.tabela_eixos.item(l, DIR).text() == self.tr("Letras") else "v"

    def _acrescentar(self):
        tab, sel = self.tabela_eixos, self.tabela_eixos.currentRow()
        d = self._direcao(sel) if sel >= 0 else "v"
        ls = [l for l in range(tab.rowCount()) if self._direcao(l) == d]
        pos = [unidades.ler_comprimento(tab.item(l, POS).text(), self._simbolo) for l in ls if not self.motivo(l, POS)]
        passo = pos[-1] - pos[-2] if len(pos) > 1 else 1.0 / self._mpu
        nome = eixos.nome_seguinte([tab.item(l, NOME).text() for l in range(tab.rowCount())], d)
        self._linha(self.tr("Letras") if d == "u" else self.tr("Números"), nome, (pos[-1] if pos else 0.0) + passo, (ls[-1] + 1) if ls else (0 if d == "u" else tab.rowCount()))
        self._atualizar()

    def _apagar(self):
        if self.tabela_eixos.currentRow() >= 0:
            self.tabela_eixos.removeRow(self.tabela_eixos.currentRow())
            self._atualizar()

    def _renumerar(self):
        # Só renomeia as linhas (A, B, C... e 1, 2, 3..., na ordem da tabela); o OK grava tudo num passo desfazível.
        tab, novos = self.tabela_eixos, {"u": [], "v": []}
        self._bloq = True
        for l in range(tab.rowCount()):
            d = self._direcao(l)
            novos[d].append(eixos.nome_seguinte(novos[d], d))
            tab.item(l, NOME).setText(novos[d][-1])
        self._bloq = False
        self._atualizar()

    # --- validação ---
    def motivo(self, linha, coluna=None) -> str:
        if isinstance(linha, str):
            try:
                v = unidades.ler_comprimento(getattr(self, linha).text(), self._simbolo) if linha.startswith("esp") else int(getattr(self, linha).text().strip())
            except ValueError:
                return self.tr("Número inválido.")
            if linha.startswith("esp"):
                return "" if v > 0 else self.tr("O espaçamento deve ser maior que zero.")
            return "" if 0 <= v <= 50 else self.tr("A quantidade deve ficar entre 0 e 50.")
        tab = self.tabela_eixos
        if coluna == NOME:
            nome = tab.item(linha, NOME).text().strip()
            if not 0 < len(nome) <= 255:
                return self.tr("O nome não pode ficar vazio.")
            return self.tr("Já existe um eixo com este nome.") if any(i != linha and tab.item(i, NOME).text().strip() == nome for i in range(tab.rowCount())) else ""
        if coluna == POS:
            try:
                unidades.ler_comprimento(tab.item(linha, POS).text(), self._simbolo)
            except ValueError:
                return self.tr("Número inválido.")
        return ""

    def _atualizar(self):
        if self._bloq:
            return
        tab, motivos = self.tabela_eixos, []
        for l in range(tab.rowCount()):
            for c in (NOME, POS):
                m = self.motivo(l, c)
                tab.item(l, c).setBackground(QColor(TOKENS["danger-bg"]) if m else QColor(Qt.GlobalColor.transparent))
                tab.item(l, c).setToolTip(m)
                motivos += [m] if m else []
        if self.modo == "criar":
            motivos += [m for c in CAMPOS if (m := self.motivo(c))]
        fora = self.modo == "fora"
        if fora:
            motivos.append(self.tr("A grade veio de outro programa e não pode ser editada aqui."))
        elif self.modo == "editar":
            if len({self._direcao(l) for l in range(tab.rowCount())}) < 2:
                motivos.append(self.tr("Cada direção precisa de ao menos um eixo."))
        elif not any(self.motivo(c) for c in CAMPOS) and "0" in (self.qtd_letras.text().strip(), self.qtd_numeros.text().strip()):
            motivos.append(self.tr("Cada direção precisa de ao menos um eixo."))
        self.rotulo_motivo.setText(motivos[0] if motivos else "")
        self.btn_ok.setEnabled(not motivos and not fora)
        for w in (tab, self.btn_acrescentar, self.btn_apagar_eixo, self.btn_renumerar):
            w.setEnabled(not fora)

    # --- gravação ---
    def _listas(self):
        if self.modo == "criar":
            saida = []
            for q, e, d in (("qtd_letras", "esp_letras", "u"), ("qtd_numeros", "esp_numeros", "v")):
                esp, nomes = unidades.ler_comprimento(getattr(self, e).text(), self._simbolo) * self._mpu, []
                for i in range(int(getattr(self, q).text())):
                    nomes.append(eixos.nome_seguinte(nomes, d))
                saida.append([(n, i * esp) for i, n in enumerate(nomes)])
            return saida
        tab, saida = self.tabela_eixos, ([], [])
        for l in range(tab.rowCount()):
            k = 0 if self._direcao(l) == "u" else 1
            it = tab.item(l, POS)
            ini = it.data(Qt.ItemDataRole.UserRole)
            v = ini[1] if ini and it.text() == ini[0] else unidades.ler_comprimento(it.text(), self._simbolo)
            saida[k].append((tab.item(l, NOME).text().strip(), self._base[k] + v * self._mpu))
        return saida

    def _ok(self):
        try:
            eixos.aplicar_grade(self._sessao, self._historico, *self._listas())
        except ModeloOcupado:
            return self._avisar(self.tr("Modelo ocupado, tente novamente"))
        except eixos.GradeInvalida as e:
            return self._avisar(str(e))
        self.accept()
