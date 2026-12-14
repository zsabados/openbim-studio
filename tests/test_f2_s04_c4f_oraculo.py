# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C4f (Opus): teste geral por mutação da parede presa (respec C4; regras no docstring do c4e).
Cada mutação põe "$" (None) ou um valor singular num atributo da parede presa g (posição, extrusão, corpo), como um
programa de fora faria, e aplica um plano que sobe a Cobertura. Invariantes (não o resultado de cada caso):
  - previa e aplicar não levantam exceção; aplicar é 1 passo "Editar níveis"; o histórico não quebra;
  - g está em `soltas` da prévia  <=>  o registro de g sumiu depois do aplicar (previa == aplicar);
  - g é solta  <=>  g não passa no portão do C3 antes do plano (reconhecer_editavel travada ou recusa);
  - solta: Depth de g igual ao de antes; presa: ler(g).base + ler(g).altura = cota nova da Cobertura (base de `ler`);
  - a parede de controle h, intacta, recalcula normal.
Sem `valido` depois da mutação ("$" em atributo obrigatório é arquivo inválido de propósito)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c1_oraculo import _pa
from test_f2_s04_c3a_oraculo import corpo, pt
from test_f2_s04_c4a_oraculo import ESQ, NOME, REG, _nv, alt, aplicar, novo, parede, reg, um_passo  # noqa: F401


def _rp(w):
    return w.ObjectPlacement.RelativePlacement


def _d(w, *v):
    return w.file.createIfcDirection(v)


MUTA = {
    "axis_$": lambda w: setattr(_rp(w), "Axis", None),
    "refdir_$": lambda w: setattr(_rp(w), "RefDirection", None),
    "location_$": lambda w: setattr(_rp(w), "Location", None),
    "relplacement_$": lambda w: setattr(w.ObjectPlacement, "RelativePlacement", None),
    "objectplacement_$": lambda w: setattr(w, "ObjectPlacement", None),
    "representation_$": lambda w: setattr(w, "Representation", None),
    "position_$": lambda w: setattr(corpo(w), "Position", None),
    "position_location_$": lambda w: setattr(corpo(w).Position, "Location", None),
    "extdir_$": lambda w: setattr(corpo(w), "ExtrudedDirection", None),
    "depth_$": lambda w: setattr(corpo(w), "Depth", None),
    "sweptarea_$": lambda w: setattr(corpo(w), "SweptArea", None),
    "axis_zero": lambda w: setattr(_rp(w), "Axis", _d(w, 0.0, 0.0, 0.0)),
    "axis_igual_refdir": lambda w: setattr(_rp(w), "Axis", _d(w, *_rp(w).RefDirection.DirectionRatios)),
    "extdir_zero": lambda w: setattr(corpo(w), "ExtrudedDirection", _d(w, 0.0, 0.0, 0.0)),
    "position_singular": lambda w: setattr(corpo(w), "Position", w.file.createIfcAxis2Placement3D(
        pt(w.file, 0.0, 0.0, 0.0), _d(w, 1.0, 0.0, 0.0), _d(w, 1.0, 0.0, 0.0))),
    "location_2d": lambda w: setattr(_rp(w), "Location", pt(w.file, *_rp(w).Location.Coordinates[:2])),
    "position_2d": lambda w: setattr(corpo(w), "Position", w.file.createIfcAxis2Placement3D(pt(w.file, 0.0, 0.0))),
}


def _trava(f, g):  # não passa no portão do C3 (travada ou recusa até no reconhecer)
    try:
        return _pa().reconhecer_editavel(f, g).estado != "editavel"
    except Exception:  # noqa: BLE001  (forma que nem o reconhecer lê conta como travada)
        return True


@pytest.mark.parametrize("muta", list(MUTA))
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_mutacao_parede_presa(novo, esquema, unidade, muta):
    N, P, m = _nv(), _pa(), novo(esquema, unidade)
    k, c = m.k, nivel(m.f, "Cobertura").GlobalId
    g, h = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0))
    ex = P.ler(m.f, g) and next(r for r in m.f.by_guid(g).Representation.Representations if r.RepresentationIdentifier == "Body").Items[0]
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        MUTA[muta](m.f.by_guid(g))
    d0, solta = ex.Depth, _trava(m.f, g)
    plano = [N.MudarCota(c, 4.0 * k, False)]
    pv = N.previa(m.f, plano, lateral=m.lat)
    antes = m.foto()
    aplicar(m, *plano)
    um_passo(m, antes, "Editar níveis")
    assert pv.soltas == (((g, NOME),) if solta else ()) and pv.invertidas == (), f"{muta}: prévia {pv}, travada={solta}"
    if solta:
        assert reg(m, g) is None and ex.Depth == d0, f"{muta}: solta perde o registro e mantém o Depth"
    else:
        lr = P.ler(m.f, g)
        assert reg(m, g) == REG(m, "Cobertura") and lr.base + lr.altura == pytest.approx(4.0, abs=1e-6), f"{muta}: topo"
    assert reg(m, h) == REG(m, "Cobertura") and alt(m, h) == pytest.approx(4.0 * k) and not m.h.quebrado
