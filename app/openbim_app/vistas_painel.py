# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seção VISTAS do Navegador do projeto (F2-S13-V01): Plantas, Forros e Cortes, acima do MODELO."""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QLabel, QSizePolicy, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from openbim_app import vistas_ifc
from openbim_app.icones import icone
from openbim_app.tema import TOKENS

_DADO = Qt.ItemDataRole.UserRole  # ("vista", gid, tipo) ou ("sem", gid do pavimento, nome)


def _normalizar(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()


def ler(arquivo, editavel: bool) -> tuple:
    """(vistas, pavimentos sem planta) do IFC, como os menus de Vista; quem chama segura o `ler()` da sessão."""
    vistas = []
    for v in vistas_ifc.listar_vistas(arquivo):
        nome = v.get("nome")
        nome = nome if isinstance(nome, str) and nome.strip() else v["gid"]
        vistas.append((v.get("tipo"), v["gid"], nome))
    sem = [(p.GlobalId, p.Name or p.GlobalId)
           for p in vistas_ifc.pavimentos_sem_planta(arquivo)] if editavel else []
    return tuple(vistas), tuple(sem)


class _Delegate(QStyledItemDelegate):
    """A linha da vista aberta é pintada pela árvore: aqui ela não leva fundo de seleção nem de mouse por cima."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if self.parent().aberta(index):
            option.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)


class _Arvore(QTreeWidget):
    abrir = Signal(QTreeWidgetItem)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ativa = None  # gid da vista na aba da frente
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # como a busca: não rouba as teclas do desenho
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setItemDelegate(_Delegate(self))
        self.setStyleSheet(
            "QTreeView { show-decoration-selected: 0; }\n"
            f"QTreeView::item:selected {{ background: {TOKENS['bg-hover']}; color: {TOKENS['text-primary']}; }}"
        )
        self.itemDoubleClicked.connect(lambda i, _c: self.abrir.emit(i))
        for sinal in (self.itemExpanded, self.itemCollapsed):
            sinal.connect(lambda _i: self.ajustar())

    def aberta(self, index) -> bool:
        dado = index.data(_DADO)
        return bool(dado) and dado[0] == "vista" and dado[1] == self.ativa

    def drawRow(self, pintor, opcao, index) -> None:
        if self.aberta(index):
            pintor.fillRect(opcao.rect, QColor(TOKENS["accent-solid"]))
        super().drawRow(pintor, opcao, index)

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentItem() is not None:
            return self.abrir.emit(self.currentItem())
        super().keyPressEvent(ev)

    def ajustar(self) -> None:
        """Altura das linhas à mostra, até 8 (o divisor não segue o sizeHint sozinho); acima disso, rola."""
        linhas, item = 0, self.topLevelItem(0)
        while item is not None and linhas < 8:
            linhas, item = linhas + (not item.isHidden()), self.itemBelow(item)
        self.setFixedHeight(linhas * max(self.sizeHintForRow(0), 22) + 4)


class PainelVistas(QWidget):
    abrir_pedido = Signal(str)  # gid da vista
    criar_pedido = Signal(str, str)  # gid e nome do pavimento sem planta

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dados = None
        self._termo = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.arvore = _Arvore(self)
        self.arvore.abrir.connect(self._abrir)
        for texto, meio in ((self.tr("VISTAS"), self.arvore), (self.tr("MODELO"), None)):
            rotulo = QLabel(texto, self)
            rotulo.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {TOKENS['text-muted']}; padding: 2px 4px;")
            layout.addWidget(rotulo)
            if meio is not None:
                layout.addWidget(meio)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.hide()

    def limpar(self) -> None:
        self._dados, self._termo = None, ""
        self.arvore.clear()
        self.hide()

    def definir(self, vistas: tuple, sem_planta: tuple) -> None:
        if (vistas, sem_planta) == self._dados:
            return
        self._dados = (vistas, sem_planta)
        a = self.arvore
        rolagem = a.verticalScrollBar().value()
        atual = a.currentItem().data(0, _DADO) if a.currentItem() is not None else None
        fechados = {a.topLevelItem(i).text(0) for i in range(a.topLevelItemCount()) if not a.topLevelItem(i).isExpanded()}
        a.clear()
        for tipo, titulo in (("PLANTA", self.tr("Plantas")), ("FORRO", self.tr("Forros")), ("CORTE", self.tr("Cortes"))):
            folhas = [(nome, ("vista", gid, t)) for t, gid, nome in vistas if t == tipo]
            if tipo == "PLANTA":
                folhas += [(nome, ("sem", gid, nome)) for gid, nome in sem_planta]
            elif not folhas:
                continue
            grupo = QTreeWidgetItem(a, [titulo])
            grupo.setFlags(Qt.ItemFlag.ItemIsEnabled)
            grupo.setExpanded(titulo not in fechados)
            for nome, dado in folhas:
                item = QTreeWidgetItem(grupo, [nome])
                item.setData(0, _DADO, dado)
                item.setToolTip(0, self.tr("Duplo clique para criar a planta") if dado[0] == "sem" else nome)
                if dado == atual:
                    a.setCurrentItem(item)
        self.marcar(a.ativa)
        self.filtrar(self._termo)
        a.verticalScrollBar().setValue(rolagem)
        self.show()

    def _itens(self):
        for i in range(self.arvore.topLevelItemCount()):
            grupo = self.arvore.topLevelItem(i)
            yield grupo, [grupo.child(j) for j in range(grupo.childCount())]

    def marcar(self, gid) -> None:
        """Linha azul cheia na vista da aba da frente (None = 3D)."""
        self.arvore.ativa = gid
        for _grupo, folhas in self._itens():
            for item in folhas:
                especie, alvo, tipo = item.data(0, _DADO)
                aberta = especie == "vista" and alvo == gid
                cor = "#FFFFFF" if aberta else TOKENS["text-muted"] if especie == "sem" else None
                item.setData(0, Qt.ItemDataRole.ForegroundRole, QBrush(QColor(cor)) if cor else None)
                estado = "ativo" if aberta else "desativado" if especie == "sem" else "repouso"
                item.setIcon(0, icone("cut" if tipo == "CORTE" else "plan", 16, estado))
        self.arvore.viewport().update()

    def filtrar(self, termo: str) -> None:
        self._termo = termo
        termo = _normalizar(termo.strip())
        for grupo, folhas in self._itens():
            for item in folhas:
                item.setHidden(termo not in _normalizar(item.text(0)))
            grupo.setHidden(bool(termo) and all(i.isHidden() for i in folhas))
            if termo:
                grupo.setExpanded(True)
        self.arvore.ajustar()

    def _abrir(self, item) -> None:
        dado = item.data(0, _DADO)
        if not dado:
            return
        if dado[0] == "sem":
            self.criar_pedido.emit(dado[1], dado[2])
        else:
            self.abrir_pedido.emit(dado[1])
