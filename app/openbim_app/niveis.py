# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mudar a cota do nível, motor sem Qt (spec F2-S03 §2.1 a §2.4 e §2.6). Unidade sempre a do arquivo."""
import math
from collections import namedtuple

import ifcopenshell.api.root
import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import numpy

from openbim_app import desenho2d
from openbim_app import vistas_ifc as V

Nivel = namedtuple("Nivel", "guid nome cota")
MudarCota = namedtuple("MudarCota", "nivel cota acima")
Inserir = namedtuple("Inserir", "vizinho acima nome cota")
Renomear = namedtuple("Renomear", "nivel nome")
Apagar = namedtuple("Apagar", "nivel destino")
Previa = namedtuple("Previa", "movidos transferidos apagados invertidas soltas", defaults=((), ()))


class NivelInvalido(ValueError):
    """Plano ou arquivo que a edição de níveis recusa."""


def _z0(arquivo):  # z do edifício no mundo (0 sem posição)
    eds = arquivo.by_type("IfcBuilding")
    if len(eds) != 1:
        raise NivelInvalido("só há suporte a arquivo com um edifício")
    return U.get_local_placement(eds[0].ObjectPlacement)[2, 3] if eds[0].ObjectPlacement else 0.0


def ler_niveis(arquivo):
    z0, saida = _z0(arquivo), []
    for n in arquivo.by_type("IfcBuildingStorey"):
        if not (n.ObjectPlacement and n.ObjectPlacement.is_a("IfcLocalPlacement")):
            raise NivelInvalido(f"o nível {n.Name} não tem posição local")
        m = U.get_local_placement(n.ObjectPlacement)
        if not numpy.allclose(m[:3, 2], (0, 0, 1), atol=1e-6):
            raise NivelInvalido(f"o nível {n.Name} está inclinado")
        saida.append(Nivel(n.GlobalId, n.Name, float(m[2, 3] - z0)))
    return sorted(saida, key=lambda n: n.cota)


def nivel_ok(n):  # nível com cadeia em IfcLocalPlacement, não singular e não inclinado; nunca levanta
    try:
        p = n.ObjectPlacement
        if p is None:
            return False
        q = p
        while q is not None:
            if not q.is_a("IfcLocalPlacement"):
                return False
            q = q.PlacementRelTo
        m = U.get_local_placement(p)
        return bool(abs(numpy.linalg.det(m[:3, :3]) - 1) <= 1e-6 and numpy.allclose(m[:3, 2], (0, 0, 1), atol=1e-6))
    except Exception:
        return False


def niveis_ok(arquivo):
    return all(nivel_ok(n) for n in arquivo.by_type("IfcBuildingStorey"))


def _filhos(x):
    yield from (o for r in x.IsDecomposedBy for o in r.RelatedObjects if o.is_a() not in ("IfcBuilding", "IfcBuildingStorey"))
    yield from (o for r in getattr(x, "ContainsElements", ()) for o in r.RelatedElements)
    yield from (o for r in getattr(x, "IsNestedBy", ()) for o in r.RelatedObjects)
    yield from (r.RelatedOpeningElement for r in getattr(x, "HasOpenings", ()))
    yield from (r.RelatedBuildingElement for r in getattr(x, "HasFillings", ()))
    yield from (r.RelatedFeatureElement for r in getattr(x, "HasProjections", ()))


def dependentes(arquivo, guid_nivel):
    achados = set()

    def descer(x):
        if x.GlobalId not in achados:
            achados.add(x.GlobalId)
            for o in _filhos(x):
                descer(o)

    for o in _filhos(arquivo.by_guid(guid_nivel)):
        descer(o)
    return achados


def _pecas(f, guids):  # sem os desenhos 2D, que andam e somem junto mas não são peças
    return {g for g in guids if not desenho2d.eh_desenho(f.by_guid(g))}


def desenhos_do_nivel(f, nivel):  # os que somem se o nível for apagado: os das plantas dele
    return [d for a in _plantas(f, nivel) for d in desenho2d.desenhos_da_vista(a)]


