# SPDX-License-Identifier: AGPL-3.0-or-later
"""Editar propriedades de várias peças num passo só (spec F2-S10). Sem Qt, metros. `ModeloOcupado` sobe para a tela."""
import math
from collections import namedtuple

import ifcopenshell.util.element as UE

from openbim_app import edicao, esquadrias as ES, estrutura as ET, juncoes, niveis as N, paredes as PA, pisos as PI
from openbim_app.estado_projeto import EstadoProjetoInvalido, codificar_guid_id
from openbim_app.transacao import HistoricoQuebrado

VARIOS = "vários"
Campo = namedtuple("Campo", "valor editavel motivo")
Problema = namedtuple("Problema", "guid nome texto")


class PropriedadeInvalida(ValueError):
    """Pedido que não tem conserto."""


class PrecisaContinuar(PropriedadeInvalida):
    """Algo atrapalha; repetir com continuar=True ajusta as peças de `problemas`."""

    def __init__(self, problemas):
        super().__init__("; ".join(p.texto for p in problemas))
        self.problemas = tuple(problemas)


_ERROS = (PA.ParedeInvalida, PI.PisoInvalido, ES.EsquadriaInvalida, ET.EstruturaInvalida)
_CLASSES = (("IfcWall", "parede"), ("IfcColumn", "pilar"), ("IfcBeam", "viga"), ("IfcSlab", "piso"),
            ("IfcDoor", "porta"), ("IfcWindow", "janela"))
_SO_LEITURA = {"parede": ("espessura",), "piso": ("espessura",), "forro": ("espessura",), "pilar": ("secao",),
               "viga": ("secao",), "porta": ("largura", "altura"), "janela": ("largura", "altura")}
_EDITA = {"parede": ("altura", "deslocamento"), "pilar": ("altura", "deslocamento"), "viga": ("deslocamento",),
          "piso": ("deslocamento",), "forro": ("deslocamento",), "porta": ("peitoril",), "janela": ("peitoril",)}


def _classe(e):
    if PI._eh(e, PI.FORRO):
        return "forro"
    return next((n for c, n in _CLASSES if e.is_a(c)), None)


def _registro(lat, colecao, guid):
    try:
        i = codificar_guid_id(guid)
    except EstadoProjetoInvalido:
        return None, None
    return i, lat.obter(colecao, i)


_TEXTOS, _OBS = ("nome", "descricao", "observacoes"), "OBIM_Observacoes"


def _ler_peca(f, lat, guid):
    cl, dados, campos = _ler_medidas(f, lat, guid)
    e = f.by_guid(guid)
    if not e.is_a("IfcFeatureElement"):  # textos valem em qualquer peça, até travada
        obs = UE.get_psets(e, psets_only=True, should_inherit=False).get(_OBS, {}).get("Observacoes")
        campos = {**campos, **{c: Campo(v or "", True, "") for c, v in zip(_TEXTOS, (e.Name, e.Description, obs))}}
    return cl, dados, campos


def _texto(nome, v):
    if isinstance(v, str):
        v = v.strip()
        if nome != "nome" or v.isprintable() and 1 <= len(v) <= 255:
            return v
    raise PropriedadeInvalida(f"{nome} vazio, longo ou inválido")


def _observar(f, e, texto):
    for r in list(e.IsDefinedBy):
        if not r.is_a("IfcRelDefinesByProperties") or getattr(r.RelatingPropertyDefinition, "Name", None) != _OBS:
            continue
        if len(r.RelatedObjects) > 1:  # dividido com outra peça: só esta sai
            r.RelatedObjects = [x for x in r.RelatedObjects if x != e]
            continue
        ps = r.RelatingPropertyDefinition
        f.remove(r)
        if not f.get_total_inverses(ps):
            UE.remove_deep2(f, ps)
    if texto:
        valor = f.createIfcPropertySingleValue("Observacoes", None, f.createIfcText(texto), None)
        ps = PA._rel(f, "IfcPropertySet", Name=_OBS, HasProperties=[valor])
        PA._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[e], RelatingPropertyDefinition=ps)


