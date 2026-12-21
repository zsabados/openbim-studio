# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo T3 F2-S09-M1: edicao.copiar, girar, espelhar, alinhar, aparar_estender e mover(..., desconectar=True)."""
import math

import ifcopenshell.guid
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as U
import ifcopenshell.validate
import numpy
import pytest
import s05_conteudo_aux as R
from openbim_app import edicao as ED, esquadrias as ES, estrutura as ET, paredes as PA, pisos as PI, vistas_ifc as V
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401


_CLASSES_DADOS = (
    "IfcLocalPlacement", "IfcAxis2Placement3D", "IfcAxis2Placement2D",
    "IfcCartesianPoint", "IfcDirection", "IfcProductDefinitionShape",
    "IfcShapeRepresentation", "IfcExtrudedAreaSolid", "IfcRectangleProfileDef",
    "IfcPolyline", "IfcIndexedPolyCurve",
    "IfcArbitraryClosedProfileDef", "IfcArbitraryProfileDefWithVoids",
    "IfcMaterialLayerSetUsage", "IfcMaterialProfileSetUsage",
    "IfcPropertySet", "IfcPropertySingleValue",
)
_SO_IFC4 = frozenset({"IfcMaterialProfileSetUsage", "IfcIndexedPolyCurve"})
_CLASSES_REL = (
    "IfcRelDefinesByProperties", "IfcRelDefinesByType",
    "IfcRelAssociatesMaterial", "IfcRelVoidsElement", "IfcRelFillsElement",
)


def _validar(f):
    res = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, res, express_rules=True)
    reais = [s for s in res.statements if "exists(familyname) or exists(givenname)" not in s.get("message", "")]
    assert reais == [], reais


def _det_positivo(f):
    for pl in f.by_type("IfcLocalPlacement"):
        m = U.get_local_placement(pl)
        assert abs(float(numpy.linalg.det(m[:3, :3])) - 1.0) <= 1e-6, f"det != +1 em {pl}"


def _orfaos(f):
    classes = _CLASSES_DADOS if f.schema != "IFC2X3" else tuple(c for c in _CLASSES_DADOS if c not in _SO_IFC4)
    return {e.id() for cls in classes for e in f.by_type(cls) if not f.get_inverse(e)}


def _sem_orfaos(f, antes=frozenset()):
    novos = _orfaos(f) - set(antes)
    assert not novos, [f.by_id(i) for i in sorted(novos)]
    for cls in _CLASSES_REL:
        for e in f.by_type(cls):
            assert not ED._quebrada(f, e), f"relação quebrada {cls}: {e}"


_IGNORAR_COMPARTILHADO = (
    "IfcBuildingStorey", "IfcGeometricRepresentationContext", "IfcMaterialLayerSet",
    "IfcMaterialProfileSet", "IfcMaterial", "IfcProfileDef",
    "IfcOwnerHistory", "IfcPersonAndOrganization", "IfcPerson", "IfcOrganization", "IfcApplication",
    "IfcUnit", "IfcNamedUnit", "IfcDerivedUnit", "IfcMonetaryUnit",
)


def _sem_compartilhamento(f, g_orig, g_novo):
    o, n = f.by_guid(g_orig), f.by_guid(g_novo)
    assert o.GlobalId != n.GlobalId
    def _ids_inst(ent):
        s = set()
        fila = [ent.ObjectPlacement, ent.Representation]
        for r in getattr(ent, "HasAssociations", ()) or ():
            if r.is_a("IfcRelAssociatesMaterial") and r.RelatingMaterial and r.RelatingMaterial.is_a() in ("IfcMaterialLayerSetUsage", "IfcMaterialProfileSetUsage"):
                s.add(r.RelatingMaterial.id())
        for r in getattr(ent, "IsDefinedBy", ()) or ():
            if r.is_a("IfcRelDefinesByProperties") and r.RelatingPropertyDefinition and r.RelatingPropertyDefinition.is_a("IfcPropertySet"):
                ps = r.RelatingPropertyDefinition
                s.add(ps.id())
                fila.extend(ps.HasProperties or ())
        while fila:
            cur = fila.pop()
            if cur is None or not cur.id() or cur.id() in s:
                continue
            if any(cur.is_a(c) for c in _IGNORAR_COMPARTILHADO):
                continue
            s.add(cur.id())
            if cur.is_a("IfcLocalPlacement"):
                fila.append(cur.RelativePlacement)
            elif cur.is_a("IfcShapeRepresentation"):
                fila.extend(cur.Items or ())
            else:
                for sub in f.traverse(cur, max_levels=1)[1:]:
                    if not any(sub.is_a(c) for c in _IGNORAR_COMPARTILHADO):
                        fila.append(sub)
        return s
    assert not (_ids_inst(o) & _ids_inst(n)), f"ids compartilhados entre {g_orig} e {g_novo}"


def _undo_redo_n(x, foto0, n0):
    foto_fim = x.foto()
    passos = len(x.h._lh) - n0
    assert passos > 0
    with x.s.escrever(espera=0.2) as esc:
        for _ in range(passos):
            assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []
    with x.s.escrever(espera=0.2) as esc:
        for _ in range(passos):
            assert x.h.refazer(esc)
    assert R.diferencas(x.foto(), foto_fim) == []


def _undo_redo(x, foto0, foto1):
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []
    with x.s.escrever(espera=0.2) as esc:
        assert x.h.refazer(esc)
    assert R.diferencas(x.foto(), foto1) == []


def _niveis(f):
    return sorted(f.by_type("IfcBuildingStorey"), key=lambda s: U.get_local_placement(s.ObjectPlacement)[2, 3])


def _pset_extra(f, guid, nome="Pset_Custom", prop="Codigo", val="A1"):
    ent = f.by_guid(guid)
    ps = PA._rel(f, "IfcPropertySet", Name=nome, HasProperties=[
        f.createIfcPropertySingleValue(prop, None, f.createIfcLabel(val), None)])
    PA._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[ent], RelatingPropertyDefinition=ps)


