# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mapeamento de classes IFC para nomes legiveis em portugues."""
from __future__ import annotations

NOMES_CLASSES_PT: dict[str, str] = {
    "IfcWall": "Paredes", "IfcWallStandardCase": "Paredes", "IfcDoor": "Portas",
    "IfcWindow": "Janelas", "IfcSlab": "Lajes", "IfcColumn": "Pilares",
    "IfcBeam": "Vigas", "IfcRoof": "Coberturas", "IfcFurnishingElement": "Mobiliário",
    "IfcFurniture": "Mobiliário", "IfcStair": "Escadas", "IfcStairFlight": "Escadas",
    "IfcRailing": "Guarda-corpos", "IfcSpace": "Espaços",
    "IfcAnnotation": "Anotações", "IfcBuildingElementProxy": "Outros",
}


def nome_classe_pt(classe: str | None) -> str:
    """Devolve o nome em portugues da classe IFC, ou a propria classe se desconhecida."""
    return NOMES_CLASSES_PT.get(classe, classe) if classe else ""
