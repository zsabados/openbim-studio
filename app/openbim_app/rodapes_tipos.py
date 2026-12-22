# SPDX-License-Identifier: AGPL-3.0-or-later
"""Perfis e tipos de rodapé (IfcCoveringType SKIRTINGBOARD). Metros na API; sem Qt. A fachada é `rodapes`."""

import math
from collections import namedtuple

import ifcopenshell.util.element as UE

from openbim_app import paredes as P
from openbim_app import pisos

RodapeInvalido = pisos.PisoInvalido
PERFIS = ("reto", "boleado", "chanfrado", "friso")
TipoRodape = namedtuple("TipoRodape", "guid nome perfil altura espessura raio material editavel")
TIPOS_FABRICA = (
    ("Rodapé reto", "reto", 0.07, 0.015, 0.0, "Madeira"),
    ("Rodapé boleado", "boleado", 0.07, 0.015, 0.01, "Madeira"),
    ("Rodapé chanfrado", "chanfrado", 0.07, 0.015, 0.01, "Madeira"),
    ("Rodapé com friso", "friso", 0.07, 0.015, 0.005, "Madeira"),
)
_PREDEF, _PSET = "SKIRTINGBOARD", "OBIM_Rodape"
_checar, _num, _txt = pisos._checar, pisos._num, pisos._txt


def _params(perfil, altura, espessura, raio):
    _checar(isinstance(perfil, str) and perfil in PERFIS, "perfil inválido")
    h, e, r = _num(altura, "altura"), _num(espessura, "espessura"), _num(raio, "raio")
    _checar(0.01 <= h <= 1.0 and 0.002 <= e <= 0.1, "altura ou espessura fora da faixa")
    if perfil == "reto":
        return perfil, h, e, 0.0
    if perfil == "friso":
        _checar(0 < r < e and 3 * r < h - 1e-9, "raio inválido para o friso")
    else:
        _checar(0 < r <= e and r < h, "raio inválido")
    return perfil, h, e, r


def perfil_pontos(perfil, altura, espessura, raio):
    """Seção (profundidade a partir da parede, altura), anti-horária."""
    perfil, h, e, r = _params(perfil, altura, espessura, raio)
    if perfil == "reto":
        pts = [(e, h)]
    elif perfil == "chanfrado":
        pts = [(e, h - r), (e - r, h)]
    elif perfil == "boleado":
        pts = [(e - r + r * math.cos(i * math.pi / 16), h - r + r * math.sin(i * math.pi / 16)) for i in range(9)]
    else:
        pts = [(e, h - 2 * r), (e - r, h - 2 * r), (e - r, h - r), (e, h - r), (e, h)]
    saida = []
    for p in ((0.0, 0.0), (e, 0.0), *pts, (0.0, h)):
        if not saida or math.dist(p, saida[-1]) > 1e-9:
            saida.append(p)
    return saida


def _por(f, guid):
    try:
        return f.by_guid(guid) if isinstance(guid, str) else None
    except (RuntimeError, TypeError):
        return None


def _eh(e, classe="IfcCovering"):
    return e is not None and e.is_a(classe) and UE.get_predefined_type(e) == _PREDEF


def _predef(f, atributo):  # o IFC2X3 não tem SKIRTINGBOARD na lista
    return {"PredefinedType": _PREDEF} if f.schema != "IFC2X3" else {"PredefinedType": "USERDEFINED", atributo: _PREDEF}


def _curva(f, altura, perfil, espessura, raio, sinal=1):
    k = P._k(f)
    pts = [f.createIfcCartesianPoint((sinal * d * k, z * k)) for d, z in perfil_pontos(perfil, altura, espessura, raio)]
    return f.createIfcArbitraryClosedProfileDef("AREA", None, f.createIfcPolyline([*pts, pts[0]]))


