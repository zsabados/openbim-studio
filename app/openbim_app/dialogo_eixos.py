# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela Eixos: cria ou edita a grade (letras x números) na unidade mostrada; o OK grava num passo só (spec F2-S03 §2.7, §3.2)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from openbim_app import eixos, unidades
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import (
    DelegateTabelaV4, ERRO_CELULA_ROLE, FONTE_MONO, TOKENS, cabecalho_dialogo, icone_cor, qss_dialogo_v4,
)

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
        self.setStyleSheet(qss_dialogo_v4())
        self._mono = QFont(FONTE_MONO)
        self._mono.setPixelSize(12)

        self.tabela_eixos = QTableWidget(0, 3)
        self.tabela_eixos.setObjectName("tabela_eixos")
        self.tabela_eixos.setHorizontalHeaderLabels([self.tr("Direção"), self.tr("Nome"), self.tr("Posição (%1)").replace("%1", simbolo)])
        self.tabela_eixos.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tabela_eixos.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tabela_eixos.setShowGrid(False)
        self.tabela_eixos.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tabela_eixos.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tabela_eixos.setItemDelegate(DelegateTabelaV4(self.tabela_eixos))
        self.tabela_eixos.verticalHeader().hide()
        self.tabela_eixos.verticalHeader().setDefaultSectionSize(34)
        hh = self.tabela_eixos.horizontalHeader()
        hh.setFixedHeight(32)
        hh.setHighlightSections(False)
        hh.setStretchLastSection(False)
        for col, modo_col in ((DIR, QHeaderView.ResizeMode.Fixed), (NOME, QHeaderView.ResizeMode.Stretch), (POS, QHeaderView.ResizeMode.Fixed)):
            hh.setSectionResizeMode(col, modo_col)
            if hi := self.tabela_eixos.horizontalHeaderItem(col):
                hi.setTextAlignment((Qt.AlignmentFlag.AlignRight if col == POS else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
        self.tabela_eixos.setColumnWidth(DIR, 140)
        self.tabela_eixos.setColumnWidth(POS, 160)
        self.tabela_eixos.itemChanged.connect(lambda _i: self._atualizar())
        self.btn_acrescentar = self._botao("btn_acrescentar", self.tr("Acrescentar eixo"), self._acrescentar)
        self.btn_apagar_eixo = self._botao("btn_apagar_eixo", self.tr("Apagar eixo"), self._apagar)
        self.btn_apagar_eixo.setProperty("classe", "danger")
        self.btn_renumerar = self._botao("btn_renumerar", self.tr("Renumerar"), self._renumerar)
        self.rotulo_motivo = QLabel()
        self.rotulo_motivo.setObjectName("rotulo_motivo")
        self.rotulo_motivo.setStyleSheet(f"color: {TOKENS['danger']}; font-size: 12px; font-weight: 500;")
        self._linha_erro = QWidget()
        self._linha_erro.setObjectName("err_row")
        el = QHBoxLayout(self._linha_erro)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(6)
        ico_warn = QLabel(self._linha_erro)
        ico_warn.setPixmap(icone_cor("warn", 14, TOKENS["danger"]).pixmap(QSize(14, 14), 2.0))
        el.addWidget(ico_warn, 0, Qt.AlignmentFlag.AlignVCenter)
        el.addWidget(self.rotulo_motivo, 0, Qt.AlignmentFlag.AlignVCenter)
        el.addStretch(1)
        self.rotulo_previa_eixos = QLabel()
        self.rotulo_previa_eixos.setObjectName("rotulo_previa_eixos")
        self.btn_ok = self.btn_criar = self._botao("btn_ok", self.tr("Criar grade") if self.modo == "criar" else self.tr("Salvar eixos"), self._ok)
        self.btn_cancelar = self._botao("btn_cancelar", self.tr("Cancelar"), self.reject)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)
        raiz.addWidget(cabecalho_dialogo(self, self.tr("Eixos · Editar grade") if g is not None else self.tr("Eixos · Criar grade"), "ex", self.reject))
        corpo = QWidget(self)
        corpo.setObjectName("modal_body")
        cl = QVBoxLayout(corpo)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.setSpacing(12)
        if self.modo == "criar":
            self.tabela_eixos.hide()
            cl.setSpacing(0)
            numero_m = lambda v: unidades.numero(v / self._mpu, simbolo)
            grupos = (
                (self.tr("Eixos em Letras (A, B, C…)"), (
                    ("qtd_letras", self.tr("Quantidade"), self.tr("Número de eixos verticais"), "3"),
                    ("esp_letras", self.tr("Espaçamento (%1)").replace("%1", simbolo), self.tr("Distância entre eixos seguidos"), numero_m(4.0)),
                )),
                (self.tr("Eixos em Números (1, 2, 3…)"), (
                    ("qtd_numeros", self.tr("Quantidade"), self.tr("Número de eixos horizontais"), "3"),
                    ("esp_numeros", self.tr("Espaçamento (%1)").replace("%1", simbolo), self.tr("Distância entre eixos seguidos"), numero_m(3.5)),
                )),
            )
            for idx_g, (cab_txt, linhas_g) in enumerate(grupos):
                if idx_g:
                    cl.addSpacing(8)
                hd = QLabel(cab_txt, corpo)
                hd.setObjectName("group_hd")
                cl.addWidget(hd)
                for campo, titulo_l, desc_l, txt in linhas_g:
                    fr = QFrame(corpo)
                    fr.setObjectName("pref_row")
                    hl = QHBoxLayout(fr)
                    hl.setContentsMargins(0, 10, 0, 10)
                    hl.setSpacing(16)
                    vl = QVBoxLayout()
                    vl.setContentsMargins(0, 0, 0, 0)
                    vl.setSpacing(3)
                    t1 = QLabel(titulo_l, fr)
                    t1.setObjectName("pref_titulo")
                    t2 = QLabel(desc_l, fr)
                    t2.setObjectName("pref_desc")
                    vl.addWidget(t1)
                    vl.addWidget(t2)
                    e = QLineEdit(txt, fr)
                    e.setObjectName(campo)
                    e.setFixedSize(92, 28)
                    e.setFont(self._mono)
                    e.setAlignment(Qt.AlignmentFlag.AlignRight)
                    e.textChanged.connect(lambda _t: self._atualizar())
                    setattr(self, campo, e)
                    hl.addLayout(vl, 1)
                    hl.addWidget(e, 0, Qt.AlignmentFlag.AlignVCenter)
                    cl.addWidget(fr)
            cl.addSpacing(8)
            cl.addWidget(self._linha_erro)
            cl.addStretch(1)
            self.btn_acrescentar.hide()
            self.btn_apagar_eixo.hide()
            self.btn_renumerar.hide()
        else:
            topo = QHBoxLayout()
            topo.setSpacing(6)
            for w in (self.btn_acrescentar, self.btn_apagar_eixo, self.btn_renumerar):
                topo.addWidget(w)
            topo.addStretch(1)
            cl.addLayout(topo)
            cl.addWidget(self.tabela_eixos, 1)
            cl.addWidget(self._linha_erro)
            if self.modo == "editar":
                for direcao, lado, base in ((self.tr("Letras"), g.eixos_u, self._base[0]), (self.tr("Números"), g.eixos_v, self._base[1])):
                    for e in lado:
                        self._linha(direcao, e.nome, (e.posicao - base) / self._mpu)
        raiz.addWidget(corpo, 1)
        foot = QFrame(self)
        foot.setObjectName("modal_foot")
        base_lay = QHBoxLayout(foot)
        base_lay.setContentsMargins(20, 12, 20, 12)
        base_lay.setSpacing(8)
        base_lay.addWidget(self.rotulo_previa_eixos, 1)
        base_lay.addWidget(self.btn_ok)
        base_lay.addWidget(self.btn_cancelar)
        raiz.addWidget(foot)
        self.setMinimumSize(360, 340)
        self.resize(480, 450) if self.modo == "criar" else self.resize(680, 400)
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
                it.setFont(self._mono)
            it.setTextAlignment((Qt.AlignmentFlag.AlignRight if c == POS else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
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
                it = tab.item(l, c)
                it.setData(ERRO_CELULA_ROLE, bool(m))
                it.setBackground(QColor(TOKENS["danger-bg"]) if m else QColor(Qt.GlobalColor.transparent))
                it.setToolTip(m)
                motivos += [m] if m else []
        if self.modo == "criar":
            motivos += [m for c in CAMPOS if (m := self.motivo(c))]
            try:
                nl, nn = int(self.qtd_letras.text().strip()), int(self.qtd_numeros.text().strip())
                prev = self.tr("Grade %1 × %2 (%3 cruzamentos)").replace("%1", str(nl)).replace("%2", str(nn)).replace("%3", str(nl * nn)) if nl >= 0 and nn >= 0 else ""
            except ValueError:
                prev = ""
            self.rotulo_previa_eixos.setText(prev)
        else:
            nu = sum(1 for l in range(tab.rowCount()) if self._direcao(l) == "u")
            nv = tab.rowCount() - nu
            self.rotulo_previa_eixos.setText(self.tr("%1 eixos (%2 letras · %3 números)").replace("%1", str(nu + nv)).replace("%2", str(nu)).replace("%3", str(nv)))
        fora = self.modo == "fora"
        if fora:
            motivos.append(self.tr("A grade veio de outro programa e não pode ser editada aqui."))
        elif self.modo == "editar":
            if len({self._direcao(l) for l in range(tab.rowCount())}) < 2:
                motivos.append(self.tr("Cada direção precisa de ao menos um eixo."))
        elif not any(self.motivo(c) for c in CAMPOS) and "0" in (self.qtd_letras.text().strip(), self.qtd_numeros.text().strip()):
            motivos.append(self.tr("Cada direção precisa de ao menos um eixo."))
        self.rotulo_motivo.setText(motivos[0] if motivos else "")
        self._linha_erro.setVisible(bool(self.rotulo_motivo.text()))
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
