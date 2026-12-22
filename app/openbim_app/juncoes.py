# SPDX-License-Identifier: AGPL-3.0-or-later
"""Junções de parede L, T e X (spec F2-S04c): só o contorno do Body muda; eixo, usage e vãos ficam como desenhados.
Contas em metros, no mundo. Ponta 0 = p1, ponta 1 = p2."""
import math
from types import SimpleNamespace

import ifcopenshell.util.element
import ifcopenshell.util.placement as U
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

from openbim_app import paredes as PA
from openbim_app.estado_projeto import EstadoProjetoInvalido, codificar_guid_id

TOL_JUNTA = 0.10
_SEN_10 = math.sin(math.radians(10))
_SEN_PARALELO = 1e-3  # abaixo disso o bico não tem fim
_GRANDE = 1000.0
_PONTA = ("ATSTART", "ATEND")


def bloqueios(lado, guid):
    try:
        r = lado.obter("juncoes", codificar_guid_id(guid)) or {}
    except EstadoProjetoInvalido:
        r = {}
    return {k: r.get(k) is True for k in ("inicio", "fim", "meio")}


def vizinhas(f, guids):
    """Paredes ligadas às `guids` por relação nossa. Chamar ANTES de apagar."""
    gs = set(guids)
    return {x.GlobalId for w in f.by_type("IfcWall") if w.GlobalId in gs for x in _ligadas(w)} - gs


def _material(w):
    m = ifcopenshell.util.element.get_material(w)
    return m.ForLayerSet.MaterialLayers[0].Material if m is not None and m.is_a("IfcMaterialLayerSetUsage") else m


def pares_unidos(f):
    """{frozenset({g1, g2})} das juntas por relação nossa com o mesmo material."""
    return {frozenset((r.RelatingElement.GlobalId, r.RelatedElement.GlobalId))
            for r in f.by_type("IfcRelConnectsPathElements")
            if r.Description == PA.JUNCAO and _material(r.RelatingElement) == _material(r.RelatedElement)}


def afetar(f, guids):
    """`mexidas` para o resolver: as `guids` e as vizinhas. Chamar antes de mexer."""
    return set(guids) | vizinhas(f, guids)


def nao_juntar(sessao, historico, guid, ponta, bloquear=True):
    """Bloqueia (ou libera) a junção numa ponta. Um passo; None se nada muda."""
    if not isinstance(guid, str) or ponta not in ("inicio", "fim") or not isinstance(bloquear, bool):
        raise PA.ParedeInvalida("parede ou ponta inválida")
    try:
        i = codificar_guid_id(guid)
    except EstadoProjetoInvalido as e:
        raise PA.ParedeInvalida("GlobalId fora do padrão: sem registro possível") from e
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        PA._ent(f, guid, "IfcWall", "parede")
        atual = bloqueios(historico._lat, guid)
        if atual[ponta] == bloquear:
            return None
        novo, mexidas = {**atual, ponta: bloquear}, afetar(f, [guid])
        with historico.transacao(esc, rotulo="Não juntar nesta ponta" if bloquear else "Permitir juntar") as t:
            if not any(novo.values()):
                t.lado.apagar("juncoes", i)
            else:
                (t.lado.criar if t.lado.obter("juncoes", i) is None else t.lado.alterar)("juncoes", i, {"versao": 1, **novo})
            resolver(f, t.lado, mexidas)
    return t.resumo


def _perp(v):
    return np.array((-v[1], v[0]))


def _x(a, b):
    return float(a[0] * b[1] - a[1] * b[0])


def _corta(p, u, q, m):  # ponto da reta p + s·u sobre a reta que passa em q com normal m
    return p + u * (np.dot(q - p, m) / np.dot(u, m))


def _ler(f, w, desenhado):
    try:
        mot, g = PA._analisar(f, w.GlobalId, permitir_abertura=True, desenhado=desenhado)
        if mot or g.tipo is None or PA._desenhado(f, w) is None:  # sem Axis e usage não há como desfazer a junção
            return None
    except Exception:  # noqa: BLE001  corpo estragado de fora não impede a ação nas outras
        return None
    a, b = np.array(g.p1), np.array(g.p2)
    comp = float(np.linalg.norm(b - a))
    u = (b - a) / comp
    n = _perp(u)
    c = a + n * (PA.LINHAS[g.linha] + 0.5) * g.espessura
    p = SimpleNamespace(w=w, guid=w.GlobalId, nivel=g.nivel, base=g.base, topo=g.base + g.altura, t=g.espessura,
                        h=g.espessura / 2, u=u, n=n, comp=comp, fim=(c, c + u * comp), fora=(-u, u))
    p.ret = [c - n * p.h, c + u * comp - n * p.h, c + u * comp + n * p.h, c + n * p.h]
    p.poli = Polygon(p.ret)
    return p


