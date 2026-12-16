# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor de Apagar e Renomear (spec F2-S01 §4.5 e §4.6). Sem Qt. `ModeloOcupado` sobe para a tela."""
from collections import Counter, namedtuple

import ifcopenshell.api.feature
import ifcopenshell.api.root
import ifcopenshell.ifcopenshell_wrapper as W
import ifcopenshell.util.element

from openbim_app import paredes
from openbim_app.nomes_classes import NOMES_CLASSES_PT, nome_classe_pt


class NomeInvalido(ValueError):
    """Nome vazio, longo demais ou item que não existe."""


ResultadoApagar = namedtuple("ResultadoApagar", "resumo contagem_por_classe recusados")


def _por_guid(arquivo, guid):
    try:
        return arquivo.by_guid(guid)
    except RuntimeError:
        return None


def apagaveis(arquivo, guids):
    """(alvos, recusados) em GlobalId: só IfcElement que não seja vão ou saliência."""
    alvos, recusados = [], []
    for g in dict.fromkeys(guids):
        e = _por_guid(arquivo, g)
        pode = e is not None and e.is_a("IfcElement") and not e.is_a("IfcFeatureElement")
        (alvos if pode else recusados).append(g)
    return alvos, recusados


def _cascata(e, feitas):  # filhas e preenchimentos antes da mãe; `feitas` = {GlobalId: classe}, na ordem de apagar
    vistos = set()

    def descer(x):
        if x.GlobalId in vistos:
            return
        vistos.add(x.GlobalId)
        for rel in x.IsDecomposedBy:
            for parte in rel.RelatedObjects:
                descer(parte)
        for rel in getattr(x, "HasOpenings", ()):
            for cheio in rel.RelatedOpeningElement.HasFillings:
                descer(cheio.RelatedBuildingElement)
        feitas.setdefault(x.GlobalId, x.is_a())

    for x in e:
        descer(x)


def _anexos(p):  # a peça e o que o remove_product leva junto: vão, saliência e porta
    yield p
    yield from (r.RelatedOpeningElement for r in getattr(p, "HasOpenings", ()))
    yield from (r.RelatedFeatureElement for r in getattr(p, "HasProjections", ()))
    yield from (r.RelatingPort for r in getattr(p, "HasPorts", ()))  # IFC2X3
    yield from (o for r in getattr(p, "IsNestedBy", ()) for o in r.RelatedObjects if o.is_a("IfcDistributionPort"))


def _quebrada(arquivo, rel):  # atributo obrigatório nulo ou lista vazia
    atributos = W.schema_by_name(arquivo.schema_identifier).declaration_by_name(rel.is_a()).all_attributes()
    return any(rel[n] in (None, ()) and not a.optional() for n, a in enumerate(atributos))


def _limpar_relacoes(arquivo, ids):  # remove_product deixa classificação, revestimento etc. com lista vazia ou alvo nulo
    for i in ids:
        try:
            rel = arquivo.by_id(i)
        except RuntimeError:
            continue
        if _quebrada(arquivo, rel):
            dono = rel.OwnerHistory
            arquivo.remove(rel)
            if dono:
                ifcopenshell.util.element.remove_deep2(arquivo, dono)


def _apagar_grupos_vazios(arquivo, grupos):  # só IFC2X3 (IsGroupedBy é [1:1]); sobe em grupo dentro de grupo
    relacoes = []
    while grupos:
        g = _por_guid(arquivo, grupos.pop())
        if g is None or g.IsGroupedBy:
            continue
        inversos = [r for r in arquivo.get_inverse(g) if r.is_a("IfcRelationship")]
        grupos += [r.RelatingGroup.GlobalId for r in inversos if r.is_a("IfcRelAssignsToGroup") and r.RelatingGroup]
        relacoes += [r.id() for r in inversos if not _quebrada(arquivo, r)]
        ifcopenshell.api.root.remove_product(arquivo, product=g)
    return relacoes


