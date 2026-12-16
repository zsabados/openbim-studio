# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C8a4 (sonnet, rodada 2 do C8a1): Enter sem mudar, recusa ressincroniza, travada limpa, limpar() seguro. Contrato: c8a/c8a2.
(1) Enter na altura com o texto IGUAL ao exibido nao grava (a exibicao arredonda: 9,1864 ft de 2,8 m; 2,84 de 2,835 m): 0 passos, altura igual.
(2) Recusa (ParedeInvalida ou ModeloOcupado) em controle que nao e a altura: o controle volta ao gravado, 0 passos. Altura recusada por
ParedeInvalida segue vermelha; por ModeloOcupado nao fica vermelha. (3) Travada: radios e linha sem estado da parede anterior.
(4) Apos limpar(), Enter na altura nao levanta (slot Qt: excecao vai ao sys.excepthook)."""
import sys

import pytest

from openbim_app import paredes
from openbim_app.sessao_modelo import ModeloOcupado
from test_f2_s04_c8a_oraculo import P, _nivel, _parede, m, qapp  # noqa: F401  (fixtures)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

FT = ("ft", 0.3048, None)


def _alt(m, h):
    return paredes.criar(m.s, m.h, paredes.Geo(_nivel(m, "Térreo"), (0.0, 0.0), (4.0, 0.0), 0.0, h, 0.15, "eixo", None), fabrica=("Parede 15 cm", "Alvenaria"))


@pytest.mark.parametrize("u,h,txt", [(FT, 2.8, "9,1864"), (None, 2.835, "2,84"), (None, 2.8, "2,80"), (("cm", 0.01, 1), 2.8, "280,0")])
def test_enter_com_texto_exibido_nao_grava(qapp, m, u, h, txt):
    p = P(m, _alt(m, h), u)
    antes, rot = p.geo().altura, m.h.rotulo_desfazer
    assert p.w.edt_altura.text() == txt
    p.w.edt_altura.returnPressed.emit()
    assert not p.res and m.h.rotulo_desfazer == rot and p.geo().altura == antes and p.w.edt_altura.text() == txt
    p.altura("abc")
    assert p.w.edt_altura.property("invalido") is True
    p.altura(txt)  # volta ao exibido: sai do vermelho, ainda sem passo
    assert p.w.edt_altura.property("invalido") is False and p.w.edt_altura.styleSheet() == "" and not p.res and p.geo().altura == antes


def test_recusa_de_topo_volta_ao_gravado(qapp, m):
    p = P(m, _parede(m, base=2.995))  # nivel de cima a menos de 1 cm da base
    assert p.w.rad_nivel.isEnabled()
    rot = m.h.rotulo_desfazer
    p.w.rad_nivel.click()
    assert not p.res and m.h.rotulo_desfazer == rot and p.geo().altura == pytest.approx(2.8)
    assert not p.w.rad_nivel.isChecked() and p.w.rad_fixa.isChecked() and p.w.edt_altura.isEnabled()


def test_recusa_de_tipo_volta_ao_tipo_antigo(qapp, m):
    ruim = paredes.criar_tipo(m.s, m.h, "Fino", 0.25, "Alvenaria")
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="t"):
        esc.arquivo.by_guid(ruim).HasAssociations[0].RelatingMaterial.MaterialLayers[0].LayerThickness = 5000.0  # espessura fora de 0,01 a 2,00 m
    p = P(m, _parede(m))
    tipo0, rot = p.geo().tipo, m.h.rotulo_desfazer
    p.esc(p.w.cmb_tipo, ruim)
    assert not p.res and p.geo().tipo == tipo0 and m.h.rotulo_desfazer == rot
    assert p.w.cmb_tipo.currentData() == tipo0 and p.w.cmb_tipo.currentText() == "Parede 15 cm"


def test_altura_recusada_continua_vermelha(qapp, m):
    p = P(m, _parede(m))
    p.altura("10001")
    assert p.w.edt_altura.property("invalido") is True and not p.res and p.geo().altura == pytest.approx(2.8)


def test_modelo_ocupado_volta_o_controle_e_nao_pinta_a_altura(qapp, m, monkeypatch):
    p = P(m, _parede(m))
    rot = m.h.rotulo_desfazer

    def ocupado(*a, **k):
        raise ModeloOcupado("x")

    monkeypatch.setattr(m.s, "escrever", ocupado)
    p.esc(p.w.cmb_linha, "esquerda")
    assert p.w.cmb_linha.currentData() == "eixo" and not p.res and not p.w.isHidden()
    p.altura("300")
    assert p.w.edt_altura.property("invalido") is not True and p.w.edt_altura.styleSheet() == "" and not p.res
    monkeypatch.undo()
    assert m.h.rotulo_desfazer == rot and p.geo().altura == pytest.approx(2.8) and p.geo().linha == "eixo"


def test_travada_nao_mostra_estado_da_parede_anterior(qapp, m, monkeypatch):
    p = P(m, _parede(m))
    p.w.rad_nivel.click()  # presa, linha: esquerda
    p.esc(p.w.cmb_linha, "esquerda")
    monkeypatch.setattr(paredes, "reconhecer_editavel", lambda f, guid: paredes.Reconhecimento("travada", "abertura"))
    assert p.mostrar() and not p.w.isHidden()
    w = p.w
    assert not w.rad_nivel.isChecked() and not w.rad_fixa.isChecked() and w.cmb_linha.currentIndex() == -1 and w.cmb_tipo.currentIndex() == -1
    monkeypatch.undo()
    p.mostrar()
    assert w.rad_nivel.isChecked() and w.cmb_linha.currentData() == "esquerda"


def test_limpar_depois_de_enter_nao_levanta(qapp, m, monkeypatch):
    p = P(m, _parede(m))
    erros = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: erros.append(a[1]))
    p.w.limpar()
    rot = m.h.rotulo_desfazer
    p.w.edt_altura.setText("300")
    p.w.edt_altura.returnPressed.emit()
    p.w.cmb_tipo.activated.emit(0)
    p.w.rad_nivel.click()
    p.w.btn_inverter.click()
    assert not erros and not p.res and m.h.rotulo_desfazer == rot and p.geo().altura == pytest.approx(2.8)
