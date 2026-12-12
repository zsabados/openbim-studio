# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mudar a cota do nível, motor sem Qt (spec F2-S03 §2.1 a §2.4 e §2.6). Unidade sempre a do arquivo."""
from collections import namedtuple

import ifcopenshell.util.placement as U
import numpy

Nivel = namedtuple("Nivel", "guid nome cota")
MudarCota = namedtuple("MudarCota", "nivel cota acima")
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


def _planejar(arquivo, plano):  # valida o plano inteiro sem mexer; [(guids movidos, dz)] por operação com mudança
    cotas = {n.guid: n.cota for n in ler_niveis(arquivo)}
    inicio, passos = dict(cotas), []
    for op in plano:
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
            passos.append((movem, dz))
    return passos if any(abs(cotas[g] - inicio[g]) >= 1e-9 for g in cotas) else []


def previa(arquivo, plano):
    return Previa({g: len(dependentes(arquivo, g)) for movem, _ in _planejar(arquivo, plano) for g in movem})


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
        with historico.transacao(esc, rotulo="Editar níveis") as t:
            for movem, dz in passos:
                _mover(a, movem, dz)
    return t.resumo
