# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-A-C10a parte a (Opus; só o Opus edita): mover misto num passo (spec F2-V2D §7.4; cartão F2-V2D-A-C10a).
Classes, grade (R14) e entradas: parte b (importa daqui).
Hoje falha: `edicao.mover` não existe (AttributeError).
API fixada (metros, mundo):
  edicao.mover(sessao, historico, guids, vetor) -> transacao.Resumo | None    rótulo do passo "Mover"
  guids: list ou tuple de GlobalId (str); repetido conta uma vez. Classes que movem: IfcWall (como paredes.mover), IfcColumn
      e IfcBeam (como estrutura.mover_pilar / mover_viga), misturadas em qualquer ordem. Editável ou travada move igual.
  vetor: (dx, dy, dz) em m no mundo, regras de paredes.mover / estrutura._mover_pecas (dz == 0; |c| <= 1e6; bool não).
  Um sessao.escrever e UMA transação "Mover" para o lote inteiro; Resumo.alterados contém cada peça pedida.
  Invariante (o de niveis._mover): cada peça pedida e seus dependentes (niveis.dependentes: vão, janela/porta, partes) andam
      `vetor` no mundo UMA vez, sem girar, mesmo se a peça é pedida e também dependente de outra pedida; toda outra peça fica
      igual no mundo. Só ObjectPlacement muda (corpo, tipo, material, Elevation, .obim iguais). Ler devolve o de antes + (dx, dy).
  Lista vazia ou vetor nulo: None, sem passo.
  Recusa: ValueError com motivo (str não vazia), nunca NivelInvalido, HistoricoQuebrado ou exceção crua; arquivo e .obim
      intactos, sem passo, histórico não quebrado. Lote com 1 item ruim: nada anda. Casos: parte b e test_vetor_com_z.
