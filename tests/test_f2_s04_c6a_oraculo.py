# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C6a (Opus; só o Opus edita): `afetados`, teto, entrada inválida e estado intacto. A comparação do lote
parcial com a carga inteira está em test_f2_s04_c6a2_oraculo. Regras: spec F2-S04 §6 e §9 risco 4; cartão F2-S04-C6a.
Hoje cada caso falha com ModuleNotFoundError (`openbim_app.viewport.atualizacao_3d` não existe).
API fixada de `app/openbim_app/viewport/atualizacao_3d.py` (sem Qt; quem chama segura `sessao.ler`):
  Afetados = namedtuple("Afetados", "refazer remover")  dois frozenset de GlobalId.
  afetados(arquivo, resumo) -> Afetados  resumo = transacao.Resumo (de transacao, desfazer, refazer, niveis.aplicar,
      edicao.apagar). mudados = criados + alterados. refazer = toda peça do arquivo COM MALHA (IfcProduct com Representation,
      fora de EXCLUIR) que está em mudados ou cuja cadeia de posição (ObjectPlacement, PlacementRelTo...) passa pelo
      ObjectPlacement de um mudado. remover ⊇ apagados ∪ alterados ∪ (refazer − criados). Guid que não existe: ignorado.
      resumo None (aplicar/apagar sem mudança): Afetados vazio. resumo que não é Resumo: ValueError.
  TETO_PECAS = 500; passa_do_teto(afetados) -> bool  len(refazer) > TETO_PECAS (C6b usa a recarga de hoje).
  EXCLUIR, BIBLIOTECA  iguais aos padrões de CarregadorMalhas (excluir, biblioteca).
  lote_parcial(arquivo, guids, deslocamento, indice=0) -> LoteMalha | None  geometria no próprio processo, com
      processo_malhas.config_geometria() (chamada pelo módulo, não copiada) e BIBLIOTECA; produto_para_numpy +
      paleta_da_peca + montar_lote; o texto "ifcopenshell.geom" não entra em app/ (ADR-004 regra 9, test_s04_p1_trava:
      a iteração fica em obim_geometria, p.ex. reusando processo_malhas._bloco, que já recebe o módulo ifcopenshell); objetos em ordem de id; deslocamento = o dado (float64), não recalculado. Guid
      inexistente, sem malha ou de classe em EXCLUIR: fica de fora; nenhum com malha: None. guids str/bytes ou não
      iterável, deslocamento que não é 3 números finitos: ValueError. Não muda o arquivo nem o deslocamento recebido.
