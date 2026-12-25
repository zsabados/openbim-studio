# SPDX-License-Identifier: AGPL-3.0-or-later
"""Editar propriedades de várias peças num passo só (spec F2-S10). Sem Qt, metros. `ModeloOcupado` sobe para a tela."""
import math
from collections import namedtuple
from contextlib import contextmanager

import ifcopenshell.util.element as UE

from openbim_app import edicao, esquadrias as ES, estrutura as ET, juncoes, niveis as N, paredes as PA, pisos as PI, rodapes as RO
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


_ERROS = (PA.ParedeInvalida, PI.PisoInvalido, ES.EsquadriaInvalida, ET.EstruturaInvalida, RO.RodapeInvalido)
_CLASSES = (("IfcWall", "parede"), ("IfcColumn", "pilar"), ("IfcBeam", "viga"), ("IfcSlab", "piso"),
            ("IfcDoor", "porta"), ("IfcWindow", "janela"))
_SO_LEITURA = {"parede": ("espessura",), "piso": ("espessura",), "forro": ("espessura",), "pilar": ("secao",),
               "viga": ("secao",), "porta": ("largura", "altura", "nivel"), "janela": ("largura", "altura", "nivel"),
               "rodape": ("nivel",)}
_EDITA = {"parede": ("altura", "deslocamento", "tipo", "nivel"), "pilar": ("altura", "deslocamento", "tipo", "nivel"),
          "viga": ("deslocamento", "tipo", "nivel"), "piso": ("deslocamento", "tipo", "nivel"),
          "forro": ("deslocamento", "tipo", "nivel"),
          "porta": ("peitoril", "tipo"), "janela": ("peitoril", "tipo"), "rodape": ("tipo",)}


def _classe(e):
    if PI._eh(e, PI.FORRO):
        return "forro"
    if RO._eh(e):
        return "rodape"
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
            v = {"altura": geo.altura, "deslocamento": geo.base, "espessura": geo.espessura, "tipo": geo.tipo, "nivel": geo.nivel}
        elif cl in ("pilar", "viga"):
            g = (ET.ler_viga if cl == "viga" else ET.ler_pilar)(f, guid)
            i, r = _registro(lat, "estrutura", guid)
            topo = r["topo_nivel"] if cl == "pilar" and ET._reg_ok(r, "pilar") and r["topo_nivel"] in ET._niveis(f) else None
            presa = "topo preso ao nível de cima" if topo else ""
            dados = (g, i, r, topo)
            if cl == "pilar":
                v = {"altura": g.altura, "deslocamento": g.base, "secao": (g.forma, g.largura, g.profundidade, g.diametro),
                     "tipo": g.tipo}
            else:
                v = {"deslocamento": g.deslocamento, "secao": (g.largura, g.altura), "tipo": g.tipo}
            v["nivel"] = g.nivel
        elif cl in ("piso", "forro"):
            fam = PI.FORRO if cl == "forro" else PI.PISO
            g = PI.ler(f, guid, fam)
            tp = PI._ent_tipo(f, g.tipo, fam)
            camadas = PI._camadas_tp(f, tp, PA._k(f))
            dados = (g, tp, fam)
            v = {"deslocamento": g.deslocamento, "espessura": math.fsum(c.espessura for c in camadas), "tipo": g.tipo,
                 "nivel": g.nivel}
        elif cl == "rodape":
            g = RO.ler(f, guid)
            dados = (guid, *RO._com_registro(lat, [guid])[guid])
            v = {"tipo": g.tipo, "nivel": g.nivel}
        else:
            mot, d = ES._analisar(f, guid)
            if mot is not None:
                raise ES.EsquadriaInvalida(f"esquadria travada: {mot}")
            dados = d
            v = {"peitoril": d[7], "largura": d[6] - d[5], "altura": d[8], "tipo": d[11],
                 "nivel": d[3].ContainedInStructure[0].RelatingStructure.GlobalId}
    except _ERROS as err:
        return cl, None, {c: Campo(None, False, str(err)) for c in (*_EDITA[cl], *ro)}
    campos = {c: Campo(x, c not in ro, ("é o da parede" if c == "nivel" else "do tipo") if c in ro else "")
              for c, x in v.items()}
    pecas = [d[1] for d in abw] if cl == "parede" else [e] if cl in ("porta", "janela") else []
    if any(ES.desenho_proprio(x) for x in pecas):  # trocar o tipo redesenharia
        campos["tipo"] = Campo(v["tipo"], False, ES.PROPRIO)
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