def _ler_tipo(f, tp):
    try:
        k = P._k(f)
        [ps] = [p for p in tp.HasPropertySets if p.Name == _PSET]
        v = {p.Name: p.NominalValue.wrappedValue for p in ps.HasProperties}
        [m] = [r.RelatingMaterial for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        material = (m.MaterialProfiles[0].Material if m.is_a("IfcMaterialProfileSet") else m).Name
        perfil, h, e, r = _params(v["Perfil"], v["Altura"] / k, v["Espessura"] / k, v["Raio"] / k)
        return TipoRodape(tp.GlobalId, tp.Name or "", perfil, h, e, r, material, True)
    except (AttributeError, TypeError, ValueError, KeyError, IndexError):
        return TipoRodape(tp.GlobalId, tp.Name or "", None, None, None, None, None, False)


def _tipos(f):
    return [t for t in f.by_type("IfcCoveringType") if _eh(t, "IfcCoveringType")]


def listar_tipos(arquivo):
    return sorted((_ler_tipo(arquivo, t) for t in _tipos(arquivo)), key=lambda t: t.nome)


def _ent_tipo(f, guid):
    tp = _por(f, guid)
    _checar(_eh(tp, "IfcCoveringType") and _ler_tipo(f, tp).editavel, "tipo inexistente")
    return tp


def _props(f, perfil, h, e, r):
    k = P._k(f)
    medida = lambda nome, v: f.createIfcPropertySingleValue(nome, None, f.createIfcLengthMeasure(v * k), None)  # noqa: E731
    return [f.createIfcPropertySingleValue("Perfil", None, f.createIfcLabel(perfil), None),
            medida("Altura", h), medida("Espessura", e), medida("Raio", r)]


def _material(f, nome):
    return next((m for m in f.by_type("IfcMaterial") if m.Name == nome), None) or f.createIfcMaterial(nome)


def _novo_tipo(f, nome, perfil, h, e, r, material):
    tp = P._rel(f, "IfcCoveringType", Name=nome, **_predef(f, "ElementType"))
    tp.HasPropertySets = [P._rel(f, "IfcPropertySet", Name=_PSET, HasProperties=_props(f, perfil, h, e, r))]
    m = _material(f, material)
    if f.schema != "IFC2X3":
        item = f.createIfcMaterialProfile(nome, None, m, _curva(f, h, perfil, e, r), None, None)
        m = f.createIfcMaterialProfileSet(nome, None, [item], None)
    P._rel(f, "IfcRelAssociatesMaterial", RelatedObjects=[tp], RelatingMaterial=m)
    return tp


def _nome_livre(f, nome, menos=None):
    _checar(nome not in {(t.Name or "").strip() for t in _tipos(f) if t != menos}, "nome repetido")


def criar_tipo(sessao, historico, nome, perfil, altura, espessura, raio, material):
    nome, material = _txt(nome, "nome"), _txt(material, "material")
    params = _params(perfil, altura, espessura, raio)
    with sessao.escrever(espera=0.2) as esc:
        f = esc.arquivo
        _nome_livre(f, nome)
        with historico.transacao(esc, rotulo="Criar tipo de rodapé"):
            return _novo_tipo(f, nome, *params, material).GlobalId


def _regravar_tipo(f, tp, nome1, perfil1, h, e, r, material1):  # no lugar: não troca pset, conjunto nem relação
    tp.Name = nome1
    [ps] = [p for p in tp.HasPropertySets if p.Name == _PSET]
    velhas = ps.HasProperties
    ps.HasProperties = _props(f, perfil1, h, e, r)
    for p in velhas:
        UE.remove_deep2(f, p)
    [rel] = [x for x in tp.HasAssociations if x.is_a("IfcRelAssociatesMaterial")]
    m = rel.RelatingMaterial
    if m.is_a("IfcMaterialProfileSet"):
        item = m.MaterialProfiles[0]
        velho = item.Profile
        item.Profile, item.Material = _curva(f, h, perfil1, e, r), _material(f, material1)
        item.Name = m.Name = nome1
        UE.remove_deep2(f, velho)
    else:
        rel.RelatingMaterial = _material(f, material1)
