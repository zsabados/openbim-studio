# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor das pastas do usuário na memória da sessão, com desfazer e refazer."""
from collections.abc import Callable

import ifcopenshell

from openbim_app import pastas_projeto
from openbim_app.lateral import Lateral
from openbim_app.pastas_projeto import Pasta
from openbim_app.sessao_modelo import ModeloOcupado, SessaoModelo
from openbim_app.transacao import Historico, Resumo


class SessaoPastas:
    """Gerencia pastas livres da sessão em memória com histórico de desfazer/refazer."""

    def __init__(self) -> None:
        self.ouvintes: list[Callable[[], None]] = []
        self._vinculado = False
        self._avisar: Callable[[str], None] | None = None
        self._iniciar_estado()

    def _iniciar_estado(self) -> None:
        arquivo = ifcopenshell.file(schema="IFC4")
        self._lateral = Lateral(None)
        self._sessao = SessaoModelo(arquivo)
        self._historico = Historico(self._sessao, self._lateral)

    def _notificar(self) -> None:
        for ouvinte in list(self.ouvintes):
            ouvinte()

    def vincular(
        self,
        sessao: SessaoModelo,
        historico: Historico,
        lateral: Lateral,
        *,
        avisar: Callable[[str], None] | None = None,
    ) -> None:
        """Liga a sessao de pastas ao projeto real sem encerrar o historico externo."""
        if not self._vinculado:
            self._historico.encerrar()
        self._sessao = sessao
        self._historico = historico
        self._lateral = lateral
        self._avisar = avisar
        self._vinculado = True
        self._notificar()

    def _avisar_ocupado(self) -> None:
        if self._avisar is not None:
            self._avisar("Modelo ocupado, tente novamente")

    def _executar(self, fn, *args):
        espera = 0.2 if self._vinculado else None
        try:
            with self._sessao.escrever(espera=espera) as esc, self._historico.transacao(esc) as t:
                resultado = fn(t.lado, *args)
        except ModeloOcupado:
            self._avisar_ocupado()
            return None
        self._notificar()
        return resultado

    def pastas(self) -> list[Pasta]:
        return pastas_projeto.carregar_pastas(self._lateral)

    def criar(self, nome: str) -> str:
        return self._executar(pastas_projeto.criar_pasta, nome)

    def renomear(self, id: str, nome: str) -> None:
        self._executar(pastas_projeto.renomear_pasta, id, nome)

    def apagar(self, id: str) -> None:
        self._executar(pastas_projeto.apagar_pasta, id)

    def adicionar_itens(self, id: str, guids) -> None:
        self._executar(pastas_projeto.adicionar_itens, id, guids)

    def remover_itens(self, id: str, guids) -> None:
        self._executar(pastas_projeto.remover_itens, id, guids)

    def reordenar(self, ids) -> None:
        self._executar(pastas_projeto.reordenar_pastas, ids)

    @property
    def pode_desfazer(self) -> bool:
        return self._historico.pode_desfazer

    @property
    def pode_refazer(self) -> bool:
        return self._historico.pode_refazer

    def desfazer(self) -> Resumo | None:
        espera = 0.2 if self._vinculado else None
        try:
            with self._sessao.escrever(espera=espera) as esc:
                resumo = self._historico.desfazer(esc)
        except ModeloOcupado:
            self._avisar_ocupado()
            return
        if resumo is not None:
            self._notificar()
        return resumo

    def refazer(self) -> Resumo | None:
        espera = 0.2 if self._vinculado else None
        try:
            with self._sessao.escrever(espera=espera) as esc:
                resumo = self._historico.refazer(esc)
        except ModeloOcupado:
            self._avisar_ocupado()
            return
        if resumo is not None:
            self._notificar()
        return resumo

    def reiniciar(self) -> None:
        if not self._vinculado:
            self._historico.encerrar()
        self._vinculado = False
        self._avisar = None
        self._iniciar_estado()
        self._notificar()
