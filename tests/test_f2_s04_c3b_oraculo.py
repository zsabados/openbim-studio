# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C3b (Opus; só o Opus edita): R2, R5, R9-R12, R15-R17 e o que `ler` devolve numa parede importada
editável (spec §3.1, §3.2; nota da revisão Opus do C1). Montagem, API e `confere`: test_f2_s04_c3a_oraculo.
Geo em metros e mundo: p1/p2 = pontas da linha de localização; sem eixo (R2), linha = eixo no meio do corpo, p1 no MENOR x
local; com eixo (IfcPolyline de 2 pontos, começando em (0,0), sentido +x): p1 = início do eixo; espessura = largura do
perfil; linha = a opção mais próxima dentro de 0,5 mm (R12, spec §3.2); tipo = GlobalId do IfcWallType ou None.
Decisão deste oráculo (spec R16 e §3.1 Geo.tipo "ou None"; PERGUNTA ao líder, a nota do C1 diz o contrário): parede sem tipo,
de resto simples, é editável e `ler` devolve tipo=None. Parede solta (sem nível): ParedeInvalida (c3a, R13)."""
import math

import ifcopenshell.util.placement as U
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, rep, usage
from test_f2_s04_c3a_oraculo import (CASOS, CT, ESQ, LN, S4, A, L, T, c, clone, confere, corpo, montar, params, perfil, poli, pt,
                                     raiz, ret, sem_material, tipo_de, tira, tira_eixo)

O, X, Y = numpy.array((1.0, 2.0)), numpy.array((0.6, 0.8)), numpy.array((-0.8, 0.6))  # parede base: origem, x e y locais


def _r5(m, w, k, qual):  # IfcRectangleProfileDef (centrado na Position); girado 90°: XDim é a espessura
    f, rot = m.f, qual == "girado"
    if qual == "indexada":  # o que o ifcopenshell grava no IFC4 (ficha §1): só segmentos retos
        pl = f.createIfcCartesianPointList2D([[x * k, y * k] for x, y in ret(0, L, A, -A)])
        corpo(w).SweptArea.OuterCurve = f.createIfcIndexedPolyCurve(pl, None, False)
        return
    if qual == "sem":
        tira_eixo(w)
    p = None if qual == "sem" else f.createIfcAxis2Placement2D(pt(f, L / 2 * k, 0), f.createIfcDirection((0.0, 1.0)) if rot else None)
    corpo(w).SweptArea = f.createIfcRectangleProfileDef("AREA", None, p, (T if rot else L) * k, (L if rot else T) * k)


def _r9(onde, a):  # gira em torno do x local: a extrusão, o z do sólido e/ou o z da parede; "_comp" desfaz o giro no filho
    def fn(m, w, k):
        d, volta = m.f.createIfcDirection((0.0, math.sin(a), math.cos(a))), m.f.createIfcDirection((0.0, -math.sin(a), math.cos(a)))
        if onde == "extrusao":
            corpo(w).ExtrudedDirection = d
        if onde.startswith("solido"):
            corpo(w).Position = m.f.createIfcAxis2Placement3D(pt(m.f, 0, 0, 0), d, m.f.createIfcDirection((1.0, 0.0, 0.0)))
        if onde == "solido_comp":  # z do sólido torto, extrusão no mundo vertical
            corpo(w).ExtrudedDirection = volta
        if onde.startswith("posicao"):
            rp = w.ObjectPlacement.RelativePlacement
            x = rp.RefDirection.DirectionRatios
            rp.Axis = m.f.createIfcDirection((-x[1] * math.sin(a), x[0] * math.sin(a), math.cos(a)))
        if onde == "posicao_comp":  # z da parede torto, sólido e extrusão no mundo verticais
            corpo(w).Position = m.f.createIfcAxis2Placement3D(pt(m.f, 0, 0, 0), volta, m.f.createIfcDirection((1.0, 0.0, 0.0)))
        if onde.endswith("comp"):
            Ms = U.get_local_placement(w.ObjectPlacement) @ U.get_axis2placement(corpo(w).Position)
            ok = (Ms[:3, :3] @ corpo(w).ExtrudedDirection.DirectionRatios, Ms[:3, 2]) if onde == "posicao_comp" else (
                Ms[:3, :3] @ corpo(w).ExtrudedDirection.DirectionRatios,)
            assert all(numpy.allclose(v, (0, 0, 1), atol=1e-9) for v in ok), "montagem: compensação não ficou vertical"
    return fn


def _eixo(xy):
    return lambda m, w, k: setattr(rep(w, "Axis"), "Items", [poli(m.f, k, xy)])


def _eixo_curvo(m, w, k):
    f = m.f
    c = f.createIfcCircle(f.createIfcAxis2Placement2D(pt(f, L / 2 * k, -10.0 * k)), math.hypot(L / 2, 10.0) * k)
    rep(w, "Axis").Items = [f.createIfcTrimmedCurve(c, [pt(f, 0, 0)], [pt(f, L * k, 0)], True, "CARTESIAN")]


def _desloca(d):  # corpo e usage andam d em y (usage segue coerente); o eixo fica
    def fn(m, w, k):
        pts = [p.Coordinates for p in corpo(w).SweptArea.OuterCurve.Points]
        corpo(w).SweptArea.OuterCurve = m.f.createIfcPolyline([pt(m.f, x, y + d * k) for x, y in pts])
        usage(w).OffsetFromReferenceLine += d * k
    return fn


def _neg(coerente):
    def fn(m, w, k):
        u = usage(w)
        u.DirectionSense = "NEGATIVE"
        u.OffsetFromReferenceLine += T * k if coerente else 0.0  # NEGATIVE: corpo de offset - t a offset (§2.3)
    return fn


def _outros(m, w, k, qual):
    f = m.f
    if qual == "junta":  # outra parede retangular (mesma forma); só a relação importa aqui
        raiz(f, "IfcRelConnectsPathElements", RelatingElement=w, RelatedElement=clone(f, w, "IfcWall"), RelatingPriorities=[],
             RelatedPriorities=[], RelatingConnectionType="ATEND", RelatedConnectionType="ATSTART")
    elif qual == "simples":
        sem_material(f, w)
        raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[w], RelatingMaterial=f.by_type("IfcMaterial")[0])
    elif qual == "r2":
        tira_eixo(w)
        perfil(ret(0.3, 0.3 + L, A, -A))(m, w, k)
        return clone(f, w, "IfcWallStandardCase")
    elif qual == "base":
        q = w.ObjectPlacement.RelativePlacement.Location
        q.Coordinates = (*q.Coordinates[:2], 0.5 * k)
    elif qual == "eixo_fora_da_origem":  # corpo e eixo andam 0,3 m em x: eixo não começa em (0,0)
        perfil(ret(0.3, 0.3 + L, A, -A))(m, w, k)
        rep(w, "Axis").Items = [poli(f, k, [(0.3, 0), (0.3 + L, 0)])]
    elif qual == "eixo_paralelo":  # corpo e eixo andam 0,05 m em y; usage coerente com o eixo
        perfil(ret(0, L, A + 0.05, -A + 0.05))(m, w, k)
        rep(w, "Axis").Items = [poli(f, k, [(0, 0.05), (L, 0.05)])]
    else:  # r2 sem material, fora da origem; ou lado longo no y local (R10)
        tira_eixo(w)
        sem_material(f, w)
        perfil(ret(0.3, 0.3 + L, 0.1, 0.1 + T) if qual == "r2_solta" else ret(0, T, 0, L))(m, w, k)


CASOS_B = {
    "R2_standardcase_sem_eixo": (c(_outros, "r2"), None, "eixo", False),
    "R2_sem_eixo_sem_material_fora_da_origem": (c(_outros, "r2_solta"), None, "eixo", False),
    "R5_retangulo_posicao": (c(_r5, "pos"), None, "eixo", False),
    "R5_retangulo_girado_90": (c(_r5, "girado"), None, "eixo", False),
    "R5_retangulo_sem_posicao": (c(_r5, "sem"), None, "eixo", S4),
    "R5_polycurve_indexada_reta": (c(_r5, "indexada"), None, "eixo", S4),
    **{f"R9_{o}_2e-3": (_r9(o, 2e-3), "inclinada", "eixo", False) for o in ("extrusao", "posicao", "solido", "posicao_comp", "solido_comp")},
    **{f"R9_{o}_5e-4_passa": (_r9(o, 5e-4), None, "eixo", False) for o in ("extrusao", "posicao")},
    "R10_lado_longo_em_y": (c(_outros, "r10"), "orientacao", "eixo", False),
    "R11_curvo": (_eixo_curvo, "eixo", "eixo", False),
    "R11_tres_pontos": (_eixo([(0, 0), (L / 2, 0), (L, 0)]), "eixo", "eixo", False),
    "R11_fora_do_x": (_eixo([(0, 0), (L, 0.05)]), "eixo", "eixo", False),
    "R11_invertido": (_eixo([(L, 0), (0, 0)]), "eixo", "eixo", False),
    "R11_paralelo_fora_do_x": (c(_outros, "eixo_paralelo"), "eixo", "eixo", False),
    "R11_nao_comeca_em_0": (c(_outros, "eixo_fora_da_origem"), "eixo", "eixo", False),
    "R11_0,6mm_mais_longo": (_eixo([(0, 0), (L + 0.0006, 0)]), "eixo", "eixo", False),
    "R11_0,4mm_mais_longo_passa": (_eixo([(0, 0), (L + 0.0004, 0)]), None, "eixo", False),
    "R12_fora_das_3": (_desloca(0.05), "linha", "eixo", False),
    "R12_0,6mm": (_desloca(0.0006), "linha", "direita", False),
    "R12_0,4mm_passa": (_desloca(-0.0004), None, "esquerda", False),
    "R15_junta_declarada": (c(_outros, "junta"), None, "eixo", False),
    "R16_sem_material": (lambda m, w, k: sem_material(m.f, w), None, "eixo", False),
    "R16_material_simples": (c(_outros, "simples"), None, "eixo", False),
    **{f"R17_negativa_{ln}": (_neg(True), None, ln, False) for ln in LN},
    "R17_negativa_incoerente": (_neg(False), "*", "direita", False),
    "usage_offset_incoerente": (lambda m, w, k: setattr(usage(w), "OffsetFromReferenceLine", 0.0), "*", "eixo", False),
    "sem_tipo": (lambda m, w, k: tira(m.f, w, *CT[1]), None, "eixo", False),
    "standardcase_sem_tipo": (lambda m, w, k: clone(m.f, w, "IfcWallStandardCase", com_tipo=False), None, "eixo", False),
    "base_0,5_acima_do_nivel": (c(_outros, "base"), None, "direita", False),
}
TODOS = {**CASOS, **CASOS_B}
# caso: (início no x local, linha no y local, linha esperada, tem tipo, base)
ESPERA = {
    **{f"R1_{ln}": (0, 0, ln, True, 0) for ln in LN},
    "R2_standardcase_sem_eixo": (0.3, 0, "eixo", True, 0),
    "R2_sem_eixo_sem_material_fora_da_origem": (0.3, 0.1 + T / 2, "eixo", True, 0),
    **{f"R5_{q}": (0, 0, "eixo", True, 0) for q in ("retangulo_posicao", "retangulo_girado_90", "polycurve_indexada_reta")},
    "R5_retangulo_sem_posicao": (-L / 2, 0, "eixo", True, 0),
    "R12_0,4mm_passa": (0, 0, "esquerda", True, 0),
    **{q: (0, 0, "eixo", True, 0) for q in ("R15_junta_declarada", "R16_sem_material", "R16_material_simples")},
    **{f"R17_negativa_{ln}": (0, 0, ln, True, 0) for ln in LN},
    "sem_tipo": (0, 0, "eixo", False, 0),
    "standardcase_sem_tipo": (0, 0, "eixo", False, 0),
    "base_0,5_acima_do_nivel": (0, 0, "direita", True, 0.5),
}


@pytest.mark.parametrize("caso,esquema,unidade", params(CASOS_B))
def test_regra(novo, caso, esquema, unidade):
    confere(novo, caso, esquema, unidade, CASOS_B)


@pytest.mark.parametrize("caso,esquema,unidade", params({q: TODOS[q] for q in ESPERA}))
def test_ler_importada(novo, caso, esquema, unidade):
    P = _pa()
    m, alvo, _ = montar(novo, caso, esquema, unidade, TODOS)
    sx, sy, linha, com_tipo, base = ESPERA[caso]
    assert P.reconhecer_editavel(m.f, alvo.GlobalId) == ("editavel", None)
    g = P.ler(m.f, alvo.GlobalId)
    p1 = O + sx * X + sy * Y
    cob = next(s for s in m.f.by_type("IfcBuildingStorey") if s.Name == "Cobertura")
    assert (g.nivel, g.linha) == (cob.GlobalId, linha), g
    assert g.tipo == (tipo_de(m.f, alvo).GlobalId if com_tipo else None), g
    assert numpy.allclose([*g.p1, *g.p2], [*p1, *(p1 + L * X)], atol=1e-6), g
    assert numpy.allclose([g.base, g.altura, g.espessura], [base, 2.8, T], atol=1e-6), g
