# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S05-C1a2, parte b: regravar, colineares em lote, coordenadas grandes e ler com forma inconsistente.
Ajudantes na parte a (test_f2_s05_c1a2_oraculo.py). Unidades da API: metros e coordenadas do mundo."""
import math
from fractions import Fraction

import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, nivel, novo  # noqa: F401
from test_f2_s05_c1a2_oraculo import (LAJE, PISO, E_PISO, RET, QUAD, _sem_edit_placement, _pi, _body, _mat,  # noqa: F401
                                      _area_s, _pts_mundo, _confere_ifc_geo, _confere_faixas_z, _confere_shape, _confere_regioes, _ciclo)

_COMPART = ("IfcGeometricRepresentationContext", "IfcMaterialLayerSet", "IfcMaterial", "IfcSlabType", "IfcSlab", "IfcSlabStandardCase")


def _ids_proprios(s, rel_unshared=None):
    ids, vistos, fila = set(), set(), [s.ObjectPlacement, s.Representation] + ([rel_unshared] if rel_unshared else [])
    while fila:
        e = fila.pop()
        if e is None or e.id() in vistos or any(e.is_a(c) for c in _COMPART) or (e.is_a("IfcLocalPlacement") and e != s.ObjectPlacement):
            continue
        vistos.add(e.id())
        ids.add(e.id())
        for v in e:
            fila.extend([v] if hasattr(v, "id") else [x for x in v if hasattr(x, "id")] if isinstance(v, tuple) else [])
    return ids


def _grande(B=999999.5, n=400, dx=0.0012, h=0.026):  # anti-horário em |x|,|y| ~ 1e6, zigue-zague ±2 µm (não colinear)
    pts = []  # cada vértice escolhe o ruído que faz o shoelace ingênuo (sem tirar a origem) errar para o lado negativo
    for i, (x, y) in enumerate([(B + i * dx, B) for i in range(n)] + [(B + (n - 1 - i) * dx, B + h) for i in range(n)]):
        cs = [(x, y + (1 if i % 2 else -1) * (2e-6 + j * 1e-7)) for j in range(20)]
        q = pts[-1] if pts else cs[0]
        pts.append(min(cs, key=lambda c: q[0] * c[1] - c[0] * q[1] - float(Fraction(q[0]) * Fraction(c[1]) - Fraction(c[0]) * Fraction(q[1]))))
    return pts


def test_colineares_em_lote_arco_e_coordenadas_grandes(novo):
    from shapely.geometry import LinearRing, Point
    P, k = _pi(), 1000
    m = novo(casa("IFC4", "MILLIMETRE"), k)
    n = nivel(m.f, "Térreo")
    # Colineares em lote: cada um sozinho desvia <= 1e-6 m, mas tirar os dois desloca a borda 1,8e-6 m; arco R = 2 m a 1,2 mm;
    # coordenadas ~1e6 com shoelace ingênuo de sinal trocado. Regra: borda nunca anda > 1e-6 m, vértices só do original, anti-horário.
    lote = [(1.0, 1.0), (3.0, 1.0000018), (3.01, 1.0000018), (5.0, 1.0), (5.0, 5.0), (1.0, 5.0)]
    arco = [(1.0, 1.0)] + [(1.0 + 2.0 * math.cos(i * 6e-4), 1.0 + 2.0 * math.sin(i * 6e-4)) for i in range(101)]
    grande = _grande()
    assert _area_s(grande) > 0 > math.fsum(grande[i - 1][0] * grande[i][1] - grande[i][0] * grande[i - 1][1] for i in range(len(grande)))
    for pts in (lote, arco, grande):
        s = m.f.by_guid(P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(pts, ()),), 0.0, None, False), fabrica=("Laje 10 cm", [LAJE])))
        [ex] = _body(s).Items
        out = _pts_mundo(s, ex, ex.SweptArea.OuterCurve, k)
        assert _area_s(out) > 0 and tuple(out[0]) == min(map(tuple, out), key=lambda p: (p[1], p[0]))
        assert all(min(math.dist(o, p) for p in pts) <= 1e-6 for o in out)
        anel = LinearRing(out)
        assert max(anel.distance(Point(p)) for p in pts) <= 1e-6 + 1e-9
        _confere_regioes(P.ler(m.f, s.GlobalId).regioes, (P.Regiao(tuple(map(tuple, out)), ()),))
    valido(m.f)


def _editar(m, fn, rotulo="Estragar"):
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo=rotulo):
        fn(esc.arquivo)


_ESTRAGOS = [  # (f, piso, 1º sólido, 2º sólido): forma própria inconsistente -> PisoInvalido, nunca exceção crua
    lambda f, s, a, b: setattr(s, "ObjectPlacement", None),
    lambda f, s, a, b: setattr(s.ContainedInStructure[0], "RelatingStructure", None),
    lambda f, s, a, b: setattr(s, "Representation", None),
    lambda f, s, a, b: setattr(a, "Depth", None),
    lambda f, s, a, b: setattr(a.SweptArea, "OuterCurve", None),
    lambda f, s, a, b: setattr(a.SweptArea.OuterCurve, "Points", a.SweptArea.OuterCurve.Points[:1]),
    lambda f, s, a, b: setattr(b, "Depth", b.Depth * 2),  # sólidos com topos/espessuras diferentes
    lambda f, s, a, b: setattr(a, "ExtrudedDirection", f.createIfcDirection((0.0, 0.6, 0.8))),
    lambda f, s, a, b: setattr(a, "Position", f.createIfcAxis2Placement3D(
        a.Position.Location, f.createIfcDirection((1.0, 0.0, 0.0)), f.createIfcDirection((0.0, 0.0, 1.0)))),
    lambda f, s, a, b: setattr(s.Representation, "Representations", (*s.Representation.Representations, f.createIfcShapeRepresentation(
        _body(s).ContextOfItems, "Body", "SweptSolid", [b]))),  # dois Body
]


@pytest.mark.parametrize("estrago", [None, *range(len(_ESTRAGOS))])
def test_ler_reordena_ou_recusa_forma_inconsistente(novo, estrago):
    P, k = _pi(), 1000
    m = novo(casa("IFC4", "MILLIMETRE"), k)
    n = nivel(m.f, "Térreo")
    h1, h2, r_a = ((2.0, 3.0), (3.0, 3.0), (3.0, 4.0), (2.0, 4.0)), ((4.0, 3.0), (4.5, 3.0), (4.5, 4.0), (4.0, 4.0)), ((0.0, 0.0), (2.0, 0.0), (2.0, 1.5), (0.0, 1.5))
    gid = P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(RET, (h2, h1)), P.Regiao(r_a, ())), 0.0, None, False), fabrica=("Laje 10 cm", [LAJE]))
    s = m.f.by_guid(gid)
    a, b = _body(s).Items
    if estrago is None:  # IFC com sólidos, furos e vértices em outra ordem e sentido: ler devolve a forma canônica
        esp = (P.Regiao(r_a, ()), P.Regiao(RET, (((2.0, 3.0), (2.0, 4.0), (3.0, 4.0), (3.0, 3.0)), ((4.0, 3.0), (4.0, 4.0), (4.5, 4.0), (4.5, 3.0)))))
        _confere_regioes(P.ler(m.f, gid).regioes, esp)

        def reordena(f):
            for c in (b.SweptArea.OuterCurve, *b.SweptArea.InnerCurves):
                q = list(c.Points[:-1])[::-1]
                c.Points = (*q[1:], q[0], q[1])
            b.SweptArea.InnerCurves, _body(s).Items = b.SweptArea.InnerCurves[::-1], (b, a)
        _editar(m, reordena)
        return _confere_regioes(P.ler(m.f, gid).regioes, esp)
    _editar(m, lambda f: _ESTRAGOS[estrago](f, s, a, b))
    with pytest.raises(P.PisoInvalido):
        P.ler(m.f, gid)



def test_regravar_sem_orfaos_e_recusas_c1a2(novo):
    P, k = _pi(), 1000
    m = novo(casa("IFC4", "MILLIMETRE"), k)
    n = nivel(m.f, "Térreo")
    t1, t2 = P.criar_tipo(m.s, m.h, "Laje 10 cm", [LAJE]), P.criar_tipo(m.s, m.h, "Piso ceramico", PISO)
    gid = P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(RET, (((2.0, 3.0), (3.0, 3.0), (3.0, 4.0), (2.0, 4.0)),)),), 0.0, t1, False))
    antes_r = m.foto()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(m.h, "transacao", lambda *a, **kw: pytest.fail("não deve abrir transação"))
        for t, fab, vinc in ((t1, None, {"borda": "eixo"}), (None, None, None), (None, ("Laje 10 cm", PISO), None)):
            with pytest.raises(P.PisoInvalido, match="vínculo" if vinc else None):
                P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(RET, ()),), 0.0, t, False), vinculo=vinc, fabrica=fab)
    for ruim in (n.GlobalId, "0" * 22):
        with pytest.raises(P.PisoInvalido):
            P.ler(m.f, ruim)
    assert R.diferencas(antes_r, m.foto()) == []

    def regravar(s, geo, t, rotulo="Regravar"):  # _regravar recebe geo já validado (contrato interno, como em criar)
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo=rotulo):
            P._regravar(esc.arquivo, s, P._validar_geo(geo), esc.arquivo.by_guid(t))
    # 1 região com furo -> 2 regiões sem furo (muda contagem de sólidos e curvas)
    s, r_a, r_b = m.f.by_guid(gid), P.Regiao(QUAD, ()), P.Regiao(((7.0, 1.0), (9.0, 1.0), (9.0, 3.0), (7.0, 3.0)), ())
    ids_velhos, antes_rg = _ids_proprios(s, [r for r in s.HasAssociations if r.is_a("IfcRelAssociatesMaterial")][0]), m.foto()
    regravar(s, P.GeoPiso(n.GlobalId, (r_b, r_a), -0.05, t2, False), t2)
    assert ids_velhos.isdisjoint({e.id() for e in m.f})
    for cls in ("IfcLocalPlacement", "IfcProductDefinitionShape", "IfcShapeRepresentation", "IfcExtrudedAreaSolid",
                "IfcArbitraryClosedProfileDef", "IfcArbitraryProfileDefWithVoids", "IfcPolyline", "IfcMaterialLayerSetUsage"):
        assert all(m.f.get_inverse(e) for e in m.f.by_type(cls)), f"órfão em {cls}"
    assert _mat(s).ForLayerSet == _mat(m.f.by_guid(t2))
    _confere_ifc_geo(s, k, (r_a, r_b))
    _confere_regioes(P.ler(m.f, gid).regioes, (r_a, r_b))
    _confere_faixas_z(m.f, s, k, 0.0, -0.05, PISO)
    _confere_shape(s, 0.0, -0.05, E_PISO, 20.0, (r_a, r_b))
    valido(m.f)
    _ciclo(m, antes_rg, m.foto())
    # IfcRelAssociatesMaterial compartilhada: remove só o piso regravado
    s_o = m.f.by_guid(P.criar(m.s, m.h, P.GeoPiso(n.GlobalId, (P.Regiao(((10.0, 1.0), (12.0, 1.0), (12.0, 3.0), (10.0, 3.0)), ()),), -0.05, t2, False)))
    [rel_comp], [rel_o] = [[r for r in x.HasAssociations if r.is_a("IfcRelAssociatesMaterial")] for x in (s, s_o)]
    u_o = rel_o.RelatingMaterial  # usage do s_o sai junto com a relação (sem órfão criado pelo próprio teste)
    _editar(m, lambda f: (setattr(rel_comp, "RelatedObjects", (s, s_o)), f.remove(rel_o), f.remove(u_o)), "Compartilhar")
    ids_v2, antes_c = _ids_proprios(s, None), m.foto()
    regravar(s, P.GeoPiso(n.GlobalId, (r_a,), 0.0, t1, False), t1, "Regravar compartilhado")
    assert ids_v2.isdisjoint({e.id() for e in m.f}) and list(rel_comp.RelatedObjects) == [s_o]
    assert _mat(s).ForLayerSet == _mat(m.f.by_guid(t1)) and _mat(s_o).ForLayerSet == _mat(m.f.by_guid(t2))
    valido(m.f)
    _ciclo(m, antes_c, m.foto())
    for attr in ("ObjectPlacement", "Representation"):  # piso parcial (sem posição ou sem corpo): _regravar não quebra
        _editar(m, lambda f: setattr(s, attr, None))
        antes_p = m.foto()
        regravar(s, P.GeoPiso(n.GlobalId, (r_b,), 0.0, t1, False), t1)
        _confere_ifc_geo(s, k, (r_b,))
        _confere_regioes(P.ler(m.f, gid).regioes, (r_b,))
        _ciclo(m, antes_p, m.foto())