def sugerir_cota(niveis, vizinho, acima, por_metro):  # meio até o próximo do lado; na ponta, o último intervalo (um só nível: 3 m)
    ns = sorted(niveis, key=lambda n: n.cota)
    i = next((i for i, n in enumerate(ns) if n.guid == vizinho), None)
    if i is None:
        raise NivelInvalido("nível não encontrado")
    c, j, k = ns[i].cota, i + (1 if acima else -1), i - (1 if acima else -1)
    if 0 <= j < len(ns):
        return (c + ns[j].cota) / 2
    d = abs(c - ns[k].cota) if 0 <= k < len(ns) else 3.0 * por_metro
    return c + d if acima else c - d


def _nome(nomes, chave, nome, apag=()):
    nome = (nome or "").strip()
    if not 0 < len(nome) <= 255 or any(k != chave and k not in apag and v == nome for k, v in nomes.items()):
        raise NivelInvalido("nome vazio ou repetido")
    return nome


def _existe(cotas, v):
    return (isinstance(v, str) or (type(v) is tuple and len(v) == 2 and v[0] == "novo" and type(v[1]) is int)) and v in cotas


def _eixos(pl):  # eixos de uma IfcGridPlacement
    ref = pl.PlacementRefDirection
    return [*pl.PlacementLocation.IntersectingAxes, *(ref.IntersectingAxes if ref and ref.is_a("IfcVirtualGridIntersection") else ())]


def _grade_presa(arquivo, guid):  # peça que fica, em grade de uma IfcGrid dependente do nível
    deps = dependentes(arquivo, guid)
    return any(gr.GlobalId in deps for p in arquivo.by_type("IfcProduct") if p.GlobalId not in deps and p.ObjectPlacement
               and p.ObjectPlacement.is_a("IfcGridPlacement") for e in _eixos(p.ObjectPlacement) for gr in (*e.PartOfU, *e.PartOfV, *e.PartOfW))


def _reescrevivel(pl, pai):  # _rebase de pl para pai dá matriz finita e não singular? (nunca levanta)
    try:
        m = U.get_local_placement(pl)
        rel = numpy.linalg.inv(U.get_local_placement(pai) if pai else numpy.eye(4)) @ m
        return bool(numpy.isfinite(m).all() and numpy.isfinite(rel).all() and abs(numpy.linalg.det(m[:3, :3])) > 1e-9)
    except Exception:
        return False


def _transborda(m, acc, dz):  # m: maior |coordenada| do arquivo; acc: soma de |dz| já aceita no plano
    return not math.isfinite(dz) or math.isinf(m + acc + abs(dz))


