# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C2a parte 4 (rede no limite de confiança, Psets/unidades malformados, R8 OuterCurve 3D, robustez `$`).
Complementa c2a, c2a2 e c2a3 sem alterá-los. Escolhas mínimas fixadas (decisão do líder, rodada 2):
  (0) Rede no limite de confiança: `reconhecer_editavel_pilar` e `ler_pilar` NUNCA deixam escapar exceção inesperada
      (`Exception`, incluindo `RecursionError`, `SystemError`, `ZeroDivisionError`, `KeyError`, `TypeError`,
      `AttributeError`, `RuntimeError`) de dentro da análise de um IFC importado -> `Reconhecimento("travada", "ilegivel")`
      e `EstruturaInvalida` com `"ilegivel"`; arquivo inalterado.
  (1) Psets malformados (`IfcRelDefinesByProperties` com `RelatingPropertyDefinition=$`, `IfcComplexProperty` com
      `HasProperties=$` na instância ou em `tp.HasPropertySets`, ciclo de `IfcComplexProperty`) -> `("travada", "ilegivel")`
      (spec não define motivo próprio para Pset malformado; em dúvida, reprovar).
  (2) Unidades malformadas (`IFCUNITASSIGNMENT($)`, `IFCSIUNIT(*,.LENGTHUNIT.,$,$)`, `IfcConversionBasedUnit` com
      `ConversionFactor=$`, `IfcMeasureWithUnit` com `ValueComponent=$`, fator `0.0`) -> `("travada", "ilegivel")`.
  (3) R8 `IfcArbitraryClosedProfileDef` com `OuterCurve` 3D (`IfcPolyline` 3D rampa/plana ou `IfcIndexedPolyCurve` com
      `IfcCartesianPointList3D`, com ou sem `Segments`) -> `("travada", "perfil")` (WR2 exige `OuterCurve.Dim = 2`).
  (4) Robustez geral: 20 mutações `$` em atributos de entidades do pilar -> nenhuma exceção escapa e o IFC não muda."""
import math

import ifcopenshell
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _verts, valido
from test_f2_s06_c2a3_oraculo import _base, _checar_travada, _com_limite, _troca_linha
from test_f2_s06_c2a_oraculo import ESQ, D, H, W, corpo, poli, raiz, rep, sem_material, tipo_de, tira_rep


_BASES_VALIDADAS = set()


def _base_valida(novo, esquema, unidade, **kw):
    res = _base(novo, esquema, unidade, **kw)
    chave = (esquema, unidade, tuple(sorted(kw.items())))
    if chave not in _BASES_VALIDADAS:
        valido(res[2].f)
        _BASES_VALIDADAS.add(chave)
    return res


def _split_step_args(corpo_args):
    args, cur, prof, em_str, i, n = [], [], 0, False, 0, len(corpo_args)
    while i < n:
        ch = corpo_args[i]
        if em_str:
            cur.append(ch)
            if ch == "'":
                if i + 1 < n and corpo_args[i + 1] == "'":
                    cur.append("'")
                    i += 1
                else:
                    em_str = False
        elif ch == "'":
            em_str = True
            cur.append(ch)
        elif ch == "(":
            prof += 1
            cur.append(ch)
        elif ch == ")":
            prof -= 1
            cur.append(ch)
        elif ch == "," and prof == 0:
            args.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    args.append("".join(cur))
    return args


def _cifrao_attr(f, ent, attr):
    idx = next(i for i in range(len(ent)) if ent.attribute_name(i) == attr)

    def _mut(linha):
        p0, p1 = linha.index("("), linha.rindex(")")
        args = _split_step_args(linha[p0 + 1 : p1])
        assert idx < len(args), (attr, idx, linha)
        args[idx] = "$"
        return f"{linha[:p0 + 1]}{','.join(args)}{linha[p1:]}"

    return _troca_linha(f, ent.id(), _mut)


class _ArqExplode:
    """Proxy de arquivo IFC que injeta exceção inesperada dentro da análise."""

    def __init__(self, f, exc):
        self._f, self._exc = f, exc

    def by_guid(self, g):
        return self._f.by_guid(g)

    def by_type(self, *a, **kw):
        raise self._exc

    def to_string(self):
        return self._f.to_string()

    def __getattr__(self, nome):
        return getattr(self._f, nome)


# 0. REDE NO LIMITE DE CONFIANÇA: nenhuma Exception inesperada escapa
@pytest.mark.parametrize("exc", [
    pytest.param(RecursionError("ciclo"), id="RecursionError"),
    pytest.param(SystemError("sys"), id="SystemError"),
    pytest.param(ZeroDivisionError("div0"), id="ZeroDivisionError"),
    pytest.param(KeyError("k"), id="KeyError"),
    pytest.param(TypeError("tipo"), id="TypeError"),
    pytest.param(AttributeError("attr"), id="AttributeError"),
    pytest.param(RuntimeError("inesperada"), id="RuntimeError"),
])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_rede_limite_confianca_excecao_inesperada(novo, esquema, unidade, exc):
    _, _, m, gid, _ = _base_valida(novo, esquema, unidade)
    antes = m.f.to_string()
    _checar_travada(_ArqExplode(m.f, exc), gid, "ilegivel")
    assert m.f.to_string() == antes


# 1. ALTA: Psets / IfcRelDefinesByProperties / IfcComplexProperty malformados ou cíclicos
@pytest.mark.parametrize("caso", [
    "rel_props_def_none",
    "complex_prop_has_props_none",
    "complex_prop_ciclo",
    "tipo_has_psets_complex_none",
])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_psets_malformados_ilegivel(novo, esquema, unidade, caso):
    _, _, m, gid, col = _base_valida(novo, esquema, unidade, estrutural=True)
    f = m.f
    if caso == "rel_props_def_none":
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="rel extra"):
            ps_extra = raiz(f, "IfcPropertySet", Name="Pset_Extra", HasProperties=[
                f.createIfcPropertySingleValue("X", None, f.createIfcBoolean(True), None)])
            rel = raiz(f, "IfcRelDefinesByProperties", RelatedObjects=[col], RelatingPropertyDefinition=ps_extra)
        f2 = _cifrao_attr(f, rel, "RelatingPropertyDefinition")
    elif caso in ("complex_prop_has_props_none", "complex_prop_ciclo"):
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="complex"):
            ps = next(r.RelatingPropertyDefinition for r in col.IsDefinedBy if r.is_a("IfcRelDefinesByProperties"))
            cp = f.createIfcComplexProperty("C", None, "U", [ps.HasProperties[0]])
            ps.HasProperties = (*ps.HasProperties, cp)
        f2 = _cifrao_attr(f, cp, "HasProperties") if caso == "complex_prop_has_props_none" else _troca_linha(
            f, cp.id(), lambda _l: f"#{cp.id()}=IFCCOMPLEXPROPERTY('C',$,'U',(#{cp.id()}));")
    else:
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="tp complex"):
            tp = tipo_de(f, col)
            cp = f.createIfcComplexProperty("C", None, "U", [
                f.createIfcPropertySingleValue("A", None, f.createIfcBoolean(True), None)])
            ps = raiz(f, "IfcPropertySet", Name="Pset_TipoExtra", HasProperties=[cp])
            tp.HasPropertySets = (*(tp.HasPropertySets or ()), ps)
        f2 = _cifrao_attr(f, cp, "HasProperties")
    _checar_travada(f2, gid, "ilegivel")


# 2. ALTA: Unidades malformadas (IfcUnitAssignment / IfcSIUnit / IfcConversionBasedUnit / fator 0.0)
@pytest.mark.parametrize("caso", [
    "unit_assignment_units_none",
    "siunit_name_none",
    "conv_unit_factor_zero",
    "conv_unit_factor_none",
    "measure_with_unit_val_none",
])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_unidades_malformadas_ilegivel(novo, esquema, unidade, caso):
    _, _, m, gid, _ = _base_valida(novo, esquema, unidade)
    f = m.f
    if caso == "unit_assignment_units_none":
        f2 = _cifrao_attr(f, f.by_type("IfcUnitAssignment")[0], "Units")
    elif caso == "siunit_name_none":
        sid = next(u for u in f.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT").id()
        f2 = _troca_linha(f, sid, lambda _l: f"#{sid}=IFCSIUNIT(*,.LENGTHUNIT.,$,$);")
    else:
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="conv unit"):
            si = next(u for u in f.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT")
            dim = f.createIfcDimensionalExponents(1, 0, 0, 0, 0, 0, 0)
            mu = f.createIfcMeasureWithUnit(f.createIfcLengthMeasure(0.0 if caso == "conv_unit_factor_zero" else 0.0254), si)
            cu = f.createIfcConversionBasedUnit(dim, "LENGTHUNIT", "U", mu)
            ua = f.by_type("IfcUnitAssignment")[0]
            ua.Units = [cu if u == si else u for u in ua.Units]
        if caso == "conv_unit_factor_zero":
            f2 = ifcopenshell.file.from_string(f.to_string())
        elif caso == "conv_unit_factor_none":
            f2 = _cifrao_attr(f, cu, "ConversionFactor")
        else:
            f2 = _cifrao_attr(f, mu, "ValueComponent")
    _checar_travada(f2, gid, "ilegivel")


# 3. MÉDIA: R8 IfcArbitraryClosedProfileDef com OuterCurve 3D (WR2 exige Dim == 2)
@pytest.mark.parametrize("modo,esquema,unidade", [
    pytest.param("polyline_3d_rampa", e, u, id=f"polyline_3d_rampa-{e}") for e, u in ESQ
] + [
    pytest.param("polyline_3d_plana", e, u, id=f"polyline_3d_plana-{e}") for e, u in ESQ
] + [
    pytest.param("indexed_pointlist3d", "IFC4", "MILLIMETRE", id="indexed_pointlist3d-IFC4"),
    pytest.param("indexed_pointlist3d_segs", "IFC4", "MILLIMETRE", id="indexed_pointlist3d_segs-IFC4"),
])
def test_r8_outer_curve_3d_travada_perfil(novo, modo, esquema, unidade):
    _, k, m, gid, col = _base_valida(novo, esquema, unidade, altura=H)
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo=modo):
        sem_material(f, col)
        tira_rep(f, col, "Axis")
        zs = (0.0, 0.0, 0.0, 0.0, 0.0) if modo == "polyline_3d_plana" else (0.0, 0.5, 1.0, 0.5, 0.0)
        xys = [(-W / 2, -D / 2), (W / 2, -D / 2), (W / 2, D / 2), (-W / 2, D / 2), (-W / 2, -D / 2)]
        pts3 = [(x, y, z) for (x, y), z in zip(xys, zs)]
        if modo.startswith("indexed_pointlist3d"):
            pl = f.createIfcCartesianPointList3D([[v * k for v in p] for p in pts3])
            segs = [f.createIfcLineIndex((1, 2, 3, 4, 5))] if modo == "indexed_pointlist3d_segs" else None
            curva = f.createIfcIndexedPolyCurve(pl, segs, False)
        else:
            curva = poli(f, k, pts3)
        corpo(col).SweptArea = f.createIfcArbitraryClosedProfileDef("AREA", None, curva)
    if modo != "polyline_3d_plana":
        assert float(_verts(col)[:, 2].max()) == pytest.approx(7.0, abs=1e-3)
    _checar_travada(f, gid, "perfil")


# 4. GERAL: Robustez com 20 mutações `$` em atributos de entidades do pilar
_MUTS_CIFRAO = [
    ("Representation", True, False, "retangular"),
    ("Representations", True, False, "retangular"),
    ("Items", True, False, "retangular"),
    ("Position", False, False, "retangular"),
    ("ObjectPlacement", True, False, "retangular"),
    ("PlacementRelTo", False, False, "retangular"),
    ("Axis", False, False, "retangular"),
    ("RefDirection", False, False, "retangular"),
    ("ExtrudedDirection", True, False, "retangular"),
    ("Depth", True, False, "retangular"),
    ("SweptArea", True, False, "retangular"),
    ("XDim", True, False, "retangular"),
    ("YDim", True, False, "retangular"),
    ("Radius", True, False, "circular"),
    ("RelatingMaterial", True, False, "retangular"),
    ("MaterialProfiles", True, True, "retangular"),
    ("Profile", True, True, "retangular"),
    ("IsTypedBy", True, False, "retangular"),
    ("HasAssociations", False, False, "retangular"),
    ("Name", False, False, "retangular"),
]


def _alvo_mutacao(f, col, nome):
    ex, tp = corpo(col), tipo_de(f, col)
    rel_mat = next((r for r in (*col.HasAssociations, *tp.HasAssociations) if r.is_a("IfcRelAssociatesMaterial")))
    rel_tp = next(r for r in f.by_type("IfcRelDefinesByType") if col in r.RelatedObjects)
    mapa = {
        "Representation": (col, "Representation"),
        "Representations": (col.Representation, "Representations"),
        "Items": (rep(col, "Body"), "Items"),
        "Position": (ex, "Position"),
        "ObjectPlacement": (col, "ObjectPlacement"),
        "PlacementRelTo": (col.ObjectPlacement, "PlacementRelTo"),
        "Axis": (col.ObjectPlacement.RelativePlacement, "Axis"),
        "RefDirection": (col.ObjectPlacement.RelativePlacement, "RefDirection"),
        "ExtrudedDirection": (ex, "ExtrudedDirection"),
        "Depth": (ex, "Depth"),
        "SweptArea": (ex, "SweptArea"),
        "XDim": (ex.SweptArea, "XDim"),
        "YDim": (ex.SweptArea, "YDim"),
        "Radius": (ex.SweptArea, "Radius"),
        "RelatingMaterial": (rel_mat, "RelatingMaterial"),
        "IsTypedBy": (rel_tp, "RelatingType"),
        "HasAssociations": (rel_mat, "RelatedObjects"),
        "Name": (col, "Name"),
    }
    if nome in ("MaterialProfiles", "Profile"):
        mps = next(r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
        return (mps, "MaterialProfiles") if nome == "MaterialProfiles" else (mps.MaterialProfiles[0], "Profile")
    return mapa[nome]


@pytest.mark.parametrize("nome,obrig,forma,esquema,unidade", [
    pytest.param(nm, ob, fm, e, u, id=f"{nm}-{e}")
    for nm, ob, so_ifc4, fm in _MUTS_CIFRAO
    for e, u in ESQ
    if not so_ifc4 or e == "IFC4"
])
def test_robustez_mutacoes_cifrao(novo, nome, obrig, forma, esquema, unidade):
    E, _, m, gid, col = _base_valida(novo, esquema, unidade, forma=forma)
    ent, attr = _alvo_mutacao(m.f, col, nome)
    f2 = _cifrao_attr(m.f, ent, attr)
    antes = f2.to_string()
    r = _com_limite(lambda: E.reconhecer_editavel_pilar(f2, gid))
    assert isinstance(r, E.Reconhecimento) and r._fields == ("estado", "motivo")
    if obrig:
        assert r.estado == "travada", (nome, r)
    if r.estado == "editavel":
        assert r.motivo is None
        g = _com_limite(lambda: E.ler_pilar(f2, gid))
        assert isinstance(g, E.GeoPilar) and all(math.isfinite(v) for v in (*g.ponto, g.base, g.altura, g.rotacao)), g
    else:
        assert r.estado == "travada" and isinstance(r.motivo, str) and r.motivo, r
        with pytest.raises(E.EstruturaInvalida) as exc:
            _com_limite(lambda: E.ler_pilar(f2, gid))
        assert r.motivo in str(exc.value)
    assert f2.to_string() == antes
