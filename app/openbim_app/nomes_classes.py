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
    "IfcFlowTerminal": "Pontos hidráulicos", "IfcSanitaryTerminal": "Louças sanitárias",
    "IfcPipeSegment": "Tubulações", "IfcPipeFitting": "Conexões hidráulicas",
    "IfcCovering": "Revestimentos", "IfcCurtainWall": "Paredes cortina",
    "IfcFooting": "Fundações", "IfcRamp": "Rampas",
    "IfcPlate": "Placas", "IfcMember": "Perfis",
}

NOMES_CAMADAS_PT: dict[str, str] = {
    **NOMES_CLASSES_PT,
    "IfcDistributionPort": "Conexões",
}


def nome_classe_pt(classe: str | None) -> str:
    """Devolve o nome em portugues da classe IFC, ou a propria classe se desconhecida."""
    return NOMES_CLASSES_PT.get(classe, classe) if classe else ""


def nome_camada_pt(classe: str | None) -> str:
    """Devolve o nome em portugues para camadas sem alterar chaves esperadas no filtro da arvore."""
    return NOMES_CAMADAS_PT.get(classe, classe) if classe else ""