def _planejar(arquivo, plano):  # valida o plano inteiro sem mexer; passos ("mover", chaves, dz) | ("inserir", chave, op) | ("renomear", chave, nome)
    if not niveis_ok(arquivo):
        raise NivelInvalido("nível sem posição, singular ou inclinado")
    ns = ler_niveis(arquivo)
    cotas, nomes = {n.guid: n.cota for n in ns}, {n.guid: n.nome for n in ns}
    inicio, nomes0, passos, destinos = dict(cotas), dict(nomes), [], set()
    mm = []  # maior |coordenada| das Location de IfcLocalPlacement (as únicas que recebem dz), lido só se algum dz != 0
    def maior():
        if not mm:
            mm.append(max((abs(c) for pl in arquivo.by_type("IfcLocalPlacement") if pl.RelativePlacement and pl.RelativePlacement.Location
                           for c in pl.RelativePlacement.Location.Coordinates), default=0.0))
        return mm[0]
    acc, origem = 0.0, {}  # origem: nível inserido -> nível existente de onde nasce
    apag = {o.nivel for o in plano if isinstance(o, Apagar)}  # cruzamento, empate e nome ignoram quem o plano apaga
    plid = {g: arquivo.by_guid(g).ObjectPlacement.id() for g in cotas}  # nível -> posição (pode ser dividida entre níveis)
    donos, ppl = set(plid.values()), {}  # ppl: posição -> posição pai (de outro nível), simulada conforme os Apagar
    for g in cotas:
        pl = arquivo.by_guid(g).ObjectPlacement.PlacementRelTo
        while pl is not None and pl.id() not in donos:
            pl = pl.PlacementRelTo if pl.is_a("IfcLocalPlacement") else None
        ppl[plid[g]] = pl and pl.id()
    for i, op in enumerate(plano):
        if isinstance(op, Apagar):
            d = op.destino
            if not _existe(cotas, op.nivel) or op.nivel in destinos or (d is not None and (not _existe(cotas, d) or d == op.nivel)):
                raise NivelInvalido("nível não encontrado ou destino inválido")
            if len(cotas) == 1:
                raise NivelInvalido("não dá para apagar o último nível do edifício")
            if d is None and isinstance(op.nivel, str) and _grade_presa(arquivo, op.nivel):
                raise NivelInvalido("peça de outro nível em grade (IfcGridPlacement) nos eixos deste nível")
            if isinstance(op.nivel, str):  # peça presa com posição que o _rebase não grava: recusa antes de gravar
                pl = arquivo.by_guid(op.nivel).ObjectPlacement
                dd = origem.get(d, d)  # destino inserido: usa o nível existente de onde nasce
                pai = arquivo.by_guid(dd).ObjectPlacement if d else pl.PlacementRelTo
                if not all(_reescrevivel(x, pai) for x in arquivo.get_inverse(pl) if x.is_a("IfcLocalPlacement") and x.PlacementRelTo == pl):
                    raise NivelInvalido("peça presa ao nível tem posição que não dá para reescrever")
            if d is not None:  # destino preso à posição do apagado (ou que a divide)
                r, alvo = plid[d], plid[op.nivel]
                while r is not None:
                    if r == alvo:
                        raise NivelInvalido("a posição do destino depende da do nível apagado")
                    r = ppl.get(r)
                for k in ppl:
                    if ppl[k] == alvo:
                        ppl[k] = plid[d]
            elif not any(plid[g] == plid[op.nivel] for g in plid if g != op.nivel):
                for k in ppl:
                    if ppl[k] == plid[op.nivel]:
                        ppl[k] = ppl[plid[op.nivel]]
            del cotas[op.nivel], nomes[op.nivel], plid[op.nivel]
            if type(op.nivel) is tuple and not any(p[0] == "inserir" and p[2].vizinho == op.nivel for p in passos):
                # inserido neste plano e sem filho: some o par, sem passo
                passos[:] = [p for p in passos if p[1] != op.nivel or p[0] == "mover"]
                passos[:] = [(*p[:1], [g for g in p[1] if g != op.nivel], *p[2:]) if p[0] == "mover" else p for p in passos]
                passos[:] = [p for p in passos if p[0] != "mover" or p[1]]
                continue
            destinos.add(d)
            passos.append(("apagar", op.nivel, d))
            continue
        if isinstance(op, Renomear):
            if op.nivel not in nomes:
                raise NivelInvalido("nível não encontrado")
            nome = _nome(nomes, op.nivel, op.nome, apag)
            if nome != nomes[op.nivel]:
                nomes[op.nivel] = nome
                passos.append(("renomear", op.nivel, nome))
            continue
        if isinstance(op, Inserir):
            v = op.vizinho
            if not (isinstance(v, str) or (type(v) is tuple and len(v) == 2 and v[0] == "novo" and type(v[1]) is int)) or v not in cotas:
                raise NivelInvalido("nível não encontrado")
            if isinstance(v, str) and not arquivo.by_guid(v).Decomposes:
                raise NivelInvalido("nível fora de um edifício")
            c, chave = cotas[op.vizinho], ("novo", i)
            if op.cota != c and _transborda(maior(), acc, op.cota - c):
                raise NivelInvalido("cota fora do alcance")
            acc += abs(op.cota - c)
            origem[chave] = origem.get(v, v)
            lado = [x for g, x in cotas.items() if g not in apag and (x > c if op.acima else x < c)]  # quem o plano apaga não bloqueia
            if op.acima:
                ok = op.cota > c and (not lado or op.cota < min(lado))
            else:
                ok = op.cota < c and (not lado or op.cota > max(lado))
            if not ok:
                raise NivelInvalido("a cota nova fica do outro lado, passa ou empata com outro nível")
            plid[chave] = ("novo", chave)
            ppl[plid[chave]] = ppl[plid[v]]
            nomes[chave], cotas[chave] = _nome(nomes, chave, op.nome, apag), float(op.cota)
            passos.append(("inserir", chave, op._replace(nome=nomes[chave])))
            continue
        if op.nivel not in cotas:
            raise NivelInvalido("nível não encontrado")
        antes = cotas[op.nivel]
        if op.acima:
            movem = [g for g, c in cotas.items() if g == op.nivel or c > antes]
            baixo = [c for g, c in cotas.items() if g not in movem and g not in apag]
            ok = not baixo or op.cota > max(baixo)
        else:
            movem = [op.nivel]
            # contra todos os outros: nao cruza nem cria empate; empate antigo (c == antes) nao trava
            ok = all(c == antes or ((c < op.cota) == (c < antes) and c != op.cota)
                     for g, c in cotas.items() if g != op.nivel and g not in apag)
        if not ok:
            raise NivelInvalido("a cota nova cruza ou empata com outro nível")
        dz = op.cota - antes
        if dz != 0 and _transborda(maior(), acc, dz):
            raise NivelInvalido("cota fora do alcance")
        acc += abs(dz)
        if abs(dz) >= 1e-9:
            for g in movem:
                cotas[g] += dz
            passos.append(("mover", movem, dz))
    mudou = any(p[0] in ("inserir", "apagar") for p in passos) or nomes != nomes0 or any(abs(cotas[g] - inicio[g]) >= 1e-9 for g in inicio)
    return passos if mudou else []


