# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C7a-3 (consertos da revisão da janela Eixos). Contrato novo (além do c7a):
  rotulo_motivo (QLabel) mostra o 1º motivo; sem eixo numa direção: btn_ok desligado e texto MIN.
  Modo fora: rotulo_motivo.text() contém 'outro programa'. Janela: minimumWidth >= 360 e minimumHeight >= 340.
  Modo criar abre válido: esp_numeros '3,50' e esp_letras '4,00' em m (em outra unidade: o mesmo valor em m, lido por unidades)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401

import ifcopenshell.guid
from test_f2_s03_c7a_oraculo import qapp, _isolar, painel, digitar, com_grade, desfazer, casa, novo, E, POS, NOME  # noqa: F401
from openbim_app import unidades

MIN = "Cada direção precisa de ao menos um eixo."


def posicoes(m):
    with m.s.ler() as f:
        g = E.ler_grade(f)
        return [e.posicao for e in g.eixos_u], [e.posicao for e in g.eixos_v]


def plano(p):
    return p[0] + p[1]


def test_01_editar_nao_arredonda_o_que_nao_tocou(novo, qapp):
    m = novo(casa(), 1000)
    E.aplicar_grade(m.s, m.h, [("A", 0.0), ("B", 3.3333)], [("1", 0.0), ("2", 1.0 / 3)])
    antes = posicoes(m)
    d, _ = painel(m)
    digitar(d, 0, NOME, "X")
    d.btn_ok.click()
    assert plano(posicoes(m)) == pytest.approx(plano(antes), abs=1e-9)
    d2, _ = painel(m)  # variante: célula digitada de fato muda
    digitar(d2, 3 + 1, POS, "4")
    d2.btn_ok.click()
    u, v = posicoes(m)
    assert u == pytest.approx(antes[0], abs=1e-9) and v[0] == pytest.approx(antes[1][0], abs=1e-9) and v[1] == pytest.approx(v[0] + 4.0, abs=1e-9)


def test_02_direcao_sem_eixo_desliga_ok(novo, qapp):
    m = novo(casa(), 1000)
    E.aplicar_grade(m.s, m.h, [("A", 0.0)], [("1", 0.0)])
    d, _ = painel(m)
    d.tabela_eixos.selectRow(0)
    d.btn_apagar_eixo.click()
    assert not d.btn_ok.isEnabled() and d.rotulo_motivo.text() == MIN
    m2 = novo(casa(), 1000)
    d2, _ = painel(m2)
    d2.qtd_letras.setText("0")
    d2.qtd_numeros.setText("0")
    assert not d2.btn_ok.isEnabled() and d2.rotulo_motivo.text() == MIN


def test_03_fora_escreve_o_aviso_na_janela(novo, qapp):
    f = casa()
    f.create_entity("IfcGrid", GlobalId=ifcopenshell.guid.new(), UAxes=[f.createIfcGridAxis("A", None, True)], VAxes=[f.createIfcGridAxis("1", None, True)])
    d, _ = painel(novo(f, 1000))
    assert d.modo == "fora" and "outro programa" in d.rotulo_motivo.text()


def test_04_tamanho_e_valores_iniciais(novo, qapp):
    m = com_grade(novo)
    d, _ = painel(m)
    assert d.minimumWidth() >= 360 and d.minimumHeight() >= 340 and d.tabela_eixos.rowCount() == 7
    desfazer(m)
    d1, _ = painel(m)
    assert (d1.esp_numeros.text(), d1.esp_letras.text()) == ("3,50", "4,00") and d1.btn_ok.isEnabled() and d1.rotulo_motivo.text() == ""
    d2, _ = painel(m, "cm", 0.01)
    assert unidades.ler_comprimento(d2.esp_numeros.text(), "cm") == pytest.approx(350) and unidades.ler_comprimento(d2.esp_letras.text(), "cm") == pytest.approx(400)
    assert d2.btn_ok.isEnabled()