def _cena_base(novo, esq="IFC4", un="MILLIMETRE", k=1000.0):
    x = novo(casa(esq, un), k)
    ns = _niveis(x.f)
    n0 = ns[0].GlobalId
    tp_w = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    tp_p = ET.criar_tipo_pilar(x.s, x.h, "P20x30", "retangular", "Concreto", largura=0.20, profundidade=0.30)
    tp_pc = ET.criar_tipo_pilar(x.s, x.h, "PC25", "circular", "Concreto", diametro=0.25)
    tp_v = ET.criar_tipo_viga(x.s, x.h, "V20x40", 0.20, 0.40, "Concreto")
    tp_s = PI.criar_tipo(x.s, x.h, "Laje 10", [("Concreto", 0.10, "estrutura")])
    tp_d = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    tp_j = ES.criar_tipo(x.s, x.h, "janela", *ES.FABRICA_JANELAS[1])

    # Comodo fechado 4x4 com 4 paredes + porta e janela
    w1 = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "direita", tp_w), topo_preso=True)
    w2 = PA.criar(x.s, x.h, PA.Geo(n0, (4.0, 0.0), (4.0, 4.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    w3 = PA.criar(x.s, x.h, PA.Geo(n0, (4.0, 4.0), (0.0, 4.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    w4 = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 4.0), (0.0, 0.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    d1 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w1, 1.2, 0.80, 2.10, 0.0, True, False, tp_d))
    j1 = ES.criar(x.s, x.h, ES.GeoEsquadria("janela", w1, 3.0, 1.20, 1.20, 1.0, False, True, tp_j))

    reg, lig = PI.regiao_por_paredes(x.f, n0, (2.0, 2.0), "eixo")
    reg_furo = PI.Regiao(reg.contorno, (((1.5, 1.5), (2.5, 1.5), (2.5, 2.5), (1.5, 2.5)),))
    s1 = PI.criar(x.s, x.h, PI.GeoPiso(n0, (reg_furo,), 0.0, tp_s, False), vinculo=PI.Vinculo("eixo", lig, ()))

    p1 = ET.criar_pilar(x.s, x.h, ET.GeoPilar(n0, (6.0, 1.0), 0.0, 2.8, "retangular", 0.20, 0.30, None, 0.5, True, tp_p), topo_preso=True)
    p2 = ET.criar_pilar(x.s, x.h, ET.GeoPilar(n0, (6.0, 3.0), 0.0, 2.8, "circular", None, None, 0.25, 0.0, False, tp_pc))
    v1 = ET.criar_viga(x.s, x.h, ET.GeoViga(n0, (6.0, 1.0), (9.0, 1.0), 2.8, 0.20, 0.40, tp_v), vincular_nivel=True)

    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="extras"):
        for g, val in ((w1, "W1"), (d1, "D1"), (p1, "P1"), (v1, "V1"), (s1, "S1")):
            _pset_extra(esc.arquivo, g, val=val)
        esc.arquivo.by_guid(w1).Name = "Parede Sul"
        esc.arquivo.by_guid(s1).Name = "Piso Sala"

    return x, {"n0": n0, "w1": w1, "w2": w2, "w3": w3, "w4": w4, "ws": [w1, w2, w3, w4],
               "d1": d1, "j1": j1, "s1": s1, "p1": p1, "p2": p2, "v1": v1, "tp_w": tp_w, "tp_s": tp_s}


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_01_mover_desconectar(novo, esq, un, k):
    x, m = _cena_base(novo, esq, un, k)
    orfaos0 = _orfaos(x.f)

    # desconectar invalido recusa antes de abrir transacao
    foto0, n_h0 = x.foto(), len(x.h._lh)
    for bad in (1, "sim", None):
        with pytest.raises(ED.MoverInvalido):
            ED.mover(x.s, x.h, [m["s1"]], (1.0, 0.0, 0.0), desconectar=bad)
    assert R.diferencas(x.foto(), foto0) == []

    # Mover só parede w2 com desconectar=True: s1 vira solto=True sem mudar geometria; topo_nivel de w1/p1/v1 ficam
    cont_antes = PI.ler(x.f, m["s1"]).regioes[0].contorno
    ED.mover(x.s, x.h, [m["w2"], m["w1"], m["p1"], m["v1"]], (1.0, 0.0, 0.0), desconectar=True)
    assert PI.solto(x.h, m["s1"]) is True
    assert PI.ler(x.f, m["s1"]).regioes[0].contorno == cont_antes
    assert x.h._lat.obter("paredes", ED._cod(m["w1"]))["topo_nivel"] is not None
    assert x.h._lat.obter("estrutura", ED._cod(m["p1"]))["topo_nivel"] is not None
    assert x.h._lat.obter("estrutura", ED._cod(m["v1"]))["ref_nivel"] is not None
    _undo_redo(x, foto0, x.foto())

    # Mover s1 com desconectar=True limpa o vinculo
    foto1 = x.foto()
    ED.mover(x.s, x.h, [m["s1"]], (0.0, 2.0, 0.0), desconectar=True)
    assert PI.ler_vinculo(x.h, m["s1"]) is None
    assert _det_positivo(x.f) is None
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    _undo_redo(x, foto1, x.foto())


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_02_copiar_completo_e_erros(novo, esq, un, k):
    x, m = _cena_base(novo, esq, un, k)
    orfaos0 = _orfaos(x.f)
    foto0, n0 = x.foto(), len(x.h._lh)

    # Empty guids -> None
    assert ED.copiar(x.s, x.h, [], (1.0, 0.0, 0.0)) is None
    # Zero vector sem esquadria solta -> ResultadoCopiar(None, {})
    res0 = ED.copiar(x.s, x.h, [m["w1"], m["d1"]], (0.0, 0.0, 0.0))
    assert res0 == ED.ResultadoCopiar(None, {})
    # Zero vector com esquadria solta -> EsquadriaInvalida
    with pytest.raises(ES.EsquadriaInvalida):
        ED.copiar(x.s, x.h, [m["d1"]], (0.0, 0.0, 0.0))
    # Esquadria solta com vetor perpendicular -> EsquadriaInvalida
    with pytest.raises(ES.EsquadriaInvalida):
        ED.copiar(x.s, x.h, [m["d1"]], (0.0, 1.0, 0.0))
    # Classe invalida / inexistente -> EdicaoInvalida
    with pytest.raises(ED.EdicaoInvalida):
        ED.copiar(x.s, x.h, [m["n0"]], (1.0, 0.0, 0.0))
    with pytest.raises(ED.EdicaoInvalida):
        ED.copiar(x.s, x.h, [ifcopenshell.guid.new()], (1.0, 0.0, 0.0))
    assert R.diferencas(x.foto(), foto0) == []

    # Copiar lote completo (4 paredes + d1 redundante + p1 + p2 + v1 + s1)
    lote = [*m["ws"], m["d1"], m["p1"], m["p2"], m["v1"], m["s1"]]
    res = ED.copiar(x.s, x.h, lote, (10.0, 5.0, 0.0))
    assert isinstance(res, ED.ResultadoCopiar) and res.resumo is not None
    assert x.h.rotulo_desfazer == "Copiar"
    mapa = res.mapa
    # w1, w2, w3, w4, d1, j1, p1, p2, v1, s1 -> 10 itens (sem IfcOpeningElement!)
    assert set(mapa) == {*m["ws"], m["d1"], m["j1"], m["p1"], m["p2"], m["v1"], m["s1"]}
    for g_orig, g_novo in mapa.items():
        assert not x.f.by_guid(g_novo).is_a("IfcOpeningElement")
        _sem_compartilhamento(x.f, g_orig, g_novo)

    # Verificar geometria, nomes, psets extras e .obim dos clones
    mot_w, geo_wc = PA._analisar(x.f, mapa[m["w1"]], permitir_abertura=True)
    assert mot_w is None and geo_wc.p1 == pytest.approx((10.0, 5.0), abs=1e-6)
    assert x.f.by_guid(mapa[m["w1"]]).Name == "Parede Sul"
    assert x.f.by_guid(mapa[m["s1"]]).Name == "Piso Sala"
    assert UE.get_psets(x.f.by_guid(mapa[m["w1"]]))["Pset_Custom"]["Codigo"] == "W1"
    assert UE.get_psets(x.f.by_guid(mapa[m["d1"]]))["Pset_Custom"]["Codigo"] == "D1"
    assert UE.get_psets(x.f.by_guid(mapa[m["p1"]]))["Pset_Custom"]["Codigo"] == "P1"
    assert x.h._lat.obter("paredes", ED._cod(mapa[m["w1"]]))["topo_nivel"] == x.h._lat.obter("paredes", ED._cod(m["w1"]))["topo_nivel"]
    assert x.h._lat.obter("estrutura", ED._cod(mapa[m["p1"]]))["topo_nivel"] is not None
    assert x.h._lat.obter("estrutura", ED._cod(mapa[m["v1"]]))["ref_nivel"] is not None
    vin_sc = PI.ler_vinculo(x.h, mapa[m["s1"]])
    assert vin_sc is not None and not vin_sc.solto
    assert set(vin_sc.paredes) == {mapa[wg] for wg in m["ws"]}
    assert ES.ler(x.f, mapa[m["d1"]]).parede == mapa[m["w1"]]
    assert ES.ler(x.f, mapa[m["j1"]]).parede == mapa[m["w1"]]

    # Copiar s1 sozinho -> nasce solto
    res_s = ED.copiar(x.s, x.h, [m["s1"]], (20.0, 0.0, 0.0))
    assert PI.ler_vinculo(x.h, res_s.mapa[m["s1"]]) is None

    # Copiar esquadria solta na w2 (sem abrir na w2) e colisao
    d2 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", m["w2"], 1.0, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    with pytest.raises(ES.EsquadriaInvalida):
        ED.copiar(x.s, x.h, [d2], (0.0, 0.3, 0.0))  # colide com original
    res_d = ED.copiar(x.s, x.h, [d2], (0.0, 1.5, 0.0))
    assert ES.ler(x.f, res_d.mapa[d2]).pos_m == pytest.approx(2.5, abs=1e-5)

    # Copiar 2 esquadrias soltas na mesma parede (w2): colisao entre clones vs sucesso
    d3 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", m["w2"], 3.5, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    with pytest.raises(ES.EsquadriaInvalida):
        ED.copiar(x.s, x.h, [d2, d3], (0.0, 2.5, 0.0))  # clone de d2 (3.5) colide com d3 (3.5)
    with pytest.raises(ES.EsquadriaInvalida):
        ED.copiar(x.s, x.h, [d2, d3], (0.0, 0.2, 0.0))  # clone de d2 colide com d2 original
    # Copiar d2 (1.0 -> 1.9? nao, 2.5 ja existe: d2+0.9=1.9) wait: 1.9 (1.5..2.3) vs 2.5 (2.1..2.9) -> colide! usar w3 (vazia):
    d4 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", m["w3"], 3.2, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    d5 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", m["w3"], 2.3, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    with pytest.raises(ES.EsquadriaInvalida):
        ED.copiar(x.s, x.h, [d4, d5], (-0.9, 0.0, 0.0))  # w3 vai de (4,4)->(0,4): ux=-1, ds=+0.9 -> clone d5 vai para 3.2 (colide d4)
    res_d2 = ED.copiar(x.s, x.h, [d4, d5], (1.8, 0.0, 0.0))  # ds=-1.8 -> 1.4 e 0.5
    assert ES.ler(x.f, res_d2.mapa[d4]).pos_m == pytest.approx(1.4, abs=1e-5)
    assert ES.ler(x.f, res_d2.mapa[d5]).pos_m == pytest.approx(0.5, abs=1e-5)

    # Destino > 1e6 recusa sem mutar
    foto_lim = x.foto()
    with pytest.raises(PA.ParedeInvalida):
        ED.copiar(x.s, x.h, [m["w2"]], (1e6, 0.0, 0.0))
    assert R.diferencas(x.foto(), foto_lim) == []

    # Parede com abertura vazia / compartilhada -> ParedeInvalida
    w_vazia = PA.criar(x.s, x.h, PA.Geo(m["n0"], (0.0, -5.0), (4.0, -5.0), 0.0, 2.8, 0.15, "eixo", m["tp_w"]))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="vao_vazio"):
        f = esc.arquivo
        w_e = f.by_guid(w_vazia)
        op_v = f.create_entity("IfcOpeningElement", GlobalId=ifcopenshell.guid.new(), Name="Vazio", **V._kw(f))
        _, base = PA._base_parede(f, w_e)
        ES._gravar_vao(f, op_v, w_e, base, 2.0, 0.8, 2.1, 0.0)
        PA._rel(f, "IfcRelVoidsElement", RelatingBuildingElement=w_e, RelatedOpeningElement=op_v)
    with pytest.raises(PA.ParedeInvalida):
        ED.copiar(x.s, x.h, [w_vazia], (0.0, -2.0, 0.0))

    _det_positivo(x.f)
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    _undo_redo_n(x, foto0, n0)


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_03_girar_lote_aberturas_psets_e_vinculos(novo, esq, un, k):
    x, m = _cena_base(novo, esq, un, k)
    orfaos0 = _orfaos(x.f)
    foto0, n0 = x.foto(), len(x.h._lh)

    assert ED.girar(x.s, x.h, [], (0.0, 0.0), math.pi / 2) is None
    assert ED.girar(x.s, x.h, [m["w1"]], (0.0, 0.0), 2.0 * math.pi) is None
    with pytest.raises(ES.EsquadriaInvalida):
        ED.girar(x.s, x.h, [m["d1"]], (0.0, 0.0), math.pi / 2)
    with pytest.raises(ED.EdicaoInvalida):
        ED.girar(x.s, x.h, [m["w1"]], (float("nan"), 0.0), 1.0)
    assert R.diferencas(x.foto(), foto0) == []

    # Girar w1, w2, w3, w4, d1, p1, p2, v1, s1 por 90 graus em torno da origem
    lote = [*m["ws"], m["d1"], m["p1"], m["p2"], m["v1"], m["s1"]]
    res = ED.girar(x.s, x.h, lote, (0.0, 0.0), math.pi / 2)
    assert res is not None and x.h.rotulo_desfazer == "Girar"

    _, gw1 = PA._analisar(x.f, m["w1"], permitir_abertura=True)
    assert gw1.p1 == pytest.approx((0.0, 0.0), abs=1e-6)
    assert gw1.p2 == pytest.approx((0.0, 4.0), abs=1e-6)
    assert ES.ler(x.f, m["d1"]).pos_m == pytest.approx(1.2, abs=1e-5)
    gp1 = ET.ler_pilar(x.f, m["p1"])
    assert gp1.ponto == pytest.approx((-1.0, 6.0), abs=1e-5)
    assert gp1.rotacao == pytest.approx(0.5 + math.pi / 2, abs=1e-5)
    assert ET.ler_pilar(x.f, m["p2"]).rotacao == 0.0
    gv1 = ET.ler_viga(x.f, m["v1"])
    assert gv1.p1 == pytest.approx((-1.0, 6.0), abs=1e-5)
    assert gv1.p2 == pytest.approx((-1.0, 9.0), abs=1e-5)
    assert x.f.by_guid(m["s1"]).Name == "Piso Sala"
    assert not PI.solto(x.h, m["s1"])
    assert UE.get_psets(x.f.by_guid(m["w1"]))["Pset_Custom"]["Codigo"] == "W1"

    # Girar laje sozinha (sem as paredes) -> apaga vinculo
    foto_gir = x.foto()
    ED.girar(x.s, x.h, [m["s1"]], (0.0, 0.0), 0.2)
    assert PI.ler_vinculo(x.h, m["s1"]) is None
    _undo_redo(x, foto_gir, x.foto())

    _det_positivo(x.f)
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    _undo_redo_n(x, foto0, n0)


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_04_espelhar_inplace_e_copiar(novo, esq, un, k):
    x, m = _cena_base(novo, esq, un, k)
    orfaos0 = _orfaos(x.f)
    foto0, n0 = x.foto(), len(x.h._lh)

    with pytest.raises(ED.EdicaoInvalida):
        ED.espelhar(x.s, x.h, [m["w1"]], (0.0, 0.0), (0.0, 0.0))
    with pytest.raises(ED.EdicaoInvalida):
        ED.espelhar(x.s, x.h, [m["w1"]], (0.0, 0.0), (0.0, 1.0), copiar="nao")
    with pytest.raises(ES.EsquadriaInvalida):
        ED.espelhar(x.s, x.h, [m["d1"]], (0.0, 0.0), (0.0, 1.0))
    assert ED.espelhar(x.s, x.h, [], (0.0, 0.0), (0.0, 1.0)) is None
    assert R.diferencas(x.foto(), foto0) == []

    # 1) espelhar in-place em torno de x = 0 (p1=(0,0), p2=(0,1), theta=pi/2)
    ab0 = ES.ler(x.f, m["d1"]).abrir_esquerda
    dob0 = ES.ler(x.f, m["d1"]).dobradica_inicio
    rot0 = ET.ler_pilar(x.f, m["p1"]).rotacao
    lote = [*m["ws"], m["d1"], m["p1"], m["p2"], m["v1"], m["s1"]]
    res_in = ED.espelhar(x.s, x.h, lote, (0.0, 0.0), (0.0, 1.0), copiar=False)
    assert res_in is not None and x.h.rotulo_desfazer == "Espelhar"

    _, gw1 = PA._analisar(x.f, m["w1"], permitir_abertura=True)
    assert gw1.p1 == pytest.approx((0.0, 0.0), abs=1e-6)
    assert gw1.p2 == pytest.approx((-4.0, 0.0), abs=1e-6)
    assert gw1.linha == "esquerda"
    d1_info = ES.ler(x.f, m["d1"])
    assert d1_info.pos_m == pytest.approx(1.2, abs=1e-5)
    assert d1_info.dobradica_inicio is dob0
    assert d1_info.abrir_esquerda is (not ab0)
    if esq == "IFC4":
        esp_op = "SINGLE_SWING_RIGHT" if (d1_info.abrir_esquerda == d1_info.dobradica_inicio) else "SINGLE_SWING_LEFT"
        assert x.f.by_guid(m["d1"]).OperationType == esp_op
    gp1 = ET.ler_pilar(x.f, m["p1"])
    assert gp1.ponto == pytest.approx((-6.0, 1.0), abs=1e-5)
    assert gp1.rotacao == pytest.approx((math.pi - rot0) % (2.0 * math.pi), abs=1e-5)
    assert not PI.solto(x.h, m["s1"])
    _det_positivo(x.f)
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    _undo_redo(x, foto0, x.foto())

    # 2) espelhar com copiar=True em torno de y = 10
    foto1, n_h1 = x.foto(), len(x.h._lh)
    res_cp = ED.espelhar(x.s, x.h, lote, (0.0, 10.0), (1.0, 10.0), copiar=True)
    assert isinstance(res_cp, ED.ResultadoCopiar) and res_cp.resumo is not None
    assert set(res_cp.mapa) == {*m["ws"], m["d1"], m["j1"], m["p1"], m["p2"], m["v1"], m["s1"]}
    for g_orig, g_novo in res_cp.mapa.items():
        _sem_compartilhamento(x.f, g_orig, g_novo)
    _, gw1c = PA._analisar(x.f, res_cp.mapa[m["w1"]], permitir_abertura=True)
    assert gw1c.p1 == pytest.approx((0.0, 20.0), abs=1e-6)
    assert gw1c.linha == "direita"  # inverteu de esquerda (apos step 1) para direita!
    assert ES.ler(x.f, res_cp.mapa[m["d1"]]).abrir_esquerda is ab0  # inverteu de volta!
    assert not PI.solto(x.h, res_cp.mapa[m["s1"]])
    # Espelhar s1 sozinho com copiar=True -> clone nasce solto
    res_s = ED.espelhar(x.s, x.h, [m["s1"]], (0.0, 10.0), (1.0, 10.0), copiar=True)
    assert PI.ler_vinculo(x.h, res_s.mapa[m["s1"]]) is None
    _det_positivo(x.f)
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    _undo_redo_n(x, foto1, n_h1)


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_05_alinhar_todas_classes(novo, esq, un, k):
    x, m = _cena_base(novo, esq, un, k)
    orfaos0 = _orfaos(x.f)
    foto0, n0 = x.foto(), len(x.h._lh)

    # Erros
    with pytest.raises(ED.EdicaoInvalida):
        ED.alinhar(x.s, x.h, m["s1"], (1.0, 1.0))  # piso com ponto
    with pytest.raises(ED.EdicaoInvalida):
        ED.alinhar(x.s, x.h, m["w1"], ((0.0, 0.0), (0.0, 0.0)))
    with pytest.raises(ES.EsquadriaInvalida):
        ED.alinhar(x.s, x.h, m["d1"], ((0.0, 2.0), (5.0, 2.0)))  # reta paralela a w1
    assert R.diferencas(x.foto(), foto0) == []

    # Pilar (com topo_preso!) alinhado a reta e depois a ponto
    rot_antes = ET.ler_pilar(x.f, m["p1"]).rotacao
    ED.alinhar(x.s, x.h, m["p1"], ((0.0, 5.0), (10.0, 5.0)))
    gp1 = ET.ler_pilar(x.f, m["p1"])
    assert gp1.ponto == pytest.approx((6.0, 5.0), abs=1e-5)
    assert gp1.rotacao == pytest.approx(rot_antes, abs=1e-5)
    assert ED.alinhar(x.s, x.h, m["p1"], (6.0, 5.0)) is None  # no-op

    # Viga (com vincular_nivel!) alinhada a reta diagonal (gira eixo <= pi/2)
    ED.alinhar(x.s, x.h, m["v1"], ((0.0, 0.0), (0.0, 10.0)))
    gv1 = ET.ler_viga(x.f, m["v1"])
    assert gv1.p1[0] == pytest.approx(0.0, abs=1e-5) and gv1.p2[0] == pytest.approx(0.0, abs=1e-5)
    assert math.hypot(gv1.p2[0] - gv1.p1[0], gv1.p2[1] - gv1.p1[1]) == pytest.approx(3.0, abs=1e-5)

    # Porta alinhada a ponto
    ED.alinhar(x.s, x.h, m["d1"], (1.5, 99.0))
    assert ES.ler(x.f, m["d1"]).pos_m == pytest.approx(1.5, abs=1e-5)

    # Porta alinhada a reta inclinada cruzando w1
    ED.alinhar(x.s, x.h, m["d1"], ((1.8, -5.0), (1.8, 5.0)))
    assert ES.ler(x.f, m["d1"]).pos_m == pytest.approx(1.8, abs=1e-5)

    # Parede w1 (topo_preso + porta + janela + piso ligado!) alinhada a reta inclinada (gira <= pi/2, mantem L)
    ED.alinhar(x.s, x.h, m["w1"], ((0.0, -1.0), (4.0, 3.0)))
    _, gw1 = PA._analisar(x.f, m["w1"], permitir_abertura=True)
    assert math.hypot(gw1.p2[0] - gw1.p1[0], gw1.p2[1] - gw1.p1[1]) == pytest.approx(4.0, abs=1e-5)
    assert ES.ler(x.f, m["d1"]).pos_m == pytest.approx(1.8, abs=1e-5)

    # Piso alinhado a reta apaga vinculo .obim["pisos"] e encosta vertice mais proximo
    ED.alinhar(x.s, x.h, m["s1"], ((10.0, 0.0), (10.0, 5.0)))
    assert PI.ler_vinculo(x.h, m["s1"]) is None
    assert max(p[0] for p in PI.ler(x.f, m["s1"]).regioes[0].contorno) == pytest.approx(10.0, abs=1e-5)
    _det_positivo(x.f)
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    _undo_redo_n(x, foto0, n0)


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_06_aparar_estender_parede_viga_e_erros(novo, esq, un, k):
    x = novo(casa(esq, un), k)
    orfaos0 = _orfaos(x.f)
    ns = _niveis(x.f)
    n0, n1 = ns[0].GlobalId, ns[1].GlobalId
    tp_w = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    tp_v = ET.criar_tipo_viga(x.s, x.h, "V20x40", 0.20, 0.40, "Concreto")

    w1 = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 0.0), (3.0, 0.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    w2 = PA.criar(x.s, x.h, PA.Geo(n0, (5.0, -2.0), (5.0, 4.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    d1 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w1, 1.0, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    w_par = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 2.0), (4.0, 2.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    w_n1 = PA.criar(x.s, x.h, PA.Geo(n1, (5.0, -2.0), (5.0, 4.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    v1 = ET.criar_viga(x.s, x.h, ET.GeoViga(n0, (10.0, 0.0), (14.0, 0.0), 2.8, 0.20, 0.40, tp_v))
    v2 = ET.criar_viga(x.s, x.h, ET.GeoViga(n0, (12.0, -3.0), (12.0, 2.0), 2.8, 0.20, 0.40, tp_v))

    foto0, n_h0 = x.foto(), len(x.h._lh)
    # Erros
    with pytest.raises(ED.EdicaoInvalida):
        ED.aparar_estender(x.s, x.h, w1, (1.0, 0.0), w1, (2.0, 0.0))
    with pytest.raises(ED.EdicaoInvalida):
        ED.aparar_estender(x.s, x.h, w1, (1.0, 0.0), w_par, (1.0, 2.0))  # paralelas
    with pytest.raises(ED.EdicaoInvalida):
        ED.aparar_estender(x.s, x.h, w1, (1.0, 0.0), w_n1, (5.0, 1.0))  # niveis diferentes
    with pytest.raises(ED.EdicaoInvalida):
        ED.aparar_estender(x.s, x.h, w1, (5.0, 0.0), w2, (5.0, 0.0))  # clique na intersecao
    # Aparar w1 cortando porta d1 fora -> EsquadriaInvalida
    w_corte = PA.criar(x.s, x.h, PA.Geo(n0, (1.2, -1.0), (1.2, 2.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    foto_c = x.foto()
    with pytest.raises(ES.EsquadriaInvalida):
        ED.aparar_estender(x.s, x.h, w1, (2.5, 0.0), w_corte, (1.2, 1.0))  # cortaria d1 (0.6..1.4)
    assert R.diferencas(x.foto(), foto_c) == []

    # Estender w1 (0..3 -> 0..5) e aparar w2 (5,-2..5,4 -> 5,0..5,4)
    res = ED.aparar_estender(x.s, x.h, w1, (1.0, 0.0), w2, (5.0, 2.0))
    assert res is not None and x.h.rotulo_desfazer == "Aparar/Estender"
    _, gw1 = PA._analisar(x.f, w1, permitir_abertura=True)
    gw2 = PA.ler(x.f, w2)
    assert gw1.p1 == pytest.approx((0.0, 0.0), abs=1e-6) and gw1.p2 == pytest.approx((5.0, 0.0), abs=1e-6)
    assert gw2.p1 == pytest.approx((5.0, 0.0), abs=1e-6) and gw2.p2 == pytest.approx((5.0, 4.0), abs=1e-6)
    # Ambas ja terminam na intersecao -> None
    assert ED.aparar_estender(x.s, x.h, w1, (1.0, 0.0), w2, (5.0, 2.0)) is None

    # Aparar inicio de w1 em x=0.3 -> d1 fica no mesmo lugar no mundo (pos_m 1.0 -> 0.7)
    w_ini = PA.criar(x.s, x.h, PA.Geo(n0, (0.3, -1.0), (0.3, 2.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    ED.aparar_estender(x.s, x.h, w1, (2.5, 0.0), w_ini, (0.3, 1.0))
    assert ES.ler(x.f, d1).pos_m == pytest.approx(0.7, abs=1e-5)

    # Viga-viga: aparar v1 (10..12) e v2 (12,-3..12,0)
    ED.aparar_estender(x.s, x.h, v1, (10.5, 0.0), v2, (12.0, -1.0))
    gv1 = ET.ler_viga(x.f, v1)
    gv2 = ET.ler_viga(x.f, v2)
    assert gv1.p2 == pytest.approx((12.0, 0.0), abs=1e-6)
    assert gv2.p2 == pytest.approx((12.0, 0.0), abs=1e-6)

    # Parede-viga mista
    ED.aparar_estender(x.s, x.h, w_corte, (1.2, 1.0), v1, (11.0, 0.0))
    assert PA.ler(x.f, w_corte).p1 == pytest.approx((1.2, 0.0), abs=1e-6)
    assert ET.ler_viga(x.f, v1).p1 == pytest.approx((1.2, 0.0), abs=1e-6)

    _det_positivo(x.f)
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    _undo_redo_n(x, foto0, n_h0)


def _area_assinada(pts):
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_07_lacunas_copiar_girar_mover_e_paredes(novo, esq, un, k):
    x, m = _cena_base(novo, esq, un, k)
    orfaos0 = _orfaos(x.f)

    # paredes.ler / reconhecer_editavel continuam travando parede com abertura
    assert PA.reconhecer_editavel(x.f, m["w1"]) == PA.Reconhecimento("travada", "abertura")
    with pytest.raises(PA.ParedeInvalida, match="abertura"):
        PA.ler(x.f, m["w1"])

    # mover vetor zero com desconectar=True -> None, piso mantido; mover outra parede -> s1 nao afetado
    w_fora = PA.criar(x.s, x.h, PA.Geo(m["n0"], (10.0, 0.0), (14.0, 0.0), 0.0, 2.8, 0.15, "eixo", m["tp_w"]))
    assert ED.mover(x.s, x.h, [m["w2"]], (0.0, 0.0, 0.0), desconectar=True) is None
    assert not PI.solto(x.h, m["s1"])
    ED.mover(x.s, x.h, [w_fora], (1.0, 0.0, 0.0), desconectar=True)
    assert not PI.solto(x.h, m["s1"])

    # copiar com IfcComplexProperty, PredefinedType="ROOF", Pset_*Common extras + LoadBearing=False, guids=[d1, w1], piso parcial e solto=True
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="prep_lacunas"):
        f = esc.arquivo
        sub = f.createIfcPropertySingleValue("SubProp", None, f.createIfcLabel("S1"), None)
        cpx = f.createIfcComplexProperty("Grupo", None, "G", [sub])
        ps_cpx = PA._rel(f, "IfcPropertySet", Name="Pset_Complexo", HasProperties=[cpx])
        PA._rel(f, "IfcRelDefinesByProperties", RelatedObjects=[f.by_guid(m["w1"])], RelatingPropertyDefinition=ps_cpx)
        if hasattr(f.by_guid(m["s1"]), "PredefinedType"):
            f.by_guid(m["s1"]).PredefinedType = "ROOF"
        for g_el, p_nm in ((m["p1"], "Pset_ColumnCommon"), (m["v1"], "Pset_BeamCommon")):
            rel_c = next(r for r in f.by_guid(g_el).IsDefinedBy
                         if r.is_a("IfcRelDefinesByProperties") and r.RelatingPropertyDefinition.Name == p_nm)
            ps_c = rel_c.RelatingPropertyDefinition
            ps_c.HasProperties = (*ps_c.HasProperties, f.createIfcPropertySingleValue("Reference", None, f.createIfcLabel("REF"), None))
            if p_nm == "Pset_BeamCommon":
                next(q for q in ps_c.HasProperties if q.Name == "LoadBearing").NominalValue = f.createIfcBoolean(False)

    # guids=[d1, w1] (porta antes da parede) + p1 + v1 + s1 (parcial: falta w2..w4) -> s1 nasce solto
    res = ED.copiar(x.s, x.h, [m["d1"], m["w1"], m["p1"], m["v1"], m["s1"]], (0.0, 20.0, 0.0))
    assert set(res.mapa) == {m["w1"], m["d1"], m["j1"], m["p1"], m["v1"], m["s1"]}
    _sem_compartilhamento(x.f, m["w1"], res.mapa[m["w1"]])
    _sem_compartilhamento(x.f, m["p1"], res.mapa[m["p1"]])
    _sem_compartilhamento(x.f, m["v1"], res.mapa[m["v1"]])
    if hasattr(x.f.by_guid(res.mapa[m["s1"]]), "PredefinedType"):
        assert x.f.by_guid(res.mapa[m["s1"]]).PredefinedType == "ROOF"
    assert PI.ler_vinculo(x.h, res.mapa[m["s1"]]) is None
    assert UE.get_psets(x.f.by_guid(res.mapa[m["p1"]]))["Pset_ColumnCommon"]["Reference"] == "REF"
    bm_ps = UE.get_psets(x.f.by_guid(res.mapa[m["v1"]]))["Pset_BeamCommon"]
    assert bm_ps["Reference"] == "REF" and bm_ps["LoadBearing"] is False

    # piso solto=True copiado mesmo com todas as paredes -> clone nasce sem vinculo
    ED.mover(x.s, x.h, [m["w2"]], (0.5, 0.0, 0.0), desconectar=True)
    assert PI.solto(x.h, m["s1"]) is True
    res_solto = ED.copiar(x.s, x.h, [*m["ws"], m["s1"]], (0.0, 40.0, 0.0))
    assert PI.ler_vinculo(x.h, res_solto.mapa[m["s1"]]) is None

    # girar com ang=1e6 e pilar.rotacao > 0
    ED.girar(x.s, x.h, [m["p1"]], (0.0, 0.0), 1e6)
    _det_positivo(x.f)
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)


@pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
def test_08_lacunas_aparar_alinhar_e_espelhar(novo, esq, un, k):
    x, m = _cena_base(novo, esq, un, k)
    orfaos0 = _orfaos(x.f)

    # espelhar obliquo (y = x): cantos da parede no mundo, winding do furo, porta sem OBIM_Esquadria (IFC4)
    if esq == "IFC4":
        with x.s.escrever() as esc, x.h.transacao(esc, rotulo="sem_pset"):
            f = esc.arquivo
            d1_e = f.by_guid(m["d1"])
            d1_e.OperationType = "SINGLE_SWING_LEFT"
            for rel in list(d1_e.IsDefinedBy or ()):
                if rel.is_a("IfcRelDefinesByProperties") and rel.RelatingPropertyDefinition.Name == "OBIM_Esquadria":
                    ps_v = rel.RelatingPropertyDefinition
                    f.remove(rel)
                    UE.remove_deep2(f, ps_v)
    cantos_antes = PA.pegada(x.f, m["w1"])[0]
    res_esp = ED.espelhar(x.s, x.h, [*m["ws"], m["d1"], m["s1"]], (0.0, 0.0), (1.0, 1.0), copiar=True)
    cantos_esp = PA.pegada(x.f, res_esp.mapa[m["w1"]])[0]
    assert set((round(y, 4), round(cx, 4)) for cx, y in cantos_antes) == set((round(cx, 4), round(y, 4)) for cx, y in cantos_esp)
    reg_esp = PI.ler(x.f, res_esp.mapa[m["s1"]]).regioes[0]
    assert _area_assinada(reg_esp.contorno) > 0 and _area_assinada(reg_esp.furos[0]) < 0
    if esq == "IFC4":
        assert x.f.by_guid(res_esp.mapa[m["d1"]]).OperationType == "SINGLE_SWING_RIGHT"
        ED.espelhar(x.s, x.h, [m["w1"]], (0.0, 0.0), (1.0, 1.0), copiar=False)
        assert x.f.by_guid(m["d1"]).OperationType == "SINGLE_SWING_RIGHT"

    # alinhar: parede/viga por ponto, piso no-op, esquadria em parede multicamada
    ED.alinhar(x.s, x.h, m["w2"], (6.0, 2.0))
    assert PA.ler(x.f, m["w2"]).p1[0] == pytest.approx(6.0, abs=1e-5)
    ED.alinhar(x.s, x.h, m["v1"], (7.0, 5.0))
    assert ET.ler_viga(x.f, m["v1"]).p1[1] == pytest.approx(5.0, abs=1e-5)
    assert ED.alinhar(x.s, x.h, m["s1"], ((0.0, 0.0), (0.0, 4.0))) is None  # no-op no piso

    w_multi = PA.criar(x.s, x.h, PA.Geo(m["n0"], (20.0, 0.0), (26.0, 0.0), 0.0, 2.8, 0.15, "eixo", m["tp_w"]))
    d_multi = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w_multi, 1.5, 0.80, 2.10, 0.0, True, True, None),
                       fabrica=("Porta 80x210", "Madeira"))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="multicamada"):
        f = esc.arquivo
        wm = f.by_guid(w_multi)
        mat = f.by_type("IfcMaterial")[0]
        ls2 = f.createIfcMaterialLayerSet([f.createIfcMaterialLayer(mat, 0.075 * k), f.createIfcMaterialLayer(mat, 0.075 * k)], "Multi")
        for r in wm.HasAssociations:
            if r.is_a("IfcRelAssociatesMaterial") and r.RelatingMaterial.is_a("IfcMaterialLayerSetUsage"):
                r.RelatingMaterial.ForLayerSet = ls2
    assert PA._analisar(x.f, w_multi, permitir_abertura=True) == ("camadas", None)
    ED.alinhar(x.s, x.h, d_multi, (23.0, 9.0))
    assert ES.ler(x.f, d_multi).pos_m == pytest.approx(3.0, abs=1e-5)

    # aparar_estender: L_new <= espessura (sem e com vao), s_int < 0 + linha="direita", piso vinculado e peca travada
    w_d = PA.criar(x.s, x.h, PA.Geo(m["n0"], (30.0, 0.0), (34.0, 0.0), 0.0, 2.8, 0.20, "direita", None), fabrica=("Alv 20", "Alvenaria"))
    w_c = PA.criar(x.s, x.h, PA.Geo(m["n0"], (28.0, -2.0), (28.0, 2.0), 0.0, 2.8, 0.20, "eixo", None))
    w_curta = PA.criar(x.s, x.h, PA.Geo(m["n0"], (30.15, -2.0), (30.15, 2.0), 0.0, 2.8, 0.20, "eixo", None))
    with pytest.raises(PA.ParedeInvalida, match="espessura"):
        ED.aparar_estender(x.s, x.h, w_d, (30.05, 0.0), w_curta, (30.15, 1.0))  # L_new = 0.15 <= 0.20
    w_vao = PA.criar(x.s, x.h, PA.Geo(m["n0"], (40.0, 0.0), (44.0, 0.0), 0.0, 2.8, 0.20, "eixo", None))
    ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w_vao, 2.0, 0.80, 2.10, 0.0, True, True, None), fabrica=("Porta 80x210", "Madeira"))
    w_curta2 = PA.criar(x.s, x.h, PA.Geo(m["n0"], (40.15, -2.0), (40.15, 2.0), 0.0, 2.8, 0.20, "eixo", None))
    with pytest.raises(PA.ParedeInvalida, match="espessura"):
        ED.aparar_estender(x.s, x.h, w_vao, (40.05, 0.0), w_curta2, (40.15, 1.0))  # com vao: L_new <= espessura

    # s_int < 0 + linha="direita": p1 recua para x=28.0 mantendo linha="direita" (face em y=0..+0.20)
    ED.aparar_estender(x.s, x.h, w_d, (32.0, 0.0), w_c, (28.0, 1.0))
    gw_d = PA.ler(x.f, w_d)
    assert gw_d.p1 == pytest.approx((28.0, 0.0), abs=1e-5) and gw_d.linha == "direita"

    # aparar_estender atualiza piso vinculado (recalcular com s1 antes de solto: criar mini-comodo fechado)
    r_w1 = PA.criar(x.s, x.h, PA.Geo(m["n0"], (50.0, 0.0), (54.0, 0.0), 0.0, 2.8, 0.15, "eixo", m["tp_w"]))
    r_w2 = PA.criar(x.s, x.h, PA.Geo(m["n0"], (54.0, -1.0), (54.0, 3.0), 0.0, 2.8, 0.15, "eixo", m["tp_w"]))
    r_w3 = PA.criar(x.s, x.h, PA.Geo(m["n0"], (54.0, 3.0), (50.0, 3.0), 0.0, 2.8, 0.15, "eixo", m["tp_w"]))
    r_w4 = PA.criar(x.s, x.h, PA.Geo(m["n0"], (50.0, 3.0), (50.0, 0.0), 0.0, 2.8, 0.15, "eixo", m["tp_w"]))
    reg_r, lig_r = PI.regiao_por_paredes(x.f, m["n0"], (52.0, 1.5), "eixo")
    s_r = PI.criar(x.s, x.h, PI.GeoPiso(m["n0"], (reg_r,), 0.0, m["tp_s"], False), vinculo=PI.Vinculo("eixo", lig_r, ()))
    r_corte = PA.criar(x.s, x.h, PA.Geo(m["n0"], (52.0, -1.0), (52.0, 4.0), 0.0, 2.8, 0.15, "eixo", m["tp_w"]))
    ED.aparar_estender(x.s, x.h, r_w1, (53.0, 0.0), r_corte, (52.0, 1.5))  # r_w1 encolhe para 52..54 -> abre comodo -> s_r vira solto
    assert PI.solto(x.h, s_r) is True

    # peca travada em aparar_estender recusa
    with pytest.raises(PA.ParedeInvalida):
        ED.aparar_estender(x.s, x.h, w_multi, (23.0, 0.0), r_corte, (52.0, 1.5))

    _det_positivo(x.f)
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
