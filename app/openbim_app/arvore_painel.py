# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel lateral esquerdo 'Modelo' (QDockWidget) com arvore virtual sobre `No`."""
from __future__ import annotations

import threading

import ifcopenshell
from PySide6.QtCore import QAbstractItemModel, QItemSelection, QItemSelectionModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDockWidget, QLabel,
    QStackedWidget, QStyle, QTreeView, QVBoxLayout, QWidget,
)

from openbim_app import registro
from openbim_app.arvore_modelo import No, construir_arvore, guids_do_no

NOMES_CLASSES_PT: dict[str, str] = {
    "IfcWall": "Paredes", "IfcWallStandardCase": "Paredes", "IfcDoor": "Portas",
    "IfcWindow": "Janelas", "IfcSlab": "Lajes", "IfcColumn": "Pilares",
    "IfcBeam": "Vigas", "IfcRoof": "Coberturas", "IfcFurnishingElement": "Mobiliário",
    "IfcFurniture": "Mobiliário", "IfcStair": "Escadas", "IfcStairFlight": "Escadas",
    "IfcRailing": "Guarda-corpos", "IfcSpace": "Espaços",
    "IfcAnnotation": "Anotações", "IfcBuildingElementProxy": "Outros",
}


def nome_classe_pt(classe: str | None) -> str:
    return NOMES_CLASSES_PT.get(classe, classe) if classe else ""


def _criar_icones(style: QStyle) -> dict[str, QIcon]:
    sp = QStyle.StandardPixmap
    mapa = {
        "projeto": sp.SP_DriveHDIcon, "terreno": sp.SP_DirHomeIcon,
        "edificio": sp.SP_ComputerIcon, "pavimento": sp.SP_DirOpenIcon,
        "sem_pavimento": sp.SP_DirIcon, "categoria": sp.SP_DirClosedIcon, "elemento": sp.SP_FileIcon,
    }
    return {k: style.standardIcon(v) for k, v in mapa.items()}


