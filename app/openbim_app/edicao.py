# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor de Apagar, Renomear e Mover (spec F2-S01 §4.5 e §4.6, F2-V2D §7.4). Sem Qt. `ModeloOcupado` sobe para a tela."""
import math
import numbers
from collections import Counter, namedtuple
from contextlib import contextmanager

import ifcopenshell.api.feature
import ifcopenshell.api.root
import ifcopenshell.guid
import ifcopenshell.ifcopenshell_wrapper as W
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement

from openbim_app import juncoes, paredes, vistas_ifc as V
from openbim_app.estado_projeto import EstadoProjetoInvalido, codificar_guid_id as _cod
from openbim_app.nomes_classes import NOMES_CLASSES_PT, nome_classe_pt
from openbim_app.transacao import HistoricoQuebrado


class NomeInvalido(ValueError):
    """Nome vazio, longo demais ou item que não existe."""


class MoverInvalido(ValueError):
    """Classe que não move, alvo inexistente, posição em grade ou vetor/lista inválidos."""


class EdicaoInvalida(ValueError):
    """Operação de edição ou alvo recusado pelo motor."""


ResultadoApagar = namedtuple("ResultadoApagar", "resumo contagem_por_classe recusados soltos", defaults=((),))
ResultadoCopiar = namedtuple("ResultadoCopiar", "resumo mapa")
_PSETS_INTERNOS = frozenset({"OBIM_Esquadria", "Pset_ColumnCommon", "Pset_BeamCommon"})


def _por_guid(arquivo, guid):
    try:
        return arquivo.by_guid(guid)
    except (RuntimeError, TypeError, ValueError):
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
    from openbim_app import rodapes  # tardio: edicao não puxa estrutura ao importar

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
        for rel in getattr(x, "HasCoverings", ()):
            for c in rel.RelatedCoverings:
                if rodapes._eh(c):
                    descer(c)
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
                UE.remove_deep2(arquivo, dono)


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
        hospedeiras = {
            r.RelatingBuildingElement.GlobalId
            for g in feitas
            if (e := _por_guid(a, g)) is not None and e.is_a("IfcOpeningElement")
            for r in getattr(e, "VoidsElements", ()) or ()
            if r.RelatingBuildingElement is not None
        }
        contagem = Counter(c for g, c in feitas.items() if not a.by_guid(g).is_a("IfcFeatureElement"))
        juntas = juncoes.vizinhas(a, feitas) - feitas.keys()
        with historico.transacao(esc, rotulo=rotulo_apagar(contagem) if contagem else None) as t:
            for g in feitas:
                if (i := _cod_seguro(g)) is not None and t.lado.obter("juncoes", i) is not None:
                    t.lado.apagar("juncoes", i)
            for i, g, _ in paredes.registros(t.lado):  # o registro de topo da parede apagada sai no mesmo passo; id lixo fica
                if g in feitas:
                    t.lado.apagar("paredes", i)
            from openbim_app import estrutura, pisos
            estrutura.limpar_vinculos(t.lado, list(feitas))
            pisos.limpar_vinculos(t.lado, list(feitas))
            _remover(a, feitas)
            if juntas:
                juncoes.resolver(a, t.lado, juntas, tinham=juntas)
            soltos = pisos.seguir_paredes(a, t.lado, list(feitas.keys() | hospedeiras))
    return ResultadoApagar(t.resumo, dict(contagem), recusados, tuple(soltos))


def mover(sessao, historico, guids, vetor, *, desconectar=False):  # §7.4: parede, pilar e viga no mesmo passo "Mover"; outra classe recusa
    if not isinstance(desconectar, bool):
        raise MoverInvalido("desconectar inválido")
    v = _metros(vetor)
    gs = _guids_lista(guids, MoverInvalido)
    if not gs or not any(v):
        return None
    with sessao.escrever(espera=0.2) as esc:
        gravar = _planejar_mover(esc.arquivo, historico, gs, v, desconectar)
        if gravar is None:
            return None
        with _erros_mover(), historico.transacao(esc, rotulo="Mover") as t:
            gravar(t)
    return t.resumo


@contextmanager
def _erros_mover():
    from openbim_app import esquadrias, estrutura, pisos
    try:
        yield
    except (paredes.ParedeInvalida, estrutura.EstruturaInvalida, pisos.PisoInvalido, esquadrias.EsquadriaInvalida, HistoricoQuebrado):
        raise
    except Exception as e:  # noqa: BLE001  grade, posição 2D, arquivo estragado
        raise MoverInvalido("não foi possível mover") from e


def _planejar_mover(f, historico, gs, v, desconectar):
    """Valida o movimento para os lados; devolve quem grava (dentro da transação `t`) ou None se nada anda."""
    from openbim_app import esquadrias, estrutura, niveis, pisos, rodapes
    gs = rodapes.fora_da_selecao(f, gs, MoverInvalido)
    forros = [g for g in gs if (e := _por_guid(f, g)) is not None and pisos._eh(e, pisos.FORRO)]  # forro só se move
    muros, pilares, vigas, lajes, esqs = _classificar(
        f, [g for g in gs if g not in forros], MoverInvalido, "esta peça não se move: só parede, pilar, viga, piso, forro, porta e janela")
    lajes += forros
    pecas = pilares + vigas
    with _erros_mover():
        k = paredes._k(f)
        if muros:
            paredes._checar_mover(f, muros, v)
        if pecas:
            estrutura._checar_mover(f, pecas, "peça")
        if lajes:
            pisos._checar_mover(f, lajes, v, None if desconectar else historico)
        esticar = planejar_esticar(f, historico._lat, muros, v, set(esqs)) if muros and not desconectar else []
        esticadas = [p[0] for p in esticar]
        esqs_soltas = []  # [(op_guid, ux*ds*k, uy*ds*k)]
        if esqs:
            m_set = set(muros) | set(esticadas)  # a da esticada já vai no plano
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
        juntas = juncoes.afetar(f, muros + esticadas)

    def gravar(t):
        if livres:
            niveis._mover(f, livres, tuple(c * k for c in v))
        for op_g, dx_u, dy_u in esqs_soltas:
            niveis._mover(f, [op_g], (dx_u, dy_u, 0.0))
        for g, nova, tp_w, abs_ed in esticar:
            _regravar_parede(f, f.by_guid(g), nova, tp_w, abs_ed, esquadrias)
        if juntas:
            juncoes.resolver(f, t.lado, juntas)
        if desconectar:
            if lajes:
                pisos.limpar_vinculos(t.lado, lajes)
            if muros:
                m_set, l_set = set(muros), set(lajes)
                for col in (pisos.PISO.colecao, pisos.FORRO.colecao):
                    for i, g, r in pisos.registros(t.lado, col):
                        if g not in l_set and pisos._reg_ok(r) and not r["solto"] and (set(r["paredes"]) & m_set):
                            t.lado.alterar(col, i, {**r, "solto": True})
        else:
            if lajes:
                pisos._pos_mover(t.lado, lajes, muros, v)
            if muros:
                pisos.seguir_paredes(f, t.lado, muros + esticadas, ignorar=lajes)
        if desconectar or not muros:  # o rodapé é da parede: segue mesmo com piso e forro soltos
            rodapes.seguir(f, t.lado)

    return gravar


def _num(v, o, exc=EdicaoInvalida):
    try:
        ok = isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:
        ok = False
    if not ok:
        raise exc(f"{o} inválido")
    return float(v)


def _pt2(p, o, lim=1e6, exc=EdicaoInvalida):
    if not isinstance(p, (list, tuple)) or len(p) != 2:
        raise exc(f"{o} inválido")
    x, y = _num(p[0], o, exc), _num(p[1], o, exc)
    if abs(x) > lim or abs(y) > lim:
        raise exc(f"{o} fora de {lim:g} m")
    return (x, y)


def _guids_lista(guids, exc=EdicaoInvalida):
    if not isinstance(guids, (list, tuple)) or any(not isinstance(g, str) for g in guids):
        raise exc("guids inválido")
    return list(dict.fromkeys(guids))


def _classificar(f, gs, exc=EdicaoInvalida, msg="peça não suportada"):
    muros, pilares, vigas, lajes, esqs = [], [], [], [], []
    for g in gs:
        e = _por_guid(f, g)
        if e is None:
            raise exc("item não encontrado no modelo")
        if e.is_a("IfcWall"):
            muros.append(g)
        elif e.is_a("IfcColumn"):
            pilares.append(g)
        elif e.is_a("IfcBeam"):
            vigas.append(g)
        elif e.is_a() in ("IfcSlab", "IfcSlabStandardCase"):
            lajes.append(g)
        elif e.is_a() in ("IfcDoor", "IfcDoorStandardCase", "IfcWindow", "IfcWindowStandardCase"):
            esqs.append(g)
        else:
            raise exc(msg)
    return muros, pilares, vigas, lajes, esqs


