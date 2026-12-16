# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7b parte 2 (sonnet): snaps, Shift, Enter, duplo clique, erros, deslocamento, Medir, transacao real.
O contrato (painel.iniciar_parede etc.) esta no docstring de `test_f2_s04_c7b_oraculo.py`; helpers vem de la."""
import numpy as np
import pytest
from PySide6.QtCore import QEvent, Qt

from test_f2_s04_c7b_oraculo import (MOLDE, SH, Rec, digitar, fant, ligar, pn, ponto, qapp, tecla, tem, _limpa)  # noqa: F401
from test_f1_s07_n6a_oraculo import GA, PERTO_V11, SEM, _clicar, _esperar, _evento, _mover, px
from test_f2_s03_c2_oraculo import casa, mover, novo  # noqa: F401  (novo: fixture)
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c7b_oraculo import _Lote
from openbim_app import niveis as N, paredes
from openbim_app.paredes import ParedeInvalida


def test_snap_de_vertice_projetado_no_plano(pn):  # §4.2: captura da medicao, projetada na vertical no plano (cota 5)
    pn._cena.pecas = {GA: ((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))}
    rec = ligar(pn, cota=5.0)
    ponto(pn, 3.0, 0.5, clicar=True)  # fora da caixa: raio x plano, sem captura
    _mover(pn, *PERTO_V11)
    _esperar()
    assert tem(fant(pn), (3, 0.5, 5.1), (2, 2, 5.1))  # a 3 px do canto (2,2), nao em (1.97, 1.97)
    _clicar(pn, *PERTO_V11)
    _esperar()
    (p1, p2), = rec.pontos
    assert np.allclose(p1, (3.0, 0.5)) and np.allclose(p2, (2.0, 2.0), atol=1e-6)


def test_shift_prende_ao_eixo_do_mundo(pn):
    rec = ligar(pn)
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 3.0, 0.8, mods=SH)
    assert tem(fant(pn), (0, 0, 0.1), (3, 0, 0.1))
    _clicar(pn, *px(3.0, 0.8), mods=SH)
    _esperar()
    assert np.allclose(rec.pontos[0][1], (3.0, 0.0))
    ponto(pn, 3.5, 2.0)  # sem Shift volta livre
    assert tem(fant(pn), (3, 0, 0.1), (3.5, 2, 0.1))


def test_enter_cria_com_o_comprimento_digitado_na_direcao_do_cursor(pn):
    rec = ligar(pn)
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 2.0, 1.0)
    digitar(pn, "2,5")
    assert tecla(pn, Qt.Key_Return)
    (_, p2), = rec.pontos
    assert np.allclose(p2, np.array((2.0, 1.0)) / np.hypot(2, 1) * 2.5, atol=1e-9)
    assert pn.parede_cartao()[0] != "2,5"  # texto limpo; encadeou
    pn.parar_parede()
    rec = ligar(pn, simbolo="cm")
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 3.0, 0.0)
    digitar(pn, "150")
    tecla(pn, Qt.Key_Enter)
    assert np.allclose(rec.pontos[0][1], (1.5, 0.0))


def test_duplo_clique_e_encerrar_cadeia_nao_criam_a_mais(pn):
    rec = ligar(pn)
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 2.0, 0.0, clicar=True)
    ponto(pn, 2.0, 3.0)
    for t, b, bs in ((QEvent.MouseButtonPress, Qt.LeftButton, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton),
                     (QEvent.MouseButtonDblClick, Qt.LeftButton, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)):
        _evento(pn, t, *px(2.0, 3.0), b, bs)
    _esperar()
    assert len(rec.chamadas) == 2 and len(fant(pn)) == 0 and pn.parede_ativa()
    ponto(pn, 5.0, 5.0, clicar=True)  # novo inicio, nada criado
    ponto(pn, 6.0, 5.0)
    assert len(rec.chamadas) == 2 and len(fant(pn)) == 15
    digitar(pn, "7")
    pn.encerrar_cadeia_parede()
    assert len(fant(pn)) == 0 and pn.parede_cartao() == ("", False) and pn.parede_ativa() and len(rec.chamadas) == 2


def test_criar_recusa_avisa_sem_derrubar(pn):
    rec = ligar(pn)
    rec.erro = ParedeInvalida("espessura fora da faixa")
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 2.0, 0.0, clicar=True)
    assert any("espessura fora da faixa" in a[0] for a in pn.avisos) and pn.parede_ativa() and pn.criadas == []


def test_sem_ponto_atras_da_camera_ou_raio_paralelo(pn):
    rec = ligar(pn, cota=20.0)  # o raio sai de z=10 para baixo: o plano fica atras
    ponto(pn, 1.0, 1.0, clicar=True)
    assert "Sem ponto aqui" in pn.avisos[-1][0] and not tecla(pn, Qt.Key_5, "5")  # nao houve inicio
    pn.parar_parede()
    pn._cena.raio = lambda x, y: ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))
    ligar(pn)
    ponto(pn, 1.0, 1.0, clicar=True)
    assert "Sem ponto aqui" in pn.avisos[-1][0] and rec.chamadas == []


def test_modelo_vazio_sem_inicio_nao_levanta(pn):
    rec = ligar(pn)
    ponto(pn, 1.0, 1.0)
    for k in (Qt.Key_Return, Qt.Key_Backspace):
        tecla(pn, k)
    ponto(pn, 1.0, 1.0, clicar=True)
    tecla(pn, Qt.Key_Return)  # sem texto: nada
    assert rec.chamadas == [] and pn.parede_ativa()


def test_deslocamento_da_cena_vira_mundo(pn):
    pn.adicionar_lote(_Lote((1000.0, 2000.0, 5.0)))
    rec = ligar(pn, cota=7.0)  # plano na cena: z = 2
    ponto(pn, 1.0, 1.0, clicar=True)
    ponto(pn, 3.0, 1.0)
    assert tem(fant(pn), (1, 1, 2.1), (3, 1, 2.1))  # fantasma no espaco da cena
    _clicar(pn, *px(3.0, 1.0))
    _esperar()
    assert np.allclose(rec.pontos[0][0], (1001.0, 2001.0)) and np.allclose(rec.pontos[0][1], (1003.0, 2001.0))


def test_medir_e_parede_se_excluem(pn):
    ligar(pn)
    pn.definir_ferramenta("medir")
    assert not pn.parede_ativa()
    rec = ligar(pn)  # ligar a parede desliga Medir
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 2.0, 0.0, clicar=True)
    assert len(rec.chamadas) == 1 and not any(pn.medidas)
    pn.definir_ferramenta("selecionar")
    assert not pn.parede_ativa()


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000), ("IFC2X3", "METRE", 1)])
def test_uma_transacao_por_trecho_e_desfazer(pn, novo, esq, un, k):
    f = casa(esq, un)
    m, antes = novo(f, k), len(f.by_type("IfcWall"))
    molde = MOLDE._replace(nivel=N.ler_niveis(f)[0].guid, base=0.0, espessura=0.15, tipo=None)
    assert pn.iniciar_parede(m.s, m.h, molde, cota=0.0, fabrica=("Parede 15 cm", "Alvenaria"))
    for xy in ((0, 0), (4, 0), (4, 3)):
        ponto(pn, *xy, clicar=True)
    assert len(pn.criadas) == 2 and len(f.by_type("IfcWall")) == antes + 2 and m.h.rotulo_desfazer == "Criar parede"
    g = paredes.ler(f, pn.criadas[0])
    assert np.allclose(g.p1, (0, 0), atol=1e-6) and np.allclose(g.p2, (4, 0), atol=1e-6) and g.espessura == pytest.approx(0.15)
    valido(f)
    mover(m, True)  # 1 passo = 1 trecho
    assert len(f.by_type("IfcWall")) == antes + 1 and m.h.pode_desfazer
    mover(m, True)
    assert len(f.by_type("IfcWall")) == antes and not m.h.pode_desfazer