def _paredes_previa(f, passos, lateral):  # (invertidas, soltas) depois do plano, como (GlobalId, Name) em ordem de GlobalId
    from openbim_app import paredes as P
    regs = P.registros(lateral)
    if not regs:
        return (), ()
    cota, deps = {n.guid: n.cota for n in ler_niveis(f)}, {}
    for g in cota:
        deps[g] = dependentes(f, g)
    somem = set()
    ps = {g: P._presa(f, g, r) for _, g, r in regs}
    z = {g: P._z(f, p, cota) for g, p in ps.items()}
    for p in passos:
        if p[0] == "mover":
            mexe = set(p[1]).union(*(deps.get(c, ()) for c in p[1]))  # um dz por parede, como em _mover
            for c in p[1]:
                cota[c] += p[2]
            z.update({g: v + p[2] for g, v in z.items() if v is not None and g in mexe})
        elif p[0] == "inserir":
            cota[p[1]] = float(p[2].cota)
        elif p[0] == "apagar":
            cota.pop(p[1], None)  # topo apagado: _topo dá None
            if p[2] is None:
                somem |= deps.get(p[1], set())
            else:
                deps[p[2]] = deps.get(p[2], set()) | deps.get(p[1], set())
    inv, soltas = [], []
    for _, g, r in regs:
        if g in somem or (ps[g] is None and not P.existe(f, g)):
            continue
        alt = P._topo(r, z[g], cota)
        if alt is None:  # solta (registro ou parede ruim) ou topo apagado: como no aplicar
            soltas.append((g, f.by_guid(g).Name))
        elif P.invertida(f, alt) or not P._cabe(f, g, alt):
            inv.append((g, f.by_guid(g).Name))
    return tuple(sorted(inv)), tuple(sorted(soltas))


def previa(arquivo, plano, lateral=None):  # só níveis que já existem (chave str); lateral: objeto com obter/ids
    r, chegou, passos = Previa({}, {}, {}), {}, _planejar(arquivo, plano)
    if lateral is not None and passos:
        from openbim_app import estrutura
        iv, sl = _paredes_previa(arquivo, passos, lateral)
        piv, psl = estrutura.previa_vinculos(arquivo, plano, lateral)
        r = r._replace(invertidas=tuple(sorted(iv + piv)), soltas=tuple(sorted(sl + psl)))
    for p in passos:
        if p[0] == "mover":
            r.movidos.update({g: len(_pecas(arquivo, dependentes(arquivo, g)) | chegou.get(g, set())) for g in p[1] if isinstance(g, str)})
        elif p[0] == "apagar" and isinstance(p[1], str):
            x = _pecas(arquivo, dependentes(arquivo, p[1])) - {a.GlobalId for a in _plantas(arquivo, arquivo.by_guid(p[1]))}
            (r.apagados if p[2] is None else r.transferidos)[p[1]] = len(x)
            chegou.setdefault(p[2], set()).update(x)
    return r


