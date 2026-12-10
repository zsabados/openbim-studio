# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dados e motivos amigáveis da lista de peças sem desenho 3D ou simplificadas como caixa."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QCoreApplication

from openbim_app import registro
from openbim_app.viewport.viewport_qrhi.carregador import MOTIVO_SEM_GEOMETRIA

_TR_CONTEXTO = "PecasSemDesenho"
CLASSES_FORA = frozenset({"IfcGrid", "IfcAnnotation", "IfcVirtualElement"})

_PREFIXO_CAIXA = "não foi possível calcular a caixa da peça ("
_MOTIVO_NADA_DEVOLVIDO = "o conversor não devolveu geometria para esta peça"  # processo_malhas.py
_PREFIXOS_ERRO = ("o conversor falhou nesta peça:", "initialize() falhou")

_MSG_CAIXA = "Desenho complexo ou lento demais: mostrada como caixa laranja."
_MSG_SEM_GEOMETRIA = "O programa não encontrou forma 3D nesta peça."
_MSG_ERRO_CAIXA = "Não foi possível calcular a posição da peça."
_MSG_ERRO = "Erro ao gerar o desenho desta peça."
_SEM_NOME = "(sem nome)"


def _tr(texto: str) -> str:
    return QCoreApplication.translate(_TR_CONTEXTO, texto)


@dataclass(frozen=True)
class PecaSemDesenho:
    guid: str
    classe: str
    nome: str
    motivo: str
    como_caixa: bool


def motivo_amigavel(motivo_tecnico: str, como_caixa: bool) -> str:
    """Converte o motivo técnico do carregador em mensagem amigável para o usuário."""
    if como_caixa:
        return _tr(_MSG_CAIXA)
    texto = motivo_tecnico or ""
    if texto in (MOTIVO_SEM_GEOMETRIA, _MOTIVO_NADA_DEVOLVIDO):
        return _tr(_MSG_SEM_GEOMETRIA)
    if texto.startswith(_PREFIXO_CAIXA):
        return _tr(_MSG_ERRO_CAIXA)
    if texto.startswith(_PREFIXOS_ERRO):
        return _tr(_MSG_ERRO)
    registro.log.info("Peça sem desenho (motivo técnico): %s", texto)
    return _tr(_MSG_ERRO)


def _resolver_nome_e_classe(
    guid: str,
    classe_item: str,
    nome_item: str,
    produtos: dict[str, tuple[str, str]],
) -> tuple[str, str]:
    info = produtos.get(guid)
    classe = classe_item or (info[0] if info else "")
    nome_bruto = info[1] if info is not None else nome_item
    nome = nome_bruto if (nome_bruto and nome_bruto.strip()) else _tr(_SEM_NOME)
    return classe, nome


def listar_pecas_sem_desenho(resumo, produtos) -> list[PecaSemDesenho]:
    """Monta a lista ordenada e sem repetição de peças sem malha ou simplificadas como caixa."""
    if resumo is None:
        return []
    mapa_produtos = produtos or {}
    por_guid: dict[str, PecaSemDesenho] = {}

    for _id_step, guid, classe_item, nome_item, motivo_tecnico, _seg in getattr(resumo, "simplificadas", ()) or ():
        classe, nome = _resolver_nome_e_classe(guid, classe_item, nome_item, mapa_produtos)
        if classe in CLASSES_FORA or guid in por_guid:
            continue
        por_guid[guid] = PecaSemDesenho(
            guid=guid,
            classe=classe,
            nome=nome,
            motivo=motivo_amigavel(motivo_tecnico, True),
            como_caixa=True,
        )

    for _id_step, guid, classe_item, motivo_tecnico in getattr(resumo, "sem_malha", ()) or ():
        if guid in por_guid:
            continue
        classe, nome = _resolver_nome_e_classe(guid, classe_item, "", mapa_produtos)
        if classe in CLASSES_FORA:
            continue
        por_guid[guid] = PecaSemDesenho(
            guid=guid,
            classe=classe,
            nome=nome,
            motivo=motivo_amigavel(motivo_tecnico, False),
            como_caixa=False,
        )

    return sorted(por_guid.values(), key=lambda p: (p.como_caixa, p.nome.casefold(), p.nome, p.guid))
