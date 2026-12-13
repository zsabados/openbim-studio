# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mudar a cota do nível, motor sem Qt (spec F2-S03 §2.1 a §2.4 e §2.6). Unidade sempre a do arquivo."""
from collections import namedtuple

import ifcopenshell.guid
import ifcopenshell.util.placement as U
import numpy

from openbim_app import vistas_ifc as V

Nivel = namedtuple("Nivel", "guid nome cota")
MudarCota = namedtuple("MudarCota", "nivel cota acima")
Inserir = namedtuple("Inserir", "vizinho acima nome cota")
Renomear = namedtuple("Renomear", "nivel nome")
Previa = namedtuple("Previa", "movidos")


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


def _nome(nomes, chave, nome):
    nome = (nome or "").strip()
    if not 0 < len(nome) <= 255 or any(k != chave and v == nome for k, v in nomes.items()):
        raise NivelInvalido("nome vazio ou repetido")
    return nome


def _planejar(arquivo, plano):  # valida o plano inteiro sem mexer; passos ("mover", chaves, dz) | ("inserir", chave, op) | ("renomear", chave, nome)
    ns = ler_niveis(arquivo)
    cotas, nomes = {n.guid: n.cota for n in ns}, {n.guid: n.nome for n in ns}
    inicio, nomes0, passos = dict(cotas), dict(nomes), []
    for i, op in enumerate(plano):
        if isinstance(op, Renomear):
            if op.nivel not in nomes:
                raise NivelInvalido("nível não encontrado")
            nome = _nome(nomes, op.nivel, op.nome)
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
            lado = [x for x in cotas.values() if (x > c if op.acima else x < c)]
            if op.acima:
                ok = op.cota > c and (not lado or op.cota < min(lado))
            else:
                ok = op.cota < c and (not lado or op.cota > max(lado))
            if not ok:
                raise NivelInvalido("a cota nova fica do outro lado, passa ou empata com outro nível")
            nomes[chave], cotas[chave] = _nome(nomes, chave, op.nome), float(op.cota)
            passos.append(("inserir", chave, op._replace(nome=nomes[chave])))
            continue
        if op.nivel not in cotas:
            raise NivelInvalido("nível não encontrado")
        antes = cotas[op.nivel]
        if op.acima:
            movem = [g for g, c in cotas.items() if g == op.nivel or c > antes]
            baixo = [c for g, c in cotas.items() if g not in movem]
            ok = not baixo or op.cota > max(baixo)
        else:
            movem = [op.nivel]
            # contra todos os outros: nao cruza nem cria empate; empate antigo (c == antes) nao trava
            ok = all(c == antes or ((c < op.cota) == (c < antes) and c != op.cota)
                     for g, c in cotas.items() if g != op.nivel)
        if not ok:
            raise NivelInvalido("a cota nova cruza ou empata com outro nível")
        dz = op.cota - antes
        if abs(dz) >= 1e-9:
            for g in movem:
                cotas[g] += dz
            passos.append(("mover", movem, dz))
    mudou = any(p[0] == "inserir" for p in passos) or nomes != nomes0 or any(abs(cotas[g] - inicio[g]) >= 1e-9 for g in inicio)
    return passos if mudou else []


def previa(arquivo, plano):  # só níveis que já existem (chave str)
    return Previa({g: len(dependentes(arquivo, g)) for p in _planejar(arquivo, plano) if p[0] == "mover" for g in p[1] if isinstance(g, str)})


def _plantas(f, nivel):
    from openbim_app.desenho.selecao import _resolver_pavimento
    return [a for a in f.by_type("IfcAnnotation") if a.ObjectType == "DRAWING" and _resolver_pavimento(f, a, None) == nivel
            and V.ler_vista(f, a.GlobalId)["tipo"] == "PLANTA"]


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
    if modelo := next(iter(_plantas(f, viz)), None):  # vizinho sem planta: sem planta
        v = V.ler_vista(f, modelo.GlobalId)
        nome = op.nome
        if viz.Name and (v["nome"] == viz.Name or v["nome"].endswith(" " + viz.Name)):
            nome = v["nome"][:-len(viz.Name)] + op.nome
        gid = V.criar_vista(f, nome, "PLANTA", v["escala"], (*v["origem"][:2], v["origem"][2] + dz), v["tamanho"])
        f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatedElements=[f.by_guid(gid)], RelatingStructure=n, **kw)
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


