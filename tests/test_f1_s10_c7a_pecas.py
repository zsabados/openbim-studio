# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes F1-S10-C7a: dados e motivos amigáveis da lista de peças sem desenho."""
from __future__ import annotations

import logging

import pytest

from openbim_app.pecas_sem_desenho import (
    CLASSES_FORA,
    PecaSemDesenho,
    listar_pecas_sem_desenho,
    motivo_amigavel,
)
from openbim_app.viewport.viewport_qrhi.carregador import (
    MOTIVO_CORTE,
    MOTIVO_SEM_GEOMETRIA,
    ResumoCarga,
)


def test_resumo_vazio_retorna_lista_vazia():
    resumo = ResumoCarga(estado="concluido", erro=None)
    assert listar_pecas_sem_desenho(resumo, {}) == []
    assert listar_pecas_sem_desenho(None, {}) == []


def test_soma_sem_repeticao_e_guid_nos_dois_vale_caixa():
    resumo = ResumoCarga(
        estado="concluido",
        erro=None,
        sem_malha=[
            (1, "G-DUP", "IfcWall", MOTIVO_SEM_GEOMETRIA),
            (2, "G-SEM", "IfcBeam", MOTIVO_SEM_GEOMETRIA),
            (3, "G-SEM", "IfcBeam", MOTIVO_SEM_GEOMETRIA),
        ],
        simplificadas=[
            (1, "G-DUP", "IfcWall", "Parede Duplicada", "passou do limite de 5 s", 6.2),
            (4, "G-CX", "IfcColumn", "Pilar A", MOTIVO_CORTE, 0.0),
        ],
    )
    produtos = {
        "G-DUP": ("IfcWall", "Parede Duplicada"),
        "G-SEM": ("IfcBeam", "Viga V1"),
        "G-CX": ("IfcColumn", "Pilar A"),
    }

    itens = listar_pecas_sem_desenho(resumo, produtos)
    assert [p.guid for p in itens] == ["G-SEM", "G-DUP", "G-CX"]

    por_guid = {p.guid: p for p in itens}
    assert isinstance(por_guid["G-DUP"], PecaSemDesenho)
    assert por_guid["G-DUP"].como_caixa is True
    assert por_guid["G-SEM"].como_caixa is False
    assert por_guid["G-CX"].como_caixa is True


def test_classes_fora_excluidas():
    assert CLASSES_FORA == frozenset({"IfcGrid", "IfcAnnotation", "IfcVirtualElement"})
    resumo = ResumoCarga(
        estado="concluido",
        erro=None,
        sem_malha=[
            (1, "G-GRID", "IfcGrid", MOTIVO_SEM_GEOMETRIA),
            (2, "G-ANN", "IfcAnnotation", MOTIVO_SEM_GEOMETRIA),
            (3, "G-VIRT", "IfcVirtualElement", MOTIVO_SEM_GEOMETRIA),
            (4, "G-OK", "IfcSlab", MOTIVO_SEM_GEOMETRIA),
        ],
        simplificadas=[
            (5, "G-GRID2", "IfcGrid", "Eixo", MOTIVO_CORTE, 1.0),
        ],
    )
    produtos = {
        "G-GRID": ("IfcGrid", "Eixo 1"),
        "G-ANN": ("IfcAnnotation", "Cota"),
        "G-VIRT": ("IfcVirtualElement", "Virtual"),
        "G-OK": ("IfcSlab", "Laje L1"),
        "G-GRID2": ("IfcGrid", "Eixo 2"),
    }

    itens = listar_pecas_sem_desenho(resumo, produtos)
    assert [p.guid for p in itens] == ["G-OK"]


@pytest.mark.parametrize(
    ("motivo_tecnico", "como_caixa", "esperado"),
    [
        (MOTIVO_CORTE, True, "Desenho complexo ou lento demais: mostrada como caixa laranja."),
        ("passou do limite de 5 s", True, "Desenho complexo ou lento demais: mostrada como caixa laranja."),
        ("mesma peça-base da peça lenta", True, "Desenho complexo ou lento demais: mostrada como caixa laranja."),
        (MOTIVO_SEM_GEOMETRIA, False, "O programa não encontrou forma 3D nesta peça."),
        (
            "não foi possível calcular a caixa da peça (tempo esgotado)",
            False,
            "Não foi possível calcular a posição da peça.",
        ),
        (
            "o conversor falhou nesta peça: RuntimeError: falha interna",
            False,
            "Erro ao gerar o desenho desta peça.",
        ),
        (
            "initialize() falhou: erro no contexto",
            False,
            "Erro ao gerar o desenho desta peça.",
        ),
    ],
)
def test_motivo_amigavel_tabela(motivo_tecnico, como_caixa, esperado):
    assert motivo_amigavel(motivo_tecnico, como_caixa) == esperado


def test_fallback_nao_mostra_nome_de_excecao_e_registra_log(caplog):
    motivo_tec = "ValueError: geometria degenerada XYZ"
    with caplog.at_level(logging.INFO, logger="openbim"):
        texto = motivo_amigavel(motivo_tec, False)

    assert texto == "Erro ao gerar o desenho desta peça."
    assert "ValueError" not in texto
    assert "geometria degenerada XYZ" not in texto
    assert any(motivo_tec in rec.message for rec in caplog.records)


def test_nome_vindo_de_produtos_nome_vazio_e_ordenacao():
    resumo = ResumoCarga(
        estado="concluido",
        erro=None,
        sem_malha=[
            (1, "G-B", "IfcWall", MOTIVO_SEM_GEOMETRIA),
            (2, "G-A", "IfcWall", MOTIVO_SEM_GEOMETRIA),
            (3, "G-VAZIO", "IfcDoor", MOTIVO_SEM_GEOMETRIA),
        ],
        simplificadas=[
            (4, "G-CX1", "IfcSlab", "Nome Antigo", MOTIVO_CORTE, 2.0),
        ],
    )
    produtos = {
        "G-B": ("IfcWall", "Alpha"),
        "G-A": ("IfcWall", "Alpha"),
        "G-VAZIO": ("IfcDoor", "   "),
        "G-CX1": ("IfcSlab", "Nome do Carregador"),
    }

    itens = listar_pecas_sem_desenho(resumo, produtos)
    assert [(p.guid, p.nome, p.como_caixa) for p in itens] == [
        ("G-VAZIO", "(sem nome)", False),
        ("G-A", "Alpha", False),
        ("G-B", "Alpha", False),
        ("G-CX1", "Nome do Carregador", True),
    ]