def _perto(a, b):
    return a.nivel == b.nivel and min(a.topo, b.topo) - max(a.base, b.base) > 1e-3 \
        and a.poli.distance(b.poli) <= TOL_JUNTA + 1e-9


def _chega(a, b):  # ("ponta", i, distância) | ("meio",) | None: a ponta de `a` contra as faces de `b`
    c, den = a.fim[0], float(np.dot(a.u, b.n))
    s0, s1 = sorted((o - float(np.dot(c - b.fim[0], b.n))) / den for o in (-b.h, b.h))
    medidas = ((-s1, s0, 0.0), (s0 - a.comp, a.comp - s1, a.comp))  # (falta, sobra, posição da ponta)
    tol = TOL_JUNTA + 1e-9
    ok = [("ponta", i, abs((s0 + s1) / 2 - s)) for i, (falta, sobra, s) in enumerate(medidas) if falta <= tol and sobra <= tol]
    if ok:
        return min(ok, key=lambda x: x[2])
    return ("meio",) if all(m[1] > tol for m in medidas) else None


def _par(a, b):
    """("L"|"R", ponta_a, ponta_b) | ("T", parede que chega, ponta, contínua, distância) | ("X",) | None."""
    sen = abs(_x(a.u, b.u))
    if sen < _SEN_10:
        for i in (0, 1):
            for j in (0, 1):
                d = b.fim[j] - a.fim[i]
                if np.dot(a.fora[i], b.fora[j]) < 0 and np.linalg.norm(d) <= TOL_JUNTA + 1e-9:  # continuação em linha
                    return ("R", i, j) if abs(a.t - b.t) <= 1e-6 and abs(_x(d, a.u)) <= 1e-3 else None
        if sen < _SEN_PARALELO:
            return None
    ca, cb = _chega(a, b), _chega(b, a)
    if ca is None or cb is None:
        return None
    if ca[0] == cb[0] == "ponta":
        return "L", ca[1], cb[1]
    if ca[0] == "ponta":
        return "T", a, ca[1], b, ca[2]
    if cb[0] == "ponta":
        return "T", b, cb[1], a, cb[2]
    return ("X",)


def _ordem(p):
    return -round(p.t, 6), p.w.id()


def _quem_passa(a, b):  # no L: quem cobre sozinho a altura da outra; senão a mais grossa; senão a mais antiga
    cobre = [x.base <= y.base + 1e-3 and x.topo >= y.topo - 1e-3 for x, y in ((a, b), (b, a))]
    if cobre[0] != cobre[1]:
        return (a, b) if cobre[0] else (b, a)
    return tuple(sorted((a, b), key=_ordem))


def _metade(p, ponta, direita, esquerda):
    """(polígono, posições ao longo da parede) do corte da ponta; `direita`/`esquerda` = pontos nas faces -h/+h.
    O polígono vai do corte até além da outra ponta: o corpo é a interseção das duas pontas. None se degenera."""
    longe = p.fim[1 - ponta] + p.fora[1 - ponta] * _GRANDE
    poli = Polygon([longe - p.n * p.h, direita, esquerda, longe + p.n * p.h])
    return (poli, [float(np.dot(q - p.fim[0], p.u)) for q in (direita, esquerda)]) if poli.is_valid else None


def _reta_da_ponta(p, ponta):
    return _metade(p, ponta, p.fim[ponta] - p.n * p.h, p.fim[ponta] + p.n * p.h)


def _cabe(p, ponta, metade, outra):  # o corte não passa do corte (ou da ponta desenhada) do outro lado, em nenhuma face
    outra = outra or _reta_da_ponta(p, 1 - ponta)
    ini, fim = (outra, metade) if ponta else (metade, outra)
    return all(b - a > 1e-6 for a, b in zip(ini[1], fim[1]))


def _por_reta(p, ponta, q, m):
    return _metade(p, ponta, *(_corta(p.fim[ponta] + p.n * o, p.u, q, m) for o in (-p.h, p.h)))


