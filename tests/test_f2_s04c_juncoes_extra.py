# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04c-A: casos fora do oráculo (par antigo, ângulo fechado, parede curta, perfil retangular de fora)."""
import math

import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s04c_oraculo import A, B, H, _abrir, _corpo, _igual, _rels, _ret, _sao, _w

from openbim_app import edicao as ED
from openbim_app import juncoes as J
from openbim_app import paredes as PA


def test_par_antigo_sem_relacao_nao_junta_pela_metade(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A, juntar=None), _w(x, B, juntar=None)
    c = _w(x, ((0.0, 0.0), (0.0, -3.0)))
    assert {frozenset((r[0], r[2])) for r in _rels(x)} == {frozenset((a, c))}
    _igual(_corpo(x, b), _ret(*B))
    assert _corpo(x, a).bounds[2] == pytest.approx(4.0)


@pytest.mark.parametrize("ang,e2", [(3, 0.15), (4, 0.25)])
def test_angulo_fechado_junta(novo, ang, e2):  # noqa: F811
    x = _abrir(novo)
    t = math.radians(ang)
    a = _w(x, ((0.0, 0.0), (4.0, 0.0)))
    b = _w(x, ((4.0, 0.0), (4 - 4 * math.cos(t), -4 * math.sin(t))), e2)
    assert len(_rels(x)) == 1
    assert _corpo(x, a).intersection(_corpo(x, b)).area < 2e-6
    _sao(x)


def test_parede_curta_cede_a_grossa(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, ((0.0, 0.0), (4.0, 0.0)), 0.25)
    b = _w(x, ((4.0, 0.0), (4.0, -0.2)))
    assert len(_rels(x)) == 1
    _igual(_corpo(x, b), [(4 - H, -0.125), (4 + H, -0.125), (4 + H, -0.2), (4 - H, -0.2)])


def test_perfil_retangular_de_fora_nao_e_trocado(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, ((0.0, 0.0), (6.0, 0.0)), juntar=None)
    with x.s.escrever() as esc:
        with x.h.transacao(esc, rotulo="t") as t:
            f = esc.arquivo
            pos = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((3000.0, 0.0)), None)
            PA._corpo(f, a).SweptArea = f.createIfcRectangleProfileDef("AREA", None, pos, 6000.0, 150.0)
            assert J.resolver(f, t.lado, [a]) == set()
    assert PA._corpo(x.f, a).SweptArea.is_a("IfcRectangleProfileDef")


@pytest.mark.parametrize("modulo", [ED, PA], ids=["edicao", "paredes"])
def test_mover_parede_de_fora_em_meia_esquadria_nao_perde_o_corte(novo, modulo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A, juntar=None)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        pts = PA._corpo(x.f, a).SweptArea.OuterCurve.Points
        for p in (pts[2],):  # canto recuado 75 mm
            p.Coordinates = (p.Coordinates[0] - 75.0, p.Coordinates[1])
    antes = _corpo(x, a)
    modulo.mover(x.s, x.h, [a], (0.0, 1.0, 0.0))
    assert _corpo(x, a).area == pytest.approx(antes.area, abs=1e-9)


def test_prender_o_topo_refaz_quem_passa(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A, 0.25, 1.0), _w(x, B, 0.15, 1.0)
    assert {r[0] for r in _rels(x)} == {a}
    PA.mudar(x.s, x.h, b, topo_preso=True)
    assert {r[0] for r in _rels(x)} == {b}
