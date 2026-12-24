# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S11-C3 (Opus; só o autor do oráculo edita): ciclo de vida do desenho 2D com a vista e o nível (spec F2-S11 §2, §3 e §6 C3). Motor, sem Qt.
Regra: nenhum desenho nosso (IfcAnnotation com o pset OBIM_Drawing2D) sem vista. Sem API nova:
  `vistas_ifc.apagar_vista` leva os desenhos da vista (também os que não se leem) e deixa a anotação de outro programa, no lugar dela no mundo.
  `niveis.aplicar(Apagar)` leva os desenhos das plantas do nível, com e sem destino; nenhum passa ao destino. Um passo só.
  `niveis.previa`: movidos, transferidos e apagados não contam desenho.
Critério de sobra: apagar com desenhos deixa o arquivo igual a apagar sem eles.
Travas que já passam hoje: subir nível, renomear, peças da planta e do 3D (test_trava_*), e apagar vista com 0 desenhos."""
import inspect

import ifcopenshell.api
import pytest
import s05_conteudo_aux as R
import s06_t04_aux as A
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import aplicar, casa, mover as andar, nivel, novo, plantas  # noqa: F401  (novo: fixture)
from test_f2_s11_c1_oraculo import ELE, montar, mundo
from test_f2_s11_c2_oraculo import estragar

PTS = ((0., 0.), (2., 0.), (2., 1.))


def _d():
    import openbim_app.desenho2d as D
    return D


def nossos(f):
    import ifcopenshell.util.element as UE
    return {a.GlobalId for a in f.by_type("IfcAnnotation") if "OBIM_Drawing2D" in UE.get_psets(a)}


def desenhar(m, vista, n):  # n desenhos, linha e área alternadas
    D = _d()
    return [D.criar_area(m.s, m.h, vista, ELE, "solo", "media") if i % 2 else D.criar_linha(m.s, m.h, vista, PTS, "tracejada") for i in range(n)]


def guids(f, vista):
    return [d.guid for d in _d().ler_desenhos(f, vista)]


def apagar_vista(m, gid):
    import openbim_app.vistas_ifc as V
    with m.s.escrever() as e, m.h.transacao(e, rotulo="Apagar vista"):
        V.apagar_vista(m.f, gid)


def voltar(m, foto, vezes=1):
    for _ in range(vezes):
        andar(m, True)
    assert R.diferencas(foto, m.foto()) == [], "desfazer não devolveu tudo"


@pytest.mark.parametrize("n", [0, 1, 3])
@pytest.mark.parametrize("vista", ["p1", "corte"])
@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_apagar_vista_leva_os_desenhos(novo, esquema, vista, n):  # noqa: F811
    c = montar(novo, esquema)
    m, gid = c.m, getattr(c, vista)
    outros = [*desenhar(m, c.p2, 2), *desenhar(m, c.cob, 1)]
    cheio = m.foto()
    apagar_vista(m, gid)
    sem = m.foto()
    voltar(m, cheio)
    meus = desenhar(m, gid, n)
    antes = m.foto()
    apagar_vista(m, gid)
    assert nossos(c.f) == set(outros) and {gid, *meus} <= set(m.h.ultimo_resumo.apagados)
    assert R.diferencas(sem, m.foto()) == [], "sobrou algo do desenho"
    assert [*guids(c.f, c.p2), *guids(c.f, c.cob)] == outros
    voltar(m, antes)
    assert guids(c.f, gid) == meus


@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_anotacao_de_outro_programa_fica(novo, esquema):  # noqa: F811
    import ifcopenshell.util.element as UE
    c = montar(novo, esquema)
    f, m = c.f, c.m
    [g] = desenhar(m, c.cob, 1)
    with m.s.escrever() as e, m.h.transacao(e):
        ext = A.annotation(f, "Externa", "LINEWORK")  # mesmo ObjectType dos nossos, sem o pset
        d = f.by_guid(g)
        ext.ObjectPlacement = f.createIfcLocalPlacement(f.by_guid(c.cob).ObjectPlacement, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((500., 0., 0.))))
        ext.Representation = UE.copy_deep(f, d.Representation, exclude=["IfcGeometricRepresentationContext"])
        [rel] = f.by_guid(c.cob).HasAssignments
        rel.RelatedObjects = (*rel.RelatedObjects, ext)
        [cont] = f.by_guid(c.cob).ContainedInStructure
        cont.RelatedElements = (*cont.RelatedElements, ext)
        grupo = rel.RelatingGroup.GlobalId
    x = ext.GlobalId
    onde, antes = mundo(f, x, 1, 1000), m.foto()
    assert onde == pytest.approx((2.5, 0., 3.))
    apagar_vista(m, c.cob)
    assert nossos(f) == set() and mundo(f, x, 1, 1000) == pytest.approx(onde)
    assert [r.RelatingGroup.GlobalId for r in f.by_guid(x).HasAssignments] == [grupo]
    assert [r.RelatingStructure.GlobalId for r in f.by_guid(x).ContainedInStructure] == [c.niveis[1].GlobalId]
    voltar(m, antes)


@pytest.mark.parametrize("como", ["indexada", "conjunto", "sem_item", "sem_representacao"])
def test_desenho_ilegivel_tambem_sai(novo, como):  # noqa: F811
    c = montar(novo)
    ruim, _ = desenhar(c.m, c.p1, 2)
    with c.m.s.escrever() as e, c.m.h.transacao(e):
        estragar(c, ruim, como)
    antes = c.m.foto()
    apagar_vista(c.m, c.p1)
    assert nossos(c.f) == set()
    voltar(c.m, antes)


# ---- níveis: projeto do modelo Brasil (Térreo e Cobertura com planta), 1 parede no Térreo e 1 corte sem pavimento ----
def obra(novo, esquema="IFC4", k=1000):  # noqa: F811
    import openbim_app.vistas_ifc as V
    f = casa(esquema, "MILLIMETRE" if k == 1000 else "METRE")
    ter, cob = nivel(f, "Térreo"), nivel(f, "Cobertura")
    kw = V._kw(f)
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="P", **kw)
    w.ObjectPlacement = f.createIfcLocalPlacement(ter.ObjectPlacement, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((1. * k, 0., 0.))))
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatedElements=[w], RelatingStructure=ter, **kw)
    corte = V.criar_vista(f, "Corte", "CORTE", tamanho=(10. * k, 3. * k, 5. * k))
    [pt], [pc] = plantas(f, ter), plantas(f, cob)
    return novo(f, k), ter.GlobalId, cob.GlobalId, pt.GlobalId, pc.GlobalId, corte


@pytest.mark.parametrize("transfere", [True, False])
@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_apagar_nivel(novo, esquema, transfere):  # noqa: F811
    import openbim_app.niveis as N
    m, ter, cob, pt, pc, corte = obra(novo, esquema)
    f, op = m.f, N.Apagar(ter, cob if transfere else None)
    ficam = [*desenhar(m, pc, 2), *desenhar(m, corte, 1)]
    base = m.foto()
    previa = N.previa(f, [op])
    aplicar(m, op)
    sem = m.foto()
    voltar(m, base)
    meus = desenhar(m, pt, 3)
    antes = m.foto()
    assert N.previa(f, [op]) == previa, "a contagem de peças não inclui desenhos"
    r = aplicar(m, op)
    assert nossos(f) == set(ficam) and set(meus) <= set(r.apagados)
    assert [*guids(f, pc), *guids(f, corte)] == ficam, "nenhum desenho vai para outra vista"
    assert R.diferencas(sem, m.foto()) == [], "sobrou algo do desenho"
    assert len(f.by_type("IfcWall")) == (1 if transfere else 0)
    voltar(m, antes)
    assert guids(f, pt) == meus


def test_previa_de_mover_nao_conta_desenho(novo):  # noqa: F811
    import openbim_app.niveis as N
    m, ter, cob, pt, pc, _ = obra(novo)
    z = {n.guid: n.cota for n in N.ler_niveis(m.f)}
    planos = [[N.MudarCota(ter, z[ter] + 100., True)], [N.MudarCota(cob, z[cob] + 100., False)], [N.Apagar(ter, cob), N.MudarCota(cob, z[cob] + 100., False)]]
    antes = [N.previa(m.f, p) for p in planos]
    desenhar(m, pt, 3)
    desenhar(m, pc, 1)
    assert [N.previa(m.f, p) for p in planos] == antes


@pytest.mark.parametrize("k", [1000, 1], ids=["mm", "m"])
@pytest.mark.parametrize("esquema", A.ESQUEMAS)
def test_trava_subir_nivel(novo, esquema, k):  # noqa: F811  passa hoje
    import openbim_app.niveis as N
    m, ter, cob, pt, pc, corte = obra(novo, esquema, k)
    f, D = m.f, _d()
    onde = {g: (v, mundo(f, g, 1, k)) for v in (pt, pc, corte) for g in desenhar(m, v, 2)}
    lidos = {v: D.ler_desenhos(f, v) for v in (pt, pc, corte)}
    cota = next(n.cota for n in N.ler_niveis(f) if n.guid == cob)
    antes = m.foto()
    aplicar(m, N.MudarCota(cob, cota + 0.3 * k, False))
    for g, (v, p) in onde.items():
        assert mundo(f, g, 1, k) == pytest.approx((p[0], p[1], p[2] + (0.3 if v == pc else 0.)), abs=1e-6), "planta sobe com o nível; o resto fica"
    assert {v: D.ler_desenhos(f, v) for v in lidos} == lidos, "mesmo lugar dentro da vista"
    voltar(m, antes)


def test_trava_renomear_nivel_e_vista(novo):  # noqa: F811  passa hoje
    import openbim_app.niveis as N
    import openbim_app.vistas_ifc as V
    m, ter, _, pt, *_ = obra(novo)
    meus = desenhar(m, pt, 2)
    aplicar(m, N.Renomear(ter, "Piso 1"))
    with m.s.escrever() as e, m.h.transacao(e):
        V.renomear_vista(m.f, pt, "Outra")
    assert guids(m.f, pt) == meus and nossos(m.f) == set(meus)


def test_trava_planta_e_3d_sem_desenho(novo):  # noqa: F811  passa hoje
    from openbim_app.desenho.selecao import _candidatos_planta
    from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas
    m, ter, _, pt, *_ = obra(novo)
    antes = _candidatos_planta(m.f.by_guid(ter))
    desenhar(m, pt, 3)
    assert antes and _candidatos_planta(m.f.by_guid(ter)) == antes
    assert "IfcAnnotation" in inspect.signature(CarregadorMalhas).parameters["excluir"].default
