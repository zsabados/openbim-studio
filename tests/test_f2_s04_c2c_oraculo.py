# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C2c (Opus; só o Opus edita): rodada 2 do C2, defeitos 1 e 2 da revisão Opus (lote REV2, seção C2).
Ajudantes: c2a e c2b. Hoje falham: test_mudar_tipo_fora_da_faixa (aceita o tipo; a parede fica travada/perfil) e
test_layer_set_compartilhado (o tipo B muda junto; hoje já cai antes, no retorno None do `mudar` da montagem). A guarda
test_layer_set_proprio_edita_no_lugar só cai hoje pelo retorno (passo sem Resumo, contrato alinhado no c2a/c2b).
API (sem mudança de assinatura; retorno alinhado no c2a/c2b: Resumo quando há passo, None quando não há):
  mudar(..., tipo=T): T de 1 camada com espessura fora de [0,01; 2,00] m (o limite de criar/criar_tipo, sem a tolerância
      de 0,5 mm do reconhecer: é espessura NOVA) = ParedeInvalida ANTES da transação: nada muda, sem passo, histórico ok.
      Dentro da faixa (bordas 0,01 e 2,00 inclusive): troca normal, e a parede continua editável.
  editar_tipo(A, ...): se o layer set de A (ou a IfcRelAssociatesMaterial de A) é usado por outro tipo B, A passa a um
      layer set próprio (e relação própria, só com A); B, a camada de B e as paredes de B ficam como estavam (mesma forma,
      mesmo usage, editáveis). As paredes de A apontam o layer set novo de A. Vale também só para nome/material e no
      caminho com travadas (continuar_travadas=True). Layer set só de A: edita no lugar (mesmo layer set e mesma camada)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, camada, tipo, usage
from test_f2_s04_c2a_oraculo import ESQ, _travada, abrir, igual, intacto, parede, um_passo, valido
from test_f2_s04_c2b_oraculo import editar, passo
from test_f2_s04_c3a_oraculo import raiz


def _tipo(m, esp, nome="Manta"):  # IfcWallType de 1 camada vindo de fora (espessura livre, em m)
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        t = raiz(f, "IfcWallType", Name=nome, PredefinedType="NOTDEFINED")
        ls = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(f.createIfcMaterial(nome), esp * m.k)], nome)
        raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[t], RelatingMaterial=ls)
    return t


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_mudar_tipo_fora_da_faixa(novo, esquema, unidade, monkeypatch):
    P, m = _pa(), abrir(novo, esquema, unidade)
    w = parede(m, linha="direita")
    t0, g0 = tipo(m.f, w), P.ler(m.f, w.GlobalId)
    ruins = [_tipo(m, e, f"Fora {i}") for i, e in enumerate((0.005, 0.0097, 2.0004, 3.0))]
    antes, n = m.foto(), len(m.h._lh)

    def _nao_abre(*a, **kw):
        raise AssertionError("recusa da faixa tem de vir ANTES da transação")
    with monkeypatch.context() as mp:
        mp.setattr(m.h, "transacao", _nao_abre)
        for t in ruins:
            with pytest.raises(P.ParedeInvalida):
                P.mudar(m.s, m.h, w.GlobalId, tipo=t.GlobalId)
            with pytest.raises(P.ParedeInvalida):  # junto com outro pedido: nada do pedido entra
                P.mudar(m.s, m.h, w.GlobalId, tipo=t.GlobalId, altura=3.0)
    intacto(m, antes, n)
    assert tipo(m.f, w) == t0 and P.reconhecer_editavel(m.f, w.GlobalId) == ("editavel", None)
    for i, e in enumerate((0.01, 2.0, 0.25)):  # bordas inclusive
        t = _tipo(m, e, f"Dentro {i}")
        um_passo(m, w, tipo=t.GlobalId)
        assert tipo(m.f, w) == t and P.reconhecer_editavel(m.f, w.GlobalId) == ("editavel", None)
        igual(P.ler(m.f, w.GlobalId), g0._replace(tipo=t.GlobalId, espessura=e))
        um_passo(m, w, tipo=t0.GlobalId)  # e volta
        igual(P.ler(m.f, w.GlobalId), g0)
    valido(m.f)


