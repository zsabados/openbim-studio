# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S01-C6b: Delete na árvore de pastas só TIRA o item da pasta (não apaga do modelo). Controle: C6 caso 03/06."""
from PySide6.QtCore import Qt
from PySide6.QtCore import QEvent
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest

from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  (fixtures)


def test_delete_na_arvore_de_pastas_so_tira_da_pasta(tela):
    w, g = tela.w, tela.g
    pp, sp = w.painel_modelo.painel_pastas, w.painel_modelo.sessao_pastas
    pid = sp.criar("Pasta")
    sp.adicionar_itens(pid, [g["B"]])
    w.show(), w.activateWindow()
    arvore = pp.arvore
    pasta = arvore.model().index(0, 0)
    arvore.expand(pasta)
    arvore.setCurrentIndex(arvore.model().index(0, 0, pasta))
    tela.sel("B")  # clicar o item na árvore seleciona o B na 3D
    arvore.setFocus()
    rotulo = w.projeto.historico.rotulo_desfazer
    # offscreen a janela não fica ativa, então o atalho real não dispara: o oráculo exige que a árvore
    # reivindique o Delete (ShortcutOverride aceito = o atalho da janela não roda) e que o Delete dela só tire da pasta.
    ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
    arvore.event(ev)
    assert ev.isAccepted(), "a árvore deve aceitar ShortcutOverride do Delete (senão Apagar da janela vence)"
    QTest.keyClick(arvore, Qt.Key.Key_Delete)
    assert tela.nome(g["B"]) == "B", "Delete na árvore apagou o elemento do modelo"
    assert g["B"] not in next(p for p in sp.pastas() if p.id == pid).ifc_guids
    assert w.projeto.historico.rotulo_desfazer == rotulo or "pasta" in (w.projeto.historico.rotulo_desfazer or "").lower()