def _comum(pecas):  # pecas = [(classe, campos)]; tipo só entre peças da mesma classe
    comum = _combinar([campos for _cl, campos in pecas])
    if len({cl for cl, _campos in pecas}) > 1:
        comum.pop("tipo", None)
    return comum


def _parede_de(e, cl):  # GlobalId da parede da porta, janela ou rodapé
    if cl == "rodape":
        rels = getattr(e, "CoversElements", None) or getattr(e, "Covers", None) or ()
    elif cl in ("porta", "janela"):
        rels = [v for r in e.FillsVoids if r.RelatingOpeningElement for v in r.RelatingOpeningElement.VoidsElements]
    else:
        rels = ()
    return getattr(rels[0].RelatingBuildingElement, "GlobalId", None) if rels else None


def _ler_pecas(f, lat, guids):
    """[(guid, classe, dados, campos)]. Parede selecionada leva o que é dela: o nível dessas peças é o campo dela."""
    pecas = [(g, *_ler_peca(f, lat, g)) for g in guids]
    muros = {g: campos["nivel"] for g, cl, _dados, campos in pecas if cl == "parede"}
    for i, (g, cl, dados, campos) in enumerate(pecas if muros else ()):
        w = _parede_de(f.by_guid(g), cl)
        if w in muros:
            pecas[i] = (g, cl, dados, {**campos, "nivel": muros[w]})
    return pecas


def _guids(guids):
    return edicao._guids_lista(guids, PropriedadeInvalida)


def ler(arquivo, lateral, guids):
    """{campo: Campo} só dos campos que todas as peças têm. `lateral`: Historico ou Lateral."""
    lat = getattr(lateral, "_lat", lateral)
    return _comum([(p[1], p[3]) for p in _ler_pecas(arquivo, lat, _guids(guids))])


def _valor(nome, v):
    if nome in ("tipo", "nivel"):
        if isinstance(v, str) and v:
            return v
        raise PropriedadeInvalida(f"{nome} inválido")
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
    if alt1 < alt - 1e-6 and ES.desenho_proprio(e):
        raise PropriedadeInvalida(f"{_nome(e)}: não dá para encurtar {ES.PROPRIO}")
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


def _tipo_novo(f, cl, guid):
    """(tipo, medidas que a peça passa a ter). Recusa tipo de outra classe ou sem medida."""
    if cl == "parede":
        tp = PA._ent(f, guid, "IfcWallType", "tipo")
        cam = PA._camadas(f, tp)[1]
        esp = math.fsum(c[1] for c in cam)
        if not 0.01 <= esp <= 2.0:
            raise PropriedadeInvalida("espessura do tipo fora de 0,01 a 2,00 m")
        return tp, (esp, len(cam))
    if cl in ("piso", "forro"):
        tp = PI._ent_tipo(f, guid, PI.FORRO if cl == "forro" else PI.PISO)
        if not round(math.fsum(c.espessura for c in PI._camadas_tp(f, tp, PA._k(f))) * PA._k(f), 6) > 0:
            raise PropriedadeInvalida("espessura some na unidade do arquivo")
        return tp, ()
    if cl in ("pilar", "viga"):
        tp = ET._ent(f, guid, "IfcBeamType" if cl == "viga" else "IfcColumnType", "tipo")
        try:
            sec = ET._ler_secao_tipo(f, tp)
            if cl == "viga" and sec[0] != "retangular":
                raise PropriedadeInvalida("tipo de viga circular")
            ET._validar_forma_pilar(*sec[:4])
            ET._tipo_legivel(f, tp)
        except (KeyError, TypeError, AttributeError, StopIteration) as err:
            raise PropriedadeInvalida("tipo sem seção legível") from err
        return tp, sec
    if cl == "rodape":
        tp = RO._ent_tipo(f, guid)
        if not RO._ler_tipo(f, tp).editavel:
            raise PropriedadeInvalida("tipo sem medida")
        return tp, ()
    tp = ES._ent(f, guid, (ES._cls_tipo(f, cl),), "tipo")
    info = ES._ler_tipo_info(f, tp)
    if info is None or not info.editavel:
        raise PropriedadeInvalida("tipo sem medida")
    return tp, (info.largura, info.altura)


