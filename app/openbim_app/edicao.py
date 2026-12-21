# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor de Apagar, Renomear e Mover (spec F2-S01 §4.5 e §4.6, F2-V2D §7.4). Sem Qt. `ModeloOcupado` sobe para a tela."""
import math
import numbers
from collections import Counter, namedtuple

import ifcopenshell.api.feature
import ifcopenshell.api.root
import ifcopenshell.ifcopenshell_wrapper as W
import ifcopenshell.util.element

from openbim_app import paredes
from openbim_app.nomes_classes import NOMES_CLASSES_PT, nome_classe_pt


class NomeInvalido(ValueError):
    """Nome vazio, longo demais ou item que não existe."""


class MoverInvalido(ValueError):
    """Classe que não move, alvo inexistente, posição em grade ou vetor/lista inválidos."""


ResultadoApagar = namedtuple("ResultadoApagar", "resumo contagem_por_classe recusados soltos", defaults=((),))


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
    objs = {}

    def descer(x):
        if x.GlobalId in vistos:
            return
        vistos.add(x.GlobalId)
        objs[x.GlobalId] = x
        for rel in x.IsDecomposedBy:
            for parte in rel.RelatedObjects:
                descer(parte)
        for rel in getattr(x, "HasOpenings", ()):
            op = rel.RelatedOpeningElement
            fills = []
            for cheio in op.HasFillings:
                descer(cheio.RelatedBuildingElement)
                fills.append(cheio.RelatedBuildingElement.GlobalId)
            if fills and all(fg in feitas for fg in fills):
                feitas.setdefault(op.GlobalId, op.is_a())
        feitas.setdefault(x.GlobalId, x.is_a())

    for x in e:
        descer(x)
    # Fecha vão exclusivo de porta/janela apagada (F2-S07)
    for g in list(feitas):
        if feitas[g] in ("IfcDoor", "IfcDoorStandardCase", "IfcWindow", "IfcWindowStandardCase"):
            el = objs.get(g)
            if el is None:
                continue
            for rel in getattr(el, "FillsVoids", ()) or ():
                op = rel.RelatingOpeningElement
                if op is None:
                    continue
                fills = [r.RelatedBuildingElement.GlobalId for r in getattr(op, "HasFillings", ()) or () if r.RelatedBuildingElement]
                if fills and all(fg in feitas for fg in fills):
                    feitas.setdefault(op.GlobalId, op.is_a())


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


def previa_apagar(sessao, guids):
    """(contagem {classe: n}, tem_pavimento) do que `apagar` levaria, sem mexer no modelo.
    tem_pavimento: a lista traz um pavimento/espaço (o nível fica, o conteúdo some) e pede confirmação."""
    with sessao.ler() as a:
        alvos, recusados = apagaveis(a, guids)
        tem = any((e := _por_guid(a, g)) is not None and e.is_a("IfcSpatialStructureElement") for g in recusados)
        feitas = {}
        _cascata([a.by_guid(g) for g in alvos], feitas)
        return dict(Counter(c for g, c in feitas.items() if not a.by_guid(g).is_a("IfcFeatureElement"))), tem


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
            from openbim_app import estrutura, pisos
            estrutura.limpar_vinculos(t.lado, list(feitas))
            pisos.limpar_vinculos(t.lado, list(feitas))
            _remover(a, feitas)
            soltos = pisos.seguir_paredes(a, t.lado, list(feitas))
    return ResultadoApagar(t.resumo, dict(contagem), recusados, tuple(soltos))


