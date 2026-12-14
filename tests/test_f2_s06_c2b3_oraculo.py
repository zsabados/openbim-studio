# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C2b parte 3 (rede no limite de confiança, 26 mutações `$`/ciclos, unidades malformadas,
overflow 1e308, IfcLogical UNKNOWN em Pset_BeamCommon.LoadBearing).
Autossuficiente (importa apenas helpers de c1a/c2a/c2b existentes na worktree). Escolhas mínimas:
  (1) Rede no limite de confiança: qualquer Exception inesperada -> ("travada", "ilegivel") e EstruturaInvalida("ilegivel").
  (2) Unidades malformadas (IFCUNITASSIGNMENT($), IFCSIUNIT sem nome, ConversionFactor=$, ValueComponent=$, fator 0) -> "ilegivel".
  (3) Pset_BeamCommon.LoadBearing com IfcLogical UNKNOWN/True/False mantém viga editável (Pset opcional na viga, spec §2);
      Psets malformados/cíclicos nunca lançam exceção nem entram em loop (aceito "editavel" ou ("travada", "ilegivel"))."""
import math
import signal
import threading

import ifcopenshell
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import ESQ as ESQ4, _es, casa_ok, geov, valido
from test_f2_s06_c2a_oraculo import ESQ, corpo, poli, pt, raiz, rep, ret, sem_material, tipo_de, tira_rep
from test_f2_s06_c2b_oraculo import BH, BW, DESL, P1, P2

_ULT, _VAL_OK = (lambda l: l[: l.rfind(",")] + ",$);"), set()


class _TempoEsgotado(BaseException):
    pass


def _com_limite(fn, seg=1.0):
    if not (hasattr(signal, "SIGALRM") and threading.current_thread() is threading.main_thread()):
        return fn()
    ant = signal.signal(signal.SIGALRM, lambda _s, _f: (_ for _ in ()).throw(_TempoEsgotado("timeout: loop infinito")))
    signal.setitimer(signal.ITIMER_REAL, seg)
    try:
        return fn()
    except _TempoEsgotado as e:
        pytest.fail(str(e))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0); signal.signal(signal.SIGALRM, ant)  # noqa: E702


_troca = lambda f, eid, nova: ifcopenshell.file.from_string("\n".join(nova(l) if l.startswith(f"#{eid}=") else l for l in f.to_string().splitlines()))  # noqa: E731


def _cifrao(f, ent, attr):
    idx = next(i for i in range(len(ent)) if ent.attribute_name(i) == attr)
    def _mut(linha):
        p0, p1 = linha.index("("), linha.rindex(")")
        s, args, cur, prof, q, i = linha[p0 + 1 : p1], [], [], 0, False, 0
        while i < len(s):
            ch = s[i]
            if q and ch == "'" and i + 1 < len(s) and s[i + 1] == "'":
                cur.append("''"); i += 2; continue  # noqa: E702
            q = (not q) if ch == "'" else q
            prof += (1 if ch == "(" else -1) if (not q and ch in "()") else 0
            if not q and ch == "," and prof == 0:
                args.append("".join(cur)); cur = []  # noqa: E702
            else:
                cur.append(ch)
            i += 1
        args.append("".join(cur)); args[idx] = "$"  # noqa: E702
        return f"{linha[:p0 + 1]}{','.join(args)}{linha[p1:]}"
    return _troca(f, ent.id(), _mut)


def _base_v(novo, esquema, unidade):
    E, k = _es(), (1000 if unidade == "MILLIMETRE" else 1)
    m = novo(casa_ok(esquema, unidade), k)
    gid = E.criar_viga(m.s, m.h, geov(m, "Cobertura", p1=P1, p2=P2, deslocamento=DESL, largura=BW, altura=BH), fabrica=("V1", "Concreto"))
    if (esquema, unidade) not in _VAL_OK:
        valido(m.f); _VAL_OK.add((esquema, unidade))  # noqa: E702
    return E, k, m, gid, m.f.by_guid(gid)

def _travada(f, gid, motivo):
    E, antes = _es(), f.to_string()
    r = _com_limite(lambda: E.reconhecer_editavel_viga(f, gid))
    assert isinstance(r, E.Reconhecimento) and r._fields == ("estado", "motivo") and r.estado == "travada" and isinstance(r.motivo, str) and r.motivo and (motivo == "*" or r.motivo == motivo), r
    with pytest.raises(E.EstruturaInvalida) as exc:
        _com_limite(lambda: E.ler_viga(f, gid))
    assert r.motivo in str(exc.value) and f.to_string() == antes

def _editavel(f, gid):
    E, antes = _es(), f.to_string()
    assert _com_limite(lambda: E.reconhecer_editavel_viga(f, gid)) == ("editavel", None)
    g = _com_limite(lambda: E.ler_viga(f, gid))
    assert isinstance(g, E.GeoViga) and all(math.isfinite(v) for v in (*g.p1, *g.p2, g.deslocamento, g.largura, g.altura)) and f.to_string() == antes
    return g

class _ArqExplode:
    def __init__(self, f, exc): self._f, self._exc = f, exc  # noqa: E704
    def by_guid(self, g): return self._f.by_guid(g)  # noqa: E704
    def by_type(self, *a, **kw): raise self._exc  # noqa: E704
    def to_string(self): return self._f.to_string()  # noqa: E704
    def __getattr__(self, n): return getattr(self._f, n)  # noqa: E704

@pytest.mark.parametrize("exc", [RecursionError("c"), SystemError("s"), ZeroDivisionError("0"), KeyError("k"),
                                 TypeError("t"), AttributeError("a"), RuntimeError("r")], ids=lambda e: type(e).__name__)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_rede_limite_confianca_viga(novo, esquema, unidade, exc):
    _, _, m, gid, _ = _base_v(novo, esquema, unidade); antes = m.f.to_string()  # noqa: E702
    _travada(_ArqExplode(m.f, exc), gid, "ilegivel")
    assert m.f.to_string() == antes


@pytest.mark.parametrize("caso,motivo", [
    ("rel_mat_inst_none", "material"), ("rel_mat_tipo_none", "material"), ("pds_reps_none", "corpo"),
    ("rel_cont_struct_none", "sem_nivel"), ("pt_pl_none", "grade"), ("pt_axis_none", "eixo"),
    ("pt_outer_none", "perfil"), ("ciclo_pl_auto", "grade"), ("ciclo_pl_dois", "grade"), ("ciclo_nivel", "sem_nivel"),
])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_malformado_step_e_ciclos_viga(novo, esquema, unidade, caso, motivo):
    _, k, m, gid, beam = _base_v(novo, esquema, unidade)
    f = m.f
    if caso == "rel_mat_inst_none":
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="mal"):
            sem_material(f, beam)
            rid = raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[beam], RelatingMaterial=f.by_type("IfcMaterial")[0]).id()
        f2 = _troca(f, rid, _ULT)
    elif caso == "rel_mat_tipo_none":
        rid = next(r for r in tipo_de(f, beam).HasAssociations if r.is_a("IfcRelAssociatesMaterial")).id()
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="tira"):
            [f.remove(r) for r in list(beam.HasAssociations) if r.is_a("IfcRelAssociatesMaterial")]
        f2 = _troca(f, rid, _ULT)
    elif caso == "pds_reps_none":
        pid = beam.Representation.id(); f2 = _troca(f, pid, lambda _l: f"#{pid}=IFCPRODUCTDEFINITIONSHAPE($,$,$);")  # noqa: E702
    elif caso == "rel_cont_struct_none":
        f2 = _troca(f, beam.ContainedInStructure[0].id(), _ULT)
    elif caso in ("pt_pl_none", "pt_axis_none", "pt_outer_none"):
        if caso == "pt_outer_none":
            with m.s.escrever() as esc, m.h.transacao(esc, rotulo="arb"):
                sem_material(f, beam); corpo(beam).SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, poli(f, k, ret(-BW / 2, BW / 2, -BH / 2, BH / 2)))  # noqa: E702
            pid = corpo(beam).SweptArea.OuterCurve.Points[0].id()
        else:
            pid = (beam.ObjectPlacement.RelativePlacement.Location if caso == "pt_pl_none" else rep(beam, "Axis").Items[0].Points[0]).id()
        f2 = _troca(f, pid, lambda _l: f"#{pid}=IFCCARTESIANPOINT($);")
    elif caso == "ciclo_pl_auto":
        pl, rp = beam.ObjectPlacement.id(), beam.ObjectPlacement.RelativePlacement.id()
        f2 = _troca(f, pl, lambda _l: f"#{pl}=IFCLOCALPLACEMENT(#{pl},#{rp});")
    elif caso == "ciclo_pl_dois":
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="pai"):
            pai = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(pt(f, 0, 0, 0))); beam.ObjectPlacement.PlacementRelTo = pai  # noqa: E702
        pl, pid2, prp = beam.ObjectPlacement.id(), pai.id(), pai.RelativePlacement.id()
        f2 = _troca(f, pid2, lambda _l: f"#{pid2}=IFCLOCALPLACEMENT(#{pl},#{prp});")
    else:
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="abs"):
            beam.ObjectPlacement.PlacementRelTo = None
        np = nivel(f, "Cobertura").ObjectPlacement; nid, nrp = np.id(), np.RelativePlacement.id()  # noqa: E702
        f2 = _troca(f, nid, lambda _l: f"#{nid}=IFCLOCALPLACEMENT(#{nid},#{nrp});")
    _travada(f2, gid, motivo)

@pytest.mark.parametrize("caso", ["unit_assignment_units_none", "siunit_name_none", "conv_unit_factor_zero",
                                  "conv_unit_factor_none", "measure_with_unit_val_none"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_unidades_malformadas_viga(novo, esquema, unidade, caso):
    _, _, m, gid, _ = _base_v(novo, esquema, unidade); f = m.f  # noqa: E702
    if caso == "unit_assignment_units_none":
        f2 = _cifrao(f, f.by_type("IfcUnitAssignment")[0], "Units")
    elif caso == "siunit_name_none":
        sid = next(u for u in f.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT").id()
        f2 = _troca(f, sid, lambda _l: f"#{sid}=IFCSIUNIT(*,.LENGTHUNIT.,$,$);")
    else:
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="cu"):
            si = next(u for u in f.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT")
            mu = f.createIfcMeasureWithUnit(f.createIfcLengthMeasure(0.0 if caso == "conv_unit_factor_zero" else 0.0254), si)
            cu = f.createIfcConversionBasedUnit(f.createIfcDimensionalExponents(1, 0, 0, 0, 0, 0, 0), "LENGTHUNIT", "U", mu)
            ua = f.by_type("IfcUnitAssignment")[0]; ua.Units = [cu if u == si else u for u in ua.Units]  # noqa: E702
        f2 = ifcopenshell.file.from_string(f.to_string()) if caso == "conv_unit_factor_zero" else _cifrao(
            f, cu if caso == "conv_unit_factor_none" else mu, "ConversionFactor" if caso == "conv_unit_factor_none" else "ValueComponent")
    _travada(f2, gid, "ilegivel")


@pytest.mark.parametrize("caso", ["cadeia_completa_nan", "overflow_m_x", "overflow_wb_perfil", "overflow_depth_1e308"])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_overflow_viga(novo, esquema, unidade, caso):
    _, k, m, gid, beam = _base_v(novo, esquema, unidade)
    f, ex, a3, d = m.f, corpo(beam), m.f.createIfcAxis2Placement3D, m.f.createIfcDirection
    pl_b = lambda z: f.createIfcLocalPlacement(None, a3(pt(f, 1e308, 0., z), d((1, 0, 0)), d((0, 1, 0))))  # noqa: E731
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo=caso):
        sem_material(f, beam); tira_rep(f, beam, "Axis")  # noqa: E702
        if caso == "cadeia_completa_nan":
            nivel(f, "Cobertura").ObjectPlacement = f.createIfcLocalPlacement(f.createIfcLocalPlacement(None, a3(pt(f, 1e308, 0., 1e308))), a3(pt(f, 1e308, 0., 1e308)))
            beam.ObjectPlacement, ex.Position = pl_b(1e308), a3(pt(f, 1e308, 0., 1e308))
        elif caso == "overflow_m_x":
            beam.ObjectPlacement, ex.Position = pl_b(3. * k), a3(pt(f, 0., 0., 1e308))
        elif caso == "overflow_wb_perfil":
            beam.ObjectPlacement = pl_b(3. * k)
            ex.SweptArea = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(pt(f, 1e308, 0.)), BW * k, BH * k)
        else:
            ex.Depth = 1e308
    _travada(f, gid, "*")


@pytest.mark.parametrize("val_ifc", ["UNKNOWN", True, False])
@pytest.mark.parametrize("esquema,unidade", ESQ4)
def test_loadbearing_ifclogical_viga(novo, esquema, unidade, val_ifc):
    _, _, m, gid, beam = _base_v(novo, esquema, unidade)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="logical"):
        next(r for r in beam.IsDefinedBy if r.is_a("IfcRelDefinesByProperties")).RelatingPropertyDefinition.HasProperties[0].NominalValue = m.f.createIfcLogical(val_ifc)
    _editavel(m.f, gid)

_MUTS = [
    ("Representation", 1, 0), ("Representations", 1, 0), ("Items", 1, 0), ("Position", 0, 0), ("ObjectPlacement", 1, 0), ("PlacementRelTo", 0, 0),
    ("Axis", 0, 0), ("RefDirection", 0, 0), ("ExtrudedDirection", 1, 0), ("Depth", 1, 0), ("SweptArea", 1, 0), ("XDim", 1, 0), ("YDim", 1, 0),
    ("RelatingMaterial", 1, 0), ("MaterialProfiles", 1, 1), ("Profile", 1, 1), ("IsTypedBy", 1, 0), ("HasAssociations", 0, 0), ("Name", 0, 0),
    ("RelatingStructure", 1, 0), ("Location", 1, 0), ("UnitAssignment", 1, 0), ("SIUnit", 1, 0), ("RelatingPropertyDefinition", 0, 0),
    ("ComplexHasProperties", 0, 0), ("ComplexCiclo", 0, 0),
]

@pytest.mark.parametrize("nome,obrig,esquema,unidade", [pytest.param(nm, ob, e, u, id=f"{nm}-{e}") for nm, ob, so4 in _MUTS for e, u in ESQ if not so4 or e == "IFC4"])
def test_robustez_26_mutacoes_cifrao_viga(novo, nome, obrig, esquema, unidade):
    E, _, m, gid, beam = _base_v(novo, esquema, unidade); f, ex, tp = m.f, corpo(beam), tipo_de(m.f, beam)  # noqa: E702
    if nome == "SIUnit":
        sid = next(u for u in f.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT").id()
        f2 = _troca(f, sid, lambda _l: f"#{sid}=IFCSIUNIT(*,.LENGTHUNIT.,$,$);")
    elif nome in ("ComplexHasProperties", "ComplexCiclo"):
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="cp"):
            ps = next(r.RelatingPropertyDefinition for r in beam.IsDefinedBy if r.is_a("IfcRelDefinesByProperties"))
            cp = f.createIfcComplexProperty("C", None, "U", [ps.HasProperties[0]]); ps.HasProperties = (*ps.HasProperties, cp)  # noqa: E702
        f2 = _cifrao(f, cp, "HasProperties") if nome == "ComplexHasProperties" else _troca(f, cp.id(), lambda _l: f"#{cp.id()}=IFCCOMPLEXPROPERTY('C',$,'U',(#{cp.id()}));")
    else:
        rm = next(r for r in (*beam.HasAssociations, *tp.HasAssociations) if r.is_a("IfcRelAssociatesMaterial"))
        rt = next(r for r in f.by_type("IfcRelDefinesByType") if beam in r.RelatedObjects)
        rp = next(r for r in beam.IsDefinedBy if r.is_a("IfcRelDefinesByProperties"))
        mp = {"Representation": (beam, "Representation"), "Representations": (beam.Representation, "Representations"), "Items": (rep(beam, "Body"), "Items"),
              "Position": (ex, "Position"), "ObjectPlacement": (beam, "ObjectPlacement"), "PlacementRelTo": (beam.ObjectPlacement, "PlacementRelTo"),
              "Axis": (beam.ObjectPlacement.RelativePlacement, "Axis"), "RefDirection": (beam.ObjectPlacement.RelativePlacement, "RefDirection"),
              "ExtrudedDirection": (ex, "ExtrudedDirection"), "Depth": (ex, "Depth"), "SweptArea": (ex, "SweptArea"), "XDim": (ex.SweptArea, "XDim"),
              "YDim": (ex.SweptArea, "YDim"), "RelatingMaterial": (rm, "RelatingMaterial"), "IsTypedBy": (rt, "RelatingType"), "HasAssociations": (rm, "RelatedObjects"),
              "Name": (beam, "Name"), "RelatingStructure": (beam.ContainedInStructure[0], "RelatingStructure"), "Location": (beam.ObjectPlacement.RelativePlacement, "Location"),
              "UnitAssignment": (f.by_type("IfcUnitAssignment")[0], "Units"), "RelatingPropertyDefinition": (rp, "RelatingPropertyDefinition")}
        mps = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")) if nome in ("MaterialProfiles", "Profile") else None
        ent, attr = ((mps, "MaterialProfiles") if nome == "MaterialProfiles" else (mps.MaterialProfiles[0], "Profile")) if mps else mp[nome]
        f2 = _cifrao(f, ent, attr)
    antes = f2.to_string()
    r = _com_limite(lambda: E.reconhecer_editavel_viga(f2, gid))
    assert isinstance(r, E.Reconhecimento) and r._fields == ("estado", "motivo") and (not obrig or r.estado == "travada"), (nome, r)
    _editavel(f2, gid) if r.estado == "editavel" else _travada(f2, gid, r.motivo)
    assert f2.to_string() == antes
