# SPDX-License-Identifier: AGPL-3.0-or-later
"""Junções de parede L, T e X (spec F2-S04c): só o contorno do Body muda; eixo, usage e vãos ficam como desenhados.
Contas em metros, no mundo. Ponta 0 = p1, ponta 1 = p2."""
import math
from types import SimpleNamespace

import ifcopenshell.util.element
import ifcopenshell.util.placement as U
import numpy as np
from shapely.geometry import LineString, Polygon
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
            if r.Description == PA.JUNCAO and r.RelatingElement != r.RelatedElement and _material(r.RelatingElement) == _material(r.RelatedElement)}


def tracos_visiveis(contornos, pares):
    """{guid: [polígonos (n,2)]} -> {guid: segmentos (m,4)}: só o trecho na borda da união do grupo ligado por `pares`."""
    grupos = {g: {g} for g in contornos}
    for par in pares:
        a, b = tuple(par)
        if a in grupos and b in grupos and grupos[a] is not grupos[b]:
            novo = grupos[a] | grupos[b]
            grupos.update(dict.fromkeys(novo, novo))
    bordas, saida = {}, {}
    for g, polis in contornos.items():
        aneis = [np.asarray(p, float) for p in polis if len(p) >= 3]
        chave = id(grupos[g])
        if len(grupos[g]) > 1 and chave not in bordas:
            bordas[chave] = _uniao([p for h in grupos[g] for p in contornos[h]]).boundary.buffer(1e-4)
        segs = []
        for p in aneis:
            for a, b in zip(p, np.roll(p, -1, axis=0)):
                if chave not in bordas:
                    segs.append((*a, *b))
                    continue
                resto = LineString((a, b)).intersection(bordas[chave])
                segs += [(*q, *r) for t in getattr(resto, "geoms", [resto]) if t.length > 5e-4
                         for q, r in zip(t.coords, t.coords[1:])]
        saida[g] = np.array(segs, float).reshape(-1, 4)
    return saida


def _uniao(polis):  # fecha frestas de arredondamento (0,1 mm) sem arredondar os cantos
    q = dict(join_style=2, mitre_limit=1000)
    return unary_union([Polygon(p).buffer(5e-5, **q) for p in polis if len(p) >= 3]).buffer(-5e-5, **q)


def linhas_escondidas(polis):
    """Trechos de contorno que ficam dentro da união: não se desenham."""
    return unary_union([Polygon(p).exterior for p in polis]).difference(_uniao(polis).boundary.buffer(1e-4))


def mesmo_plano(a, b):
    """(cortada, z_topo) de cada lado: une só se as duas são cortadas, ou as duas vistas de cima com o mesmo topo."""
    return (a[0] and b[0]) or (not a[0] and not b[0] and abs(a[1] - b[1]) < 1e-3)


