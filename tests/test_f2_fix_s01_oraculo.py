# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-FIX-S01 (teste do PO, passos 8 e 9 do roteiro S01): Desfazer junto da mensagem; apagar pavimento pede confirmacao com contagem."""
import pytest
from PySide6.QtWidgets import QApplication, QStatusBar

from openbim_app import edicao
from openbim_app.barra_estado import BarraEstadoStudio
from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  fixtures


def test_01_previa_conta_sem_mexer(tela):
    g = tela.g
    contagem, tem = edicao.previa_apagar(tela.w.projeto.sessao, [g["Terreo"], g["A"], g["B"]])
    assert tem is True and contagem.get("IfcWall") == 2
    assert tela.nome(g["A"]) == "A" and tela.nome(g["Terreo"]) == "Terreo"  # nada apagado
    assert edicao.previa_apagar(tela.w.projeto.sessao, [g["A"]])[1] is False


def test_02_apagar_pavimento_cancelado_nao_apaga(tela, monkeypatch):
    w, g, textos = tela.w, tela.g, []
    monkeypatch.setattr(w, "_confirmar_apagar_pavimento", lambda t: textos.append(t) or False)
    w.apagar_guids([g["Terreo"], g["A"], g["B"]])
    assert len(textos) == 1 and "2 paredes" in textos[0] and "Terreo" not in textos[0]
    assert tela.nome(g["A"]) == "A" and tela.nome(g["B"]) == "B"


def test_03_apagar_pavimento_confirmado_apaga_o_conteudo(tela, monkeypatch):
    w, g = tela.w, tela.g
    monkeypatch.setattr(w, "_confirmar_apagar_pavimento", lambda t: True)
    w.apagar_guids([g["Terreo"], g["A"], g["B"]])
    assert tela.nome(g["A"]) is None and tela.nome(g["B"]) is None and tela.nome(g["Terreo"]) == "Terreo"


def test_04_peca_comum_nao_pergunta(tela, monkeypatch):
    w, g = tela.w, tela.g
    monkeypatch.setattr(w, "_confirmar_apagar_pavimento", lambda t: pytest.fail("nao deve perguntar"))
    w.apagar_guids([g["A"]])
    assert tela.nome(g["A"]) is None


def test_05_botao_desfazer_fica_logo_depois_da_mensagem():
    QApplication.instance() or QApplication([])
    barra = QStatusBar()
    barra.resize(900, 24)
    barra.show()
    e = BarraEstadoStudio(barra)
    texto = "Apagado: 1 parede e 2 portas."
    e.mostrar_apagado(texto)
    b = e.botao_desfazer
    assert b.isVisibleTo(barra) and b.parent() is barra
    largura = barra.fontMetrics().horizontalAdvance(texto)
    assert largura < b.x() < largura + 80, (b.x(), largura)  # colado ao texto, nao no canto direito
