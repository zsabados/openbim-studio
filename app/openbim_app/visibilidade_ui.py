# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pecas flutuantes de interface para visibilidade: Camadas e menu."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QPushButton, QVBoxLayout, QWidget,
)

from openbim_app.nomes_classes import nome_classe_pt
from openbim_app.propriedades_painel import _normalizar
from openbim_app.visibilidade import Visibilidade

_ESTILO_V4 = """
QFrame#PopoverCamadas { background-color: #FFFFFF; border: 1px solid #DCDCDC; border-radius: 6px; color: #1E1E1E; }
QLabel { color: #1E1E1E; background: transparent; }
QLabel#TituloPainel { font-weight: 600; font-size: 13px; }
QLabel#SeloContagem { color: #757575; font-size: 11px; padding: 1px 6px; }
QLabel#SeloContagem[oculta="true"] { color: #595959; border: 1px dashed #8C8C8C; border-radius: 5px; }
QLineEdit { background-color: #F5F5F5; border: 1px solid #DCDCDC; border-radius: 5px; padding: 5px 8px; color: #1E1E1E; }
QListWidget { background-color: #FFFFFF; border: none; color: #1E1E1E; }
QListWidget::item { padding: 4px 2px; }
QListWidget::item:hover { background-color: #F0F4F8; }
QPushButton#BotaoSecundario { background-color: #FFFFFF; color: #1E1E1E; border: 1px solid #DCDCDC; border-radius: 5px; padding: 5px 12px; }
QPushButton#BotaoSecundario:hover { background-color: #F0F4F8; }
QPushButton#BotaoSecundario:disabled { color: #C2C2C2; }
QMenu#MenuContextoVisibilidade { background-color: #FFFFFF; border: 1px solid #DCDCDC; color: #1E1E1E; padding: 4px; }
QMenu#MenuContextoVisibilidade::item { padding: 5px 16px; border-radius: 4px; }
QMenu#MenuContextoVisibilidade::item:selected { background-color: #F0F4F8; }
QMenu#MenuContextoVisibilidade::item:disabled { color: #C2C2C2; }
"""


def _reaplicar_estilo(widget: QWidget) -> None:
    """Reaplica o stylesheet apos mudanca de propriedade dinamica."""
    estilo = widget.style()
    estilo.unpolish(widget)
    estilo.polish(widget)