def _ler_aberturas_parede(f, w, esquadrias):
    aberturas = []
    for rel in getattr(w, "HasOpenings", ()) or ():
        op = rel.RelatedOpeningElement
        if op is None:
            raise paredes.ParedeInvalida("parede com abertura inválida")
        fills = list(getattr(op, "HasFillings", ()) or ())
        if not fills:
            raise paredes.ParedeInvalida("parede com abertura vazia")
        if len(fills) > 1:
            raise paredes.ParedeInvalida("parede com abertura compartilhada")
        el = fills[0].RelatedBuildingElement
        if el is None:
            raise paredes.ParedeInvalida("parede com abertura vazia")
        mot_e, d_e = esquadrias._analisar(f, el.GlobalId)
        if mot_e is not None:
            raise paredes.ParedeInvalida(f"abertura travada: {mot_e}")
        aberturas.append(d_e)
    return aberturas


def _ler_parede(f, wg, esquadrias):
    mot, geo = paredes._analisar(f, wg, permitir_abertura=True)
    if mot is not None:
        raise paredes.ParedeInvalida(f"parede travada: {mot}")
    if geo.tipo is None:
        raise paredes.ParedeInvalida("parede sem tipo")
    tp = paredes._ent(f, geo.tipo, "IfcWallType", "tipo")
    paredes._camadas(f, tp)
    return geo, tp, _ler_aberturas_parede(f, f.by_guid(wg), esquadrias)


def _ler_piso(f, g, k, pisos):
    mot, geo = pisos._analisar(f, g)
    if mot is not None:
        raise pisos.PisoInvalido(f"piso travado: {mot}")
    if geo.tipo is None:
        raise pisos.PisoInvalido("piso sem tipo")
    tp = pisos._ent(f, geo.tipo, "IfcSlabType", "tipo")
    pisos._camadas_tp(f, tp, k)
    return geo, tp


def _regravar_parede(f, w, geo_nova, tp, aberturas, esquadrias):
    if not aberturas:
        paredes._regravar(f, w, geo_nova, tp)
        return
    pl_id = w.ObjectPlacement.id()
    velhos_w = [x.id() for x in (w.ObjectPlacement, w.Representation) if x is not None]
    mats_w = [r for r in w.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
    base_velha = paredes._base_parede(f, w)[1]
    paredes._gravar(f, w, geo_nova, tp)
    for r in mats_w:
        if len(r.RelatedObjects) > 1:
            r.RelatedObjects = [x for x in r.RelatedObjects if x != w]
        else:
            UE.remove_deep2(f, r)
    mot_nova, base_nova = paredes._base_parede(f, w)
    if mot_nova is not None:
        raise paredes.ParedeInvalida(f"parede inválida após edição: {mot_nova}")
    for cat, el, op, pos_m, larg, alt, peit, ab_esq, dob_ini in aberturas:
        esquadrias._regravar_par(f, el, op, w, base_nova, cat, pos_m, larg, alt, peit, ab_esq, dob_ini, base_velha)
    try:  # depois dos vãos: só sobram filhos de fora
        velho = f.by_id(pl_id)
    except RuntimeError:  # saiu junto com o último vão: não há filho preso
        velho = None
    paredes._religar_filhos(f, velho, w.ObjectPlacement)
    for eid in velhos_w:
        try:
            e = f.by_id(eid)
        except RuntimeError:
            continue
        if len(f.get_inverse(e)) == 0:
            UE.remove_deep2(f, e)


def _vincular_nivel(f, elem, n):
    if n.ContainsElements:
        r = n.ContainsElements[0]
        r.RelatedElements = (*r.RelatedElements, elem)
    else:
        paredes._rel(f, "IfcRelContainedInSpatialStructure", RelatedElements=[elem], RelatingStructure=n)


_EXCLUIR_UNIDADES = ("IfcUnit", "IfcNamedUnit", "IfcDerivedUnit", "IfcMonetaryUnit")


def _clonar_psets_extras(f, orig, novo):
    for rel in getattr(orig, "IsDefinedBy", ()) or ():
        if not rel.is_a("IfcRelDefinesByProperties"):
            continue
        pd = rel.RelatingPropertyDefinition
        if pd is None or not pd.is_a("IfcPropertySet") or pd.Name in _PSETS_INTERNOS:
            continue
        ps = paredes._rel(
            f, "IfcPropertySet",
            Name=pd.Name,
            Description=pd.Description,
            HasProperties=[UE.copy_deep(f, q, exclude=list(_EXCLUIR_UNIDADES)) for q in (pd.HasProperties or ())],
        )
        paredes._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[novo], RelatingPropertyDefinition=ps)


def _clonar_pset_common(f, orig, novo, pset_nome, lb_padrao, estrutura):
    pss = [
        rel.RelatingPropertyDefinition
        for rel in (getattr(orig, "IsDefinedBy", ()) or ())
        if rel.is_a("IfcRelDefinesByProperties")
        and rel.RelatingPropertyDefinition is not None
        and rel.RelatingPropertyDefinition.is_a("IfcPropertySet")
        and rel.RelatingPropertyDefinition.Name == pset_nome
    ]
    if not pss:
        estrutura._gravar_pset_loadbearing(f, novo, pset_nome, lb_padrao)
        return
    for pd in pss:
        extras = [
            UE.copy_deep(f, q, exclude=list(_EXCLUIR_UNIDADES))
            for q in (pd.HasProperties or ())
            if getattr(q, "Name", None) != "LoadBearing"
        ]
        lb_q = next((q for q in (pd.HasProperties or ()) if getattr(q, "Name", None) == "LoadBearing"), None)
        lb_val = lb_q.NominalValue.wrappedValue if (lb_q and lb_q.NominalValue is not None and lb_q.NominalValue.wrappedValue is not None) else lb_padrao
        props = [*extras, f.createIfcPropertySingleValue("LoadBearing", None, f.createIfcBoolean(bool(lb_val)), None)]
        ps = paredes._rel(f, "IfcPropertySet", Name=pd.Name, Description=pd.Description, HasProperties=props)
        paredes._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[novo], RelatingPropertyDefinition=ps)


def _copiar_predefined(orig, novo):
    if hasattr(orig, "PredefinedType") and orig.PredefinedType is not None:
        novo.PredefinedType = orig.PredefinedType


def _cod_seguro(guid):
    try:
        return _cod(guid)
    except EstadoProjetoInvalido:
        return None


def _clonar_abertura(f, w_alvo, base_alvo, n_w, cat, el_orig, op_orig, pos_m, larg, alt, peit, ab_esq, dob_ini, tp_g, esquadrias):
    op_novo = f.create_entity("IfcOpeningElement", GlobalId=ifcopenshell.guid.new(), Name=op_orig.Name, **V._kw(f))
    esquadrias._gravar_vao(f, op_novo, w_alvo, base_alvo, pos_m, larg, alt, peit)
    paredes._rel(f, "IfcRelVoidsElement", RelatingBuildingElement=w_alvo, RelatedOpeningElement=op_novo)
    el_novo = f.create_entity(el_orig.is_a(), GlobalId=ifcopenshell.guid.new(), Name=el_orig.Name, **V._kw(f))
    esquadrias._gravar_esquadria(f, el_novo, op_novo, cat, base_alvo, larg, alt, ab_esq, dob_ini)
    if f.schema != "IFC2X3" and cat == "porta" and (ab_esq is None or dob_ini is None) and el_orig.OperationType is not None:
        el_novo.OperationType = el_orig.OperationType
    esquadrias._set_pset_inst(f, el_novo, ab_esq, dob_ini)
    paredes._rel(f, "IfcRelFillsElement", RelatingOpeningElement=op_novo, RelatedBuildingElement=el_novo)
    if tp_g is not None:
        paredes._vincular(f, el_novo, f.by_guid(tp_g))
    _vincular_nivel(f, el_novo, n_w)
    _clonar_psets_extras(f, op_orig, op_novo)
    _clonar_psets_extras(f, el_orig, el_novo)
    return el_novo