class ModeloArvore(QAbstractItemModel):
    """Modelo Qt virtual diretamente sobre a arvore imutavel de `No`."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._raiz: No | None = None
        self._pais: dict[int, tuple[No, int]] = {}
        self._por_guid: dict[str, list[No]] = {}
        self._icones = _criar_icones(QApplication.style())

    def definir_raiz(self, raiz: No | None) -> None:
        self.beginResetModel()
        self._raiz = raiz
        self._pais.clear()
        self._por_guid.clear()
        if raiz is not None:
            self._indexar(raiz)
        self.endResetModel()

    def _indexar(self, no: No) -> None:
        if no.tipo == "elemento" and no.guid:
            self._por_guid.setdefault(no.guid, []).append(no)
        for idx, filho in enumerate(no.filhos):
            self._pais[id(filho)] = (no, idx)
            self._indexar(filho)

    def indices_para_guids(self, guids) -> list[QModelIndex]:
        indices: list[QModelIndex] = []
        vistos: set[int] = set()
        for g in guids:
            for no in self._por_guid.get(g, ()):
                if id(no) in vistos:
                    continue
                vistos.add(id(no))
                info = self._pais.get(id(no))
                if info is not None:
                    indices.append(self.createIndex(info[1], 0, no))
        return indices

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.column() > 0:
            return 0
        if not parent.isValid():
            return 1 if self._raiz is not None else 0
        return len(parent.internalPointer().filhos)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 1

    def index(self, row: int, column: int, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        if not parent.isValid():
            return self.createIndex(0, 0, self._raiz)
        return self.createIndex(row, column, parent.internalPointer().filhos[row])

    def parent(self, index: QModelIndex) -> QModelIndex:
        if not index.isValid():
            return QModelIndex()
        info = self._pais.get(id(index.internalPointer()))
        if info is None:
            return QModelIndex()
        pai, _ = info
        avo = self._pais.get(id(pai))
        return self.createIndex(0 if avo is None else avo[1], 0, pai)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        no: No = index.internalPointer()
        if role == Qt.ItemDataRole.DisplayRole:
            if no.tipo == "elemento":
                return no.nome
            nome = nome_classe_pt(no.classe) if no.tipo == "categoria" else no.nome
            return f"{nome} ({no.contagem})"
        if role == Qt.ItemDataRole.DecorationRole:
            return self._icones.get(no.tipo)
        if role == Qt.ItemDataRole.ToolTipRole and no.tipo == "elemento":
            return f"{nome_classe_pt(no.classe)}: {no.nome}"
        return no if role == Qt.ItemDataRole.UserRole else None


class PainelModelo(QDockWidget):
    """Painel lateral esquerdo 'Modelo' com arvore virtual."""

    arvore_pronta = Signal()
    selecao_pedida = Signal(tuple)
    foco_pedido = Signal()
    _carga_concluida = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(self.tr("Modelo"), parent)
        self.setObjectName("PainelModelo")
        self._raiz: No | None = None
        self._geracao = 0
        self._sincronizando = False

        conteudo = QWidget(self)
        layout = QVBoxLayout(conteudo)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self._pilha = QStackedWidget(conteudo)
        self.lbl_vazio = QLabel(self.tr("Nenhum projeto aberto."), self._pilha)
        self.lbl_vazio.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.arvore_view = QTreeView(self._pilha)
        self._modelo = ModeloArvore(self.arvore_view)
        self.arvore_view.setModel(self._modelo)
        self.arvore_view.setHeaderHidden(True)
        self.arvore_view.setUniformRowHeights(True)
        self.arvore_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.arvore_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.arvore_view.setDragEnabled(False)
        self.arvore_view.setAcceptDrops(False)
        self.arvore_view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.arvore_view.selectionModel().selectionChanged.connect(self._ao_mudar_selecao)
        self.arvore_view.activated.connect(self._ao_ativar)
        self._pilha.addWidget(self.lbl_vazio)
        self._pilha.addWidget(self.arvore_view)
        layout.addWidget(self._pilha, 1)
        self.setWidget(conteudo)

        self._carga_concluida.connect(self._ao_carregar_arvore)

    def esta_vazio(self) -> bool:
        return self._raiz is None

    def modelo_arvore(self) -> ModeloArvore:
        return self._modelo

    def limpar(self) -> None:
        self._geracao += 1
        self._raiz = None
        self._sincronizando = True
        try:
            self._modelo.definir_raiz(None)
        finally:
            self._sincronizando = False
        self._pilha.setCurrentWidget(self.lbl_vazio)

    def _ao_mudar_selecao(self, _selecionados=None, _desmarcados=None) -> None:
        if self._sincronizando or self._raiz is None:
            return
        sm = self.arvore_view.selectionModel()
        if sm is None:
            return
        vistos: dict[str, None] = {}
        for idx in sm.selectedRows():
            no: No | None = idx.internalPointer()
            if no is not None:
                for g in guids_do_no(no):
                    vistos.setdefault(g, None)
        self.selecao_pedida.emit(tuple(vistos))

    def _ao_ativar(self, index: QModelIndex) -> None:
        if index.isValid() and self._raiz is not None:
            self.foco_pedido.emit()

    def marcar_guids(self, guids: tuple) -> None:
        """Marca as linhas correspondentes aos GUIDs na arvore sem emitir selecao_pedida."""
        sm = self.arvore_view.selectionModel()
        if sm is None or self._raiz is None:
            return
        indices = self._modelo.indices_para_guids(guids) if guids else []
        selecao = QItemSelection()
        for idx in indices:
            selecao.select(idx, idx)
        self._sincronizando = True
        try:
            sm.select(
                selecao,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            if indices:
                self.arvore_view.scrollTo(indices[0], QAbstractItemView.ScrollHint.EnsureVisible)
        finally:
            self._sincronizando = False

    def carregar_arquivo(self, caminho: str) -> None:
        """Abre o IFC fora da thread de UI para montar a arvore sem travar a janela."""
        self._geracao += 1
        gen = self._geracao

        def trabalho() -> None:
            try:
                raiz = construir_arvore(ifcopenshell.open(str(caminho)))
            except Exception as exc:
                registro.log.warning("árvore do modelo indisponível: %s", exc)
                raiz = None
            self._carga_concluida.emit(gen, raiz)

        threading.Thread(target=trabalho, daemon=True).start()

    def _ao_carregar_arvore(self, gen: int, raiz: No | None) -> None:
        if gen == self._geracao and raiz is not None:
            self.definir_arvore(raiz)
            self.arvore_pronta.emit()

    def definir_arvore(self, raiz: No) -> None:
        self._raiz = raiz
        self._sincronizando = True
        try:
            self._modelo.definir_raiz(raiz)
        finally:
            self._sincronizando = False
        self._pilha.setCurrentWidget(self.arvore_view)
        self.arvore_view.collapseAll()

        def expande(parent_idx: QModelIndex) -> None:
            for r in range(self._modelo.rowCount(parent_idx)):
                idx = self._modelo.index(r, 0, parent_idx)
                if idx.internalPointer().tipo not in ("categoria", "elemento"):
                    self.arvore_view.expand(idx)
                    expande(idx)

        expande(QModelIndex())