def _plantas(f, nivel, tipos=("PLANTA", "FORRO")):
    from openbim_app.desenho.selecao import _resolver_pavimento
    return [a for a in f.by_type("IfcAnnotation") if a.ObjectType == "DRAWING" and _resolver_pavimento(f, a, None) == nivel
            and V.ler_vista(f, a.GlobalId)["tipo"] in tipos]


def seguir_nome(f, nivel, antigo, novo):  # planta cujo nome termina com o nome antigo do nível passa a terminar com o novo
    for a in _plantas(f, nivel):
        if antigo and (a.Name == antigo or a.Name.endswith(" " + antigo)):
            V.renomear_vista(f, a.GlobalId, a.Name[:-len(antigo)] + novo)


def _inserir(f, op):
    kw, viz = V._kw(f), f.by_guid(op.vizinho)
    cota_viz = next(n.cota for n in ler_niveis(f) if n.guid == op.vizinho)
    dz, pl = op.cota - cota_viz, viz.ObjectPlacement
    ap = pl.RelativePlacement
    r = U.get_local_placement(pl.PlacementRelTo)[:3, :3] if pl.PlacementRelTo else numpy.eye(3)
    loc = (numpy.array(ap.Location.Coordinates) if ap else numpy.zeros(3)) + r.T @ (0.0, 0.0, dz)
    eixo = f.create_entity("IfcAxis2Placement3D", Location=f.create_entity("IfcCartesianPoint", Coordinates=tuple(float(c) for c in loc)),
                           Axis=ap.Axis if ap else None, RefDirection=ap.RefDirection if ap else None)
    n = f.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name=op.nome, CompositionType="ELEMENT",
                        Elevation=float(op.cota), ObjectPlacement=f.create_entity("IfcLocalPlacement", PlacementRelTo=pl.PlacementRelTo, RelativePlacement=eixo), **kw)
    rel = viz.Decomposes[0]
    rel.RelatedObjects = (*rel.RelatedObjects, n)
    if modelo := next(iter(_plantas(f, viz, ("PLANTA",))), None):  # vizinho sem planta: sem planta
        v = V.ler_vista(f, modelo.GlobalId)
        nome = op.nome
        if viz.Name and (v["nome"] == viz.Name or v["nome"].endswith(" " + viz.Name)):
            nome = v["nome"][:-len(viz.Name)] + op.nome
        gid = V.criar_vista(f, nome, "PLANTA", v["escala"], (*v["origem"][:2], v["origem"][2] + dz), v["tamanho"])
        f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatedElements=[f.by_guid(gid)], RelatingStructure=n, **kw)
        V.copiar_faixa(f, modelo.GlobalId, gid)
    return n.GlobalId


def _somar(f, pl, v):  # soma v ao ponto da posição relativa, copiando ponto e eixo que outros donos usam
    a = pl.RelativePlacement
    if a is None:
        a = pl.RelativePlacement = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)))
    elif not a.is_a("IfcAxis2Placement3D"):
        raise NivelInvalido("posição 2D não suportada")
    novo = tuple(float(c + d) for c, d in zip(a.Location.Coordinates, v))
    if len(f.get_inverse(a)) > 1:
        pl.RelativePlacement = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint(novo), a.Axis, a.RefDirection)
    elif len(f.get_inverse(a.Location)) > 1:
        a.Location = f.createIfcCartesianPoint(novo)
    else:
        a.Location.Coordinates = novo