def _perfil_clone(f, orig, geo, viga, estrutura):
    tp = f.by_guid(geo.tipo) if geo.tipo else None
    mps = None
    if tp is not None:
        try:
            estrutura._ler_secao_tipo(f, tp)
            if viga:
                mps = next((r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")), None) if f.schema == "IFC4" else None
                return tp, mps, estrutura._perfil_viga(f, tp, geo.largura, geo.altura)
            mps, pr = estrutura._perfil_para_instancia(f, tp)
            return tp, mps, pr
        except (estrutura.EstruturaInvalida, KeyError, TypeError, AttributeError, RuntimeError, StopIteration):
            pass
    pr = estrutura._criar_perfil(
        f, orig.Name, "retangular" if viga else geo.forma,
        geo.largura, geo.altura if viga else geo.profundidade, None if viga else geo.diametro,
    )
    return tp, None, pr


def _clonar_lote(f, t_lado, muros_plan, pilares_plan, vigas_plan, lajes_plan, esqs_plan, esquadrias, estrutura, pisos):
    mapa = {}
    for w_orig, geo_novo, tp_w, abs_novas in muros_plan:
        n_w = f.by_guid(geo_novo.nivel)
        w_novo = f.create_entity(w_orig.is_a(), GlobalId=ifcopenshell.guid.new(), Name=w_orig.Name, **V._kw(f))
        _copiar_predefined(w_orig, w_novo)
        paredes._vincular(f, w_novo, tp_w)
        _vincular_nivel(f, w_novo, n_w)
        paredes._gravar(f, w_novo, geo_novo, tp_w)
        _clonar_psets_extras(f, w_orig, w_novo)
        mapa[w_orig.GlobalId] = w_novo.GlobalId
        if (iw := _cod_seguro(w_orig.GlobalId)) is not None and (inw := _cod_seguro(w_novo.GlobalId)) is not None:
            rw = t_lado.obter("paredes", iw)
            if paredes.registro_ok(rw):
                t_lado.criar("paredes", inw, paredes._registro(rw["topo_nivel"], rw["invertida"]))
            if (rj := t_lado.obter("juncoes", iw)) is not None:
                t_lado.criar("juncoes", inw, dict(rj))
        if abs_novas:
            _, base_nova = paredes._base_parede(f, w_novo)
            for cat, el_orig, op_orig, pos_m, larg, alt, peit, ab_esq, dob_ini, tp_g in abs_novas:
                el_novo = _clonar_abertura(
                    f, w_novo, base_nova, n_w, cat, el_orig, op_orig, pos_m, larg, alt, peit, ab_esq, dob_ini, tp_g, esquadrias
                )
                mapa[el_orig.GlobalId] = el_novo.GlobalId
    if muros_plan:
        juncoes.resolver(f, t_lado, [mapa[w.GlobalId] for w, *_ in muros_plan])
    for cat, el_orig, op_orig, w_host, base_host, pos_novo, larg, alt, peit, ab_esq, dob_ini, tp_g in esqs_plan:
        n_w = esquadrias._nivel_da_parede(w_host)
        el_novo = _clonar_abertura(
            f, w_host, base_host, n_w, cat, el_orig, op_orig, pos_novo, larg, alt, peit, ab_esq, dob_ini, tp_g, esquadrias
        )
        mapa[el_orig.GlobalId] = el_novo.GlobalId
    for col_orig, geo_novo in pilares_plan:
        n = f.by_guid(geo_novo.nivel)
        tp, mps, pr = _perfil_clone(f, col_orig, geo_novo, False, estrutura)
        col_novo = f.create_entity(col_orig.is_a(), GlobalId=ifcopenshell.guid.new(), Name=col_orig.Name, **V._kw(f))
        _copiar_predefined(col_orig, col_novo)
        estrutura._vincular_tipo_e_nivel(f, col_novo, tp, n) if tp is not None else estrutura._vincular_nivel(f, col_novo, n)
        estrutura._gravar_pilar(f, col_novo, n, pr, *geo_novo.ponto, geo_novo.base, geo_novo.altura, geo_novo.rotacao)
        if f.schema == "IFC4" and mps is not None:
            paredes._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[col_novo], RelatingMaterial=f.createIfcMaterialProfileSetUsage(mps, 5, None))
        _clonar_pset_common(f, col_orig, col_novo, "Pset_ColumnCommon", geo_novo.estrutural, estrutura)
        _clonar_psets_extras(f, col_orig, col_novo)
        mapa[col_orig.GlobalId] = col_novo.GlobalId
        if (ic := _cod_seguro(col_orig.GlobalId)) is not None and (inc := _cod_seguro(col_novo.GlobalId)) is not None:
            rc = t_lado.obter("estrutura", ic)
            if estrutura._reg_ok(rc, "pilar"):
                t_lado.criar("estrutura", inc, dict(rc))
    for beam_orig, geo_novo in vigas_plan:
        n = f.by_guid(geo_novo.nivel)
        tp, mps, pr = _perfil_clone(f, beam_orig, geo_novo, True, estrutura)
        beam_novo = f.create_entity(beam_orig.is_a(), GlobalId=ifcopenshell.guid.new(), Name=beam_orig.Name, **V._kw(f))
        _copiar_predefined(beam_orig, beam_novo)
        estrutura._vincular_tipo_e_nivel(f, beam_novo, tp, n) if tp is not None else estrutura._vincular_nivel(f, beam_novo, n)
        estrutura._gravar_viga(f, beam_novo, n, pr, geo_novo.p1, geo_novo.p2, geo_novo.deslocamento, geo_novo.altura)
        if f.schema == "IFC4" and mps is not None:
            paredes._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[beam_novo], RelatingMaterial=f.createIfcMaterialProfileSetUsage(mps, 8, None))
        _clonar_pset_common(f, beam_orig, beam_novo, "Pset_BeamCommon", True, estrutura)
        _clonar_psets_extras(f, beam_orig, beam_novo)
        mapa[beam_orig.GlobalId] = beam_novo.GlobalId
        if (ib := _cod_seguro(beam_orig.GlobalId)) is not None and (inb := _cod_seguro(beam_novo.GlobalId)) is not None:
            rb = t_lado.obter("estrutura", ib)
            if estrutura._reg_ok(rb, "viga"):
                t_lado.criar("estrutura", inb, dict(rb))
    for s_orig, geo_novo, tp_s, obim_info in lajes_plan:
        n = f.by_guid(geo_novo.nivel)
        s_novo = f.create_entity(s_orig.is_a(), GlobalId=ifcopenshell.guid.new(), Name=s_orig.Name, **V._kw(f))
        paredes._vincular(f, s_novo, tp_s)
        _vincular_nivel(f, s_novo, n)
        pisos._gravar(f, s_novo, geo_novo, tp_s)
        s_novo.Name = s_orig.Name
        _copiar_predefined(s_orig, s_novo)
        _clonar_psets_extras(f, s_orig, s_novo)
        mapa[s_orig.GlobalId] = s_novo.GlobalId
        if obim_info is not None and (ins := _cod_seguro(s_novo.GlobalId)) is not None:
            r_orig, novas_sems = obim_info
            t_lado.criar("pisos", ins, {**r_orig, "paredes": [mapa[wg] for wg in r_orig["paredes"]], "sementes": novas_sems})
    from openbim_app import rodapes
    rodapes.seguir(f, t_lado)  # parede e porta copiadas cortam os rodapés que já existem
    return mapa


def _transformar_regioes(regioes, fn, lim, pisos):
    novas = []
    for rg in regioes:
        c = tuple(fn(p) for p in rg.contorno)
        fs = tuple(tuple(fn(p) for p in fr) for fr in rg.furos)
        novas.append(pisos.Regiao(c, fs))
    return pisos._validar_regioes(novas, lim=lim)


def _checar_coords_lim(pts, lim, exc, msg="destino fora de 1e6 m"):
    for x, y in pts:
        if abs(x) > lim or abs(y) > lim:
            raise exc(msg)


def _obim_piso_para_clone(historico, g, muros_set, fn, lim, pisos):
    i = _cod_seguro(g)
    r = None if i is None else historico._lat.obter("pisos", i)
    if r is None or not pisos._reg_ok(r) or r["solto"] or not (set(r["paredes"]) <= muros_set):
        return None
    sems = [[float(q[0]), float(q[1])] for s in r["sementes"] for q in (fn(s),)]
    _checar_coords_lim(sems, lim, pisos.PisoInvalido)
    return r, sems


def _obim_pisos_edicao(historico, lajes, muros_set, fn, lim, pisos):
    sems_por_laje = {}
    for g in lajes:
        info = _obim_piso_para_clone(historico, g, muros_set, fn, lim, pisos)
        if info is not None:
            sems_por_laje[g] = info[1]
    return sems_por_laje


