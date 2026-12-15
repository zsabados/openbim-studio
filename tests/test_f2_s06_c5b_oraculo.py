# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C5 parte b (apagar_pilar, apagar_viga, entradas e rede de mover_*/apagar_*; spec F2-S06 §1, §5, §7 T8).
Mover: c5a. Hoje falha: `apagar_pilar`, `apagar_viga`, `mover_*` não existem em `openbim_app.estrutura` (AttributeError).
API fixada:
  apagar_pilar(sessao, historico, guids) -> edicao.ResultadoApagar(resumo, contagem_por_classe, recusados)
  apagar_viga(sessao, historico, guids) -> edicao.ResultadoApagar
  guids: list ou tuple de GlobalId (str); repetido conta uma vez. Filtra a classe (apagar_pilar: IfcColumn, StandardCase
      conta; apagar_viga: IfcBeam): GlobalId de outra classe ou inexistente vai para `recusados` e fica intacto (não é exceção).
      Sem nenhum da classe (lista vazia também): ResultadoApagar(None, {}, recusados), sem passo.
  Com peça: UM passo (rótulo = edicao.rotulo_apagar(contagem); resumo = transacao.Resumo com a peça em `apagados`),
      contagem_por_classe = {classe IFC: n} de edicao (cascata: vão, saliência e parte saem junto; editável ou travada,
      inclusive em grade ou sem posição). Nada órfão: posição, corpo, eixo, perfil e usage da peça saem (entidade sem IfcRoot
      e sem inverso não pode sobrar, fora o contexto de representação), relação de tipo/material/Pset/contêiner vazia sai,
      Pset da peça sai; o TIPO fica (com o material e editável em listar_tipos_*). Peça que dividia posição, perfil, Pset
      (mesma relação ou mesmo Pset) ou relação de material com a apagada fica igual (reconhecer, ler, Pset e vértices).
  Desfazer/Refazer exatos; validate 0 erros.
  Recusa EstruturaInvalida (arquivo intacto, sem passo, h._quebrado falso; nunca exceção crua nem HistoricoQuebrado):
      guids que não é list/tuple (str sozinho também) ou item que não é str (mover e apagar); no mover, além disso: GlobalId
      inexistente ou de outra classe (lote com 1 ruim: nada anda) e vetor fora da regra (c5a). Erro inesperado da biblioteca
      dentro de mover/apagar: EstruturaInvalida, arquivo intacto, sem passo.