def rotulo_apagar(contagem):
    """'Apagar 1 parede e 2 portas' a partir de {classe IFC: n}; ordem da tabela, classe fora dela no fim."""
    por_nome = Counter()
    for c, n in contagem.items():
        por_nome[nome_classe_pt(c)] += n
    ordem = list(dict.fromkeys(NOMES_CLASSES_PT.values()))
    itens = []
    for nome in sorted(por_nome, key=lambda x: ordem.index(x) if x in ordem else len(ordem)):
        n, nome = por_nome[nome], nome.lower()
        if n == 1:  # singular: ões -> ão, senão tira o s final (Mobiliário e Outros ficam como a tabela traz)
            nome = nome[:-3] + "ão" if nome.endswith("ões") else nome.removesuffix("s")
        itens.append(f"{n} {nome}")
    return "Apagar " + (", ".join(itens[:-1]) + " e " if len(itens) > 1 else "") + itens[-1]


def _remover(a, feitas):  # apaga o que a _cascata juntou, sem transação própria
    inversos = {r for g in feitas for x in _anexos(a.by_guid(g)) for r in a.get_inverse(x) if r.is_a("IfcRelationship")}
    relacoes = [r.id() for r in inversos if not _quebrada(a, r)]  # a que já veio quebrada não é nossa
    grupos = [r.RelatingGroup.GlobalId for r in inversos if r.is_a("IfcRelAssignsToGroup") and r.RelatingGroup]
    for g in feitas:
        peca = _por_guid(a, g)
        if peca is None:
            continue
        for rel in getattr(peca, "HasProjections", ()):
            ifcopenshell.api.feature.remove_feature(a, feature=rel.RelatedFeatureElement)
        ifcopenshell.api.root.remove_product(a, product=peca)
    if a.schema == "IFC2X3":
        relacoes += _apagar_grupos_vazios(a, grupos)
    _limpar_relacoes(a, sorted(set(relacoes)))


def apagar(sessao, historico, guids):
    with sessao.escrever(espera=0.2) as esc:
        a = esc.arquivo
        alvos, recusados = apagaveis(a, guids)
        if not alvos:
            return ResultadoApagar(None, {}, recusados)
        feitas = {}
        _cascata([a.by_guid(g) for g in alvos], feitas)
        contagem = Counter(c for g, c in feitas.items() if not a.by_guid(g).is_a("IfcFeatureElement"))
        with historico.transacao(esc, rotulo=rotulo_apagar(contagem) if contagem else None) as t:
            for i, g, _ in paredes.registros(t.lado):  # o registro de topo da parede apagada sai no mesmo passo; id lixo fica
                if g in feitas:
                    t.lado.apagar("paredes", i)
            from openbim_app import estrutura
            estrutura.limpar_vinculos(t.lado, list(feitas))
            _remover(a, feitas)
    return ResultadoApagar(t.resumo, dict(contagem), recusados)


def renomear(sessao, historico, guid, nome):
    nome = nome.strip()
    if not 0 < len(nome) <= 255:
        raise NomeInvalido("o nome precisa ter de 1 a 255 caracteres")
    with sessao.escrever(espera=0.2) as esc:
        e = _por_guid(esc.arquivo, guid)
        if e is None:
            raise NomeInvalido("item não encontrado no modelo")
        if e.Name == nome:
            return None
        if e.is_a("IfcBuildingStorey") and any(s.Name == nome for s in esc.arquivo.by_type("IfcBuildingStorey") if s != e):
            raise NomeInvalido("já existe outro nível com esse nome")
        with historico.transacao(esc, rotulo=f"Renomear {e.Name}" if e.Name else None) as t:
            antigo, e.Name = e.Name, nome  # sem attribute.edit_attributes: ele também reescreve PredefinedType e ObjectType
            if e.is_a("IfcBuildingStorey"):
                from openbim_app import niveis
                niveis.seguir_nome(esc.arquivo, e, antigo, nome)
    return t.resumo