def copiar(sessao, historico, guids, vetor):
    v = _metros(vetor, EdicaoInvalida)
    gs = _guids_lista(guids, EdicaoInvalida)
    if not gs:
        return None
    from openbim_app import esquadrias, estrutura, pisos, rodapes
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        k = paredes._k(f)
        gs = rodapes.fora_da_selecao(f, gs, EdicaoInvalida)
        muros, pilares, vigas, lajes, esqs = _classificar(f, gs)
        m_set = set(muros)
        desloc = lambda p: (p[0] + v[0], p[1] + v[1])  # noqa: E731
        muros_plan = []
        for wg in muros:
            geo, tp_w, abs_w = _ler_parede(f, wg, esquadrias)
            np1, np2 = desloc(geo.p1), desloc(geo.p2)
            _checar_coords_lim((np1, np2), 1e6, paredes.ParedeInvalida)
            abs_novas = [
                (cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt, peit, ab_esq, dob_ini, tp_g)
                for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, tp_g in abs_w
            ]
            muros_plan.append((f.by_guid(wg), geo._replace(p1=np1, p2=np2), tp_w, abs_novas))
        pilares_plan = []
        for g in pilares:
            geo = estrutura.ler_pilar(f, g)
            np = desloc(geo.ponto)
            _checar_coords_lim((np,), 1e6, estrutura.EstruturaInvalida)
            pilares_plan.append((f.by_guid(g), geo._replace(ponto=np)))
        vigas_plan = []
        for g in vigas:
            geo = estrutura.ler_viga(f, g)
            np1, np2 = desloc(geo.p1), desloc(geo.p2)
            _checar_coords_lim((np1, np2), 1e6, estrutura.EstruturaInvalida)
            vigas_plan.append((f.by_guid(g), geo._replace(p1=np1, p2=np2)))
        lajes_plan = []
        for g in lajes:
            geo, tp_s = _ler_piso(f, g, k, pisos)
            novas_regs = _transformar_regioes(geo.regioes, desloc, 1e6, pisos)
            obim_info = _obim_piso_para_clone(historico, g, m_set, desloc, 1e6, pisos)
            lajes_plan.append((f.by_guid(g), geo._replace(regioes=novas_regs), tp_s, obim_info))
        por_parede = {}
        tem_esq_solta = False
        for g in esqs:
            mot, d = esquadrias._analisar(f, g)
            if d is not None and d[3].GlobalId in m_set:
                continue
            tem_esq_solta = True
            if mot is not None:
                raise esquadrias.EsquadriaInvalida(f"esquadria travada: {mot}")
            por_parede.setdefault(d[3].GlobalId, []).append(d)
        if not any(v):
            if tem_esq_solta:
                raise esquadrias.EsquadriaInvalida("deslocamento nulo para esquadria")
            return ResultadoCopiar(None, {})
        esqs_plan = []
        for itens_w in por_parede.values():
            w, base = itens_w[0][3], itens_w[0][4]
            ux, uy = esquadrias._eixo_mundo_parede(base)
            ds = v[0] * ux + v[1] * uy
            if abs(ds) <= 1e-9:
                raise esquadrias.EsquadriaInvalida("deslocamento nulo ao longo da parede")
            novos_int = []
            for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, tp_g in itens_w:
                pos1, larg1 = (s0 + s1) / 2.0 + ds, s1 - s0
                esquadrias._checar_limites_e_vaos(f, w, base, pos1, larg1, alt, peit, ignorar_ops=(), outros_novos=novos_int)
                novos_int.append((pos1 - larg1 / 2.0, pos1 + larg1 / 2.0))
                esqs_plan.append((cat, el, op, w, base, pos1, larg1, alt, peit, ab_esq, dob_ini, tp_g))
        with historico.transacao(esc, rotulo="Copiar") as t:
            mapa = _clonar_lote(f, t.lado, muros_plan, pilares_plan, vigas_plan, lajes_plan, esqs_plan, esquadrias, estrutura, pisos)
        return ResultadoCopiar(t.resumo, mapa)


def _rot2d(p, centro, ca, sa):
    dx, dy = p[0] - centro[0], p[1] - centro[1]
    return (centro[0] + dx * ca - dy * sa, centro[1] + dx * sa + dy * ca)


def _gravar_edicao_in_place(f, t_lado, muros_ed, pilares_ed, vigas_ed, lajes_ed, lajes, muros, sems_por_laje, esquadrias, estrutura, pisos):
    for w, geo_nova, tp_w, abs_ed in muros_ed:
        _regravar_parede(f, w, geo_nova, tp_w, abs_ed, esquadrias)
    for col, geo_novo in pilares_ed:
        estrutura._regravar(f, col, geo_novo, False, f.by_guid(geo_novo.nivel))
    for beam, geo_novo in vigas_ed:
        estrutura._regravar(f, beam, geo_novo, True, f.by_guid(geo_novo.nivel))
    for s, geo_novo, tp_s in lajes_ed:
        nome_s = s.Name
        pt_s = getattr(s, "PredefinedType", None)
        pisos._regravar(f, s, geo_novo, tp_s)
        s.Name = nome_s
        if pt_s is not None and hasattr(s, "PredefinedType"):
            s.PredefinedType = pt_s
    for g in lajes:
        if (i := _cod_seguro(g)) is None:
            continue
        r = t_lado.obter("pisos", i)
        if r is None:
            continue
        if g in sems_por_laje:
            t_lado.alterar("pisos", i, {**r, "sementes": sems_por_laje[g]})
        else:
            t_lado.apagar("pisos", i)
    if muros:
        juncoes.resolver(f, t_lado, juncoes.afetar(f, muros))
        pisos.seguir_paredes(f, t_lado, muros, ignorar=lajes)


def girar(sessao, historico, guids, centro_m, angulo_rad):
    gs = _guids_lista(guids, EdicaoInvalida)
    centro = _pt2(centro_m, "centro_m")
    ang = _num(angulo_rad, "angulo_rad")
    if abs(ang) > 1e6:
        raise EdicaoInvalida("angulo_rad fora de 1e6")
    ang_mod = ang % (2.0 * math.pi)
    if not gs or min(ang_mod, 2.0 * math.pi - ang_mod) <= 1e-9:
        return None
    ca, sa = math.cos(ang), math.sin(ang)
    rot = lambda p: _rot2d(p, centro, ca, sa)  # noqa: E731
    from openbim_app import esquadrias, estrutura, pisos, rodapes
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        k = paredes._k(f)
        muros, pilares, vigas, lajes, esqs = _classificar(f, rodapes.fora_da_selecao(f, gs, EdicaoInvalida))
        m_set = set(muros)
        for g in esqs:
            mot, d = esquadrias._analisar(f, g)
            if d is None or d[3].GlobalId not in m_set:
                raise esquadrias.EsquadriaInvalida("esquadria só gira junto com a parede hospedeira")
        muros_ed = []
        for wg in muros:
            geo, tp_w, abs_w = _ler_parede(f, wg, esquadrias)
            np1, np2 = rot(geo.p1), rot(geo.p2)
            _checar_coords_lim((np1, np2), 1e6, paredes.ParedeInvalida)
            abs_ed = [
                (cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt, peit, ab_esq, dob_ini)
                for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, _tp in abs_w
            ]
            muros_ed.append((f.by_guid(wg), geo._replace(p1=np1, p2=np2), tp_w, abs_ed))
        pilares_ed = []
        for g in pilares:
            geo = estrutura.ler_pilar(f, g)
            np = rot(geo.ponto)
            _checar_coords_lim((np,), 1e6, estrutura.EstruturaInvalida)
            nrot = 0.0 if geo.forma == "circular" else estrutura._norm_rot(geo.rotacao + ang_mod)
            pilares_ed.append((f.by_guid(g), geo._replace(ponto=np, rotacao=nrot)))
        vigas_ed = []
        for g in vigas:
            geo = estrutura.ler_viga(f, g)
            np1, np2 = rot(geo.p1), rot(geo.p2)
            _checar_coords_lim((np1, np2), 1e6, estrutura.EstruturaInvalida)
            vigas_ed.append((f.by_guid(g), geo._replace(p1=np1, p2=np2)))
        lajes_ed = []
        for g in lajes:
            geo, tp_s = _ler_piso(f, g, k, pisos)
            novas_regs = _transformar_regioes(geo.regioes, rot, 1e6 + 1e-6, pisos)
            lajes_ed.append((f.by_guid(g), geo._replace(regioes=novas_regs), tp_s))
        sems_por_laje = _obim_pisos_edicao(historico, lajes, m_set, rot, 1e6, pisos)
        with historico.transacao(esc, rotulo="Girar") as t:
            _gravar_edicao_in_place(f, t.lado, muros_ed, pilares_ed, vigas_ed, lajes_ed, lajes, muros, sems_por_laje, esquadrias, estrutura, pisos)
        return t.resumo


def _inverter_op_importadas(f, muros_prep, mapa=None):
    if f.schema == "IFC2X3":
        return
    for _w, _g, _tp, abs_w in muros_prep:
        for cat, el, _op, _w0, _b0, _s0, _s1, _p, _a, ab_esq, dob_ini, _tp_g in abs_w:
            if cat == "porta" and (ab_esq is None or dob_ini is None):
                alvo = f.by_guid(mapa[el.GlobalId]) if mapa is not None else el
                if alvo.OperationType in ("SINGLE_SWING_LEFT", "SINGLE_SWING_RIGHT"):
                    alvo.OperationType = "SINGLE_SWING_RIGHT" if alvo.OperationType == "SINGLE_SWING_LEFT" else "SINGLE_SWING_LEFT"


