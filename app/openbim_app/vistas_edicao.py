# SPDX-License-Identifier: AGPL-3.0-or-later
"""Duplicar e apagar vista, no IFC e no `.obim` (ADR-003 §8 e §18). Sem Qt."""
import ifcopenshell.guid
import ifcopenshell.util.element as UE

from openbim_app import obim_zip
from openbim_app import vistas_ifc as V


def _subjacencia(historico, esc, origem, destino=None):
    """Chave de `origem` copiada para `destino`; sem destino, apagada. Passo à parte: a coleção não entra no desfazer."""
    with historico.transacao(esc, desfazivel=False) as t:
        atual = t.lado.obter("subjacencia", "atual")
        if destino is None:
            del atual[origem]
        else:
            atual[destino] = atual[origem]
        t.lado.alterar("subjacencia", "atual", atual)


def _copiar(f, gid):
    a, v = f.by_guid(gid), V.ler_vista(f, gid)
    usados = {x["nome"] for x in V.listar_vistas(f)}
    n = 2
    while (nome := f"{a.Name or 'Vista'} ({n})") in usados:
        n += 1
    # anotação, grupo, documento e pset novos; posição, volume e psets passam a ser cópia dos da origem
    novo = V.criar_vista(f, nome, v["tipo"], v["escala"] or "1:100")
    b = f.by_guid(novo)
    for attr, fora in (("ObjectPlacement", "IfcObjectPlacement"), ("Representation", "IfcRepresentationContext")):
        antigo, origem = getattr(b, attr), getattr(a, attr)
        setattr(b, attr, None if origem is None else UE.copy_deep(f, origem, exclude=[fora]))
        UE.remove_deep2(f, antigo)
    for rel in list(b.IsDefinedBy):
        if rel.is_a("IfcRelDefinesByProperties"):
            ps = rel.RelatingPropertyDefinition
            f.remove(rel)
            UE.remove_deep2(f, ps)
    for rel in list(a.IsDefinedBy):
        if not rel.is_a("IfcRelDefinesByProperties"):
            continue
        origem = rel.RelatingPropertyDefinition
        # só os psets da vista; TopHeight é reservado e não se grava (ADR-003 §18)
        if origem.Name in ("EPset_Drawing", "OBIM_View") and (props := [p for p in origem.HasProperties if p.Name != "TopHeight"]):
            ps = UE.copy(f, origem)
            ps.HasProperties = [UE.copy(f, p) for p in props]
            f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(),
                            RelatedObjects=[b], RelatingPropertyDefinition=ps, **V._kw(f))
    for rel in a.ContainedInStructure:
        f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                        RelatedElements=[b], RelatingStructure=rel.RelatingStructure, **V._kw(f))
    return novo


def duplicar_vista(sessao, historico, gid):
    """GlobalId da cópia: mesmos ajustes, sem prancha e sem desenho 2D."""
    with sessao.escrever(espera=0.2) as esc:
        V.ler_vista(esc.arquivo, gid)  # recusa antes de abrir o passo
        with historico.transacao(esc, rotulo="Duplicar vista") as t:
            novo = _copiar(t.ifc, gid)
            tem = gid in (t.lado.obter("subjacencia", "atual") or {})
        if tem:
            _subjacencia(historico, esc, gid, novo)
    return novo


def apagar_completo(sessao, historico, gid):
    with sessao.escrever(espera=0.2) as esc:
        V.ler_vista(esc.arquivo, gid)
        with historico.transacao(esc, rotulo="Apagar vista") as t:
            V.apagar_vista(t.ifc, gid)
            obim_zip.apagar_vista(t.lado, gid)
            tem = gid in (t.lado.obter("subjacencia", "atual") or {})
        if tem:
            _subjacencia(historico, esc, gid)
