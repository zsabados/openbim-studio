# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S04-N2: painel Propriedades (escrito pelo lider; contrato da tela)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDockWidget

from openbim_app.propriedades_modelo import Ficha, Grupo, Linha
from openbim_app.propriedades_painel import PainelPropriedades


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _ficha(nome="Parede 1", classe_pt="Paredes", extra=()):
    return Ficha("g1", nome, "IfcWall", classe_pt, (
        Grupo("Identificação", (Linha("Nome", nome), Linha("Descrição", "-")), "identificacao"),
        Grupo("Pset_WallCommon", (
            Linha("FireRating", "2HR"), Linha("Reference", "REF-A", "", "tipo"),
            Linha("Comprimento", "Vários valores")), "pset"),
        Grupo("Qto_WallBaseQuantities", (Linha("Length", "5", "m"),), "qto"),
        *extra))


def _grupos(p):
    m = p.arvore_view.model()
    return [m.index(r, 0).data() for r in range(m.rowCount())]


def _linhas(p, grupo_idx):
    m = p.arvore_view.model()
    g = m.index(grupo_idx, 0)
    return [(m.index(r, 0, g).data(), m.index(r, 1, g).data()) for r in range(m.rowCount(g))]


def test_e_dock_a_direita_com_titulo(qapp):
    p = PainelPropriedades()
    assert isinstance(p, QDockWidget) and p.windowTitle() == "Propriedades"


def test_estado_vazio(qapp):
    p = PainelPropriedades()
    assert "Nenhum elemento selecionado" in p.lbl_vazio.text()
    p.definir_ficha(_ficha())
    p.limpar()
    assert "Nenhum elemento selecionado" in p.lbl_vazio.text()
    assert p._pilha.currentWidget() is p.lbl_vazio


def test_cabecalho_e_grupos_em_ordem(qapp):
    p = PainelPropriedades()
    p.definir_ficha(_ficha())
    assert p.lbl_titulo.text() == "Parede 1"
    assert p.lbl_subtitulo.text() == "Paredes"
    assert _grupos(p) == ["Identificação (2)", "Pset_WallCommon (3)", "Qto_WallBaseQuantities (1)"]
    assert p._pilha.currentWidget() is p.arvore_view


def test_linhas_valor_unidade_e_marcador_do_tipo(qapp):
    p = PainelPropriedades()
    p.definir_ficha(_ficha())
    assert _linhas(p, 2) == [("Length", "5 m")]
    nomes = dict(_linhas(p, 1))
    assert nomes["FireRating"] == "2HR"
    assert "Reference" in nomes and "Reference (do tipo)" not in nomes  # v4: selo na coluna 3


def test_varios_valores_em_italico(qapp):
    p = PainelPropriedades()
    p.definir_ficha(_ficha())
    idx = p.arvore_view.model().index(2, 1, p.arvore_view.model().index(1, 0))
    assert idx.data() == "Vários valores"
    assert idx.data(Qt.ItemDataRole.FontRole).italic()


def test_grupos_comecam_abertos_e_lembram_o_fechado(qapp):
    # F1-S04b-B2: so os grupos prioritarios (Identificacao...) nascem abertos; o resto nasce recolhido
    p = PainelPropriedades()
    p.definir_ficha(_ficha())
    m = p.arvore_view.model()
    assert p.arvore_view.isExpanded(m.index(0, 0))
    assert not p.arvore_view.isExpanded(m.index(1, 0)) and not p.arvore_view.isExpanded(m.index(2, 0))
    p.arvore_view.expand(m.index(1, 0))  # o usuario abre o Pset
    p.definir_ficha(_ficha(nome="Parede 2"))
    m = p.arvore_view.model()
    assert p.arvore_view.isExpanded(m.index(1, 0))
    assert not p.arvore_view.isExpanded(m.index(2, 0))
    p.arvore_view.collapse(m.index(0, 0))  # e fecha a Identificacao
    p.definir_ficha(_ficha(nome="Parede 3"))
    assert not p.arvore_view.isExpanded(p.arvore_view.model().index(0, 0))


def test_busca_sem_acento_e_caixa_filtra_linhas_e_grupos(qapp):
    p = PainelPropriedades()
    p.definir_ficha(_ficha())
    p.campo_busca.setText("DESCRICAO")
    assert _grupos(p) == ["Identificação (1)"]
    assert _linhas(p, 0) == [("Descrição", "-")]
    p.campo_busca.setText("2hr")  # tambem casa pelo valor
    assert _grupos(p) == ["Pset_WallCommon (1)"]
    assert p.arvore_view.isExpanded(p.arvore_view.model().index(0, 0))
    p.campo_busca.setText("zzz")
    assert _grupos(p) == []


def test_esc_limpa_a_busca_e_ctrl_f_foca(qapp):
    p = PainelPropriedades()
    p.show()
    p.definir_ficha(_ficha())
    p.campo_busca.setText("fire")
    QTest.keyClick(p.campo_busca, Qt.Key.Key_Escape)
    assert p.campo_busca.text() == ""
    assert len(_grupos(p)) == 3
    p.focar_busca()  # so nao pode falhar; offscreen nem sempre da foco
    p.close()


def test_busca_nao_rouba_o_foco_do_3d(qapp):
    assert PainelPropriedades().campo_busca.focusPolicy() == Qt.FocusPolicy.ClickFocus


def test_busca_persiste_ao_trocar_de_ficha(qapp):
    p = PainelPropriedades()
    p.campo_busca.setText("fire")
    p.definir_ficha(_ficha("A"))
    assert _grupos(p) == ["Pset_WallCommon (1)"]
    p.definir_ficha(_ficha("B"))
    assert _grupos(p) == ["Pset_WallCommon (1)"]


def test_somente_leitura_e_nao_edita(qapp):
    p = PainelPropriedades()
    p.definir_ficha(_ficha())
    assert p.arvore_view.editTriggers() == p.arvore_view.EditTrigger.NoEditTriggers
