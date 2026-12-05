# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N1: oraculo do limite da coluna do nome (escrito pelo lider).

Pendencia do aceite da F1-S04 (PO, 05/12): arrastar a divisoria nome/valor muito para a direita
escondia a coluna de valores. A coluna de valores nunca pode ficar menor que 80 px.
"""
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.propriedades_modelo import Ficha, Grupo, Linha
from openbim_app.propriedades_painel import PainelPropriedades

MIN_VALOR = 80


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _painel(qapp, largura=300):
    p = PainelPropriedades()
    p.resize(largura, 600)
    p.show()
    p.definir_ficha(Ficha("g", "P", "IfcWall", "Paredes", (
        Grupo("Identificação", (Linha("Nome", "P"), Linha("Descrição", "texto qualquer")), "identificacao"),)))
    qapp.processEvents()
    return p


def _valor_largura(p):
    return p.arvore_view.header().sectionSize(1)


def test_arrastar_muito_para_a_direita_deixa_o_valor_visivel(qapp):
    p = _painel(qapp)
    h = p.arvore_view.header()
    h.resizeSection(0, 5000)
    qapp.processEvents()
    assert _valor_largura(p) >= MIN_VALOR
    assert h.sectionSize(0) + h.sectionSize(1) + h.sectionSize(2) <= p.arvore_view.viewport().width() + 2


def test_painel_estreito_depois_de_largura_grande_continua_com_valor(qapp):
    p = _painel(qapp, 500)
    p.arvore_view.header().resizeSection(0, 380)
    qapp.processEvents()
    p.resize(260, 600)
    qapp.processEvents()
    assert _valor_largura(p) >= MIN_VALOR


def test_largura_moderada_nao_e_alterada(qapp):
    p = _painel(qapp)
    p.arvore_view.header().resizeSection(0, 140)
    qapp.processEvents()
    assert p.arvore_view.header().sectionSize(0) == 140
