# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-IFC2X3-C2: menu Arquivo > Exportar cópia em IFC 2x3 (offscreen)."""
from __future__ import annotations

import ifcopenshell
import ifcopenshell.guid
from PySide6.QtWidgets import QFileDialog

from test_f1_s08_c6a2_oraculo_a import _aguardar, _criar_ifc_com_parede
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _janela_c6b


def test_exportar_copia_avisos_agrupados_e_erro(tmp_path, monkeypatch):
    ifc, *_ = _criar_ifc_com_parede(tmp_path / "p")
    f = ifcopenshell.open(ifc)
    novos = [f.create_entity(c, GlobalId=ifcopenshell.guid.new(), PredefinedType=t)
             for c, t in (("IfcDoor", "DOOR"), ("IfcDoor", "DOOR"), ("IfcWindow", "WINDOW"))]
    novos.append(f.create_entity("IfcFurniture", GlobalId=ifcopenshell.guid.new()))
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                    RelatingStructure=f.by_type("IfcBuildingStorey")[0], RelatedElements=novos)
    f.write(str(ifc))
    destino = [tmp_path / "Casa.v2"]
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, ifc)
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(destino[0]), ""))
        w.action_export_2x3.trigger()
        assert not w.action_export_2x3.isEnabled()
        assert _aguardar(lambda: not w._exportando_2x3, timeout=60.0)
        copia = tmp_path / "Casa.v2.ifc"
        assert ifcopenshell.open(copia).schema == "IFC2X3"
        assert not copia.with_suffix(".obim").exists()
        texto = w._caixa_2x3.text()
        assert "portas, janelas e vãos retirado (3)" in texto and "IfcDoor retirado" not in texto
        assert "IfcFurniture virou IfcFurnishingElement" in texto
        destino[0] = ifc  # por cima do projeto aberto: recusa
        w.action_export_2x3.trigger()
        assert _aguardar(lambda: not w._exportando_2x3, timeout=60.0)
        assert "projeto aberto" in w.last_error and w.action_export_2x3.isEnabled()
        assert ifcopenshell.open(ifc).schema == "IFC4"