def _rebatizar(e, velho, tp):  # nome dado pelo usuário fica; `velho` = nome do tipo antes
    e.Name = tp.Name if e.Name == velho else e.Name


def _nome_tipo(e):
    return getattr(UE.get_type(e), "Name", None)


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
    ES._ligar_tipo(f, e, op, tp)


def _acima(cotas, nivel):
    return min(((c, g) for g, c in cotas.items() if c > cotas[nivel]), default=(None, None))[1]


def _planejar_parede(f, dados, pedido, problemas):
    geo, tp, abw, i, r, topo = dados
    nova = geo._replace(altura=pedido.get("altura", geo.altura), base=pedido.get("deslocamento", geo.base),
                        nivel=pedido.get("nivel", geo.nivel))
    if pedido.get("tipo", geo.tipo) != geo.tipo:
        tp, (esp, n) = _tipo_novo(f, "parede", pedido["tipo"])
        nova = nova._replace(tipo=tp.GlobalId, espessura=esp, invertida=geo.invertida and n > 1)
    registro = None
    if topo and (nova.base != geo.base or nova.nivel != geo.nivel):  # o topo fica no nível
        cotas = ET._niveis(f)
        alvo = topo
        if nova.nivel != geo.nivel and (topo == _acima(cotas, geo.nivel) or cotas[topo] <= cotas[nova.nivel]):
            alvo = _acima(cotas, nova.nivel)  # nível escolhido de propósito (não o de cima) fica
        if alvo is None:  # sem nível acima: solta e a altura fica
            registro = (i, None)
        else:
            nova = nova._replace(altura=ET._altura_presa(f, cotas, nova.nivel, nova.base, alvo, 0.0, "da parede"))
            if r.get("invertida") or alvo != topo:
                registro = (i, {**r, "topo_nivel": alvo, "invertida": False})
    if (_iguais(nova.altura, geo.altura) and _iguais(nova.base, geo.base) and nova.tipo == geo.tipo
            and nova.nivel == geo.nivel):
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


def _planejar_vaos(f, lista, pedido, problemas):
    """[(dados, tipo novo, rebaixar, posição, largura, altura, peitoril)] do que muda."""
    paredes = {}
    for d in lista:
        cat, e, _op, w, base, s0, s1, peit, alt, _ab, _dob, tp_g = d
        tp, larg1, alt1 = None, s1 - s0, alt
        if pedido.get("tipo", tp_g) != tp_g:
            tp, (larg1, alt1) = _tipo_novo(f, cat, pedido["tipo"])
        quer = pedido.get("peitoril", peit)
        if tp is None and _iguais(quer, peit):
            continue
        peit1, cabe, prob = _caber(e, quer, alt1, float(base[4].Depth) / base[0])
        if tp is None and _iguais(peit1, peit) and _iguais(cabe, alt):
            continue
        if larg1 > s1 - s0 + 1e-6 or peit1 + cabe > peit + alt + 1e-6:
            _sem_vao_sobreposto(f, w, base)
        rebaixar = not _iguais(cabe, alt1)
        paredes.setdefault(w.GlobalId, {})[e.GlobalId] = (d, tp, rebaixar, (s0 + s1) / 2.0, larg1, cabe, peit1)
        if prob:
            problemas.append(prob)
    for itens in paredes.values():
        if any(larg > d[6] - d[5] + 1e-6 for d, _tp, _r, _p, larg, _a, _pe in itens.values()):
            _abrir_espaco(f, itens, problemas)
    return [item for itens in paredes.values() for item in itens.values()]


