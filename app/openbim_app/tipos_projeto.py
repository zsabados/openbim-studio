# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tipos do projeto: listar, duplicar e renomear (spec F2-S10 §7). Sem Qt."""
from collections import Counter, namedtuple

import ifcopenshell.util.element as UE

from openbim_app import edicao, esquadrias as ES, paredes as PA, pisos as PI, rodapes_tipos as RT

TipoProjeto = namedtuple("TipoProjeto", "guid classe nome usos")


class TipoInvalido(ValueError):
    """Tipo inexistente ou nome recusado."""


def _entidades(f):  # classe -> tipos, na ordem da lista
    return {"parede": f.by_type("IfcWallType"),
            **{c: [f.by_guid(t.guid) for t in ES.listar_tipos(f, c)] for c in ("porta", "janela")},
            "piso": PI._tipos(f, PI.PISO), "forro": PI._tipos(f, PI.FORRO), "rodape": RT._tipos(f),
            "pilar": f.by_type("IfcColumnType"), "viga": f.by_type("IfcBeamType")}


def listar(arquivo):
    usos = Counter()
    for r in arquivo.by_type("IfcRelDefinesByType"):
        usos[r.RelatingType.id()] += len(r.RelatedObjects)
    return [p for classe, tipos in _entidades(arquivo).items()
            for p in sorted((TipoProjeto(t.GlobalId, classe, t.Name or "", usos[t.id()]) for t in tipos),
                            key=lambda p: (p.nome, p.guid))]


def _achar(f, guid):  # (tipo, nomes já usados pelos outros da mesma classe)
    for tipos in _entidades(f).values():
        for t in tipos:
            if t.GlobalId == guid:
                return t, {(x.Name or "").strip() for x in tipos if x != t}
    raise TipoInvalido("tipo inexistente")


def _copiar_material(f, m):  # os editores de tipo regravam conjunto e perfil no lugar; IfcMaterial é dividido
    if m.is_a("IfcMaterialLayerSet"):
        novo = UE.copy(f, m)
        novo.MaterialLayers = [UE.copy(f, c) for c in m.MaterialLayers]
    elif m.is_a("IfcMaterialProfileSet"):
        novo = UE.copy(f, m)
        itens = [UE.copy(f, p) for p in m.MaterialProfiles]
        for p in itens:
            p.Profile = p.Profile and UE.copy_deep(f, p.Profile)
        novo.MaterialProfiles = itens
    else:
        return m
    return novo


def _nomear(m, velho, novo):  # conjunto e perfis com o nome do tipo acompanham
    if m.is_a("IfcMaterialLayerSet"):
        if m.LayerSetName == velho:
            m.LayerSetName = novo
    elif m.is_a("IfcMaterialProfileSet"):
        for x in (m, *m.MaterialProfiles):
            if x.Name == velho:
                x.Name = novo


def _materiais(tp):
    return [r for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]


def duplicar(sessao, historico, guid):
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        tp, outros = _achar(f, guid)
        usados = outros | {(tp.Name or "").strip()}
        nome, n = "", 0
        while not nome or nome in usados:
            n += 1
            fim = " (cópia)" if n == 1 else f" (cópia {n})"
            nome = (tp.Name or "").strip()[:255 - len(fim)] + fim
        fora = [*edicao._EXCLUIR_UNIDADES, "IfcOwnerHistory", "IfcGeometricRepresentationContext"]
        with historico.transacao(esc, rotulo="Duplicar tipo"):
            novo = UE.copy(f, tp)
            novo.Name = nome
            if tp.HasPropertySets:
                novo.HasPropertySets = [UE.copy_deep(f, p, exclude=fora) for p in tp.HasPropertySets]
            for r in _materiais(tp):
                m = _copiar_material(f, r.RelatingMaterial)
                _nomear(m, tp.Name, nome)
                PA._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[novo], RelatingMaterial=m)
            return novo.GlobalId


def renomear(sessao, historico, guid, nome):
    """Peça com o nome do tipo acompanha; nome dado pelo usuário fica. None se não mudou."""
    if not isinstance(nome, str) or not nome.strip().isprintable() or not 1 <= len(nome.strip()) <= 255:
        raise TipoInvalido("nome vazio, longo ou inválido")
    nome = nome.strip()
    with sessao.escrever(espera=0.2) as esc:
        tp, outros = _achar(esc.arquivo, guid)
        if nome == tp.Name:
            return None
        if nome in outros:
            raise TipoInvalido("nome repetido")
        with historico.transacao(esc, rotulo="Renomear tipo") as t:
            for r in _materiais(tp):
                m = r.RelatingMaterial  # conjunto dividido com outro tipo não muda de nome
                if len(r.RelatedObjects) == 1 and sum(x.is_a("IfcRelAssociatesMaterial") for x in esc.arquivo.get_inverse(m)) == 1:
                    _nomear(m, tp.Name, nome)
            velho, tp.Name = tp.Name, nome
            PA.seguir_nome_do_tipo(esc.arquivo, tp, velho)
    return t.resumo
