# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel das pastas livres do usuário no navegador lateral."""
from __future__ import annotations

from PySide6.QtCore import QModelIndex, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QInputDialog, QMenu, QMessageBox, QPushButton, QTreeView, QVBoxLayout, QWidget,
)

from openbim_app.pastas_projeto import NomeRepetido, Pasta, PastaInexistente, PastaInvalida
from openbim_app.pastas_sessao import SessaoPastas

_PAPEL_ID = Qt.ItemDataRole.UserRole
_PAPEL_TIPO = Qt.ItemDataRole.UserRole + 1


class PainelPastas(QWidget):
    """Lista hierárquica de pastas do usuário com criação, renomeação, remoção e desfazer/refazer."""

    selecao_pedida = Signal(tuple)

    def __init__(self, sessao: SessaoPastas, parent=None) -> None:
        super().__init__(parent)
        self._sessao = sessao
        self._nomes: dict[str, str] | None = None
        self._atualizando = False
        self._sessao.ouvintes.append(self._atualizar)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)

        self.btn_nova_pasta = QPushButton(self.tr("Nova pasta"), self)
        self.btn_nova_pasta.clicked.connect(self._ao_clicar_nova_pasta)
        layout.addWidget(self.btn_nova_pasta)

        self.arvore = QTreeView(self)
        self.modelo = QStandardItemModel(self.arvore)
        self.arvore.setModel(self.modelo)
        self.arvore.setHeaderHidden(True)
        self.arvore.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.arvore.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.arvore.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.arvore.customContextMenuRequested.connect(self._abrir_menu_contexto)
        self.arvore.selectionModel().selectionChanged.connect(self._ao_mudar_selecao)
        layout.addWidget(self.arvore, 1)

        self._atalho_desfazer = QShortcut(QKeySequence("Ctrl+Z"), self)
        self._atalho_desfazer.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._atalho_desfazer.activated.connect(lambda: self._sessao.pode_desfazer and self._sessao.desfazer())

        self._atalho_refazer = QShortcut(QKeySequence("Ctrl+Y"), self)
        self._atalho_refazer.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._atalho_refazer.activated.connect(lambda: self._sessao.pode_refazer and self._sessao.refazer())

        self._atualizar()

    def definir_nomes(self, nomes: dict[str, str] | None) -> None:
        self._nomes = dict(nomes) if nomes is not None else None
        self._atualizar()

    def _atualizar(self) -> None:
        antes: set[str] = set()
        expandidas: set[str] = set()
        for r in range(self.modelo.rowCount()):
            item = self.modelo.item(r)
            if item is not None:
                pid = item.data(_PAPEL_ID)
                antes.add(pid)
                if self.arvore.isExpanded(self.modelo.index(r, 0)):
                    expandidas.add(pid)

        self._atualizando = True
        try:
            self.modelo.clear()
            for pasta in self._sessao.pastas():
                item_pasta = QStandardItem(f"{pasta.nome} ({len(pasta.ifc_guids)})")
                item_pasta.setData(pasta.id, _PAPEL_ID)
                item_pasta.setData("pasta", _PAPEL_TIPO)
                for guid in pasta.ifc_guids:
                    if self._nomes is not None and guid in self._nomes:
                        item = QStandardItem(self._nomes[guid])
                    else:
                        item = QStandardItem(f"{guid} (sem modelo)")
                        item.setForeground(QBrush(QColor(Qt.GlobalColor.gray)))
                    item.setData(guid, _PAPEL_ID)
                    item.setData("item", _PAPEL_TIPO)
                    item_pasta.appendRow(item)
                self.modelo.appendRow(item_pasta)
        finally:
            self._atualizando = False

        for r in range(self.modelo.rowCount()):
            item = self.modelo.item(r)
            if item is not None:
                pid = item.data(_PAPEL_ID)
                if pid not in antes or pid in expandidas:
                    self.arvore.expand(self.modelo.index(r, 0))

    def _guids_da_pasta(self, pasta_id: str) -> tuple[str, ...]:
        for p in self._sessao.pastas():
            if p.id == pasta_id:
                return p.ifc_guids
        return ()

    def _ao_mudar_selecao(self, _sel=None, _desel=None) -> None:
        if self._atualizando:
            return
        sm = self.arvore.selectionModel()
        linhas = sm.selectedRows() if sm is not None else []
        if not linhas:
            return
        nomes = self._nomes or {}
        vistos: dict[str, None] = {}
        for idx in linhas:
            tipo = idx.data(_PAPEL_TIPO)
            ident = idx.data(_PAPEL_ID)
            guids = self._guids_da_pasta(ident) if tipo == "pasta" else (ident,)
            for g in guids:
                if g in nomes:
                    vistos.setdefault(g, None)
        self.selecao_pedida.emit(tuple(vistos))

    def _pedir_nome(self, titulo: str, atual: str = "") -> str | None:
        texto, ok = QInputDialog.getText(self, titulo, self.tr("Nome da pasta:"), text=atual)
        return texto if ok else None

    def _confirmar(self, texto: str) -> bool:
        resp = QMessageBox.question(self, self.tr("Confirmar"), texto)
        return resp == QMessageBox.StandardButton.Yes

    def _avisar(self, texto: str) -> None:
        QMessageBox.warning(self, self.tr("Pastas"), texto)

    def _executar_seguro(self, fn, *args) -> None:
        try:
            fn(*args)
        except NomeRepetido:
            self._avisar(self.tr("Já existe uma pasta com esse nome."))
        except PastaInexistente:
            self._avisar(self.tr("A pasta selecionada não existe mais."))
        except PastaInvalida:
            self._avisar(self.tr("Nome inválido: use de 1 a 120 caracteres."))

    def _ao_clicar_nova_pasta(self) -> None:
        nome = self._pedir_nome(self.tr("Nova pasta"))
        if nome is not None:
            self._executar_seguro(self._sessao.criar, nome)

    def _abrir_menu_contexto(self, pos) -> None:
        idx: QModelIndex = self.arvore.indexAt(pos)
        if not idx.isValid() or idx.data(_PAPEL_TIPO) != "pasta":
            return
        pasta_id = idx.data(_PAPEL_ID)
        pasta = next((p for p in self._sessao.pastas() if p.id == pasta_id), None)
        if pasta is None:
            return
        menu = QMenu(self)
        ac_renomear = menu.addAction(self.tr("Renomear"))
        ac_apagar = menu.addAction(self.tr("Apagar"))
        ac_renomear.triggered.connect(lambda: self._renomear_pasta(pasta))
        ac_apagar.triggered.connect(lambda: self._apagar_pasta(pasta))
        menu.exec(self.arvore.viewport().mapToGlobal(pos))

    def _renomear_pasta(self, pasta: Pasta) -> None:
        nome = self._pedir_nome(self.tr("Renomear pasta"), pasta.nome)
        if nome is not None:
            self._executar_seguro(self._sessao.renomear, pasta.id, nome)

    def _apagar_pasta(self, pasta: Pasta) -> None:
        if pasta.ifc_guids:
            msg = self.tr(
                "Apagar a pasta {0} e seus {1} itens? Os elementos do modelo não são apagados."
            ).format(pasta.nome, len(pasta.ifc_guids))
            if not self._confirmar(msg):
                return
        self._executar_seguro(self._sessao.apagar, pasta.id)
