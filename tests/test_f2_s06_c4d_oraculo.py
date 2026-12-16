# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S06-C4 parte d (tipo T que divide material com um tipo B de fora; lição S04-C2c/REV6). API: docstring de c4a.
Montagens: IFC4 "conjunto" (B associa o mesmo IfcMaterialProfileSet de T por relação própria), "relacao" (B entra na mesma
  IfcRelAssociatesMaterial de T), "perfil" (B tem conjunto próprio cujo IfcMaterialProfile usa o MESMO perfil de T), "usage"
  (conjunto dividido e a peça de B usa o MESMO IfcMaterialProfileSetUsage de uma peça de T); IFC2X3 "pset" (B lista o mesmo
  OBIM_Secao de T) e "relacao". B tem 1 peça (criada com tipo=B, mesma seção).
Exigido ao editar T (seção, só material, ou seção com travada e continuar_travadas=True): B, a seção e o material de B
  (listar_tipos_*), a peça de B (vértices, ler_*, editável) e o Usage dela ficam como estavam; T fica com o pedido e as peças
  editáveis de T com a seção nova; Desfazer/Refazer exatos; validate 0 erros."""
import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s06_c1a_oraculo import _es, _sem_edit_placement, _verts, geop, geov, valido  # noqa: F401
from test_f2_s06_c2a_oraculo import raiz
from test_f2_s06_c4a_oraculo import ROT, abrir, caixa, ida_e_volta, igual, ler, listado, mats, passo, tipo_de
from test_f2_s06_c4b_oraculo import _travar, rec

MODOS = [("conjunto", "IFC4", "MILLIMETRE"), ("relacao", "IFC4", "METRE"), ("perfil", "IFC4", "MILLIMETRE"), ("usage", "IFC4", "METRE"),
         ("pset", "IFC2X3", "MILLIMETRE"), ("relacao", "IFC2X3", "METRE")]
PEDIDOS = {"secao": dict(largura=0.30), "material": dict(material="Aço", nome="T2"), "travada": dict(largura=0.30, continuar_travadas=True)}


def _b(m, cls, T, modo):  # tipo B de fora que divide algo de T
    f, tp = m.f, m.f.by_guid(T)
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        b = raiz(f, "IfcBeamType" if cls == "viga" else "IfcColumnType", Name="B", PredefinedType="NOTDEFINED")
        [rel] = [r for r in tp.HasAssociations if r.is_a("IfcRelAssociatesMaterial")]
        if modo == "relacao":
            rel.RelatedObjects = (*rel.RelatedObjects, b)
            if f.schema == "IFC2X3":  # B com OBIM_Secao próprio (só a relação é dividida)
                b.HasPropertySets = [raiz(f, "IfcPropertySet", Name="OBIM_Secao", HasProperties=[
                    f.createIfcPropertySingleValue(q.Name, None, q.NominalValue, None) for q in tp.HasPropertySets[0].HasProperties])]
        elif modo in ("conjunto", "usage"):
            raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[b], RelatingMaterial=rel.RelatingMaterial)
        elif modo == "perfil":
            mp = rel.RelatingMaterial.MaterialProfiles[0]
            mps = f.createIfcMaterialProfileSet("B", None, [f.createIfcMaterialProfile("B", None, mp.Material, mp.Profile, None, None)], None)
            raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[b], RelatingMaterial=mps)
        else:  # pset (IFC2X3)
            raiz(f, "IfcRelAssociatesMaterial", RelatedObjects=[b], RelatingMaterial=rel.RelatingMaterial)
            b.HasPropertySets = list(tp.HasPropertySets)
    return b.GlobalId


def _dividir_usage(m, pt, pb):  # a peça de B passa a usar o Usage da peça de T
    f = m.f
    with m.s.escrever() as esc, m.h.transacao(esc, rotulo="montar"):
        [ut] = mats(f.by_guid(pt))
        for r in [r for r in f.by_guid(pb).HasAssociations if r.is_a("IfcRelAssociatesMaterial")]:
            velho, r.RelatingMaterial = r.RelatingMaterial, ut
            f.remove(velho)


@pytest.mark.parametrize("pedido", list(PEDIDOS))
@pytest.mark.parametrize("cls", ["pilar", "viga"])
@pytest.mark.parametrize("modo,esquema,unidade", MODOS)
def test_material_dividido_com_outro_tipo(novo, modo, esquema, unidade, cls, pedido):
    E, m = _es(), abrir(novo, esquema, unidade)
    f = m.f
    if cls == "viga":
        T, fn = E.criar_tipo_viga(m.s, m.h, "T", 0.20, 0.40, "Concreto"), E.editar_tipo_viga
        mk = lambda y, tp: E.criar_viga(m.s, m.h, geov(m, "Térreo", p1=(0., y), p2=(4., y), tipo=tp))  # noqa: E731
    else:
        T, fn = E.criar_tipo_pilar(m.s, m.h, "T", "retangular", "Concreto", largura=0.25, profundidade=0.40), E.editar_tipo_pilar
        mk = lambda y, tp: E.criar_pilar(m.s, m.h, geop(m, "Térreo", ponto=(0., y), tipo=tp))  # noqa: E731
    ts = [mk(0., T), mk(3., T)]
    B = _b(m, cls, T, modo)
    pb = mk(6., B)
    if modo == "usage":
        _dividir_usage(m, ts[0], pb)
    if pedido == "travada":
        _travar(m, ts[1])
    assert rec(f, pb) == ("editavel", None) and listado(m, cls, B).editavel, "montagem"
    b0, gb, vb, ub = listado(m, cls, B), ler(f, pb), _verts(f.by_guid(pb)), [(u, u.ForProfileSet) for u in mats(f.by_guid(pb)) if u.is_a("IfcMaterialProfileSetUsage")]
    t0, g0 = listado(m, cls, T), ler(f, ts[0])
    kw = PEDIDOS[pedido]
    antes, depois, _ = passo(m, fn, T, ROT[cls], **kw)
    assert listado(m, cls, B) == b0, "o tipo B mudou junto"
    assert rec(f, pb) == ("editavel", None) and tipo_de(f, f.by_guid(pb)).GlobalId == B
    igual(ler(f, pb), gb)
    assert numpy.allclose(_verts(f.by_guid(pb)), vb, atol=1e-6), "a peça de B mudou de forma"
    assert [(u, u.ForProfileSet) for u in mats(f.by_guid(pb)) if u.is_a("IfcMaterialProfileSetUsage")] == ub, "Usage da peça de B mudou"
    sec = {k: v for k, v in kw.items() if k in ("largura",)}
    assert listado(m, cls, T) == t0._replace(**sec, **({"material": "Aço", "nome": "T2"} if pedido == "material" else {}))
    g1 = g0._replace(**sec)
    igual(ler(f, ts[0]), g1)
    caixa(m, f.by_guid(ts[0]), g1)
    if esquema == "IFC4":
        [mt] = mats(f.by_guid(T))
        assert [u.ForProfileSet for u in mats(f.by_guid(ts[0]))] == [mt], "Usage da peça de T não segue T"
    ida_e_volta(m, antes, depois)
    valido(f)
