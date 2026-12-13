# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C3c (Opus; só o Opus edita): 5 defeitos médios da revisão Opus do C3 (spec F2-S04 §2.2, §3.1, §3.2).
(1) perfil sem espessura ou abaixo de 0,01 m = travada "perfil" (0,01 e 2,00 m: controles editáveis); (2) Depth <= 0 =
"corpo"; (3) IfcMaterialLayerSet sem camadas (usage, tipo ou os dois) = "material", nunca IndexError; (4) eixo reto gravado
como IfcIndexedPolyCurve de 2 pontos = editável, com os valores da parede boa; (5) nível sem posição, singular ou inclinado
(a mesma checagem do `criar`), parede absoluta = "sem_nivel"; (6) `ler` devolve float do Python (não numpy.float64).
Montagem, API e `confere`: test_f2_s04_c3a_oraculo."""
import ifcopenshell.util.placement as U
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, rep, usage
from test_f2_s04_c1d_oraculo import NIVEIS
from test_f2_s04_c3a_oraculo import CT, L, S4, T, confere, corpo, montar, params, perfil, ret, sem_material, tipo_de, tira, tira_eixo


def _fina(y0, y1):  # sem eixo e sem material: só o perfil decide
    def fn(m, w, k):
        tira_eixo(w), sem_material(m.f, w)
        perfil(ret(0, L, y0, y1) if y0 is not None else [(0, 0), (L, 0), (L, 0), (0, 0), (0, 0)])(m, w, k)
    return fn


def _vazio(onde):  # usage e tipo dividem o mesmo layer set (criar); "usage"/"tipo": só um fica vazio
    def fn(m, w, k):
        ls = usage(w).ForLayerSet
        if onde != "os_dois":
            tira(m.f, *((tipo_de(m.f, w),) if onde == "usage" else (w,)), *CT[2])
        ls.MaterialLayers = []
    return fn


def _eixo_idx(xy):
    return lambda m, w, k: setattr(rep(w, "Axis"), "Items", [m.f.createIfcIndexedPolyCurve(
        m.f.createIfcCartesianPointList2D([[x * k, y * k] for x, y in xy]), None, False)])


def _nivel(q):
    def fn(m, w, k):
        M = U.get_local_placement(w.ObjectPlacement)
        w.ObjectPlacement.PlacementRelTo = None  # parede absoluta, no mesmo lugar do mundo
        w.ObjectPlacement.RelativePlacement.Location.Coordinates = tuple(float(v) for v in M[:3, 3])
        NIVEIS[q](m.f, nivel(m.f, "Cobertura"))
    return fn


CASOS = {
    "perfil_sem_espessura": (_fina(None, None), "perfil", "eixo", False),
    "perfil_3mm": (_fina(-0.0015, 0.0015), "perfil", "eixo", False),
    "perfil_0,01m_passa": (_fina(0, 0.01), None, "eixo", False),
    "perfil_2m_passa": (_fina(0, 2.0), None, "eixo", False),
    "depth_negativo": (lambda m, w, k: setattr(corpo(w), "Depth", -2.8 * k), "corpo", "eixo", False),
    "depth_0": (lambda m, w, k: setattr(corpo(w), "Depth", 0.0), "corpo", "eixo", False),
    **{f"layerset_vazio_{q}": (_vazio(q), "material", "eixo", False) for q in ("os_dois", "usage", "tipo")},
    "eixo_indexado_reto": (_eixo_idx([(0, 0), (L, 0)]), None, "eixo", S4),
    "eixo_indexado_fora_do_x": (_eixo_idx([(0, 0), (L, 0.05)]), "eixo", "eixo", S4),
    "eixo_indexado_3_pontos": (_eixo_idx([(0, 0), (L / 2, 0), (L, 0)]), "eixo", "eixo", S4),
    **{f"nivel_{q}": (_nivel(q), "sem_nivel", "eixo", False) for q in NIVEIS},
}
LER = {**{f"R1_{ln}": (lambda m, w, k: None, None, ln, False) for ln in ("eixo", "direita", "esquerda")},
       "eixo_indexado_reto": CASOS["eixo_indexado_reto"]}


@pytest.mark.parametrize("caso,esquema,unidade", params(CASOS))
def test_regra(novo, caso, esquema, unidade):
    confere(novo, caso, esquema, unidade, CASOS)


@pytest.mark.parametrize("caso,esquema,unidade", params(LER))
def test_ler_valores_e_float(novo, caso, esquema, unidade):
    P = _pa()
    m, w, _ = montar(novo, caso, esquema, unidade, LER)
    g = P.ler(m.f, w.GlobalId)
    v = (*g.p1, *g.p2, g.base, g.altura, g.espessura)
    assert all(type(x) is float for x in v), [type(x).__name__ for x in v]
    assert numpy.allclose(v, (1, 2, 4, 6, 0, 2.8, T), atol=1e-6), g
    cob = nivel(m.f, "Cobertura")
    assert (g.nivel, g.linha, g.tipo) == (cob.GlobalId, LER[caso][2], tipo_de(m.f, w).GlobalId), g
