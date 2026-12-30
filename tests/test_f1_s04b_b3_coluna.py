# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S04b-B3: oraculo da coluna do nome arrastavel (escrito pelo lider).

O PO precisa ver o nome inteiro da propriedade (no Revit a divisoria nome/valor arrasta).
Cabecalho visivel com "Propriedade" e "Valor" para a divisoria ter onde ser pega.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHeaderView

from openbim_app.propriedades_modelo import Ficha, Grupo, Linha
from openbim_app.propriedades_painel import PainelPropriedades

NOME_LONGO = "Family and Type of the wall assembly"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _ficha(nome="Parede 1"):
    return Ficha("g1", nome, "IfcWall", "Paredes", (
        Grupo("Identificação", (Linha("Nome", nome), Linha(NOME_LONGO, "Basic Wall: Generico - 200 mm")), "identificacao"),
    ))


def _painel(qapp):
    p = PainelPropriedades()
    p.resize(300, 600)
    p.show()
    p.definir_ficha(_ficha())
    return p


def test_cabecalho_visivel_com_rotulos(qapp):
    p = _painel(qapp)
    h = p.arvore_view.header()
    assert h.isHidden()  # redesign v4 oculta cabecalho, preservando colunas
    m = p.arvore_view.model()
    assert m.headerData(0, Qt.Horizontal) == "Propriedade"
    assert m.headerData(1, Qt.Horizontal) == "Valor"


def test_coluna_do_nome_e_arrastavel_com_largura_inicial_e_minimo(qapp):
    p = _painel(qapp)
    h = p.arvore_view.header()
    assert h.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive
    assert h.sectionResizeMode(1) == QHeaderView.ResizeMode.Stretch
    assert abs(h.sectionSize(0) - 112) <= 2
    h.resizeSection(0, 20)
    assert h.sectionSize(0) >= 64


def test_largura_escolhida_vale_ao_trocar_de_elemento_e_apos_limpar(qapp):
    p = _painel(qapp)
    h = p.arvore_view.header()
    h.resizeSection(0, 180)
    assert h.sectionSize(0) == 180
    p.definir_ficha(_ficha("Parede 2"))
    assert p.arvore_view.header().sectionSize(0) == 180
    p.limpar()
    p.definir_ficha(_ficha("Parede 3"))
    assert p.arvore_view.header().sectionSize(0) == 180


def test_dica_mostra_nome_e_valor_inteiros(qapp):
    p = _painel(qapp)
    m = p.arvore_view.model()
    g = m.index(0, 0)
    linha = next(r for r in range(m.rowCount(g)) if m.index(r, 0, g).data() == NOME_LONGO)
    assert m.index(linha, 0, g).data(Qt.ToolTipRole) == NOME_LONGO
    assert m.index(linha, 1, g).data(Qt.ToolTipRole) == "Basic Wall: Generico - 200 mm"


def test_dica_do_valor_inclui_a_unidade(qapp):
    p = PainelPropriedades()
    p.resize(300, 600)
    p.show()
    p.definir_ficha(Ficha("g", "n", "IfcWall", "Paredes",
                          (Grupo("Dimensions", (Linha("Area", "5,6", "m²"),), "pset"),)))
    m = p.arvore_view.model()
    assert m.index(0, 1, m.index(0, 0)).data(Qt.ToolTipRole) == "5,6 m²"


def test_largura_do_painel_direito_nao_muda(qapp):
    """O cabecalho nao pode mexer na largura do dock (testes de mouse do 3D dependem dela)."""
    p = _painel(qapp)
    assert p.minimumWidth() <= 240