def _sem_vao_sobreposto(f, w, base):
    """Vãos um acima do outro (arquivo importado): as contas são só ao longo da parede, então nenhum cresce."""
    ivs = [ES._intervalo_vao_na_parede(f, w, base, r.RelatedOpeningElement) for r in w.HasOpenings]
    if any(iv is None for iv in ivs):
        raise PropriedadeInvalida("há um vão na parede que não se consegue ler")
    ivs.sort(key=lambda iv: iv[0])
    fim = -math.inf
    for s0, s1, *_ in ivs:
        if s0 < fim - 1e-6:
            raise PropriedadeInvalida("há vãos um acima do outro na parede")
        fim = max(fim, s1)


def _abrir_espaco(f, itens, problemas):
    """Desliza os vãos da parede (1 cm das pontas e entre eles) sem trocar a ordem; muda `itens`."""
    w, base = next(iter(itens.values()))[0][3:5]
    k, x0, x1 = base[0], base[7], base[9]
    comp = (x1 - x0) / k
    vaos = []  # [início desejado, largura, centro, vão]
    for rel in w.HasOpenings:
        op = rel.RelatedOpeningElement
        fill = op.HasFillings[0].RelatedBuildingElement if op.HasFillings else None
        if fill is not None and fill.GlobalId in itens:
            centro, larg = itens[fill.GlobalId][3:5]
        else:
            iv = ES._intervalo_vao_na_parede(f, w, base, op)
            if iv is None:
                raise PropriedadeInvalida("há um vão na parede que não se consegue ler")
            centro, larg = (iv[0] + iv[1]) / 2.0, iv[1] - iv[0]
        vaos.append([centro - larg / 2.0, larg, centro, fill])
    vaos.sort(key=lambda v: v[2])
    fim = 0.0
    for v in vaos:  # empurra para o fim...
        v[0] = max(v[0], fim + ES.GAP_VAOS if fim else ES.MARGEM_MIN)
        fim = v[0] + v[1]
    limite = comp - ES.MARGEM_MIN
    for v in reversed(vaos):  # ...e devolve o que passou da ponta
        v[0] = min(v[0], limite - v[1])
        limite = v[0] - ES.GAP_VAOS
    if vaos[0][0] < ES.MARGEM_MIN - 1e-6:
        raise PropriedadeInvalida("as portas e janelas não cabem lado a lado na parede")
    for inicio, larg, centro, fill in vaos:
        if _iguais(inicio, centro - larg / 2.0):
            continue
        g = fill.GlobalId if fill is not None else None
        if g not in itens:
            mot, d = ES._analisar(f, g)
            if mot is not None:  # shortcut: vão vazio ou travado não anda, mesmo que outro arranjo servisse
                raise PropriedadeInvalida("um vão que precisaria andar está travado")
            itens[g] = (d, None, False, centro, larg, d[8], d[7])
        d, tp, rebaixar, _pos, larg1, alt1, peit1 = itens[g]
        itens[g] = (d, tp, rebaixar, inicio + larg / 2.0, larg1, alt1, peit1)
        if all(p.guid != g for p in problemas):
            problemas.append(Problema(g, fill.Name or "", f"{_nome(fill)} precisa mudar de lugar na parede"))


