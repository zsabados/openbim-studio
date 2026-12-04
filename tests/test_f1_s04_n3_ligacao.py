# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S04-N3: ligacao selecao -> ficha -> painel (escrito pelo lider)."""
from __future__ import annotations

import ifcopenshell.api as api
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_painel import PainelModelo
from openbim_app.main_window import MainWindow
from openbim_app.propriedades_ligacao import LIMITE_COMBINAR, ControladorPropriedades
from openbim_app.propriedades_painel import PainelPropriedades


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _modelo(n=2):
    f = api.run("project.create_file", version="IFC4")
    p = api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    api.run("unit.assign_unit", f)
    st = api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Terreo")
    api.run("aggregate.assign_object", f, products=[st], relating_object=p)
    es = []
    for i in range(n):
        w = api.run("root.create_entity", f, ifc_class="IfcWall", name=f"Parede {i + 1}")
        api.run("spatial.assign_container", f, products=[w], relating_structure=st)
        es.append(w.GlobalId)
    return f, es


def _montar():
    painel = PainelPropriedades()
    ctrl = ControladorPropriedades(painel)
    return painel, ctrl


def test_sem_modelo_ou_sem_selecao_fica_vazio(qapp):
    painel, ctrl = _montar()
    ctrl.selecao_mudou(("qualquer",))  # sem modelo: nao quebra
    assert painel._pilha.currentWidget() is painel.lbl_vazio
    f, es = _modelo()
    ctrl.definir_modelo(f)
    ctrl.selecao_mudou(())
    assert painel._pilha.currentWidget() is painel.lbl_vazio


def test_um_elemento_mostra_a_ficha(qapp):
    painel, ctrl = _montar()
    f, es = _modelo()
    ctrl.definir_modelo(f)
    ctrl.selecao_mudou((es[0],))
    assert painel.lbl_titulo.text() == "Parede 1"
    assert painel._pilha.currentWidget() is painel.arvore_view


def test_varios_elementos_combinam(qapp):
    painel, ctrl = _montar()
    f, es = _modelo()
    ctrl.definir_modelo(f)
    ctrl.selecao_mudou(tuple(es))
    assert painel.lbl_titulo.text() == "2 selecionados"
    assert painel.lbl_subtitulo.text() == "Paredes"


def test_acima_do_limite_mostra_so_contagem_por_classe(qapp):
    painel, ctrl = _montar()
    f, es = _modelo(LIMITE_COMBINAR + 5)
    ctrl.definir_modelo(f)
    ctrl.selecao_mudou(tuple(es))
    assert painel.lbl_titulo.text() == f"{LIMITE_COMBINAR + 5} selecionados"
    m = painel.arvore_view.model()
    assert m.rowCount() == 1 and m.index(0, 0).data().startswith("Por classe")
    assert (m.index(0, 0, m.index(0, 0)).data(), m.index(0, 1, m.index(0, 0)).data()) == ("Paredes", str(LIMITE_COMBINAR + 5))


def test_guid_inexistente_nao_derruba(qapp):
    painel, ctrl = _montar()
    f, es = _modelo()
    ctrl.definir_modelo(f)
    ctrl.selecao_mudou(("0000000000000000000000",))
    assert painel._pilha.currentWidget() is painel.lbl_vazio
    ctrl.selecao_mudou((es[0], "0000000000000000000000"))  # ignora o que nao existe
    assert painel.lbl_titulo.text() == "Parede 1"


def test_trocar_ou_tirar_o_modelo_esvazia(qapp):
    painel, ctrl = _montar()
    f, es = _modelo()
    ctrl.definir_modelo(f)
    ctrl.selecao_mudou((es[0],))
    ctrl.definir_modelo(None)
    assert painel._pilha.currentWidget() is painel.lbl_vazio
    ctrl.selecao_mudou((es[0],))  # sem modelo de novo
    assert painel._pilha.currentWidget() is painel.lbl_vazio


def test_janela_tem_painel_a_direita_e_liga_a_selecao(qapp):
    w = MainWindow()
    w.show_error_dialogs = False
    assert w.dockWidgetArea(w.painel_propriedades) == Qt.DockWidgetArea.RightDockWidgetArea
    f, es = _modelo()
    w.painel_modelo.modelo_ifc_pronto.emit(f)
    w.viewport_3d.selecao_mudou.emit((es[0],))
    assert w.painel_propriedades.lbl_titulo.text() == "Parede 1"
    w.painel_modelo.limpar()  # limpar o modelo esvazia o painel
    assert w.painel_propriedades._pilha.currentWidget() is w.painel_propriedades.lbl_vazio
    w.close()


def test_carga_real_abre_o_ifc_uma_vez_e_entrega_o_modelo(qapp):
    p = PainelModelo()
    recebidos = []
    p.modelo_ifc_pronto.connect(recebidos.append)
    p.carregar_arquivo("tests/amostras/casa-simples.ifc")
    for _ in range(100):
        if recebidos:
            break
        QTest.qWait(50)
    assert len(recebidos) == 1
    assert len(recebidos[0].by_type("IfcWall")) == 4
    assert not p.esta_vazio()
