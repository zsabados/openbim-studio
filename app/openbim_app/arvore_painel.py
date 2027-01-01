# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel lateral esquerdo 'Modelo' (QDockWidget) com arvore virtual sobre `No`."""
from __future__ import annotations

import json
import threading
from dataclasses import replace

import ifcopenshell
from PySide6.QtCore import (
    QAbstractItemModel, QByteArray, QItemSelection, QItemSelectionModel, QMimeData, QModelIndex, QSize, Qt, Signal,
)
from PySide6.QtGui import QAction, QBrush, QColor, QIcon, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDockWidget, QHBoxLayout, QLabel, QLineEdit,
    QMenu, QPushButton, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QToolButton, QTreeView, QVBoxLayout,
    QWidget,
)

from openbim_app import registro
from openbim_app.arvore_modelo import No, construir_arvore, editar_arvore, filtrar_classes, guids_do_no
from openbim_app.icones import icone
from openbim_app.nomes_classes import NOMES_CLASSES_PT, nome_classe_pt
from openbim_app.pastas_painel import MIME_GUIDS, PainelPastas
from openbim_app.pastas_sessao import SessaoPastas
from openbim_app.tema import TOKENS, qss_menu_v4, qss_painel, titulo_painel
from openbim_app.vistas_painel import PainelVistas, _normalizar

CLASSE_CONEXAO = "IfcDistributionPort"
MARCADOR_OCULTO = " [Oculto]"


def _contar_classes(raiz: No) -> dict[str, int]:
    cont: dict[str, int] = {}

    def anda(n: No) -> None:
        if n.tipo == "elemento" and n.classe:
            cont[n.classe] = cont.get(n.classe, 0) + 1
        for f in n.filhos:
            anda(f)

    anda(raiz)
    return cont


def mapa_elementos(raiz: No) -> dict[str, tuple[str, str]]:
    """Mapeia guid -> (nome, classe) para todos os elementos da arvore."""
    elementos: dict[str, tuple[str, str]] = {}

    def anda(n: No) -> None:
        if n.tipo == "elemento" and n.guid:
            elementos[n.guid] = (n.nome, n.classe or "")
        for f in n.filhos:
            anda(f)

    anda(raiz)
    return elementos


def _mapa_nomes(raiz: No) -> dict[str, str]:
    return {guid: nome for guid, (nome, _) in mapa_elementos(raiz).items()}


def _filtrar_busca(no: No, termo_norm: str) -> No | None:
    if no.tipo == "elemento":
        return no if termo_norm in _normalizar(no.nome) else None
    filhos = tuple(x for x in (_filtrar_busca(f, termo_norm) for f in no.filhos) if x is not None)
    return replace(no, filhos=filhos, contagem=sum(x.contagem for x in filhos)) if filhos else None


_ICONES_NO = {
    "projeto": "casa", "terreno": "terreno", "edificio": "edificio",
    "pavimento": "level", "sem_pavimento": "folder", "categoria": "folder", "elemento": "cube",
}
_ICONES_CLASSE = {"IfcWall": "wa", "IfcWallStandardCase": "wa", "IfcDoor": "po", "IfcWindow": "ja", "IfcSlab": "pi"}


def _criar_icones() -> dict[str, QIcon]:
    return {k: icone(cod, 16, "repouso") for k, cod in _ICONES_NO.items()}