def _mover(f, movem, v):  # invariante §2.3: v (dx, dy, dz no mundo, unidade do arquivo) nos movidos e dependentes, 0 nos outros; Elevation fica com o chamador
    v = numpy.array(v, float)
    mexe = set(movem).union(*(dependentes(f, g) for g in movem))
    grade = NivelInvalido("posição em grade (IfcGridPlacement) não suportada")
    movidos = [f.by_guid(g) for g in mexe]
    donos = lambda pl: [q for q in f.get_inverse(pl) if q.is_a("IfcProduct") and q.ObjectPlacement == pl]

    vistos_pl = {}
    for p in movidos:
        if (pl := getattr(p, "ObjectPlacement", None)) is not None:
            vistos_pl[pl.id()] = pl
    for pl in vistos_pl.values():  # posição compartilhada por quem move e quem fica: quem move ganha uma cópia
        if not pl.is_a("IfcLocalPlacement"):
            raise grade
        ps = donos(pl)
        if any(q.GlobalId not in mexe for q in ps):
            nova = f.createIfcLocalPlacement(pl.PlacementRelTo, pl.RelativePlacement)
            for q in ps:
                if q.GlobalId in mexe:
                    q.ObjectPlacement = nova

    pls_movidos = {}
    for p in movidos:
        if (pl := getattr(p, "ObjectPlacement", None)) is not None:
            if not pl.is_a("IfcLocalPlacement"):
                raise grade
            pls_movidos[pl.id()] = pl

    reais_v, bloqueados, fila = dict(pls_movidos), {}, list(pls_movidos.values())
    while fila:
        cur = fila.pop()
        for inv in f.get_inverse(cur):
            if not inv.is_a("IfcLocalPlacement") or inv.PlacementRelTo != cur:
                continue
            pid = inv.id()
            if pid in reais_v or pid in bloqueados:
                continue
            ps = donos(inv)
            if not ps or any(q.GlobalId in mexe for q in ps):
                reais_v[pid] = inv
                fila.append(inv)
            else:
                bloqueados[pid] = inv

    grids_mov = {p.id(): p for p in movidos if p.is_a("IfcGrid")}
    if numpy.abs(v).max() > 1e-12:
        for pl in reais_v.values():
            for q in donos(pl):
                if q.is_a("IfcGrid"):
                    grids_mov[q.id()] = q
    for gr in grids_mov.values():  # peça parada: a grade dos eixos não pode andar
        for ax in (*(gr.UAxes or ()), *(gr.VAxes or ()), *(gr.WAxes or ())):
            for vgi in f.get_inverse(ax):
                if vgi.is_a("IfcVirtualGridIntersection"):
                    for gp in f.get_inverse(vgi):
                        if gp.is_a("IfcGridPlacement") and donos(gp):
                            raise grade

    def local(pl):  # cadeia inteira em IfcLocalPlacement
        return pl is None or (pl.is_a("IfcLocalPlacement") and local(pl.PlacementRelTo))

    def real_is_v(pl):
        while pl is not None:
            if pl.id() in reais_v:
                return True
            if not pl.is_a("IfcLocalPlacement"):
                raise grade
            if donos(pl):
                return False
            pl = pl.PlacementRelTo
        return False

    edicoes = []
    for pl in (*pls_movidos.values(), *bloqueados.values()):
        pai = pl.PlacementRelTo
        corr = (numpy.zeros(3) if real_is_v(pai) else v) if pl.id() in pls_movidos else -v
        if numpy.abs(corr).max() > 1e-12:
            if not local(pl):
                raise grade
            r = U.get_local_placement(pai)[:3, :3] if pai else numpy.eye(3)
            edicoes.append((pl, r.T @ corr))
    for pl, d in edicoes:
        _somar(f, pl, d)


def _rebase(f, pl, pai):  # mesma posição no mundo, agora relativa a `pai` (eixo novo: o antigo pode ser dividido)
    rel = numpy.linalg.inv(U.get_local_placement(pai)) @ U.get_local_placement(pl)
    vet = lambda v: tuple(float(c) for c in v)  # noqa: E731
    antigo, pl.PlacementRelTo = pl.RelativePlacement, pai
    pl.RelativePlacement = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint(vet(rel[:3, 3])), f.createIfcDirection(vet(rel[:3, 2])),
                                                       f.createIfcDirection(vet(rel[:3, 0])))
    if antigo and not f.get_total_inverses(antigo):
        UE.remove_deep2(f, antigo)


