# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N5d: cobertura adicional de integracao e bordas (sem alteracao de comportamento).

Cobre:
1. Integracao em MainWindow com IFC sintetico (escada sem geometria, lance e peca agregada no
   lance, e parede) + carga do 3D simulada: valida ligacao `modelo_ifc_pronto` e `partes=` em
   MainWindow, propagacao de categoria Escadas oculta para lance e peca no 3D, e limpeza do
   mapa de partes ao fechar.
2. Caso IFC2X3 com `IfcRelNests` (`IsDecomposedBy`) em que um filho aninhado tambem e elemento
   da arvore: o pai escolhido para os netos nao depende da ordem do conjunto (`f_guid in guids_set`).
3. GUID desconhecido em `mapa_partes`, `menu` e `pedir_menu` sem alvos nao quebram.
"""
import time
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.guid
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import PainelModelo
from openbim_app.main_window import MainWindow
from openbim_app.visibilidade_controle import ControladorVisibilidade, mapa_partes


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _criar_ifc_escada_e_parede(caminho):
    f = api.run("project.create_file", version="IFC4")
    proj = api.run("root.create_entity", f, ifc_class="IfcProject", name="Casa")
    terreno = api.run("root.create_entity", f, ifc_class="IfcSite", name="Terreno")
    predio = api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Predio")
    pav = api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Terreo")
    api.run("aggregate.assign_object", f, products=[terreno], relating_object=proj)
    api.run("aggregate.assign_object", f, products=[predio], relating_object=terreno)
    api.run("aggregate.assign_object", f, products=[pav], relating_object=predio)

    escada = api.run("root.create_entity", f, ifc_class="IfcStair", name="Escada 1")
    lance = api.run("root.create_entity", f, ifc_class="IfcStairFlight", name="Lance 1")
    peca = api.run("root.create_entity", f, ifc_class="IfcMember", name="Degrau 1")
    parede = api.run("root.create_entity", f, ifc_class="IfcWall", name="Parede 1")

    api.run("spatial.assign_container", f, products=[escada, parede], relating_structure=pav)
    api.run("aggregate.assign_object", f, products=[lance], relating_object=escada)
    api.run("aggregate.assign_object", f, products=[peca], relating_object=lance)

    f.write(str(caminho))
    return escada.GlobalId, lance.GlobalId, peca.GlobalId, parede.GlobalId


def test_mainwindow_escada_oculta_partes_no_3d_e_limpa_ao_fechar(qapp, tmp_path, monkeypatch):
    ifc_path = tmp_path / "escada_partes.ifc"
    escada_g, lance_g, peca_g, parede_g = _criar_ifc_escada_e_parede(ifc_path)

    w = MainWindow()
    w.show_error_dialogs = False
    try:
        def abrir_simulado(caminho, resumo=""):
            w.viewport_3d._caixas = {lance_g: None, peca_g: None, parede_g: None}
            w.viewport_3d.carga_terminou.emit(SimpleNamespace(estado="concluido"))

        monkeypatch.setattr(w.viewport_3d, "abrir_ifc", abrir_simulado)

        erro = w.open_ifc(str(ifc_path))
        assert erro is None

        limite = time.monotonic() + 5.0
        while w.controle_visibilidade.vis is None and time.monotonic() < limite:
            qapp.processEvents()
            time.sleep(0.01)

        assert w.controle_visibilidade.vis is not None
        assert w.controle_visibilidade._partes == {lance_g: escada_g, peca_g: escada_g}

        w.controle_visibilidade.vis.ocultar_categoria("IfcStair")
        w.controle_visibilidade.aplicar()

        ocultos = set(w.viewport_3d._guids_ocultos)
        assert {lance_g, peca_g} <= ocultos
        assert parede_g not in ocultos
    finally:
        w.close()

    assert w.controle_visibilidade._partes == {}
    assert w.controle_visibilidade.vis is None


def test_mapa_partes_ifc2x3_rel_nests_respeita_elemento_da_arvore_aninhado():
    f = ifcopenshell.file(schema="IFC2X3")
    pai = f.create_entity("IfcElementAssembly", GlobalId=ifcopenshell.guid.new(), Name="Pai")
    filho_arvore = f.create_entity("IfcElementAssembly", GlobalId=ifcopenshell.guid.new(), Name="Filho")
    neto = f.create_entity("IfcMember", GlobalId=ifcopenshell.guid.new(), Name="Neto")

    f.create_entity(
        "IfcRelNests",
        GlobalId=ifcopenshell.guid.new(),
        RelatingObject=pai,
        RelatedObjects=[filho_arvore],
    )
    f.create_entity(
        "IfcRelNests",
        GlobalId=ifcopenshell.guid.new(),
        RelatingObject=filho_arvore,
        RelatedObjects=[neto],
    )

    mapa_1 = mapa_partes(f, [pai.GlobalId, filho_arvore.GlobalId])
    mapa_2 = mapa_partes(f, [filho_arvore.GlobalId, pai.GlobalId])
    esperado = {neto.GlobalId: filho_arvore.GlobalId}
    assert mapa_1 == esperado
    assert mapa_2 == esperado
    assert filho_arvore.GlobalId not in mapa_1


def test_guid_desconhecido_e_pedir_menu_sem_alvos_nao_quebram(qapp):
    f = api.run("project.create_file", version="IFC4")
    api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    assert mapa_partes(f, ["nao-existe"]) == {}

    p = PainelModelo()
    raiz = No(
        "projeto", "Casa", None, None, 1,
        (No("pavimento", "T", None, None, 1,
            (No("categoria", "IfcWall", None, "IfcWall", 1,
                (No("elemento", "Parede", "w1", "IfcWall", 1),)),)),),
    )
    p.definir_arvore(raiz)

    class VpFalso:
        def definir_ocultos(self, _g):
            pass

        def definir_transparencias(self, _t):
            pass

    ctrl = ControladorVisibilidade(p, VpFalso())
    ctrl.definir_modelo({"w1": ("Parede", "IfcWall")}, {"w1"})
    exibidos = []
    ctrl._exibir = lambda m, pos: exibidos.append((m, pos))

    menu_vazio = ctrl.menu(["nao-existe"])
    assert menu_vazio.actions() == []

    ctrl.pedir_menu((), None)
    ctrl.pedir_menu(("nao-existe",), None)
    assert exibidos == []
    p.close()