def _planejar_estrutura(f, cl, dados, pedido):
    g, i, r, topo = dados
    campo = "deslocamento" if cl == "viga" else "base"
    novo, op, tp = {}, None, None
    if pedido.get("tipo", g.tipo) != g.tipo:
        tp, sec = _tipo_novo(f, cl, pedido["tipo"])
        novo["tipo"] = tp.GlobalId
        if cl == "viga":
            novo.update(largura=sec[1], altura=sec[2])
        else:
            novo.update(zip(("forma", "largura", "profundidade", "diametro"), sec[:4]))
            if sec[0] == "circular":
                novo["rotacao"] = 0.0
    if "deslocamento" in pedido:
        novo[campo] = pedido["deslocamento"]
    if "altura" in pedido:
        novo["altura"] = pedido["altura"]
    if "nivel" in pedido:
        novo["nivel"] = pedido["nivel"]
    g1 = g._replace(**novo)
    if topo and (g1.base != g.base or g1.nivel != g.nivel):
        cotas = ET._niveis(f)
        alvo = topo if g1.nivel == g.nivel else _acima(cotas, g1.nivel)
        if alvo is None:
            op = (i, None)
        else:
            g1 = g1._replace(altura=ET._altura_presa(f, cotas, g1.nivel, g1.base, alvo, r["deslocamento_topo"]))
            if r["invertida"] or alvo != topo:
                op = (i, {**r, "topo_nivel": alvo, "invertida": False})
    if all(_iguais(a, b) for a, b in zip(g, g1)):
        return None
    if cl == "pilar" and round(g1.altura * PA._k(f), 6) <= 0:
        raise PropriedadeInvalida("altura some na unidade do arquivo")
    if cl == "viga" and ET._reg_ok(r, "viga"):
        op = (i, {**r, "ref_nivel": g1.nivel, "deslocamento_topo": g1.deslocamento})
    return g1, op, tp


def _planejar_laje(f, cl, dados, pedido):
    g, tp, fam = dados
    desl = pedido.get("deslocamento", g.deslocamento)
    if cl == "forro" and "deslocamento" in pedido and not 0 < desl:
        raise PropriedadeInvalida("o forro precisa ficar acima do piso do nível")
    guid = pedido.get("tipo", g.tipo)
    if guid != g.tipo:
        tp = _tipo_novo(f, cl, guid)[0]
    nivel = pedido.get("nivel", g.nivel)
    if guid == g.tipo and nivel == g.nivel and _iguais(desl, g.deslocamento):
        return None
    return g._replace(deslocamento=desl, tipo=tp.GlobalId, nivel=nivel), tp, fam


def _planejar_vinculos(f, lat, muros, lajes, nivel, problemas):
    """Pisos e forros ligados que ficam num nível diferente de alguma parede deles: [(coleção, id, registro solto)]."""
    def fim(g, vao):
        return nivel if g in vao else getattr(UE.get_container(edicao._por_guid(f, g)), "GlobalId", None) \
            if edicao._por_guid(f, g) is not None else None

    soltar = []
    for fam in (PI.PISO, PI.FORRO):
        for i, g, r in PI.registros(lat, fam.colecao):
            if edicao._por_guid(f, g) is None or not PI._reg_ok(r) or r["solto"]:
                continue
            if g not in lajes and not muros & set(r["paredes"]):
                continue
            meu = fim(g, lajes)
            if all(fim(w, muros) == meu for w in r["paredes"]):
                continue
            soltar.append((fam.colecao, i, {**r, "solto": True}))
            if g not in lajes:  # o escolhido pelo usuário solta sem perguntar
                e = f.by_guid(g)
                problemas.append(Problema(g, e.Name or "", f"{_nome(e)} fica no nível e se solta das paredes"))
    return soltar


def _z(w):  # z da base no mundo, unidade do arquivo
    return float(PA.U.get_local_placement(w.ObjectPlacement)[2, 3])


def _gravar_registro(lado, colecao, i, reg):  # None apaga
    lado.apagar(colecao, i) if reg is None else lado.alterar(colecao, i, reg)


