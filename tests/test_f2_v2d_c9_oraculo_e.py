# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C9, parte e (emenda do beco sem saida da 2a revisao, REV-C9-particle-2 §1): planta com a ferramenta
armada, ida para a aba 3D e volta. Duas saidas honestas, uma delas obrigatoria: (a) a coluna nao fica marcada em Parede
sem nada armado (no 3D e na volta), e (b) um clique em Parede na planta da frente arma de novo e o clique desenha -
nada de passar por Selecionar. Segundo caso (caminho antigo): Selecionar e depois Parede volta a armar.
Contrato em test_f2_v2d_c9_oraculo.py. Hoje (62d354f): no 3D a coluna fica em "parede" com lig.ferramenta None e
viewport_3d.parede_ativa() False; na volta nada e armado e escolher_ferramenta("parede") nao emite (a acao ja esta
marcada), entao só Selecionar e depois Parede sai do beco."""
import pytest
from PySide6.QtWidgets import QApplication

from test_f2_v2d_c9_oraculo import (abrir, clicar_mundo, enquadrar, erros, esperar, iniciar, janela9,  # noqa: F401
                                    paredes_do_modelo, _pastas_isoladas)  # noqa: F401


def novas(t):
    return paredes_do_modelo(t) - t.antes


def trocar_aba(t, indice):
    t.w.abas.barra.setCurrentIndex(indice)  # caminho do usuario: clique na aba
    QApplication.processEvents()
    assert t.w.abas.indice_ativo() == indice


def clicar_parede(t):
    """UM clique no botao Parede da coluna, como o usuario faz (mesmo caminho do atalho ME)."""
    t.w.coluna_ferramentas.escolher_ferramenta("parede")
    QApplication.processEvents()


def desenhar_uma_parede(t, lig):
    enquadrar(lig, 3.5, 3.0)
    clicar_mundo(lig, 1.0, 1.0)
    clicar_mundo(lig, 6.0, 1.0)
    esperar(t, lig)
    assert len(t.criadas) == 1 and novas(t) == set(t.criadas), "dois cliques na planta criam 1 parede"


def test_20_ir_ao_3d_e_voltar_nao_deixa_parede_marcada_sem_ferramenta_e_um_clique_arma(janela9, erros):
    t = janela9
    lig = abrir(t, "Planta Térreo")
    iniciar(t, lig)
    coluna = t.w.coluna_ferramentas
    assert coluna.ferramenta() == "parede" and lig.ferramenta is not None and lig.ferramenta.ativa()

    trocar_aba(t, t.w.abas.indice_3d())
    assert lig.ferramenta is None, "a ferramenta da planta nao atravessa para a aba 3D"
    assert coluna.ferramenta() != "parede" or t.v.parede_ativa(), \
        "aba 3D: coluna marcada em Parede e nada armado (nem planta nem 3D)"

    trocar_aba(t, t.w.abas.indice_da_vista(lig.gid))
    assert t.w.ligacao_ativa() is lig
    assert coluna.ferramenta() != "parede" or lig.ferramenta is not None, \
        "volta para a planta: coluna marcada em Parede e nada armado"

    clicar_parede(t)  # a unica coisa que o usuario faz para voltar a desenhar
    assert lig.ferramenta is not None and lig.ferramenta.ativa(), "um clique em Parede arma a ferramenta de novo"
    assert t.w.barra_parede_visivel() and coluna.ferramenta() == "parede"
    assert not t.v.parede_ativa(), "com a planta na frente quem desenha e a planta"
    desenhar_uma_parede(t, lig)
    assert erros == []


def test_21_selecionar_e_depois_parede_volta_a_armar_e_desenhar(janela9, erros):
    t = janela9
    lig = abrir(t, "Planta Térreo")
    f = iniciar(t, lig)
    coluna = t.w.coluna_ferramentas
    coluna.escolher_ferramenta("selecionar")
    QApplication.processEvents()
    assert coluna.ferramenta() == "selecionar"
    assert not f.ativa() and lig.ferramenta is None, "Selecionar desarma a ferramenta da planta"
    assert not t.w.barra_parede_visivel(), "Selecionar esconde a barra de parede"

    clicar_parede(t)
    assert lig.ferramenta is not None and lig.ferramenta is not f and lig.ferramenta.ativa(), \
        "Parede depois de Selecionar arma ferramenta nova"
    assert t.w.barra_parede_visivel() and coluna.ferramenta() == "parede"
    desenhar_uma_parede(t, lig)
    assert erros == []