def _ler_medidas(f, lat, guid):
    """(classe, dados para gravar, {campo: Campo}). Peça travada: campos sem valor, com o motivo."""
    e = edicao._por_guid(f, guid)
    if e is None or not e.is_a("IfcElement") and not e.is_a("IfcBuildingElement"):
        raise PropriedadeInvalida("item não encontrado no modelo")
    cl = _classe(e)
    if cl is None:
        return None, None, {}
    presa, ro = "", _SO_LEITURA[cl]
    try:
        if cl == "parede":
            geo, tp, abw = edicao._ler_parede(f, guid, ES)
            i, r = _registro(lat, "paredes", guid)
            # não usar paredes._presa: ela recusa parede com porta e a presa pareceria solta
            topo = r["topo_nivel"] if PA.registro_ok(r) and edicao._por_guid(f, r["topo_nivel"]) is not None \
                and f.by_guid(r["topo_nivel"]).is_a("IfcBuildingStorey") else None
            presa = "topo preso ao nível de cima" if topo else ""
            dados = (geo, tp, abw, i, r, topo)
            v = {"altura": geo.altura, "deslocamento": geo.base, "espessura": geo.espessura}
        elif cl in ("pilar", "viga"):
            g = (ET.ler_viga if cl == "viga" else ET.ler_pilar)(f, guid)
            i, r = _registro(lat, "estrutura", guid)
            topo = r["topo_nivel"] if cl == "pilar" and ET._reg_ok(r, "pilar") and r["topo_nivel"] in ET._niveis(f) else None
            presa = "topo preso ao nível de cima" if topo else ""
            dados = (g, i, r, topo)
            if cl == "pilar":
                v = {"altura": g.altura, "deslocamento": g.base, "secao": (g.forma, g.largura, g.profundidade, g.diametro)}
            else:
                v = {"deslocamento": g.deslocamento, "secao": (g.largura, g.altura)}
        elif cl in ("piso", "forro"):
            fam = PI.FORRO if cl == "forro" else PI.PISO
            g = PI.ler(f, guid, fam)
            tp = PI._ent_tipo(f, g.tipo, fam)
            camadas = PI._camadas_tp(f, tp, PA._k(f))
            dados = (g, tp, fam)
            v = {"deslocamento": g.deslocamento, "espessura": math.fsum(c.espessura for c in camadas)}
        else:
            mot, d = ES._analisar(f, guid)
            if mot is not None:
                raise ES.EsquadriaInvalida(f"esquadria travada: {mot}")
            dados = d
            v = {"peitoril": d[7], "largura": d[6] - d[5], "altura": d[8]}
    except _ERROS as err:
        return cl, None, {c: Campo(None, False, str(err)) for c in (*_EDITA[cl], *ro)}
    campos = {c: Campo(x, c not in ro, "do tipo" if c in ro else "") for c, x in v.items()}
    if presa:
        campos["altura"] = Campo(v["altura"], False, presa)
    return cl, dados, campos


def _iguais(a, b):
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= 1e-6
    return a == b


def _combinar(todos):
    if not todos:
        return {}
    saida = {}
    for c in todos[0]:
        if all(c in t for t in todos):
            cs = [t[c] for t in todos]
            valor = cs[0].valor if all(_iguais(cs[0].valor, x.valor) for x in cs) else VARIOS
            saida[c] = Campo(valor, all(x.editavel for x in cs), next((x.motivo for x in cs if x.motivo), ""))
    return saida


def _guids(guids):
    return edicao._guids_lista(guids, PropriedadeInvalida)


def ler(arquivo, lateral, guids):
    """{campo: Campo} só dos campos que todas as peças têm. `lateral`: Historico ou Lateral."""
    lat = getattr(lateral, "_lat", lateral)
    return _combinar([_ler_peca(arquivo, lat, g)[2] for g in _guids(guids)])


def _valor(nome, v):
    x = edicao._num(v, nome, PropriedadeInvalida)
    if not {"altura": 0 < x <= 100, "deslocamento": abs(x) <= 1000, "peitoril": 0 <= x <= 1000}.get(nome, False):
        raise PropriedadeInvalida(f"{nome} fora da faixa")
    return x


def _nome(e):  # peça sem nome é chamada pelo que é
    return e.Name or _classe(e).capitalize()


def _caber(e, peit, alt, h):
    """(peitoril, altura, Problema ou None) para o vão caber numa parede de altura `h`."""
    if peit + alt <= h + 1e-6:
        return peit, alt, None
    alt1 = min(alt, h)
    if alt1 < ES.ALTURA_LIM[0] - 1e-6:
        raise PropriedadeInvalida(f"{_nome(e)}: a parede fica baixa demais para porta ou janela")
    peit1 = max(0.0, min(peit, h - alt1))
    texto = f"{_nome(e)} não cabe na altura da parede"
    return peit1, alt1, Problema(e.GlobalId, e.Name or "", texto)


_DADOS = ("Description", "OperationType", "PartitioningType", "ConstructionType",
          "UserDefinedOperationType", "UserDefinedPartitioningType")


def _sem_ids(ent):  # conteúdo de um pset, para comparar entre tipos
    d = ent.get_info(include_identifier=False, recursive=True)
    return repr([(c, v) for c, v in d.items() if c not in ("GlobalId", "OwnerHistory")])


