# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-FIX-PORTAO: quantidade complexa nao derruba a ficha; painel estreito; paineis reabrem pelo menu Vista."""
import os

import ifcopenshell
import ifcopenshell.api
import pytest

from PySide6.QtWidgets import QApplication

from openbim_app.propriedades_modelo import _ler_qtos
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  fixture autouse: config isolada

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_APP = QApplication.instance() or QApplication([])


def _elemento_com_qto_complexa():
    f = ifcopenshell.api.run("project.create_file")
    ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject")
    w = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name="P")
    comp = f.create_entity("IfcPhysicalComplexQuantity", Name="Cx", Discrimination="D",
                           HasQuantities=[f.create_entity("IfcQuantityLength", Name="L", LengthValue=1.5)])
    qto = f.create_entity("IfcElementQuantity", GlobalId=ifcopenshell.guid.new(), Name="Qto_X", Quantities=[comp])
    f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[w], RelatingPropertyDefinition=qto)
    return f, w


def test_quantidade_complexa_nao_levanta():
    f, w = _elemento_com_qto_complexa()  # f vivo: sem ele o elemento aponta para memoria liberada
    r = _ler_qtos(w)
    assert isinstance(r, dict)


def test_leitura_normal_continua_verbosa():
    f = ifcopenshell.api.run("project.create_file")
    ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject")
    w = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name="P")
    q = ifcopenshell.api.run("pset.add_qto", f, product=w, name="Qto_WallBaseQuantities")
    ifcopenshell.api.run("pset.edit_qto", f, qto=q, properties={"Length": 2.0})
    r = _ler_qtos(w)
    assert r["Qto_WallBaseQuantities"]["Length"]["value"] == 2.0


def test_painel_com_nome_longo_nao_impoe_largura():
    from openbim_app.propriedades_painel import PainelPropriedades
    p = PainelPropriedades()
    antes = p.minimumSizeHint().width()
    p.lbl_subtitulo.setText("x" * 200 + ":" + "y" * 200)
    p.lbl_titulo.setText("z" * 200)
    assert p.minimumSizeHint().width() <= max(antes, 400)


def test_paineis_reabrem_pelo_menu_vista(tmp_path, monkeypatch):
    # janela isolada (config temporaria, sem dialogo de 1a execucao) e fechada no fim: nada vaza
    from test_f1_s08_c6b1_oraculo import _janela_c6b
    with _janela_c6b(tmp_path, monkeypatch) as (j, _avisos):
        _verifica_menu_vista(j)


def _verifica_menu_vista(j):
    j.show()
    menu = next(a.menu() for a in j.menuBar().actions() if "ista" in a.text())
    for painel in (j.painel_propriedades, j.painel_modelo):
        assert painel.toggleViewAction() in menu.actions()
        painel.close()
        assert not painel.isVisible()
        painel.toggleViewAction().trigger()
        assert painel.isVisible()
