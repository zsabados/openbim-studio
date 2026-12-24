# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2 adendos do aceite S04/S09: dica apos o 1o clique, aviso de texto invalido, Medir somando na planta."""
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from openbim_app.viewport import parede_desenho
from test_f2_v2d_c11_oraculo import abrir, clicar_mundo, digitar, enquadrar, janela11, rodape, tecla  # noqa: F401
from test_f2_v2d_c7_oraculo import _pastas_isoladas, erros  # noqa: F401
from s05_conteudo_aux import _limpa  # noqa: F401


def _armar(t, nome):
    lig = abrir(t)
    t.w.coluna_ferramentas.escolher_ferramenta(nome)
    enquadrar(lig, 2.0, 0.0)
    return lig


def _barra(t):
    return t.w.statusBar().currentMessage()


def test_parede_pede_o_fim_logo_apos_o_primeiro_clique(janela11):
    lig = _armar(janela11, "parede")
    assert _barra(janela11) == "Clique o início"
    clicar_mundo(lig, 0.0, 0.0)
    assert _barra(janela11) == "Clique o fim"


def test_letras_no_comprimento_avisam_texto_invalido(janela11):
    lig = _armar(janela11, "parede")
    clicar_mundo(lig, 0.0, 0.0)
    digitar(lig, "abc")
    assert lig.ferramenta.desenho.texto_digitado == "abc" and not lig.ferramenta.snaps.letra
    assert "Texto inválido" in _barra(janela11)
    tecla(lig, Qt.Key.Key_Escape)
    assert _barra(janela11) == "Clique o fim"


def _somar(t):
    next(a for a in t.w.coluna_ferramentas._acoes["medir"].menu().actions() if a.text() == "Somar trechos").trigger()
    QApplication.processEvents()


def _tres_pontos(t, lig):
    for p in ((0.0, 0.0), (3.0, 0.0), (3.0, 2.0)):
        clicar_mundo(lig, *p)
    assert rodape(t.w).startswith("Total 5,00"), rodape(t.w)


def test_modo_somar_escolhido_antes_de_medir(janela11):
    lig = abrir(janela11)
    _somar(janela11)
    janela11.w.coluna_ferramentas.escolher_ferramenta("medir")
    enquadrar(lig, 2.0, 0.0)
    _tres_pontos(janela11, lig)


def test_modo_somar_escolhido_com_medir_ja_armado(janela11):
    lig = _armar(janela11, "medir")
    _somar(janela11)
    enquadrar(janela11.w.ligacao_ativa(), 2.0, 0.0)
    _tres_pontos(janela11, lig)


def test_atalho_de_duas_letras_continua_fora_do_trecho(janela11):
    _armar(janela11, "parede")
    digitar(janela11.w.ligacao_ativa(), "vg")  # sem 1o clique nao ha campo de comprimento
    assert janela11.w.coluna_ferramentas.modo_estrutura() == "viga"


def test_esc_e_texto_invalido_devolvem_a_dica_certa(janela11):
    lig = _armar(janela11, "parede")
    clicar_mundo(lig, 0.0, 0.0)
    tecla(lig, Qt.Key.Key_Escape)
    assert _barra(janela11) == "Clique o início"
    janela11.w.coluna_ferramentas.escolher_ferramenta("medir")
    _somar(janela11)
    lig = janela11.w.ligacao_ativa()
    enquadrar(lig, 2.0, 0.0)
    _tres_pontos(janela11, lig)
    digitar(lig, "abc")
    tecla(lig, Qt.Key.Key_Escape)
    assert _barra(janela11) == "Clique o próximo ponto (Enter conclui)"


@pytest.mark.parametrize("nome,fim", [("viga", "Clique o fim da viga"), ("piso", "Clique o próximo"), ("medir", "Clique o segundo")])
def test_outras_ferramentas_pedem_o_fim_e_avisam_texto(janela11, nome, fim):
    lig = _armar(janela11, nome)
    if nome == "piso":
        janela11.w.barra_piso.definir_forma("contorno")
        enquadrar(lig, 2.0, 0.0)
    clicar_mundo(lig, 0.0, 0.0)
    assert _barra(janela11).startswith(fim), _barra(janela11)
    digitar(lig, "ab")
    assert "Texto inválido" in _barra(janela11), _barra(janela11)


def test_3d_letra_nao_entra_mas_avisa(janela11, monkeypatch):
    v = janela11.v
    ctrl = v._parede_ctrl
    d = parede_desenho.DesenhoParede()
    d.clicar((0.0, 0.0, 0.0))
    monkeypatch.setattr(ctrl, "_d", d)
    monkeypatch.setattr(ctrl, "_mv", None)
    for c in "ab":
        ev = QKeyEvent(QEvent.Type.KeyPress, getattr(Qt.Key, "Key_" + c.upper()), Qt.KeyboardModifier.NoModifier, c)
        assert ctrl.digitando() and not ctrl._tecla(ev)
    assert d.texto_digitado == "" and "Texto inválido" in _barra(janela11)
