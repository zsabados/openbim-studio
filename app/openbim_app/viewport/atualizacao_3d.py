# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atualização do 3D depois de uma edição (F2-S04-C6a): quais peças refazer e o lote parcial delas, sem Qt.
Quem chama segura `sessao.ler`. A geometria mora em obim_geometria (ADR-004 regra 9, emenda 1)."""
from __future__ import annotations

import inspect
from collections import namedtuple

import numpy as np

import obim_geometria.processo_malhas as PM  # emenda 1 da regra 9 (ADR-004): so a funcao publica de obim_geometria
from openbim_app.transacao import Resumo
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, montar_lote

_PADRAO = inspect.signature(CarregadorMalhas).parameters  # os mesmos padrões da carga inteira, sem copiar
EXCLUIR, BIBLIOTECA = _PADRAO["excluir"].default, _PADRAO["biblioteca"].default
TETO_PECAS = 500
Afetados = namedtuple("Afetados", "refazer remover")  # dois frozenset de GlobalId


def _achar(arquivo, guid):
    try:
        return arquivo.by_guid(guid)
    except Exception:
        return None


def _com_malha(p):
    return p.Representation is not None and not any(p.is_a(c) for c in EXCLUIR)


def afetados(arquivo, resumo) -> Afetados:
    if resumo is None:
        return Afetados(frozenset(), frozenset())
    if not isinstance(resumo, Resumo):
        raise ValueError("resumo inválido")
    mudados = {e for e in (_achar(arquivo, g) for g in (*resumo.criados, *resumo.alterados)
                                       if g not in resumo.so_vista) if e is not None}
    refazer = {e.GlobalId for e in mudados if e.is_a("IfcProduct") and _com_malha(e)}
    fila = [e.ObjectPlacement for e in mudados if e.is_a("IfcProduct") and e.ObjectPlacement is not None]
    vistos = {pl.id() for pl in fila}
    while fila:
        cur = fila.pop()
        for inv in arquivo.get_inverse(cur):
            if inv.is_a("IfcProduct") and inv.ObjectPlacement == cur and _com_malha(inv):
                refazer.add(inv.GlobalId)
            elif inv.is_a("IfcLocalPlacement") and inv.PlacementRelTo == cur and inv.id() not in vistos:
                vistos.add(inv.id())
                fila.append(inv)
    remover = set(resumo.apagados) | set(resumo.alterados) | (refazer - set(resumo.criados))
    return Afetados(frozenset(refazer), frozenset(remover))


def passa_do_teto(af) -> bool:
    return len(af.refazer) > TETO_PECAS


def lote_parcial(arquivo, guids, deslocamento, indice=0):
    if isinstance(guids, (str, bytes)):
        raise ValueError("guids deve ser uma lista de GlobalId")
    try:
        guids = list(guids)
        desl = np.array(deslocamento, dtype=np.float64)
    except (TypeError, ValueError) as e:
        raise ValueError(f"entrada inválida: {e}") from e
    if desl.shape != (3,) or not np.isfinite(desl).all():
        raise ValueError("deslocamento deve ter 3 números finitos")
    if not all(isinstance(g, str) for g in guids):
        raise ValueError("guids deve ter só texto")
    achados = {e.id(): e for e in (_achar(arquivo, g) for g in guids) if e is not None and e.is_a("IfcProduct") and _com_malha(e)}
    pecas = PM.malhas_de_pecas(arquivo, [achados[i] for i in sorted(achados)], BIBLIOTECA) if achados else []
    if not pecas:
        return None
    desl.flags.writeable = False
    return montar_lote(indice, pecas, desl, len(pecas), len(pecas))