def _dois(a, i, b, j, tipo):  # L ou R: {(guid, ponta): metade}, (quem passa, ponta, quem cede, ponta)
    if tipo == "R":
        a, i, b, j = (a, i, b, j) if a.w.id() < b.w.id() else (b, j, a, i)
        q, m = (a.fim[i] + b.fim[j]) / 2, b.fora[j] - a.fora[i]  # bissetriz
        metades = {(a.guid, i): _por_reta(a, i, q, m), (b.guid, j): _por_reta(b, j, q, m)}
    else:
        p, c = _quem_passa(a, b)
        a, i, b, j = (a, i, b, j) if p is a else (b, j, a, i)
        fora = -np.copysign(b.h, np.dot(-a.fora[i], b.n))  # face de fora de quem cede
        dentro = np.copysign(a.h, np.dot(-b.fora[j], a.n))  # face de dentro de quem passa
        metades = {(a.guid, i): _por_reta(a, i, b.fim[0] + b.n * fora, b.n),
                   (b.guid, j): _por_reta(b, j, a.fim[0] + a.n * dentro, a.n)}
    return metades, [(a, _PONTA[i], b, _PONTA[j])]


def _no(membros, pares):  # 3 ou mais pontas: membros = [(parede, ponta)], pares = [(tipo, a, i, b, j)]
    v = {p.guid: -p.fora[i] for p, i in membros}
    reta = {}
    for tipo, a, _i, b, _j in pares:
        if tipo == "R":
            reta[a.guid], reta[b.guid] = b.guid, a.guid
    comum = np.mean([p.fim[i] for p, i in membros], axis=0)
    for p, i in membros[1:]:
        o, k = membros[0]
        if abs(_x(o.u, p.u)) > _SEN_10:
            comum = _corta(o.fim[k], o.u, p.fim[i], p.n)
            break
    roda = sorted(membros, key=lambda m: math.atan2(v[m[0].guid][1], v[m[0].guid][0]))
    cantos = []  # entre a face esquerda de cada uma e a direita da seguinte
    for n, (p, i) in enumerate(roda):
        s, j = roda[(n + 1) % len(roda)]
        a, b = p.fim[i] + _perp(v[p.guid]) * p.h, s.fim[j] - _perp(v[s.guid]) * s.h
        sen = abs(_x(p.u, s.u))
        if sen < _SEN_PARALELO or (sen < _SEN_10 and np.dot(v[p.guid], v[s.guid]) < 0):
            cantos.append([a + v[p.guid] * np.dot(comum - a, v[p.guid]), b + v[s.guid] * np.dot(comum - b, v[s.guid])])
        else:
            x = _corta(a, v[p.guid], b, _perp(v[s.guid]))
            cantos.append([x, x])
    centro = Polygon([q for c in cantos for q in c]).buffer(0)
    pecas = {}
    for n, (p, i) in enumerate(roda):
        d, e = cantos[n - 1][1], cantos[n][0]  # direita e esquerda olhando do nó para a parede
        pecas[p.guid] = _metade(p, i, *((e, d) if i else (d, e)))  # direita = face -h
    prioridade = sorted((p for p, _ in membros), key=lambda p: (p.guid not in reta, *_ordem(p)))
    usado, regioes = Polygon(), {}
    for p in prioridade:
        c, lado = p.fim[0], p.n * p.h
        faixa = Polygon([c - p.u * _GRANDE - lado, c + p.u * _GRANDE - lado, c + p.u * _GRANDE + lado, c - p.u * _GRANDE + lado])
        if p.guid in reta:  # alinhadas se dividem na perpendicular do ponto comum
            m = v[p.guid] - v[reta[p.guid]]
            m = m / np.linalg.norm(m) * _GRANDE
            t = _perp(m)
            faixa = faixa.intersection(Polygon([comum + t, comum + t + m, comum - t + m, comum - t]))
        regioes[p.guid] = centro.intersection(faixa).difference(usado)
        usado = usado.union(regioes[p.guid])
    primeiro = prioridade[0].guid
    regioes[primeiro] = regioes[primeiro].union(centro.difference(usado))
    metades = {(p.guid, i): pecas[p.guid] and (unary_union([pecas[p.guid][0], regioes[p.guid].buffer(1e-9, join_style=2)]),
                                               pecas[p.guid][1])
               for p, i in membros}
    pos = {p.guid: n for n, p in enumerate(prioridade)}
    rels = []
    for _tipo, a, i, b, j in pares:
        a, i, b, j = (a, i, b, j) if pos[a.guid] < pos[b.guid] else (b, j, a, i)
        rels.append((a, _PONTA[i], b, _PONTA[j]))
    return metades, rels


