# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C2d: rodada 3 do C2, item 1 da revisão Opus (lote REV3a): resto do layer set compartilhado.
Ajudantes: c2a, c2b, c2c. API sem mudança (editar_tipo; Resumo quando há passo).
  C2d-1. editar_tipo(A, ...) quando um IfcMaterialLayerSetUsage que aponta o layer set de A está ligado (por
      IfcRelAssociatesMaterial) a objeto que NÃO é parede do tipo A: parede sem tipo (caso real de arquivo importado)
      ou outro objeto (IfcBuildingElementProxy). A passa a um layer set próprio (relação só com A); o objeto de fora,
      o usage dele, o layer set antigo e a camada antiga ficam como estavam (mesma espessura, material e nome);
      a parede sem tipo continua editável e igual. As paredes de A apontam o layer set novo e seguem editáveis.
      Vale para espessura, só material e o caminho com travadas (continuar_travadas=True).
  C2d-2 (guarda). Layer set usado só pelas paredes de A (várias): edita no lugar, mesmo layer set e mesma camada.
Hoje falha: `dividido` só olha IfcRelAssociatesMaterial que apontam o layer set; edita no lugar e a parede sem tipo
vira travada/material (ou troca de material sem aviso); o proxy muda junto. O caminho com travadas já divide (guarda)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (novo = fixture)
from test_f2_s04_c1_oraculo import _pa, camada, tipo, usage
from test_f2_s04_c2a_oraculo import ESQ, _travada, abrir, igual, parede, valido
from test_f2_s04_c2b_oraculo import editar, passo
from test_f2_s04_c2c_oraculo import CASOS, _dono
from test_f2_s04_c3a_oraculo import raiz

DONOS = ["sem_tipo", "proxy"]


def _fora(m, ls, dono):  # objeto que não é parede de A, com usage que aponta o layer set de A
    P, f = _pa(), m.f
    if dono == "sem_tipo":
        b = parede(m, p1=(0.0, 5.0), p2=(4.0, 5.0), linha="esquerda")  # nasce no tipo A; perde o tipo (edição externa)
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
            for r in [r for r in f.by_type("IfcRelDefinesByType") if b in r.RelatedObjects]:
                if len(r.RelatedObjects) > 1:
                    r.RelatedObjects = [x for x in r.RelatedObjects if x != b]
                else:
                    f.remove(r)
        assert not [r for r in f.by_type("IfcRelDefinesByType") if b in r.RelatedObjects]
        assert P.reconhecer_editavel(f, b.GlobalId) == ("editavel", None)
    else:
        with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar caso"):
            b = raiz(f, "IfcBuildingElementProxy", Name="Peça")
            u = f.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=ls, LayerSetDirection="AXIS2",
                                DirectionSense="POSITIVE", OffsetFromReferenceLine=0.0)
            raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[b], RelatingMaterial=u)
    assert usage(b).ForLayerSet == ls
    return b


@pytest.mark.parametrize("caso", list(CASOS))
@pytest.mark.parametrize("dono", DONOS)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_usage_fora_do_tipo_divide(novo, esquema, unidade, dono, caso):
    P, m = _pa(), abrir(novo, esquema, unidade)
    esp, mat, trav = CASOS[caso]
    a = parede(m, linha="direita")
    ta = tipo(m.f, a)
    ls0, ly0 = camada(ta)
    b = _fora(m, ls0, dono)
    if trav:
        _travada(m, parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0)))
    ub, fb, ga = usage(b), (b.ObjectPlacement, b.Representation), P.ler(m.f, a.GlobalId)
    gb = P.ler(m.f, b.GlobalId) if dono == "sem_tipo" else None
    vb = (ly0.LayerThickness, ly0.Material.Name, ly0.Material, ls0.LayerSetName, ls0.MaterialLayers)
    passo(m, "Editar tipo de parede", lambda: editar(m, ta, "Novo A", esp, mat, continuar_travadas=trav))
    assert usage(b) == ub and ub.ForLayerSet == ls0, "o usage de fora continua no layer set antigo"
    assert (ly0.LayerThickness, ly0.Material.Name, ly0.Material, ls0.LayerSetName, ls0.MaterialLayers) == vb, \
        "editar A mudou a camada usada por quem não é parede de A"
    assert (b.ObjectPlacement, b.Representation) == fb
    if gb is not None:
        assert P.reconhecer_editavel(m.f, b.GlobalId) == ("editavel", None), "a parede sem tipo virou travada"
        igual(P.ler(m.f, b.GlobalId), gb)
    ls, ly = camada(ta)
    assert ls != ls0 and _dono(m, ls) == [ta.GlobalId], "A ganha layer set e relação próprios"
    assert ly.LayerThickness == pytest.approx(esp * m.k) and ly.Material.Name == mat and ta.Name == "Novo A"
    assert usage(a).ForLayerSet == ls and P.reconhecer_editavel(m.f, a.GlobalId) == ("editavel", None)
    igual(P.ler(m.f, a.GlobalId), ga._replace(espessura=esp))
    valido(m.f)


@pytest.mark.parametrize("caso", ["espessura", "material"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_varias_paredes_de_A_edita_no_lugar(novo, esquema, unidade, caso):  # guarda: paredes de A não dividem
    P, m = _pa(), abrir(novo, esquema, unidade)
    esp, mat, _t = CASOS[caso]
    ws = [parede(m, linha="direita"), parede(m, p1=(0.0, 5.0), p2=(4.0, 5.0)), parede(m, p1=(0.0, 9.0), p2=(4.0, 9.0))]
    ta = tipo(m.f, ws[0])
    assert all(tipo(m.f, w) == ta for w in ws)
    ls0, ly0 = camada(ta)
    passo(m, "Editar tipo de parede", lambda: editar(m, ta, "Novo A", esp, mat))
    assert camada(ta) == (ls0, ly0), "layer set só das paredes de A: edita no lugar"
    assert ly0.LayerThickness == pytest.approx(esp * m.k) and ly0.Material.Name == mat
    for w in ws:
        assert usage(w).ForLayerSet == ls0 and P.reconhecer_editavel(m.f, w.GlobalId) == ("editavel", None)