def espelhar(sessao, historico, guids, p1_m, p2_m, *, copiar=False):
    if not isinstance(copiar, bool):
        raise EdicaoInvalida("copiar inválido")
    gs = _guids_lista(guids, EdicaoInvalida)
    p1 = _pt2(p1_m, "p1_m")
    p2 = _pt2(p2_m, "p2_m")
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    L_eixo = math.hypot(dx, dy)
    if L_eixo < 1e-6:
        raise EdicaoInvalida("eixo de espelhamento nulo")
    if not gs:
        return None
    tx, ty = dx / L_eixo, dy / L_eixo
    theta = math.atan2(dy, dx)

    def refl(p):
        proj = (p[0] - p1[0]) * tx + (p[1] - p1[1]) * ty
        return (2.0 * (p1[0] + proj * tx) - p[0], 2.0 * (p1[1] + proj * ty) - p[1])

    from openbim_app import esquadrias, estrutura, pisos, rodapes
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        k = paredes._k(f)
        muros, pilares, vigas, lajes, esqs = _classificar(f, rodapes.fora_da_selecao(f, gs, EdicaoInvalida))
        m_set = set(muros)
        for g in esqs:
            mot, d = esquadrias._analisar(f, g)
            if d is None or d[3].GlobalId not in m_set:
                raise esquadrias.EsquadriaInvalida("esquadria só espelha junto com a parede hospedeira")
        muros_prep, pilares_prep, vigas_prep, lajes_prep = [], [], [], []
        lim_coord = 1e6 if copiar else 1e6 + 1e-6
        for wg in muros:
            geo, tp_w, abs_w = _ler_parede(f, wg, esquadrias)
            if any(esquadrias.desenho_proprio(d[1]) for d in abs_w):  # espelhar redesenha
                raise esquadrias.EsquadriaInvalida(esquadrias.PROPRIO)
            np1, np2 = refl(geo.p1), refl(geo.p2)
            _checar_coords_lim((np1, np2), 1e6, paredes.ParedeInvalida)
            geo_nova = paredes._trocar_lado(geo._replace(p1=np1, p2=np2), paredes._camadas_geo(f, geo.tipo, geo.espessura))
            muros_prep.append((f.by_guid(wg), geo_nova, tp_w, abs_w))
        for g in pilares:
            geo = estrutura.ler_pilar(f, g)
            np = refl(geo.ponto)
            _checar_coords_lim((np,), 1e6, estrutura.EstruturaInvalida)
            nrot = 0.0 if geo.forma == "circular" else estrutura._norm_rot(2.0 * theta - geo.rotacao)
            pilares_prep.append((f.by_guid(g), geo._replace(ponto=np, rotacao=nrot)))
        for g in vigas:
            geo = estrutura.ler_viga(f, g)
            np1, np2 = refl(geo.p1), refl(geo.p2)
            _checar_coords_lim((np1, np2), 1e6, estrutura.EstruturaInvalida)
            vigas_prep.append((f.by_guid(g), geo._replace(p1=np1, p2=np2)))
        for g in lajes:
            geo, tp_s = _ler_piso(f, g, k, pisos)
            novas_regs = _transformar_regioes(geo.regioes, refl, lim_coord, pisos)
            lajes_prep.append((g, f.by_guid(g), geo._replace(regioes=novas_regs), tp_s))
        if copiar:
            muros_plan = [
                (w, geo_nova, tp_w, [
                    (cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt, peit, (not ab_esq if ab_esq is not None else None), dob_ini, tp_g)
                    for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, tp_g in abs_w
                ])
                for w, geo_nova, tp_w, abs_w in muros_prep
            ]
            lajes_plan = [
                (s, geo_novo, tp_s, _obim_piso_para_clone(historico, g, m_set, refl, 1e6, pisos))
                for g, s, geo_novo, tp_s in lajes_prep
            ]
            with historico.transacao(esc, rotulo="Espelhar") as t:
                mapa = _clonar_lote(f, t.lado, muros_plan, pilares_prep, vigas_prep, lajes_plan, (), esquadrias, estrutura, pisos)
                _inverter_op_importadas(f, muros_prep, mapa)
            return ResultadoCopiar(t.resumo, mapa)
        muros_ed = [
            (w, geo_nova, tp_w, [
                (cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt, peit, (not ab_esq if ab_esq is not None else None), dob_ini)
                for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, _tp in abs_w
            ])
            for w, geo_nova, tp_w, abs_w in muros_prep
        ]
        lajes_ed = [(s, geo_novo, tp_s) for _g, s, geo_novo, tp_s in lajes_prep]
        sems_por_laje = _obim_pisos_edicao(historico, lajes, m_set, refl, 1e6, pisos)
        with historico.transacao(esc, rotulo="Espelhar") as t:
            rodapes.trocar_lados(t.lado, m_set)  # antes de seguir
            _gravar_edicao_in_place(f, t.lado, muros_ed, pilares_prep, vigas_prep, lajes_ed, lajes, muros, sems_por_laje, esquadrias, estrutura, pisos)
            _inverter_op_importadas(f, muros_prep)
        return t.resumo


def _parse_ref_alinhar(ref):
    if not isinstance(ref, (list, tuple)) or len(ref) != 2:
        raise EdicaoInvalida("referência inválida")
    if isinstance(ref[0], (list, tuple)):
        a, b = _pt2(ref[0], "ref"), _pt2(ref[1], "ref")
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-6:
            raise EdicaoInvalida("reta de referência nula")
        return "reta", (a, b)
    return "ponto", _pt2(ref, "ref")


def _alinhar_eixo(geo, face, tipo_ref, val_ref):
    if face is None:
        return _alinhar_seg(geo.p1, geo.p2, tipo_ref, val_ref)
    if (tr := _transf_face(face, tipo_ref, val_ref)) is None:
        return geo.p1, geo.p2, False
    return tr[0](geo.p1), tr[0](geo.p2), True


def _alinhar_seg(a, b, tipo_ref, val_ref):
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    if tipo_ref == "ponto":
        nx, ny = -u[1], u[0]
        dp = (val_ref[0] - a[0]) * nx + (val_ref[1] - a[1]) * ny
        if abs(dp) <= 1e-6:
            return a, b, False
        dx, dy = dp * nx, dp * ny
        return (a[0] + dx, a[1] + dy), (b[0] + dx, b[1] + dy), True
    r1, r2 = val_ref
    lr = math.hypot(r2[0] - r1[0], r2[1] - r1[1])
    ur = ((r2[0] - r1[0]) / lr, (r2[1] - r1[1]) / lr)
    dot = u[0] * ur[0] + u[1] * ur[1]
    d_ang = math.acos(min(1.0, abs(dot)))
    if abs(u[0] * ur[1] - u[1] * ur[0]) <= paredes.TOL_ANG:  # ja paralela: so move
        nr = (-ur[1], ur[0])
        dp = (r1[0] - a[0]) * nr[0] + (r1[1] - a[1]) * nr[1]
        if abs(dp) <= 1e-6:
            return a, b, False
        dx, dy = dp * nr[0], dp * nr[1]
        return (a[0] + dx, a[1] + dy), (b[0] + dx, b[1] + dy), True
    s = 1.0 if dot >= 0.0 else -1.0
    un = (s * ur[0], s * ur[1])
    m = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
    tm = (m[0] - r1[0]) * ur[0] + (m[1] - r1[1]) * ur[1]
    mn = (r1[0] + tm * ur[0], r1[1] + tm * ur[1])
    if math.hypot(mn[0] - m[0], mn[1] - m[1]) <= 1e-6 and d_ang <= 1e-6:
        return a, b, False
    return (mn[0] - 0.5 * L * un[0], mn[1] - 0.5 * L * un[1]), (mn[0] + 0.5 * L * un[0], mn[1] + 0.5 * L * un[1]), True


def _transf_face(face, tipo_ref, val_ref):
    """Movimento rigido que leva a face (2 pontos) a referencia: (f(ponto), angulo); None se ja esta la."""
    a, b = face
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    m = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
    ang, alvo, ur = 0.0, val_ref, u
    if tipo_ref == "reta":
        r1, r2 = val_ref
        lr = math.hypot(r2[0] - r1[0], r2[1] - r1[1])
        alvo, ur = r1, ((r2[0] - r1[0]) / lr, (r2[1] - r1[1]) / lr)
        cruz = u[0] * ur[1] - u[1] * ur[0]
        if abs(cruz) > paredes.TOL_ANG:  # so gira se nao forem paralelas, pelo menor angulo
            ang = math.atan2(cruz, u[0] * ur[0] + u[1] * ur[1])
            ang -= math.pi * round(ang / math.pi)
    nx, ny = -ur[1], ur[0]
    dp = (alvo[0] - m[0]) * nx + (alvo[1] - m[1]) * ny
    if ang == 0.0 and abs(dp) <= 1e-6:
        return None
    ca, sa = math.cos(ang), math.sin(ang)

    def mover_ponto(p):
        q = _rot2d(p, m, ca, sa)
        return (q[0] + dp * nx, q[1] + dp * ny)

    return mover_ponto, ang


