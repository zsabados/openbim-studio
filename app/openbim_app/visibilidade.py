# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor puro de visibilidade de elementos e categorias IFC (sem Qt)."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import math

from openbim_app.nomes_classes import nome_classe_pt


@dataclass(frozen=True)
class Motivo:
    """Razao pela qual um elemento esta oculto, sem geometria ou visivel."""

    codigo: str
    texto: str


class Visibilidade:
    """Gerencia visibilidade, isolamento e transparencia de elementos IFC."""

    def __init__(
        self,
        elementos: Mapping[str, str],
        com_desenho: Iterable[str],
    ) -> None:
        self._elementos: dict[str, str] = dict(elementos)
        self._classes: frozenset[str] = frozenset(self._elementos.values())
        self._com_desenho: frozenset[str] = frozenset(com_desenho)

        self._elementos_ocultos: set[str] = set()
        self._categorias_ocultas: set[str] = set()
        self._isolados: frozenset[str] | None = None
        self._transparentes: dict[str, float] = {}
        self._fora_do_corte: frozenset[str] = frozenset()
        self._versao: int = 0

    @property
    def versao(self) -> int:
        """Contador monotonicamente crescente a cada mudanca efetiva de estado."""
        return self._versao

    def _validar_guids(self, guids: Iterable[str]) -> list[str]:
        lista = list(guids)
        for guid in lista:
            if guid not in self._elementos:
                raise KeyError(guid)
        return lista

    def _validar_classe(self, classe: str) -> None:
        if classe not in self._classes:
            raise KeyError(classe)

    def ocultar_elementos(self, guids: Iterable[str]) -> None:
        """Oculta os elementos informados."""
        lista = self._validar_guids(guids)
        antes = len(self._elementos_ocultos)
        self._elementos_ocultos.update(lista)
        if len(self._elementos_ocultos) != antes:
            self._versao += 1

    def mostrar_elementos(self, guids: Iterable[str]) -> None:
        """Remove a ocultacao individual dos elementos informados."""
        lista = self._validar_guids(guids)
        antes = len(self._elementos_ocultos)
        self._elementos_ocultos.difference_update(lista)
        if len(self._elementos_ocultos) != antes:
            self._versao += 1

    def ocultar_categoria(self, classe: str) -> None:
        """Oculta todos os elementos da classe IFC informada."""
        self._validar_classe(classe)
        if classe not in self._categorias_ocultas:
            self._categorias_ocultas.add(classe)
            self._versao += 1

    def mostrar_categoria(self, classe: str) -> None:
        """Remove a ocultacao da classe IFC informada."""
        self._validar_classe(classe)
        if classe in self._categorias_ocultas:
            self._categorias_ocultas.remove(classe)
            self._versao += 1

    def isolar(self, guids: Iterable[str]) -> None:
        """Isola apenas os elementos informados, substituindo isolamento anterior."""
        novo = frozenset(self._validar_guids(guids))
        if self._isolados != novo:
            self._isolados = novo
            self._versao += 1

    def isolar_categoria(self, classe: str) -> None:
        """Isola todos os elementos da classe IFC informada."""
        self._validar_classe(classe)
        novo = frozenset(g for g, c in self._elementos.items() if c == classe)
        if self._isolados != novo:
            self._isolados = novo
            self._versao += 1

    def limpar_isolamento(self) -> None:
        """Remove o isolamento ativo, sem alterar outras regras."""
        if self._isolados is not None:
            self._isolados = None
            self._versao += 1

    def mostrar_tudo(self) -> None:
        """Limpa elementos ocultos, categorias ocultas e isolamento, mantendo a transparencia."""
        if not (self._elementos_ocultos or self._categorias_ocultas or self._isolados is not None):
            return
        self._elementos_ocultos.clear()
        self._categorias_ocultas.clear()
        self._isolados = None
        self._versao += 1

    def definir_transparencia(self, guids: Iterable[str], alfa: float) -> None:
        """Define transparencia alfa em (0, 1] para os elementos; 1.0 remove."""
        if isinstance(alfa, bool) or not isinstance(alfa, (int, float)):
            raise ValueError(f"Alfa invalido: {alfa!r}")
        valor = float(alfa)
        if math.isnan(valor) or not (0.0 < valor <= 1.0):
            raise ValueError(f"Alfa fora de (0, 1]: {alfa!r}")

        lista = self._validar_guids(guids)
        mudou = False
        if valor == 1.0:
            for guid in lista:
                if guid in self._transparentes:
                    del self._transparentes[guid]
                    mudou = True
        else:
            for guid in lista:
                if self._transparentes.get(guid) != valor:
                    self._transparentes[guid] = valor
                    mudou = True
        if mudou:
            self._versao += 1

    def definir_fora_do_corte(self, guids: Iterable[str]) -> None:
        """Define o conjunto de GUIDs inteiramente fora do corte 3D."""
        novo = frozenset(self._validar_guids(guids))
        if self._fora_do_corte != novo:
            self._fora_do_corte = novo
            self._versao += 1

    def redefinir(self) -> None:
        """Restaura visibilidade, isolamento e transparencia ao estado inicial."""
        if not self.alterada():
            return
        self._elementos_ocultos.clear()
        self._categorias_ocultas.clear()
        self._isolados = None
        self._transparentes.clear()
        self._versao += 1

    def ocultos(self) -> frozenset[str]:
        """Retorna o conjunto de GUIDs efetivamente ocultos."""
        return frozenset(
            guid
            for guid, classe in self._elementos.items()
            if (
                guid in self._elementos_ocultos
                or classe in self._categorias_ocultas
                or (self._isolados is not None and guid not in self._isolados)
            )
        )

    def transparentes(self) -> dict[str, float]:
        """Retorna copia do mapa de GUIDs transparentes e seus valores de alfa."""
        return dict(self._transparentes)

    def alterada(self) -> bool:
        """Indica se ha alguma regra de ocultacao, isolamento ou transparencia ativa."""
        return bool(
            self._elementos_ocultos
            or self._categorias_ocultas
            or self._isolados is not None
            or self._transparentes
        )

    def motivos(self, guid: str) -> list[Motivo]:
        """Explica os motivos de visibilidade de um elemento na ordem fixa."""
        if guid not in self._elementos:
            raise KeyError(guid)

        classe = self._elementos[guid]
        resultado: list[Motivo] = []
        if classe in self._categorias_ocultas:
            nome_pt = nome_classe_pt(classe)
            resultado.append(
                Motivo("categoria_oculta", f"A categoria {nome_pt} está oculta.")
            )
        if guid in self._elementos_ocultos:
            resultado.append(
                Motivo("elemento_oculto", "O elemento foi ocultado manualmente.")
            )
        if self._isolados is not None and guid not in self._isolados:
            resultado.append(
                Motivo(
                    "isolamento",
                    "O elemento está oculto por isolamento de outros elementos.",
                )
            )
        if guid in self._fora_do_corte:
            resultado.append(
                Motivo("fora_do_corte", "O elemento está fora do corte 3D.")
            )
        if resultado:
            return resultado

        if guid not in self._com_desenho:
            return [
                Motivo("sem_geometria", "O elemento não possui geometria para exibição.")
            ]
        return [Motivo("nenhum", "O elemento está visível.")]