def contorno_corpo(f, guid):
    """(z0, z1, anel (n,2)) do Body no mundo, em m."""
    k, w = PA._k(f), f.by_guid(guid)
    ex = PA._corpo(f, guid)
    m = U.get_local_placement(w.ObjectPlacement)
    if ex.Position:
        m = m @ U.get_axis2placement(ex.Position)
    if ex.SweptArea.is_a("IfcArbitraryClosedProfileDef"):
        c = ex.SweptArea.OuterCurve
        pts = [q.Coordinates for q in c.Points] if c.is_a("IfcPolyline") else c.Points.CoordList
    else:
        x0, y0, x1, y1, _ = PA._desenhado(f, w)
        m, pts = U.get_local_placement(w.ObjectPlacement), [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    anel = np.array([(m @ (q[0], q[1], 0.0, 1.0))[:2] for q in pts]) / k
    z0 = float(m[2, 3]) / k
    return z0, z0 + float(ex.Depth) / k, anel


def dados_planta(f, guids, altura_corte):
    """(pares que se desenham unidos, {guid: contorno (n,2) do Body no mundo, m}) das paredes `guids` de uma planta."""
    guids = set(guids)
    info = {}
    pares = [p for p in pares_unidos(f) if p <= guids]
    for g in {g for p in pares for g in p}:
        try:
            z0, z1, anel = contorno_corpo(f, g)
            info[g] = (z0 < altura_corte < z1, z1), anel
        except Exception:  # noqa: BLE001  corpo estragado de fora: a linha fica
            continue
    pares = {p for p in pares if all(g in info for g in p) and mesmo_plano(*(info[g][0] for g in p))}
    return pares, {g: info[g][1] for p in pares for g in p}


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
            from openbim_app import rodapes
            rodapes.seguir(f, t.lado)
    return t.resumo


def juntar_paredes(sessao, historico, guids, juntar):
    """Liga ou desliga a junção (as duas pontas e o meio) de paredes já criadas. Um passo; None se nada muda."""
    if not isinstance(guids, (list, tuple)) or not all(isinstance(g, str) for g in guids) or not isinstance(juntar, bool):
        raise PA.ParedeInvalida("guids ou juntar inválido")
    try:
        ids = {g: codificar_guid_id(g) for g in guids}
    except EstadoProjetoInvalido as e:
        raise PA.ParedeInvalida("GlobalId fora do padrão: sem registro possível") from e
    novo = dict.fromkeys(("inicio", "fim", "meio"), not juntar)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        for g in ids:
            PA._ent(f, g, "IfcWall", "parede")
        mudam = [g for g in ids if bloqueios(historico._lat, g) != novo]
        if not mudam:
            return None
        mexidas = afetar(f, mudam)
        with historico.transacao(esc, rotulo="Juntar paredes" if juntar else "Não juntar paredes") as t:
            for g in mudam:
                if juntar:
                    t.lado.apagar("juncoes", ids[g])
                else:
                    (t.lado.criar if t.lado.obter("juncoes", ids[g]) is None else t.lado.alterar)("juncoes", ids[g], {"versao": 1, **novo})
            resolver(f, t.lado, mexidas)
            from openbim_app import rodapes
            rodapes.seguir(f, t.lado)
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
        forma = w.Representation
        rep = next(r for r in forma.Representations if r.RepresentationIdentifier == "Body")
        if len(forma.ShapeOfProduct) > 1 or len(rep.OfProductRepresentation) > 1 \
                or sum(x.is_a("IfcRepresentation") for x in f.get_inverse(rep.Items[0])) > 1:
            return None  # mexer no corpo mudaria outra parede
    except Exception:  # noqa: BLE001  corpo estragado de fora não impede a ação nas outras
        return None
    a, b = np.array(g.p1), np.array(g.p2)
    comp = float(np.linalg.norm(b - a))
    u = (b - a) / comp
    n = _perp(u)
    cam = PA._camadas_geo(f, g.tipo, g.espessura)
    c = a + n * (PA.recuo(cam, g.linha, g.invertida) + g.espessura / 2)
    p = SimpleNamespace(w=w, guid=w.GlobalId, nivel=g.nivel, base=g.base, topo=g.base + g.altura, t=g.espessura,
                        h=g.espessura / 2, u=u, n=n, comp=comp, geo=g, fim=(c, c + u * comp), fora=(-u, u))
    p.ret = [c - n * p.h, c + u * comp - n * p.h, c + u * comp + n * p.h, c + n * p.h]
    p.poli = Polygon(p.ret)
    return p


def _caixa(f, w):  # conta barata, antes de ler: (nível, mín, máx) do retângulo desenhado no mundo, em m
    try:
        x0, y0, x1, y1, _ = PA._desenhado(f, w)
        m = U.get_local_placement(w.ObjectPlacement)
        q = np.array([(m @ (x, y, 0.0, 1.0))[:2] for x in (x0, x1) for y in (y0, y1)]) / PA._k(f)
        return w.ContainedInStructure[0].RelatingStructure.GlobalId, q.min(0), q.max(0)
    except Exception:  # noqa: BLE001  sem Axis, usage ou nível: _ler também recusa
        return None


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
    usado = Polygon()
    for chave in sorted(metades, key=lambda c: pos[c[0]]):
        if metades[chave]:
            poli, ao_longo = metades[chave]
            resto = poli.difference(usado)
            usado = usado.union(poli)
            metades[chave] = max(getattr(resto, "geoms", [resto]), key=lambda g: g.area), ao_longo
    rels = []
    for _tipo, a, i, b, j in pares:
        a, i, b, j = (a, i, b, j) if pos[a.guid] < pos[b.guid] else (b, j, a, i)
        rels.append((a, _PONTA[i], b, _PONTA[j]))
    return metades, rels


def _juncoes(f, paredes, lado, afetadas, vista=lambda p: p):
    """(metades {(guid, ponta): metade}, relações [(quem passa, ponta, quem cede, ponta)]).
    Quem junta com quem sai de `paredes`; os cortes, de `vista(p)` (o núcleo, nas camadas)."""
    bl = {p.guid: bloqueios(lado, p.guid) for p in paredes}
    livre = lambda p, i: not bl[p.guid]["fim" if i else "inicio"]  # noqa: E731
    pontas, tes, xis = [], {}, []
    v = {p.guid: vista(p) for p in paredes}
    for n, a in enumerate(paredes):
        for b in paredes[n + 1:]:
            # par sem relação só nasce se os dois corpos vão ser regravados
            ligado = b.guid in {x.GlobalId for x in _ligadas(a.w)}
            r = (ligado or {a.guid, b.guid} <= afetadas) and _perto(a, b) and _par(a, b)
            if not r:
                continue
            if r[0] == "X":
                if not (bl[a.guid]["meio"] or bl[b.guid]["meio"]):
                    xis.append(tuple(sorted((v[a.guid], v[b.guid]), key=_ordem)))
            elif r[0] == "T":
                _, chega, i, cont, dist = r
                chega, cont = v[chega.guid], v[cont.guid]
                if livre(chega, i) and not bl[cont.guid]["meio"]:  # contínua com junção desligada não recebe T
                    tes.setdefault((chega.guid, i), []).append((dist, cont.w.id(), chega, cont))
            elif livre(a, r[1]) and livre(b, r[2]):
                pontas.append((r[0], v[a.guid], r[1], v[b.guid], r[2]))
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

    por_guid = v

    def aceitar(m, r):  # shortcut: corte que não cabe na parede (ângulo muito fechado) não junta
        novas = {**metades, **{k: x for k, x in m.items() if x is not None}}
        if all(x is not None and _cabe(por_guid[g], i, x, metades.get((g, 1 - i))) for (g, i), x in m.items()) \
                and all((c := _contorno(por_guid[g], novas)) is not None and _locais(f, por_guid[g], c) for g, _ in m):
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


def _locais(f, p, pts):
    """(matriz do sólido, pontos locais como vão ao arquivo) ou None se, arredondados, não formam um anel simples."""
    k = PA._k(f)
    ex = PA._corpo(f, p.guid)
    m = U.get_local_placement(p.w.ObjectPlacement)
    if ex.Position:
        m = m @ U.get_axis2placement(ex.Position)
    inv = np.linalg.inv(m)
    loc = [[round(float(v), 6) for v in (inv @ (q[0] * k, q[1] * k, m[2, 3], 1.0))[:2]] for q in pts]
    return (m, loc) if len(loc) > 2 and Polygon(loc).is_valid else None


def _contorno(p, metades):  # pontos (mundo, m) do corpo; sem junção, o retângulo desenhado; None se degenera
    if (p.guid, 0) not in metades and (p.guid, 1) not in metades:
        return p.ret
    a, b = (metades.get((p.guid, i)) or _reta_da_ponta(p, i) for i in (0, 1))
    poli = a[0].intersection(b[0])
    poli = poli.buffer(-2e-6, join_style=2, mitre_limit=1000).buffer(2e-6, join_style=2, mitre_limit=1000)  # tira lascas
    poli = poli.simplify(5e-6)
    if poli.geom_type != "Polygon" or poli.interiors or not poli.is_valid or poli.is_empty:
        return None
    return [np.array(q) for q in poli.exterior.coords[:-1]]


def _regravar_curva(f, p, pts):  # troca só a curva do perfil e apaga a antiga; True se mudou
    if pts is None or (novo := _locais(f, p, pts)) is None:
        return False
    m, loc = novo
    k = PA._k(f)
    ex = PA._corpo(f, p.guid)
    perfil = ex.SweptArea
    if perfil.is_a() != "IfcArbitraryClosedProfileDef" and pts is p.ret:
        return False  # retângulo de outro programa sem junção: não se toca
    if perfil.is_a() == "IfcArbitraryClosedProfileDef":
        c = perfil.OuterCurve
        velhos = [q.Coordinates for q in c.Points] if c.is_a("IfcPolyline") else c.Points.CoordList
        atual = Polygon([(m @ (q[0], q[1], 0.0, 1.0))[:2] / k for q in velhos])
        if atual.exterior.hausdorff_distance(Polygon(pts).exterior) < 5e-6:  # folga do arredondamento em metros
            return False
    loc = [f.createIfcCartesianPoint(q) for q in loc]
    curva = f.createIfcPolyline([*loc, loc[0]])
    donos = [x for x in f.get_inverse(perfil) if x.is_a("IfcSweptAreaSolid")]  # perfil de 2 sólidos: a parede ganha o seu
    if perfil.is_a() == "IfcArbitraryClosedProfileDef" and len(donos) == 1:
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
    lidas, caixas = {}, {g: c for g, w in ws.items() if (c := _caixa(f, w))}

    def ler(g):
        if g not in lidas:
            lidas[g] = _ler(f, ws[g], g in tinham) if g in ws else None
        return lidas[g]

    def perto(gs):
        out = set()
        for g in gs:
            if not (p := ler(g)) or g not in caixas:
                continue
            nivel, lo, hi = caixas[g]
            out |= {h for h, (n, a, b) in caixas.items() if h != g and n == nivel
                    and (a <= hi + TOL_JUNTA + 1e-6).all() and (b >= lo - TOL_JUNTA - 1e-6).all()
                    and (q := ler(h)) and _perto(p, q)}
        return out

    afetadas = mexidas | {x.GlobalId for g in mexidas if g in ws for x in _ligadas(ws[g])} | perto(mexidas)
    contexto = afetadas | perto(afetadas)
    contexto |= perto(contexto)
    # ligada que já não está perto (cota de nível mudou) entra na conta, senão a relação fica sem o corte
    contexto |= {x.GlobalId for g in afetadas if g in ws for x in _ligadas(ws[g])}
    lidas = {g: p for g in contexto if (p := ler(g))}
    metades, rels = _juncoes(f, sorted(lidas.values(), key=lambda p: p.w.id()), lado, afetadas)

    querem = {frozenset((a.guid, b.guid)): (a, ca, b, cb) for a, ca, b, cb in rels if {a.guid, b.guid} & afetadas}
    # relação que vai sumir com vizinha de fora: regravar a vizinha também, senão fica cortada e travada
    soltas = {h for g in afetadas if g in ws for x in _ligadas(ws[g]) if (h := x.GlobalId) in lidas
              and g in lidas and frozenset((g, h)) not in querem} - afetadas
    if soltas:
        return resolver(f, lado, afetadas | soltas, tinham)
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