def mover(sessao, historico, guids, vetor):  # §7.4: parede, pilar e viga no mesmo passo "Mover"; outra classe recusa
    v = _metros(vetor)
    if not isinstance(guids, (list, tuple)) or any(not isinstance(g, str) for g in guids):
        raise MoverInvalido("guids inválido")
    gs = list(dict.fromkeys(guids))
    if not gs or not any(v):
        return None
    from openbim_app import esquadrias, estrutura, niveis, pisos
    from openbim_app.transacao import HistoricoQuebrado
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        muros, pecas, lajes, esqs = [], [], [], []
        for g in gs:
            e = _por_guid(f, g)
            if e is None:
                raise MoverInvalido("item não encontrado no modelo")
            if e.is_a("IfcWall"):
                muros.append(g)
            elif e.is_a("IfcColumn") or e.is_a("IfcBeam"):
                pecas.append(g)
            elif e.is_a() in ("IfcSlab", "IfcSlabStandardCase"):
                lajes.append(g)
            elif e.is_a() in ("IfcDoor", "IfcDoorStandardCase", "IfcWindow", "IfcWindowStandardCase"):
                esqs.append(g)
            else:
                raise MoverInvalido("esta peça não se move: só parede, pilar, viga, piso, porta e janela")
        try:
            k = paredes._k(f)
            if muros:
                paredes._checar_mover(f, muros, v)
            if pecas:
                estrutura._checar_mover(f, pecas, "peça")
            if lajes:
                pisos._checar_mover(f, lajes, v, historico)
            esqs_soltas = []  # [(op_guid, ux*ds*k, uy*ds*k)]
            if esqs:
                m_set = set(muros)
                por_parede = {}
                for g in esqs:
                    mot, d = esquadrias._analisar(f, g)
                    if d is not None and d[3].GlobalId in m_set:
                        continue  # acompanha a parede hospedeira
                    if mot is not None:
                        raise esquadrias.EsquadriaInvalida(f"esquadria travada: {mot}")
                    por_parede.setdefault(d[3].GlobalId, []).append(d)
                for itens_w in por_parede.values():
                    w, base = itens_w[0][3], itens_w[0][4]
                    ux, uy = esquadrias._eixo_mundo_parede(base)
                    ds = v[0] * ux + v[1] * uy
                    if abs(ds) <= 1e-9:
                        continue
                    ign = tuple(d[2].GlobalId for d in itens_w)
                    novos_int = []
                    for d in itens_w:
                        pos1 = (d[5] + d[6]) / 2.0 + ds
                        larg1, alt1, peit1 = d[6] - d[5], d[8], d[7]
                        esquadrias._checar_limites_e_vaos(f, w, base, pos1, larg1, alt1, peit1,
                                                          ignorar_ops=ign, outros_novos=novos_int)
                        novos_int.append((pos1 - larg1 / 2.0, pos1 + larg1 / 2.0))
                        esqs_soltas.append((d[2].GlobalId, ux * ds * k, uy * ds * k))
            livres = muros + pecas + lajes
            if not livres and not esqs_soltas:
                return None
            with historico.transacao(esc, rotulo="Mover") as t:
                if livres:
                    niveis._mover(f, livres, tuple(c * k for c in v))
                for op_g, dx_u, dy_u in esqs_soltas:
                    niveis._mover(f, [op_g], (dx_u, dy_u, 0.0))
                if lajes:
                    pisos._pos_mover(t.lado, lajes, muros, v)
                if muros:
                    pisos.seguir_paredes(f, t.lado, muros, ignorar=lajes)
        except (paredes.ParedeInvalida, estrutura.EstruturaInvalida, pisos.PisoInvalido, esquadrias.EsquadriaInvalida, HistoricoQuebrado):
            raise
        except Exception as e:  # noqa: BLE001  grade, posição 2D, arquivo estragado
            raise MoverInvalido("não foi possível mover") from e
    return t.resumo


def _metros(vetor):  # (dx, dy, dz) em m; dz != 0, fora de 1e6 m ou não número não move
    try:
        ok = isinstance(vetor, (list, tuple)) and len(vetor) == 3 and all(
            isinstance(c, numbers.Real) and not isinstance(c, bool) and math.isfinite(c) for c in vetor)
    except OverflowError:
        ok = False
    if not ok:
        raise MoverInvalido("vetor inválido")
    v = [float(c) for c in vetor]
    if v[2] != 0 or any(abs(c) > 1e6 for c in v):
        raise MoverInvalido("vetor fora de 1e6 m ou com dz")
    return v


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
