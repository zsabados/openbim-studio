# SPDX-License-Identifier: AGPL-3.0-or-later
"""Apoio do oraculo F1-S03-N1: montagem de modelos sinteticos e percorredor independente. Faz parte do oraculo: nao editar na implementacao."""
from __future__ import annotations

import dataclasses
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ifcopenshell = pytest.importorskip("ifcopenshell")
import ifcopenshell.guid  # noqa: E402

APP = Path(__file__).resolve().parent.parent / "app"
ESQUEMAS = ["IFC2X3", "IFC4"]
ESPACIAIS = ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey")




def _m():
    import importlib

    return importlib.import_module("openbim_app.arvore_modelo")



# ---------------------------------------------------------------- montagem do modelo
def novo(esquema, nome="Casa Teste"):
    f = ifcopenshell.file(schema=esquema)  # criacao direta: no IFC2X3 a API exige OwnerHistory/usuario
    return f, f.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name=nome)


def ent(f, classe, nome=None, guid=None):
    return f.create_entity(classe, GlobalId=guid or ifcopenshell.guid.new(), Name=nome)


def agrega(f, pai, filho):
    f.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=pai, RelatedObjects=[filho])


def contem(f, estrutura, prod):
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatingStructure=estrutura,
                    RelatedElements=[prod])


def pav(f, edif, nome, cota):
    p = ent(f, "IfcBuildingStorey", nome)
    p.Elevation = cota
    agrega(f, edif, p)
    return p


def modelo_completo(esquema):
    f, proj = novo(esquema)
    tb = ent(f, "IfcSite", "Terreno B")  # criados/ligados fora de ordem
    ta = ent(f, "IfcSite", "Terreno A")
    agrega(f, proj, tb), agrega(f, proj, ta)
    b2, b1 = ent(f, "IfcBuilding", "Bloco 2"), ent(f, "IfcBuilding", "Bloco 1")
    ub = ent(f, "IfcBuilding", "Unico")
    agrega(f, tb, ub)
    agrega(f, ta, b2), agrega(f, ta, b1)
    pav(f, b2, "Bloco2 Terreo", 0.0)
    cob, ter = pav(f, b1, "Cobertura", 6.0), pav(f, b1, "Terreo", 0.0)
    sz, sub = pav(f, b1, "Sem cota Z", None), pav(f, b1, "Subsolo", -3.0)
    sa, vaz = pav(f, b1, "Sem cota A", None), pav(f, b1, "Vazio", 3.0)
    btr = pav(f, ub, "B Terreo", 0.0)
    pb, pa = ent(f, "IfcWall", "Parede B"), ent(f, "IfcWall", "Parede A")
    anon = ent(f, "IfcWall")
    sala = ent(f, "IfcSpace", "Sala")
    agrega(f, ter, sala)
    na_sala = ent(f, "IfcWall", "Parede na sala")
    for e in (pb, pa, anon, ent(f, "IfcDoor", "Porta 1"), ent(f, "IfcAnnotation", "Cota"), ent(f, "IfcOpeningElement", "Vao")):
        contem(f, ter, e)
    contem(f, sala, na_sala)
    agrega(f, pa, ent(f, "IfcBuildingElementPart", "Parte sem conteiner"))
    p2 = ent(f, "IfcBuildingElementPart", "Parte com conteiner")
    agrega(f, pb, p2), contem(f, ter, p2)
    contem(f, cob, ent(f, "IfcSlab", "Laje"))
    contem(f, sub, ent(f, "IfcColumn", "Pilar"))
    contem(f, btr, ent(f, "IfcDoor", "Porta B"))
    ent(f, "IfcWall", "Solta")  # sem conteiner
    ent(f, "IfcOpeningElement", "Vao solto")
    solta = ent(f, "IfcSpace", "Sala solta")  # sem pavimento
    contem(f, solta, ent(f, "IfcWall", "Parede em sala solta"))
    assert sz and sa and vaz
    return f


# ---------------------------------------------------------------- arvore esperada e ajudantes
def N(tipo, nome, contagem, *filhos, classe=None):
    return (tipo, nome, classe, contagem, tuple(filhos))


def E(classe, nome):
    return N("elemento", nome, 1, classe=classe)


def C(classe, *elementos):
    return N("categoria", classe, len(elementos), *[E(classe, n) for n in elementos], classe=classe)


def resumo(no):
    return (no.tipo, no.nome, no.classe, no.contagem, tuple(resumo(x) for x in no.filhos))


ESPERADO_TERREO = N("pavimento", "Terreo", 7, C("IfcAnnotation", "Cota"), C("IfcDoor", "Porta 1"), C("IfcSpace", "Sala"),
                    C("IfcWall", "IfcWall", "Parede A", "Parede B", "Parede na sala"))
ESPERADO_TERRENOS = (
    N("terreno", "Terreno A", 9,
      N("edificio", "Bloco 1", 9,
        N("pavimento", "Subsolo", 1, C("IfcColumn", "Pilar")),
        ESPERADO_TERREO,
        N("pavimento", "Vazio", 0),
        N("pavimento", "Cobertura", 1, C("IfcSlab", "Laje")),
        N("pavimento", "Sem cota A", 0),
        N("pavimento", "Sem cota Z", 0)),
      N("edificio", "Bloco 2", 0, N("pavimento", "Bloco2 Terreo", 0))),
    N("terreno", "Terreno B", 1, N("edificio", "Unico", 1, N("pavimento", "B Terreo", 1, C("IfcDoor", "Porta B")))),
)
ESPERADO_SEM_PAV = N("sem_pavimento", "Sem pavimento", 3, C("IfcSpace", "Sala solta"), C("IfcWall", "Parede em sala solta", "Solta"))


def divide(raiz):
    sem = [x for x in raiz.filhos if x.tipo == "sem_pavimento"]
    return tuple(resumo(x) for x in raiz.filhos if x.tipo != "sem_pavimento"), [resumo(x) for x in sem]


def percorre(no):
    yield no
    for x in no.filhos:
        yield from percorre(x)


def elementos(no):
    return [x for x in percorre(no) if x.tipo == "elemento"]


def confere_contagens(raiz):
    for n in percorre(raiz):
        assert n.contagem == (1 if n.tipo == "elemento" else len(elementos(n))), (n.tipo, n.nome)
        assert isinstance(n.filhos, tuple)


def sha(f, caminho):
    f.write(str(caminho))
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()
