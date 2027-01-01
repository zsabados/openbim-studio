# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel das pastas livres do usuário no navegador lateral."""
from __future__ import annotations

import json

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QModelIndex, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QInputDialog, QMessageBox, QToolButton, QTreeView, QVBoxLayout, QWidget,
)

from openbim_app.icones import icone
from openbim_app.pastas_projeto import NomeRepetido, Pasta, PastaInexistente, PastaInvalida
from openbim_app.pastas_sessao import SessaoPastas
from openbim_app.tema import TOKENS, MenuV4, faixa_secao

_PAPEL_ID = Qt.ItemDataRole.UserRole
_PAPEL_TIPO = Qt.ItemDataRole.UserRole + 1
MIME_GUIDS = "application/x-openbim-guids"
MIME_PASTA = "application/x-openbim-pasta"


class _ModeloPastas(QStandardItemModel):
    """Modelo das pastas com MIME próprio apenas para reordenar pastas."""

    def mimeTypes(self) -> list[str]:
        return [MIME_PASTA]

    def supportedDragActions(self) -> Qt.DropAction:
        return Qt.DropAction.MoveAction

    def supportedDropActions(self) -> Qt.DropAction:
        return Qt.DropAction.CopyAction | Qt.DropAction.MoveAction

    def mimeData(self, indexes: list[QModelIndex]) -> QMimeData:
        mime = QMimeData()
        for idx in indexes:
            if idx.isValid() and idx.column() == 0 and idx.data(_PAPEL_TIPO) == "pasta":
                pid = idx.data(_PAPEL_ID)
                if pid:
                    mime.setData(MIME_PASTA, QByteArray(str(pid).encode("utf-8")))
                    break
        return mime


