# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP-F1: cache LRU da planta detalhada, equivalencia O(1) de niveis._mover/atualizacao_3d.afetados,
rodapes.seguir e pisos._seguir filtrados por mexidas."""
import ifcopenshell
import ifcopenshell.api
import ifcopenshell.guid
import ifcopenshell.util.placement as UP
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import edicao as ED, niveis as NV, paredes as PA, pisos as PI, rodapes as RO, vistas_ifc as VI
from openbim_app.transacao import Resumo
from openbim_app.viewport import atualizacao_3d as A3
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_desemp_mover_oraculo import andar, pedir, responder
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import _niveis
from test_f2_s07b_rodape_oraculo import RETO
from test_f2_v2d_c8c_oraculo import (_pastas_isoladas, abrir, atraso_longo, caixa_mundo, com_cena,  # noqa: F401
                                     completo_de, erros, janela8, leve_de, ligar_cena, mover, parede, svg_de)


def _fechar_vista(w, gid):
    idx = w.abas.indice_da_vista(gid)
    assert idx is not None
    assert w.fechar_aba(idx)
    QApplication.processEvents()


def _nova_vista(t, nome):
    pr = t.w.projeto
    with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
        f = tx.ifc
        gid = VI.criar_vista(f, nome, "PLANTA")
        ifcopenshell.api.run("spatial.assign_container", f, products=[f.by_guid(gid)],
                             relating_structure=f.by_guid(t.niveis["Térreo"]))
    v = {"gid": gid, "nome": nome, "tipo": "PLANTA", "escala": None}
    t.vistas[nome] = v
    return v


def test_01_cache_lru_hit_reabrir_e_miss_apos_editar(com_cena, erros):
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    gid = lig.gid
    (p0,) = ger.da_vista(gid)
    responder(t, lig, p0, svg_de(lig), motor_pecas=[])
    assert completo_de(lig, t.A) and not lig.simplificada() and lig._base is not None

    _fechar_vista(w, gid)
    lig2 = abrir(t)
    assert len(ger.da_vista(gid)) == 1, "reabrir na mesma revisao usa o cache em memoria sem chamar gerente"
    assert completo_de(lig2, t.A) and completo_de(lig2, t.B)
    assert not lig2.simplificada() and lig2._base is not None

    mover(t, [t.A], 0.4)
    assert w.aguardar_3d(15.0) and lig2.aguardar(15.0)
    _fechar_vista(w, gid)
    lig3 = abrir(t)
    assert len(ger.da_vista(gid)) == 2, "revisao mudou: cache miss dispara pedido novo"
    assert lig3.simplificada()
    assert erros == []


def test_02_cache_lru_atualizacao_pos_parcial_da_hit_ao_reabrir(atraso_longo, com_cena, erros):
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    gid = lig.gid
    (p0,) = ger.da_vista(gid)
    responder(t, lig, p0, svg_de(lig), motor_pecas=[])

    andar(t, lig, t.A, dx=0.5)
    p1 = pedir(t, lig)
    assert p1.opcoes.get("so_guids") and t.A in p1.opcoes["so_guids"]
    responder(t, lig, p1, svg_de(lig, [t.A]), refeitas=[t.A], motor_pecas=[])
    caixa_a = lig.camada.peca(t.A).caixa

    _fechar_vista(w, gid)
    n_antes = len(ger.da_vista(gid))
    lig2 = abrir(t)
    assert len(ger.da_vista(gid)) == n_antes, "pos-parcial gravado no cache: reabrir da hit sem gerar de novo"
    assert not lig2.simplificada() and lig2._base is not None
    c_a = completo_de(lig2, t.A)
    assert c_a and np.allclose(caixa_mundo(lig2, c_a), caixa_a, atol=1e-6)
    assert completo_de(lig2, t.B)
    assert erros == []


def test_03_cache_lru_limite_4_entradas_e_limpeza_ao_fechar_projeto(com_cena, tmp_path, erros):
    from openbim_app import novo_projeto as NP
    t, lig1, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    nomes = ["Planta Térreo", "Planta Extra 2", "Planta Extra 3", "Planta Extra 4", "Planta Extra 5"]
    for nm in nomes[1:]:
        _nova_vista(t, nm)
    # _nova_vista incrementou a revisao depois da abertura de lig1: o pedido seguinte ja sai na revisao atual
    (p0,) = ger.da_vista(lig1.gid)
    responder(t, lig1, p0, svg_de(lig1), motor_pecas=[])
    p_atual = pedir(t, lig1) if lig1._timer.isActive() or lig1._devendo else p0
    if p_atual is not p0:
        responder(t, lig1, p_atual, svg_de(lig1), motor_pecas=[])
    _fechar_vista(w, lig1.gid)
    # Reabre vista 1 na revisao final para garantir cache na mesma revisao das vistas 2..5
    lig1 = abrir(t, nomes[0])
    if len(ger.da_vista(lig1.gid)) > (1 if p_atual is p0 else 2):
        responder(t, lig1, ger.da_vista(lig1.gid)[-1], svg_de(lig1), motor_pecas=[])
    n_v1 = len(ger.da_vista(lig1.gid))
    _fechar_vista(w, lig1.gid)
    for nm in nomes[1:4]:
        lig = abrir(t, nm)
        (p,) = ger.da_vista(lig.gid)
        responder(t, lig, p, svg_de(lig), motor_pecas=[])
        _fechar_vista(w, lig.gid)
    assert len(w._cache_completo) == 4

    # Reabre vista 1 para torna-la mais recente; assim vista 2 sera a LRU ao entrar vista 5
    lig1_hit = abrir(t, nomes[0])
    assert len(ger.da_vista(lig1_hit.gid)) == n_v1
    _fechar_vista(w, lig1_hit.gid)

    lig5 = abrir(t, nomes[4])
    (p5,) = ger.da_vista(lig5.gid)
    responder(t, lig5, p5, svg_de(lig5), motor_pecas=[])
    _fechar_vista(w, lig5.gid)
    assert len(w._cache_completo) == 4

    # Vista 1 segue em cache (hit); vista 2 foi expulsa (miss)
    abrir(t, nomes[0])
    assert len(ger.da_vista(t.vistas[nomes[0]]["gid"])) == n_v1
    abrir(t, nomes[1])
    assert len(ger.da_vista(t.vistas[nomes[1]]["gid"])) == 2

    # Limpar ao fechar ou trocar projeto
    w._fechar_projeto_atual()
    assert len(w._cache_completo) == 0

    obra2 = tmp_path / "obra2"
    obra2.mkdir()
    casa2 = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra2 / "Casa2.ifc", "pt_BR")
    _abrir_e_esperar(w, casa2)
    assert len(w._cache_completo) == 0
    assert erros == []


def _colocar(f, pai_pl, x, y, z):
    pt = f.createIfcCartesianPoint((float(x), float(y), float(z)))
    return f.createIfcLocalPlacement(pai_pl, f.createIfcAxis2Placement3D(pt))


def _caixa_rep(f):
    ctx = f.by_type("IfcGeometricRepresentationContext")[0]
    rect = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0))), 1.0, 1.0)
    sol = f.createIfcExtrudedAreaSolid(rect, f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0))),
                                       f.createIfcDirection((0.0, 0.0, 1.0)), 1.0)
    rep = f.createIfcShapeRepresentation(ctx, "Body", "SweptSolid", [sol])
    return f.createIfcProductDefinitionShape(None, None, [rep])


def _modelo_hierarquia():
    f = ifcopenshell.file(schema="IFC4")
    proj = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    ifcopenshell.api.run("unit.assign_unit", f, length={"is_metric": True, "raw": "METERS"})
    ifcopenshell.api.run("context.add_context", f, context_type="Model")
    site = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcSite", name="S")
    bld = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuilding", name="B")
    st = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="T")
    ifcopenshell.api.run("aggregate.assign_object", f, products=[site], relating_object=proj)
    ifcopenshell.api.run("aggregate.assign_object", f, products=[bld], relating_object=site)
    ifcopenshell.api.run("aggregate.assign_object", f, products=[st], relating_object=bld)
    st.ObjectPlacement = _colocar(f, None, 0, 0, 0)
    rep = _caixa_rep(f)

    # Parede -> Vao -> Porta (cadeia PlacementRelTo + Voids/Fills)
    w = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="W", ObjectPlacement=_colocar(f, st.ObjectPlacement, 1, 2, 0), Representation=rep)
    op = f.create_entity("IfcOpeningElement", GlobalId=ifcopenshell.guid.new(), Name="Op", ObjectPlacement=_colocar(f, w.ObjectPlacement, 0.5, 0, 0), Representation=rep)
    dr = f.create_entity("IfcDoor", GlobalId=ifcopenshell.guid.new(), Name="Dr", ObjectPlacement=_colocar(f, op.ObjectPlacement, 0.2, 0, 0), Representation=rep)
    f.create_entity("IfcRelVoidsElement", GlobalId=ifcopenshell.guid.new(), RelatingBuildingElement=w, RelatedOpeningElement=op)
    f.create_entity("IfcRelFillsElement", GlobalId=ifcopenshell.guid.new(), RelatingOpeningElement=op, RelatedBuildingElement=dr)

    # Assembly -> partes filhas
    asm = f.create_entity("IfcElementAssembly", GlobalId=ifcopenshell.guid.new(), Name="Asm", ObjectPlacement=_colocar(f, st.ObjectPlacement, 5, 0, 0))
    p1 = f.create_entity("IfcMember", GlobalId=ifcopenshell.guid.new(), Name="P1", ObjectPlacement=_colocar(f, asm.ObjectPlacement, 0, 1, 0), Representation=rep)
    p2 = f.create_entity("IfcMember", GlobalId=ifcopenshell.guid.new(), Name="P2", ObjectPlacement=_colocar(f, asm.ObjectPlacement, 0, 2, 0), Representation=rep)
    ifcopenshell.api.run("aggregate.assign_object", f, products=[p1, p2], relating_object=asm)

    # Placement compartilhado entre Sh1 (move) e Sh2 (fica)
    pl_comp = _colocar(f, st.ObjectPlacement, 10, 0, 0)
    sh1 = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Sh1", ObjectPlacement=pl_comp, Representation=rep)
    sh2 = f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Sh2", ObjectPlacement=pl_comp, Representation=rep)

    # Placement orfao intermediario abaixo de W para produto estatico Ext (nao deve andar com W)
    pl_orfao = _colocar(f, w.ObjectPlacement, 0, 3, 0)
    ext = f.create_entity("IfcFurnishingElement", GlobalId=ifcopenshell.guid.new(), Name="Ext", ObjectPlacement=_colocar(f, pl_orfao, 0, 1, 0), Representation=rep)

    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                    RelatingStructure=st, RelatedElements=[w, dr, asm, sh1, sh2, ext])
    return f, {"st": st, "w": w, "op": op, "dr": dr, "asm": asm, "p1": p1, "p2": p2, "sh1": sh1, "sh2": sh2, "ext": ext}


def test_04_niveis_mover_equivalencia_compartilhados_e_cadeia():
    f, e = _modelo_hierarquia()
    antes = {k: UP.get_local_placement(v.ObjectPlacement)[:3, 3].copy() for k, v in e.items()}
    dv = (2.0, -1.0, 0.5)
    NV._mover(f, [e["w"].GlobalId, e["asm"].GlobalId, e["sh1"].GlobalId], dv)

    assert e["sh1"].ObjectPlacement != e["sh2"].ObjectPlacement, "placement compartilhado e separado para quem move"
    for k in ("w", "op", "dr", "asm", "p1", "p2", "sh1"):
        assert np.allclose(UP.get_local_placement(e[k].ObjectPlacement)[:3, 3], antes[k] + dv, atol=1e-9), f"{k} devia mover"
    for k in ("st", "sh2", "ext"):
        assert np.allclose(UP.get_local_placement(e[k].ObjectPlacement)[:3, 3], antes[k], atol=1e-9), f"{k} nao devia mover"


def test_05_atualizacao_3d_afetados_equivalencia_cadeia_e_so_vista():
    f, e = _modelo_hierarquia()
    # Storey em so_vista nao deve puxar todos os produtos do pavimento; parede W puxa porta Dr e Ext (cadeia via pl_orfao)
    res_w = Resumo((), (e["w"].GlobalId, e["st"].GlobalId), (), (), (), (), (e["st"].GlobalId,))
    af_w = A3.afetados(f, res_w)
    assert af_w.refazer == frozenset({e["w"].GlobalId, e["dr"].GlobalId, e["ext"].GlobalId}), "Op e IfcOpeningElement (excluido), Dr e Ext seguem cadeia"
    assert af_w.remover == frozenset({e["w"].GlobalId, e["st"].GlobalId, e["dr"].GlobalId, e["ext"].GlobalId})

    # Assembly puxa P1 e P2; Sh1 puxa Sh2 por placement compartilhado
    res_asm_sh = Resumo((), (e["asm"].GlobalId, e["sh1"].GlobalId), (), (), (), ())
    af_a = A3.afetados(f, res_asm_sh)
    assert af_a.refazer == frozenset({e["p1"].GlobalId, e["p2"].GlobalId, e["sh1"].GlobalId, e["sh2"].GlobalId})


def test_06_rodapes_seguir_filtra_por_mexidas(novo, monkeypatch):
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    # Comodo 1: (0..3, 0..3); Comodo 2 separado: (10..13, 0..3)
    q1 = ((0.0, 0.0), (3.0, 0.0), (3.0, 3.0), (0.0, 3.0))
    q2 = ((10.0, 0.0), (13.0, 0.0), (13.0, 3.0), (10.0, 3.0))
    w1 = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp), juntar=True) for a, b in zip(q1, q1[1:] + q1[:1])]
    w2 = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp), juntar=True) for a, b in zip(q2, q2[1:] + q2[:1])]
    r1 = RO.criar(x.s, x.h, RO.faces_do_comodo(f, n0, (1.5, 1.5)), fabrica=RETO)
    r2 = RO.criar(x.s, x.h, RO.faces_do_comodo(f, n0, (11.5, 1.5)), fabrica=RETO)
    por_par = {RO.ler(f, g).parede: g for g in (*r1, *r2)}

    chamadas = []
    orig = RO._atualizar
    monkeypatch.setattr(RO, "_atualizar", lambda *a, **kw: (chamadas.append(a[3]), orig(*a, **kw))[1])

    with x.s.escrever(espera=0.2) as esc, x.h.transacao(esc, rotulo="noop") as t:
        RO.seguir(f, t.lado, [])
        assert chamadas == [], "mexidas vazio retorna rapido sem recalcular nada"

        RO.seguir(f, t.lado, [w1[1]])
        # w1[1] (leste) + cantos em w1[0] e w1[2]; nunca toca nenhum rodape do comodo 2
        assert set(chamadas) == {por_par[w1[0]], por_par[w1[1]], por_par[w1[2]]}
        assert not (set(chamadas) & set(r2))

        chamadas.clear()
        RO.seguir(f, t.lado, None)
        assert set(chamadas) == set(r1) | set(r2), "mexidas=None mantem comportamento cheio"


def test_07_pisos_seguir_checa_paredes_antes_de_by_guid(novo, monkeypatch):
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    q1 = ((0.0, 0.0), (3.0, 0.0), (3.0, 3.0), (0.0, 3.0))
    q2 = ((10.0, 0.0), (13.0, 0.0), (13.0, 3.0), (10.0, 3.0))
    w1 = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp), juntar=True) for a, b in zip(q1, q1[1:] + q1[:1])]
    [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp), juntar=True) for a, b in zip(q2, q2[1:] + q2[:1])]
    tp_p = PI.criar_tipo(x.s, x.h, "Laje 10", (("Concreto", 0.10, "estrutura"),))
    r1_reg = PI.regiao_por_paredes(f, n0, (1.5, 1.5), "eixo")
    r2_reg = PI.regiao_por_paredes(f, n0, (11.5, 1.5), "eixo")
    p1 = PI.criar(x.s, x.h, PI.GeoPiso(n0, (r1_reg[0],), 0.0, tp_p, False),
                   vinculo=PI.Vinculo("eixo", r1_reg[1], ((1.5, 1.5),)))
    p2 = PI.criar(x.s, x.h, PI.GeoPiso(n0, (r2_reg[0],), 0.0, tp_p, False),
                   vinculo=PI.Vinculo("eixo", r2_reg[1], ((11.5, 1.5),)))

    orig = f.by_guid
    consultados = []
    monkeypatch.setattr(f, "by_guid", lambda g: (consultados.append(g), orig(g))[1])

    with x.s.escrever(espera=0.2) as esc, x.h.transacao(esc, rotulo="noop") as t:
        PI._seguir(f, t.lado, PI.PISO, [w1[0]], ())
    assert p1 in consultados
    assert p2 not in consultados, "nao deve chamar f.by_guid(g) para piso sem parede mexida"
