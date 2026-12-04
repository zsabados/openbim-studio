# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S04-N4: conferencia da ficha contra leitura crua do IFC, por fora do motor (escrito pelo lider).

Sorteia 10 elementos (semente fixa) de um modelo misto e compara cada propriedade e quantidade
da ficha com o que se le andando nas relacoes IFC cruas (IsDefinedBy, IsTypedBy, HasPropertySets).
"""
from __future__ import annotations

import random

import ifcopenshell.api as api

from openbim_app.propriedades_modelo import ficha_propriedades


def _fmt(v):
    if isinstance(v, bool):
        return "Sim" if v else "Não"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else f"{v:.4f}".rstrip("0").rstrip(".").replace(".", ",")
    return str(v)


def _modelo():
    f = api.run("project.create_file", version="IFC4")
    p = api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    api.run("unit.assign_unit", f)
    st = api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="T")
    api.run("aggregate.assign_object", f, products=[st], relating_object=p)
    tipos = [api.run("root.create_entity", f, ifc_class="IfcWallType", name=f"TP{i}") for i in range(3)]
    for i, t in enumerate(tipos):
        ps = api.run("pset.add_pset", f, product=t, name="Pset_WallCommon")
        api.run("pset.edit_pset", f, pset=ps, properties={"Reference": f"REF{i}", "FireRating": f"EI{i}0", "IsExternal": i % 2 == 0})
    guids = []
    for i in range(60):
        classe = ("IfcWall", "IfcDoor", "IfcSlab")[i % 3]
        e = api.run("root.create_entity", f, ifc_class=classe, name=f"E{i}")
        api.run("spatial.assign_container", f, products=[e], relating_structure=st)
        if classe == "IfcWall" and i % 2 == 0:
            api.run("type.assign_type", f, related_objects=[e], relating_type=tipos[i % 3])
        props = {"Marca": f"M{i}", "Ordem": i, "Carga": i * 1.25, "Ativo": i % 4 == 0}
        if i % 5 == 0:
            props["FireRating"] = "EI120"  # o do elemento vale sobre o do tipo
        ps = api.run("pset.add_pset", f, product=e, name="Pset_WallCommon" if classe == "IfcWall" else "Pset_Proprio")
        api.run("pset.edit_pset", f, pset=ps, properties=props)
        q = api.run("pset.add_qto", f, product=e, name="Qto_Teste")
        api.run("pset.edit_qto", f, qto=q, properties={"Length": 2.0 + i, "Area": 0.5 * i})
        guids.append(e.GlobalId)
    return f, guids


def _esperado(e):
    """(pset|qto, nome) -> texto, lendo as relacoes cruas; elemento vale sobre tipo."""
    out = {}
    for t in (e.IsTypedBy or ()):
        for ps in (t.RelatingType.HasPropertySets or ()):
            for p in ps.HasProperties:
                out[(ps.Name, p.Name)] = _fmt(p.NominalValue.wrappedValue)
    for r in (e.IsDefinedBy or ()):
        d = r.RelatingPropertyDefinition if r.is_a("IfcRelDefinesByProperties") else None
        if d is None:
            continue
        if d.is_a("IfcPropertySet"):
            for p in d.HasProperties:
                out[(d.Name, p.Name)] = _fmt(p.NominalValue.wrappedValue)
        elif d.is_a("IfcElementQuantity"):
            for q in d.Quantities:
                v = getattr(q, "LengthValue", None) or getattr(q, "AreaValue", None) or 0.0
                out[(d.Name, q.Name)] = f"{_fmt(float(v))} " + ("m" if q.is_a("IfcQuantityLength") else "m²")
    return out


def test_dez_elementos_sorteados_batem_com_a_leitura_crua():
    f, guids = _modelo()
    sorteio = random.Random(20261204).sample(guids, 10)
    for g in sorteio:
        e = f.by_guid(g)
        ficha = ficha_propriedades(f, g)
        assert ficha is not None and ficha.nome == e.Name
        obtido = {}
        for gr in ficha.grupos:
            if gr.categoria in ("pset", "qto"):
                for ln in gr.linhas:
                    obtido[(gr.nome, ln.nome)] = f"{ln.valor} {ln.unidade}".strip()
        esperado = _esperado(e)
        assert esperado, "conferencia vazia nao prova nada"
        assert obtido == esperado, f"{e.Name} ({e.is_a()}): diferencas {set(obtido.items()) ^ set(esperado.items())}"


def test_tipos_sorteados_trazem_contagem_correta():
    f, guids = _modelo()
    for t in f.by_type("IfcWallType"):
        usos = [e for e in f.by_type("IfcWall") if e.IsTypedBy and e.IsTypedBy[0].RelatingType == t]
        if usos:
            assert ficha_propriedades(f, usos[0].GlobalId).tipo_contagem == len(usos)
