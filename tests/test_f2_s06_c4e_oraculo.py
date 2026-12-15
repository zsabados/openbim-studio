# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C4 parte e (REV9 médios 1 e 2; spec F2-S06 §5, §7). Hoje falha só por esses dois defeitos.
1. IFC4: peça ligada direto ao IfcMaterialProfileSet do tipo, sem Usage, em duas montagens: relação de material própria da
   peça ("propria") ou a peça dentro da mesma IfcRelAssociatesMaterial do tipo ("mesma_rel"). Exigido de editar_tipo_*:
   - seção nova: a peça acompanha o tipo (segue editável, o material dela é o mesmo do tipo, corpo = seção nova; pilar
     mantém centro/base/altura/rotação, viga mantém o topo). Peça de outro tipo fica igual.
   - com travada e continuar_travadas=True: a travada vai para a cópia (material = o da cópia, mesmo reconhecimento,
     vértices iguais); a editável ao lado acompanha o tipo.
   - só nome/material: a peça acompanha o tipo (material dela = o do tipo, com o material novo), vértices iguais.
   Hoje: depois da seção a peça é lida como travada "material" e fica no conjunto velho; só material: fica no velho.
2. Peça editável com IfcShapeAspect no corpo (aspecto com IfcShapeRepresentation própria; IFC4 mm e IFC2X3 m), regravada
   por editar_tipo_* (seção nova) ou por mudar_pilar(altura)/mudar_viga(deslocamento) do C3: nenhum IfcProductDefinitionShape
   (PDS) sem produto nem aspecto preso a ele, nada órfão a mais, validate(express_rules) 0 erros, 1 passo, Desfazer/Refazer
   exatos. PDS com aspecto dividido com outra peça que não é regravada: a outra fica igual (mesmo PDS, ler, Psets, vértices)
   e o aspecto fica; se a outra é do mesmo tipo (viga), as duas ganham corpo novo e nada fica pendurado.
   Hoje: sobra o PDS velho sem produto (ShapeOfProduct vazio).
