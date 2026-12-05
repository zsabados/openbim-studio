# SPDX-License-Identifier: AGPL-3.0-or-later
"""Controlador de visibilidade que integra Visibilidade, arvore, menu, Camadas e viewport 3D."""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu, QWidget
import shiboken6

from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_ui import PopoverCamadas, menu_contexto


class ControladorVisibilidade:
    """Liga o motor Visibilidade a arvore do modelo, menu de contexto, popover Camadas e viewport."""

    def __init__(self, painel_modelo, viewport) -> None:
        self._painel = painel_modelo
        self._viewport = viewport
        self._elementos: dict[str, tuple[str, str]] = {}
        self._vis: Visibilidade | None = None
        self._popover: PopoverCamadas | None = None
        self._painel.menu_contexto_pedido.connect(self._ao_pedir_menu)

    @property
    def vis(self) -> Visibilidade | None:
        """Motor de visibilidade atual ou None quando nenhum modelo esta ativo."""
        return self._vis

    def definir_modelo(
        self,
        elementos: Mapping[str, tuple[str, str]],
        com_desenho: Iterable[str],
    ) -> None:
        """Cria uma nova instancia de Visibilidade para o modelo e aplica ao viewport e arvore."""
        self._elementos = dict(elementos)
        classes_por_guid = {guid: classe for guid, (_, classe) in self._elementos.items()}
        self._vis = Visibilidade(classes_por_guid, com_desenho=com_desenho)
        self._painel.modelo_arvore().definir_visibilidade(self._vis)
        self.aplicar()

    def menu(self, guids: Sequence[str], parent: QWidget | None = None) -> QMenu:
        """Constroi o menu de contexto de visibilidade ligado a aplicar()."""
        if self._vis is None:
            return QMenu(parent)
        return menu_contexto(self._vis, self._elementos, guids, ao_mudar=self.aplicar, parent=parent)

    def popover(self, parent: QWidget | None = None) -> PopoverCamadas | None:
        """Cria o popover Camadas ligado a mesma instancia de Visibilidade."""
        if self._vis is None:
            return None
        pop = PopoverCamadas(self._vis, self._elementos, parent=parent)
        pop.mudou.connect(self.aplicar)
        return pop

    def aplicar(self) -> None:
        """Propaga ocultos e transparencias ao viewport e atualiza a arvore."""
        if self._vis is None:
            return
        self._viewport.definir_ocultos(sorted(self._vis.ocultos()))
        self._viewport.definir_transparencias(self._vis.transparentes())
        self._painel.modelo_arvore().atualizar_visibilidade()

    def limpar(self) -> None:
        """Remove o modelo atual e restaura viewport e arvore ao estado neutro."""
        if self._popover is not None and shiboken6.isValid(self._popover):
            self._popover.close()
        self._popover = None
        self._vis = None
        self._elementos = {}
        self._viewport.definir_ocultos([])
        self._viewport.definir_transparencias({})
        self._painel.modelo_arvore().definir_visibilidade(None)

    def pedir_menu(self, guids: tuple[str, ...], pos: QPoint | None) -> None:
        """Exibe o menu de contexto de visibilidade para os GUIDs informados."""
        if self._vis is None:
            return
        menu = self.menu(guids, parent=self._painel)
        self._exibir(menu, pos)

    def abrir_camadas(self, ancora: QWidget | None = None) -> PopoverCamadas | None:
        """Abre o popover Camadas abaixo da ancora (alinhado a direita), fechando o anterior."""
        if self._vis is None:
            return None
        if self._popover is not None and shiboken6.isValid(self._popover):
            self._popover.close()
        self._popover = None
        parent = ancora.window() if ancora is not None else self._painel
        pop = self.popover(parent=parent)
        if pop is None:
            return None
        pop.adjustSize()
        if ancora is not None:
            canto_inf_dir = ancora.mapToGlobal(QPoint(ancora.width(), ancora.height()))
            pop.move(canto_inf_dir.x() - pop.width(), canto_inf_dir.y() + 4)
        pop.show()
        self._popover = pop
        return pop

    def _ao_pedir_menu(self, guids: tuple[str, ...], pos: QPoint | None) -> None:
        if guids:
            self.pedir_menu(guids, pos)

    def _exibir(self, menu: QMenu, pos: QPoint | None) -> None:
        if pos is not None:
            menu.popup(pos)
