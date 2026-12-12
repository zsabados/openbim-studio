# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eixos (`IfcGrid`) no IFC (spec F2-S03 §2.7). Sem Qt; escrita só dentro de `Historico.transacao`."""
from collections import namedtuple
from itertools import count
from math import isfinite

import ifcopenshell.guid
import numpy as np
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as UP
import ifcopenshell.util.unit as UU

from openbim_app.vistas_ifc import _kw

Eixo = namedtuple("Eixo", "nome posicao")
Grade = namedtuple("Grade", "guid eixos_u eixos_v editavel")
_EPS = 1e-6


class GradeInvalida(ValueError):
    """Grade recusada: direção vazia, nome repetido ou grade existente que não é retangular."""


def nome_seguinte(nomes, direcao):
    usados = set(nomes)
    for n in count(1):
        nome = str(n)
        if direcao == "u":  # A..Z, AA, AB.. (base 26 sem zero)
            nome, k = "", n
            while k:
                k, r = divmod(k - 1, 26)
                nome = chr(65 + r) + nome
        if nome not in usados:
            return nome


def _pts(eixo):  # (x, y) da polilinha, em unidades do arquivo; None se não for polilinha
    c = eixo.AxisCurve
    return [tuple(p.Coordinates)[:2] for p in c.Points] if c is not None and c.is_a("IfcPolyline") else None


def ler_grade(arquivo):
    g = next(iter(arquivo.by_type("IfcGrid")), None)
    if g is None:
        return None
    s, ok = UU.calculate_unit_scale(arquivo), not g.WAxes

    def lado(eixos, fixa):  # fixa: índice da coordenada constante na direção
        nonlocal ok
        saida = []
        for e in eixos or ():
            p = _pts(e)
            if e.HasIntersections or p is None or len(p) != 2 or abs(p[0][fixa] - p[1][fixa]) > _EPS / s:
                ok, pos = False, None
            else:
                pos = p[0][fixa] * s
            saida.append(Eixo(e.AxisTag, pos))
        return tuple(saida)

    u, v = lado(g.UAxes, 1), lado(g.VAxes, 0)
    return Grade(g.GlobalId, u, v, ok)


def aplicar_grade(sessao, historico, eixos_u, eixos_v):
    u, v = [(str(n), float(p)) for n, p in eixos_u], [(str(n), float(p)) for n, p in eixos_v]
    nomes = [n for n, _ in u + v]
    if not u or not v or len(set(nomes)) != len(nomes):
        raise GradeInvalida("direção vazia ou nome repetido")
    if not all(isfinite(p) for _, p in u + v):
        raise GradeInvalida("posição não finita")
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        atual = ler_grade(f)
        if atual is not None and not atual.editavel:
            raise GradeInvalida("grade existente não é retangular")
        s = UU.calculate_unit_scale(f)
        ed = next(iter(f.by_type("IfcBuilding")), None)
        if ed is None:
            raise GradeInvalida("arquivo sem edifício")
        try:
            kw = _kw(f)
        except ValueError:
            raise GradeInvalida("IFC2X3 sem IfcOwnerHistory: não dá para gravar a grade") from None
        with historico.transacao(esc, rotulo="Editar grade" if atual else "Criar grade") as t:
            if atual:
                g = f.by_guid(atual.guid)
                velhos = list(g.UAxes) + list(g.VAxes)
                g.UAxes = g.VAxes = None
                for e in velhos:
                    UE.remove_deep2(f, e)
            else:
                pl = f.createIfcLocalPlacement(ed.ObjectPlacement, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0))))
                extra = {} if f.schema == "IFC2X3" else {"PredefinedType": "RECTANGULAR"}
                g = f.create_entity("IfcGrid", GlobalId=ifcopenshell.guid.new(), ObjectPlacement=pl, **kw, **extra)
                f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatedElements=[g], RelatingStructure=ed, **kw)

            def lado(lista, outra, u_):
                a, b = (min(p for _, p in outra) - 1.0) / s, (max(p for _, p in outra) + 1.0) / s
                eixos = []
                for nome, p in lista:
                    pts = [(a, p / s), (b, p / s)] if u_ else [(p / s, a), (p / s, b)]
                    curva = f.createIfcPolyline([f.createIfcCartesianPoint(x) for x in pts])
                    eixos.append(f.createIfcGridAxis(nome, curva, True))
                return eixos

            g.UAxes, g.VAxes = lado(u, v, True), lado(v, u, False)
    return t.resumo


def _mundo(m, pt, s):  # (x, y) locais em unidades do arquivo -> (x, y, z) em metros no mundo
    return tuple(float(c) * s for c in (m @ [pt[0], pt[1], 0.0, 1.0])[:3])


def segmentos(arquivo):
    s, saida = UU.calculate_unit_scale(arquivo), []
    for g in arquivo.by_type("IfcGrid"):
        m = UP.get_local_placement(g.ObjectPlacement) if g.ObjectPlacement else np.eye(4)
        cont = next((r.RelatingStructure for r in g.ContainedInStructure), None)
        niveis = [None]
        if cont is not None and cont.is_a("IfcBuilding"):  # repete em cada nível: z do placement do nível, no mundo
            niveis = [n for r in cont.IsDecomposedBy for n in r.RelatedObjects if n.is_a("IfcBuildingStorey")]
            niveis = [float(UP.get_local_placement(n.ObjectPlacement)[2][3]) * s for n in niveis] or [None]
        for e in list(g.UAxes or ()) + list(g.VAxes or ()) + list(g.WAxes or ()):
            p = _pts(e)
            for z in niveis:
                w = [_mundo(m, q, s) for q in p or ()]
                for a, b in zip(w, w[1:]):
                    saida.append((e.AxisTag, a if z is None else (*a[:2], z), b if z is None else (*b[:2], z)))
    return saida