class _ArvorePastas(QTreeView):
    """Árvore das pastas que aceita soltar elementos/pastas e Delete para tirar itens."""

    def __init__(self, painel: PainelPastas, parent=None) -> None:
        super().__init__(parent)
        self._painel = painel

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ShortcutOverride and e.key() == Qt.Key.Key_Delete:
            e.accept()  # Delete aqui só tira o item da pasta: o atalho Apagar da janela não pode vencer
            return True
        return super().event(e)

    def _pasta_alvo(self, idx: QModelIndex) -> str | None:
        if not idx.isValid():
            return None
        tipo = idx.data(_PAPEL_TIPO)
        if tipo == "pasta":
            return idx.data(_PAPEL_ID)
        if tipo == "item":
            return idx.parent().data(_PAPEL_ID)
        return None

    def dragEnterEvent(self, event) -> None:
        md = event.mimeData()
        if md.hasFormat(MIME_GUIDS) or md.hasFormat(MIME_PASTA):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        md = event.mimeData()
        idx = self.indexAt(event.position().toPoint())
        if not idx.isValid():
            event.ignore()
            return
        if md.hasFormat(MIME_GUIDS):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        elif md.hasFormat(MIME_PASTA) and self._pasta_alvo(idx) is not None:
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        md = event.mimeData()
        idx = self.indexAt(event.position().toPoint())
        alvo_id = self._pasta_alvo(idx)
        if alvo_id is None:
            event.ignore()
            return
        if md.hasFormat(MIME_GUIDS):
            try:
                guids = json.loads(bytes(md.data(MIME_GUIDS)).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                event.ignore()
                return
            self._painel.soltar_guids(alvo_id, guids)
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        if md.hasFormat(MIME_PASTA):
            arrastada_id = bytes(md.data(MIME_PASTA)).decode("utf-8")
            self._painel.soltar_pasta(arrastada_id, alvo_id)
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        event.ignore()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Delete:
            self._painel.tirar_itens_selecionados()
            event.accept()
            return
        super().keyPressEvent(event)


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
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.btn_nova_pasta = QToolButton(self)
        self.btn_nova_pasta.setText("")
        self.btn_nova_pasta.setIcon(icone("plus", 12, "repouso"))
        self.btn_nova_pasta.setIconSize(QSize(12, 12))
        self.btn_nova_pasta.setFixedSize(22, 22)
        self.btn_nova_pasta.setToolTip(self.tr("Nova pasta"))
        self.btn_nova_pasta.setAccessibleName(self.tr("Nova pasta"))
        self.btn_nova_pasta.setStyleSheet(
            "QToolButton { background: transparent; border: none; border-radius: 4px; }"
            " QToolButton:hover { background: #EAEAEA; }"
        )
        self.btn_nova_pasta.clicked.connect(self._ao_clicar_nova_pasta)
        layout.addWidget(faixa_secao(self.tr("Pastas"), self, self.btn_nova_pasta))

        self.arvore = _ArvorePastas(self, self)
        self.modelo = _ModeloPastas(self.arvore)
        self.arvore.setModel(self.modelo)
        self.arvore.setHeaderHidden(True)
        self.arvore.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.arvore.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.arvore.setDragEnabled(True)
        self.arvore.setAcceptDrops(True)
        self.arvore.setDropIndicatorShown(True)
        self.arvore.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.arvore.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.arvore.customContextMenuRequested.connect(self._abrir_menu_contexto)
        self.arvore.selectionModel().selectionChanged.connect(self._ao_mudar_selecao)
        layout.addWidget(self.arvore, 1)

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
                item_pasta.setIcon(icone("folder", 14, "repouso"))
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
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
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

    def soltar_guids(self, pasta_id: str, guids) -> None:
        """Adiciona GlobalIds à pasta alvo via sessão."""
        lista = [g for g in guids if isinstance(g, str)]
        if pasta_id and lista:
            self._executar_seguro(self._sessao.adicionar_itens, pasta_id, lista)

    def soltar_pasta(self, pasta_arrastada_id: str, pasta_alvo_id: str) -> None:
        """Move a pasta arrastada para a posição da pasta alvo."""
        if not pasta_arrastada_id or not pasta_alvo_id or pasta_arrastada_id == pasta_alvo_id:
            return
        ids = [p.id for p in self._sessao.pastas()]
        if pasta_arrastada_id not in ids or pasta_alvo_id not in ids:
            return
        pos_alvo = ids.index(pasta_alvo_id)
        ids.remove(pasta_arrastada_id)
        ids.insert(pos_alvo, pasta_arrastada_id)
        self._executar_seguro(self._sessao.reordenar, ids)

    def tirar_itens_selecionados(self) -> None:
        """Remove das pastas os itens atualmente selecionados (ignora pastas selecionadas)."""
        sm = self.arvore.selectionModel()
        if sm is None:
            return
        por_pasta: dict[str, list[str]] = {}
        for idx in sm.selectedRows():
            if idx.data(_PAPEL_TIPO) == "item":
                pid = idx.parent().data(_PAPEL_ID)
                guid = idx.data(_PAPEL_ID)
                if pid and guid:
                    por_pasta.setdefault(pid, []).append(guid)
        for pid, guids in por_pasta.items():
            self._tirar_da_pasta(pid, guids)

    def _tirar_da_pasta(self, pasta_id: str, guids) -> None:
        if pasta_id and guids:
            self._executar_seguro(self._sessao.remover_itens, pasta_id, list(guids))

    def _abrir_menu_contexto(self, pos) -> None:
        idx: QModelIndex = self.arvore.indexAt(pos)
        if not idx.isValid():
            return
        tipo = idx.data(_PAPEL_TIPO)
        if tipo == "pasta":
            pasta_id = idx.data(_PAPEL_ID)
            pasta = next((p for p in self._sessao.pastas() if p.id == pasta_id), None)
            if pasta is None:
                return
            menu = MenuV4(self)
            ac_renomear = menu.addAction(self.tr("Renomear"))
            ac_apagar = menu.addAction(self.tr("Apagar"))
            ac_apagar.setProperty("perigo", True)
            ac_renomear.triggered.connect(lambda: self._renomear_pasta(pasta))
            ac_apagar.triggered.connect(lambda: self._apagar_pasta(pasta))
            menu.exec(self.arvore.viewport().mapToGlobal(pos))
        elif tipo == "item":
            pasta_id = idx.parent().data(_PAPEL_ID)
            guid = idx.data(_PAPEL_ID)
            menu = MenuV4(self)
            ac_tirar = menu.addAction(self.tr("Tirar da pasta"))
            ac_tirar.triggered.connect(lambda: self._tirar_da_pasta(pasta_id, [guid]))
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
