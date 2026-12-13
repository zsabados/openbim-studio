# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo extra F2-S03-C5b: apagar nível + mexer em OUTRO nível no mesmo OK (achado ALTA da revisão; motor C5b0 ignora apagados nas checagens).
3 níveis (Térreo 0, Meio 1500, Cobertura 3000); a parede do Meio vai ao destino escolhido; Ctrl+Z desfaz tudo num passo."""
import ifcopenshell.api
import numpy
import pytest
from PySide6.QtWidgets import QDialog

from test_f2_s03_c2_oraculo import casa, mover, novo  # noqa: F401
from test_f2_s03_c5a2_oraculo import COBERTURA, NOME, COTA, cotas, digitar, qapp  # noqa: F401
from test_f2_s03_c5b_oraculo import apagar_linha, mundo, nome_do_nivel, painel, parede

MEIO = 1  # linhas de cima para baixo: Cobertura, Meio, Térreo


def com_meio():
    f = casa()
    meio = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Meio")
    meio.Elevation = 1500.0
    ifcopenshell.api.run("geometry.edit_object_placement", f, product=meio, matrix=numpy.array(
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 1500.0], [0, 0, 0, 1]]), is_si=False)
    ifcopenshell.api.run("aggregate.assign_object", f, products=[meio], relating_object=f.by_type("IfcBuilding")[0])
    w = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWall", name="P")
    ifcopenshell.api.run("geometry.edit_object_placement", f, product=w, matrix=numpy.array(
        [[1, 0, 0, 1000.0], [0, 1, 0, 2000.0], [0, 0, 1, 700.0], [0, 0, 0, 1]]))
    ifcopenshell.api.run("spatial.assign_container", f, products=[w], relating_structure=meio)
    return f


@pytest.mark.parametrize("edicao,finais", [
    ((COTA, "500"), {"Térreo": 0.0, "Cobertura": 500.0}),
    ((COTA, "1500"), {"Térreo": 0.0, "Cobertura": 1500.0}),  # assume o lugar do apagado
    ((NOME, "Meio"), {"Térreo": 0.0, "Meio": 3000.0}),  # assume o nome do apagado
], ids=["cota_500", "cota_1500", "renomear_meio"])
def test_apagar_e_mexer_em_outro(novo, qapp, edicao, finais):
    m = novo(com_meio())
    antes = mundo(parede(m))
    d, c, ch = painel(m, destino="Térreo")
    apagar_linha(d, MEIO)
    digitar(d, COBERTURA, *edicao)
    d.btn_ok.click()
    assert c.avisos == [] and d.result() == QDialog.DialogCode.Accepted and ch == [("Meio", 1, [edicao[1] if edicao[0] == NOME else "Cobertura", "Térreo"])]
    assert cotas(m) == finais and nome_do_nivel(parede(m)) == "Térreo" and numpy.allclose(mundo(parede(m)), antes)
    mover(m, True)  # Ctrl+Z: um passo só
    assert cotas(m) == {"Térreo": 0.0, "Meio": 1500.0, "Cobertura": 3000.0} and nome_do_nivel(parede(m)) == "Meio"
    assert numpy.allclose(mundo(parede(m)), antes) and not m.h.pode_desfazer