def _dados_tipo(tp):  # o que _levar_dados copia
    return ([getattr(tp, a, None) for a in _DADOS],
            sorted(_sem_ids(p) for p in tp.HasPropertySets or () if p.Name != ES._PSET))


def _tipo_com_altura(f, cat, atual, largura, altura):
    material = ES._mat_tipo(atual) if atual is not None else None
    usados = set()
    for t in ES.listar_tipos(f, cat):
        usados.add(t.nome.strip())
        if t.editavel and t.material == material and _iguais(t.largura, largura) and _iguais(t.altura, altura):
            tp = f.by_guid(t.guid)
            if atual is None or _dados_tipo(tp) == _dados_tipo(atual):
                return tp
    base = f"{cat.capitalize()} {round(largura * 100)}x{round(altura * 100)}"
    nome, n = base, 1
    while nome in usados:
        n += 1
        nome = f"{base} {n}"
    return ES._novo_tipo(f, cat, nome, largura, altura, material)


def _levar_dados(f, velho, novo):  # o que o usuário ou o fabricante pôs no tipo, em cópias
    for a in _DADOS:
        if getattr(velho, a, None) is not None:
            setattr(novo, a, getattr(velho, a))
    fora = [*edicao._EXCLUIR_UNIDADES, "IfcOwnerHistory"]
    extras = [UE.copy_deep(f, p, exclude=fora) for p in velho.HasPropertySets or () if p.Name != ES._PSET]
    novo.HasPropertySets = [*novo.HasPropertySets, *extras]


def _trocar_tipo_vao(f, e, op, largura, altura):
    cat, velho = ES._cat_de_ent(e), ES.UE.get_type(e)
    existentes = {t.guid for t in ES.listar_tipos(f, cat)}
    tp = _tipo_com_altura(f, cat, velho, largura, altura)
    if velho is not None and tp.GlobalId not in existentes:
        _levar_dados(f, velho, tp)
    nome_velho = velho.Name if velho is not None else None
    PA._vincular(f, e, tp)
    if e.Name == nome_velho:  # nome dado pelo usuário fica
        e.Name = tp.Name
    if op.Name == f"Vão {nome_velho}":
        op.Name = f"Vão {tp.Name}"


def _planejar_parede(f, dados, pedido, problemas):
    geo, tp, abw, i, r, topo = dados
    nova = geo._replace(altura=pedido.get("altura", geo.altura), base=pedido.get("deslocamento", geo.base))
    registro = None
    if topo and nova.base != geo.base:  # o topo fica no nível
        nova = nova._replace(altura=ET._altura_presa(f, ET._niveis(f), geo.nivel, nova.base, topo, 0.0, "da parede"))
        if r.get("invertida"):
            registro = (i, {**r, "invertida": False})
    if _iguais(nova.altura, geo.altura) and _iguais(nova.base, geo.base):
        return None
    if round(nova.altura * PA._k(f), 6) <= 0:
        raise PropriedadeInvalida("altura some na unidade do arquivo")
    vaos, trocas = [], []
    for cat, el, op, _w, _b, s0, s1, peit, alt, ab_esq, dob_ini, _tp in abw:
        peit1, alt1, prob = _caber(el, peit, alt, nova.altura)
        if prob:
            problemas.append(prob)
        if not _iguais(alt1, alt):
            trocas.append((el, op, s1 - s0, alt1))
        vaos.append((cat, el, op, (s0 + s1) / 2.0, s1 - s0, alt1, peit1, ab_esq, dob_ini))
    return nova, tp, vaos, trocas, registro


def _planejar_vao(f, d, pedido, problemas):
    cat, e, op, w, base, s0, s1, peit, alt, ab_esq, dob_ini, _tp = d
    if _iguais(pedido["peitoril"], peit):
        return None
    peit1, alt1, prob = _caber(e, pedido["peitoril"], alt, float(base[4].Depth) / base[0])
    if prob:
        problemas.append(prob)
    if _iguais(peit1, peit) and _iguais(alt1, alt):
        return None
    troca = None if _iguais(alt1, alt) else (e, op, s1 - s0, alt1)
    return (e, op, w, base, cat, (s0 + s1) / 2.0, s1 - s0, alt1, peit1, ab_esq, dob_ini), troca