def _mover(f, movem, dz):  # invariante §2.3: dz nos movidos e dependentes, 0 nos outros
    mexe = set(movem).union(*(dependentes(f, g) for g in movem))
    grade = NivelInvalido("posição em grade (IfcGridPlacement) não suportada")
    por_pl = {}
    for p in f.by_type("IfcProduct"):
        if p.ObjectPlacement:
            por_pl.setdefault(p.ObjectPlacement.id(), []).append(p)
    for ps in por_pl.values():  # posição compartilhada por quem move e quem fica: quem move ganha uma cópia
        if len({p.GlobalId in mexe for p in ps}) > 1:
            pl = ps[0].ObjectPlacement
            if not pl.is_a("IfcLocalPlacement"):
                raise grade
            nova = f.createIfcLocalPlacement(pl.PlacementRelTo, pl.RelativePlacement)
            for p in ps:
                if p.GlobalId in mexe:
                    p.ObjectPlacement = nova
    donos = {p.ObjectPlacement.id(): p for p in f.by_type("IfcProduct") if p.ObjectPlacement}

    def real(pl):  # deslocamento no mundo depois das correções: o desejado se tem dono, senão herdado
        if pl is None:
            return 0.0
        d = donos.get(pl.id())
        if d is None and not pl.is_a("IfcLocalPlacement"):
            raise grade
        return real(pl.PlacementRelTo) if d is None else (dz if d.GlobalId in mexe else 0.0)

    def local(pl):  # cadeia inteira em IfcLocalPlacement
        return pl is None or (pl.is_a("IfcLocalPlacement") and local(pl.PlacementRelTo))

    edicoes = []
    for p in donos.values():
        pl = p.ObjectPlacement
        if not pl.is_a("IfcLocalPlacement"):
            if p.GlobalId in mexe:
                raise grade
            if pl.is_a("IfcGridPlacement"):  # peça parada: a grade dos eixos não pode andar
                ref = pl.PlacementRefDirection
                eixos = [*pl.PlacementLocation.IntersectingAxes, *(ref.IntersectingAxes if ref and ref.is_a("IfcVirtualGridIntersection") else ())]
                for gr in {g for e in eixos for g in (*e.PartOfU, *e.PartOfV, *e.PartOfW)}:
                    if gr.GlobalId in mexe or abs(real(gr.ObjectPlacement)) > 1e-12:
                        raise grade
            continue
        corr = real(pl) - real(pl.PlacementRelTo)
        if abs(corr) > 1e-12 and not local(pl):
            raise grade
        if abs(corr) > 1e-12:
            r = U.get_local_placement(pl.PlacementRelTo)[:3, :3] if pl.PlacementRelTo else numpy.eye(3)
            edicoes.append((pl, r.T @ numpy.array((0.0, 0.0, corr))))
    for pl, v in edicoes:
        _somar(f, pl, v)
    z0 = _z0(f)
    for g in movem:
        n = f.by_guid(g)
        n.Elevation = float(U.get_local_placement(n.ObjectPlacement)[2, 3] - z0)


def aplicar(sessao, historico, plano):
    with sessao.escrever(espera=0.2) as esc:
        a = esc.arquivo
        passos = _planejar(a, plano)
        if not passos:
            return None
        novos = {}  # chave do nível inserido -> GlobalId
        with historico.transacao(esc, rotulo="Editar níveis") as t:
            for tipo, x, y in passos:
                if tipo == "mover":
                    _mover(a, [novos.get(g, g) for g in x], y)
                elif tipo == "inserir":
                    novos[x] = _inserir(a, y._replace(vizinho=novos.get(y.vizinho, y.vizinho)))
                else:
                    n = a.by_guid(novos.get(x, x))
                    antigo, n.Name = n.Name, y
                    seguir_nome(a, n, antigo, y)
    return t.resumo
