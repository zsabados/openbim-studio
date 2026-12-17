# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C10b, parte c (autor do oraculo): os dois buracos da REV-C10b (MEDIO 3 e 4).
Contrato em test_f2_v2d_c10b_oraculo.py. Aqui, alem dele:
  O aperto do botao esquerdo sobre peca ja selecionada so vira arrasto de mover quando o cursor anda mais de
  LIMITE_ARRASTO_PX (3 px) E o Ctrl nao esta apertado. Abaixo disso continua o clique do C6: sem Ctrl colapsa a
  multi-selecao na peca clicada, com Ctrl tira a peca da selecao. Ctrl+aperto nunca arma arrasto: arrasto longo com
  Ctrl nao desenha fantasma, nao move, nao muda a selecao e o soltar nao grava passo.
Vermelho com `longe = True` (sem o limite de 3 px) no caso 08 e com o aperto sem `and not ctrl` no caso 09."""
import numpy as np
from PySide6.QtCore import Qt

from test_f2_v2d_c10b_oraculo import (apertar, arrastar, cena, clicar_mundo, eixo, enquadrar, erros, esperar,  # noqa: F401
                                      fantasmas, local, passos, soltar)

CTRL = Qt.KeyboardModifier.ControlModifier
MEIO_A = local((2.0, 0.0))  # meio da parede A (0,0)-(4,0): o cursor cai na peca, o snap fica nas pontas
MEIO_B = local((8.0, 0.0))  # meio da parede B (6,0)-(10,0)


def test_08_tremor_de_2px_no_clique_de_peca_selecionada_nao_move_nada(cena, erros):
    t, lig = cena, cena.lig
    enquadrar(lig, -5.0, 20.0)
    clicar_mundo(lig, *MEIO_A)  # clique simples em A
    clicar_mundo(lig, *MEIO_B, CTRL)  # Ctrl+clique soma B: multi-selecao
    assert lig.widget.selecionados() == (t.A, t.B) == t.v.guids_selecionados()
    (a1, a2), (b1, _), n0 = eixo(t, t.A), eixo(t, t.B), passos(t)
    caixa0 = lig.camada.peca(t.A).caixa
    px = lig.widget.metros_por_px()
    tremor = (MEIO_A[0] + 2 * px, MEIO_A[1])  # 2 px de tremor: abaixo do limite de 3 px
    apertar(lig, *MEIO_A)
    arrastar(lig, *tremor)
    assert fantasmas(lig) == [], "tremor abaixo de 3 px nao vira arrasto: nenhum fantasma de mover"
    assert lig.widget.caixa_ativa() is None, "aperto em peca nao vira caixa de selecao"
    soltar(lig, *tremor)
    esperar(t, lig)
    assert passos(t) == n0, "tremor de 2 px no clique nao grava passo no historico"
    assert np.allclose(eixo(t, t.A)[0], a1, atol=1e-9) and np.allclose(eixo(t, t.A)[1], a2, atol=1e-9), "A nao andou"
    assert np.allclose(eixo(t, t.B)[0], b1, atol=1e-9), "B nao andou"
    assert np.allclose(lig.camada.peca(t.A).caixa[:2], caixa0[:2], atol=1e-9), "a planta mostra A no lugar"
    assert lig.widget.selecionados() == (t.A,) == t.v.guids_selecionados(), "o clique normal vale: fica so a peca clicada"
    assert erros == []


def test_09_ctrl_aperto_nao_arma_arrasto_e_ctrl_clique_tira_da_selecao(cena, erros):
    t, lig = cena, cena.lig
    enquadrar(lig, -5.0, 20.0)
    clicar_mundo(lig, *MEIO_A)
    assert lig.widget.selecionados() == (t.A,)
    a1, a2 = eixo(t, t.A)
    n0, rot0 = passos(t), t.w.projeto.historico.rotulo_desfazer
    px = lig.widget.metros_por_px()
    longe = (MEIO_B[0] + 6 * px, MEIO_B[1] - px)  # 2 m de arrasto, muito acima do limite de 3 px
    apertar(lig, *MEIO_A, CTRL)
    arrastar(lig, *longe, CTRL)
    assert fantasmas(lig) == [], "Ctrl+aperto em peca ja selecionada nao arma arrasto: nenhum fantasma"
    soltar(lig, *longe, CTRL)
    esperar(t, lig)
    assert passos(t) == n0 and t.w.projeto.historico.rotulo_desfazer == rot0, "soltar depois do Ctrl+aperto nao grava passo"
    assert np.allclose(eixo(t, t.A)[0], a1, atol=1e-9) and np.allclose(eixo(t, t.A)[1], a2, atol=1e-9), "A nao andou"
    assert lig.widget.selecionados() == (t.A,), "arrasto com Ctrl nao muda a selecao"
    tremor = (MEIO_A[0] + 2 * px, MEIO_A[1])
    apertar(lig, *MEIO_A, CTRL)
    arrastar(lig, *tremor, CTRL)
    soltar(lig, *tremor, CTRL)
    esperar(t, lig)
    assert lig.widget.selecionados() == () == t.v.guids_selecionados(), "Ctrl+clique do C6 continua valendo: tira a peca da selecao"
    assert passos(t) == n0 and np.allclose(eixo(t, t.A)[0], a1, atol=1e-9), "e tambem nao grava passo"
    assert lig.widget.caixa_ativa() is None and fantasmas(lig) == []
    assert erros == []