def _juncoes(paredes, lado, afetadas):
    """(metades {(guid, ponta): metade}, relações [(quem passa, ponta, quem cede, ponta)])."""
    bl = {p.guid: bloqueios(lado, p.guid) for p in paredes}
    livre = lambda p, i: not bl[p.guid]["fim" if i else "inicio"]  # noqa: E731
    pontas, tes, xis = [], {}, []
    for n, a in enumerate(paredes):
        for b in paredes[n + 1:]:
            # par sem relação só nasce se os dois corpos vão ser regravados
            ligado = b.guid in {x.GlobalId for x in _ligadas(a.w)}
            r = (ligado or {a.guid, b.guid} <= afetadas) and _perto(a, b) and _par(a, b)
            if not r:
                continue
            if r[0] == "X":
                if not (bl[a.guid]["meio"] or bl[b.guid]["meio"]):
                    xis.append(tuple(sorted((a, b), key=_ordem)))
            elif r[0] == "T":
                _, chega, i, cont, dist = r
                if livre(chega, i):
                    tes.setdefault((chega.guid, i), []).append((dist, cont.w.id(), chega, cont))
            elif livre(a, r[1]) and livre(b, r[2]):
                pontas.append((r[0], a, r[1], b, r[2]))
    conts = {k: {c.guid for *_, c in v} for k, v in tes.items()}
    pontas = [x for x in pontas  # duas pontas em T na mesma contínua ligam-se só a ela
              if not conts.get((x[1].guid, x[2]), set()) & conts.get((x[3].guid, x[4]), set())]
    grupos = []  # [{(guid, ponta)}]
    for _t, a, i, b, j in pontas:
        novo = {(a.guid, i), (b.guid, j)}
        for g in [g for g in grupos if g & novo]:
            novo |= g
            grupos.remove(g)
        grupos.append(novo)
    metades, rels = {}, [(a, "ATPATH", b, "ATPATH") for a, b in xis]

    por_guid = {p.guid: p for p in paredes}

    def aceitar(m, r):  # shortcut: corte que não cabe na parede (ângulo muito fechado) não junta
        if all(x is not None and _cabe(por_guid[g], i, x, metades.get((g, 1 - i))) for (g, i), x in m.items()):
            metades.update(m)
            rels.extend(r)

    for g in grupos:
        dele = [x for x in pontas if (x[1].guid, x[2]) in g]
        membros = list({(p.guid, i): (p, i) for _t, a, i0, b, j in dele for p, i in ((a, i0), (b, j))}.values())
        if len(membros) == 2:
            tipo, a, i, b, j = dele[0]
            aceitar(*_dois(a, i, b, j, tipo))
        elif len({p.guid for p, _ in membros}) == len(membros):
            aceitar(*_no(membros, dele))
    for (guid, i), lista in tes.items():
        if any((guid, i) in g for g in grupos):
            continue
        _, _, a, c = min(lista, key=lambda x: x[:2])
        face = np.copysign(c.h, np.dot(-a.fora[i], c.n))
        aceitar({(guid, i): _por_reta(a, i, c.fim[0] + c.n * face, c.n)},
                [(c, "ATPATH", a, _PONTA[i])])
    return metades, rels


def _contorno(p, metades):  # pontos (mundo, m) do corpo; sem junção, o retângulo desenhado
    if (p.guid, 0) not in metades and (p.guid, 1) not in metades:
        return p.ret
    a, b = (metades.get((p.guid, i)) or _reta_da_ponta(p, i) for i in (0, 1))
    poli = a[0].intersection(b[0]).simplify(1e-7)
    if poli.geom_type != "Polygon" or poli.interiors or not poli.is_valid or poli.is_empty:
        return p.ret
    return [np.array(q) for q in poli.exterior.coords[:-1]]


