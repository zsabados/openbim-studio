# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S04-N3b: painel direito no layout v4 (escrito pelo lider)."""
from __future__ import annotations

import ifcopenshell.api as api
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from openbim_app.main_window import MainWindow
from openbim_app.propriedades_modelo import Ficha, Grupo, Linha, combinar_fichas, ficha_propriedades
from openbim_app.propriedades_painel import PainelPropriedades


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _modelo_com_tipo(n=3):
    f = api.run("project.create_file", version="IFC4")
    p = api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    api.run("unit.assign_unit", f)
    st = api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="T")
    api.run("aggregate.assign_object", f, products=[st], relating_object=p)
    tipo = api.run("root.create_entity", f, ifc_class="IfcWallType", name="PAR15")
    es = []
    for i in range(n):
        w = api.run("root.create_entity", f, ifc_class="IfcWall", name=f"W{i}")
        api.run("spatial.assign_container", f, products=[w], relating_structure=st)
        api.run("type.assign_type", f, related_objects=[w], relating_type=tipo)
        es.append(w)
    solta = api.run("root.create_entity", f, ifc_class="IfcWall", name="Solta")
    api.run("spatial.assign_container", f, products=[solta], relating_structure=st)
    return f, es, solta


def _ficha(tipo_nome="", tipo_contagem=0):
    g = Grupo("Pset_WallCommon", (Linha("FireRating", "2HR"), Linha("Reference", "R1", "", "tipo")), "pset")
    return Ficha("g", "Parede 1", "IfcWall", "Paredes", (g,), tipo_nome, tipo_contagem)


def test_ficha_traz_nome_e_contagem_do_tipo():
    f, es, solta = _modelo_com_tipo(3)
    ficha = ficha_propriedades(f, es[0].GlobalId)
    assert (ficha.tipo_nome, ficha.tipo_contagem) == ("PAR15", 3)
    sem = ficha_propriedades(f, solta.GlobalId)
    assert (sem.tipo_nome, sem.tipo_contagem) == ("", 0)


def test_combinar_mantem_tipo_so_se_igual():
    f, es, solta = _modelo_com_tipo(3)
    a, b, s = (ficha_propriedades(f, e.GlobalId) for e in (es[0], es[1], solta))
    assert combinar_fichas([a, b]).tipo_nome == "PAR15"
    assert combinar_fichas([a, s]).tipo_nome == ""


def test_cabecalho_mostra_tipo_e_contagem(qapp):
    p = PainelPropriedades()
    p.definir_ficha(_ficha("PAR15", 12))
    assert p.lbl_tipo.text() == "PAR15 · 12 no projeto" and not p.lbl_tipo.isHidden()
    p.definir_ficha(_ficha())
    assert p.lbl_tipo.isHidden()
    p.limpar()
    assert p.lbl_tipo.isHidden()


def test_selo_do_tipo_na_terceira_coluna(qapp):
    p = PainelPropriedades()
    p.definir_ficha(_ficha())
    m = p.arvore_view.model()
    assert m.columnCount() == 3
    grupo = m.index(0, 0)
    ref = next(r for r in range(m.rowCount(grupo)) if m.index(r, 0, grupo).data() == "Reference")
    fire = next(r for r in range(m.rowCount(grupo)) if m.index(r, 0, grupo).data() == "FireRating")
    assert m.index(ref, 2, grupo).data() == "do tipo"
    assert (m.index(fire, 2, grupo).data() or "") == ""


def test_busca_destaca_linhas_achadas(qapp):
    p = PainelPropriedades()
    p.definir_ficha(_ficha())
    p.campo_busca.setText("fire")
    m = p.arvore_view.model()
    grupo = m.index(0, 0)
    assert m.rowCount(grupo) == 1
    assert m.index(0, 0, grupo).data(Qt.ItemDataRole.BackgroundRole) is not None
    p.campo_busca.setText("")
    assert m.index(0, 0, grupo).data(Qt.ItemDataRole.BackgroundRole) is None


def test_paineis_na_area_direita_um_sobre_o_outro_com_264px(qapp):
    w = MainWindow()
    w.resize(1280, 800), w.show(), qapp.processEvents()
    D = Qt.DockWidgetArea
    assert w.dockWidgetArea(w.painel_propriedades) == D.RightDockWidgetArea
    assert w.dockWidgetArea(w.painel_modelo) == D.RightDockWidgetArea
    assert w.painel_propriedades.geometry().bottom() <= w.painel_modelo.geometry().top() + 1
    assert abs(w.painel_propriedades.width() - 264) <= 16 and abs(w.painel_modelo.width() - 264) <= 16  # Windows soma moldura
    assert w.painel_propriedades.minimumWidth() >= 240 and w.painel_modelo.minimumWidth() >= 240
    assert w.dockWidgetArea(w.painel_modelo) != D.LeftDockWidgetArea
    w.close()


def test_grupo_fechado_continua_fechado_ao_trocar_de_ficha(qapp):
    p = PainelPropriedades()
    g1 = Grupo("Dimensions", (Linha("x", "1"),), "pset")  # grupos prioritarios nascem abertos (F1-S04b-B2)
    g2 = Grupo("Other", (Linha("y", "2"),), "pset")
    p.definir_ficha(Ficha("1", "n", "IfcWall", "Paredes", (g1, g2)))
    m = p.arvore_view.model()
    p.arvore_view.collapse(m.index(1, 0))  # fecha B
    p.definir_ficha(Ficha("2", "n", "IfcWall", "Paredes", (g2, g1)))  # B passa para a linha 0 (antes aberta)
    assert not p.arvore_view.isExpanded(m.index(0, 0)) and p.arvore_view.isExpanded(m.index(1, 0))
