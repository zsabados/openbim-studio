# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C2a (Opus; só o Opus edita): `paredes.mudar` com tipo, altura, linha e inverter (spec F2-S04 §2.1-§2.3,
§3.1; cartão F2-S04-C2 e nota da revisão Opus do C1). `editar_tipo`, importadas e espessura de 9,5 a 10 mm: c2b.
Hoje cada caso falha com AttributeError (`paredes.mudar` não existe); com o `mudar` só do C4: TypeError (argumento novo).
API fixada (metros e mundo na API; unidade do arquivo por dentro):
  mudar(sessao, historico, guid, *, tipo=None, altura=None, topo_preso=None, linha=None, inverter=False) -> Resumo | None
      Retorno (rodada 2, revisão Opus REV2 item 3): Resumo (o t.resumo da transação, com a parede em `alterados`) sempre
      que há passo; None só quando não há passo.
      Assinatura do C4 estendida; aqui topo_preso fica sempre None (topo preso é do C4). Um sessao.escrever(espera=0.2) e UMA
      transação "Editar parede" com tudo o que foi pedido. Regrava pela `_gravar` (posição relativa ao nível, Axis, Body e
      usage AXIS2/POSITIVE): nada órfão (posição, representação e usage antigos saem; nenhuma entidade nova sem referência);
      a parede fica com 1 só IfcRelAssociatesMaterial. Nada vai ao .obim (o "invertida" do C4 é outra coisa: topo abaixo da base).
      tipo: GlobalId de IfcWallType de 1 camada. A linha (p1, p2, linha) fica; espessura = a do tipo; usage.ForLayerSet = layer
          set do tipo; a parede sai da relação do tipo antigo (relação vazia sai) e entra na do novo (1 relação por tipo).
      altura: m, 0 < h <= 100; Depth = round(h, 6) na unidade do arquivo.
      linha: "eixo" | "esquerda" | "direita". O corpo não se move no mundo; p1 e p2 andam (OFF[velha] - OFF[nova]) * t para a
          esquerda de quem anda de p1 a p2 (spec §2.3).
      inverter=True: espelha o corpo em torno da linha; p1, p2 ficam; direita <-> esquerda; 2 vezes = original. No eixo o
          corpo de 1 camada é simétrico: nada muda, sem passo.
      Sem mudança real (nada pedido, valor igual ao atual, inverter no eixo): retorna sem erro e sem passo.
      Recusa (ParedeInvalida, nunca outra exceção; arquivo intacto, sem passo, histórico não quebrado): guid inexistente ou
          que não é parede; parede travada (reconhecer_editavel) com qualquer pedido; tipo que não é texto, inexistente, que não
          é IfcWallType ou sem exatamente 1 camada; altura não finita, bool, texto, <= 0 ou > 100; linha fora das 3 (ou não
          texto); inverter que não é bool.
