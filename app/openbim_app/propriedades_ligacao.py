# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ligacao entre selecao do viewport, modelo IFC e painel Propriedades."""
from __future__ import annotations

from PySide6.QtCore import QObject

from openbim_app.nomes_classes import nome_classe_pt
from openbim_app.propriedades_modelo import (
    Ficha, Grupo, Linha, combinar_fichas, ficha_propriedades,
)
from openbim_app.propriedades_painel import PainelPropriedades
from openbim_app.sessao_modelo import ModeloOcupado

LIMITE_COMBINAR = 200


class ControladorPropriedades(QObject):
    """Coordena a exibicao da ficha de propriedades conforme o modelo e a selecao."""

    def __init__(self, painel: PainelPropriedades, parent: QObject | None = None):
        super().__init__(parent)
        self._painel = painel
        self._modelo = None
        self._sessao = None
        self._txt_vazio = painel.lbl_vazio.text()
        self._unidade = None
        self._guids: tuple = ()
        self.fonte_edicao = None  # () -> (sessao, historico) | None; a janela liga

    def refrescar(self) -> None:
        """Refaz a ficha da selecao atual (renomeou) ou limpa se a peca sumiu (apagou)."""
        if self._guids:
            self.selecao_mudou(self._guids)

    def definir_unidades(self, escolhas) -> None:
        """Guarda as unidades (retorno de `unidades.escolhas`) usadas nas proximas fichas."""
        self._unidade = escolhas
        if self._guids:
            self.selecao_mudou(self._guids)

    def definir_modelo(self, modelo) -> None:
        """Atualiza o modelo IFC ativo e limpa o painel de propriedades."""
        self._modelo, self._sessao = modelo, None
        self._painel.painel_campos.descartar()
        self._painel.limpar()

    def definir_sessao(self, sessao) -> None:
        """Passa a ler o modelo da sessao (sob ler()); None desliga."""
        self._modelo, self._sessao = (sessao._arquivo if sessao else None), sessao
        self._painel.lbl_vazio.setText(self._txt_vazio)
        self._painel.painel_campos.descartar()
        self._painel.limpar()

    def selecao_mudou(self, guids) -> None:
        """Atualiza o painel de propriedades para os GlobalIds selecionados."""
        self._painel.painel_campos.gravar_pendente()  # antes de ler: grava na seleção anterior
        self._guids = tuple(guids)
        self._painel.lbl_vazio.setText(self._txt_vazio)
        self._guids = tuple(guids)
        if (self._modelo is None and self._sessao is None) or not guids:
            self._painel.limpar()
        elif self._sessao is None:
            self._exibir(self._modelo, guids)
        else:
            try:
                with self._sessao.ler(espera=0.5) as modelo:
                    self._exibir(modelo, guids)
            except ModeloOcupado:
                self._painel.limpar()
                self._painel.lbl_vazio.setText(self._painel.tr("Modelo ocupado, tente de novo."))
        self._painel_parede(guids)

    def _painel_parede(self, guids) -> None:
        varios = self.fonte_edicao() if self.fonte_edicao and guids else None  # o rodapé aceita várias peças
        if varios is None:
            self._painel.painel_rodape.limpar()
        else:
            self._painel.painel_rodape.mostrar(guids, *varios, self._unidade["comprimento"] if self._unidade else None)
        fonte = self.fonte_edicao() if self.fonte_edicao and len(guids) == 1 else None
        if fonte is None:
            self._painel.painel_parede.limpar()
            self._painel.painel_piso.limpar()
            self._painel.painel_forro.limpar()
            self._painel.painel_estrutura.limpar()
            self._painel.painel_esquadria.limpar()
        else:
            un = self._unidade["comprimento"] if self._unidade else None
            self._painel.painel_parede.mostrar(guids[0], *fonte, un)
            self._painel.painel_piso.mostrar(guids[0], *fonte, un)
            self._painel.painel_forro.mostrar(guids[0], *fonte, un)
            self._painel.painel_estrutura.mostrar(guids[0], *fonte, un)
            self._painel.painel_esquadria.mostrar(guids[0], *fonte, un)
        if varios is None or len(guids) > LIMITE_COMBINAR:
            self._painel.painel_campos.limpar()
        else:
            self._painel.painel_campos.mostrar(guids, *varios, self._unidade["comprimento"] if self._unidade else None)

    def _exibir(self, modelo, guids) -> None:
        if len(guids) > LIMITE_COMBINAR:
            self._exibir_resumo_classes(modelo, guids)
            return

        fichas = [f for f in (ficha_propriedades(modelo, g, self._unidade) for g in guids) if f is not None]
        if not fichas:
            self._painel.limpar()
        elif len(fichas) == 1:
            self._painel.definir_ficha(fichas[0])
        else:
            self._painel.definir_ficha(combinar_fichas(fichas))

    def _exibir_resumo_classes(self, modelo, guids) -> None:
        """Monta ficha resumida com contagem por classe sem extrair Psets/Qtos."""
        contagem: dict[str, int] = {}
        ultimo_guid: str | None = None
        total = 0

        for guid in guids:
            try:
                elem = modelo.by_guid(guid)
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
            self._painel.definir_ficha(ficha_propriedades(modelo, ultimo_guid, self._unidade))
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
