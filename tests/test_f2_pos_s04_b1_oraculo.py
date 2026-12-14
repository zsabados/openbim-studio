# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-POS-S04-B1: erros crus do S03 no Apagar com transferência (`_rebase`) e no transbordo de `_somar`.
Origem: respec C4 rodada 5 §6 (docs do andaime). API sem mudança: niveis.previa, niveis.aplicar, NivelInvalido (docstrings
test_f2_s03_c1..c3 e test_f2_s04_c4a). Regras novas:
  B1. Apagar(nivel, destino) e Apagar(nivel, None) reescrevem a posição de toda IfcLocalPlacement cujo PlacementRelTo é a
      do nível apagado (a peça fica no lugar no mundo, 1e-6 m). Se essa posição não dá matriz finita e reescrevível, o plano
      é recusado: previa E aplicar levantam NivelInvalido (nunca outro ValueError, AttributeError ou RuntimeError), nada
      muda, sem passo, e o histórico segue vivo (um plano válido depois aplica e desfaz). Recusa: RelativePlacement "$",
      Location 2D, Axis ou RefDirection 2D, Axis ou RefDirection vetor zero ("Axis nulo" da respec), Axis paralelo a
      RefDirection (singular), e posição nova que transborda (inv(destino) @ peça não finita).
      Aceita (IFC permite ou já funcionava): Location "$" (c4h depende disso), Axis "$", RefDirection "$" e
      IfcAxis2Placement2D. Peça no lugar, 1 passo "Editar níveis", desfazer e refazer exatos, nenhum órfão novo
      (IfcLocalPlacement, IfcAxis2Placement*, IfcCartesianPoint, IfcDirection sem inverso).
      Apagar junto: vale para a peça que FICA (contida em outro nível, posição relativa ao apagado). Peça que sai na
      cascata com posição ruim: não fixado aqui.
  B2. Cota de MudarCota ou Inserir não finita (inf, -inf, nan), ou passo que levaria coordenada ou Elevation gravada ao
      infinito (ex.: peça absoluta em z=1e308 com dz=1e308): previa e aplicar levantam NivelInvalido, nada muda, sem
      passo, histórico vivo. Cota grande mas finita (1e308, 1.797e308) sem transbordo continua aplicando.
