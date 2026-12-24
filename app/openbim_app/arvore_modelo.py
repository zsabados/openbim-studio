# SPDX-License-Identifier: AGPL-3.0-or-later
"""Arvore do modelo (projeto > terreno > edificio > pavimento > categoria > elemento).

Modulo puro: le um `ifcopenshell.file`, sem Qt e sem obimcore. Indexa as relacoes
uma vez so (custo linear) e nunca altera o modelo.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from openbim_app.desenho2d import eh_desenho

_ESPACIAIS = ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey")
_TIPO_ESPACIAL = {"IfcSite": "terreno", "IfcBuilding": "edificio", "IfcBuildingStorey": "pavimento"}


@dataclass(frozen=True)
class No:
    tipo: str  # projeto|terreno|edificio|pavimento|sem_pavimento|categoria|elemento
    nome: str
    guid: str | None
    classe: str | None
    contagem: int
    filhos: tuple = ()


def _categorias(itens):
    """itens: (classe, nome, guid) -> tuple de categorias ordenadas."""
    por_classe: dict[str, list] = {}
    for classe, nome, guid in itens:
        por_classe.setdefault(classe, []).append((nome, guid))
    return tuple(
        No("categoria", c, None, c, len(es),
           tuple(No("elemento", n, g, c, 1) for n, g in sorted(es)))
        for c, es in sorted(por_classe.items()))


def construir_arvore(modelo) -> No:
    projetos = modelo.by_type("IfcProject")
    if not projetos:
        return No("projeto", "Sem nome", None, None, 0)
    projeto = projetos[0]

    pai, filhos_de, conteiner = {}, {}, {}
    for r in modelo.by_type("IfcRelAggregates"):
        for f in r.RelatedObjects or ():
            pai[f.id()] = r.RelatingObject
            filhos_de.setdefault(r.RelatingObject.id(), []).append(f)
    for r in modelo.by_type("IfcRelContainedInSpatialStructure"):
        for e in r.RelatedElements or ():
            conteiner[e.id()] = r.RelatingStructure

    por_pav: dict = {}  # id do pavimento (ou None) -> [(classe, nome, guid)]
    vistos = set()
    for p in modelo.by_type("IfcProduct"):
        classe = p.is_a()
        if classe in _ESPACIAIS or classe == "IfcGrid" or p.is_a("IfcOpeningElement") or p.GlobalId in vistos:
            continue
        mae = pai.get(p.id())
        if mae is not None and mae.is_a() not in _ESPACIAIS:
            continue  # parte agregada a elemento
        if classe == "IfcAnnotation" and (p.ObjectType == "DRAWING" or eh_desenho(p)):
            continue  # vista de planta e desenho 2D nao sao pecas do modelo
        vistos.add(p.GlobalId)
        c, passos = conteiner.get(p.id()) or mae, 0  # IfcSpace agregado ao pavimento nao tem conteiner
        while c is not None and not c.is_a("IfcBuildingStorey") and passos < 50:
            c, passos = pai.get(c.id()), passos + 1
        if c is not None and not c.is_a("IfcBuildingStorey"):
            c = None
        por_pav.setdefault(c.id() if c is not None else None, []).append((classe, p.Name or classe, p.GlobalId))

    def ordem(o):
        if o.is_a("IfcBuildingStorey"):
            return (o.Elevation is None, o.Elevation or 0.0, o.Name or "")
        return (False, 0.0, o.Name or "")

    def espaciais(obj):
        nos = []
        for f in sorted((f for f in filhos_de.get(obj.id(), ()) if f.is_a() in _TIPO_ESPACIAL), key=ordem):
            tipo = _TIPO_ESPACIAL[f.is_a()]
            if tipo == "pavimento":
                filhos = _categorias(por_pav.pop(f.id(), ()))
            else:
                filhos = tuple(espaciais(f))
            nos.append(No(tipo, f.Name or "Sem nome", f.GlobalId, None, sum(x.contagem for x in filhos), filhos))
        return nos

    filhos = espaciais(projeto)
    soltos = [i for itens in por_pav.values() for i in itens]  # sem pavimento ou pavimento fora do projeto
    if soltos:
        cats = _categorias(soltos)
        filhos.append(No("sem_pavimento", "Sem pavimento", None, None, len(soltos), cats))
    return No("projeto", projeto.Name or "Sem nome", projeto.GlobalId, None, sum(x.contagem for x in filhos), tuple(filhos))


def filtrar_classes(raiz: No, classes, manter_vazios: bool = False) -> No:
    """manter_vazios: pavimento que ja nao tinha elemento nenhum antes do filtro continua (contagem 0)."""
    if classes is None or not guids_do_no(raiz):
        return raiz  # modelo sem nenhum elemento: a estrutura espacial vazia fica visivel

    def f(no):
        if no.tipo == "elemento":
            return no if no.classe in classes else None
        fs = tuple(x for x in map(f, no.filhos) if x is not None)
        if not fs and manter_vazios and no.tipo == "pavimento" and no.contagem == 0:
            return no
        return replace(no, filhos=fs, contagem=sum(x.contagem for x in fs)) if fs else None

    return f(raiz) or replace(raiz, filhos=(), contagem=0)


def editar_arvore(raiz: No, apagados, nomes) -> No:
    """Tira os elementos apagados e troca nomes por GUID, sem reler o modelo (contagens refeitas)."""
    if not apagados and not nomes:
        return raiz

    def f(no):
        if no.tipo == "elemento":
            if no.guid in apagados:
                return None
            return replace(no, nome=nomes[no.guid]) if no.guid in nomes else no
        fs = tuple(x for x in map(f, no.filhos) if x is not None)
        if not fs and no.tipo in ("categoria", "sem_pavimento"):
            return None  # categoria esvaziada some; a estrutura espacial fica
        return replace(no, nome=nomes.get(no.guid, no.nome), filhos=fs, contagem=sum(x.contagem for x in fs))

    return f(raiz)


def guids_do_no(no: No) -> tuple:
    """GlobalIds dos elementos sob `no`, na ordem da arvore, sem repetir."""
    vistos: dict = {}

    def anda(n):
        if n.tipo == "elemento":
            vistos.setdefault(n.guid)
        for x in n.filhos:
            anda(x)

    anda(no)
    return tuple(vistos)