def _planejar_estrutura(f, cl, dados, pedido):
    g, i, r, topo = dados
    campo = "deslocamento" if cl == "viga" else "base"
    novo, op = {}, None
    if "deslocamento" in pedido:
        novo[campo] = pedido["deslocamento"]
    if "altura" in pedido:
        novo["altura"] = pedido["altura"]
    g1 = g._replace(**novo)
    if topo and g1.base != g.base:
        g1 = g1._replace(altura=ET._altura_presa(f, ET._niveis(f), g.nivel, g1.base, topo, r["deslocamento_topo"]))
        if r["invertida"]:
            op = (i, {**r, "invertida": False})
    if all(_iguais(a, b) for a, b in zip(g, g1)):
        return None
    if cl == "pilar" and round(g1.altura * PA._k(f), 6) <= 0:
        raise PropriedadeInvalida("altura some na unidade do arquivo")
    if cl == "viga" and ET._reg_ok(r, "viga"):
        op = (i, {**r, "ref_nivel": g1.nivel, "deslocamento_topo": g1.deslocamento})
    return g1, op


def _planejar_laje(cl, dados, pedido):
    g, tp, fam = dados
    desl = pedido["deslocamento"]
    if cl == "forro" and not 0 < desl:
        raise PropriedadeInvalida("o forro precisa ficar acima do piso do nível")
    return None if _iguais(desl, g.deslocamento) else (g._replace(deslocamento=desl), tp, fam)


def mudar(sessao, historico, guids, *, continuar=False, **campos):
    """Tudo num passo só; None se nada mudou. Planeja e valida antes de abrir a transação."""
    gs = _guids(guids)
    pedido = {c: _texto(c, v) if c in _TEXTOS else _valor(c, v) for c, v in campos.items() if v is not None}
    medidas = {c: v for c, v in pedido.items() if c not in _TEXTOS}
    if not gs or not pedido:
        return None
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        try:
            pecas = [(g, *_ler_peca(f, historico._lat, g)) for g in gs]
            comum = _combinar([p[3] for p in pecas])
            for c in pedido:
                if c not in comum or not comum[c].editavel:
                    raise PropriedadeInvalida(f"{c} não edita: {comum[c].motivo if c in comum else 'nem toda peça tem'}")
            paredes, lajes, estrutura, vaos, problemas = [], [], [], [], []
            textos = [(g, novos) for g, _cl, _dados, lido in pecas
                      if (novos := {c: v for c, v in pedido.items() if c in _TEXTOS and lido[c].valor != v})]
            for g, cl, dados, _campos in pecas if medidas else ():
                if cl == "parede":
                    if plano := _planejar_parede(f, dados, pedido, problemas):
                        paredes.append((g, *plano))
                elif cl in ("piso", "forro"):
                    if plano := _planejar_laje(cl, dados, pedido):
                        lajes.append((g, *plano))
                elif cl in ("pilar", "viga"):
                    if plano := _planejar_estrutura(f, cl, dados, pedido):
                        estrutura.append((g, cl == "viga", *plano))
                elif plano := _planejar_vao(f, dados, pedido, problemas):
                    vaos.append(plano)
            if problemas and not continuar:
                raise PrecisaContinuar(problemas)
            if not (paredes or lajes or estrutura or vaos or textos):
                return None
            muros = [p[0] for p in paredes]
            juntas = juncoes.afetar(f, muros) if muros else set()
            with historico.transacao(esc, rotulo="Editar propriedades") as t:
                for g, nova, tp, abw, trocas, registro in paredes:
                    for el, op, largura, altura in trocas:
                        _trocar_tipo_vao(f, el, op, largura, altura)
                    edicao._regravar_parede(f, f.by_guid(g), nova, tp, abw, ES)
                    if registro:
                        t.lado.alterar("paredes", *registro)
                for g, nova, tp, fam in lajes:
                    PI._regravar(f, f.by_guid(g), nova, tp, fam)
                for g, viga, g1, registro in estrutura:
                    ET._regravar(f, f.by_guid(g), g1, viga, f.by_guid(g1.nivel))
                    if registro:
                        t.lado.alterar("estrutura", *registro)
                for par, troca in vaos:
                    if troca:
                        _trocar_tipo_vao(f, *troca)
                    ES._regravar_par(f, *par)
                if muros:
                    juncoes.resolver(f, t.lado, juntas)
                    PI.seguir_paredes(f, t.lado, muros)
                elif vaos:
                    ES._seguir_rodapes(f, t.lado)
                for g, novos in textos:  # por último: a troca de tipo pode mexer no nome
                    e = f.by_guid(g)
                    if "nome" in novos:
                        e.Name = novos["nome"]
                    if "descricao" in novos:
                        e.Description = novos["descricao"] or None
                    if "observacoes" in novos:
                        _observar(f, e, novos["observacoes"])
        except (PropriedadeInvalida, HistoricoQuebrado):
            raise
        except _ERROS as err:
            raise PropriedadeInvalida(str(err)) from err
    return t.resumo