def _apagar(f, nivel, destino):  # tira as peças (ou apaga) antes do nível: a posição delas pode depender da dele
    from openbim_app import edicao as E
    for a in _plantas(f, nivel):  # apagar_vista não tira a anotação da relação de contêiner
        for r in a.ContainedInStructure:
            resto = tuple(x for x in r.RelatedElements if x != a)
            (setattr(r, "RelatedElements", resto) if resto else f.remove(r))
        V.apagar_vista(f, a.GlobalId)
    deps, pl = [f.by_guid(g) for g in dependentes(f, nivel.GlobalId)], nivel.ObjectPlacement
    for filho in [x for x in f.get_inverse(pl) if x.is_a("IfcLocalPlacement") and x.PlacementRelTo == pl]:
        _rebase(f, filho, destino.ObjectPlacement if destino else pl.PlacementRelTo)
    if destino:
        for r in nivel.ContainsElements:
            r.RelatingStructure = destino
        for r in nivel.IsDecomposedBy:
            r.RelatingObject = destino
        destino.Elevation = float(U.get_local_placement(destino.ObjectPlacement)[2, 3] - _z0(f))
    else:
        feitas = {}
        E._cascata(deps, feitas)
        E._remover(f, feitas)
    inversos = [r.id() for r in f.get_inverse(nivel) if r.is_a("IfcRelationship")]
    ifcopenshell.api.root.remove_product(f, product=nivel)
    E._limpar_relacoes(f, inversos)


def aplicar(sessao, historico, plano):
    with sessao.escrever(espera=0.2) as esc:
        a = esc.arquivo
        passos = _planejar(a, plano)
        if not passos:
            return None
        novos = {}  # chave do nível inserido -> GlobalId
        from openbim_app import paredes
        from openbim_app.edicao import _cod_seguro
        with historico.transacao(esc, rotulo="Editar níveis") as t:
            presas = paredes.presas(a, t.lado)  # decide presa/solta no arquivo de antes do plano
            dz_viga = {}
            eventos_res = []
            for tipo, x, y in passos:
                if tipo == "mover":
                    ids = [novos.get(g, g) for g in x]
                    mexe = set(ids).union(*(dependentes(a, g) for g in ids))
                    for gm in mexe:
                        try:
                            if a.by_guid(gm).is_a("IfcBeam"):
                                dz_viga[gm] = dz_viga.get(gm, 0.0) + float(y)
                        except (RuntimeError, TypeError):
                            pass
                    _mover(a, ids, (0.0, 0.0, y))
                    z0 = _z0(a)
                    for g in ids:
                        n = a.by_guid(g)
                        n.Elevation = float(U.get_local_placement(n.ObjectPlacement)[2, 3] - z0)
                    eventos_res.append(("mover", ids, y))
                elif tipo == "apagar":
                    xg, yg = novos.get(x, x), (y and novos.get(y, y))
                    if not yg:  # as paredes vão junto: o "não juntar" delas também
                        for g in dependentes(a, xg):
                            if a.by_guid(g).is_a("IfcWall") and (i := _cod_seguro(g)) is not None and t.lado.obter("juncoes", i) is not None:
                                t.lado.apagar("juncoes", i)
                    _apagar(a, a.by_guid(xg), yg and a.by_guid(yg))
                    eventos_res.append(("apagar", xg, yg))
                elif tipo == "inserir":
                    novos[x] = _inserir(a, y._replace(vizinho=novos.get(y.vizinho, y.vizinho)))
                    eventos_res.append(("inserir", novos[x], y))
                else:
                    xg = novos.get(x, x)
                    n = a.by_guid(xg)
                    antigo, n.Name = n.Name, y
                    seguir_nome(a, n, antigo, y)
                    eventos_res.append(("renomear", xg, y))
            eventos_res.append(("vigas_dz", dz_viga))
            paredes.recalcular_topos(a, t.lado, presas)
            from openbim_app import estrutura, pisos
            estrutura.recalcular_vinculos(a, t.lado, eventos_res)
            pisos.seguir_paredes(a, t.lado, None)
    return t.resumo