def _regravar_curva(f, p, pts):  # troca só a curva do perfil e apaga a antiga; True se mudou
    k = PA._k(f)
    ex = PA._corpo(f, p.guid)
    m = U.get_local_placement(p.w.ObjectPlacement)
    if ex.Position:
        m = m @ U.get_axis2placement(ex.Position)
    perfil = ex.SweptArea
    if perfil.is_a() != "IfcArbitraryClosedProfileDef" and pts is p.ret:
        return False  # retângulo de outro programa sem junção: não se toca
    if perfil.is_a() == "IfcArbitraryClosedProfileDef":
        c = perfil.OuterCurve
        velhos = [q.Coordinates for q in c.Points] if c.is_a("IfcPolyline") else c.Points.CoordList
        atual = Polygon([(m @ (q[0], q[1], 0.0, 1.0))[:2] / k for q in velhos])
        if atual.symmetric_difference(Polygon(pts)).area < 1e-8:
            return False
    inv = np.linalg.inv(m)
    loc = [(inv @ (q[0] * k, q[1] * k, m[2, 3], 1.0))[:2] for q in pts]
    loc = [f.createIfcCartesianPoint([round(float(v), 6) for v in q]) for q in loc]
    curva = f.createIfcPolyline([*loc, loc[0]])
    if len(f.get_inverse(ex)) > 1:  # sólido ou perfil compartilhado: a parede ganha o seu
        novo = ifcopenshell.util.element.copy(f, ex)
        rep = next(r for r in p.w.Representation.Representations if r.RepresentationIdentifier == "Body")
        rep.Items = [novo]
        ex = novo
    if perfil.is_a() == "IfcArbitraryClosedProfileDef" and len(f.get_inverse(perfil)) == 1:
        velha, perfil.OuterCurve = perfil.OuterCurve, curva
    else:
        velha, ex.SweptArea = perfil, f.createIfcArbitraryClosedProfileDef("AREA", None, curva)
    ifcopenshell.util.element.remove_deep2(f, velha)
    return True


def _ligadas(w):
    return [x for r in PA.unioes(w) for x in (r.RelatingElement, r.RelatedElement) if x != w]


def resolver(f, lado, mexidas, tinham=()):
    """Dentro da transação: refaz relações e contornos das paredes `mexidas` e das vizinhas. Devolve os guids regravados."""
    mexidas = set(mexidas)
    tinham = set(tinham)  # perderam a relação agora: só estas se leem pelo desenhado (de fora cortada segue travada)
    ws = {w.GlobalId: w for w in f.by_type("IfcWall")}
    lidas = {g: p for g, w in ws.items() if (p := _ler(f, w, g in tinham))}
    vizinhas_rel = {x.GlobalId for g in mexidas if g in ws for x in _ligadas(ws[g])}
    perto = lambda gs: {p.guid for p in lidas.values() for g in gs if g in lidas and p.guid != g and _perto(p, lidas[g])}  # noqa: E731
    afetadas = mexidas | vizinhas_rel | perto(mexidas)
    contexto = afetadas | perto(afetadas)
    contexto |= perto(contexto)
    metades, rels = _juncoes([lidas[g] for g in sorted(contexto & set(lidas), key=lambda g: lidas[g].w.id())], lado, afetadas)

    querem = {frozenset((a.guid, b.guid)): (a, ca, b, cb) for a, ca, b, cb in rels if {a.guid, b.guid} & afetadas}
    for r in list(dict.fromkeys(r for g in afetadas if g in ws for r in PA.unioes(ws[g]))):
        a, b = r.RelatingElement.GlobalId, r.RelatedElement.GlobalId
        novo = querem.pop(frozenset((a, b)), None)
        if novo:
            p, ca, s, cb = novo
            r.RelatingElement, r.RelatingConnectionType, r.RelatedElement, r.RelatedConnectionType = p.w, ca, s.w, cb
        elif a in lidas and b in lidas:  # parede travada: relação e corpo ficam
            dono = r.OwnerHistory
            f.remove(r)
            if dono:
                ifcopenshell.util.element.remove_deep2(f, dono)
    for a, ca, b, cb in querem.values():
        PA._rel(f, "IfcRelConnectsPathElements", Description=PA.JUNCAO, RelatingElement=a.w, RelatedElement=b.w,
                RelatingPriorities=[100], RelatedPriorities=[0], RelatingConnectionType=ca, RelatedConnectionType=cb)
    # shortcut: no X os dois corpos se sobrepõem (volume contado duas vezes); resolver na fatia de camadas
    return {g for g in afetadas if g in lidas and _regravar_curva(f, lidas[g], _contorno(lidas[g], metades))}