Escolha do oráculo (PO confirma): a recusa é do plano inteiro, decidida antes de gravar (como E7 do C4).
Hoje falha: previa passa; aplicar dá AttributeError (rel "$"), ValueError cru (2D), HistoricoQuebrado com o arquivo
mudado (vetor zero, Inserir inf), RuntimeError "Only finite values" (transbordo); singular aplica gravando posição ruim."""
import math
from collections import Counter

import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import mover, nivel
from test_f2_s04_c3a_oraculo import pt, raiz
from test_f2_s04_c4a_oraculo import ESQ, _nv, aplicar, nada, novo, passos, um_passo  # noqa: F401

INF, NAN = float("inf"), float("nan")
RECUSA = ["rel_nulo", "loc_2d", "eixo_2d", "ref_2d", "eixo_zero", "ref_zero", "singular"]
ACEITA = ["intacta", "loc_nulo", "eixo_nulo", "ref_nulo", "rel_2d"]
MODOS = ["destino", "junto"]  # destino: peça contida no Térreo; junto: peça contida na Cobertura, posição relativa ao Térreo


def _d(f, *v):
    return f.createIfcDirection([float(x) for x in v])


def peca(m, contido, z, rel="Térreo"):  # proxy contida em `contido`; posição relativa a `rel` (None = absoluta); z na unidade do arquivo
    f, k = m.f, m.k
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        a = f.createIfcAxis2Placement3D(pt(f, 1.0 * k, 2.0 * k, z), _d(f, 0, 0, 1), _d(f, 0, 1, 0))
        pl = f.createIfcLocalPlacement(rel and nivel(f, rel).ObjectPlacement, a)
        p = raiz(f, "IfcBuildingElementProxy", Name="Peça", ObjectPlacement=pl)
        raiz(f, "IfcRelContainedInSpatialStructure", RelatedElements=[p], RelatingStructure=nivel(f, contido))
    return p.GlobalId


def estragar(m, g, caso):  # edição externa com entidade nova (nada compartilhado é editado no lugar)
    f, k = m.f, m.k
    muda = {"rel_nulo": ("RelativePlacement", lambda: None),
            "rel_2d": ("RelativePlacement", lambda: f.createIfcAxis2Placement2D(pt(f, 1.0 * k, 2.0 * k), _d(f, 0, 1))),
            "loc_nulo": ("Location", lambda: None), "loc_2d": ("Location", lambda: pt(f, 1.0 * k, 2.0 * k)),
            "eixo_nulo": ("Axis", lambda: None), "eixo_2d": ("Axis", lambda: _d(f, 0, 1)), "eixo_zero": ("Axis", lambda: _d(f, 0, 0, 0)),
            "ref_nulo": ("RefDirection", lambda: None), "ref_2d": ("RefDirection", lambda: _d(f, 0, 1)),
            "ref_zero": ("RefDirection", lambda: _d(f, 0, 0, 0)), "singular": ("RefDirection", lambda: _d(f, 0, 0, 1))}
    if caso == "intacta":
        return
    campo, valor = muda[caso]
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="edição externa"):
        pl = f.by_guid(g).ObjectPlacement
        setattr(pl if campo == "RelativePlacement" else pl.RelativePlacement, campo, valor())


def orfaos(f):
    tipos = ("IfcLocalPlacement", "IfcAxis2Placement3D", "IfcAxis2Placement2D", "IfcCartesianPoint", "IfcDirection")
    return Counter(e.is_a() for t in tipos for e in f.by_type(t, include_subtypes=False) if not f.get_total_inverses(e))


def mundo(m, g):
    return U.get_local_placement(m.f.by_guid(g).ObjectPlacement)


def no_lugar(m, g, antes):
    d = mundo(m, g)
    assert numpy.isfinite(d).all() and numpy.allclose(d[:3, :3], antes[:3, :3], atol=1e-9), f"rotação mudou: {d}"
    assert numpy.allclose(d[:3, 3], antes[:3, 3], rtol=1e-12, atol=1e-6 * m.k), f"peça saiu do lugar: {d[:3, 3]} x {antes[:3, 3]}"


def recusa(m, *plano):  # previa e aplicar recusam igual; nada muda; histórico vivo
    N, antes, n = _nv(), m.foto(), passos(m)
    with pytest.raises(N.NivelInvalido):
        N.previa(m.f, list(plano), lateral=m.lat)
    with pytest.raises(N.NivelInvalido):
        aplicar(m, *plano)
    nada(m, antes, n)
    assert aplicar(m, N.Renomear(nivel(m.f, "Cobertura").GlobalId, "Telhado")) is not None, "histórico morto"
    assert mover(m, True) is not None and R.diferencas(antes, m.foto()) == [], "desfazer depois da recusa"


def aceita(m, gs, *plano):  # aplica num passo; peças no lugar; sem órfão novo; desfazer e refazer exatos
    N, antes, o0 = _nv(), m.foto(), orfaos(m.f)
    w0 = {g: mundo(m, g) for g in gs}
    N.previa(m.f, list(plano), lateral=m.lat)
    assert R.diferencas(antes, m.foto()) == [], "previa mudou o arquivo"
    assert aplicar(m, *plano) is not None
    for g in gs:
        no_lugar(m, g, w0[g])
    assert not orfaos(m.f) - o0, f"órfãos novos: {orfaos(m.f) - o0}"
    um_passo(m, antes, "Editar níveis")


def _cenario(m, modo):
    g = peca(m, "Térreo" if modo == "destino" else "Cobertura", 0.5 * m.k)
    t, c = nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId
    return g, _nv().Apagar(t, c if modo == "destino" else None)


@pytest.mark.parametrize("modo", MODOS)
@pytest.mark.parametrize("caso", RECUSA)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_rebase_recusa_posicao_ruim(novo, esquema, unidade, caso, modo):
    m = novo(esquema, unidade)
    g, op = _cenario(m, modo)
    estragar(m, g, caso)
    recusa(m, op)


@pytest.mark.parametrize("modo", MODOS)
@pytest.mark.parametrize("caso", ACEITA)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_rebase_aceita_posicao_legal(novo, esquema, unidade, caso, modo):
    m = novo(esquema, unidade)
    g, op = _cenario(m, modo)
    estragar(m, g, caso)
    aceita(m, [g], op)
    if caso != "rel_2d":  # a posição reescrita é 3D, relativa ao destino (ou ao pai do apagado) e com os eixos explícitos
        a, pai = m.f.by_guid(g).ObjectPlacement, nivel(m.f, "Cobertura").ObjectPlacement if modo == "destino" else None
        assert a.RelativePlacement.is_a("IfcAxis2Placement3D") and len(a.RelativePlacement.Location.Coordinates) == 3
        assert pai is None or a.PlacementRelTo == pai


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_rebase_que_transborda_recusa(novo, esquema, unidade):  # destino em -1e308, peça em +1e308: posição nova = inf
    N, m = _nv(), novo(esquema, unidade)
    t = nivel(m.f, "Térreo").GlobalId
    aplicar(m, N.Inserir(t, False, "Fundo", -1e308))
    peca(m, "Térreo", 1e308)
    recusa(m, N.Apagar(t, nivel(m.f, "Fundo").GlobalId))


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_mover_que_transborda_recusa(novo, esquema, unidade):  # peça absoluta em z=1e308; dz=1e308 levaria a inf (_somar)
    N, m = _nv(), novo(esquema, unidade)
    peca(m, "Térreo", 1e308, rel=None)
    recusa(m, N.MudarCota(nivel(m.f, "Térreo").GlobalId, 1e308, True))


COTAS = [("cota", "Cobertura", INF, False), ("cota", "Térreo", -INF, False), ("cota", "Térreo", INF, True),
         ("cota", "Cobertura", NAN, False), ("inserir", "Cobertura", INF, True), ("inserir", "Térreo", -INF, False),
         ("inserir", "Cobertura", NAN, True)]


@pytest.mark.parametrize("tipo,nome,cota,acima", COTAS)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_cota_nao_finita_recusa(novo, esquema, unidade, tipo, nome, cota, acima):
    N, m = _nv(), novo(esquema, unidade)
    peca(m, "Térreo", 0.5 * m.k, rel=None)
    g = nivel(m.f, nome).GlobalId
    recusa(m, N.MudarCota(g, cota, acima) if tipo == "cota" else N.Inserir(g, acima, "Novo", cota))


@pytest.mark.parametrize("plano", ["terreo_1e308", "cobertura_max", "inserir_max"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_grande_mas_finito_aplica(novo, esquema, unidade, plano):  # recusar à toa também é erro
    N, m = _nv(), novo(esquema, unidade)
    g = peca(m, "Térreo", 0.5 * m.k, rel=None)
    t, c = nivel(m.f, "Térreo").GlobalId, nivel(m.f, "Cobertura").GlobalId
    op, alvo, z = {"terreo_1e308": (N.MudarCota(t, 1e308, True), t, 1e308),
                   "cobertura_max": (N.MudarCota(c, 1.7976931348623157e308, False), c, None),
                   "inserir_max": (N.Inserir(c, True, "Alto", 1.7e308), None, None)}[plano]
    antes, w0 = m.foto(), mundo(m, g)
    assert aplicar(m, op) is not None
    els = [s.Elevation for s in m.f.by_type("IfcBuildingStorey")]
    assert all(e is not None and math.isfinite(e) for e in els), els
    assert all(math.isfinite(x) for p in m.f.by_type("IfcCartesianPoint") for x in p.Coordinates)
    if alvo:
        assert m.f.by_guid(alvo).Elevation == pytest.approx(op.cota, rel=1e-12)
    if z:  # a peça absoluta dependente do Térreo sobe junto
        assert mundo(m, g)[2, 3] == pytest.approx(w0[2, 3] + z, rel=1e-12)
    um_passo(m, antes, "Editar níveis")
