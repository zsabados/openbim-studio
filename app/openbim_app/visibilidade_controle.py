# SPDX-License-Identifier: AGPL-3.0-or-later
"""Controlador de visibilidade que integra Visibilidade, arvore, menu, Camadas e viewport 3D."""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu, QWidget
import shiboken6

from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_ui import PopoverCamadas, menu_contexto


def mapa_partes(modelo, guids: Iterable[str]) -> dict[str, str]:
    """Mapeia cada descendente de IfcRelAggregates (recursivo) para o guid raiz em guids."""
    guids_set = set(guids)
    if modelo is None or not guids_set:
        return {}
    mapa: dict[str, str] = {}
    for raiz_guid in guids_set:
        try:
            raiz_ent = modelo.by_guid(raiz_guid)
        except RuntimeError:
            continue
        pilha = [raiz_ent]
        visitados = {raiz_guid}
        while pilha:
            atual = pilha.pop()
            for rel in getattr(atual, "IsDecomposedBy", ()) or ():
                for filho in getattr(rel, "RelatedObjects", ()) or ():
                    f_guid = getattr(filho, "GlobalId", None)
                    if not f_guid or f_guid in visitados or f_guid in guids_set:
                        continue
                    visitados.add(f_guid)
                    mapa[f_guid] = raiz_guid
                    pilha.append(filho)
    return mapa


class ControladorVisibilidade:
    """Liga o motor Visibilidade a arvore do modelo, menu de contexto, popover Camadas e viewport."""

    def __init__(self, painel_modelo, viewport) -> None:
        self._painel = painel_modelo
        self._viewport = viewport
        self._elementos: dict[str, tuple[str, str]] = {}
        self._partes: dict[str, str] = {}
        self._filhos_por_pai: dict[str, list[str]] = {}
        self._vis: Visibilidade | None = None
        self._popover: PopoverCamadas | None = None
        self._painel.menu_contexto_pedido.connect(self._ao_pedir_menu)
        corte_mudou = getattr(self._viewport, "corte_mudou", None)
        if corte_mudou is not None:
            corte_mudou.connect(self._ao_mudar_corte)

    @property
    def vis(self) -> Visibilidade | None:
        """Motor de visibilidade atual ou None quando nenhum modelo esta ativo."""
        return self._vis

    def definir_modelo(
        self,
        elementos: Mapping[str, tuple[str, str]],
        com_desenho: Iterable[str],
        partes: Mapping[str, str] | None = None,
    ) -> None:
        """Cria uma nova instancia de Visibilidade para o modelo e aplica ao viewport e arvore."""
        self._elementos = dict(elementos)
        self._partes = dict(partes) if partes else {}
        self._filhos_por_pai = {}
        for parte, raiz in self._partes.items():
            self._filhos_por_pai.setdefault(raiz, []).append(parte)
        desenhados = set(com_desenho)
        for parte, raiz in self._partes.items():
            if parte in desenhados:
                desenhados.add(raiz)
        classes_por_guid = {guid: classe for guid, (_, classe) in self._elementos.items()}
        self._vis = Visibilidade(classes_por_guid, com_desenho=desenhados)
        self._painel.modelo_arvore().definir_visibilidade(self._vis)
        self.aplicar()

    def _resolver_guids(self, guids: Iterable[str]) -> list[str]:
        vistos: dict[str, None] = {}
        for g in guids:
            raiz = self._partes.get(g, g)
            if raiz in self._elementos:
                vistos.setdefault(raiz, None)
        return list(vistos)

    def menu(self, guids: Sequence[str], parent: QWidget | None = None) -> QMenu:
        """Constroi o menu de contexto de visibilidade ligado a aplicar()."""
        if self._vis is None:
            return QMenu(parent)
        alvos = self._resolver_guids(guids)
        if not alvos:
            return QMenu(parent)
        return menu_contexto(self._vis, self._elementos, alvos, ao_mudar=self.aplicar, parent=parent)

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
        ocultos = set(self._vis.ocultos())
        for pai in list(ocultos):
            ocultos.update(self._filhos_por_pai.get(pai, ()))
        self._viewport.definir_ocultos(sorted(ocultos))
        transp = dict(self._vis.transparentes())
        for pai, valor in list(transp.items()):
            for parte in self._filhos_por_pai.get(pai, ()):
                transp[parte] = valor
        self._viewport.definir_transparencias(transp)
        self._painel.modelo_arvore().atualizar_visibilidade()

    def limpar(self) -> None:
        """Remove o modelo atual e restaura viewport e arvore ao estado neutro."""
        if self._popover is not None and shiboken6.isValid(self._popover):
            self._popover.close()
        self._popover = None
        self._vis = None
        self._elementos = {}
        self._partes = {}
        self._filhos_por_pai = {}
        self._viewport.definir_ocultos([])
        self._viewport.definir_transparencias({})
        self._painel.modelo_arvore().definir_visibilidade(None)

    def pedir_menu(self, guids: tuple[str, ...], pos: QPoint | None) -> None:
        """Exibe o menu de contexto de visibilidade para os GUIDs informados."""
        if self._vis is None:
            return
        alvos = tuple(self._resolver_guids(guids))
        if not alvos:
            return
        menu = self.menu(alvos, parent=self._painel)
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

    def _ao_mudar_corte(self) -> None:
        if self._vis is None:
            return
        guid_fora = getattr(self._viewport, "guid_fora_do_corte", None)
        fora = [g for g in self._elementos if guid_fora(g)] if guid_fora is not None else []
        self._vis.definir_fora_do_corte(fora)
        self._painel.modelo_arvore().atualizar_visibilidade()

    def _ao_pedir_menu(self, guids: tuple[str, ...], pos: QPoint | None) -> None:
        if guids:
            self.pedir_menu(guids, pos)

    def _exibir(self, menu: QMenu, pos: QPoint | None) -> None:
        if pos is not None:
            menu.popup(pos)