class ModeloArvore(QAbstractItemModel):
    """Modelo Qt virtual diretamente sobre a arvore imutavel de `No`."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._raiz: No | None = None
        self._pais: dict[int, tuple[No, int]] = {}
        self._por_guid: dict[str, list[No]] = {}
        self._caminhos: dict[int, str] = {}
        self._busca_ativa = False
        self._vis = None
        self._ocultos: frozenset[str] = frozenset()
        self._icones = _criar_icones()

    def definir_visibilidade(self, vis) -> None:
        """Define o motor de visibilidade da arvore (ou None para limpar)."""
        self._vis = vis
        self.atualizar_visibilidade()

    def atualizar_visibilidade(self) -> None:
        """Atualiza o cache de ocultos e notifica a visao sobre mudancas visuais."""
        self._ocultos = self._vis.ocultos() if self._vis is not None else frozenset()
        self.layoutChanged.emit()

    def definir_raiz(self, raiz: No | None, busca_ativa: bool = False) -> None:
        self.beginResetModel()
        self._raiz, self._busca_ativa = raiz, busca_ativa
        self._pais.clear()
        self._por_guid.clear()
        self._caminhos.clear()
        if raiz is not None:
            self._indexar(raiz, "", "")
        self.endResetModel()

    def _indexar(self, no: No, pav: str, cat: str) -> None:
        if no.tipo in ("pavimento", "sem_pavimento"):
            pav = no.nome
        elif no.tipo == "categoria":
            cat = nome_classe_pt(no.classe)
        for idx, filho in enumerate(no.filhos):
            self._pais[id(filho)] = (no, idx)
            if filho.tipo == "elemento":
                self._caminhos[id(filho)] = f"{pav} > {cat}" if pav else cat
                if filho.guid:
                    self._por_guid.setdefault(filho.guid, []).append(filho)
            else:
                self._indexar(filho, pav, cat)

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
                cam = self._caminhos.get(id(no), "") if self._busca_ativa else ""
                base = f"{no.nome} ({cam})" if cam else no.nome
                return f"{base}{MARCADOR_OCULTO}" if (no.guid and no.guid in self._ocultos) else base
            nome = nome_classe_pt(no.classe) if no.tipo == "categoria" else no.nome
            return f"{nome} ({no.contagem})"
        if role == Qt.ItemDataRole.ForegroundRole and no.tipo == "elemento":
            if no.guid and no.guid in self._ocultos:
                return QBrush(QColor("#8C8C8C"))
            return None
        if role == Qt.ItemDataRole.DecorationRole:
            if no.tipo == "elemento" and no.classe in _ICONES_CLASSE:
                return icone(_ICONES_CLASSE[no.classe], 16, "repouso")
            return self._icones.get(no.tipo)
        if role == Qt.ItemDataRole.ToolTipRole and no.tipo == "elemento":
            cam = self._caminhos.get(id(no), "")
            base = f"{nome_classe_pt(no.classe)}: {no.nome}" + (f" — {cam}" if cam else "")
            if self._vis is not None and no.guid:
                try:
                    motivos = " ".join(m.texto for m in self._vis.motivos(no.guid))
                except KeyError:
                    motivos = ""
                if motivos:
                    return f"{base}\n{motivos}"
            return base
        return no if role == Qt.ItemDataRole.UserRole else None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        base = super().flags(index)
        if not index.isValid():
            return base
        no: No = index.internalPointer()
        if no.tipo in ("elemento", "categoria", "pavimento", "sem_pavimento"):
            return base | Qt.ItemFlag.ItemIsDragEnabled
        return base

    def mimeTypes(self) -> list[str]:
        return [MIME_GUIDS]

    def supportedDragActions(self) -> Qt.DropAction:
        return Qt.DropAction.CopyAction

    def mimeData(self, indexes: list[QModelIndex]) -> QMimeData:
        vistos: dict[str, None] = {}
        for idx in indexes:
            if idx.isValid() and idx.column() == 0:
                no: No | None = idx.internalPointer()
                if no is not None:
                    for g in guids_do_no(no):
                        vistos.setdefault(g, None)
        mime = QMimeData()
        mime.setData(MIME_GUIDS, QByteArray(json.dumps(list(vistos)).encode("utf-8")))
        return mime


class DelegateArvore(QStyledItemDelegate):
    """Delegate da arvore que preserva o marcador ` [Oculto]` ao cortar nomes longos."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if not option.text.endswith(MARCADOR_OCULTO) or option.rect.width() <= 0:
            return
        estilo = option.widget.style() if option.widget is not None else QApplication.style()
        rect_texto = estilo.subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, option.widget)
        margem_h = estilo.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, option, option.widget) + 1
        largura_bruta = rect_texto.width() if rect_texto.isValid() and rect_texto.width() > 0 else option.rect.width()
        largura = max(0, largura_bruta - 2 * margem_h)
        fm = option.fontMetrics
        if fm.horizontalAdvance(option.text) <= largura:
            return
        base = option.text[: -len(MARCADOR_OCULTO)]
        largura_base = max(0, largura - fm.horizontalAdvance(MARCADOR_OCULTO))
        base_cortada = fm.elidedText(base, Qt.TextElideMode.ElideRight, largura_base)
        while largura_base > 0 and fm.horizontalAdvance(f"{base_cortada}{MARCADOR_OCULTO}") > largura:
            largura_base -= 1
            base_cortada = fm.elidedText(base, Qt.TextElideMode.ElideRight, largura_base)
        option.text = f"{base_cortada}{MARCADOR_OCULTO}"


