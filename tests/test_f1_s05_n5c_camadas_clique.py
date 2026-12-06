# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N5c: clique de verdade na lista Camadas (oraculo do lider; falha achada no teste do PO em 05/12).

Os testes da N4 so mudavam o estado por codigo (`setCheckState`); no programa o clique do mouse nao desmarcava a categoria
(o selo de contagem, posto como widget da linha, bloqueia o clique da caixa). Contrato: clicar com o mouse em QUALQUER ponto
da linha (caixa, nome ou selo) alterna a categoria exatamente uma vez, emite `mudou` uma vez e atualiza motor e selo.
Espaco com a linha selecionada tambem alterna.
Mutantes: clique sem efeito; clique que alterna duas vezes (delegate + clique); so a caixa clicavel; sem `mudou`.
"""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_ui import PopoverCamadas

ELEM = {"w1": ("P1", "IfcWall"), "w2": ("P2", "IfcWall"), "w3": ("P3", "IfcWall"), "d1": ("D1", "IfcDoor")}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp):
    v = Visibilidade({g: c for g, (_, c) in ELEM.items()}, com_desenho=ELEM)
    p = PopoverCamadas(v, ELEM)
    p.resize(300, 380)
    p.show()
    qapp.processEvents()
    avisos = []
    p.mudou.connect(lambda: avisos.append(1))
    yield v, p, avisos
    p.close()


def _linha(p, classe):
    for i in range(p.lista.count()):
        if p.lista.item(i).data(Qt.ItemDataRole.UserRole) == classe:
            return p.lista.item(i)


def _clicar(p, item, x):
    r = p.lista.visualItemRect(item)
    QTest.mouseClick(p.lista.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(x if x >= 0 else r.right() + x, r.center().y()))
    QApplication.processEvents()


@pytest.mark.parametrize("x", [8, 60, -10], ids=["caixa", "nome", "selo"])
def test_clique_em_qualquer_ponto_da_linha_alterna_uma_vez(ctx, x):
    v, p, avisos = ctx
    it = _linha(p, "IfcWall")
    _clicar(p, it, x)
    assert it.checkState() == Qt.CheckState.Unchecked and v.ocultos() == {"w1", "w2", "w3"}
    assert len(avisos) == 1 and "ocultos" in p.rotulo_contagem("IfcWall")
    _clicar(p, it, x)
    assert it.checkState() == Qt.CheckState.Checked and v.ocultos() == frozenset() and len(avisos) == 2


def test_outra_categoria_nao_e_afetada(ctx):
    v, p, _ = ctx
    _clicar(p, _linha(p, "IfcWall"), 60)
    assert _linha(p, "IfcDoor").checkState() == Qt.CheckState.Checked and "d1" not in v.ocultos()


def test_espaco_na_linha_selecionada_alterna(ctx):
    v, p, avisos = ctx
    it = _linha(p, "IfcDoor")
    p.lista.setCurrentItem(it)
    p.lista.setFocus()
    QTest.keyClick(p.lista, Qt.Key_Space)
    QApplication.processEvents()
    assert v.ocultos() == {"d1"} and len(avisos) == 1