def alinhar(sessao, historico, alvo_guid, ref_reta_ou_ponto, *, face_alvo=None):
    """face_alvo (2 pontos, m): parede, viga e pilar encostam ESSA face na referencia; sem ela, o eixo."""
    if not isinstance(alvo_guid, str):
        raise EdicaoInvalida("alvo_guid inválido")
    tipo_ref, val_ref = _parse_ref_alinhar(ref_reta_ou_ponto)
    if face_alvo is not None:
        tipo_face, face_alvo = _parse_ref_alinhar(face_alvo)
        if tipo_face != "reta":
            raise EdicaoInvalida("face inválida")
    from openbim_app import esquadrias, estrutura, niveis, pisos, rodapes
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        k = paredes._k(f)
        muros, pilares, vigas, lajes, esqs = _classificar(f, [alvo_guid])
        if pilares:
            geo = estrutura.ler_pilar(f, alvo_guid)
            rot = geo.rotacao
            if face_alvo is not None and geo.forma != "circular":
                if (tr := _transf_face(face_alvo, tipo_ref, val_ref)) is None:
                    return None
                np, rot = tr[0](geo.ponto), estrutura._norm_rot(geo.rotacao + tr[1]) if tr[1] else geo.rotacao
            elif tipo_ref == "ponto":
                np = val_ref
            else:
                r1, r2 = val_ref
                lr = math.hypot(r2[0] - r1[0], r2[1] - r1[1])
                ur = ((r2[0] - r1[0]) / lr, (r2[1] - r1[1]) / lr)
                tp_proj = (geo.ponto[0] - r1[0]) * ur[0] + (geo.ponto[1] - r1[1]) * ur[1]
                np = (r1[0] + tp_proj * ur[0], r1[1] + tp_proj * ur[1])
            if math.hypot(np[0] - geo.ponto[0], np[1] - geo.ponto[1]) <= 1e-6 and rot == geo.rotacao:
                return None
            _checar_coords_lim((np,), 1e6, estrutura.EstruturaInvalida)
            with historico.transacao(esc, rotulo="Alinhar") as t:
                estrutura._regravar(f, f.by_guid(alvo_guid), geo._replace(ponto=np, rotacao=rot), False, f.by_guid(geo.nivel))
            return t.resumo
        if muros:
            geo, tp_w, abs_w = _ler_parede(f, alvo_guid, esquadrias)
            np1, np2, mudou = _alinhar_eixo(geo, face_alvo, tipo_ref, val_ref)
            if not mudou:
                return None
            _checar_coords_lim((np1, np2), 1e6, paredes.ParedeInvalida)
            abs_ed = [
                (cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt, peit, ab_esq, dob_ini)
                for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, _tp in abs_w
            ]
            juntas = juncoes.afetar(f, [alvo_guid])
            with historico.transacao(esc, rotulo="Alinhar") as t:
                _regravar_parede(f, f.by_guid(alvo_guid), geo._replace(p1=np1, p2=np2), tp_w, abs_ed, esquadrias)
                juncoes.resolver(f, t.lado, juntas)
                pisos.seguir_paredes(f, t.lado, [alvo_guid])
            return t.resumo
        if vigas:
            geo = estrutura.ler_viga(f, alvo_guid)
            np1, np2, mudou = _alinhar_eixo(geo, face_alvo, tipo_ref, val_ref)
            if not mudou:
                return None
            _checar_coords_lim((np1, np2), 1e6, estrutura.EstruturaInvalida)
            with historico.transacao(esc, rotulo="Alinhar") as t:
                estrutura._regravar(f, f.by_guid(alvo_guid), geo._replace(p1=np1, p2=np2), True, f.by_guid(geo.nivel))
            return t.resumo
        if esqs:
            mot, d = esquadrias._analisar(f, alvo_guid)
            if mot is not None:
                raise esquadrias.EsquadriaInvalida(f"esquadria travada: {mot}")
            _cat, _el, op, w, base, s0, s1, peit, alt, *_ = d
            pos0, larg = (s0 + s1) / 2.0, s1 - s0
            mot_w, geo_w = paredes._analisar(f, w.GlobalId, permitir_abertura=True)
            if mot_w is None:
                p0_w = geo_w.p1
                Lw = math.hypot(geo_w.p2[0] - geo_w.p1[0], geo_w.p2[1] - geo_w.p1[1])
                uw = ((geo_w.p2[0] - geo_w.p1[0]) / Lw, (geo_w.p2[1] - geo_w.p1[1]) / Lw)
            else:
                Mw = base[5]
                p0_w = tuple(float(c) / k for c in (Mw @ (base[7], (base[8] + base[10]) / 2.0, 0.0, 1.0))[:2])
                uw = esquadrias._eixo_mundo_parede(base)
            if tipo_ref == "ponto":
                pos1 = (val_ref[0] - p0_w[0]) * uw[0] + (val_ref[1] - p0_w[1]) * uw[1]
            else:
                r1, r2 = val_ref
                vr = (r2[0] - r1[0], r2[1] - r1[1])
                lr = math.hypot(*vr)
                det = uw[0] * vr[1] - uw[1] * vr[0]
                if abs(det) <= math.sin(paredes.TOL_ANG) * lr:
                    raise esquadrias.EsquadriaInvalida("reta paralela à parede")
                pos1 = ((r1[0] - p0_w[0]) * vr[1] - (r1[1] - p0_w[1]) * vr[0]) / det
            ds = pos1 - pos0
            if abs(ds) <= 1e-6:
                return None
            esquadrias._checar_limites_e_vaos(f, w, base, pos1, larg, alt, peit, ignorar_ops=(op.GlobalId,))
            with historico.transacao(esc, rotulo="Alinhar") as t:
                niveis._mover(f, [op.GlobalId], (uw[0] * ds * k, uw[1] * ds * k, 0.0))
                rodapes.seguir(f, t.lado)
            return t.resumo
        # lajes
        if tipo_ref == "ponto":
            raise EdicaoInvalida("piso só alinha com reta")
        geo, _tp_s = _ler_piso(f, alvo_guid, k, pisos)
        r1, r2 = val_ref
        lr = math.hypot(r2[0] - r1[0], r2[1] - r1[1])
        ur = ((r2[0] - r1[0]) / lr, (r2[1] - r1[1]) / lr)
        nr = (-ur[1], ur[0])
        dists = [(q[0] - r1[0]) * nr[0] + (q[1] - r1[1]) * nr[1] for rg in geo.regioes for q in rg.contorno]
        d_min = min(dists, key=abs)
        if abs(d_min) <= 1e-6:
            return None
        v = (-d_min * nr[0], -d_min * nr[1], 0.0)
        pisos._checar_mover(f, [alvo_guid], v, None)
        with historico.transacao(esc, rotulo="Alinhar") as t:
            niveis._mover(f, [alvo_guid], (v[0] * k, v[1] * k, 0.0))
            pisos.limpar_vinculos(t.lado, [alvo_guid])
        return t.resumo


def _planejar_aparar(f, g1, c1, g2, c2):
    """Valida e calcula sem mexer: (intersecao, [(tipo, entidade, geo, geo_nova | None, tipo_parede, aberturas)])."""
    from openbim_app import esquadrias, estrutura
    k = paredes._k(f)
    muros, _p, vigas, lajes, esqs = _classificar(f, [g1, g2], EdicaoInvalida, "só parede e viga podem ser aparadas ou estendidas")
    if _p or lajes or esqs:
        raise EdicaoInvalida("só parede e viga podem ser aparadas ou estendidas")

    def ler_peca(g):
        if g in muros:
            geo, tp_w, abs_w = _ler_parede(f, g, esquadrias)
            return "wall", f.by_guid(g), geo, tp_w, abs_w
        geo = estrutura.ler_viga(f, g)
        return "beam", f.by_guid(g), geo, None, ()

    info1, info2 = ler_peca(g1), ler_peca(g2)
    if info1[2].nivel != info2[2].nivel:
        raise EdicaoInvalida("peças em níveis diferentes")

    def eixo(geo):
        a, b = geo.p1, geo.p2
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        return a, b, L, ((b[0] - a[0]) / L, (b[1] - a[1]) / L)

    a1, b1, L1, u1 = eixo(info1[2])
    a2, b2, L2, u2 = eixo(info2[2])
    det = u1[0] * u2[1] - u1[1] * u2[0]
    if abs(det) <= math.sin(paredes.TOL_ANG):
        raise EdicaoInvalida("eixos paralelos ou colineares")
    da = (a2[0] - a1[0], a2[1] - a1[1])
    s1_int = (da[0] * u2[1] - da[1] * u2[0]) / det
    s2_int = (da[0] * u1[1] - da[1] * u1[0]) / det
    inter = (a1[0] + s1_int * u1[0], a1[1] + s1_int * u1[1])
    _checar_coords_lim((inter,), 1e6, EdicaoInvalida, "interseção fora de 1e6 m")

    pecas = []
    for (kind, ent, geo, tp_w, abs_w), (a, b, L, u), p_ck, s_int in (
        (info1, (a1, b1, L1, u1), c1, s1_int),
        (info2, (a2, b2, L2, u2), c2, s2_int),
    ):
        s_click = max(0.0, min(L, (p_ck[0] - a[0]) * u[0] + (p_ck[1] - a[1]) * u[1]))
        if abs(s_click - s_int) <= 1e-6:
            raise EdicaoInvalida("clique coincide com a interseção")
        if s_click < s_int:
            na, nb, ds0, L_new, ja_la = a, inter, 0.0, s_int, abs(L - s_int) <= 1e-6
        else:
            na, nb, ds0, L_new, ja_la = inter, b, s_int, L - s_int, abs(s_int) <= 1e-6
        exc_dom = paredes.ParedeInvalida if kind == "wall" else estrutura.EstruturaInvalida
        if L_new < 0.01 or round(L_new * k, 6) <= 0:
            raise exc_dom("comprimento resultante inválido")
        if kind == "wall" and L_new <= geo.espessura + 1e-6:
            raise paredes.ParedeInvalida("comprimento resultante menor ou igual à espessura")
        abs_ed = []
        for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, _tp in abs_w:
            s0n, s1n = s0 - ds0, s1 - ds0
            if s0n < esquadrias.MARGEM_MIN - 1e-6 or s1n > L_new - esquadrias.MARGEM_MIN + 1e-6:
                raise esquadrias.EsquadriaInvalida("esquadria fora da parede após aparar")
            abs_ed.append((cat, el, op, (s0n + s1n) / 2.0, s1n - s0n, alt, peit, ab_esq, dob_ini))
        pecas.append((kind, ent, geo, None if ja_la else geo._replace(p1=na, p2=nb), tp_w, abs_ed))
    return inter, pecas


