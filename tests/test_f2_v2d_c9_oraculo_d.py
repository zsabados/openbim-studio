# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C9, parte d (emenda do REV-C9-particle, defeitos 1, 2, 3 e 4): trocar de ferramenta ou de aba com a
ferramenta da parede armada, altura invalida na barra e Enter com angulo invalido. Contrato em test_f2_v2d_c9_oraculo.py.
REV-C9 §2: (1) escolher Selecionar ou Medir na coluna para a ferramenta da planta (lig.ferramenta = None), some a barra de
parede e nenhum clique cria parede; (2) trocar para a aba 3D para a ferramenta e destrava o combo Nivel; (3) com duas plantas
abertas o Nivel mostrado e o da aba da frente; (4) altura invalida na barra: o clique nao cria parede e avisa por
viewport_3d.aviso_estado; (5) Enter com angulo invalido nao cria parede e nao estoura (guarda `texto_invalido` do enter)."""
import pytest
from PySide6.QtWidgets import QApplication

from test_f2_v2d_c9_oraculo import (abrir, clicar_mundo, digitar, enquadrar, erros, iniciar, janela9,  # noqa: F401
                                    mover_mouse, paredes_do_modelo, tecla, K, _pastas_isoladas)  # noqa: F401


def novas(t):
    return paredes_do_modelo(t) - t.antes


def trocar_aba(t, indice):
    t.w.abas.barra.setCurrentIndex(indice)  # caminho do usuario: clique na aba
    QApplication.processEvents()
    assert t.w.abas.indice_ativo() == indice


@pytest.mark.parametrize("ferramenta", ["selecionar", "medir"])
def test_15_escolher_outra_ferramenta_na_coluna_para_a_parede_da_planta_e_nao_cria_parede(janela9, ferramenta):
    t = janela9
    lig = abrir(t, "Planta Térreo")
    f = iniciar(t, lig)
    assert t.w.coluna_ferramentas.ferramenta() == "parede"
    enquadrar(lig, 3.5, 3.0)
    clicar_mundo(lig, 1.0, 1.0)
    assert f.desenho.fantasma() is not None, "primeiro ponto da cadeia"
    t.w.coluna_ferramentas.definir_medir_disponivel(True)  # como no app com o motor 3D pronto (a cena do teste e falsa)
    t.w.coluna_ferramentas.escolher_ferramenta(ferramenta)
    assert t.w.coluna_ferramentas.ferramenta() == ferramenta
    assert not f.ativa(), "a ferramenta da parede para ao trocar de ferramenta"
    if ferramenta == "medir":  # emenda do REV-C11 §1 (decisao do lider): Medir na coluna SEMPRE arma a medicao da planta
        assert lig.ferramenta is not None and lig.ferramenta is not f and lig.ferramenta.espera_ponto(), \
            "Medir arma a medicao da planta com a parede armada"
        assert getattr(lig.ferramenta.desenho, "med", None) is not None, "a ferramenta armada e a medicao da planta"
        assert t.w.viewport_3d._medicao_ctrl._ferramenta == "selecionar", "o medidor do 3D nao entra"
    else:
        assert lig.ferramenta is None, "Selecionar para a ferramenta da planta"
    assert not t.w.barra_parede_visivel(), "a barra de parede some"
    clicar_mundo(lig, 4.0, 1.0)
    clicar_mundo(lig, 4.0, 4.0)
    assert t.criadas == [] and novas(t) == set(), "clicar na planta com Selecionar/Medir nao cria parede"
    assert not t.w.viewport_3d.parede_ativa()


def test_16_trocar_para_a_aba_3d_para_a_ferramenta_e_destrava_o_nivel(janela9):
    t = janela9
    lig = abrir(t, "Planta Térreo")
    iniciar(t, lig)
    b = t.w.barra_parede
    assert not b._cb_n.isEnabled(), "planta da frente: Nivel travado (spec §7.3)"
    trocar_aba(t, t.w.abas.indice_3d())
    assert t.w.abas.aba_3d_ativa() and t.w.ligacao_ativa() is None
    assert lig.ferramenta is None, "fora da aba da planta a ferramenta da planta para"
    assert t.w.barra_parede_visivel(), "a barra segue na frente com a coluna em Parede"
    assert b._cb_n.isEnabled(), "no 3D o Nivel volta a ser escolhido"


def test_17_com_duas_plantas_o_nivel_mostrado_e_o_da_aba_da_frente(janela9):
    t = janela9
    lig1 = abrir(t, "Planta Térreo")
    lig2 = abrir(t, "Planta Cobertura")
    assert lig1 is not lig2 and t.w.ligacao_ativa() is lig2
    iniciar(t, lig2)
    b = t.w.barra_parede
    assert b.nivel() == t.niveis["Cobertura"] == lig2.camada.nivel, "Nivel = nivel da planta da frente"
    trocar_aba(t, t.w.abas.indice_da_vista(lig1.gid))
    assert t.w.ligacao_ativa() is lig1
    assert b.nivel() == t.niveis["Térreo"] == lig1.camada.nivel, "trocar de aba troca o Nivel mostrado"
    assert not b._cb_n.isEnabled(), "ainda ha planta na frente: segue travado"
    trocar_aba(t, t.w.abas.indice_da_vista(lig2.gid))
    assert b.nivel() == t.niveis["Cobertura"], "voltar a aba volta o Nivel dela"


def test_18_altura_invalida_na_barra_nao_cria_parede_e_avisa(janela9):
    t = janela9
    lig = abrir(t, "Planta Térreo")
    iniciar(t, lig)
    enquadrar(lig, 3.5, 3.0)
    clicar_mundo(lig, 1.0, 1.0)
    n0 = len(t.avisos)
    t.w.barra_parede.digitar_altura("abc")
    assert t.w.barra_parede.molde() is None, "altura invalida: sem molde"
    clicar_mundo(lig, 6.0, 1.0)
    assert t.criadas == [] and novas(t) == set(), "sem molde valido nao cria parede"
    novos = [a for a in t.avisos[n0:] if a.strip()]
    assert novos, "o clique com altura invalida avisa (nao engole em silencio)"


def test_19_enter_com_angulo_invalido_nao_cria_parede_nem_estoura(janela9, erros):
    t = janela9
    lig = abrir(t, "Planta Térreo")
    f = iniciar(t, lig)
    enquadrar(lig, 3.5, 3.0)
    clicar_mundo(lig, 1.0, 1.0)
    mover_mouse(lig, 4.0, 1.0)
    digitar(lig, "5")
    tecla(lig, K.Key_Tab)
    assert f.desenho.campo == "angulo"
    digitar(lig, "-")
    assert f.desenho.texto_angulo == "-" and f.desenho.texto_invalido, "distancia valida, angulo invalido"
    tecla(lig, K.Key_Return)
    assert t.criadas == [] and novas(t) == set(), "Enter com angulo invalido nao cria parede"
    assert erros == [], "nada estoura no Enter (sem math.radians(None))"
    assert f.ativa() and f.desenho._inicio is not None, "a guarda nao derruba a ferramenta nem o ponto"