Escolha mínima (não fixada): aspecto de PDS só da peça pode sair junto ou passar ao corpo novo; só o efeito acima conta."""
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _verts, valido
from test_f2_s06_c2a_oraculo import raiz
from test_f2_s06_c4a_oraculo import ROT, abrir, caixa, cena, ida_e_volta, igual, ler, mats, passo, tipo_de
from test_f2_s06_c4b_oraculo import _travar, rec
from test_f2_s06_c5b_oraculo import abrir as abrir_c5, estado
from test_f2_s06_c5c_oraculo import _montar, pendurados

KW = {"pilar": dict(largura=0.35), "viga": dict(altura=0.60)}
EDIT = ("editavel", None)


def _direto(m, T, gs, modo):  # tira o Usage das peças e liga cada uma direto ao IfcMaterialProfileSet de T
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        [rt] = [r for r in f.by_guid(T).HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        for g in gs:
            x = f.by_guid(g)
            for r in [r for r in x.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]:
                u = r.RelatingMaterial
                f.remove(r)
                f.remove(u)
            if modo == "propria":
                raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[x], RelatingMaterial=rt.RelatingMaterial)
            else:
                rt.RelatedObjects = (*rt.RelatedObjects, x)
    for g in gs:
        assert rec(f, g) == EDIT and mats(f.by_guid(g)) == [rt.RelatingMaterial], "montagem"
    valido(f)
    return rt.RelatingMaterial


def _segue_tipo(m, T, g, g0=None, v0=None):  # peça editável com o mesmo material do tipo
    f = m.f
    [st] = mats(f.by_guid(T))
    assert st.is_a("IfcMaterialProfileSet")
    assert rec(f, g) == EDIT, "peça editável ficou travada depois de editar o tipo"
    assert mats(f.by_guid(g)) == [st], "a peça ficou no material/seção velho do tipo"
    if g0 is not None:
        igual(ler(f, g), g0)
        caixa(m, f.by_guid(g), g0)
    if v0 is not None:
        assert numpy.allclose(_verts(f.by_guid(g)), v0, atol=1e-6), "forma mudou"
    return st


@pytest.mark.parametrize("modo", ["propria", "mesma_rel"])
@pytest.mark.parametrize("cls", ["pilar", "viga"])
@pytest.mark.parametrize("unidade", ["MILLIMETRE", "METRE"])
def test_1_direto_secao(novo, unidade, cls, modo):
    m = abrir(novo, "IFC4", unidade)
    fn, T, B, ps = cena(m, cls)
    velho = _direto(m, T, ps[:2], modo)
    g0 = {g: ler(m.f, g) for g in ps}
    vb = _verts(m.f.by_guid(ps[2]))
    antes, depois, r = passo(m, fn, T, ROT[cls], **KW[cls])
    assert set(ps[:2]) <= set(r.alterados)
    for g in ps[:2]:
        assert _segue_tipo(m, T, g, g0[g]._replace(**KW[cls])) != velho
    igual(ler(m.f, ps[2]), g0[ps[2]])
    assert numpy.allclose(_verts(m.f.by_guid(ps[2])), vb, atol=1e-6), "peça de outro tipo mudou"
    valido(m.f)
    ida_e_volta(m, antes, depois)


@pytest.mark.parametrize("modo", ["propria", "mesma_rel"])
@pytest.mark.parametrize("pedido", ["travada", "material"])
@pytest.mark.parametrize("cls", ["pilar", "viga"])
def test_1b_direto_travada_e_material(novo, cls, pedido, modo):
    m = abrir(novo, "IFC4", "MILLIMETRE")
    fn, T, B, ps = cena(m, cls)
    f = m.f
    _direto(m, T, ps[:2], modo)
    ed, tr = ps[0], ps[1]
    if pedido == "travada":
        _travar(m, tr)
        kw = dict(KW[cls], continuar_travadas=True)
    else:
        kw = dict(nome="T2", material="Aço")
    r0, g0 = rec(f, tr), ler(f, ed)
    v0 = {g: _verts(f.by_guid(g)) for g in ps[:2]}
    antes, depois, _ = passo(m, fn, T, ROT[cls], **kw)
    if pedido == "travada":
        st = _segue_tipo(m, T, ed, g0._replace(**KW[cls]))
        cp = tipo_de(f, f.by_guid(tr))
        assert cp.GlobalId not in (T, B), "travada não foi para a cópia"
        assert mats(f.by_guid(tr)) == mats(cp) and mats(cp) != [st], "travada não ficou com o material da cópia"
        assert rec(f, tr) == r0 and numpy.allclose(_verts(f.by_guid(tr)), v0[tr], atol=1e-6), "travada mudou"
    else:
        for g in ps[:2]:
            st = _segue_tipo(m, T, g, v0=v0[g])
        assert [p.Material.Name for p in st.MaterialProfiles] == ["Aço"]
    valido(f)
    ida_e_volta(m, antes, depois)


PECA = {"pilar": ("a", "b", "editar_tipo_pilar", "mudar_pilar", dict(altura=2.0)),
        "viga": ("v1", "v2", "editar_tipo_viga", "mudar_viga", dict(deslocamento=0.05))}


@pytest.mark.parametrize("dividir", [False, True], ids=["so_dela", "dividido"])
@pytest.mark.parametrize("op", ["editar_tipo", "mudar"])
@pytest.mark.parametrize("cls", ["pilar", "viga"])
@pytest.mark.parametrize("esquema,unidade", [("IFC4", "MILLIMETRE"), ("IFC2X3", "METRE")])
def test_2_aspecto_no_corpo(novo, esquema, unidade, cls, op, dividir):
    E, (m, gs) = _es(), abrir_c5(novo, esquema, unidade)
    x, y, fn_tipo, fn_mudar, kw_mudar = PECA[cls]
    pds = _montar(m, gs, x, y, True, dividir)
    f, A = m.f, m.f.by_guid(gs[x])
    assert rec(f, gs[x]) == EDIT, "montagem: peça com aspecto deveria ser editável"
    est, n_asp = estado(f, gs[y]), len(f.by_type("IfcShapeAspect"))
    if op == "editar_tipo":
        alvo, fn, rot, kw = tipo_de(f, A).GlobalId, getattr(E, fn_tipo), ROT[cls], KW[cls]
    else:
        alvo, fn, rot, kw = gs[x], getattr(E, fn_mudar), "Editar " + cls, kw_mudar
    antes, depois, _ = passo(m, fn, alvo, rot, **kw)
    assert f.by_guid(gs[x]).Representation != pds, "a peça não ganhou corpo novo"
    assert not pendurados(f), f"ficou PDS sem produto: {pendurados(f)[:3]}"
    if dividir and (op == "mudar" or tipo_de(f, f.by_guid(gs[y])) != tipo_de(f, A)):  # viga v2 é do mesmo tipo: regravada também
        assert f.by_guid(gs[y]).Representation == pds and estado(f, gs[y]) == est, "a outra peça perdeu o corpo dividido"
        assert len(f.by_type("IfcShapeAspect")) == n_asp, "aspecto do corpo dividido sumiu"
    valido(f)
    ida_e_volta(m, antes, depois)