def _divide(m, ta, modo):  # tipo B de fora que usa o layer set de A (relação própria) ou a mesma relação de A
    f, ls = m.f, camada(ta)[0]
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        tb = raiz(f, "IfcWallType", Name="B", PredefinedType="NOTDEFINED")
        if modo == "layer_set":
            raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[tb], RelatingMaterial=ls)
        else:
            [r] = [r for r in ta.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
            r.RelatedObjects = (*r.RelatedObjects, tb)
    return tb


def _dono(m, ls):  # objetos que apontam o layer set por IfcRelAssociatesMaterial
    return sorted(o.GlobalId for r in m.f.get_inverse(ls) if r.is_a("IfcRelAssociatesMaterial") for o in r.RelatedObjects)


CASOS = {"espessura": (0.25, "Alvenaria", False), "material": (0.15, "Concreto", False), "travadas": (0.25, "Concreto", True)}


@pytest.mark.parametrize("caso", list(CASOS))
@pytest.mark.parametrize("modo", ["layer_set", "relacao"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_layer_set_compartilhado(novo, esquema, unidade, modo, caso):
    P, m = _pa(), abrir(novo, esquema, unidade)
    esp, mat, trav = CASOS[caso]
    a = parede(m, linha="direita")
    ta = tipo(m.f, a)
    ls0, ly0 = camada(ta)
    b = parede(m, p1=(0.0, 5.0), p2=(4.0, 5.0), linha="esquerda")  # antes de B existir: nasce no tipo A
    tb = _divide(m, ta, modo)
    um_passo(m, b, tipo=tb.GlobalId)
    assert usage(b).ForLayerSet == ls0 and P.reconhecer_editavel(m.f, b.GlobalId) == ("editavel", None)
    if trav:
        _travada(m, parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0)))
    gb, fb, ga = P.ler(m.f, b.GlobalId), (b.ObjectPlacement, b.Representation, usage(b)), P.ler(m.f, a.GlobalId)
    vb = (ly0.LayerThickness, ly0.Material.Name, ly0.Material, ls0.LayerSetName)
    passo(m, "Editar tipo de parede", lambda: editar(m, ta, "Novo A", esp, mat, continuar_travadas=trav))
    assert camada(tb) == (ls0, ly0), "B ficou com o layer set e a camada dele"
    assert (ly0.LayerThickness, ly0.Material.Name, ly0.Material, ls0.LayerSetName) == vb, "editar A mudou a camada de B"
    assert (b.ObjectPlacement, b.Representation, usage(b)) == fb and usage(b).ForLayerSet == ls0
    assert P.reconhecer_editavel(m.f, b.GlobalId) == ("editavel", None), "a parede de B virou travada"
    igual(P.ler(m.f, b.GlobalId), gb)
    ls, ly = camada(ta)
    assert ls != ls0 and _dono(m, ls) == [ta.GlobalId], "A ganha layer set e relação próprios"
    assert ta.GlobalId not in _dono(m, ls0) and tb.GlobalId in _dono(m, ls0)
    assert ly.LayerThickness == pytest.approx(esp * m.k) and ly.Material.Name == mat and ta.Name == "Novo A"
    assert usage(a).ForLayerSet == ls and P.reconhecer_editavel(m.f, a.GlobalId) == ("editavel", None)
    igual(P.ler(m.f, a.GlobalId), ga._replace(espessura=esp))
    valido(m.f)


@pytest.mark.parametrize("caso", ["espessura", "material"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_layer_set_proprio_edita_no_lugar(novo, esquema, unidade, caso):  # guarda: hoje só cai pelo retorno (Resumo)
    P, m = _pa(), abrir(novo, esquema, unidade)
    esp, mat, _t = CASOS[caso]
    a = parede(m, linha="direita")
    ta = tipo(m.f, a)
    ls0, ly0 = camada(ta)
    passo(m, "Editar tipo de parede", lambda: editar(m, ta, "Novo A", esp, mat))
    assert camada(ta) == (ls0, ly0), "layer set só de A: edita no lugar"
    assert ly0.LayerThickness == pytest.approx(esp * m.k) and ly0.Material.Name == mat and usage(a).ForLayerSet == ls0
    assert P.reconhecer_editavel(m.f, a.GlobalId) == ("editavel", None)
