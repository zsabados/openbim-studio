# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C5 parte c (apagar_pilar/apagar_viga com IfcShapeAspect; spec F2-S06 §5, §7; REV7 defeito médio 1).
Hoje falha: apagar peça cujo IfcProductDefinitionShape (PDS) tem IfcShapeAspect deixa PDS e Body sem produto (validate
com erro, IFC4 e IFC2X3): o aspecto conta como "outra peça" que divide o corpo.
Comportamento exigido:
  (a) PDS da peça com aspecto, só dela: apagar sai limpo (PDS, Body e aspecto saem; validate 0 erros; nada pendurado:
      nenhum PDS sem IfcProduct; nenhum órfão novo; Desfazer/Refazer exatos; um passo).
  (b) PDS com aspecto dividido entre 2 peças: apagar 1, a outra fica igual (ler, Pset, vértices) com o PDS e o aspecto, e o
      IFC segue válido; depois apagar a outra, ou as 2 juntas: nada pendurado, válido.
  (c) Igual (b) sem aspecto: como já é hoje (guarda).
Só "outro IfcProduct usando o PDS" conta como corpo dividido; aspecto (ou outro inverso que não é produto) não conta.
Montagem: o aspecto tem IfcShapeRepresentation própria (Items comuns com o Body); reusar o Body seria inválido já antes.
  PDS dividido entre 2 peças é inválido no IFC2X3 (ShapeOfProduct [1:1]): validate só depois de apagar, não na montagem."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, valido
from test_f2_s06_c5b_oraculo import abrir, apaga, estado

ESQ = [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")]
PECA = [("a", "b", "apagar_pilar"), ("v1", "v2", "apagar_viga")]
IDS = ["pilar", "viga"]


def _body(e):
    return next(x for x in e.Representation.Representations if x.RepresentationIdentifier == "Body")


def pendurados(f):  # PDS sem produto (regra ShapeOfProduct) e aspecto preso a ele
    pds = [p for p in f.by_type("IfcProductDefinitionShape") if not any(i.is_a("IfcProduct") for i in f.get_inverse(p))]
    return pds + [s for s in f.by_type("IfcShapeAspect") if s.PartOfProductDefinitionShape in pds]


def _montar(m, gs, x, y, aspecto, dividir):
    A, B, f = m.f.by_guid(gs[x]), m.f.by_guid(gs[y]), m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        if aspecto:
            b = _body(A)  # aspecto com representação própria (a mesma do PDS seria inválida: IfcShapeRepresentation WR)
            f.createIfcShapeAspect([f.createIfcShapeRepresentation(b.ContextOfItems, "Body", b.RepresentationType, b.Items)],
                                   "aspecto", None, True, A.Representation)
        if dividir:
            velho, B.Representation = B.Representation, A.Representation
            import ifcopenshell.util.element as UE
            UE.remove_deep2(f, velho)
    assert not pendurados(f)
    if not dividir:
        valido(f)  # montagem válida: o erro depois é do apagar
    return A.Representation


@pytest.mark.parametrize("x,y,fn", PECA, ids=IDS)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_a_aspecto_proprio(novo, esquema, unidade, x, y, fn):
    m, gs = abrir(novo, esquema, unidade)
    pds = _montar(m, gs, x, y, True, False).id()
    n_pds, n_asp = len(m.f.by_type("IfcProductDefinitionShape")), len(m.f.by_type("IfcShapeAspect"))
    apaga(m, getattr(_es(), fn), [gs[x]], [gs[x]], fica=[gs[y]])
    assert not pendurados(m.f), f"ficou pendurado: {pendurados(m.f)[:3]}"
    with pytest.raises(RuntimeError):
        m.f.by_id(pds)  # o PDS da peça saiu com ela
    assert (len(m.f.by_type("IfcProductDefinitionShape")), len(m.f.by_type("IfcShapeAspect"))) == (n_pds - 1, n_asp - 1)
    valido(m.f)


@pytest.mark.parametrize("aspecto", [True, False], ids=["com_aspecto", "sem_aspecto"])
@pytest.mark.parametrize("x,y,fn", PECA, ids=IDS)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_b_c_dividido_apagar_um_depois_outro(novo, esquema, unidade, x, y, fn, aspecto):
    m, gs = abrir(novo, esquema, unidade)
    pds = _montar(m, gs, x, y, aspecto, True)
    n_asp = len(m.f.by_type("IfcShapeAspect"))
    est = estado(m.f, gs[y])
    apaga(m, getattr(_es(), fn), [gs[x]], [gs[x]], fica=[gs[y]])
    B = m.f.by_guid(gs[y])
    assert B.Representation == pds and estado(m.f, gs[y]) == est, "a outra peça perdeu o corpo dividido"
    assert len(m.f.by_type("IfcShapeAspect")) == n_asp, "aspecto do corpo dividido sumiu"
    assert not pendurados(m.f), f"ficou pendurado: {pendurados(m.f)[:3]}"
    valido(m.f)
    apaga(m, getattr(_es(), fn), [gs[y]], [gs[y]])
    assert not pendurados(m.f) and not m.f.by_type("IfcShapeAspect"), f"ficou pendurado: {pendurados(m.f)[:3]}"
    valido(m.f)


@pytest.mark.parametrize("aspecto", [True, False], ids=["com_aspecto", "sem_aspecto"])
@pytest.mark.parametrize("x,y,fn", PECA, ids=IDS)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_b_c_dividido_apagar_os_dois_juntos(novo, esquema, unidade, x, y, fn, aspecto):
    m, gs = abrir(novo, esquema, unidade)
    pds = _montar(m, gs, x, y, aspecto, True).id()
    apaga(m, getattr(_es(), fn), [gs[x], gs[y]], [gs[x], gs[y]])
    assert not pendurados(m.f) and not m.f.by_type("IfcShapeAspect"), f"ficou pendurado: {pendurados(m.f)[:3]}"
    with pytest.raises(RuntimeError):
        m.f.by_id(pds)
    valido(m.f)
