# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C1b (Opus; só o Opus edita): achados da revisão Opus do C1. Mesma API e mesmo modelo `montar` do
test_f2_s03_c1_oraculo (docstring de lá vale aqui). Casos: 1 peça aninhada (IfcRelNests) é dependente; 2 IfcLocalPlacement
compartilhado por quem move e quem fica; 3 posição em grade recusada; 4 empate vindo do arquivo, modo "só este", nos dois
níveis empatados; 5 plano que vai e volta não gera passo."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c1_oraculo import DEP_N1, _nv, aplicar, confere, igual_sem_passo, m, mc, montar, mover, mundo, novo  # noqa: F401


def _api(f):
    import ifcopenshell.api
    return lambda uso, **kw: ifcopenshell.api.run(uso, f, **kw)


def _peca(f, classe, nome, nivel, z=None, rel=None):  # peça contida no nível; z em unidade do arquivo, rel = posição mãe
    run = _api(f)
    p = run("root.create_entity", ifc_class=classe, name=nome)
    run("spatial.assign_container", products=[p], relating_structure=next(s for s in f.by_type("IfcSpatialElement") if s.Name == nivel))
    if z is not None:
        p.ObjectPlacement = f.createIfcLocalPlacement(rel, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((5000.0, 0.0, z))))
    return p


def test_peca_aninhada_absoluta_acompanha(novo):  # 1: IsNestedBy (IFC4) entra em dependentes e sobe dz (§2.3)
    f = montar(1000)
    w, run = next(p for p in f.by_type("IfcWall") if p.Name == "W"), _api(f)
    porta = run("root.create_entity", ifc_class="IfcDistributionPort", name="Port")
    run("nest.assign_object", related_objects=[porta], relating_object=w)
    porta.ObjectPlacement = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 3500.0))))
    m = novo(f)
    assert _nv().dependentes(f, m.g["N1"]) == {m.g[n] for n in (*DEP_N1, "Port")}
    antes = mundo(f)
    aplicar(m, mc(m, "N1", 4.5))
    confere(m, antes, {"N1", *DEP_N1, "Port"}, 1.5)


def test_local_placement_compartilhado_por_quem_move_e_quem_fica(novo):  # 2
    f = montar(1000)
    a, b = _peca(f, "IfcWall", "A1", "N1"), _peca(f, "IfcWall", "B0", "N0")
    a.ObjectPlacement = b.ObjectPlacement = f.createIfcLocalPlacement(None, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 3500.0))))
    pl_b, rel_b, coord_b = b.ObjectPlacement.id(), b.ObjectPlacement.RelativePlacement.id(), b.ObjectPlacement.RelativePlacement.Location.Coordinates
    m = novo(f)
    antes, foto = mundo(f), m.foto()
    aplicar(m, mc(m, "N1", 4.5))
    confere(m, antes, {"N1", *DEP_N1, "A1"}, 1.5)
    assert b.ObjectPlacement.id() == pl_b and b.ObjectPlacement.RelativePlacement.id() == rel_b, "B0 (fica) trocou de posição"
    assert b.ObjectPlacement.RelativePlacement.Location.Coordinates == coord_b, "ponto do B0 (fica) editado"
    assert mover(m, True) is not None and not m.h.pode_desfazer
    igual_sem_passo(m, foto)


@pytest.mark.parametrize("onde", ["dependente", "pai"])
def test_posicao_em_grade_recusada(novo, onde):  # 3: decisão do líder, recusar (NivelInvalido com "grade")
    f = montar(1000)
    g =_peca(f, "IfcGrid", "G", "Ed", z=0.0)
    eixo = lambda n, p: f.createIfcGridAxis(n, f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint(p)]), True)  # noqa: E731
    g.UAxes, g.VAxes = [eixo("A", (10000.0, 0.0))], [eixo("1", (0.0, 10000.0))]
    col = _peca(f, "IfcColumn", "Cg", "N1" if onde == "dependente" else "N0")
    col.ObjectPlacement = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection([g.UAxes[0], g.VAxes[0]], (0.0, 0.0, 3000.0)), None)
    if onde == "pai":  # peça de N1 (move) pendurada na posição em grade de uma peça de N0
        _peca(f, "IfcWall", "Wg", "N1", z=0.0, rel=col.ObjectPlacement)
    m = novo(f)
    antes = m.foto()
    with pytest.raises(_nv().NivelInvalido, match="grade"):
        aplicar(m, mc(m, "N1", 4.0))
    igual_sem_passo(m, antes)


