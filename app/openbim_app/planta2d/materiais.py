# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leitura de materiais de pecas IFC em funcao pura (sem Qt)."""
from __future__ import annotations

import ifcopenshell.util.unit


def _material_direto(ent):
    for rel in getattr(ent, "HasAssociations", ()) or ():
        if rel.is_a("IfcRelAssociatesMaterial"):
            return rel.RelatingMaterial
    return None


def _material_da_peca(peca):
    # Instancia prevalece sobre tipo porque Usage (sentido e deslocamento) fica na peca.
    mat = _material_direto(peca)
    if mat is not None:
        return mat
    # IFC4 guarda a relacao com o tipo em IsTypedBy; IFC2X3 em IsDefinedBy.
    for rel in (*(getattr(peca, "IsTypedBy", ()) or ()), *(getattr(peca, "IsDefinedBy", ()) or ())):
        if rel.is_a("IfcRelDefinesByType") and rel.RelatingType is not None:
            mat = _material_direto(rel.RelatingType)
            if mat is not None:
                return mat
    return None


def _extrair_camadas(ls, escala, inverter, deslocamento):
    itens = []
    for layer in getattr(ls, "MaterialLayers", ()) or ():
        m = getattr(layer, "Material", None)
        nome_m = (getattr(m, "Name", None) or "") if m else ""
        esp_raw = getattr(layer, "LayerThickness", None)
        esp = float(esp_raw) * escala if esp_raw is not None else None
        cat_m = getattr(m, "Category", None) if m else None
        itens.append((nome_m, esp, cat_m))
    # Categoria vem da camada mais espessa, independente da inversao.
    cat = max(itens, key=lambda c: c[1] if c[1] is not None else -1.0)[2] if itens else None
    camadas = [(n, e) for n, e, _ in itens]
    if inverter:
        camadas.reverse()
    nome = getattr(ls, "LayerSetName", None) or (camadas[0][0] if camadas else "")
    return (nome, cat, camadas, deslocamento)


def _extrair_perfis(ps):
    camadas = []
    cat = None
    for mp in getattr(ps, "MaterialProfiles", ()) or ():
        m = getattr(mp, "Material", None)
        nome_m = (getattr(m, "Name", None) or "") if m else ""
        camadas.append((nome_m, None))
        if cat is None and m is not None:
            cat = getattr(m, "Category", None)
    nome = getattr(ps, "Name", None) or (camadas[0][0] if camadas else "")
    return (nome, cat, camadas, None)


def _interpretar(mat, escala):
    if mat is None:
        return None
    if mat.is_a("IfcMaterialLayerSetUsage"):
        ls = getattr(mat, "ForLayerSet", None)
        if ls is None:
            return None
        off = getattr(mat, "OffsetFromReferenceLine", None)
        desl = float(off) * escala if off is not None else None
        inv = getattr(mat, "DirectionSense", "POSITIVE") == "NEGATIVE"
        return _extrair_camadas(ls, escala, inv, desl)
    if mat.is_a("IfcMaterialLayerSet"):
        return _extrair_camadas(mat, escala, False, None)
    if mat.is_a("IfcMaterialProfileSetUsage"):
        ps = getattr(mat, "ForProfileSet", None)
        return _extrair_perfis(ps) if ps is not None else None
    if mat.is_a("IfcMaterialProfileSet"):
        return _extrair_perfis(mat)
    if mat.is_a("IfcMaterial"):
        nome = getattr(mat, "Name", None) or ""
        return (nome, getattr(mat, "Category", None), [(nome, None)], None)
    return None


def materiais_das_pecas(ifc, guids=None):
    escala = float(ifcopenshell.util.unit.calculate_unit_scale(ifc))
    if guids is None:
        pecas = ifc.by_type("IfcProduct")
    else:
        pecas = []
        for g in guids:
            try:
                p = ifc.by_guid(g)
            except Exception:
                p = None
            if p is not None:
                pecas.append(p)
    return {p.GlobalId: _interpretar(_material_da_peca(p), escala) for p in pecas}
