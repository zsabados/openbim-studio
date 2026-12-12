# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C4b (Opus; só o Opus edita): bordas de `eixos.py` que a revisão Opus do C4 achou sem cobertura.
Mesmo contrato do docstring de test_f2_s03_c4_oraculo.py, mais:
  aplicar_grade recusa com GradeInvalida, ANTES de abrir passo (nada muda, histórico segue usável): posição NaN ou
      infinita; arquivo sem IfcBuilding. IFC2X3 sem IfcOwnerHistory: ValueError (GradeInvalida serve) antes do passo,
      com mensagem própria de grade (não a de "vista ou prancha").
  ler_grade: eixo com HasIntersections (IfcVirtualGridIntersection usada, ex. IfcGridPlacement) torna editavel falso.
  segmentos: grade no IfcBuilding sem IfcBuildingStorey sai uma vez, na z no mundo da própria grade."""
import math

import pytest
import s05_conteudo_aux as R
import test_f2_s03_c4_oraculo as O
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)


@pytest.fixture(params=O.ESQUEMAS)
def criada(request):
    x = O.sessao(O.montar(request.param))
    O._ex().aplicar_grade(x.s, x.h, O.U, O.V)
    return x


def _recusa(x, u, v, tipo=None):  # recusa sem mudar arquivo nem histórico; devolve a exceção
    E, antes, pode = O._ex(), R.foto(x.f, x.lat), x.h.pode_desfazer
    with pytest.raises(tipo or E.GradeInvalida) as e:
        E.aplicar_grade(x.s, x.h, u, v)
    assert R.diferencas(antes, R.foto(x.f, x.lat)) == [] and x.h.pode_desfazer == pode
    return e.value


@pytest.mark.parametrize("valor", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("lado", ["u", "v"])
def test_posicao_nao_finita(criada, lado, valor):  # hoje: HistoricoQuebrado e arquivo sujo
    u = [("A", 0.0), ("B", valor)] if lado == "u" else O.U
    v = [("1", 0.0), ("2", valor)] if lado == "v" else O.V
    _recusa(criada, u, v)
    assert criada.h.rotulo_desfazer == "Criar grade"
    O._ex().aplicar_grade(criada.s, criada.h, [("A", 0.0), ("B", 5.0)], [("1", 0.0), ("2", 3.0)])
    assert criada.h.rotulo_desfazer == "Editar grade" and len(O.grade(criada.f).UAxes) == 2


@pytest.mark.parametrize("esquema", O.ESQUEMAS)
def test_grade_de_fora_com_intersecao(esquema):  # 2 pontos e retangular, mas um pilar usa o cruzamento A x 1
    import ifcopenshell.guid
    E, f = O._ex(), O.de_fora(esquema)
    g = O.grade(f)
    g.UAxes[0].AxisCurve = f.createIfcPolyline([f.createIfcCartesianPoint(p) for p in ((0.0, 0.0), (10000.0, 0.0))])
    vi = f.createIfcVirtualGridIntersection([g.UAxes[0], g.VAxes[0]], (0.0, 0.0, 0.0))
    oh = {"OwnerHistory": f.by_type("IfcOwnerHistory")[0]} if esquema == "IFC2X3" else {}
    f.create_entity("IfcColumn", GlobalId=ifcopenshell.guid.new(), Name="P",
                    ObjectPlacement=f.createIfcGridPlacement(vi, None), **oh)
    x = O.sessao(f)
    assert E.ler_grade(f).editavel is False
    _recusa(x, O.U, O.V)
    assert [a.AxisTag for a in vi.IntersectingAxes] == ["A", "1"] and not x.h.pode_desfazer


def test_edificio_sem_niveis():  # hoje: 0 segmentos (a grade some da vista)
    E, f = O._ex(), O.montar("IFC4")
    for s in f.by_type("IfcBuildingStorey"):
        for r in s.Decomposes:
            f.remove(r)
    x = O.sessao(f)
    E.aplicar_grade(x.s, x.h, O.U, O.V)
    s = O.segs(f)  # uma vez, na z do edifício no mundo (10 m)
    assert len(s) == 7 and {a[2] for _, a, _ in s} == {b[2] for _, _, b in s} == {10.0}
    assert ("A", (4.0, 2.0, 10.0), (16.5, 2.0, 10.0)) in s


def test_sem_edificio():  # hoje: IndexError
    import ifcopenshell
    import ifcopenshell.api as A
    R.exigir()
    f = ifcopenshell.file(schema="IFC4")
    A.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    x = O.sessao(f)
    _recusa(x, O.U, O.V)
    assert not f.by_type("IfcGrid") and not x.h.pode_desfazer


def test_ifc2x3_sem_owner_history():  # hoje: mensagem de vista ou prancha
    f = O.montar("IFC2X3")
    for oh in f.by_type("IfcOwnerHistory"):
        for i in f.get_inverse(oh):
            i.OwnerHistory = None
        f.remove(oh)
    x = O.sessao(f)
    erro = _recusa(x, O.U, O.V, ValueError)
    assert "vista" not in str(erro) and "prancha" not in str(erro) and not x.h.pode_desfazer