def _gravar_pecas(f, t, paredes, lajes, estrutura, vaos):  # os planos de `_planejar_*`, dentro da transação
    for g, nova, tp, abw, trocas, registro in paredes:
        w = f.by_guid(g)
        n0, z0 = UE.get_container(w), _z(w)
        if nova.nivel != n0.GlobalId:  # antes de regravar, junções e pisos
            for e in (w, *(d[1] for d in abw)):
                PI.trocar_nivel(f, e, f.by_guid(nova.nivel))
        for el, op, largura, altura in trocas:
            _trocar_tipo_vao(f, el, op, largura, altura)
        velho = _nome_tipo(w)
        PA._vincular(f, w, tp)
        edicao._regravar_parede(f, w, nova, tp, abw, ES)
        _rebatizar(w, velho, tp)
        RO.acompanhar(f, w, z0, _z(w), n0, f.by_guid(nova.nivel))
        if registro:
            _gravar_registro(t.lado, "paredes", *registro)
    for g, nova, tp, fam in lajes:
        PI.trocar_nivel(f, f.by_guid(g), f.by_guid(nova.nivel))
        PI._regravar(f, f.by_guid(g), nova, tp, fam)
    for g, viga, g1, registro, tp in estrutura:
        if tp:
            ET._trocar_tipo(f, f.by_guid(g), tp, 8 if viga else 5)
        PI.trocar_nivel(f, f.by_guid(g), f.by_guid(g1.nivel))
        ET._regravar(f, f.by_guid(g), g1, viga, f.by_guid(g1.nivel))
        if registro:
            _gravar_registro(t.lado, "estrutura", *registro)
    for d, tp, rebaixar, pos, larg, alt, peit in vaos:
        cat, e, op, w, base = d[:5]
        if tp:  # primeiro o tipo pedido: o rebaixado copia os dados dele
            ES._ligar_tipo(f, e, op, tp)
        if rebaixar:
            _trocar_tipo_vao(f, e, op, larg, alt)
        ES._regravar_par(f, e, op, w, base, cat, pos, larg, alt, peit, d[9], d[10])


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
            if "nivel" in pedido:
                n = edicao._por_guid(f, pedido["nivel"])
                if n is None or not n.is_a("IfcBuildingStorey") or not N.nivel_ok(n):
                    raise PropriedadeInvalida("nível inexistente, sem posição ou inclinado")
            pecas = _ler_pecas(f, historico._lat, gs)
            comum = _comum([(p[1], p[3]) for p in pecas])
            for c in pedido:
                if c not in comum or not comum[c].editavel:
                    raise PropriedadeInvalida(f"{c} não edita: {comum[c].motivo if c in comum else 'nem toda peça tem'}")
            paredes, lajes, estrutura, portas, rodapes, problemas = [], [], [], [], [], []
            textos = [(g, novos) for g, _cl, _dados, lido in pecas
                      if (novos := {c: v for c, v in pedido.items() if c in _TEXTOS and lido[c].valor != v})]
            for g, cl, dados, _campos in pecas if medidas else ():
                if cl == "parede":
                    if plano := _planejar_parede(f, dados, pedido, problemas):
                        paredes.append((g, *plano))
                elif cl in ("piso", "forro"):
                    if plano := _planejar_laje(f, cl, dados, pedido):
                        lajes.append((g, *plano))
                elif cl in ("pilar", "viga"):
                    if plano := _planejar_estrutura(f, cl, dados, pedido):
                        estrutura.append((g, cl == "viga", *plano))
                elif cl == "rodape":
                    if "tipo" not in pedido:
                        continue
                    tp = _tipo_novo(f, cl, pedido["tipo"])[0]
                    if UE.get_type(f.by_guid(g)) != tp:
                        rodapes.append((*dados, tp))
                else:
                    portas.append(dados)
            vaos = _planejar_vaos(f, portas, pedido, problemas)
            soltar = []
            if "nivel" in pedido:
                mudam = [{p[0] for p in ps if p[1].nivel != dados[p[0]].nivel}
                         for dados, ps in (({g: d[0] for g, cl, d, _c in pecas if cl == "parede"}, paredes),
                                           ({g: d[0] for g, cl, d, _c in pecas if cl in ("piso", "forro")}, lajes))]
                soltar = _planejar_vinculos(f, historico._lat, *mudam, pedido["nivel"], problemas)
            if problemas and not continuar:
                raise PrecisaContinuar(problemas)
            if not (paredes or lajes or estrutura or vaos or rodapes or textos):
                return None
            muros = [p[0] for p in paredes]
            juntas = juncoes.afetar(f, muros) if muros else set()
            with historico.transacao(esc, rotulo="Editar propriedades") as t:
                for colecao, i, reg in soltar:  # antes de `seguir_paredes`
                    t.lado.alterar(colecao, i, reg)
                _gravar_pecas(f, t, paredes, lajes, estrutura, vaos)
                for g, i, r, tp in rodapes:
                    cov = f.by_guid(g)
                    velho = _nome_tipo(cov)
                    PA._vincular(f, cov, tp)
                    _rebatizar(cov, velho, tp)
                    RO._atualizar(f, t.lado, i, g, r, forcar=True)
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