def _checar_pedido_aparar(g1, p1_click, g2, p2_click):
    if not isinstance(g1, str) or not isinstance(g2, str):
        raise EdicaoInvalida("guid inválido")
    c1 = _pt2(p1_click, "p1_click")
    c2 = _pt2(p2_click, "p2_click")
    if g1 == g2:
        raise EdicaoInvalida("selecione duas peças diferentes")
    return c1, c2


def previa_aparar(sessao, g1, p1_click, g2, p2_click):
    """O que aparar_estender faria, sem gravar: ([(guid, geo, geo_depois)], intersecao); mesmas recusas."""
    c1, c2 = _checar_pedido_aparar(g1, p1_click, g2, p2_click)
    with sessao.ler(espera=0) as f:
        inter, pecas = _planejar_aparar(f, g1, c1, g2, c2)
        return [(ent.GlobalId, geo, nova or geo) for _k, ent, geo, nova, _t, _a in pecas], inter


def aparar_estender(sessao, historico, g1, p1_click, g2, p2_click):
    c1, c2 = _checar_pedido_aparar(g1, p1_click, g2, p2_click)
    from openbim_app import esquadrias, estrutura, pisos
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        _inter, pecas = _planejar_aparar(f, g1, c1, g2, c2)
        alteracoes = [(kind, ent, nova, tp_w, abs_ed) for kind, ent, _geo, nova, tp_w, abs_ed in pecas if nova is not None]
        if not alteracoes:
            return None
        muros_alt = []
        juntas = juncoes.afetar(f, [ent.GlobalId for kind, ent, *_ in alteracoes if kind == "wall"])
        with historico.transacao(esc, rotulo="Aparar/Estender") as t:
            for kind, ent, geo_nova, tp_w, abs_ed in alteracoes:
                if kind == "wall":
                    _regravar_parede(f, ent, geo_nova, tp_w, abs_ed, esquadrias)
                    muros_alt.append(ent.GlobalId)
                else:
                    estrutura._regravar(f, ent, geo_nova, True, f.by_guid(geo_nova.nivel))
            if muros_alt:
                juncoes.resolver(f, t.lado, juntas)
                pisos.seguir_paredes(f, t.lado, muros_alt)
        return t.resumo


def redimensionar_parede(sessao, historico, guid, novo_comprimento):
    """Altera o comprimento de 1 parede mantendo p1 e preservando esquadrias e pisos vinculados."""
    if not isinstance(guid, str):
        raise EdicaoInvalida("guid inválido")
    comp = _num(novo_comprimento, "comprimento", paredes.ParedeInvalida)
    from openbim_app import esquadrias, pisos
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        k = paredes._k(f)
        geo, tp_w, abs_w = _ler_parede(f, guid, esquadrias)
        if comp < 0.01 or round(comp * k, 6) <= 0:
            raise paredes.ParedeInvalida("comprimento inválido")
        if comp <= geo.espessura + 1e-6:
            raise paredes.ParedeInvalida("comprimento menor ou igual à espessura")
        L = math.hypot(geo.p2[0] - geo.p1[0], geo.p2[1] - geo.p1[1])
        if abs(comp - L) <= 1e-6:
            return None
        u = ((geo.p2[0] - geo.p1[0]) / L, (geo.p2[1] - geo.p1[1]) / L)
        np2 = (geo.p1[0] + u[0] * comp, geo.p1[1] + u[1] * comp)
        _checar_coords_lim((geo.p1, np2), 1e6, paredes.ParedeInvalida)
        abs_ed = []
        for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, _tp in abs_w:
            if s0 < esquadrias.MARGEM_MIN - 1e-6 or s1 > comp - esquadrias.MARGEM_MIN + 1e-6:
                raise esquadrias.EsquadriaInvalida("esquadria fora da parede após editar comprimento")
            abs_ed.append((cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt, peit, ab_esq, dob_ini))
        juntas = juncoes.afetar(f, [guid])
        with historico.transacao(esc, rotulo="Editar parede") as t:
            _regravar_parede(f, f.by_guid(guid), geo._replace(p2=np2), tp_w, abs_ed, esquadrias)
            juncoes.resolver(f, t.lado, juntas)
            pisos.seguir_paredes(f, t.lado, [guid])
        return t.resumo


TOL_CANTO = 1e-3  # m: pontas mais perto que isto formam um canto


def _acompanha(f, guid, esquadrias) -> bool:  # o mesmo critério do gravar
    try:
        _ler_parede(f, guid, esquadrias)
    except (paredes.ParedeInvalida, esquadrias.EsquadriaInvalida):
        return False
    return True


def _no_canto(a, b) -> bool:
    return any(math.dist(p, q) <= TOL_CANTO for p in a for q in b)


def ler_alca(f, guid):
    """(geo, [(guid, geo)] das paredes do mesmo nível com ponta num canto desta); só leitura."""
    from openbim_app import esquadrias
    geo = _ler_parede(f, guid, esquadrias)[0]
    viz = []
    for rel in f.by_guid(geo.nivel).ContainsElements or ():
        for w in rel.RelatedElements:
            if not w.is_a("IfcWall") or w.GlobalId == guid:
                continue
            mot, g = paredes._analisar(f, w.GlobalId, permitir_abertura=True)
            if mot is None and _no_canto((geo.p1, geo.p2), (g.p1, g.p2)) and _acompanha(f, w.GlobalId, esquadrias):
                viz.append((w.GlobalId, g))
    return geo, viz


def _dist_trecho(p, a, b) -> float:
    ux, uy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / ((ux * ux + uy * uy) or 1.0)))
    return math.dist(p, (a[0] + t * ux, a[1] + t * uy))


def _pontas_travada(f, w, k) -> list:
    """Pontas da parede travada como trechos (mundo, m): as do Axis ou, sem ele, os dois topos do corpo."""
    for r in (w.Representation.Representations if w.Representation else ()):
        c = r.Items[0] if r.RepresentationIdentifier == "Axis" else None
        if c is None:
            continue
        if c.is_a("IfcPolyline"):
            pts = [q.Coordinates for q in c.Points]
        elif c.is_a("IfcIndexedPolyCurve") and not c.Segments:
            pts = c.Points.CoordList
        else:
            continue
        m = ifcopenshell.util.placement.get_local_placement(w.ObjectPlacement)
        a, b = ((m @ (*q[:2], 0.0, 1.0))[:2] / k for q in (pts[0], pts[-1]))
        return [(a, a), (b, b)]
    # shortcut: sem Axis legível e com corpo que a pegada não lê, a vizinha não é vista
    if (p := paredes.pegada(f, w.GlobalId)) is None:
        return []
    c = p[0]
    return [(c[3], c[0]), (c[1], c[2])]


def canto_travado(f, guid, p1, p2) -> bool:
    """True se levar `guid` a p1-p2 abre um canto com parede travada, que não acompanha."""
    from openbim_app import esquadrias
    geo = _ler_parede(f, guid, esquadrias)[0]
    saem = [a for a, b in ((geo.p1, p1), (geo.p2, p2)) if math.dist(a, b) > 1e-6]
    k = paredes._k(f)
    for rel in f.by_guid(geo.nivel).ContainsElements or ():
        for w in rel.RelatedElements:
            if not w.is_a("IfcWall") or w.GlobalId == guid:
                continue
            mot, g = paredes._analisar(f, w.GlobalId, permitir_abertura=True)
            if mot is None:  # legível: só conta se toca a ponta que sai e não dá para regravar
                if _no_canto(saem, (g.p1, g.p2)) and not _acompanha(f, w.GlobalId, esquadrias):
                    return True
            elif any(_dist_trecho(p, a, b) <= TOL_CANTO for a, b in _pontas_travada(f, w, k) for p in saem):
                return True
    return False


def eixos_alca(guid, geo, vizinhas, p1, p2):
    """{guid: (geo, geo_nova)} do que muda se `guid` passar a ir de p1 a p2 (a própria primeiro); puro."""
    troca = [(a, b) for a, b in ((geo.p1, p1), (geo.p2, p2)) if math.dist(a, b) > 1e-6]
    if not troca:
        return {}
    mud = {guid: (geo, geo._replace(p1=p1, p2=p2))}
    for g, v in vizinhas:
        novo = {c: b for c in ("p1", "p2") for a, b in troca if math.dist(getattr(v, c), a) <= TOL_CANTO}
        if novo:
            mud[g] = (v, v._replace(**novo))
    return mud


