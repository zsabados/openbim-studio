# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-FIX-S02 (teste do PO, passos 4 e 7 do roteiro S02): clicar num pavimento na arvore mostra as propriedades dele (Cota) e F2 o renomeia."""
from PySide6.QtCore import QItemSelectionModel, QModelIndex
from PySide6.QtWidgets import QInputDialog

from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  fixtures


def _selecionar_pavimento(w, nome):
    v = w.painel_modelo.arvore_view
    m = v.model()

    def anda(pai):
        for i in range(m.rowCount(pai)):
            idx = m.index(i, 0, pai)
            no = idx.internalPointer()
            if no is not None and no.tipo == "pavimento" and no.nome.startswith(nome):
                return idx
            r = anda(idx)
            if r is not None:
                return r
    idx = anda(QModelIndex())
    assert idx is not None, "pavimento nao esta na arvore"
    v.selectionModel().select(idx, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)


def test_01_clicar_no_pavimento_mostra_propriedades_com_cota(tela):
    w = tela.w
    pr = w.projeto  # o modelo sintetico nao traz Elevation; sem ela a ficha nao tem Cota
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
        t.ifc.by_guid(tela.g["Terreo"]).Elevation = 0.0
    _selecionar_pavimento(w, "Terreo")
    ficha = w.painel_propriedades._ficha
    assert ficha is not None and ficha.guid == tela.g["Terreo"]
    assert any(l.nome == "Cota" for g in ficha.grupos for l in g.linhas)


def test_02_f2_renomeia_o_pavimento(tela, monkeypatch):
    w = tela.w
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Pavimento 0", True))
    _selecionar_pavimento(w, "Terreo")
    w._atualizar_menu_editar()
    assert w.action_renomear.isEnabled()
    w.renomear_selecao()
    assert tela.nome(tela.g["Terreo"]) == "Pavimento 0"


def test_03_selecionar_peca_no_3d_desfaz_o_pavimento(tela):
    w, g = tela.w, tela.g
    _selecionar_pavimento(w, "Terreo")
    assert w._pavimento_ativo == g["Terreo"]
    tela.sel("B")
    assert w._pavimento_ativo is None
