# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes do painel lateral 'Modelo' (F1-S03-N2)."""
from __future__ import annotations

import time

import ifcopenshell
import ifcopenshell.guid
import pytest
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import QApplication, QDockWidget

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import PainelModelo, nome_classe_pt
from openbim_app.main_window import MainWindow


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _arvore_exemplo() -> No:
    p1 = No("elemento", "Parede A", "g1", "IfcWall", 1)
    p2 = No("elemento", "Parede B", "g2", "IfcWall", 1)
    j1 = No("elemento", "Janela Correr", "g3", "IfcWindow", 1)
    a1 = No("elemento", "Anotação Cota", "g4", "IfcAnnotation", 1)
    c1 = No("elemento", "Conexão 1", "g5", "IfcDistributionPort", 1)
    c2 = No("elemento", "Conexão 2", "g6", "IfcDistributionPort", 1)
    cats = (
        No("categoria", "IfcAnnotation", None, "IfcAnnotation", 1, (a1,)),
        No("categoria", "IfcDistributionPort", None, "IfcDistributionPort", 2, (c1, c2)),
        No("categoria", "IfcWall", None, "IfcWall", 2, (p1, p2)),
        No("categoria", "IfcWindow", None, "IfcWindow", 1, (j1,)),
    )
    pav = No("pavimento", "Térreo", "gp", None, 6, cats)
    edif = No("edificio", "Bloco 1", "gb", None, 6, (pav,))
    ter = No("terreno", "Terreno", "gt", None, 6, (edif,))
    return No("projeto", "Casa Teste", "gpr", None, 6, (ter,))


def _textos_visiveis(modelo, parent=QModelIndex()):
    return [
        (modelo.data(modelo.index(r, 0, parent), Qt.ItemDataRole.DisplayRole),
         _textos_visiveis(modelo, modelo.index(r, 0, parent)))
        for r in range(modelo.rowCount(parent))
    ]


def test_vazio_sem_projeto_e_limpar(qapp):
    p = PainelModelo()
    assert p.esta_vazio() and p.lbl_vazio.text() == "Nenhum projeto aberto."
    assert p._pilha.currentWidget() is p.lbl_vazio
    p.definir_arvore(_arvore_exemplo())
    assert not p.esta_vazio() and p._pilha.currentWidget() is p.arvore_view
    p.limpar()
    assert p.esta_vazio() and p.lbl_vazio.text() == "Nenhum projeto aberto."
    assert p._pilha.currentWidget() is p.lbl_vazio


def test_estrutura_ordem_contagem_icones_e_expansao(qapp):
    p = PainelModelo()
    p.definir_arvore(_arvore_exemplo())
    m, v = p.modelo_arvore(), p.arvore_view
    assert v.rootIsDecorated() and v.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu  # S05-N5a: menu de visibilidade
    assert _textos_visiveis(m) == [
        ("Casa Teste (4)", [("Terreno (4)", [("Bloco 1 (4)", [("Térreo (4)", [
            ("Anotações (1)", [("Anotação Cota", [])]),
            ("Paredes (2)", [("Parede A", []), ("Parede B", [])]),
            ("Janelas (1)", [("Janela Correr", [])]),
        ])])])]),
    ]
    idx_proj = m.index(0, 0)
    idx_pav = m.index(0, 0, m.index(0, 0, m.index(0, 0, idx_proj)))
    idx_cat = m.index(0, 0, idx_pav)
    assert not m.data(idx_proj, Qt.ItemDataRole.DecorationRole).isNull()
    assert not m.data(idx_cat, Qt.ItemDataRole.DecorationRole).isNull()
    assert v.indexWidget(idx_proj) is None and v.indexWidget(idx_cat) is None
    assert v.isExpanded(idx_pav) and not v.isExpanded(idx_cat)
    assert nome_classe_pt("IfcWall") == "Paredes" and nome_classe_pt("IfcClasseInventada") == "IfcClasseInventada"


def test_padrao_esconde_conexoes_e_botao_mostrar(qapp):
    p = PainelModelo()
    p.show()
    p.definir_arvore(_arvore_exemplo())
    qapp.processEvents()
    assert p.aviso_conexoes.isVisible() and "2 conexões escondidas" in p.lbl_conexoes.text()
    p.btn_mostrar_conexoes.click()
    qapp.processEvents()
    assert not p.aviso_conexoes.isVisible()
    assert p.modelo_arvore().data(p.modelo_arvore().index(0, 0), Qt.ItemDataRole.DisplayRole) == "Casa Teste (6)"