@pytest.mark.parametrize("cota", [7.0, 5.0])
@pytest.mark.parametrize("qual", ["N2", "N2b"])
def test_empate_do_arquivo_so_este_nos_dois(novo, qual, cota):  # 4: empate antigo não trava nenhum dos dois
    f = montar(1000)
    n2, run = f.by_type("IfcBuildingStorey")[2], _api(f)
    n2b = run("root.create_entity", ifc_class="IfcBuildingStorey", name="N2b")
    run("aggregate.assign_object", products=[n2b], relating_object=f.by_type("IfcBuilding")[0])
    n2b.ObjectPlacement, n2b.Elevation = f.createIfcLocalPlacement(n2.ObjectPlacement.PlacementRelTo, n2.ObjectPlacement.RelativePlacement), 6000.0
    m = novo(f)
    assert aplicar(m, mc(m, qual, cota)) is not None
    cotas = {n.nome: n.cota for n in _nv().ler_niveis(f)}
    assert cotas == pytest.approx({"N0": 0.0, "N1": 3000.0, "N2": 6000.0, "N2b": 6000.0, qual: cota * 1000})
    for ruim in (3.0, 2.0):  # empate novo com N1; cruza N1
        with pytest.raises(_nv().NivelInvalido):
            aplicar(m, mc(m, qual, ruim))


def test_plano_que_vai_e_volta_sem_passo(m):  # 5
    antes = m.foto()
    assert aplicar(m, mc(m, "N1", 4.0), mc(m, "N1", 3.0)) is None
    assert aplicar(m, mc(m, "N1", 4.0, acima=True), mc(m, "N1", 3.0, acima=True)) is None
    igual_sem_passo(m, antes)


@pytest.mark.parametrize("dono", ["N1", "N0", "Ed"])
def test_grade_de_peca_parada_segue_o_nivel_da_grade(novo, dono):  # 6: §2.2 grade contida no nível é dependente
    """Coluna de N0 com IfcGridPlacement nos eixos de G. G em N1 (move): a coluna subiria junto sem ser dependente,
    então recusa com "grade" e arquivo igual. G em N0 ou no Ed (parada): aplica, G e coluna paradas.
    Guia: em niveis._mover, antes do `continue` da peça parada fora de IfcLocalPlacement, pegar as grades dos eixos
    (PartOfU/V/W) de PlacementLocation.IntersectingAxes e de PlacementRefDirection, se houver, e `raise grade` se
    alguma grade está em `mexe` ou se `real(grade.ObjectPlacement)` não é 0."""
    import ifcopenshell.util.placement as U
    f = montar(1000)
    g = _peca(f, "IfcGrid", "G", dono, z=0.0, rel=next(s for s in f.by_type("IfcSpatialElement") if s.Name == dono).ObjectPlacement)
    eixo = lambda n, p: f.createIfcGridAxis(n, f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint(p)]), True)  # noqa: E731
    g.UAxes, g.VAxes = [eixo("A", (10000.0, 0.0))], [eixo("1", (0.0, 10000.0))]
    col = _peca(f, "IfcColumn", "Cg", "N0")
    col.ObjectPlacement = gp = f.createIfcGridPlacement(f.createIfcVirtualGridIntersection([g.UAxes[0], g.VAxes[0]], (0.0, 0.0, 0.0)), None)
    m = novo(f)
    antes, zg = m.foto(), U.get_local_placement(g.ObjectPlacement)[2, 3]
    if dono == "N1":
        with pytest.raises(_nv().NivelInvalido, match="grade"):
            aplicar(m, mc(m, "N1", 4.0))
        return igual_sem_passo(m, antes)
    assert aplicar(m, mc(m, "N1", 4.0)) is not None
    assert {n.nome: n.cota for n in _nv().ler_niveis(f)} == pytest.approx({"N0": 0.0, "N1": 4000.0, "N2": 6000.0})
    assert U.get_local_placement(g.ObjectPlacement)[2, 3] == pytest.approx(zg, abs=1e-6), "grade parada andou"
    assert col.ObjectPlacement == gp and gp.PlacementLocation.OffsetDistances == (0.0, 0.0, 0.0), "coluna parada mexida"
