# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7b parte 3 (sonnet, rodada 2 da revisao REV-C7b-sonnet): ModeloOcupado, fechar() e release apos arrasto.
Helpers vem de c7b/c7b2. Exigido: `criar` com ModeloOcupado avisa (duracao > 0), nao deixa pedida presa (sem duplicata depois),
segue ativo e Esc funciona; `painel.fechar()` desliga a parede; release de arrasto de navegacao nao deixa navegacao._botao preso."""
import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from test_f2_s04_c7b_oraculo import SEM, digitar, fant, ligar, pn, ponto, qapp, tecla, _limpa  # noqa: F401
from test_f1_s07_n6a_oraculo import _evento, px
from openbim_app.sessao_modelo import ModeloOcupado


def clicar_direto(p, x, y):  # chama o filtro sem passar pelo Qt: excecao vira falha do teste (no Qt ela seria engolida e quebra o gc)
    for t, bs in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
        pos = QPointF(float(x), float(y))
        p.eventFilter(p._superficies[0], QMouseEvent(t, pos, pos, Qt.LeftButton, bs, SEM))


def test_modelo_ocupado_no_clique_avisa_nao_prende_e_nao_duplica(pn):
    rec = ligar(pn)
    rec.erro = ModeloOcupado("gravando")
    ponto(pn, 0.0, 0.0, clicar=True)
    n = len(pn.avisos)
    ponto(pn, 1.0, 0.0)
    clicar_direto(pn, *px(1.0, 0.0))  # criar levanta ModeloOcupado
    avisou = [ms for _, ms in pn.avisos[n:] if ms > 0]  # valores simples: o traceback nao segura o painel
    assert avisou, "sem aviso ao usuario"
    assert pn.parede_ativa() and rec.chamadas == [] and pn.criadas == []
    rec.erro = None  # trava livre
    ponto(pn, 2.0, 0.0, clicar=True)
    assert len(rec.chamadas) == 1 and np.allclose(rec.pontos[0][1], (2.0, 0.0))  # so a nova; a velha (0,0)-(1,0) nao volta
    assert pn.criadas == ["G1"]


def test_modelo_ocupado_no_enter_avisa_nao_duplica_e_esc_funciona(pn):
    rec = ligar(pn)
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 2.0, 0.0)
    digitar(pn, "2")
    rec.erro = ModeloOcupado("autosave")
    n = len(pn.avisos)
    assert tecla(pn, Qt.Key_Return)
    avisou = [ms for _, ms in pn.avisos[n:] if ms > 0]
    assert avisou and pn.parede_ativa() and rec.chamadas == []
    rec.erro = None
    ponto(pn, 5.0, 5.0, clicar=True)
    assert len(rec.chamadas) == 1 and np.allclose(rec.pontos[0][1], (5.0, 5.0))
    for _ in range(4):  # Esc ainda responde e acaba em Selecionar
        if not pn.parede_ativa():
            break
        assert tecla(pn, Qt.Key_Escape)
    assert not pn.parede_ativa()


def test_fechar_painel_desliga_parede_e_mouse_sem_cena_nao_quebra(pn):
    ligar(pn)
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 1.0, 0.0)
    pn._cena = None  # como o _fechar da fixture: a cena some antes de fechar()
    pn.fechar()
    assert not pn.parede_ativa()
    _evento(pn, QEvent.MouseMove, 150, 150, Qt.NoButton, Qt.NoButton)  # nao pode tocar a cena (None)
    assert not pn.parede_ativa()


def test_release_apos_arrasto_de_navegacao_nao_prende_botao(pn):
    ligar(pn)
    _evento(pn, QEvent.MouseButtonPress, 300, 300, Qt.LeftButton, Qt.LeftButton)
    _evento(pn, QEvent.MouseMove, 340, 300, Qt.NoButton, Qt.LeftButton)  # > LIMITE_ARRASTO: repassa o press a navegacao
    assert pn.navegacao._botao == Qt.LeftButton  # navegacao recebeu o press (guarda do cenario)
    _evento(pn, QEvent.MouseButtonRelease, 340, 300, Qt.LeftButton, Qt.NoButton)
    assert pn.navegacao._botao is None and pn.parede_ativa() and pn.criadas == []
