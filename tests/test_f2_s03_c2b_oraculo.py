# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S03-C2b (Opus; só o Opus edita): correções da revisão Opus do C2. Fixtures e ajudantes do oráculo C2.
API fixada (além da do C2):
  Inserir.vizinho aceita também a chave ("novo", i) (tupla de 2: "novo" e int), i = índice no plano de um Inserir ANTERIOR:
      o nível que ele cria. Outra chave (fora de alcance, de outra operação, lista, int...): NivelInvalido em previa e aplicar.
  Vizinho sem agregação (Decomposes vazio): NivelInvalido.
  Planta sem IfcDocumentInformation (IFC4 ReferencedDocument None; IFC2X3 sem DocumentReferences): renomear_vista e
      edicao.renomear renomeiam anotação e grupo, sem erro, num passo só.
  Seguir o nome (renomear nível e planta do nível inserido): só se o nome da planta é IGUAL ao do nível ou termina com
      " " + nome do nível; senão o renomear não mexe e o inserir usa o nome do nível.
  edicao.renomear de IfcBuildingStorey para nome de outro nível do edifício: edicao.NomeInvalido, nada muda, sem passo."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import aplicar, casa, mover, nivel, novo, plantas  # noqa: F401  (novo: fixture)


def _recusa(m, ops):
    from openbim_app import niveis as N
    antes = m.foto()
    for f in (lambda: N.previa(m.f, ops), lambda: aplicar(m, *ops)):
        with pytest.raises(N.NivelInvalido):
            f()
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer


def test_inserir_acima_do_inserido(novo):
    from openbim_app import niveis as N
    m = novo(casa()); c = nivel(m.f, "Cobertura").GlobalId
    ops = [N.Inserir(c, True, "A", 6000.0), N.Inserir(("novo", 0), True, "B", 9000.0)]
    assert N.previa(m.f, ops).movidos == {}
    aplicar(m, *ops)
    assert [(n.nome, n.cota) for n in N.ler_niveis(m.f)][-2:] == [("A", pytest.approx(6000.0)), ("B", pytest.approx(9000.0))]
    valido(m.f)


@pytest.mark.parametrize("chave", [("novo", 1), ("novo", 5), ("novo", "0"), ("x", 0), ["novo", 0], 0, None])
def test_chave_invalida(novo, chave):
    from openbim_app import niveis as N
    m = novo(casa()); c = nivel(m.f, "Cobertura").GlobalId
    _recusa(m, [N.Inserir(c, True, "A", 6000.0), N.Inserir(chave, True, "B", 9000.0), N.Renomear(c, "C")])


def test_vizinho_sem_agregacao(novo):
    from openbim_app import niveis as N
    f = casa(); c = nivel(f, "Cobertura"); rel = c.Decomposes[0]
    rel.RelatedObjects = tuple(o for o in rel.RelatedObjects if o != c)
    _recusa(novo(f), [N.Inserir(c.GlobalId, True, "Topo", 6000.0)])


@pytest.mark.parametrize("esquema", ["IFC4", "IFC2X3"])
def test_planta_sem_documento(novo, esquema):
    from openbim_app import edicao as E, vistas_ifc as V
    f = casa(esquema); t = nivel(f, "Térreo"); [a] = plantas(f, t)
    ref = next(r.RelatingDocument for r in a.HasAssociations if r.is_a("IfcRelAssociatesDocument"))
    if esquema == "IFC2X3":
        ref.ReferenceToDocument[0].DocumentReferences = None
    else:
        ref.ReferencedDocument = None
    grupo = lambda: next(r.RelatingGroup.Name for r in a.HasAssignments if r.is_a("IfcRelAssignsToGroup"))  # noqa: E731
    V.renomear_vista(f, a.GlobalId, "Planta Térreo")  # o mesmo nome: anotação e grupo sem erro
    m = novo(f); antes = m.foto()
    E.renomear(m.s, m.h, t.GlobalId, "Piso")
    assert (t.Name, a.Name, grupo()) == ("Piso", "Planta Piso", "Planta Piso")
    assert mover(m, True) is not None and not m.h.pode_desfazer and R.diferencas(antes, m.foto()) == []


@pytest.mark.parametrize("planta,renomeada,inserida", [("Planta 21", "Planta 21", "X"), ("Planta 1", "Planta 2", "Planta X"), ("1", "2", "X")])
@pytest.mark.parametrize("por", ["plano", "edicao", "inserir"])
def test_seguir_nome_palavra_inteira(novo, planta, renomeada, inserida, por):
    from openbim_app import edicao as E, niveis as N, vistas_ifc as V
    f = casa(); t = nivel(f, "Térreo"); [a] = plantas(f, t)
    t.Name = "1"; V.renomear_vista(f, a.GlobalId, planta)
    m = novo(f)
    if por == "inserir":
        aplicar(m, N.Inserir(t.GlobalId, True, "X", 1500.0))
        assert [p.Name for p in plantas(f, nivel(f, "X"))] == [inserida]
    else:
        aplicar(m, N.Renomear(t.GlobalId, "2")) if por == "plano" else E.renomear(m.s, m.h, t.GlobalId, "2")
        assert (t.Name, a.Name) == ("2", renomeada)


def test_edicao_nome_repetido(novo):
    from openbim_app import edicao as E
    m = novo(casa()); t = nivel(m.f, "Térreo"); antes = m.foto()
    with pytest.raises(E.NomeInvalido):
        E.renomear(m.s, m.h, t.GlobalId, " Cobertura ")
    assert R.diferencas(antes, m.foto()) == [] and not m.h.pode_desfazer
    assert E.renomear(m.s, m.h, t.GlobalId, "Térreo") is None and not m.h.pode_desfazer