@contextmanager
def _erros_altura():
    try:
        yield
    except (PropriedadeInvalida, HistoricoQuebrado):
        raise
    except _ERROS as err:
        raise PropriedadeInvalida(str(err)) from err


def _planos_altura(f, lat, gs, dz, continuar):
    """Planos de `_gravar_altura`, lidos do arquivo como está; None se não há o que mover."""
    gs = RO.fora_da_selecao(f, gs, PropriedadeInvalida)  # com a parede dele, só ela manda
    muros_sel = {g for g in gs if (e := edicao._por_guid(f, g)) is not None and e.is_a("IfcWall")}
    paredes, lajes, estrutura, vaos, problemas = [], [], [], [], []
    for g in gs:
        e = edicao._por_guid(f, g)
        if e is None:
            raise PropriedadeInvalida("item não encontrado no modelo")
        cl = _classe(e)
        w = _parede_de(e, cl)
        if w in muros_sel:
            continue
        try:
            _planejar_altura(f, lat, e, cl, w, dz, paredes, lajes, estrutura, vaos, problemas)
        except (PropriedadeInvalida, *_ERROS) as err:
            nome = e.Name or (cl or e.is_a()).capitalize()
            raise PropriedadeInvalida(str(err) if str(err).startswith(f"{nome}:") or str(err).startswith(f"{nome} ") else f"{nome}: {err}") from err
    if problemas and not continuar:
        raise PrecisaContinuar(problemas)
    if not (paredes or lajes or estrutura or vaos):
        return None
    return paredes, lajes, estrutura, vaos


def _gravar_altura(f, t, planos, juntas):
    paredes = planos[0]
    muros = [p[0] for p in paredes]
    _gravar_pecas(f, t, *planos)
    if muros:
        juncoes.resolver(f, t.lado, juntas)
        PI.seguir_paredes(f, t.lado, muros)
    elif planos[3]:
        ES._seguir_rodapes(f, t.lado)


def _juntas(f, planos):
    muros = [p[0] for p in planos[0]]
    return juncoes.afetar(f, muros) if muros else set()


def mover_altura(sessao, historico, guids, dz, *, continuar=False):
    """Cada peça soma `dz` (m) ao valor dela, num passo só, sem trocar de nível. None se não há o que mover."""
    dz = edicao._num(dz, "distância", PropriedadeInvalida)
    if abs(dz) > 1000:
        raise PropriedadeInvalida("distância fora da faixa")
    gs = _guids(guids)
    if not gs or not dz:
        return None
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        with _erros_altura():
            planos = _planos_altura(f, historico._lat, gs, dz, continuar)
            if planos is None:
                return None
            juntas = _juntas(f, planos)
            with historico.transacao(esc, rotulo="Mover") as t:
                _gravar_altura(f, t, planos, juntas)
    return t.resumo


