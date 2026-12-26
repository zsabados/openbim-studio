# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel Níveis: tabela de níveis do edifício, editada na unidade mostrada; o OK grava tudo num passo só (spec F2-S03 §2.4, §2.6)."""
from __future__ import annotations

import ifcopenshell.util.unit as ifc_unit
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from openbim_app import niveis, unidades
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import (
    DelegateTabelaV4, ERRO_CELULA_ROLE, FONTE_MONO, TOKENS, cabecalho_dialogo, icone_cor, qss_dialogo_v4,
)

NOME, COTA, ALTURA = 1, 2, 3
APAGAR_JUNTO = object()  # resposta de escolher_destino: apagar as peças junto com o nível


class DialogoNiveis(QDialog):
    def __init__(self, sessao, historico, simbolo, metros_por_unidade, *, selecionado=None, parent=None, avisar=None, confirmar=None, escolher_destino=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Níveis"))
        self.setModal(True)
        self._sessao, self._historico, self._simbolo = sessao, historico, simbolo
        self._avisar = avisar or (lambda t: QMessageBox.warning(self, self.tr("Níveis"), t))
        self._confirmar = confirmar or self._caixa_confirmar
        self._confirmar_paredes = confirmar or (lambda t: self._caixa_confirmar(t, self.tr("Continuar"), self.tr("Desistir"), detalhe=True))
        self._escolher = escolher_destino or self._perguntar_destino
        with sessao.ler() as f:
            escala, ns = ifc_unit.calculate_unit_scale(f), niveis.ler_niveis(f)
        self._k, self._por_metro = escala / metros_por_unidade, 1.0 / escala  # arquivo -> mostrado; unidades do arquivo por metro
        self._rows = [[n.guid, n.nome, n.cota * self._k] for n in reversed(ns)]  # [chave, nome, cota mostrada], do mais alto ao mais baixo
        self._base = {n.guid: n.cota for n in ns}  # cota no arquivo de cada chave ao abrir (inseridos: a sugerida)
        self._nome0 = {n.guid: n.nome for n in ns}
        self._apagados = []  # chaves de níveis do arquivo tirados da tabela
        self._ins, self._erros, self._bloq = {}, {}, False  # inseridos: chave -> (vizinho, acima); erros de leitura: (linha, coluna) -> (texto, motivo)

        self.setStyleSheet(qss_dialogo_v4())
        self._mono = QFont(FONTE_MONO)
        self._mono.setPixelSize(12)
        self.tabela_niveis = QTableWidget(0, 4)
        self.tabela_niveis.setObjectName("tabela_niveis")
        self.tabela_niveis.setHorizontalHeaderLabels([self.tr("Nº"), self.tr("Nome"), self.tr("Cota (%1)").replace("%1", simbolo), self.tr("Altura (%1)").replace("%1", simbolo)])
        self.tabela_niveis.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tabela_niveis.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tabela_niveis.setShowGrid(False)
        self.tabela_niveis.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tabela_niveis.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tabela_niveis.setItemDelegate(DelegateTabelaV4(self.tabela_niveis))
        self.tabela_niveis.verticalHeader().hide()
        self.tabela_niveis.verticalHeader().setDefaultSectionSize(34)
        cab = self.tabela_niveis.horizontalHeader()
        cab.setFixedHeight(32)
        cab.setHighlightSections(False)
        cab.setStretchLastSection(False)
        for col, modo_col in ((0, QHeaderView.ResizeMode.Fixed), (NOME, QHeaderView.ResizeMode.Stretch), (COTA, QHeaderView.ResizeMode.Fixed), (ALTURA, QHeaderView.ResizeMode.Fixed)):
            cab.setSectionResizeMode(col, modo_col)
            if hi := self.tabela_niveis.horizontalHeaderItem(col):
                hi.setTextAlignment((Qt.AlignmentFlag.AlignLeft if col == NOME else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignVCenter)
        self.tabela_niveis.setColumnWidth(0, 56)
        self.tabela_niveis.setColumnWidth(COTA, 120)
        self.tabela_niveis.setColumnWidth(ALTURA, 120)
        self.tabela_niveis.setMinimumHeight(120)
        self.tabela_niveis.itemChanged.connect(self._ao_editar)
        self.btn_inserir_acima = self._botao("btn_inserir_acima", self.tr("Inserir acima"), lambda: self._inserir(True))
        self.btn_inserir_abaixo = self._botao("btn_inserir_abaixo", self.tr("Inserir abaixo"), lambda: self._inserir(False))
        self.btn_apagar_nivel = self._botao("btn_apagar_nivel", self.tr("Apagar nível"), self._apagar_linha)
        self.btn_apagar_nivel.setProperty("classe", "danger")
        seg = QFrame()
        seg.setObjectName("seg_group")
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(2, 2, 2, 2)
        sl.setSpacing(2)
        self.modo_so_este = self._botao("modo_so_este", self.tr("Mover só este"), lambda: None)
        self.modo_este_e_cima = self._botao("modo_este_e_cima", self.tr("Este e os de cima"), lambda: None)
        self.modo_so_este.setCheckable(True)
        self.modo_este_e_cima.setCheckable(True)
        self.modo_so_este.setChecked(True)
        grupo = QButtonGroup(seg)
        grupo.setExclusive(True)
        for w in (self.modo_so_este, self.modo_este_e_cima):
            grupo.addButton(w)
            sl.addWidget(w)
        self.rotulo_previa = QLabel()
        self.rotulo_previa.setObjectName("rotulo_previa")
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
        self.btn_ok = self._botao("btn_ok", self.tr("Salvar níveis"), self._ok)
        self.btn_cancelar = self._botao("btn_cancelar", self.tr("Cancelar"), self.reject)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)
        raiz.addWidget(cabecalho_dialogo(self, self.tr("Níveis"), "nv", self.reject))
        corpo = QWidget(self)
        corpo.setObjectName("modal_body")
        cl = QVBoxLayout(corpo)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.setSpacing(12)
        topo = QHBoxLayout()
        topo.setSpacing(6)
        for w in (self.btn_inserir_acima, self.btn_inserir_abaixo, self.btn_apagar_nivel):
            topo.addWidget(w)
        topo.addStretch(1)
        topo.addWidget(seg)
        cl.addLayout(topo)
        cl.addWidget(self.tabela_niveis, 1)
        cl.addWidget(self._linha_erro)
        raiz.addWidget(corpo, 1)
        foot = QFrame(self)
        foot.setObjectName("modal_foot")
        base = QHBoxLayout(foot)
        base.setContentsMargins(20, 12, 20, 12)
        base.setSpacing(8)
        base.addWidget(self.rotulo_previa, 1)
        base.addWidget(self.btn_ok)
        base.addWidget(self.btn_cancelar)
        raiz.addWidget(foot)
        self.resize(680, 390)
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
                f = lambda i: self._fmt(rows[i][2], True) + " (" + rows[i][1] + ")"
                a, b = (f(i) if 0 <= i < len(rows) else None for i in (linha + 1, linha - 1))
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
                if c in (0, COTA, ALTURA):
                    it.setFont(self._mono)
                it.setTextAlignment((Qt.AlignmentFlag.AlignLeft if c == NOME else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignVCenter)
                m = self.motivo(l, c)
                it.setData(ERRO_CELULA_ROLE, bool(m))
                it.setBackground(QColor(TOKENS["danger-bg"]) if m else QColor(Qt.GlobalColor.transparent))
                it.setToolTip(m)
        self._bloq = False
        self._atualizar()

    def _atualizar(self):
        ok = not any(self.motivo(l, c) for l in range(len(self._rows)) for c in (NOME, COTA, ALTURA))
        self.btn_ok.setEnabled(ok)
        self.btn_apagar_nivel.setEnabled(len(self._rows) > 1)
        self.rotulo_motivo.setText(next((m for l in range(len(self._rows)) for c in (NOME, COTA, ALTURA) if (m := self.motivo(l, c))), ""))
        self._linha_erro.setVisible(bool(self.rotulo_motivo.text()))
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

    def _apagar_linha(self):
        l = self.tabela_niveis.currentRow()
        if l < 0 or len(self._rows) < 2:
            return
        chave, viz = self._rows.pop(l)[0], None
        if isinstance(chave, str):
            self._apagados.append(chave)
        else:
            viz = self._ins.pop(chave)
            for k, v in self._ins.items():  # filhos do inserido passam ao vizinho dele, do mesmo lado
                if v[0] == chave:
                    self._ins[k] = viz
        self._erros.clear()
        self._render()
        self.tabela_niveis.selectRow(min(l, len(self._rows) - 1))

    def _caixa_confirmar(self, t, aceitar=None, recusar=None, detalhe=False):
        if detalhe:  # lista longa de Name vai ao detalhe (recolhido): a caixa não estoura a tela
            cx = QMessageBox(QMessageBox.Icon.Question, self.tr("Níveis"), self._curto, parent=self)
            cx.setDetailedText(t)
        else:
            cx = QMessageBox(QMessageBox.Icon.Question, self.tr("Níveis"), t, parent=self)
        cx.addButton(aceitar or self.tr("Continuar"), QMessageBox.ButtonRole.AcceptRole)
        cx.addButton(recusar or self.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        cx.exec()
        return cx.buttonRole(cx.clickedButton()) == QMessageBox.ButtonRole.AcceptRole

    def _perguntar_destino(self, nome, n, destinos):
        d = QDialog(self)
        d.setWindowTitle(self.tr("Níveis"))
        caixa = QComboBox()
        caixa.addItems(destinos)
        resp = []
        lay = QVBoxLayout(d)  # Cancelar aqui só volta ao painel: a linha apagada segue fora da tabela até o Cancelar do painel desfazer tudo
        lay.addWidget(QLabel((self.tr("O nível %1 tem %2 peças.") if n != 1 else self.tr("O nível %1 tem %2 peça.")).replace("%1", nome).replace("%2", str(n))))
        lay.addWidget(QLabel(self.tr("Mover as %1 peças para:").replace("%1", str(n)) if n != 1 else self.tr("Mover a peça para:")))
        lay.addWidget(caixa)
        bs = QHBoxLayout()
        for t, v in ((self.tr("Mover"), lambda: caixa.currentText()), (self.tr("Apagar junto"), lambda: APAGAR_JUNTO), (self.tr("Cancelar"), lambda: None)):
            b = QPushButton(t)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, v=v: (resp.append(v()), d.accept()))
            bs.addWidget(b)
        lay.addLayout(bs)
        d.exec()
        return resp[0] if resp else None

    # --- gravação ---
    def _plano(self, destinos=None):
        destinos = destinos or {}  # chave do apagado -> nome do destino | APAGAR_JUNTO
        mapa, plano = {k: k for k in self._nome0}, []
        nomes = {r[0]: r[1].strip() for r in self._rows}
        plano += [niveis.Renomear(k, nomes[k]) for k, n in self._nome0.items() if k in nomes and nomes[k] != n]
        for k, (viz, acima) in self._ins.items():
            plano.append(niveis.Inserir(mapa[viz], acima, nomes[k], self._base[k]))
            mapa[k] = ("novo", len(plano) - 1)
        mudou = [(self._base[k], k, c / self._k) for k, _n, c in self._rows if abs(c / self._k - self._base[k]) > 1e-9 * max(1.0, abs(self._base[k]))]
        baixam = sorted((m for m in mudou if m[2] < m[0]), key=lambda m: m[0])  # primeiro quem desce (de baixo para cima), depois quem sobe (de cima para baixo): nunca cruza no meio
        sobem = sorted((m for m in mudou if m[2] > m[0]), key=lambda m: m[0], reverse=True)
        por_nome = {nomes[k]: k for k in nomes}
        apagar = [niveis.Apagar(k, mapa.get(por_nome.get(destinos.get(k)))) for k in self._apagados]  # por último: o resto ainda vê os níveis
        return plano + [niveis.MudarCota(mapa[k], c, False) for _b, k, c in baixam + sobem] + apagar

    def _texto_paredes(self, pv):  # pergunta única, última: invertidas e depois soltas, com o Name de cada uma
        partes, curtas = [], []
        for lista, um, varias in ((pv.invertidas, self.tr("1 parede mantém a altura de antes (topo abaixo da base, ou porta ou janela que não cabe)"),
                                   self.tr("%1 paredes mantêm a altura de antes (topo abaixo da base, ou porta ou janela que não cabe)")),
                                  (pv.soltas, self.tr("1 parede deixa de acompanhar o nível"), self.tr("%1 paredes deixam de acompanhar o nível"))):
            if lista:
                frase = um if len(lista) == 1 else varias.replace("%1", str(len(lista)))
                curtas.append(frase + ".")
                partes.append(frase + ": " + ", ".join(n or self.tr("(sem nome)") for _g, n in lista) + ".")
        self._curto = " ".join(curtas) + " " + self.tr("Continuar?")  # sem nomes: a caixa fica pequena; a lista vai ao detalhe
        return " ".join(partes) + " " + self.tr("Continuar?") if partes else ""

    def _ok(self):
        destinos = {}
        try:
            with self._sessao.ler(espera=0) as f:
                pecas = {k: len(niveis._pecas(f, niveis.dependentes(f, k)) - {a.GlobalId for a in niveis._plantas(f, f.by_guid(k))})
                         for k in self._apagados}
                desenhos = sum(len(niveis.desenhos_do_nivel(f, f.by_guid(k))) for k in self._apagados)
        except ModeloOcupado:
            return self._avisar(self.tr("Modelo ocupado, tente novamente"))
        for k, n in pecas.items():
            if n:  # a pergunta vem fora da leitura: não segura o modelo
                destinos[k] = self._escolher(self._nome0[k], n, [r[1].strip() for r in self._rows])
                if destinos[k] is None:
                    return
        plano = self._plano(destinos)
        if plano:
            try:
                with self._sessao.ler(espera=0) as f:
                    pv = niveis.previa(f, plano, self._historico._lat)
                n, a = sum(pv.movidos.values()), sum(pv.apagados.values())
                if n and not self._confirmar(self.tr("%1 elementos serão movidos. Continuar?").replace("%1", str(n))):
                    return
                junto = self.tr(" junto com o nível %1").replace("%1", self._nome0[self._apagados[0]]) if len(self._apagados) == 1 else ""
                if a and not self._confirmar((self.tr("%1 elementos serão apagados") if a != 1 else self.tr("1 elemento será apagado")).replace("%1", str(a)) + junto + self.tr(". Continuar?")):
                    return
                if desenhos and not self._confirmar((self.tr("%1 desenhos 2D serão apagados. Continuar?") if desenhos != 1
                                                     else self.tr("1 desenho 2D será apagado. Continuar?")).replace("%1", str(desenhos))):
                    return
                if (txt := self._texto_paredes(pv)) and not self._confirmar_paredes(txt):
                    return
                niveis.aplicar(self._sessao, self._historico, plano)
            except ModeloOcupado:
                return self._avisar(self.tr("Modelo ocupado, tente novamente"))
            except niveis.NivelInvalido as e:
                return self._avisar(self.tr(str(e)))
        self.accept()