Escolhas deste oráculo (spec não fixa): a classe da exceção de recusa (só ValueError + motivo); janela pedida junto com a
  parede dela não é fixado (não entra aqui)."""
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover as _volta, nivel
from test_f2_s04_c1_oraculo import _pa
from test_f2_s04_c3a_oraculo import pt, raiz
from test_f2_s04_c4a_oraculo import ESQ, novo, parede, valido  # noqa: F401  (novo = fixture)
from test_f2_s06_c1a_oraculo import _es, geop, geov
from test_f2_s06_c5a_oraculo import invariante, mundo, sem_posicao, verts

V = (2.0, 0.0, 0.0)  # 2 m


def _ed():
    import openbim_app.edicao as ED
    return ED


def _resumo():
    from openbim_app.transacao import Resumo
    return Resumo


def lp(m, rel, *c):
    return m.f.createIfcLocalPlacement(rel, m.f.createIfcAxis2Placement3D(pt(m.f, *(x * m.k for x in c))))


def montar(novo, esquema="IFC4", unidade="MILLIMETRE"):
    """W1 (Térreo); W2 (topo preso) com Vao (relativo a W2) e Janela (absoluta) no Vao; P1, P2 (circular, topo preso) no Térreo;
    V1 na Cobertura; Wf, Pf e Vf que ficam paradas. m.g: nome -> GlobalId."""
    E, m = _es(), novo(esquema, unidade)
    g = m.g = {"W1": parede(m), "W2": parede(m, preso=True, p1=(0., 0.), p2=(5., 0.)), "Wf": parede(m, p1=(10., 10.), p2=(12., 10.))}
    g["P1"] = E.criar_pilar(m.s, m.h, geop(m, "Térreo", ponto=(6., 1.)), fabrica=("P", "Concreto"))
    g["P2"] = E.criar_pilar(m.s, m.h, geop(m, "Térreo", ponto=(8., 3.), forma="circular"), topo_preso=True, fabrica=("PC", "Concreto"))
    g["Pf"] = E.criar_pilar(m.s, m.h, geop(m, "Térreo", ponto=(-3., -3.)), fabrica=("P", "Concreto"))
    g["V1"] = E.criar_viga(m.s, m.h, geov(m, "Cobertura"), fabrica=("V", "Concreto"))
    g["Vf"] = E.criar_viga(m.s, m.h, geov(m, "Cobertura", p1=(-5., -5.), p2=(-5., 0.)), fabrica=("V", "Concreto"))
    f, nv = m.f, nivel(m.f, "Térreo")
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="janela"):
        w = f.by_guid(g["W2"])
        vao = raiz(f, "IfcOpeningElement", Name="Vao", ObjectPlacement=lp(m, w.ObjectPlacement, 1.0, 0.0, 0.9))
        jan = raiz(f, "IfcWindow", Name="Janela", ObjectPlacement=lp(m, None, 1.0, 0.0, 0.9))
        raiz(f, "IfcRelVoidsElement", RelatingBuildingElement=w, RelatedOpeningElement=vao)
        raiz(f, "IfcRelFillsElement", RelatingOpeningElement=vao, RelatedBuildingElement=jan)
        nv.ContainsElements[0].RelatedElements = (*nv.ContainsElements[0].RelatedElements, jan)
    g["Vao"], g["Janela"] = vao.GlobalId, jan.GlobalId
    return m


def _leitor(f, g):  # (reconhecer, ler) da classe da peça
    E, P, e = _es(), _pa(), f.by_guid(g)
    if e.is_a("IfcWall"):
        return P.reconhecer_editavel, P.ler
    return (E.reconhecer_editavel_viga, E.ler_viga) if e.is_a("IfcBeam") else (E.reconhecer_editavel_pilar, E.ler_pilar)


def _mais(geo, v):
    s = lambda p: (p[0] + v[0], p[1] + v[1])  # noqa: E731
    return geo._replace(p1=s(geo.p1), p2=s(geo.p2)) if hasattr(geo, "p1") else geo._replace(ponto=s(geo.ponto))


def passo(m, nomes, movem, v=V):
    """edicao.mover em 1 passo "Mover": invariante (cada um anda v uma vez), só posição muda, .obim igual, corpo anda v,
    reconhecer igual, ler = antes + v, Ctrl+Z e Ctrl+Y exatos."""
    f, guids, movem = m.f, [m.g[n] for n in nomes], {m.g[n] for n in movem}
    rec = {g: _leitor(f, g)[0](f, g) for g in set(guids)}
    geo = {g: _leitor(f, g)[1](f, g) for g, r in rec.items() if r.estado == "editavel"}
    vs = {g: verts(f.by_guid(g)) for g in movem if f.by_guid(g).Representation}
    antes, foto, n = mundo(f), m.foto(), len(m.h._lh)
    r = _ed().mover(m.s, m.h, guids, v)
    assert isinstance(r, _resumo()) and len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == "Mover" and not m.h.quebrado, "um passo só"
    assert set(guids) <= set(r.alterados), r
    invariante(m, antes, movem, v)
    depois = m.foto()
    assert sem_posicao(m, depois) == sem_posicao(m, foto), "mover mexeu em algo além do ObjectPlacement"
    assert depois["lado"] == foto["lado"], "mover mexeu no .obim"
    for g, x in vs.items():
        if x is not None:
            assert numpy.allclose(verts(f.by_guid(g)), x + numpy.array(v, float), rtol=0, atol=1e-6), f"{g}: corpo não andou v"
    for g, r0 in rec.items():
        assert _leitor(f, g)[0](f, g) == r0, g
    for g, g0 in geo.items():
        g1, esp = _leitor(f, g)[1](f, g), _mais(g0, v)
        for nm, x, y in zip(g0._fields, g1, esp):
            assert numpy.allclose(x, y, rtol=0, atol=1e-6) if isinstance(y, (float, tuple)) else x == y, (nm, g1, esp)
    assert _volta(m, True) is not None and R.diferencas(foto, m.foto()) == [], "Ctrl+Z não voltou tudo de uma vez"
    assert _volta(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"
    return r


def recusa(m, guids, v=V):
    from openbim_app.niveis import NivelInvalido
    foto, n = m.foto(), len(m.h._lh)
    with pytest.raises(ValueError) as ei:
        _ed().mover(m.s, m.h, guids, v)
    assert not isinstance(ei.value, NivelInvalido), ei.value
    assert str(ei.value).strip(), "recusa sem motivo"
    assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h.quebrado, "recusa mexeu"
    return ei.value


TODOS = {"W1", "W2", "Vao", "Janela", "P1", "P2", "V1"}


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_parede_pilar_viga_2m_um_passo(novo, esquema, unidade):
    m = montar(novo, esquema, unidade)
    valido(m.f)
    passo(m, ["W1", "P1", "V1", "W2", "P2"], TODOS)
    valido(m.f)  # depois do mover (o passo termina refeito)
    passo(m, ("V1", "W2", "P1"), {"V1", "W2", "Vao", "Janela", "P1"}, (-0.7, 1.3, 0))  # tuple, ordem livre, int vale
    passo(m, ["P2", "W1", "P2", "W1", "V1"], {"P2", "W1", "V1"})  # repetido anda uma vez
    valido(m.f)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_desfazer_volta_tudo_de_uma_vez(novo, esquema, unidade):
    m = montar(novo, esquema, unidade)
    foto, n, antes = m.foto(), len(m.h._lh), mundo(m.f)
    assert _ed().mover(m.s, m.h, [m.g[x] for x in ("W1", "P1", "V1", "W2")], V) is not None
    assert len(m.h._lh) == n + 1
    _volta(m, True)
    assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n, "um Ctrl+Z só tem que voltar parede, pilar, viga e janela"
    assert all(numpy.allclose(mundo(m.f)[g], antes[g]) for g in antes if antes[g] is not None)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_janela_anda_com_a_parede(novo, esquema, unidade):
    m = montar(novo, esquema, unidade)
    passo(m, ["W2"], {"W2", "Vao", "Janela"})
    passo(m, ["P1", "W2"], {"P1", "W2", "Vao", "Janela"})
    passo(m, ["W1", "V1"], {"W1", "V1"})  # janela de outra parede fica


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_dependente_de_duas_movidas_anda_uma_vez(novo, esquema, unidade):
    m = montar(novo, esquema, unidade)
    f, g = m.f, m.g
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="agregar"):
        raiz(f, "IfcRelAggregates", RelatingObject=f.by_guid(g["W1"]), RelatedObjects=[f.by_guid(g["P1"])])  # P1 parte de W1
        raiz(f, "IfcRelAggregates", RelatingObject=f.by_guid(g["P2"]), RelatedObjects=[f.by_guid(g["V1"])])  # V1 parte de P2
        f.by_guid(g["Janela"]).ObjectPlacement = lp(m, f.by_guid(g["P1"]).ObjectPlacement, 0.5, 0.0, 0.9)  # janela pendurada em P1
    passo(m, ["W1"], {"W1", "P1"})  # janela pendurada em P1 fica
    passo(m, ["P2"], {"P2", "V1"})
    passo(m, ["W1", "P1", "P2", "V1"], {"W1", "P1", "P2", "V1"})  # pedida e dependente: v uma vez, não 2v
    passo(m, ["V1", "P1", "W2", "W1", "P2"], TODOS)
    passo(m, ["P1", "W2"], {"P1", "W2", "Vao", "Janela"})  # janela: dependente de W2 e pendurada em P1


@pytest.mark.parametrize("v", [(2.0, 0.0, 0.5), (0.0, 0.0, 1.0), (0, 0, -0.001)])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_vetor_com_z_recusado(novo, esquema, unidade, v):
    m = montar(novo, esquema, unidade)
    for nomes in (["W1", "P1", "V1"], ["W1"], ["P1"], ["V1"], ["W2", "P2"]):
        recusa(m, [m.g[x] for x in nomes], v)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_lista_vazia_e_vetor_nulo(novo, esquema, unidade):
    m = montar(novo, esquema, unidade)
    foto, n = m.foto(), len(m.h._lh)
    for gs, v in (([], V), ((), V), ([m.g["W1"], m.g["P1"], m.g["V1"]], (0.0, 0.0, 0.0)), ([m.g["V1"]], (0, -0.0, 0))):
        assert _ed().mover(m.s, m.h, gs, v) is None, (gs, v)
    assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h.quebrado