def mover(sessao, historico, guids, vetor, *, desconectar=False, continuar=False):
    """Lados e altura (m) num passo "Mover" só: `edicao.mover` e depois `mover_altura`. None se nada anda."""
    if not isinstance(desconectar, bool):
        raise PropriedadeInvalida("desconectar inválido")
    if not isinstance(vetor, (list, tuple)) or len(vetor) != 3:
        raise PropriedadeInvalida("vetor inválido")
    v = edicao._metros((vetor[0], vetor[1], 0.0))
    dz = edicao._num(vetor[2], "distância", PropriedadeInvalida)
    if abs(dz) > 1000:
        raise PropriedadeInvalida("distância fora da faixa")
    gs = _guids(guids)
    if not gs or not any((*v, dz)):
        return None
    if not dz:
        return edicao.mover(sessao, historico, gs, v, desconectar=desconectar)
    if any(v):
        with sessao.escrever(espera=0.2) as esc:
            f = esc.arquivo
            lados = edicao._planejar_mover(f, historico, gs, v, desconectar)
            if lados is not None:
                # a altura é lida depois de gravar os lados, na mesma transação: recusa descarta tudo
                with historico.transacao(esc, rotulo="Mover") as t:
                    with edicao._erros_mover():
                        lados(t)
                    with _erros_altura():
                        planos = _planos_altura(f, historico._lat, gs, dz, continuar)
                        if planos is not None:
                            _gravar_altura(f, t, planos, _juntas(f, planos))
        if lados is not None:
            return t.resumo
    return mover_altura(sessao, historico, gs, dz, continuar=continuar)


def _planejar_altura(f, lat, e, cl, w, dz, paredes, lajes, estrutura, vaos, problemas):
    """Põe na lista certa o plano de subir ou descer uma peça `dz`."""
    if cl is None:
        raise PropriedadeInvalida("esta peça não se move na altura")
    hospede = f.by_guid(w) if cl in ("porta", "janela") and w else e
    rels = hospede.ContainedInStructure  # direta: peça dentro de um conjunto não muda de altura
    if len(rels) != 1 or not rels[0].RelatingStructure.is_a("IfcBuildingStorey"):
        raise PropriedadeInvalida("peça sem nível")
    g = e.GlobalId
    _cl, dados, campos = _ler_medidas(f, lat, g)
    if dados is None:
        raise PropriedadeInvalida(next(c.motivo for c in campos.values()))

    def soma(valor, campo="deslocamento"):
        x = valor + dz
        x = 0.0 if abs(x) <= 1e-6 else x  # 0,1 + 0,2 - 0,3 não dá zero
        if campo == "peitoril" and x < 0:
            raise PropriedadeInvalida("ficaria abaixo da base da parede")
        return {campo: _valor(campo, x)}

    if cl == "parede":
        if plano := _planejar_parede(f, dados, soma(dados[0].base), problemas):
            paredes.append((g, *plano))
    elif cl in ("piso", "forro"):
        if plano := _planejar_laje(f, cl, dados, soma(dados[0].deslocamento)):
            lajes.append((g, *plano))
    elif cl in ("pilar", "viga"):
        geo = dados[0]
        if plano := _planejar_estrutura(f, cl, dados, soma(geo.deslocamento if cl == "viga" else geo.base)):
            estrutura.append((g, cl == "viga", *plano))
    else:  # porta ou janela: o rodapé já saiu em `fora_da_selecao`
        pedido = soma(dados[7], "peitoril")
        antes = len(problemas)
        plano = _planejar_vaos(f, [dados], pedido, problemas)
        vaos += plano
        if not plano and len(problemas) == antes:  # já no topo: não sobe, mas pergunta
            base = dados[4]
            prob = _caber(e, pedido["peitoril"], dados[8], float(base[4].Depth) / base[0])[2]
            problemas.extend([prob] if prob else [])