def test_filtro_classes_todas_nenhuma(qapp):
    p = PainelModelo()
    p.definir_arvore(_arvore_exemplo())
    m = p.modelo_arvore()
    acoes = {a.text().split(" (")[0]: a for a in p.menu_filtro.actions() if a.isCheckable()}
    assert "Paredes" in acoes and "IfcDistributionPort" in acoes and not acoes["IfcDistributionPort"].isChecked()
    acoes["Paredes"].setChecked(False)
    assert m.data(m.index(0, 0), Qt.ItemDataRole.DisplayRole) == "Casa Teste (2)"
    next(a for a in p.menu_filtro.actions() if a.text() == "Nenhuma").trigger()
    assert m.data(m.index(0, 0), Qt.ItemDataRole.DisplayRole) == "Casa Teste (0)"
    next(a for a in p.menu_filtro.actions() if a.text() == "Todas").trigger()
    assert m.data(m.index(0, 0), Qt.ItemDataRole.DisplayRole) == "Casa Teste (6)"


def test_busca_sem_acento_esc_e_vazio(qapp):
    p = PainelModelo()
    p.definir_arvore(_arvore_exemplo())
    m = p.modelo_arvore()
    p.campo_busca.setText("anotacao")
    idx_proj = m.index(0, 0)
    idx_el = m.index(0, 0, m.index(0, 0, m.index(0, 0, m.index(0, 0, m.index(0, 0, idx_proj)))))
    assert m.data(idx_proj, Qt.ItemDataRole.DisplayRole) == "Casa Teste (1)"
    assert m.data(idx_el, Qt.ItemDataRole.DisplayRole) == "Anotação Cota (Térreo > Anotações)"
    p._acoes_classe["IfcAnnotation"].setChecked(False)
    assert p._pilha.currentWidget() is p.lbl_vazio and p.lbl_vazio.text() == "Nada com essa busca."
    p._acoes_classe["IfcAnnotation"].setChecked(True)
    p._atalho_esc.activated.emit()
    assert p.campo_busca.text() == ""
    assert m.data(m.index(0, 0), Qt.ItemDataRole.DisplayRole) == "Casa Teste (4)"


def test_mil_elementos_sinteticos_rapido(qapp):
    elementos = tuple(No("elemento", f"Parede {i}", f"g{i}", "IfcWall", 1) for i in range(1000))
    raiz = No("projeto", "Torre", "gpr", None, 1000, (
        No("pavimento", "Térreo", "gp", None, 1000, (No("categoria", "IfcWall", None, "IfcWall", 1000, elementos),)),
    ))
    p = PainelModelo()
    t0 = time.perf_counter()
    p.definir_arvore(raiz)
    qapp.processEvents()
    dt = time.perf_counter() - t0
    assert dt < 0.5, f"demorou {dt:.3f}s"
    m = p.modelo_arvore()
    idx_cat = m.index(0, 0, m.index(0, 0, m.index(0, 0)))
    assert m.rowCount(idx_cat) == 1000 and p.arvore_view.indexWidget(m.index(0, 0, idx_cat)) is None


def test_main_window_abre_ifc_e_preenche_painel(qapp, tmp_path):
    f = ifcopenshell.file(schema="IFC4")
    proj = f.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="Obra")
    pav = f.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="Térreo", Elevation=0.0)
    f.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=proj, RelatedObjects=[pav])
    w1 = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede 1")
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                    RelatingStructure=pav, RelatedElements=[w1])
    caminho = tmp_path / "modelo.ifc"
    f.write(str(caminho))

    w = MainWindow()
    w.show_error_dialogs = False
    try:
        assert w.dockWidgetArea(w.painel_modelo) == Qt.DockWidgetArea.RightDockWidgetArea
        assert isinstance(w.painel_modelo, QDockWidget) and w.painel_modelo.esta_vazio()
        pronto = []
        w.painel_modelo.arvore_pronta.connect(lambda: pronto.append(True))
        assert w.open_ifc(caminho) is None
        prazo = time.monotonic() + 30.0
        while not pronto and time.monotonic() < prazo:
            qapp.processEvents()
            time.sleep(0.01)
        assert pronto and not w.painel_modelo.esta_vazio()
        m = w.painel_modelo.modelo_arvore()
        assert m.data(m.index(0, 0), Qt.ItemDataRole.DisplayRole) == "Obra (1)"
    finally:
        w.close()
    assert w.painel_modelo.esta_vazio()


def test_campo_busca_nao_rouba_o_foco_ao_abrir():
    from PySide6.QtCore import Qt
    p = PainelModelo()
    assert p.campo_busca.focusPolicy() == Qt.FocusPolicy.ClickFocus