Escolhas mínimas (spec diz "filtra" sem detalhar): classe errada no apagar vai para `recusados`; o rótulo não é fixado além de
  ser o de edicao.rotulo_apagar (hoje "Apagar 1 pilare": defeito de edicao/nomes_classes, fora do C5)."""
import math

import ifcopenshell.guid
import ifcopenshell.util.element as UE
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import mover as _volta, nivel, novo  # noqa: F401
from test_f2_s06_c1a_oraculo import ESQ, _es, _girar_cobertura, casa_ok, geop, geov, valido
from test_f2_s06_c2a2_oraculo import TODOS as PILARES
from test_f2_s06_c2a_oraculo import ESQ as ESQ2, montar, raiz
from test_f2_s06_c2b2_oraculo import TODOS as VIGAS
from test_f2_s06_c2b_oraculo import montar_viga
from test_f2_s06_c5a_oraculo import V, recusa, verts

CASOS_P = ["R1_retangular", "R1_circular", "R2_standardcase_ret", "R4_partes", "R5_abertura", "R5_projecao", "R6_mapeado",
           "R7_sem_rep", "R8_ret_hollow", "R13_mps_2", "R14_solto", "R15_grade_direta", "R15_loc_2d", "estranha_sem_placement"]
CASOS_V = ["R1_retangular", "R2_standardcase", "R5_abertura", "R8_ret_pos_desloc_90", "R10_conv_a", "R11_roll_45", "R15_grade_cadeia"]


_ed = lambda: __import__("openbim_app.edicao", fromlist=["*"])  # noqa: E731


def orfaos(f):
    return {e.id() for e in f if not e.is_a("IfcRoot") and not e.is_a("IfcRepresentationContext") and f.get_total_inverses(e) == 0}


psets_soltos = lambda f: {p.GlobalId for p in f.by_type("IfcPropertySet") if f.get_total_inverses(p) == 0}  # noqa: E731


def estado(f, g):  # (reconhecer, ler ou None, Psets, vértices) de quem fica
    E, e, v = _es(), f.by_guid(g), verts(f.by_guid(g))
    r = (E.reconhecer_editavel_viga if e.is_a("IfcBeam") else E.reconhecer_editavel_pilar)(f, g)
    geo = (E.ler_viga if e.is_a("IfcBeam") else E.ler_pilar)(f, g) if r.estado == "editavel" else None
    return r, geo, UE.get_psets(e), None if v is None else numpy.round(v, 6).tolist()


def apaga(m, fn, guids, apagados, recusados=(), fica=()):
    """1 passo: some quem foi pedido e seus dependentes, recusados intactos, nada órfão, tipo fica, quem fica igual, Ctrl+Z/Y."""
    E, f = _es(), m.f
    tipos = {t.GlobalId for t in (*f.by_type("IfcColumnType"), *f.by_type("IfcBeamType"))}
    ed0 = {t.guid for t in (*E.listar_tipos_pilar(f), *E.listar_tipos_viga(f)) if t.editavel}
    vivos = [g for g in recusados if g in {x.GlobalId for x in f.by_type("IfcRoot")}]
    est = {g: estado(f, g) for g in fica}
    orf, ps, foto, n = orfaos(f), psets_soltos(f), m.foto(), len(m.h._lh)
    classes = {f.by_guid(g).is_a() for g in guids if g in apagados}
    r = fn(m.s, m.h, guids)
    assert isinstance(r, _ed().ResultadoApagar) and r.resumo is not None and not m.h._quebrado, r
    assert len(m.h._lh) == n + 1 and m.h.rotulo_desfazer == _ed().rotulo_apagar(r.contagem_por_classe), "um passo só"
    assert sorted(r.recusados) == sorted(set(recusados)), r
    assert all(f.by_guid(g) for g in vivos), "recusado foi apagado"
    assert set(apagados) <= set(r.resumo.apagados), r.resumo
    assert classes <= set(r.contagem_por_classe) and not set(apagados) & {x.GlobalId for x in f.by_type("IfcRoot")}, r
    assert orfaos(f) <= orf, f"sobrou entidade órfã: {[f.by_id(i) for i in sorted(orfaos(f) - orf)][:6]}"
    assert psets_soltos(f) <= ps, "Pset da peça apagada ficou solto"
    for cls, at in (("IfcRelDefinesByType", "RelatedObjects"), ("IfcRelAssociatesMaterial", "RelatedObjects"),
                    ("IfcRelDefinesByProperties", "RelatedObjects"), ("IfcRelContainedInSpatialStructure", "RelatedElements")):
        assert all(getattr(x, at) for x in f.by_type(cls)), f"relação vazia: {cls}"
    assert tipos == {t.GlobalId for t in (*f.by_type("IfcColumnType"), *f.by_type("IfcBeamType"))}, "apagar a peça apagou o tipo"
    assert ed0 <= {t.guid for t in (*E.listar_tipos_pilar(f), *E.listar_tipos_viga(f)) if t.editavel}, "tipo ficou ilegível"
    for g, x in est.items():
        assert estado(f, g) == x, f"{g} mudou ao apagar a outra peça"
    depois = m.foto()
    assert _volta(m, True) is not None and R.diferencas(foto, m.foto()) == [], "Ctrl+Z não voltou tudo"
    assert _volta(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"
    return r


def sem_passo(m, fn, guids, recusados):
    foto, n = m.foto(), len(m.h._lh)
    r = fn(m.s, m.h, guids)
    assert isinstance(r, _ed().ResultadoApagar) and (r.resumo, r.contagem_por_classe, sorted(r.recusados)) == (None, {}, sorted(recusados)), r
    assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h._quebrado


def abrir(novo, esquema, unidade):  # noqa: F811
    E, k = _es(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa_ok(esquema, unidade)
    _girar_cobertura(f, k)
    m = novo(f, k)
    gs = dict(a=E.criar_pilar(m.s, m.h, geop(m, "Cobertura", rotacao=0.7), fabrica=("P ret", "Concreto")),
              b=E.criar_pilar(m.s, m.h, geop(m, "Cobertura", ponto=(5., 5.), forma="circular"), fabrica=("P circ", "Concreto")),
              c=E.criar_pilar(m.s, m.h, geop(m, "Térreo", ponto=(-3., 1.))), v1=E.criar_viga(m.s, m.h, geov(m, "Cobertura"), fabrica=("V 20x40", "Concreto")),
              v2=E.criar_viga(m.s, m.h, geov(m, "Térreo", p1=(0., 0.), p2=(0., 4.))))
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="parede"):
        gs["w"] = raiz(f, "IfcWall", Name="W").GlobalId
    return m, gs


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_apagar_basico(novo, esquema, unidade):
    E, (m, g) = _es(), abrir(novo, esquema, unidade)
    ninguem, nv = ifcopenshell.guid.new(), nivel(m.f, "Térreo").GlobalId
    r = apaga(m, E.apagar_pilar, [g["a"], g["a"]], [g["a"]], fica=[g["b"], g["c"], g["v1"]])
    assert r.contagem_por_classe == {"IfcColumn": 1} and r.recusados == []
    apaga(m, E.apagar_pilar, (g["b"], g["v1"], g["w"], nv, ninguem), [g["b"]], [g["v1"], g["w"], nv, ninguem], fica=[g["c"], g["v1"], g["v2"]])
    r = apaga(m, E.apagar_viga, [g["v1"], g["v2"], g["c"]], [g["v1"], g["v2"]], [g["c"]], fica=[g["c"]])
    assert r.contagem_por_classe == {"IfcBeam": 2}
    valido(m.f)
    for fn, gs, rec in ((E.apagar_pilar, [], []), (E.apagar_viga, (), []), (E.apagar_pilar, [g["w"], ninguem], [g["w"], ninguem]),
                        (E.apagar_viga, [g["c"], g["v1"]], [g["c"], g["v1"]])):
        sem_passo(m, fn, gs, rec)
    apaga(m, E.apagar_pilar, [g["c"]], [g["c"]])
    assert not m.f.by_type("IfcColumn") and not m.f.by_type("IfcBeam") and {t.nome for t in E.listar_tipos_pilar(m.f)} >= {"P ret", "P circ"}
    valido(m.f)


@pytest.mark.parametrize("caso,esquema,unidade,viga", [pytest.param(c, e, u, False, id=f"pilar-{c}-{e}") for c in CASOS_P for e, u in ESQ2
                                                       if PILARES[c][3] in (False, e, u)]
                         + [pytest.param(c, e, u, True, id=f"viga-{c}-{e}") for c in CASOS_V for e, u in ESQ2 if VIGAS[c][2] in (False, e, u)])
def test_apagar_editavel_e_travada(novo, caso, esquema, unidade, viga):
    from openbim_app import niveis as N
    E = _es()
    m, alvo, _ = (montar_viga if viga else montar)(novo, caso, esquema, unidade, VIGAS if viga else PILARES)
    deps = N.dependentes(m.f, alvo.GlobalId)
    cls = alvo.is_a()
    orig = [x.GlobalId for x in m.f.by_type("IfcBeam" if viga else "IfcColumn") if x != alvo]  # StandardCase: a original divide tudo
    r = apaga(m, E.apagar_viga if viga else E.apagar_pilar, [alvo.GlobalId], [alvo.GlobalId, *deps], fica=orig)
    assert r.contagem_por_classe[cls] == 1 and r.recusados == [], r
    if caso in ("R1_retangular", "R5_abertura", "R10_conv_a", "R13_mps_2"):
        valido(m.f)


def _pset(e, nome):
    return next(r for r in e.IsDefinedBy if r.is_a("IfcRelDefinesByProperties") and r.RelatingPropertyDefinition.Name == nome)


@pytest.mark.parametrize("modo", ["mesma_rel", "mesmo_pset"])
@pytest.mark.parametrize("viga", [False, True], ids=["pilar", "viga"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_apagar_nao_quebra_quem_divide(novo, esquema, unidade, viga, modo):
    E, k = _es(), 1000 if unidade == "MILLIMETRE" else 1
    f = casa_ok(esquema, unidade)
    _girar_cobertura(f, k)
    m = novo(f, k)
    cria = (lambda **kw: E.criar_viga(m.s, m.h, geov(m, "Cobertura", **kw), fabrica=("V", "Concreto"))) if viga else \
        (lambda **kw: E.criar_pilar(m.s, m.h, geop(m, "Cobertura", **kw), fabrica=("P", "Concreto")))
    a, b = cria(), cria()
    A, B, nome = f.by_guid(a), f.by_guid(b), "Pset_BeamCommon" if viga else "Pset_ColumnCommon"
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        ra, rb = _pset(A, nome), _pset(B, nome)
        ps = ra.RelatingPropertyDefinition
        ps.HasProperties = (*ps.HasProperties, f.createIfcPropertySingleValue("Reference", None, f.createIfcIdentifier("PX"), None))
        velho, rb.RelatingPropertyDefinition = rb.RelatingPropertyDefinition, ps
        UE.remove_deep2(f, velho)
        if modo == "mesma_rel":
            rb.RelatedObjects = (*rb.RelatedObjects, A)
            f.remove(ra)
        velho, B.ObjectPlacement = B.ObjectPlacement, A.ObjectPlacement  # mesma posição (b fica onde a está)
        UE.remove_deep2(f, velho)
        sa, sb = (next(x for x in e.Representation.Representations if x.RepresentationIdentifier == "Body").Items[0] for e in (A, B))
        velho, sb.SweptArea = sb.SweptArea, sa.SweptArea  # mesmo perfil (no IFC2X3 cada peça tinha o seu)
        if not f.get_total_inverses(velho):
            UE.remove_deep2(f, velho)
        mb = [r for r in B.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        if mb and esquema == "IFC4":  # mesma relação de material (com o mesmo usage)
            ma = next(r for r in A.HasAssociations if r.is_a("IfcRelAssociatesMaterial"))
            u = mb[0].RelatingMaterial
            f.remove(mb[0])
            f.remove(u)
            ma.RelatedObjects = (*ma.RelatedObjects, B)
    assert UE.get_psets(B)[nome]["Reference"] == "PX" and estado(f, b)[0] == ("editavel", None)
    apaga(m, E.apagar_viga if viga else E.apagar_pilar, [a], [a], fica=[b])
    assert UE.get_psets(B)[nome]["LoadBearing"] is True and UE.get_psets(B)[nome]["Reference"] == "PX"
    if esquema != "IFC2X3":  # IFC2X3: posição dividida é inválida (PlacesObject [1:1]) até a apagada sair
        valido(m.f)
    apaga(m, E.apagar_viga if viga else E.apagar_pilar, [b], [b])
    valido(m.f)


RUINS_G = ["abc", None, 5, [None], [1], "LISTA_COM_INT"]
RUINS_V = [None, "abc", (1., 2.), (1., 2., 0., 0.), (True, 0, 0), (math.nan, 0., 0.), (math.inf, 0., 0.), (0., -math.inf, 0.),
           (10 ** 400, 0, 0), (2e6, 0., 0.), (0., -1e6 - 1, 0.), (0., 0., 0.5), (0., 0., -1e-9), ("1", 0., 0.), (None, 0., 0.)]


@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_entradas_recusadas(novo, esquema, unidade):
    E, (m, g) = _es(), abrir(novo, esquema, unidade)
    tp = m.f.by_type("IfcColumnType")[0].GlobalId
    for ruim in RUINS_G:
        gs = [g["a"], 3] if ruim == "LISTA_COM_INT" else ruim
        for fn in (E.mover_pilar, E.mover_viga):
            recusa(m, fn, gs)
        for fn in (E.apagar_pilar, E.apagar_viga):
            foto, n = m.foto(), len(m.h._lh)
            with pytest.raises(E.EstruturaInvalida):
                fn(m.s, m.h, gs)
            assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h._quebrado, ruim
    recusa(m, E.mover_pilar, {g["a"]})  # set não é list/tuple
    for v in RUINS_V:
        recusa(m, E.mover_pilar, [g["a"]], v)
        recusa(m, E.mover_viga, [g["v1"]], v)
    ninguem = ifcopenshell.guid.new()
    for gs in ([ninguem], ["lixo$$"], [g["w"]], [nivel(m.f, "Térreo").GlobalId], [tp], [g["v1"]], [g["a"], g["v1"]], [g["a"], ninguem]):
        recusa(m, E.mover_pilar, gs)
    for gs in ([ninguem], [g["w"]], [g["a"]], [g["v1"], g["a"]], [g["v1"], g["w"]]):
        recusa(m, E.mover_viga, gs)


@pytest.mark.parametrize("qual", ["mover_pilar", "mover_viga", "apagar_pilar", "apagar_viga"])
@pytest.mark.parametrize("esquema,unidade", ESQ2)
def test_rede_erro_da_biblioteca(novo, monkeypatch, esquema, unidade, qual):
    import ifcopenshell.api.root
    import ifcopenshell.util.placement as U
    E, (m, g) = _es(), abrir(novo, esquema, unidade)
    gs = [g["a"]] if qual.endswith("pilar") else [g["v1"]]

    def quebra(*a, **kw):
        raise RuntimeError("falha simulada")
    foto, n = m.foto(), len(m.h._lh)
    monkeypatch.setattr(U, "get_local_placement", quebra)
    monkeypatch.setattr(ifcopenshell.api.root, "remove_product", quebra)
    with pytest.raises(E.EstruturaInvalida):
        getattr(E, qual)(m.s, m.h, gs, V) if qual.startswith("mover") else getattr(E, qual)(m.s, m.h, gs)
    monkeypatch.undo()
    assert R.diferencas(foto, m.foto()) == [] and len(m.h._lh) == n and not m.h._quebrado
