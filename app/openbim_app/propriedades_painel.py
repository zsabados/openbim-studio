# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel lateral direito 'Propriedades' (QDockWidget) para exibir uma `Ficha`."""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QEvent, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDockWidget, QHeaderView, QLabel, QLineEdit, QPushButton,
    QStackedWidget, QTreeView, QVBoxLayout, QWidget,
)

from openbim_app.tema import TOKENS, qss_painel, titulo_painel
from openbim_app.painel_campos import PainelCampos
from openbim_app.painel_esquadria import PainelEsquadria
from openbim_app.painel_estrutura import PainelEstrutura
from openbim_app.painel_parede import PainelParede
from openbim_app.painel_forro import PainelForro
from openbim_app.painel_piso import PainelPiso
from openbim_app.painel_rodape import PainelRodape
from openbim_app.painel_nivel import PainelNivel
from openbim_app.painel_vista import PainelVista
from openbim_app.propriedades_modelo import Ficha, Linha, grupo_prioritario

_PAPEL_NOME_GRUPO = Qt.ItemDataRole.UserRole + 1
_MIN_LARGURA_NOME = 64
_MIN_LARGURA_VALOR = 80


def _normalizar(texto: str) -> str:
    """Remove acentos e normaliza caixa para comparacao insensivel."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()


def _formatar_linha(linha: Linha) -> tuple[str, str]:
    """Retorna os textos (nome, valor) formatados para exibicao na arvore."""
    valor = f"{linha.valor} {linha.unidade}" if linha.unidade else linha.valor
    return linha.nome, valor


class PainelPropriedades(QDockWidget):
    """Painel lateral direito 'Propriedades' com cabecalho, busca e arvore de grupos."""

    def __init__(self, parent=None):
        super().__init__(self.tr("Propriedades"), parent)
        self.setObjectName("PainelPropriedades")
        self._ficha: Ficha | None = None
        self._grupos_fechados: set[str] = set()
        self._grupos_vistos: set[str] = set()
        self._reconstruindo = False
        self._ajustando_colunas = False
        self._viewport_pronto = False
        self._largura_nome = 112

        conteudo = QWidget(self)
        layout = QVBoxLayout(conteudo)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.setTitleBarWidget(titulo_painel(self.tr("Ajustes"), self))  # windowTitle segue "Propriedades"
        conteudo.setStyleSheet(qss_painel())
        self.lbl_titulo = QLabel(conteudo)
        fonte_titulo = self.lbl_titulo.font()
        fonte_titulo.setBold(True)
        self.lbl_titulo.setFont(fonte_titulo)
        self.lbl_titulo.setWordWrap(True)
        layout.addWidget(self.lbl_titulo)

        self.lbl_subtitulo = QLabel(conteudo)
        self.lbl_subtitulo.setWordWrap(True)  # sem quebra, um nome longo impoe largura minima ao painel
        layout.addWidget(self.lbl_subtitulo)

        self.lbl_tipo = QLabel(conteudo)
        self.lbl_tipo.setWordWrap(True)
        self.lbl_tipo.hide()
        layout.addWidget(self.lbl_tipo)

        self.painel_campos = PainelCampos(conteudo)
        layout.addWidget(self.painel_campos.topo)
        self.painel_parede = PainelParede(conteudo)
        layout.addWidget(self.painel_parede)
        self.painel_piso = PainelPiso(conteudo)
        layout.addWidget(self.painel_piso)
        self.painel_forro = PainelForro(conteudo)
        layout.addWidget(self.painel_forro)
        self.painel_rodape = PainelRodape(conteudo)
        layout.addWidget(self.painel_rodape)
        self.painel_estrutura = PainelEstrutura(conteudo)
        layout.addWidget(self.painel_estrutura)
        self.painel_esquadria = PainelEsquadria(conteudo)
        layout.addWidget(self.painel_esquadria)
        layout.addWidget(self.painel_campos)
        self.painel_nivel = PainelNivel(conteudo)
        layout.addWidget(self.painel_nivel)
        self.painel_vista = PainelVista(conteudo)
        layout.addWidget(self.painel_vista)
        self.btn_salvar_3d = QPushButton(self.tr("Salvar vista 3D"), conteudo)
        self.btn_salvar_3d.hide()
        layout.addWidget(self.btn_salvar_3d, 0, Qt.AlignmentFlag.AlignLeft)
        # tipo e altura são dos campos comuns; os widgets antigos seguem existindo, só escondidos
        for p in (self.painel_parede, self.painel_piso, self.painel_forro, self.painel_rodape,
                  self.painel_estrutura, self.painel_esquadria):
            p.cmb_tipo.hide()
            self.painel_campos.novo_botao_tipo(p.btn_editar_tipo)
            p.cont_tipo.layout().addStretch(1)  # sem a lista, "Editar tipo…" fica à esquerda
        for w in (self.painel_parede.edt_altura, self.painel_parede.rad_fixa, self.painel_parede.rad_nivel):
            w.hide()
        self.painel_estrutura.sem_altura = True

        self.campo_busca = QLineEdit(conteudo)
        self.campo_busca.setPlaceholderText(self.tr("Buscar propriedade..."))
        self.campo_busca.setClearButtonEnabled(True)
        self.campo_busca.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.campo_busca.textChanged.connect(self._reconstruir_modelo)
        self.campo_busca.installEventFilter(self)
        layout.addWidget(self.campo_busca)

        self._pilha = QStackedWidget(conteudo)
        self.lbl_vazio = QLabel(self.tr("Nenhum elemento selecionado."), self._pilha)
        self.lbl_vazio.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_vazio.setWordWrap(True)

        self.arvore_view = QTreeView(self._pilha)
        self._modelo = QStandardItemModel(self.arvore_view)
        self._modelo.setColumnCount(3)
        self.arvore_view.setModel(self._modelo)
        self.arvore_view.setHeaderHidden(False)
        self.arvore_view.setIndentation(14)
        self.arvore_view.setUniformRowHeights(True)
        self.arvore_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.arvore_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._configurar_colunas()
        self.arvore_view.header().sectionResized.connect(self._ao_redimensionar_coluna)
        self.arvore_view.viewport().installEventFilter(self)
        self.arvore_view.collapsed.connect(self._ao_colapsar)
        self.arvore_view.expanded.connect(self._ao_expandir)

        self._sem_ficha = QWidget(self._pilha)  # com a vista no painel a pilha segue ocupando o resto da altura
        self._pilha.addWidget(self.lbl_vazio)
        self._pilha.addWidget(self.arvore_view)
        self._pilha.addWidget(self._sem_ficha)
        self._pilha.setCurrentWidget(self.lbl_vazio)
        layout.addWidget(self._pilha, 1)

        self.setWidget(conteudo)

        self._atalho_busca = QShortcut(QKeySequence.StandardKey.Find, self)
        self._atalho_busca.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._atalho_busca.activated.connect(self.focar_busca)

        self._atalho_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.campo_busca)
        self._atalho_esc.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._atalho_esc.activated.connect(self.campo_busca.clear)

        self._atalho_copiar = QShortcut(QKeySequence.StandardKey.Copy, self.arvore_view)
        self._atalho_copiar.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._atalho_copiar.activated.connect(self._copiar_selecao)

    def eventFilter(self, obj, event) -> bool:
        """Limpa o campo de busca ao pressionar Esc e reaplica limite de coluna ao redimensionar."""
        if obj is self.campo_busca and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.campo_busca.clear()
            return True
        if obj is self.arvore_view.viewport() and event.type() == QEvent.Type.Resize:
            self._viewport_pronto = True
            self._aplicar_largura_nome()
        return super().eventFilter(obj, event)

    def focar_busca(self) -> None:
        """Move o foco para o campo de busca e seleciona o texto atual."""
        self.campo_busca.setFocus()
        self.campo_busca.selectAll()

    def _largura_nome_efetiva(self) -> int:
        """Calcula a largura efetiva da coluna do nome preservando o minimo da coluna de valor."""
        if not self._viewport_pronto:
            return self._largura_nome
        largura_vp = self.arvore_view.viewport().width()
        if largura_vp <= 0:
            return self._largura_nome
        largura_col2 = self.arvore_view.header().sectionSize(2)
        limite = max(_MIN_LARGURA_NOME, largura_vp - _MIN_LARGURA_VALOR - largura_col2)
        return min(self._largura_nome, limite)

    def _aplicar_largura_nome(self) -> None:
        """Aplica a largura efetiva na coluna 0 sem sobrescrever `_largura_nome`."""
        efetiva = self._largura_nome_efetiva()
        if self.arvore_view.header().sectionSize(0) == efetiva:
            return
        self._ajustando_colunas = True
        try:
            self.arvore_view.setColumnWidth(0, efetiva)
        finally:
            self._ajustando_colunas = False

    def _ao_redimensionar_coluna(self, indice: int, _antigo: int, novo: int) -> None:
        if self._ajustando_colunas or self._reconstruindo:
            return
        if indice == 0:
            self._largura_nome = max(_MIN_LARGURA_NOME, novo)
            self._aplicar_largura_nome()
        elif indice == 2:
            self._aplicar_largura_nome()

    def _configurar_colunas(self) -> None:
        self._ajustando_colunas = True
        try:
            self._modelo.setHorizontalHeaderLabels(["Propriedade", "Valor", ""])
            header = self.arvore_view.header()
            header.setStretchLastSection(False)
            header.setMinimumSectionSize(0)
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            self.arvore_view.setColumnWidth(0, self._largura_nome_efetiva())
        finally:
            self._ajustando_colunas = False

    def definir_vista(self, nome: str, subtitulo: str) -> None:
        """Cabeçalho do painel com a vista (os campos já estão em `painel_vista`)."""
        self.lbl_titulo.setText(nome)
        self.lbl_subtitulo.setText(subtitulo)
        self.campo_busca.hide()
        self._pilha.setCurrentWidget(self._sem_ficha)

    def oferecer_vista_3d(self, editavel: bool) -> None:
        """Aba 3D sem vista salva: título e o botão de salvar o ângulo."""
        self.lbl_titulo.setText("3D")
        self.btn_salvar_3d.setEnabled(editavel)
        self.btn_salvar_3d.show()

    def _fechar_vista(self) -> None:
        self.btn_salvar_3d.hide()
        self.painel_vista.limpar()
        self.campo_busca.show()

    def limpar(self, manter_vista: bool = False) -> None:
        """Limpa a ficha atual e exibe o estado vazio; `manter_vista` não mexe nos campos da vista (nem no foco)."""
        if not manter_vista:
            self._fechar_vista()
        self.btn_salvar_3d.hide()
        self.painel_parede.limpar()
        self.painel_piso.limpar()
        self.painel_forro.limpar()
        self.painel_rodape.limpar()
        self.painel_estrutura.limpar()
        self.painel_esquadria.limpar()
        self.painel_campos.limpar()
        self.painel_nivel.limpar()
        self._ficha = None
        self.lbl_titulo.setText("")
        self.lbl_subtitulo.setText("")
        self.lbl_tipo.setText("")
        self.lbl_tipo.hide()
        self._modelo.removeRows(0, self._modelo.rowCount())  # clear() do PySide vaza os itens
        self._pilha.setCurrentWidget(self.lbl_vazio)

    def definir_ficha(self, ficha: Ficha | None) -> None:
        """Exibe a ficha informada ou limpa o painel quando `ficha` for None."""
        if ficha is None:
            self.limpar()
            return
        self._fechar_vista()
        self._ficha = ficha
        self.lbl_titulo.setText(ficha.nome)
        self.lbl_subtitulo.setText(ficha.classe_pt)
        if ficha.tipo_nome:
            self.lbl_tipo.setText(f"{ficha.tipo_nome} · {ficha.tipo_contagem} no projeto")
            self.lbl_tipo.show()
        else:
            self.lbl_tipo.setText("")
            self.lbl_tipo.hide()
        self._reconstruir_modelo()
        self._pilha.setCurrentWidget(self.arvore_view)

    def _ao_colapsar(self, index: QModelIndex) -> None:
        if not self._reconstruindo:
            nome = index.data(_PAPEL_NOME_GRUPO)
            if nome:
                self._grupos_fechados.add(nome)

    def _ao_expandir(self, index: QModelIndex) -> None:
        if not self._reconstruindo and not self.campo_busca.text().strip():
            nome = index.data(_PAPEL_NOME_GRUPO)
            if nome:
                self._grupos_fechados.discard(nome)

    def _copiar_selecao(self) -> None:
        idx = self.arvore_view.currentIndex()
        if not idx.isValid():
            return
        pai = idx.parent()
        nome = self._modelo.index(idx.row(), 0, pai).data() or ""
        valor = self._modelo.index(idx.row(), 1, pai).data() or ""
        texto = f"{nome}: {valor}" if valor else str(nome)
        QApplication.clipboard().setText(texto)

    def _reconstruir_modelo(self) -> None:
        if self._ficha is None:
            return
        termo = _normalizar(self.campo_busca.text().strip())
        busca_ativa = bool(termo)

        fonte_negrito = QFont(self.arvore_view.font())
        fonte_negrito.setBold(True)
        fonte_italico = QFont(self.arvore_view.font())
        fonte_italico.setItalic(True)
        pincel_selo = QBrush(QColor(TOKENS["text-secondary"]))
        pincel_busca = QBrush(QColor("#FEF3C7"))
        pincel_selo_fundo = QBrush(QColor(TOKENS["bg-field"]))

        self._reconstruindo = True
        try:
            if self._modelo.columnCount() != 3:
                self._modelo.setColumnCount(3)
                self._configurar_colunas()

            grupos_visiveis: list[tuple] = []
            for grupo in self._ficha.grupos:
                linhas = [
                    ln for ln in grupo.linhas
                    if not busca_ativa or termo in _normalizar(ln.nome) or termo in _normalizar(ln.valor)
                ]
                if linhas:
                    grupos_visiveis.append((grupo, linhas))

            # Só índices, nunca QStandardItem no Python: o shiboken guarda objetos por endereço e, com um velho no endereço de um
            # item novo, removeRows usa memória já liberada (queda no Windows).
            m, P = self._modelo, Qt.ItemDataRole
            para_expandir: list[tuple[QModelIndex, bool]] = []

            for idx_grp, (grupo, linhas) in enumerate(grupos_visiveis):
                if idx_grp >= m.rowCount():
                    m.insertRow(idx_grp)
                pai = m.index(idx_grp, 0)
                m.setItemData(pai, {P.DisplayRole: f"{grupo.nome} ({len(linhas)})", P.FontRole: fonte_negrito,
                                    _PAPEL_NOME_GRUPO: grupo.nome})
                m.removeRows(0, m.rowCount(pai), pai)
                if m.columnCount(pai) < 3:
                    m.insertColumns(0, 3, pai)
                m.insertRows(0, len(linhas), pai)

                for r, ln in enumerate(linhas):
                    nome_txt, valor_txt = _formatar_linha(ln)
                    nome = {P.DisplayRole: nome_txt, P.ToolTipRole: nome_txt}
                    valor = {P.DisplayRole: valor_txt, P.ToolTipRole: valor_txt}
                    selo = {P.DisplayRole: "do tipo" if ln.origem == "tipo" else ""}
                    if ln.valor == "Vários valores":
                        valor[P.FontRole] = fonte_italico
                    if busca_ativa:
                        nome[P.BackgroundRole] = valor[P.BackgroundRole] = pincel_busca
                    if ln.origem == "tipo":
                        selo |= {P.ForegroundRole: pincel_selo, P.BackgroundRole: pincel_selo_fundo}
                    for c, dados in enumerate((nome, valor, selo)):
                        m.setItemData(m.index(r, c, pai), dados)

                if grupo.nome not in self._grupos_vistos:
                    self._grupos_vistos.add(grupo.nome)
                    if not grupo_prioritario(grupo):
                        self._grupos_fechados.add(grupo.nome)

                para_expandir.append((pai, busca_ativa or grupo.nome not in self._grupos_fechados))

            excesso = self._modelo.rowCount() - len(grupos_visiveis)
            if excesso > 0:
                self._modelo.removeRows(len(grupos_visiveis), excesso)

            for r in range(self._modelo.rowCount()):  # nome do grupo ocupa a linha toda
                self.arvore_view.setFirstColumnSpanned(r, QModelIndex(), True)
            for idx, aberto in para_expandir:  # linhas reaproveitadas: abrir e fechar explicitamente
                self.arvore_view.expand(idx) if aberto else self.arvore_view.collapse(idx)
            self.arvore_view.resizeColumnToContents(2)
        finally:
            self._reconstruindo = False
