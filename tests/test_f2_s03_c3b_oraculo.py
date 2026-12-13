# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C3b (Opus; só o Opus edita): bordas do Apagar achadas na revisão do C3. Hoje: RecursionError e passo criado.
  1. Destino cuja posição é relativa (direta ou por cadeia de IfcLocalPlacement) à posição do nível apagado: NivelInvalido em
     previa e aplicar, nada muda, sem passo (decisão do líder: recusar, não preservar o mundo). Base que não passa pelo nível: ok.
  2. Nível inserido e apagado no mesmo plano (junto ou com destino): sem mudança; previa vazia, aplicar None, sem passo."""
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import aplicar, casa, nivel, novo  # noqa: F401  (novo: fixture)
from test_f2_s03_c2b_oraculo import _recusa
from test_f2_s03_c3_oraculo import _nv, guids, limpo, montar3, mundo, no_lugar, obj


def _sob(f, filho, pai):  # posição de `filho` passa a ser relativa à de `pai`, mesmo lugar no mundo
    import ifcopenshell.util.placement as U
    pl, base = obj(f, filho).ObjectPlacement, obj(f, pai).ObjectPlacement
    r = numpy.linalg.inv(U.get_local_placement(base)) @ U.get_local_placement(pl)
    v = lambda x: tuple(float(c) for c in x)  # noqa: E731
    pl.PlacementRelTo, pl.RelativePlacement = base, f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint(v(r[:3, 3])), f.createIfcDirection(v(r[:3, 2])), f.createIfcDirection(v(r[:3, 0])))


@pytest.mark.parametrize("base,dest,recusa", [("N1", "N2", True), ("W", "N2", True), ("N1", "N0", False), ("N0", "N2", False)])
def test_destino_relativo_ao_apagado(novo, base, dest, recusa):  # N2 relativo a `base`; W é relativa ao N1 (cadeia)
    N, f = _nv(), montar3(1000)
    _sob(f, "N2", base)
    m, g = novo(f), guids(f)
    op = N.Apagar(g["N1"], g[dest])
    if recusa:
        return _recusa(m, [op])
    antes = mundo(f)
    assert aplicar(m, op) is not None
    no_lugar(f, antes, {g["N1"]}, 1000)
    limpo(f)


@pytest.mark.parametrize("dest", [None, "Térreo"])
def test_inserir_e_apagar_o_inserido_sem_mudanca(novo, dest):
    N, m = _nv(), novo(casa())
    t = nivel(m.f, "Térreo").GlobalId
    plano, antes = [N.Inserir(t, True, "X", 1500.0), N.Apagar(("novo", 0), dest and t)], m.foto()
    assert N.previa(m.f, plano) == N.Previa({}, {}, {})
    assert aplicar(m, *plano) is None
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer


@pytest.mark.parametrize("viz,recusa", [("N2", True), ("N1", False)])  # o inserido herda o PlacementRelTo do vizinho
def test_destino_inserido_herda_a_base(novo, viz, recusa):  # N2 sob o N1: inserido acima do N2 fica sob o N1; irmão do N1, não
    N, f = _nv(), montar3(1000)
    _sob(f, "N2", "N1")
    m, g = novo(f), guids(f)
    plano = [N.Inserir(g[viz], True, "X", {"N2": 7000.0, "N1": 4500.0}[viz]), N.Apagar(g["N1"], ("novo", 0))]
    if recusa:
        return _recusa(m, plano)
    antes = mundo(f)
    assert aplicar(m, *plano) is not None
    no_lugar(f, antes, {g["N1"]}, 1000)
    limpo(f)