def montar_arvore_sessao(sessao):
    """Arvore do modelo da sessao sob ler(); None se falhar (nunca levanta)."""
    try:
        with sessao.ler():
            return construir_arvore(sessao._arquivo)
    except Exception as exc:
        registro.log.warning("árvore do modelo indisponível: %s", exc)
        return None


class PainelModelo(QDockWidget):
    """Painel lateral esquerdo 'Modelo' com filtro por classe, busca e arvore virtual."""

    arvore_pronta = Signal()
    modelo_ifc_pronto = Signal(object)
    selecao_pedida = Signal(tuple)
    pavimento_pedido = Signal(str)  # clique num pavimento sozinho: propriedades e Renomear agem sobre ele
    foco_pedido = Signal()
    menu_contexto_pedido = Signal(tuple, object)
    _carga_concluida = Signal(int, object, object)

    def __init__(self, parent=None):
        super().__init__(self.tr("Modelo"), parent)
        self.setObjectName("PainelModelo")
        self._raiz_original: No | None = None
        self.raiz_pronta = None  # arvore ja montada na thread da abertura
        self.sessao_modelo = None  # a janela poe a sessao do projeto aqui; None = IFC solto
        self._contagem_classes: dict[str, int] = {}
        self._classes_ativas: set[str] = set()
        self._acoes_classe: dict[str, QAction] = {}
        self._geracao = 0
        self._reabrir = None  # caminhos abertos antes de remontar pela sessão
        self._sincronizando = False
        self._guids_selecionados: tuple = ()
        self._apagados: frozenset = frozenset()  # edicoes da sessao refletidas sem remontar a arvore
        self._nomes_novos: dict[str, str] = {}

        self.setTitleBarWidget(titulo_painel(self.tr("Navegador do projeto"), self))  # windowTitle segue "Modelo"
        conteudo = QWidget(self)
        conteudo.setStyleSheet(qss_painel())
        layout = QVBoxLayout(conteudo)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        barra = QHBoxLayout()
        barra.setContentsMargins(12, 8, 12, 8)
        barra.setSpacing(6)
        self.campo_busca = QLineEdit(conteudo)
        self.campo_busca.setPlaceholderText(self.tr("Buscar elemento..."))
        self.campo_busca.setClearButtonEnabled(True)
        self.campo_busca.addAction(icone("search", 13, "repouso"), QLineEdit.ActionPosition.LeadingPosition)
        self.campo_busca.setStyleSheet(
            f"QLineEdit {{ background: {TOKENS['bg-field']}; border: 1px solid transparent;"
            " border-radius: 6px; padding: 3px 6px; min-height: 20px; }"
            f" QLineEdit:hover {{ border: 1px solid {TOKENS['border-control']}; }}"
            f" QLineEdit:focus {{ background: {TOKENS['bg-canvas']}; border: 1px solid {TOKENS['accent-solid']}; }}"
        )
        self.campo_busca.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # nao rouba as teclas do 3D ao abrir a janela
        self.campo_busca.textChanged.connect(self._atualizar_visao)
        barra.addWidget(self.campo_busca, 1)

        self.btn_filtro = QToolButton(conteudo)
        self.btn_filtro.setText(self.tr("Classes"))
        self.btn_filtro.setFixedHeight(26)
        self.btn_filtro.setIcon(icone("down", 10, "repouso"))
        self.btn_filtro.setIconSize(QSize(10, 10))
        self.btn_filtro.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_filtro.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.btn_filtro.setStyleSheet(
            f"QToolButton {{ background: {TOKENS['bg-subtle']}; border: 1px solid {TOKENS['border-control']};"
            f" border-radius: 6px; padding: 0 8px; color: {TOKENS['text-primary']}; font-weight: 500; }}"
            f" QToolButton:hover {{ background: {TOKENS['bg-field']}; }}"
            " QToolButton::menu-indicator { image: none; width: 0px; }"
        )
        self.btn_filtro.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_filtro = QMenu(self.btn_filtro)
        self.menu_filtro.setStyleSheet(qss_menu_v4())
        self.btn_filtro.setMenu(self.menu_filtro)
        self.btn_filtro.setEnabled(False)
        barra.addWidget(self.btn_filtro)
        layout.addLayout(barra)

        self.aviso_conexoes = QWidget(conteudo)
        av_lay = QHBoxLayout(self.aviso_conexoes)
        av_lay.setContentsMargins(12, 4, 12, 4)
        self.lbl_conexoes = QLabel(self.aviso_conexoes)
        self.btn_mostrar_conexoes = QPushButton(self.tr("Mostrar"), self.aviso_conexoes)
        self.btn_mostrar_conexoes.clicked.connect(self._mostrar_conexoes)
        av_lay.addWidget(self.lbl_conexoes, 1)
        av_lay.addWidget(self.btn_mostrar_conexoes)
        self.aviso_conexoes.hide()
        layout.addWidget(self.aviso_conexoes)

        self._pilha = QStackedWidget(conteudo)
        self.lbl_vazio = QLabel(self.tr("Nenhum projeto aberto."), self._pilha)
        self.lbl_vazio.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.arvore_view = QTreeView(self._pilha)
        pal_arvore = self.arvore_view.palette()
        pal_arvore.setColor(QPalette.ColorRole.Highlight, QColor(TOKENS["accent-tint"]))
        pal_arvore.setColor(QPalette.ColorRole.HighlightedText, QColor("#1A1A1A"))
        self.arvore_view.setPalette(pal_arvore)
        self.arvore_view.setStyleSheet(
            f"QTreeView {{ background: {TOKENS['bg-canvas']}; border: none; outline: 0;"
            f" show-decoration-selected: 1; selection-background-color: {TOKENS['accent-tint']};"
            " selection-color: #1A1A1A; }\n"
            "QTreeView::item { min-height: 24px; border-radius: 5px; }\n"
            f"QTreeView::item:hover {{ background: {TOKENS['bg-field']}; }}\n"
            f"QTreeView::item:selected {{ background: {TOKENS['accent-tint']}; color: #1A1A1A; }}\n"
        )
        self._modelo = ModeloArvore(self.arvore_view)
        self.arvore_view.setModel(self._modelo)
        self.arvore_view.setItemDelegate(DelegateArvore(self.arvore_view))
        self.arvore_view.setHeaderHidden(True)
        self.arvore_view.setUniformRowHeights(True)
        self.arvore_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.arvore_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.arvore_view.setDragEnabled(True)
        self.arvore_view.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.arvore_view.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.arvore_view.setAcceptDrops(False)
        self.arvore_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.arvore_view.customContextMenuRequested.connect(self._ao_pedir_menu_contexto)
        self.arvore_view.selectionModel().selectionChanged.connect(self._ao_mudar_selecao)
        self.arvore_view.activated.connect(self._ao_ativar)
        self._pilha.addWidget(self.lbl_vazio)
        self._pilha.addWidget(self.arvore_view)
        self.sessao_pastas = SessaoPastas()
        self.painel_pastas = PainelPastas(self.sessao_pastas, conteudo)
        self.painel_pastas.selecao_pedida.connect(self.selecao_pedida)
        self.painel_pastas.hide()
        self.painel_vistas = PainelVistas(conteudo)
        self.campo_busca.textChanged.connect(self.painel_vistas.filtrar)
        self._divisor = QSplitter(Qt.Orientation.Vertical, conteudo)
        for parte, peso in ((self.painel_vistas, 0), (self._pilha, 3), (self.painel_pastas, 1)):
            self._divisor.addWidget(parte)
            self._divisor.setStretchFactor(self._divisor.count() - 1, peso)
        self._divisor.setCollapsible(0, False)
        self._divisor.splitterMoved.connect(self.painel_vistas.divisoria_movida)
        layout.addWidget(self._divisor, 1)
        self.setWidget(conteudo)

        self._atalho_busca = QShortcut(QKeySequence.StandardKey.Find, self)
        self._atalho_busca.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._atalho_busca.activated.connect(lambda: (self.campo_busca.setFocus(), self.campo_busca.selectAll()))
        self._atalho_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.campo_busca)
        self._atalho_esc.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._atalho_esc.activated.connect(self.campo_busca.clear)
        self._carga_concluida.connect(self._ao_carregar_arvore)

    def esta_vazio(self) -> bool:
        return self._raiz_original is None

    def modelo_arvore(self) -> ModeloArvore:
        return self._modelo

    def limpar(self) -> None:
        self._geracao += 1
        self.sessao_modelo = None  # solta o projeto fechado (pico de memoria: so o atual)
        self.raiz_pronta = None
        self._raiz_original = None
        self._guids_selecionados = ()
        self._apagados, self._nomes_novos = frozenset(), {}
        self._contagem_classes.clear()
        self._classes_ativas.clear()
        self._acoes_classe.clear()
        self.menu_filtro.clear()
        self.btn_filtro.setEnabled(False)
        self.aviso_conexoes.hide()
        self.campo_busca.blockSignals(True)
        self.campo_busca.clear()
        self.campo_busca.blockSignals(False)
        self.painel_vistas.limpar()
        self._sincronizando = True
        try:
            self._modelo.definir_raiz(None)
        finally:
            self._sincronizando = False
        self.lbl_vazio.setText(self.tr("Nenhum projeto aberto."))
        self._pilha.setCurrentWidget(self.lbl_vazio)
        self.sessao_pastas.reiniciar()
        self.painel_pastas.definir_nomes(None)
        self.painel_pastas.hide()
        self.modelo_ifc_pronto.emit(None)

    def _ao_mudar_selecao(self, _selecionados=None, _desmarcados=None) -> None:
        if self._sincronizando or self._raiz_original is None:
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
        linhas = sm.selectedRows()
        no = linhas[0].internalPointer() if len(linhas) == 1 else None
        if no is not None and no.tipo == "pavimento" and no.guid:
            self.pavimento_pedido.emit(no.guid)

    def _ao_ativar(self, index: QModelIndex) -> None:
        if index.isValid() and self._raiz_original is not None:
            self.foco_pedido.emit()

    def _ao_pedir_menu_contexto(self, ponto) -> None:
        if self._raiz_original is None:
            return
        idx = self.arvore_view.indexAt(ponto)
        if not idx.isValid():
            return
        sm = self.arvore_view.selectionModel()
        if sm is None:
            return
        if not sm.isSelected(idx):
            sm.select(
                idx,
                QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
            )
        vistos: dict[str, None] = {}
        for sel in sm.selectedRows():
            no: No | None = sel.internalPointer()
            if no is not None:
                for g in guids_do_no(no):
                    vistos.setdefault(g, None)
        guids = tuple(vistos)
        if guids:
            self.menu_contexto_pedido.emit(guids, self.arvore_view.viewport().mapToGlobal(ponto))

    def marcar_guids(self, guids: tuple) -> None:
        """Marca as linhas correspondentes aos GUIDs na arvore sem emitir selecao_pedida."""
        self._guids_selecionados = tuple(guids)
        sm = self.arvore_view.selectionModel()
        if sm is None or self._raiz_original is None:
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

    def mostrar_carregando(self) -> None:
        self.lbl_vazio.setText(self.tr("Carregando a árvore..."))
        self._pilha.setCurrentWidget(self.lbl_vazio)

    def carregar_sessao(self, sessao, raiz=None) -> None:
        """Monta a arvore sob ler() da sessao, sem reabrir o IFC (limite: um ler() durante a montagem).

        `raiz` ja montada (na thread da abertura) so e entregue; sem ela, monta em thread."""
        self._reabrir = self._caminhos_expandidos()  # o que estava aberto volta aberto na árvore nova
        self._geracao += 1
        gen = self._geracao
        if raiz is not None:
            self._carga_concluida.emit(gen, raiz, sessao._arquivo)
            return

        def trabalho() -> None:
            raiz = montar_arvore_sessao(sessao)
            self._carga_concluida.emit(gen, raiz, sessao._arquivo)

        threading.Thread(target=trabalho, daemon=True).start()

    def carregar_arquivo(self, caminho: str) -> None:
        """Abre o IFC fora da thread de UI para montar a arvore sem travar a janela."""
        if self.sessao_modelo is not None:  # projeto aberto: usa a sessao, nao reabre
            raiz, self.raiz_pronta = self.raiz_pronta, None
            return self.carregar_sessao(self.sessao_modelo, raiz)
        self._geracao += 1
        gen = self._geracao

        def trabalho() -> None:
            try:
                modelo = ifcopenshell.open(str(caminho))
                raiz = construir_arvore(modelo)
            except Exception as exc:
                registro.log.warning("árvore do modelo indisponível: %s", exc)
                modelo = None
                raiz = None
            self._carga_concluida.emit(gen, raiz, modelo)

        threading.Thread(target=trabalho, daemon=True).start()

    def _ao_carregar_arvore(self, gen: int, raiz: No | None, modelo=None) -> None:
        if gen == self._geracao and raiz is not None:
            self.definir_arvore(raiz)
            if self._reabrir:
                self._caminhos_expandidos(self._reabrir)
                self._reabrir = None
            self.arvore_pronta.emit()
            self.modelo_ifc_pronto.emit(modelo)

    def definir_arvore(self, raiz: No) -> None:
        self._raiz_original = raiz
        self._contagem_classes = _contar_classes(raiz)
        self._classes_ativas = set(self._contagem_classes) - {CLASSE_CONEXAO}
        self._reconstruir_menu_filtro()
        self._atualizar_visao()
        if not self.sessao_pastas._vinculado:
            self.sessao_pastas.reiniciar()
        self._nomes_pastas()
        self.painel_pastas.show()
        self.painel_vistas._repartir()

    def _nomes_pastas(self) -> None:
        nomes = {g: n for g, n in _mapa_nomes(self._raiz_original).items() if g not in self._apagados}
        self.painel_pastas.definir_nomes(nomes | self._nomes_novos)

    def aplicar_edicao(self, apagados, nomes) -> None:
        """Tira os apagados e troca nomes por GUID, sem remontar a arvore; guarda expansao e selecao."""
        apagados = frozenset(apagados)
        if self._raiz_original is None or (apagados, nomes) == (self._apagados, self._nomes_novos):
            return
        self._apagados, self._nomes_novos = apagados, dict(nomes)
        aberto = self._caminhos_expandidos()
        self._atualizar_visao()
        self._caminhos_expandidos(aberto)
        self._nomes_pastas()

    def _caminhos_expandidos(self, restaurar=None) -> set:
        achados = set()

        def anda(pai, caminho):
            for r in range(self._modelo.rowCount(pai)):
                idx = self._modelo.index(r, 0, pai)
                no = idx.internalPointer()
                c = (*caminho, (no.tipo, no.classe or no.nome))
                if restaurar is None and self.arvore_view.isExpanded(idx):
                    achados.add(c)
                elif restaurar is not None and c in restaurar:
                    self.arvore_view.expand(idx)
                if no.tipo != "elemento":
                    anda(idx, c)

        anda(QModelIndex(), ())
        return achados

    def _reconstruir_menu_filtro(self) -> None:
        self.menu_filtro.clear()
        self._acoes_classe.clear()
        for rotulo, fn in ((self.tr("Todas"), self._marcar_todas), (self.tr("Nenhuma"), self._desmarcar_todas)):
            ac = QAction(rotulo, self.menu_filtro)
            ac.triggered.connect(fn)
            self.menu_filtro.addAction(ac)
        self.menu_filtro.addSeparator()
        for cls in sorted(self._contagem_classes, key=lambda c: (nome_classe_pt(c).casefold(), c)):
            ac = QAction(f"{nome_classe_pt(cls)} ({self._contagem_classes[cls]})", self.menu_filtro)
            ac.setCheckable(True)
            ac.setChecked(cls in self._classes_ativas)
            ac.toggled.connect(lambda marcado, c=cls: self._alternar_classe(c, marcado))
            self.menu_filtro.addAction(ac)
            self._acoes_classe[cls] = ac
        self.btn_filtro.setEnabled(bool(self._contagem_classes))

    def _alternar_classe(self, classe: str, marcado: bool) -> None:
        self._classes_ativas.add(classe) if marcado else self._classes_ativas.discard(classe)
        self._atualizar_visao()

    def _definir_todas(self, marcado: bool) -> None:
        self._classes_ativas = set(self._contagem_classes) if marcado else set()
        for ac in self._acoes_classe.values():
            ac.blockSignals(True)
            ac.setChecked(marcado)
            ac.blockSignals(False)
        self._atualizar_visao()

    def _marcar_todas(self) -> None:
        self._definir_todas(True)

    def _desmarcar_todas(self) -> None:
        self._definir_todas(False)

    def _mostrar_conexoes(self) -> None:
        if CLASSE_CONEXAO in self._acoes_classe:
            self._acoes_classe[CLASSE_CONEXAO].setChecked(True)

    def _atualizar_visao(self) -> None:
        if self._raiz_original is None:
            return
        n_esc = self._contagem_classes.get(CLASSE_CONEXAO, 0)
        if n_esc > 0 and CLASSE_CONEXAO not in self._classes_ativas:
            self.lbl_conexoes.setText(self.tr("%n conexões escondidas", "", n_esc))
            self.aviso_conexoes.show()
        else:
            self.aviso_conexoes.hide()

        filtrado = filtrar_classes(editar_arvore(self._raiz_original, self._apagados, self._nomes_novos), self._classes_ativas, manter_vazios=True)
        termo = _normalizar(self.campo_busca.text().strip())
        busca_ativa = bool(termo)
        if busca_ativa:
            filtrado = _filtrar_busca(filtrado, termo) or replace(filtrado, filhos=(), contagem=0)
            if filtrado.contagem == 0:
                self._sincronizando = True
                try:
                    self._modelo.definir_raiz(None)
                finally:
                    self._sincronizando = False
                self.lbl_vazio.setText(self.tr("Nada com essa busca."))
                self._pilha.setCurrentWidget(self.lbl_vazio)
                return

        self._sincronizando = True
        try:
            self._modelo.definir_raiz(filtrado, busca_ativa=busca_ativa)
        finally:
            self._sincronizando = False
        self._pilha.setCurrentWidget(self.arvore_view)
        if busca_ativa:
            self.arvore_view.expandAll()
        else:
            self.arvore_view.collapseAll()

            def expande(parent_idx: QModelIndex) -> None:
                for r in range(self._modelo.rowCount(parent_idx)):
                    idx = self._modelo.index(r, 0, parent_idx)
                    if idx.internalPointer().tipo not in ("categoria", "elemento"):
                        self.arvore_view.expand(idx)
                        expande(idx)

            expande(QModelIndex())
        if self._guids_selecionados:
            self.marcar_guids(self._guids_selecionados)