`geometria/obim_geometria/processo_malhas.py`: config_geometria() -> ifcopenshell.geom.settings (use-world-coords True,
weld-vertices False), usada por `_converter`; nenhum outro `geom.settings(` nos dois módulos.
Leituras escolhidas (spec ambígua): "posição alterada" = ObjectPlacement de qualquer criado/alterado; tipo renomeado não
refaz paredes (tipo não tem malha; mudar a camada já põe as paredes em alterados); remover não é fixado exatamente."""
import inspect
import threading

import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, nivel, novo  # noqa: F401  (novo = fixture)

ESQ = [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")]


def _a3():
    import openbim_app.viewport.atualizacao_3d as A  # hoje: ModuleNotFoundError em cada caso
    return A


def _vazio(*, criados=(), alterados=(), apagados=()):
    from openbim_app.transacao import Resumo
    return Resumo(tuple(criados), tuple(alterados), tuple(apagados), (), (), ())


def caixa(f, k, cls, rel, o, dx, dy, dz):  # peça de caixa (m) com posição relativa a `rel`
    import ifcopenshell.guid
    from openbim_app import paredes as P, vistas_ifc as V
    pt = lambda *c: f.createIfcCartesianPoint([float(v * k) for v in c])  # noqa: E731
    perf = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(pt(dx / 2, 0)), dx * k, dy * k)
    sol = f.createIfcExtrudedAreaSolid(perf, f.createIfcAxis2Placement3D(pt(0, 0, 0)), f.createIfcDirection((0.0, 0.0, 1.0)), dz * k)
    rep = f.createIfcShapeRepresentation(P._contexto(f, "Model", "Body", "MODEL_VIEW"), "Body", "SweptSolid", [sol])
    return f.create_entity(cls, GlobalId=ifcopenshell.guid.new(), **V._kw(f), Representation=f.createIfcProductDefinitionShape(
        None, None, [rep]), ObjectPlacement=f.createIfcLocalPlacement(rel, f.createIfcAxis2Placement3D(pt(*o))))


def cena(novo, esq, un):
    """A e A2 (15 cm) no Térreo, B (20 cm) na Cobertura; A vermelha, com vão e porta (porta presa ao vão)."""
    import ifcopenshell.api.style as S
    import ifcopenshell.guid
    from openbim_app import paredes as P, vistas_ifc as V
    f, k = casa(esq, un), 1000 if un == "MILLIMETRE" else 1
    m = novo(f, k)
    m.t, m.c = nivel(f, "Térreo").GlobalId, nivel(f, "Cobertura").GlobalId
    g = lambda n, a, b, e: P.criar(m.s, m.h, P.Geo(n, a, b, 0.0, 2.8, e, "eixo", None), fabrica=(f"Parede {e}", "Alvenaria"))  # noqa: E731
    m.a, m.a2, m.b = g(m.t, (0.0, 0.0), (4.0, 0.0), 0.15), g(m.t, (0.0, 3.0), (4.0, 3.0), 0.15), g(m.c, (0.0, 0.0), (0.0, 4.0), 0.2)
    with m.s.escrever() as esc, m.h.transacao(esc):
        a = f.by_guid(m.a)
        st = S.add_style(f, name="Vermelho")
        S.add_surface_style(f, style=st, ifc_class="IfcSurfaceStyleShading",
                            attributes={"SurfaceColour": {"Name": None, "Red": 0.8, "Green": 0.1, "Blue": 0.1}})
        [body] = [r for r in a.Representation.Representations if r.RepresentationIdentifier == "Body"]
        S.assign_representation_styles(f, shape_representation=body, styles=[st], should_use_presentation_style_assignment=f.schema == "IFC2X3")
        vao = caixa(f, k, "IfcOpeningElement", a.ObjectPlacement, (1.0, -0.2, 0.0), 0.9, 0.4, 2.1)
        porta = caixa(f, k, "IfcDoor", vao.ObjectPlacement, (0.0, 0.0, 0.0), 0.9, 0.05, 2.1)
        f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), **V._kw(f), RelatingBuildingElement=a,
                        RelatedOpeningElement=vao)
        f.create_entity("IfcRelFillsElement", GlobalId=ifcopenshell.guid.new(), **V._kw(f), RelatingOpeningElement=vao,
                        RelatedBuildingElement=porta)
        r = nivel(f, "Térreo").ContainsElements[0]
        r.RelatedElements = (*r.RelatedElements, porta)
    m.vao, m.porta, m.k = vao.GlobalId, porta.GlobalId, k
    m.tipo15 = next(t.GlobalId for t in f.by_type("IfcWallType") if t.Name == "Parede 0.15")
    return m


def com_malha(f):
    return {p.GlobalId for p in f.by_type("IfcProduct") if p.Representation and not any(p.is_a(c) for c in _a3().EXCLUIR)}


def redo(m):  # o Resumo do último passo, pelo caminho do refazer (o mesmo que o 3D recebe depois de Ctrl+Y)
    with m.s.escrever() as esc:
        m.h.desfazer(esc)
        return m.h.refazer(esc)


def passos(m):
    """Faz cada ação da S04 e devolve (nome, resumo, deve estar em refazer, não pode estar, deve estar em remover)."""
    from openbim_app import edicao as E, niveis as N, paredes as P
    f, k = m.f, m.k
    nova = P.criar(m.s, m.h, P.Geo(m.t, (5.0, 0.0), (5.0, 3.0), 0.0, 2.8, 0.15, "eixo", None))
    yield "criar", redo(m), {nova}, {m.b}, set()
    with m.s.escrever() as esc, m.h.transacao(esc) as t:  # mover A 1 m em x (como paredes.mover fará no C5)
        q = f.by_guid(m.a).ObjectPlacement.RelativePlacement.Location
        q.Coordinates = (q.Coordinates[0] + k, *q.Coordinates[1:])
    yield "mover", t.resumo, {m.a, m.porta}, {m.a2, m.b, nova, m.vao}, {m.a, m.porta}
    yield "nivel", N.aplicar(m.s, m.h, [N.MudarCota(m.c, 3.5 * k, False)]), {m.b}, {m.a, m.a2, nova, m.porta}, {m.b}
    lay = P._camada(f.by_guid(m.tipo15))[1]
    with m.s.escrever() as esc, m.h.transacao(esc) as t:
        lay.LayerThickness = lay.LayerThickness * 2
    yield "camada", t.resumo, {m.a, m.a2, nova}, {m.b, m.tipo15}, {m.a, m.a2, nova}
    yield "apagar", E.apagar(m.s, m.h, [m.a2]).resumo, set(), {m.a2, m.b}, {m.a2}
    with m.s.escrever() as esc:
        r = m.h.desfazer(esc)
    yield "desfazer_apagar", r, {m.a2}, {m.b}, set()
    with m.s.escrever() as esc, m.h.transacao(esc) as t:
        f.by_guid(m.tipo15).Name = "Outro nome"
    yield "nome_tipo", t.resumo, set(), {m.a, m.a2, nova}, set()
    z = P.criar(m.s, m.h, P.Geo(m.c, (7.0, 0.0), (7.0, 3.0), 0.0, 2.8, 0.2, "eixo", None))
    with m.s.escrever() as esc:
        r = m.h.desfazer(esc)
    yield "desfazer_criar", r, set(), {z, m.b}, {z}


@pytest.mark.parametrize("esq,un", ESQ, ids=["ifc4_mm", "ifc2x3_m"])
def test_afetados_por_acao(novo, esq, un):
    A = _a3()
    m = cena(novo, esq, un)
    for nome, res, sim, nao, rem in passos(m):
        af = A.afetados(m.f, res)
        assert isinstance(af, A.Afetados) and isinstance(af.refazer, frozenset) and isinstance(af.remover, frozenset), nome
        assert sim <= af.refazer and not (nao & af.refazer), (nome, sim - af.refazer, nao & af.refazer)
        assert af.refazer <= com_malha(m.f), (nome, af.refazer - com_malha(m.f))  # só peça que existe e tem malha
        assert not (set(res.apagados) & af.refazer), nome
        assert rem | set(res.apagados) | (af.refazer - set(res.criados)) <= af.remover, nome
        assert not ({m.b} & af.remover) or nome == "nivel", nome  # B (outro nível, outro tipo) fica na tela


@pytest.mark.parametrize("esq,un", ESQ, ids=["ifc4_mm", "ifc2x3_m"])
def test_cadeia_de_posicao(novo, esq, un):  # nível ou peça alterada sem as dependentes no Resumo: a cadeia completa
    A = _a3()
    m = cena(novo, esq, un)
    af = A.afetados(m.f, _vazio(alterados=[m.c]))
    assert af.refazer == {m.b} and m.b in af.remover
    af = A.afetados(m.f, _vazio(alterados=[m.t]))
    assert af.refazer == {m.a, m.a2, m.porta} and af.refazer <= af.remover
    af = A.afetados(m.f, _vazio(alterados=[m.a]))
    assert af.refazer == {m.a, m.porta}  # o vão não tem malha própria (EXCLUIR); a porta anda com ele
    assert A.afetados(m.f, _vazio(criados=[m.a2])).refazer == {m.a2}
    assert A.afetados(m.f, _vazio(alterados=[m.tipo15])).refazer == frozenset()


def test_teto():
    import ifcopenshell.guid
    from openbim_app import vistas_ifc as V
    R.exigir()
    A = _a3()
    assert A.TETO_PECAS == 500
    f = casa()
    n = nivel(f, "Térreo")
    rep = caixa(f, 1000, "IfcBuildingElementProxy", n.ObjectPlacement, (0, 0, 0), 1, 1, 1).Representation
    for i in range(500):  # 500 peças com a mesma representação, presas ao Térreo
        f.create_entity("IfcBuildingElementProxy", GlobalId=ifcopenshell.guid.new(), **V._kw(f), Representation=rep,
                        ObjectPlacement=f.createIfcLocalPlacement(n.ObjectPlacement, f.createIfcAxis2Placement3D(
                            f.createIfcCartesianPoint((float(i) * 1000, 0.0, 0.0)))))
    af = A.afetados(f, _vazio(alterados=[n.GlobalId]))
    assert len(af.refazer) == 501 and A.passa_do_teto(af) is True
    assert A.passa_do_teto(A.Afetados(frozenset(list(af.refazer)[:500]), frozenset())) is False
    assert A.passa_do_teto(A.Afetados(frozenset(list(af.refazer)[:499]), af.remover)) is False


def test_padroes_iguais_aos_da_carga():
    from obim_geometria import processo_malhas as PM
    from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas
    R.exigir()
    A = _a3()
    padrao = inspect.signature(CarregadorMalhas).parameters
    assert tuple(A.EXCLUIR) == padrao["excluir"].default and A.BIBLIOTECA == padrao["biblioteca"].default
    assert "config_geometria()" in inspect.getsource(PM._converter)
    for mod in (PM, A):  # as settings ficam num lugar só (spec §6: "não copiar")
        assert inspect.getsource(mod).count("geom.settings(") == (1 if mod is PM else 0), mod.__name__
    assert "ifcopenshell.geom" not in inspect.getsource(A) and "import geom" not in inspect.getsource(A)  # ADR-004 regra 9
    cfg = PM.config_geometria()
    assert cfg.get("use-world-coords") is True and cfg.get("weld-vertices") is False


def test_lote_usa_config_do_modulo(novo, monkeypatch):  # trocar config_geometria muda o lote: a função é chamada, não copiada
    from obim_geometria import processo_malhas as PM
    A = _a3()
    m = cena(novo, "IFC4", "MILLIMETRE")
    n0 = len(A.lote_parcial(m.f, [m.b], numpy.zeros(3)).vertices)
    orig = PM.config_geometria

    def soldada():
        c = orig()
        c.set("weld-vertices", True)
        return c
    monkeypatch.setattr(PM, "config_geometria", soldada)
    assert len(A.lote_parcial(m.f, [m.b], numpy.zeros(3)).vertices) != n0


@pytest.mark.parametrize("esq,un", ESQ, ids=["ifc4_mm", "ifc2x3_m"])
def test_entrada_invalida_e_estado_intacto(novo, esq, un):
    A = _a3()
    m = cena(novo, esq, un)
    antes, pode = m.foto(), m.h.pode_desfazer
    assert A.afetados(m.f, None) == A.Afetados(frozenset(), frozenset())
    assert A.afetados(m.f, _vazio(criados=["nao-existe", ""], alterados=["0" * 22], apagados=["x"])).refazer == frozenset()
    for ruim in (("a",), {"criados": ()}, "resumo", 3):
        with pytest.raises(ValueError):
            A.afetados(m.f, ruim)
    d = numpy.array([1.0, 2.0, 3.0])
    for g in ([], ["nao-existe"], [m.t], [m.vao], [nivel(m.f, "Térreo").GlobalId, "x"]):  # sem malha ou fora: None
        assert A.lote_parcial(m.f, g, d) is None, g
    for g, dd in ((m.a, d), (None, d), (3, d), ([m.a], (1.0, 2.0)), ([m.a], [1.0, float("nan"), 0.0]),
                  ([m.a], "abc"), ([m.a], [0.0, float("inf"), 0.0]), ([m.a], None)):
        with pytest.raises(ValueError):
            A.lote_parcial(m.f, g, dd)
    saida = {}

    def ler():  # como o C6b: numa thread, sob sessao.ler
        with m.s.ler() as arq:
            saida["lote"] = A.lote_parcial(arq, [m.a, m.b, m.porta, m.a], d, indice=7)
    th = threading.Thread(target=ler)
    th.start()
    th.join(120)
    lote = saida["lote"]
    assert lote.indice_lote == 7 and [x.decode() for x in lote.objetos["guid"]] == sorted(
        [m.a, m.b, m.porta], key=lambda g: m.f.by_guid(g).id())
    assert list(lote.objetos["id_step"]) == sorted(m.f.by_guid(g).id() for g in (m.a, m.b, m.porta))
    assert lote.deslocamento.dtype == numpy.float64 and lote.deslocamento.tolist() == [1.0, 2.0, 3.0]
    assert d.tolist() == [1.0, 2.0, 3.0] and d.flags.writeable  # o deslocamento recebido não muda
    A.afetados(m.f, redo(m))  # desfazer + refazer: o modelo volta ao que era
    assert R.diferencas(antes, m.foto()) == [] and m.h.pode_desfazer == pode
