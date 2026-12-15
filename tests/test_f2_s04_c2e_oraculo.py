# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C2e: rodada 4 do C2, item 1 da revisão Opus (lote REV4a): usage COMPARTILHADO.
Ajudantes: c2a, c2b, c2c, c2d. API sem mudança (editar_tipo; Resumo quando há passo).
  C2e-1. Um só IfcMaterialLayerSetUsage (que aponta o layer set de A) é o material da parede a (tipo A) e da parede b
      (sem tipo), no mesmo IfcRelAssociatesMaterial (RelatedObjects=[a, b]) ou em duas relações. editar_tipo(A, ...):
      b fica igual (mesmo usage, que segue no layer set antigo, mesma camada, espessura e material, editável); a parede a
      passa a OUTRO usage (cópia), no layer set novo de A, e segue editável. Vale para espessura, só material e o caminho
      com travadas (continuar_travadas=True).
  C2e-2 (guarda). Usage compartilhado só por paredes de A (com o layer set dividido por outro objeto): o usage é
      redirecionado no lugar (mesmo objeto, layer set novo); as paredes de A seguem editáveis.
Hoje falha: o laço do ramo `dividido` faz `u.ForLayerSet = nls` no usage compartilhado e b muda junto (espessura nova:
b vira travada/material; só material: b troca de material sem aviso). O caminho com travadas já não mexe no usage (guarda)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, camada, tipo, usage
from test_f2_s04_c2a_oraculo import ESQ, _travada, abrir, igual, parede, valido
from test_f2_s04_c2b_oraculo import editar, passo
from test_f2_s04_c2c_oraculo import CASOS
from test_f2_s04_c2d_oraculo import _fora
from test_f2_s04_c3a_oraculo import raiz


def _partilha(m, a, b, forma, sem_tipo=True):  # b passa a usar o MESMO usage de a
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
        for r in [r for r in f.by_type("IfcRelDefinesByType") if sem_tipo and b in r.RelatedObjects]:
            if len(r.RelatedObjects) > 1:
                r.RelatedObjects = [x for x in r.RelatedObjects if x != b]
            else:
                f.remove(r)
        for r in [r for r in b.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]:
            if len(r.RelatedObjects) > 1:
                r.RelatedObjects = [x for x in r.RelatedObjects if x != b]
            else:
                u0 = r.RelatingMaterial
                f.remove(r)
                if u0.is_a("IfcMaterialLayerSetUsage") and not f.get_inverse(u0):
                    f.remove(u0)
        ra = [r for r in a.HasAssociations if r.is_a("IfcRelAssociatesMaterial")][0]
        if forma == "um_rel":
            ra.RelatedObjects = (*ra.RelatedObjects, b)
        else:
            raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[b], RelatingMaterial=ra.RelatingMaterial)
    assert usage(b) == usage(a)
    valido(f)


@pytest.mark.parametrize("caso", list(CASOS))
@pytest.mark.parametrize("forma", ["um_rel", "dois_rels"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_usage_compartilhado_com_parede_sem_tipo(novo, esquema, unidade, forma, caso):
    P, m = _pa(), abrir(novo, esquema, unidade)
    esp, mat, trav = CASOS[caso]
    a = parede(m, linha="direita")
    ta = tipo(m.f, a)
    ls0, ly0 = camada(ta)
    b = parede(m, p1=(0.0, 5.0), p2=(4.0, 5.0), linha="direita")  # mesma linha: o usage serve às duas
    _partilha(m, a, b, forma)
    assert P.reconhecer_editavel(m.f, b.GlobalId) == ("editavel", None)
    if trav:
        _travada(m, parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0)))
    ub, ga, gb = usage(b), P.ler(m.f, a.GlobalId), P.ler(m.f, b.GlobalId)
    vb = (ly0.LayerThickness, ly0.Material.Name, ls0.MaterialLayers)
    passo(m, "Editar tipo de parede", lambda: editar(m, ta, "Novo A", esp, mat, continuar_travadas=trav))
    assert usage(b) == ub and ub.ForLayerSet == ls0, "o usage de b mudou de layer set junto com A"
    assert (ly0.LayerThickness, ly0.Material.Name, ls0.MaterialLayers) == vb, "a camada de b mudou"
    assert P.reconhecer_editavel(m.f, b.GlobalId) == ("editavel", None), "a parede sem tipo virou travada"
    igual(P.ler(m.f, b.GlobalId), gb)
    ls, ly = camada(ta)
    assert ls != ls0 and ly.LayerThickness == pytest.approx(esp * m.k) and ly.Material.Name == mat
    assert usage(a) != ub and usage(a).ForLayerSet == ls, "a parede de A ganha o seu usage, no layer set novo"
    assert P.reconhecer_editavel(m.f, a.GlobalId) == ("editavel", None)
    igual(P.ler(m.f, a.GlobalId), ga._replace(espessura=esp))
    valido(m.f)


@pytest.mark.parametrize("forma", ["um_rel", "dois_rels"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_usage_so_de_paredes_de_A_redireciona_no_lugar(novo, esquema, unidade, forma):  # guarda
    P, m = _pa(), abrir(novo, esquema, unidade)
    esp, mat, _t = CASOS["material"]
    a1 = parede(m, linha="direita")
    a2 = parede(m, p1=(0.0, 5.0), p2=(4.0, 5.0), linha="direita")
    ta = tipo(m.f, a1)
    assert tipo(m.f, a2) == ta
    assert all(P.reconhecer_editavel(m.f, w.GlobalId) == ("editavel", None) for w in (a1, a2))
    ls0, _ly0 = camada(ta)
    _partilha(m, a1, a2, forma, sem_tipo=False)
    _fora(m, ls0, "proxy")  # outro objeto no layer set de A: A precisa dividir
    u0 = usage(a1)
    passo(m, "Editar tipo de parede", lambda: editar(m, ta, "Novo A", esp, mat))
    ls, _ly = camada(ta)
    assert ls != ls0
    for w in (a1, a2):
        assert usage(w) == u0, "usage só de paredes de A: redireciona no lugar, sem cópia"
        assert P.reconhecer_editavel(m.f, w.GlobalId) == ("editavel", None)
    assert u0.ForLayerSet == ls
    valido(m.f)
