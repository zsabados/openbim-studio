# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel Níveis: tabela de níveis do edifício, editada na unidade mostrada; o OK grava tudo num passo só (spec F2-S03 §2.4, §2.6)."""
from __future__ import annotations

import ifcopenshell.util.unit as ifc_unit
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QHBoxLayout, QLabel, QMessageBox, QHeaderView, QPushButton, QRadioButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from openbim_app import niveis, unidades
from openbim_app.sessao_modelo import ModeloOcupado

NOME, COTA, ALTURA = 1, 2, 3


class DialogoNiveis(QDialog):
    def __init__(self, sessao, historico, simbolo, metros_por_unidade, *, selecionado=None, parent=None, avisar=None, confirmar=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Níveis"))
        self.setModal(True)
        self._sessao, self._historico, self._simbolo = sessao, historico, simbolo
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self.tr("Níveis"), t))
        self._confirmar = confirmar or (lambda t: QMessageBox.question(self, self.tr("Níveis"), t) == QMessageBox.StandardButton.Yes)
        with sessao.ler() as f:
            escala, ns = ifc_unit.calculate_unit_scale(f), niveis.ler_niveis(f)
        self._k, self._por_metro = escala / metros_por_unidade, 1.0 / escala  # arquivo -> mostrado; unidades do arquivo por metro
        self._rows = [[n.guid, n.nome, n.cota * self._k] for n in reversed(ns)]  # [chave, nome, cota mostrada], do mais alto ao mais baixo
        self._base = {n.guid: n.cota for n in ns}  # cota no arquivo de cada chave ao abrir (inseridos: a sugerida)
        self._nome0 = {n.guid: n.nome for n in ns}
        self._ins, self._erros, self._bloq = {}, {}, False  # inseridos: chave -> (vizinho, acima); erros de leitura: (linha, coluna) -> (texto, motivo)

        self.tabela_niveis = QTableWidget(0, 4)
        self.tabela_niveis.setObjectName("tabela_niveis")
        self.tabela_niveis.setHorizontalHeaderLabels([self.tr("Nº"), self.tr("Nome"), self.tr("Cota (%1)").replace("%1", simbolo), self.tr("Altura (%1)").replace("%1", simbolo)])
        self.tabela_niveis.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tabela_niveis.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tabela_niveis.verticalHeader().hide()
        cab = self.tabela_niveis.horizontalHeader()
        cab.setStretchLastSection(False)
        cab.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        cab.setSectionResizeMode(NOME, QHeaderView.ResizeMode.Stretch)
        self.tabela_niveis.setMinimumHeight(120)
        self.tabela_niveis.setStyleSheet("QTableWidget::item:focus { border: none; outline: none; }")  # sem moldura de foco na célula
        self.tabela_niveis.itemChanged.connect(self._ao_editar)
        self.btn_inserir_acima = self._botao("btn_inserir_acima", self.tr("Inserir acima"), lambda: self._inserir(True))
        self.btn_inserir_abaixo = self._botao("btn_inserir_abaixo", self.tr("Inserir abaixo"), lambda: self._inserir(False))
        self.modo_so_este = QRadioButton(self.tr("Mover só este nível"))
        self.modo_este_e_cima = QRadioButton(self.tr("Mover este nível e os de cima"))
        self.modo_so_este.setObjectName("modo_so_este")
        self.modo_este_e_cima.setObjectName("modo_este_e_cima")
        self.modo_so_este.setChecked(True)
        grupo = QButtonGroup(self)
        grupo.addButton(self.modo_so_este)
        grupo.addButton(self.modo_este_e_cima)
        self.rotulo_previa = QLabel()
        self.rotulo_previa.setObjectName("rotulo_previa")
        self.rotulo_motivo = QLabel()
        self.rotulo_motivo.setObjectName("rotulo_motivo")
        self.rotulo_motivo.setStyleSheet("color: #b03030;")
        self.btn_ok = self._botao("btn_ok", self.tr("OK"), self._ok)
        self.btn_cancelar = self._botao("btn_cancelar", self.tr("Cancelar"), self.reject)

        topo, base = QHBoxLayout(), QHBoxLayout()
        for w in (self.btn_inserir_acima, self.btn_inserir_abaixo):
            topo.addWidget(w)
        topo.addStretch()
        for w in (self.modo_so_este, self.modo_este_e_cima):
            topo.addWidget(w)
        base.addWidget(self.rotulo_previa, 1)
        base.addWidget(self.btn_ok)
        base.addWidget(self.btn_cancelar)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabela_niveis)
        lay.addLayout(topo)
        lay.addWidget(self.rotulo_motivo)
        lay.addLayout(base)
        self.resize(640, 360)
        self._render()
        self.tabela_niveis.setCurrentItem(None)  # sem célula azul de foco ao abrir
        for i, r in enumerate(self._rows):
            if r[0] == selecionado:
                self.tabela_niveis.selectRow(i)

    def _botao(self, nome, texto, fn):
        b = QPushButton(texto)
        b.setObjectName(nome)
        b.setAutoDefault(False)
        b.clicked.connect(lambda _c=False: fn())
        return b

    # --- texto e validação ---
    def _fmt(self, v, sinal=False):
        t = unidades.numero(v, self._simbolo)
        return "+" + t if sinal and not t.startswith("-") and t.strip("0,") else t

    def _altura(self, l):
        return self._rows[l - 1][2] - self._rows[l][2]

    def motivo(self, linha, coluna) -> str:
        if (linha, coluna) in self._erros:
            return self._erros[(linha, coluna)][1]
        rows = self._rows
        if coluna == NOME:
            nome = rows[linha][1].strip()
            if not 0 < len(nome) <= 255:
                return self.tr("O nome não pode ficar vazio.")
            return self.tr("Já existe um nível com este nome.") if any(i != linha and r[1].strip() == nome for i, r in enumerate(rows)) else ""
        if coluna == COTA:
            cima = rows[linha - 1][2] if linha > 0 else None
            baixo = rows[linha + 1][2] if linha + 1 < len(rows) else None
            if (cima is not None and rows[linha][2] >= cima) or (baixo is not None and rows[linha][2] <= baixo):
                a, b = (self._fmt(x, True) if x is not None else None for x in (baixo, cima))
                if a and b:
                    return self.tr("A cota deve ficar entre %1 e %2.").replace("%1", a).replace("%2", b)
                return (self.tr("A cota deve ficar abaixo de %1.").replace("%1", b) if b else self.tr("A cota deve ficar acima de %1.").replace("%1", a))
        if coluna == ALTURA and linha > 0 and self._altura(linha) <= 0:
            return self.tr("A altura deve ser maior que zero.")
        return ""

    # --- tabela ---
    def _render(self):
        self._bloq = True
        tab = self.tabela_niveis
        tab.setRowCount(len(self._rows))
        for l, (_k, nome, cota) in enumerate(self._rows):
            textos = (str(len(self._rows) - l), nome, self._fmt(cota, True), self._fmt(self._altura(l)) if l else "")
            for c, t in enumerate(textos):
                it = tab.item(l, c)
                if it is None:
                    it = QTableWidgetItem()
                    tab.setItem(l, c, it)
                it.setText(self._erros[(l, c)][0] if (l, c) in self._erros else t)
                ed = Qt.ItemFlag.ItemIsEditable if c and (c < ALTURA or l) else Qt.ItemFlag(0)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | ed)
                m = self.motivo(l, c)
                it.setBackground(QColor("#f8c8c8") if m else QColor(Qt.GlobalColor.transparent))
                it.setToolTip(m)
        self._bloq = False
        self._atualizar()

    def _atualizar(self):
        ok = not any(self.motivo(l, c) for l in range(len(self._rows)) for c in (NOME, COTA, ALTURA))
        self.btn_ok.setEnabled(ok)
        self.rotulo_motivo.setText(next((m for l in range(len(self._rows)) for c in (NOME, COTA, ALTURA) if (m := self.motivo(l, c))), ""))
        n = 0
        if ok:
            try:
                with self._sessao.ler(espera=0) as f:
                    n = sum(niveis.previa(f, self._plano()).movidos.values())
            except (niveis.NivelInvalido, ModeloOcupado):
                n = 0
        self.rotulo_previa.setText((self.tr("%1 elementos serão movidos.") if n != 1 else self.tr("%1 elemento será movido.")).replace("%1", str(n)) if n else "")

    def _ao_editar(self, item):
        if self._bloq:
            return
        l, c = item.row(), item.column()
        if c == NOME:
            self._rows[l][1] = item.text()
        elif c in (COTA, ALTURA):
            try:
                v = unidades.ler_comprimento(item.text(), self._simbolo)
            except ValueError:
                self._erros[(l, c)] = (item.text(), self.tr("Número inválido."))
                return self._render()
            self._erros.pop((l, c), None)
            if c == COTA:
                self._definir_cota(l, v)
            else:
                self._erros.pop((l - 1, COTA), None)
                self._definir_cota(l - 1, self._rows[l][2] + v)
        self._render()

    def _definir_cota(self, j, v):
        dz = v - self._rows[j][2]
        for i in range(j if self.modo_este_e_cima.isChecked() else 0):  # as linhas de cima andam junto
            self._rows[i][2] += dz
        self._rows[j][2] = v

    def _inserir(self, acima):
        sel = self.tabela_niveis.currentRow()
        l = sel if sel >= 0 else (0 if acima else len(self._rows) - 1)
        viz = self._rows[l][0]
        nomes, nome, n = {r[1] for r in self._rows}, self.tr("Novo nível"), 1
        while nome in nomes:
            n += 1
            nome = self.tr("Novo nível") + f" {n}"
        chave = ("ins", len(self._ins))
        atual = [niveis.Nivel(r[0], r[1], r[2] / self._k) for r in self._rows]
        base = [niveis.Nivel(k, "", c) for k, c in self._base.items()]
        self._base[chave] = niveis.sugerir_cota(base, viz, acima, self._por_metro)
        self._ins[chave] = (viz, acima)
        self._rows.insert(l if acima else l + 1, [chave, nome, niveis.sugerir_cota(atual, viz, acima, self._por_metro) * self._k])
        self._erros.clear()
        self._render()
        self.tabela_niveis.selectRow(l if acima else l + 1)

    # --- gravação ---
    def _plano(self):
        mapa, plano = {r[0]: r[0] for r in self._rows if isinstance(r[0], str)}, []
        nomes = {r[0]: r[1].strip() for r in self._rows}
        plano += [niveis.Renomear(k, nomes[k]) for k, n in self._nome0.items() if nomes[k] != n]
        for k, (viz, acima) in self._ins.items():
            plano.append(niveis.Inserir(mapa[viz], acima, nomes[k], self._base[k]))
            mapa[k] = ("novo", len(plano) - 1)
        mudou = [(self._base[k], k, c / self._k) for k, _n, c in self._rows if abs(c / self._k - self._base[k]) > 1e-9 * max(1.0, abs(self._base[k]))]
        baixam = sorted((m for m in mudou if m[2] < m[0]), key=lambda m: m[0])  # primeiro quem desce (de baixo para cima), depois quem sobe (de cima para baixo): nunca cruza no meio
        sobem = sorted((m for m in mudou if m[2] > m[0]), key=lambda m: m[0], reverse=True)
        return plano + [niveis.MudarCota(mapa[k], c, False) for _b, k, c in baixam + sobem]

    def _ok(self):
        plano = self._plano()
        if plano:
            try:
                with self._sessao.ler(espera=0) as f:
                    n = sum(niveis.previa(f, plano).movidos.values())
                if n and not self._confirmar(self.tr("%1 elementos serão movidos. Continuar?").replace("%1", str(n))):
                    return
                niveis.aplicar(self._sessao, self._historico, plano)
            except ModeloOcupado:
                return self._avisar(self.tr("Modelo ocupado, tente novamente"))
            except niveis.NivelInvalido as e:
                return self._avisar(self.tr(str(e)))
        self.accept()