def vizinhas_a_esticar(f, lado, muros, v):
    """({vizinha: {"p1"|"p2": (dx, dy)}}, há travada que abre) ao mover `muros` por `v` (m); só leitura.
    Canto soma v; T (a ponta dela no meio da movida) corre na própria linha. Canto vence T na mesma ponta."""
    from openbim_app import esquadrias
    movidas, k, lidas, analisadas = set(muros), paredes._k(f), {}, {}
    nomes, pontas = ("inicio", "fim"), ("p1", "p2")

    def peca(g):
        if g not in lidas:
            lidas[g] = juncoes._ler(f, f.by_guid(g), False)
        return lidas[g]

    def analisar(g):
        if g not in analisadas:
            try:
                analisadas[g] = paredes._analisar(f, g, permitir_abertura=True)
            except Exception:  # noqa: BLE001  corpo estragado: conta como travada (a movida anda como hoje)
                analisadas[g] = "estragada", None
        return analisadas[g]

    canto, te, travada, caixas = {}, {}, False, {}
    for m in muros:
        mot_m, geo = analisar(m)
        if mot_m is not None:  # movida travada não estica ninguém
            continue
        pm, bm = (geo.p1, geo.p2), juncoes.bloqueios(lado, m)
        ux, uy = geo.p2[0] - geo.p1[0], geo.p2[1] - geo.p1[1]
        de_lado = abs(v[0] * uy - v[1] * ux) > 1e-9
        folga = geo.espessura + juncoes.TOL_JUNTA  # a linha de referência pode estar na face
        lo, hi = ([op(c) + s for c in zip(*pm)] for op, s in ((min, -folga), (max, folga)))
        for rel in f.by_guid(geo.nivel).ContainsElements or ():
            for w in rel.RelatedElements:
                g = w.GlobalId
                if not w.is_a("IfcWall") or g in movidas:
                    continue
                if g not in caixas:
                    caixas[g] = juncoes._caixa(f, w)
                if (c := caixas[g]) and any(c[1][i] > hi[i] or c[2][i] < lo[i] for i in (0, 1)):
                    continue  # longe: não paga a leitura (sem caixa, lê)
                mot, gw = analisar(g)
                if mot is not None:
                    try:
                        livres = [p for i, p in enumerate(pm) if not bm[nomes[i]]]
                        travada |= any(any(_dist_trecho(p, a, b) <= TOL_CANTO for p in livres)
                                       or (de_lado and _dist_trecho(a, *pm) <= geo.espessura / 2 + juncoes.TOL_JUNTA)
                                       for a, b in _pontas_travada(f, w, k))
                    except Exception:  # noqa: BLE001  parede estragada de fora não impede o mover: não é vista
                        pass
                    continue
                bw = juncoes.bloqueios(lado, g)
                achados = [(i, j) for i, p in enumerate(pm) for j, q in enumerate((gw.p1, gw.p2)) if math.dist(p, q) <= TOL_CANTO]
                a, b = peca(m), peca(g)
                par = a and b and juncoes._perto(a, b) and juncoes._par(a, b)
                if par and par[0] in ("L", "R"):
                    achados.append(par[1:])
                novos = [(canto, j, tuple(v[:2])) for i, j in achados if not (bm[nomes[i]] or bw[nomes[j]])]
                if par and par[0] == "T" and par[1] is b and not (bw[nomes[par[2]]] or bm["meio"]) and de_lado:
                    s = float((v[0] * a.n[0] + v[1] * a.n[1]) / (b.u @ a.n))
                    novos.append((te, par[2], (float(b.u[0]) * s, float(b.u[1]) * s)))
                if novos and not _acompanha(f, g, esquadrias):
                    travada = True
                    continue
                for onde, j, d in novos:
                    onde.setdefault(g, {})[pontas[j]] = d
    return {g: {**te.get(g, {}), **canto.get(g, {})} for g in {*te, *canto}}, travada


def canto_aberto_ao_mover(f, historico, muros, v) -> bool:
    """Só para o aviso da tela: há vizinha travada que não vai acompanhar."""
    try:
        return vizinhas_a_esticar(f, historico._lat, muros, v)[1]
    except Exception:  # noqa: BLE001  o aviso nunca impede o mover; quem recusa é o mover
        return False


def _aberturas_no_tamanho(antes, nova, abs_w, k, esquadrias, desliza=(), v=(0.0, 0.0)):
    """Aberturas na parede que muda de tamanho: ficam à distância da ponta parada; as de `desliza` andam
    ainda a parte de `v` ao longo da parede."""
    L0, L = math.dist(antes.p1, antes.p2), math.dist(nova.p1, nova.p2)
    ds = L - L0 if math.dist(antes.p2, nova.p2) <= 1e-6 else 0.0  # p2 parada: distância até ela fica
    ao_longo = ((antes.p2[0] - antes.p1[0]) * v[0] + (antes.p2[1] - antes.p1[1]) * v[1]) / L0
    if math.dist(antes.p2, nova.p2) > 1e-6:  # p2 andou: a posição conta de p1, e a porta já foi com ele
        ao_longo -= sum((antes.p2[i] - antes.p1[i]) * (nova.p1[i] - antes.p1[i]) for i in (0, 1)) / L0
    abs_ed, deslizou = [], False
    for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, _tp in abs_w:
        anda = el.GlobalId in desliza
        deslizou |= anda
        d = ds + (ao_longo if anda else 0.0)
        s0, s1 = s0 + d, s1 + d
        if (abs(L - L0) > 1e-6 or anda) and (s0 < esquadrias.MARGEM_MIN - 1e-6 or s1 > L - esquadrias.MARGEM_MIN + 1e-6):
            raise esquadrias.EsquadriaInvalida("porta ou janela não cabe na parede nesse tamanho")
        abs_ed.append((cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt, peit, ab_esq, dob_ini))
    if deslizou:
        vaos = sorted((a[3] - a[4] / 2.0, a[3] + a[4] / 2.0) for a in abs_ed)
        if any(b[0] < a[1] + esquadrias.GAP_VAOS - 1e-6 for a, b in zip(vaos, vaos[1:])):
            raise esquadrias.EsquadriaInvalida("porta ou janela cruza outra na parede")
    return abs_ed


def planejar_esticar(f, lado, muros, v, desliza=()):
    """[(guid, geo_nova, tipo, aberturas)] das vizinhas a regravar; recusa tudo antes de gravar."""
    from openbim_app import esquadrias
    k, plano = paredes._k(f), []
    for g, deltas in vizinhas_a_esticar(f, lado, muros, v)[0].items():
        antes, tp_w, abs_w = _ler_parede(f, g, esquadrias)
        nova = antes._replace(**{c: tuple(p + d for p, d in zip(getattr(antes, c), dv)) for c, dv in deltas.items()})
        L = math.dist(nova.p1, nova.p2)
        virou = sum((antes.p2[i] - antes.p1[i]) * (nova.p2[i] - nova.p1[i]) for i in (0, 1)) <= 0
        if L < 0.01 or round(L * k, 6) <= 0 or L <= nova.espessura + 1e-6 or virou:
            raise paredes.ParedeInvalida('a parede vizinha ficaria curta demais ou invertida: use "Desconectar"')
        plano.append((g, nova, tp_w, _aberturas_no_tamanho(antes, nova, abs_w, k, esquadrias, desliza, v)))
    return plano


def mover_pontas(sessao, historico, guid, p1, p2):
    """Alças da planta: a parede passa a ir de p1 a p2 (mundo); quem toca no canto acompanha. Um passo só.
    Aberturas ficam à mesma distância da ponta que não mexeu; se não couberem, recusa tudo."""
    if not isinstance(guid, str):
        raise EdicaoInvalida("guid inválido")
    p1, p2 = (_pt2(p, "ponta", exc=paredes.ParedeInvalida) for p in (p1, p2))
    from openbim_app import esquadrias, pisos
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        k = paredes._k(f)
        mud = eixos_alca(guid, *ler_alca(f, guid), p1, p2)
        if not mud:
            return None
        plano = []
        for g, (antes, nova) in mud.items():
            _geo, tp_w, abs_w = _ler_parede(f, g, esquadrias)
            L0, L = math.dist(antes.p1, antes.p2), math.dist(nova.p1, nova.p2)
            if L < 0.01 or round(L * k, 6) <= 0 or L <= nova.espessura + 1e-6:
                raise paredes.ParedeInvalida("comprimento menor ou igual à espessura")
            abs_ed = _aberturas_no_tamanho(antes, nova, abs_w, k, esquadrias)
            plano.append((g, nova, tp_w, abs_ed))
        juntas = juncoes.afetar(f, list(mud))
        with historico.transacao(esc, rotulo="Editar parede") as t:
            for g, nova, tp_w, abs_ed in plano:
                _regravar_parede(f, f.by_guid(g), nova, tp_w, abs_ed, esquadrias)
            juncoes.resolver(f, t.lado, juntas)
            pisos.seguir_paredes(f, t.lado, list(mud))
        return t.resumo


def _metros(vetor, exc=MoverInvalido):  # (dx, dy, dz) em m; dz != 0, fora de 1e6 m ou não número não move
    try:
        ok = isinstance(vetor, (list, tuple)) and len(vetor) == 3 and all(
            isinstance(c, numbers.Real) and not isinstance(c, bool) and math.isfinite(c) for c in vetor)
    except OverflowError:
        ok = False
    if not ok:
        raise exc("vetor inválido")
    v = [float(c) for c in vetor]
    if v[2] != 0 or any(abs(c) > 1e6 for c in v):
        raise exc("vetor fora de 1e6 m ou com dz")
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
