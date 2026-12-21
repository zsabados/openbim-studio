# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C10b, parte b (sonnet): MM com distancia digitada, porta sozinha, Delete na planta, outro nivel.
Contrato em test_f2_v2d_c10b_oraculo.py. Aqui, alem dele:
  janela._iniciar_mover(guids) com a aba da planta na frente arma FerramentaPontos2D (desenho DesenhoMover, C7a/S04) em
  lig.ferramenta, sem armar a ferramenta de parede do 3D; clique = ponto base, "3" Tab "90" Enter = vetor (0, 3, 0),
  1 passo "Mover". Classe que nao move (porta, janela): a janela avisa
  "Mover esta peça vem depois." por viewport_3d.aviso_estado e nada muda. Delete na planta usa a selecao que o clique na
  planta pos a peca no 3D (apagar_selecao): some das duas camadas em 1 passo e Ctrl+Z volta. Peca de outro nivel (esmaecida,
  decisao 15) move e apaga igual as do nivel.
Hoje: vermelho (a planta nao arma ferramenta de mover e a mensagem de classe que nao move nao existe)."""
import numpy as np
from PySide6.QtWidgets import QApplication

from test_f2_v2d_c10b_oraculo import (K, cena, clicar_mundo, digitar, eixo, enquadrar, erros, esperar, local,  # noqa: F401
                                      mover_mouse, passos, pos_peca, tecla, _pastas_isoladas)

MSG_CLASSE = "Mover esta peça vem depois."


def preparar_mover(t, guids):
    """Caminho do MM: a peca selecionada entra na ferramenta de mover de lig.ferramenta (aba da planta na frente)."""
    from openbim_app.planta2d.ferramentas import FerramentaPontos2D
    from openbim_app.viewport.parede_controle import DesenhoMover
    lig = t.lig
    t.v.definir_selecao(tuple(guids))
    lig.widget.setFocus()
    QApplication.processEvents()
    assert t.w.ligacao_ativa() is lig and not t.w.abas.aba_3d_ativa()
    assert t.w._iniciar_mover(tuple(guids)) is True
    f = lig.ferramenta
    assert isinstance(f, FerramentaPontos2D) and isinstance(f.desenho, DesenhoMover), "a ferramenta de mover e a de pontos 2D"
    assert not t.v.parede_ativa(), "a planta nao arma a ferramenta de parede do 3D"
    return f


def test_04_mm_3_tab_90_enter_move_o_vetor_em_um_passo(cena, erros):
    t, lig = cena, cena.lig
    d0, jan0, n0 = pos_peca(t, t.D), pos_peca(t, t.J), passos(t)
    preparar_mover(t, (t.D,))
    enquadrar(lig, -8.0, 25.5)
    clicar_mundo(lig, *local((0.0, 5.0)))  # ponto base na ponta da parede D
    mover_mouse(lig, -6.0, 27.0)
    digitar(lig, "3")
    tecla(lig, K.Key_Tab)
    digitar(lig, "90")
    tecla(lig, K.Key_Return)
    esperar(t, lig)
    assert np.allclose(pos_peca(t, t.D) - d0, (0.0, 3.0, 0.0), atol=1e-6), "vetor (0, 3, 0)"
    assert np.allclose(pos_peca(t, t.J) - jan0, (0.0, 3.0, 0.0), atol=1e-6), "a janela da parede vai junto"
    assert passos(t) == n0 + 1 and t.w.projeto.historico.rotulo_desfazer == "Mover", "um passo so"
    t.w.desfazer_global()
    esperar(t, lig)
    assert np.allclose(pos_peca(t, t.D), d0, atol=1e-6) and np.allclose(pos_peca(t, t.J), jan0, atol=1e-6), "Ctrl+Z volta"
    assert erros == []


def test_05_mover_porta_sozinha_liga_a_ferramenta_sem_mudar_nada(cena, erros):
    t, lig = cena, cena.lig
    jan0, n0 = pos_peca(t, t.J), passos(t)
    rot0, n_av = t.w.projeto.historico.rotulo_desfazer, len(t.avisos)
    lig.widget.setFocus()
    # F2-S07 D6 (PO): porta/janela sozinha agora move, deslizando na parede; so ligar a ferramenta nao muda nada
    assert t.w._iniciar_mover((t.J,)) is True
    novos = [a.strip() for a in t.avisos[n_av:] if a.strip()]
    assert MSG_CLASSE not in novos, novos
    assert lig.ferramenta is not None and not t.v.parede_ativa()
    assert np.allclose(pos_peca(t, t.J), jan0, atol=1e-9) and passos(t) == n0
    assert t.w.projeto.historico.rotulo_desfazer == rot0
    assert erros == []


def test_06_delete_na_planta_apaga_em_um_passo_e_ctrl_z_volta(cena, erros):
    t, lig = cena, cena.lig
    enquadrar(lig, -5.0, 20.0)
    clicar_mundo(lig, -8.0, 20.0)  # a selecao nasce do clique na planta
    assert t.v.guids_selecionados() == (t.A,)
    n0 = passos(t)
    t.w.apagar_selecao()  # a mesma funcao do atalho Delete
    esperar(t, lig)
    assert t.A not in lig.camada.guids() and t.A not in {c.guid for c in lig.widget.comandos_desenho()}
    assert t.A not in t.cena.malhas
    assert passos(t) == n0 + 1 and (t.w.projeto.historico.rotulo_desfazer or "").startswith("Apagar"), "um passo so"
    t.w.desfazer_global()
    esperar(t, lig)
    assert t.A in lig.camada.guids() and len(lig.camada.peca(t.A).aneis) == 1 and not lig.camada.peca(t.A).provisoria
    assert t.A in {c.guid for c in lig.widget.comandos_desenho()}, "Ctrl+Z volta na planta"
    assert erros == []


def test_07_peca_de_outro_nivel_esmaecida_move_e_apaga_igual(cena, erros):
    t, lig = cena, cena.lig
    enquadrar(lig, -5.0, 17.5)
    p = lig.camada.peca(t.C)
    assert p.outro_nivel and len(p.aneis) == 1, "a parede da Cobertura cortada pelo plano da planta Terreo e esmaecida"
    c1, c2 = eixo(t, t.C)
    clicar_mundo(lig, *local((c1 + c2) / 2))
    assert t.v.guids_selecionados() == (t.C,), "peca de outro nivel e selecionavel na planta (decisao 15)"
    n0 = passos(t)
    preparar_mover(t, (t.C,))
    clicar_mundo(lig, *local(c2))  # base na ponta direita da parede C
    mover_mouse(lig, *local((c2[0], c2[1] - 1.0)))
    digitar(lig, "3")
    tecla(lig, K.Key_Tab)
    digitar(lig, "270")
    tecla(lig, K.Key_Return)
    esperar(t, lig)
    assert np.allclose(eixo(t, t.C)[0], c1 + (0.0, -3.0), atol=1e-6), "a peca de outro nivel move igual"
    assert passos(t) == n0 + 1 and t.w.projeto.historico.rotulo_desfazer == "Mover"
    t.w.apagar_selecao()
    esperar(t, lig)
    assert t.C not in lig.camada.guids() and passos(t) == n0 + 2, "apaga em um passo"
    t.w.desfazer_global()
    esperar(t, lig)
    assert t.C in lig.camada.guids() and np.allclose(eixo(t, t.C)[0], c1 + (0.0, -3.0), atol=1e-6)
    t.w.desfazer_global()
    esperar(t, lig)
    assert np.allclose(eixo(t, t.C)[0], c1, atol=1e-6), "Ctrl+Z desfaz o passo do mover"
    assert lig.camada.peca(t.C).outro_nivel and t.A in lig.camada.guids(), "as outras paredes nao se mexeram"
    assert erros == []
