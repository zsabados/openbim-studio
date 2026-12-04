# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ligacao entre selecao do viewport, modelo IFC e painel Propriedades."""
from __future__ import annotations

from PySide6.QtCore import QObject

from openbim_app.nomes_classes import nome_classe_pt
from openbim_app.propriedades_modelo import (
    Ficha, Grupo, Linha, combinar_fichas, ficha_propriedades,
)
from openbim_app.propriedades_painel import PainelPropriedades

LIMITE_COMBINAR = 200


class ControladorPropriedades(QObject):
    """Coordena a exibicao da ficha de propriedades conforme o modelo e a selecao."""

    def __init__(self, painel: PainelPropriedades, parent: QObject | None = None):
        super().__init__(parent)
        self._painel = painel
        self._modelo = None

    def definir_modelo(self, modelo) -> None:
        """Atualiza o modelo IFC ativo e limpa o painel de propriedades."""
        self._modelo = modelo
        self._painel.limpar()

    def selecao_mudou(self, guids) -> None:
        """Atualiza o painel de propriedades para os GlobalIds selecionados."""
        if self._modelo is None or not guids:
            self._painel.limpar()
            return

        if len(guids) > LIMITE_COMBINAR:
            self._exibir_resumo_classes(guids)
            return

        fichas = [f for f in (ficha_propriedades(self._modelo, g) for g in guids) if f is not None]
        if not fichas:
            self._painel.limpar()
        elif len(fichas) == 1:
            self._painel.definir_ficha(fichas[0])
        else:
            self._painel.definir_ficha(combinar_fichas(fichas))

    def _exibir_resumo_classes(self, guids) -> None:
        """Monta ficha resumida com contagem por classe sem extrair Psets/Qtos."""
        contagem: dict[str, int] = {}
        ultimo_guid: str | None = None
        total = 0

        for guid in guids:
            try:
                elem = self._modelo.by_guid(guid)
            except Exception:
                elem = None
            if elem is None:
                continue
            total += 1
            ultimo_guid = guid
            cls_pt = nome_classe_pt(elem.is_a())
            contagem[cls_pt] = contagem.get(cls_pt, 0) + 1

        if total == 0:
            self._painel.limpar()
            return
        if total == 1 and ultimo_guid is not None:
            self._painel.definir_ficha(ficha_propriedades(self._modelo, ultimo_guid))
            return

        linhas = tuple(
            Linha(cls_pt, str(qtd))
            for cls_pt, qtd in sorted(contagem.items(), key=lambda item: (-item[1], item[0]))
        )
        self._painel.definir_ficha(Ficha(
            guid="",
            nome=f"{total} selecionados",
            classe="",
            classe_pt="",
            grupos=(Grupo("Por classe", linhas, "identificacao"),),
        ))