Não fixado aqui (spec não diz): Name da parede depois de trocar o tipo; linha e inverter juntos na mesma chamada.
IFC4 mm e IFC2X3 m; validate com express_rules (IfcPerson.FamilyName preenchido no 2X3, como o oráculo do C4)."""
import numpy
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, mover, nivel, novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import OFF, _pa, camada, confere_caixa, criar, rep, tipo, usage

ESQ = [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")]
LN = ("eixo", "direita", "esquerda")
NAN, INF = float("nan"), float("inf")
ZN = 3.0  # cota do nível Cobertura (m), onde as paredes do oráculo ficam


def abrir(novo, esquema, unidade):  # noqa: F811
    f = casa(esquema, unidade)
    for p in (f.by_type("IfcPerson") if esquema == "IFC2X3" else ()):
        p.FamilyName = p.FamilyName or "u"  # express_rules no 2X3
    return novo(f, 1000 if unidade == "MILLIMETRE" else 1)


def parede(m, **kw):
    return criar(m, nome="Cobertura", **kw)


def valido(f):
    import ifcopenshell.validate as VAL
    log = VAL.json_logger()
    VAL.validate(f, log, express_rules=True)
    assert not (e := [x for x in log.statements if x.get("level") != "info"]), e[:5]


def orfaos(f):  # entidades sem IfcRoot e sem ninguém apontando para elas
    return {e.id() for e in f if not e.is_a("IfcRoot") and f.get_total_inverses(e) == 0}


def esquerda(g):
    u = (numpy.array(g.p2) - g.p1) / numpy.linalg.norm(numpy.array(g.p2) - g.p1)
    return numpy.array((-u[1], u[0]))


def igual(a, b):  # dois Geo iguais a 1e-6 m
    assert (a.nivel, a.linha, a.tipo) == (b.nivel, b.linha, b.tipo), (a, b)
    assert numpy.allclose([*a.p1, *a.p2, a.base, a.altura, a.espessura], [*b.p1, *b.p2, b.base, b.altura, b.espessura], atol=1e-6), (a, b)


def intacto(m, antes, passos):
    assert R.diferencas(antes, m.foto()) == [] and len(m.h._lh) == passos and not m.h._quebrado


def um_passo(m, w, rotulo="Editar parede", **kw):  # aplica, confere 1 passo e nada órfão; devolve fotos (antes, depois)
    P, antes, orf, passos = _pa(), m.foto(), orfaos(m.f), len(m.h._lh)
    from openbim_app.transacao import Resumo
    r = P.mudar(m.s, m.h, w.GlobalId, **kw)
    assert isinstance(r, Resumo) and w.GlobalId in r.alterados, f"passo sem Resumo da parede: {r!r}"
    assert len(m.h._lh) == passos + 1 and m.h.rotulo_desfazer == rotulo, "um passo só"
    assert orfaos(m.f) <= orf, f"sobrou entidade órfã: {sorted(orfaos(m.f) - orf)[:8]}"
    assert len([r for r in w.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]) == 1
    u = usage(w)
    assert u.is_a("IfcMaterialLayerSetUsage") and (u.LayerSetDirection, u.DirectionSense) == ("AXIS2", "POSITIVE")
    assert u.ForLayerSet == camada(tipo(m.f, w))[0], "usage aponta o layer set do tipo"
    n = nivel(m.f, "Cobertura")
    assert w.ObjectPlacement.PlacementRelTo == n.ObjectPlacement and [r.RelatingStructure for r in w.ContainedInStructure] == [n]
    return antes, m.foto()


def ida_e_volta(m, antes, depois):
    assert mover(m, True) is not None and R.diferencas(antes, m.foto()) == [], "Ctrl+Z não voltou tudo"
    assert mover(m, False) is not None and R.diferencas(depois, m.foto()) == [], "Ctrl+Y não refez"


def sem_passo(m, w, **kw):
    antes, passos = m.foto(), len(m.h._lh)
    assert _pa().mudar(m.s, m.h, w.GlobalId, **kw) is None
    intacto(m, antes, passos)


@pytest.mark.parametrize("ln", LN)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_linha_inverter_altura(novo, esquema, unidade, ln):
    P, m = _pa(), abrir(novo, esquema, unidade)
    w = parede(m, linha=ln)
    g0 = P.ler(m.f, w.GlobalId)
    for nova in LN:
        if nova == ln:
            sem_passo(m, w, linha=nova)
            continue
        antes, depois = um_passo(m, w, linha=nova)
        g, d = P.ler(m.f, w.GlobalId), (OFF[ln] - OFF[nova]) * 0.15 * esquerda(g0)
        igual(g, g0._replace(linha=nova, p1=tuple(g0.p1 + d), p2=tuple(g0.p2 + d)))
        confere_caixa(w, g, ZN)  # o mesmo corpo no mundo, descrito pela linha nova
        confere_caixa(w, g0, ZN)
        ida_e_volta(m, antes, depois)
        mover(m, True)
        igual(P.ler(m.f, w.GlobalId), g0)
    if ln == "eixo":
        sem_passo(m, w, inverter=True)
    else:
        um_passo(m, w, inverter=True)
        g = P.ler(m.f, w.GlobalId)
        igual(g, g0._replace(linha={"direita": "esquerda", "esquerda": "direita"}[ln]))
        confere_caixa(w, g, ZN)
        assert usage(w).OffsetFromReferenceLine == pytest.approx(-(OFF[ln] + 1) * 0.15 * m.k, abs=1e-9 * m.k), "§2.3"
        um_passo(m, w, inverter=True)
        igual(P.ler(m.f, w.GlobalId), g0)
        confere_caixa(w, g0, ZN)
    sem_passo(m, w, altura=2.8)
    antes, depois = um_passo(m, w, altura=3.25)
    [ex] = rep(w, "Body").Items
    assert ex.Depth == round(3.25 * m.k, 6), f"Depth com ruído ou sem conversão: {ex.Depth!r}"
    igual(P.ler(m.f, w.GlobalId), g0._replace(altura=3.25))
    confere_caixa(w, g0._replace(altura=3.25), ZN)
    valido(m.f)
    ida_e_volta(m, antes, depois)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_mudar_tipo(novo, esquema, unidade):
    P, m = _pa(), abrir(novo, esquema, unidade)
    a, b = parede(m, linha="direita"), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    ta = tipo(m.f, a)
    tb = m.f.by_guid(P.criar_tipo(m.s, m.h, "Parede 25 cm", 0.25, "Concreto"))
    c = parede(m, tipo=tb.GlobalId, espessura=0.25, p1=(0.0, 5.0), p2=(0.0, 9.0))
    g0 = P.ler(m.f, a.GlobalId)
    sem_passo(m, a, tipo=ta.GlobalId)
    antes, depois = um_passo(m, a, tipo=tb.GlobalId, altura=3.0)  # dois pedidos, um passo
    g = P.ler(m.f, a.GlobalId)
    igual(g, g0._replace(tipo=tb.GlobalId, espessura=0.25, altura=3.0))
    confere_caixa(w=a, g=g, zn=ZN)
    assert tipo(m.f, a) == tb and tipo(m.f, b) == ta and tipo(m.f, c) == tb
    assert usage(a).OffsetFromReferenceLine == pytest.approx(0.0, abs=1e-9 * m.k)
    rels = m.f.by_type("IfcRelDefinesByType")
    assert sorted(r.RelatingType.Name for r in rels) == ["Parede 15 cm", "Parede 25 cm"], "1 relação por tipo"
    valido(m.f)
    ida_e_volta(m, antes, depois)
    um_passo(m, b, tipo=tb.GlobalId)  # o tipo antigo fica sem parede: a relação vazia sai
    assert [r.RelatingType for r in m.f.by_type("IfcRelDefinesByType")] == [tb] and all(r.RelatedObjects for r in m.f.by_type("IfcRelDefinesByType"))
    confere_caixa(b, P.ler(m.f, b.GlobalId), ZN)
    assert P.ler(m.f, b.GlobalId).espessura == pytest.approx(0.25)
    valido(m.f)


def _travada(m, w):  # vão na parede (R8): travada / abertura
    from test_f2_s04_c3a_oraculo import _outros
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        _outros(m, w, m.k, "abertura")
    assert _pa().reconhecer_editavel(m.f, w.GlobalId) == ("travada", "abertura")


def _duas_camadas(m):
    from test_f2_s04_c3a_oraculo import raiz
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        mat = f.by_type("IfcMaterial")[0]
        t = raiz(f, "IfcWallType", Name="Dupla", PredefinedType="NOTDEFINED")
        ls = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(mat, 0.1 * m.k), f.createIfcMaterialLayer(mat, 0.05 * m.k)], "Dupla")
        raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[t], RelatingMaterial=ls)
    return t.GlobalId


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_recusas_e_sem_mudanca(novo, esquema, unidade):
    P, m = _pa(), abrir(novo, esquema, unidade)
    w, wt = parede(m, linha="direita"), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    _travada(m, wt)
    tb = P.criar_tipo(m.s, m.h, "Parede 25 cm", 0.25, "Alvenaria")
    n = nivel(m.f, "Térreo").GlobalId  # tipo com camadas passou a valer na S04b
    pedidos = [(w, dict(altura=x)) for x in (NAN, INF, -INF, 0, 0.0, -1.0, 100.5, True, "3")]
    pedidos += [(w, dict(linha=x)) for x in ("meio", "", "Eixo", 1, ("eixo",))]
    pedidos += [(w, dict(inverter=x)) for x in ("sim", 1, 1.0)]
    pedidos += [(w, dict(tipo=x)) for x in ("0" * 22, n, w.GlobalId, 5, "")]
    pedidos += [(wt, dict(altura=3.0)), (wt, dict(linha="eixo")), (wt, dict(inverter=True)), (wt, dict(tipo=tb))]
    pedidos += [(g, dict(altura=3.0)) for g in ("0" * 22, n, None, 5, tb)]
    antes, passos = m.foto(), len(m.h._lh)
    for alvo, kw in pedidos:
        with pytest.raises(P.ParedeInvalida):
            P.mudar(m.s, m.h, getattr(alvo, "GlobalId", alvo), **kw)
        intacto(m, antes, passos)
    for kw in ({}, dict(altura=2.8), dict(linha="direita"), dict(tipo=tipo(m.f, w).GlobalId), dict(inverter=False),
               dict(altura=2.8, linha="direita")):
        sem_passo(m, w, **kw)
