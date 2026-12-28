# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ligacao entre selecao do viewport, modelo IFC e painel Propriedades."""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer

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
        self.fonte_vista = None  # () -> (sessao, historico, editavel) | None; a janela liga
        self.na_3d = lambda: False  # a aba da frente é a 3D; a janela liga
        self._aba = self._clicada = None  # gid da vista da aba da frente; da clicada no navegador

    def refrescar(self) -> None:
        """Refaz a ficha da selecao atual (renomeou) ou limpa se a peca sumiu (apagou)."""
        if self._guids:
            self.selecao_mudou(self._guids)  # grava o pendente antes de ler
        else:
            self.refrescar_vista()

    def refrescar_vista(self) -> None:
        if not self._guids and (self._clicada or self._aba or self.na_3d()):
            self._mostrar_vista()

    def aba_mudou(self, gid) -> None:
        """Vista da aba da frente (no 3D, a salva que está aberta, ou None); sem peça selecionada, o painel é dela."""
        self._aba, self._clicada = gid, None
        if not self._guids:
            self._mostrar_vista()

    def vista_clicada(self, gid) -> None:
        """Vista clicada no navegador: o painel é dela, mesmo com peça selecionada."""
        self._painel.painel_campos.gravar_pendente()
        self._painel.painel_nivel.gravar_pendente()
        self._guids, self._clicada = (), gid if gid != self._aba else None
        self._mostrar_vista()

    def _mostrar_vista(self) -> None:
        fonte, p = self.fonte_vista() if self.fonte_vista else None, self._painel
        if self._clicada is None and self._aba is None or fonte is None or self._sessao is None:
            return self._sem_vista(fonte)
        alvo, unidade = self._clicada or self._aba, self._unidade["comprimento"] if self._unidade else None
        try:
            lido = p.painel_vista.mostrar(alvo, *fonte, unidade, self.na_3d())
        except ModeloOcupado:
            QTimer.singleShot(150, self, self.refrescar_vista)
            if p.painel_vista.gid == alvo:  # releitura: o que se está digitando fica
                return
            p.painel_vista.descartar()  # nunca fica com a vista anterior
            p.limpar()
            p.lbl_vazio.setText(p.tr("Modelo ocupado, tente de novo."))
            return
        if lido is None:  # apagada ou desfeita: volta para a da aba
            p.painel_vista.descartar()
            clicada, self._clicada = self._clicada, None
            if clicada and self._aba != clicada:
                return self._mostrar_vista()
            return self._sem_vista(fonte)
        nome, tipo = lido
        tipos = {"PLANTA": p.tr("Planta"), "FORRO": p.tr("Forro"), "CORTE": p.tr("Corte"), "3D": p.tr("Vista 3D")}
        p.limpar(manter_vista=True)
        p.definir_vista(nome, f"{tipos.get(tipo, p.tr('Vista'))} · " + (p.tr("vista clicada") if self._clicada else p.tr("vista ativa")))

    def _sem_vista(self, fonte) -> None:
        p = self._painel
        p.limpar()
        p.lbl_vazio.setText(self._txt_vazio)
        if fonte is not None and self._sessao is not None and self.na_3d():
            p.oferecer_vista_3d(fonte[2])

    def definir_unidades(self, escolhas) -> None:
        """Guarda as unidades (retorno de `unidades.escolhas`) usadas nas proximas fichas."""
        self._unidade = escolhas
        self.refrescar()

    def definir_modelo(self, modelo) -> None:
        """Atualiza o modelo IFC ativo e limpa o painel de propriedades."""
        self._modelo, self._sessao = modelo, None
        self._guids, self._clicada = (), None
        self._painel.painel_vista.descartar()
        self._painel.painel_campos.descartar()
        self._painel.painel_nivel.descartar()
        self._painel.limpar()

    def definir_sessao(self, sessao) -> None:
        """Passa a ler o modelo da sessao (sob ler()); None desliga."""
        nivel = self._painel.painel_nivel.gid
        if sessao is not None and sessao is self._sessao and nivel and self._guids == (nivel,):
            return self.selecao_mudou(self._guids)  # árvore remontada porque o nível mudou: o painel fica
        self._modelo, self._sessao = (sessao._arquivo if sessao else None), sessao
        self._painel.lbl_vazio.setText(self._txt_vazio)
        self._guids, self._clicada = (), None
        self._painel.painel_vista.descartar()
        self._painel.painel_campos.descartar()
        self._painel.painel_nivel.descartar()
        self._painel.limpar()
        self.refrescar_vista()

    def selecao_mudou(self, guids) -> None:
        """Atualiza o painel de propriedades para os GlobalIds selecionados; sem nenhum, a vista ativa."""
        self._painel.painel_vista.gravar_pendente()
        self._painel.painel_campos.gravar_pendente()  # antes de ler: grava na seleção anterior
        if tuple(guids) != self._guids:  # releitura do mesmo nível não grava o meio digitado (nem pergunta)
            self._painel.painel_nivel.gravar_pendente()
        self._clicada = None
        self._mostrar_selecao(guids)
        if not guids:
            self._mostrar_vista()

    def _mostrar_selecao(self, guids) -> None:
        self._guids = tuple(guids)
        self._painel.lbl_vazio.setText(self._txt_vazio)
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
        vista = self.fonte_vista() if self.fonte_vista and len(guids) == 1 and self._sessao else None
        if vista is None:
            self._painel.painel_nivel.limpar()
        else:  # só aparece se a peça for um nível; somente leitura mostra sem editar
            self._painel.painel_nivel.mostrar(guids[0], *vista, self._unidade["comprimento"] if self._unidade else None)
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
