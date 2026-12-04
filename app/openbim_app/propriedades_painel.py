# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel lateral direito 'Propriedades' (QDockWidget) para exibir uma `Ficha`."""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QEvent, QModelIndex, Qt
from PySide6.QtGui import QFont, QKeySequence, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDockWidget, QLabel, QLineEdit,
    QStackedWidget, QTreeView, QVBoxLayout, QWidget,
)

from openbim_app.propriedades_modelo import Ficha, Linha

_PAPEL_NOME_GRUPO = Qt.ItemDataRole.UserRole + 1


def _normalizar(texto: str) -> str:
    """Remove acentos e normaliza caixa para comparacao insensivel."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()


def _formatar_linha(linha: Linha) -> tuple[str, str]:
    """Retorna os textos (nome, valor) formatados para exibicao na arvore."""
    nome = f"{linha.nome} (do tipo)" if linha.origem == "tipo" else linha.nome
    valor = f"{linha.valor} {linha.unidade}" if linha.unidade else linha.valor
    return nome, valor


class PainelPropriedades(QDockWidget):
    """Painel lateral direito 'Propriedades' com cabecalho, busca e arvore de grupos."""

    def __init__(self, parent=None):
        super().__init__(self.tr("Propriedades"), parent)
        self.setObjectName("PainelPropriedades")
        self._ficha: Ficha | None = None
        self._grupos_fechados: set[str] = set()
        self._reconstruindo = False

        conteudo = QWidget(self)
        layout = QVBoxLayout(conteudo)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.lbl_titulo = QLabel(conteudo)
        fonte_titulo = self.lbl_titulo.font()
        fonte_titulo.setBold(True)
        self.lbl_titulo.setFont(fonte_titulo)
        self.lbl_titulo.setWordWrap(True)
        layout.addWidget(self.lbl_titulo)

        self.lbl_subtitulo = QLabel(conteudo)
        layout.addWidget(self.lbl_subtitulo)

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
        self._modelo.setColumnCount(2)
        self.arvore_view.setModel(self._modelo)
        self.arvore_view.setHeaderHidden(True)
        self.arvore_view.setUniformRowHeights(True)
        self.arvore_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.arvore_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.arvore_view.collapsed.connect(self._ao_colapsar)
        self.arvore_view.expanded.connect(self._ao_expandir)

        self._pilha.addWidget(self.lbl_vazio)
        self._pilha.addWidget(self.arvore_view)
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
        """Limpa o campo de busca ao pressionar Esc dentro dele."""
        if obj is self.campo_busca and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.campo_busca.clear()
            return True
        return super().eventFilter(obj, event)

    def focar_busca(self) -> None:
        """Move o foco para o campo de busca e seleciona o texto atual."""
        self.campo_busca.setFocus()
        self.campo_busca.selectAll()

    def limpar(self) -> None:
        """Limpa a ficha atual e exibe o estado vazio."""
        self._ficha = None
        self.lbl_titulo.setText("")
        self.lbl_subtitulo.setText("")
        self._modelo.clear()
        self._modelo.setColumnCount(2)
        self._pilha.setCurrentWidget(self.lbl_vazio)

    def definir_ficha(self, ficha: Ficha | None) -> None:
        """Exibe a ficha informada ou limpa o painel quando `ficha` for None."""
        if ficha is None:
            self.limpar()
            return
        self._ficha = ficha
        self.lbl_titulo.setText(ficha.nome)
        self.lbl_subtitulo.setText(ficha.classe_pt)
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

        self._reconstruindo = True
        try:
            self._modelo.clear()
            self._modelo.setColumnCount(2)
            raiz = self._modelo.invisibleRootItem()
            para_expandir: list[QStandardItem] = []

            for grupo in self._ficha.grupos:
                linhas = [
                    ln for ln in grupo.linhas
                    if not busca_ativa or termo in _normalizar(ln.nome) or termo in _normalizar(ln.valor)
                ]
                if not linhas:
                    continue

                item_nome_grp = QStandardItem(f"{grupo.nome} ({len(linhas)})")
                item_nome_grp.setEditable(False)
                item_nome_grp.setFont(fonte_negrito)
                item_nome_grp.setData(grupo.nome, _PAPEL_NOME_GRUPO)

                item_vazio_grp = QStandardItem("")
                item_vazio_grp.setEditable(False)

                for ln in linhas:
                    nome_txt, valor_txt = _formatar_linha(ln)
                    it_nome = QStandardItem(nome_txt)
                    it_nome.setEditable(False)
                    it_valor = QStandardItem(valor_txt)
                    it_valor.setEditable(False)
                    if ln.valor == "Vários valores":
                        it_valor.setFont(fonte_italico)
                    item_nome_grp.appendRow([it_nome, it_valor])

                raiz.appendRow([item_nome_grp, item_vazio_grp])
                if busca_ativa or grupo.nome not in self._grupos_fechados:
                    para_expandir.append(item_nome_grp)

            for item_grp in para_expandir:
                self.arvore_view.expand(self._modelo.indexFromItem(item_grp))
            self.arvore_view.resizeColumnToContents(0)
        finally:
            self._reconstruindo = False