class PopoverCamadas(QFrame):
    """Popover flutuante com categorias da vista, busca e 'Mostrar tudo'."""

    mudou = Signal()

    def __init__(self, vis: Visibilidade, elementos: Mapping[str, tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("PopoverCamadas")
        self.setStyleSheet(_ESTILO_V4)
        self._vis = vis
        self._contagem = Counter(classe for _, classe in elementos.values())
        self._exemplo_guid: dict[str, str] = {}
        for guid, (_, classe) in elementos.items():
            self._exemplo_guid.setdefault(classe, guid)
        self._selos: dict[str, QLabel] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        titulo = QLabel(self.tr("O que aparece nesta vista (Camadas)"), self)
        titulo.setObjectName("TituloPainel")
        layout.addWidget(titulo)

        self.campo_busca = QLineEdit(self)
        self.campo_busca.setPlaceholderText(self.tr("Buscar categoria..."))
        self.campo_busca.textChanged.connect(self._filtrar)
        layout.addWidget(self.campo_busca)

        self.lista = QListWidget(self)
        self.lista.itemChanged.connect(self._ao_alternar_item)
        layout.addWidget(self.lista)

        rodape = QHBoxLayout()
        self.btn_mostrar_tudo = QPushButton(self.tr("Mostrar tudo"), self)
        self.btn_mostrar_tudo.setObjectName("BotaoSecundario")
        self.btn_mostrar_tudo.clicked.connect(self._ao_mostrar_tudo)
        rodape.addWidget(self.btn_mostrar_tudo)
        rodape.addStretch(1)
        layout.addLayout(rodape)

        self._montar_lista()
        self.atualizar()

    def _categoria_oculta(self, classe: str) -> bool:
        guid = self._exemplo_guid[classe]
        return any(m.codigo == "categoria_oculta" for m in self._vis.motivos(guid))

    def rotulo_contagem(self, classe: str) -> str:
        """Retorna o texto de contagem da categoria ou 'N ocultos' quando oculta."""
        total = self._contagem.get(classe, 0)
        return f"{total} ocultos" if self._categoria_oculta(classe) else str(total)

    def _montar_lista(self) -> None:
        classes = sorted(
            self._contagem,
            key=lambda c: (-self._contagem[c], _normalizar(nome_classe_pt(c))),
        )
        self.lista.blockSignals(True)
        try:
            self.lista.clear()
            self._selos.clear()
            for classe in classes:
                item = QListWidgetItem(nome_classe_pt(classe))
                item.setData(Qt.ItemDataRole.UserRole, classe)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                self.lista.addItem(item)

                linha_w = QWidget(self.lista)
                linha_w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                hl = QHBoxLayout(linha_w)
                hl.setContentsMargins(0, 0, 4, 0)
                hl.addStretch(1)
                selo = QLabel(linha_w)
                selo.setObjectName("SeloContagem")
                hl.addWidget(selo)
                self.lista.setItemWidget(item, linha_w)
                self._selos[classe] = selo
        finally:
            self.lista.blockSignals(False)

    def _filtrar(self) -> None:
        termo = _normalizar(self.campo_busca.text().strip())
        for i in range(self.lista.count()):
            item = self.lista.item(i)
            item.setHidden(bool(termo) and termo not in _normalizar(item.text()))

    def atualizar(self) -> None:
        """Sincroniza caixas de marcar, selos e botao com o estado atual do motor."""
        self.lista.blockSignals(True)
        try:
            for i in range(self.lista.count()):
                item = self.lista.item(i)
                classe = item.data(Qt.ItemDataRole.UserRole)
                oculta = self._categoria_oculta(classe)
                item.setCheckState(Qt.CheckState.Unchecked if oculta else Qt.CheckState.Checked)
                selo = self._selos[classe]
                selo.setText(self.rotulo_contagem(classe))
                selo.setProperty("oculta", oculta)
                _reaplicar_estilo(selo)
        finally:
            self.lista.blockSignals(False)

        self._filtrar()
        self.btn_mostrar_tudo.setEnabled(bool(self._vis.ocultos()))

    def _ao_alternar_item(self, item: QListWidgetItem) -> None:
        classe = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self._vis.mostrar_categoria(classe)
        else:
            self._vis.ocultar_categoria(classe)
        self.atualizar()
        self.mudou.emit()

    def _ao_mostrar_tudo(self) -> None:
        self._vis.mostrar_tudo()
        self.atualizar()
        self.mudou.emit()


def menu_contexto(
    vis: Visibilidade, elementos: Mapping[str, tuple[str, str]], guids: Sequence[str], *,
    ao_mudar: Callable[[], None], parent: QWidget | None = None,
) -> QMenu:
    """Constroi o menu de contexto de visibilidade para os elementos selecionados."""
    menu = QMenu(parent)
    menu.setObjectName("MenuContextoVisibilidade")
    menu.setStyleSheet(_ESTILO_V4)

    def _add(alvo: QMenu, texto: str, fn: Callable[[], None]) -> QAction:
        act = alvo.addAction(texto)
        act._menu_ref = menu  # mantem QMenu vivo enquanto a QAction for referenciada
        act.triggered.connect(lambda: (fn(), ao_mudar()))
        return act

    lista_guids = list(guids)
    if lista_guids:
        sufixo = "elementos" if len(lista_guids) > 1 else "elemento"
        ocultos = vis.ocultos()
        if all(g in ocultos for g in lista_guids):
            _add(menu, f"Mostrar {sufixo}", lambda: vis.mostrar_elementos(lista_guids))
        else:
            _add(menu, f"Ocultar {sufixo}", lambda: vis.ocultar_elementos(lista_guids))

        classes = {elementos[g][1] for g in lista_guids}
        classe_unica = next(iter(classes)) if len(classes) == 1 else None
        if classe_unica is not None:
            _add(menu, f"Ocultar categoria {nome_classe_pt(classe_unica)}",
                 lambda: vis.ocultar_categoria(classe_unica))

        _add(menu, f"Isolar {sufixo}", lambda: vis.isolar(lista_guids))

        if classe_unica is not None:
            _add(menu, f"Isolar categoria {nome_classe_pt(classe_unica)}",
                 lambda: vis.isolar_categoria(classe_unica))

        sub_transp = menu.addMenu("Transparência")
        for rotulo, alfa in (("100% (opaco)", 1.0), ("75%", 0.75), ("50%", 0.5), ("25%", 0.25)):
            _add(sub_transp, rotulo, lambda a=alfa: vis.definir_transparencia(lista_guids, a))

        menu.addSeparator()

    act_tudo = _add(menu, "Mostrar tudo", vis.mostrar_tudo)
    act_tudo.setEnabled(bool(vis.ocultos()))
    return menu
