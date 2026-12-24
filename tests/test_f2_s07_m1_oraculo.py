# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo T3 F2-S07 M1: esquadrias.py (IfcDoor/IfcWindow + IfcOpeningElement, IFC4/IFC2X3) e edicao mover/apagar."""
import math

import ifcopenshell.guid
import ifcopenshell.util.placement as U
import ifcopenshell.validate
import pytest
import s05_conteudo_aux as R
from openbim_app import edicao as ED, esquadrias as ES, paredes as PA, vistas_ifc as V
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401

_CLASSES_DADOS = (
    "IfcLocalPlacement", "IfcAxis2Placement3D", "IfcAxis2Placement2D",
    "IfcCartesianPoint", "IfcDirection", "IfcProductDefinitionShape",
    "IfcShapeRepresentation", "IfcExtrudedAreaSolid", "IfcRectangleProfileDef",
    "IfcPropertySet", "IfcPropertySingleValue", "IfcMaterial",
)
_CLASSES_REL = (
    "IfcRelDefinesByProperties", "IfcRelDefinesByType",
    "IfcRelAssociatesMaterial", "IfcRelVoidsElement", "IfcRelFillsElement",
)


def _orfaos(f):
    ids = set()
    for cls in _CLASSES_DADOS:
        for e in f.by_type(cls):
            if not f.get_inverse(e):
                ids.add(e.id())
    return ids


def _sem_orfaos(f, antes=frozenset()):
    novos = _orfaos(f) - set(antes)
    assert not novos, [f.by_id(i) for i in sorted(novos)]
    for cls in _CLASSES_REL:
        for e in f.by_type(cls):
            assert not ED._quebrada(f, e), f"relação quebrada {cls}: {e}"


def _validar(f):
    res = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, res, express_rules=True)
    reais = [s for s in res.statements if "exists(familyname) or exists(givenname)" not in s.get("message", "")]
    assert reais == [], reais


def _n0(f):
    return sorted(f.by_type("IfcBuildingStorey"), key=lambda s: U.get_local_placement(s.ObjectPlacement)[2, 3])[0].GlobalId


def _parede(x, p1=(0.0, 0.0), p2=(5.0, 0.0), alt=2.8, esp=0.15, linha="eixo", tp=None):
    if tp is None:
        tp = PA.criar_tipo(x.s, x.h, "Alv 15", esp, "Alvenaria")
    return PA.criar(x.s, x.h, PA.Geo(_n0(x.f), p1, p2, 0.0, alt, esp, linha, tp)), tp


@pytest.mark.parametrize("esq,un,k", [
    ("IFC4", "MILLIMETRE", 1000.0),
    ("IFC4", "METRE", 1.0),
    ("IFC2X3", "MILLIMETRE", 1000.0),
    ("IFC2X3", "METRE", 1.0),
])
@pytest.mark.parametrize("linha", ["eixo", "direita", "esquerda"])
def test_01_02_criar_porta_janela_tipos_fabrica_e_validate(novo, esq, un, k, linha):
    x = novo(casa(esq, un), k)
    w, _ = _parede(x, linha=linha)
    tp_p = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    tp_j = ES.criar_tipo(x.s, x.h, "janela", *ES.FABRICA_JANELAS[1])
    with pytest.raises(ES.EsquadriaInvalida, match="nome repetido"):
        ES.criar_tipo(x.s, x.h, "porta", "Porta 80x210", 0.80, 2.10, "Madeira")
    assert len(ES.listar_tipos(x.f, "porta")) == 1 and len(ES.listar_tipos(x.f, "janela")) == 1

    gp = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.2, 0.80, 2.10, None, True, False, tp_p))
    gj = ES.criar(x.s, x.h, ES.GeoEsquadria("janela", w, 3.5, 1.20, 1.20, None, False, True, tp_j))
    _validar(x.f)

    # Opening fora da estrutura espacial; porta/janela dentro do nivel da parede
    ops = x.f.by_type("IfcOpeningElement")
    assert len(ops) == 2
    assert all(not list(getattr(o, "ContainedInStructure", ()) or ()) for o in ops)
    assert x.f.by_guid(gp).ContainedInStructure and x.f.by_guid(gj).ContainedInStructure

    lp = ES.ler(x.f, gp)
    lj = ES.ler(x.f, gj)
    assert lp.pos_m == pytest.approx(1.2, abs=1e-5) and lp.largura == pytest.approx(0.80, abs=1e-5)
    assert lp.altura == pytest.approx(2.10, abs=1e-5) and lp.peitoril == pytest.approx(0.0, abs=1e-5)
    assert lp.abrir_esquerda is True and lp.dobradica_inicio is False
    assert lj.peitoril == pytest.approx(1.0, abs=1e-5) and lj.abrir_esquerda is False and lj.dobradica_inicio is True


@pytest.mark.parametrize("esq", ["IFC4", "IFC2X3"])
@pytest.mark.parametrize("ab,dob,op_esp", [
    (True, True, "SINGLE_SWING_RIGHT"),
    (True, False, "SINGLE_SWING_LEFT"),
    (False, True, "SINGLE_SWING_LEFT"),
    (False, False, "SINGLE_SWING_RIGHT"),
])
def test_03_quatro_combinacoes_d1_e_operation_type(novo, esq, ab, dob, op_esp):
    x = novo(casa(esq, "MILLIMETRE"), 1000.0)
    w, _ = _parede(x)
    g = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 2.5, 0.80, 2.10, 0.0, ab, dob, None),
                 fabrica=("Porta 80x210", "Madeira"))
    info = ES.ler(x.f, g)
    assert info.abrir_esquerda is ab and info.dobradica_inicio is dob
    if esq == "IFC4":
        assert x.f.by_guid(g).OperationType == op_esp
    _validar(x.f)


def test_04_05_boneca_bordas_e_sobreposicao(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, _ = _parede(x, (0, 0), (5, 0), alt=2.8)
    g1 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 0.60, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    assert ES.boneca(x.f, g1) == pytest.approx(0.20, abs=1e-6)
    ES.deslizar(x.s, x.h, g1, 4.40)
    assert ES.boneca(x.f, g1) == pytest.approx(0.20, abs=1e-6)
    ES.deslizar(x.s, x.h, g1, 2.50)
    assert ES.boneca(x.f, g1) == pytest.approx(2.10, abs=1e-6)

    foto = x.foto()
    # NaN, inf, bool, margem, peitoril negativo, topo > parede, sobreposicao
    for ruim in (
        ES.GeoEsquadria("porta", w, float("nan"), 0.80, 2.10, 0.0, True, True, None),
        ES.GeoEsquadria("porta", w, float("inf"), 0.80, 2.10, 0.0, True, True, None),
        ES.GeoEsquadria("porta", w, True, 0.80, 2.10, 0.0, True, True, None),
        ES.GeoEsquadria("porta", w, 1.00, True, 2.10, 0.0, True, True, None),
        ES.GeoEsquadria("porta", w, 1.00, 0.80, float("inf"), 0.0, True, True, None),
        ES.GeoEsquadria("porta", w, 1.00, 0.80, 2.10, False, True, True, None),
        ES.GeoEsquadria("porta", w, 0.30, 0.80, 2.10, 0.0, True, True, None),  # sai da parede
        ES.GeoEsquadria("porta", w, 1.00, 0.80, 2.10, -0.1, True, True, None),  # peitoril < 0
        ES.GeoEsquadria("janela", w, 1.00, 1.20, 1.20, 2.0, True, True, None),  # 2.0+1.2 > 2.8
        ES.GeoEsquadria("porta", w, 2.50, 0.80, 2.10, 0.0, True, True, None),  # sobrepoe g1
    ):
        with pytest.raises(ES.EsquadriaInvalida):
            ES.criar(x.s, x.h, ruim, fabrica=("Porta 80x210", "Madeira"))
    assert R.diferencas(x.foto(), foto) == []


def test_06_mudar_preserva_guid_sem_orfaos_e_undo(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    orfaos0 = _orfaos(x.f)
    w, _ = _parede(x)
    t70 = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[0])
    t90 = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[2])
    tj = ES.criar_tipo(x.s, x.h, "janela", *ES.FABRICA_JANELAS[0])
    g = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 2.0, 0.70, 2.10, 0.0, True, True, t70))
    op_g = x.f.by_guid(g).FillsVoids[0].RelatingOpeningElement.GlobalId
    foto0 = x.foto()
    with pytest.raises(ES.EsquadriaInvalida):
        ES.mudar(x.s, x.h, g, tipo=tj)  # categoria errada
    ES.mudar(x.s, x.h, g, tipo=t90, pos_m=2.5, peitoril=0.05, abrir_esquerda=False, dobradica_inicio=False)
    assert x.f.by_guid(g).FillsVoids[0].RelatingOpeningElement.GlobalId == op_g
    info = ES.ler(x.f, g)
    assert info.largura == pytest.approx(0.90) and info.pos_m == pytest.approx(2.5)
    assert info.peitoril == pytest.approx(0.05) and info.abrir_esquerda is False and info.dobradica_inicio is False
    for cls in ("IfcLocalPlacement", "IfcProductDefinitionShape", "IfcShapeRepresentation"):
        assert all(x.f.get_inverse(e) for e in x.f.by_type(cls))
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []


def test_07_deslizar_e_edicao_mover_lote_e_parede(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, _ = _parede(x, (0, 0), (6, 0))
    g1 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.0, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    g2 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 2.0, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    # Mover sozinha com componente normal (ignora dy)
    ED.mover(x.s, x.h, [g2], (1.0, 5.0, 0.0))
    assert ES.ler(x.f, g2).pos_m == pytest.approx(3.0, abs=1e-6)
    # Mover 2 portas vizinhas juntas no mesmo lote (+1.0 m)
    ED.mover(x.s, x.h, [g1, g2], (1.0, 0.0, 0.0))
    assert ES.ler(x.f, g1).pos_m == pytest.approx(2.0, abs=1e-6)
    assert ES.ler(x.f, g2).pos_m == pytest.approx(4.0, abs=1e-6)
    # Mover parede + propria porta juntas -> sem duplo deslocamento
    ED.mover(x.s, x.h, [w, g1], (0.0, 2.0, 0.0))
    assert ES.ler(x.f, g1).pos_m == pytest.approx(2.0, abs=1e-6)
    # Colisao ao deslizar g1 para cima de g2 recusa
    with pytest.raises(ES.EsquadriaInvalida):
        ED.mover(x.s, x.h, [g1], (2.0, 0.0, 0.0))
    _validar(x.f)


def test_08_09_10_importado_editar_tipo_travadas_e_apagar_fecha_vao(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    orfaos0 = _orfaos(x.f)
    w, tp_w = _parede(x, (0, 0), (5, 0))
    w2, _ = _parede(x, (0, 4), (5, 4), tp=tp_w)
    tp = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    g_ok = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.0, 0.80, 2.10, 0.0, True, True, tp))
    g_tr = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w2, 3.0, 0.80, 2.10, 0.0, True, True, tp))
    # Tornar g_tr travada (vao com perfil circular em w2)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="travar"):
        op_tr = esc.arquivo.by_guid(g_tr).FillsVoids[0].RelatingOpeningElement
        sol = op_tr.Representation.Representations[0].Items[0]
        velho_prof = sol.SweptArea
        pos2d = esc.arquivo.createIfcAxis2Placement2D(esc.arquivo.createIfcCartesianPoint((0.0, 0.0)))
        sol.SweptArea = esc.arquivo.createIfcCircleProfileDef("AREA", None, pos2d, 400.0)
        ES._limpar_velhos(esc.arquivo, [velho_prof])
    assert ES.reconhecer_editavel(x.f, g_ok).estado == "editavel"
    assert ES.reconhecer_editavel(x.f, g_tr).estado == "travada"
    with pytest.raises(ES.EsquadriaInvalida):
        ES.deslizar(x.s, x.h, g_tr, 3.5)

    # editar_tipo com travada: sem continuar -> TipoComTravadas; com continuar -> clona tipo antigo
    with pytest.raises(ES.TipoComTravadas):
        ES.editar_tipo(x.s, x.h, tp, largura=0.90)
    ES.editar_tipo(x.s, x.h, tp, largura=0.90, continuar_travadas=True)
    assert ES.ler(x.f, g_ok).largura == pytest.approx(0.90, abs=1e-5)
    assert len(x.f.by_type("IfcDoorType")) == 2

    # apagar g_ok fecha o vao exclusivo (so sobra o vao de g_tr em w2)
    foto_ap = x.foto()
    res = ED.apagar(x.s, x.h, [g_ok])
    assert ED.rotulo_apagar(res.contagem_por_classe) == "Apagar 1 porta"
    assert len(x.f.by_type("IfcOpeningElement")) == 1
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto_ap) == []


def test_11_grid_placement_em_op_e_em_porta(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, tp_w = _parede(x, (0, 0), (5, 0))
    w2, _ = _parede(x, (0, 4), (5, 4), tp=tp_w)
    tp = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    gp = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.5, 0.80, 2.10, 0.0, True, True, tp))
    ge = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w2, 1.5, 0.80, 2.10, 0.0, True, True, tp))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="grid"):
        f = esc.arquivo
        grid_pt = f.createIfcPointByDistanceExpression(0.0) if False else f.createIfcVirtualGridIntersection(
            [f.createIfcGridAxis("A", f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint((1.0, 0.0))]), True),
             f.createIfcGridAxis("1", f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint((0.0, 1.0))]), True)],
            (0.0, 0.0, 0.0),
        )
        op = f.by_guid(gp).FillsVoids[0].RelatingOpeningElement
        op.ObjectPlacement = f.createIfcGridPlacement(grid_pt, None)
        f.by_guid(ge).ObjectPlacement = f.createIfcGridPlacement(grid_pt, None)
    assert ES.reconhecer_editavel(x.f, gp) == ES.Reconhecimento("travada", "grade")
    assert ES.reconhecer_editavel(x.f, ge) == ES.Reconhecimento("travada", "grade")
    with pytest.raises(ES.EsquadriaInvalida, match="grade"):
        ED.mover(x.s, x.h, [gp], (0.5, 0.0, 0.0))
    with pytest.raises(ES.EsquadriaInvalida, match="grade"):
        ED.mover(x.s, x.h, [ge], (0.5, 0.0, 0.0))
    with pytest.raises(ES.TipoComTravadas) as exc:
        ES.editar_tipo(x.s, x.h, tp, largura=0.90)
    assert set(exc.value.lista) == {gp, ge}


def test_12_apagar_parede_com_porta_assembly_e_vao_compartilhado(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    orfaos0 = _orfaos(x.f)
    w, tp_w = _parede(x, (0, 0), (6, 0))
    w2, _ = _parede(x, (0, 4), (6, 4), tp=tp_w)
    g1 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.5, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    res_w = ED.apagar(x.s, x.h, [w])
    assert res_w.contagem_por_classe.get("IfcWall") == 1
    assert res_w.contagem_por_classe.get("IfcDoor") == 1
    assert len(x.f.by_type("IfcOpeningElement")) == 0
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)

    # Porta via IsDecomposedBy (IfcElementAssembly) em parede sobrevivente fecha o vão
    ga = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w2, 1.5, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="assembly"):
        f = esc.arquivo
        asm = f.create_entity("IfcElementAssembly", GlobalId=ifcopenshell.guid.new(), Name="Conj", **V._kw(f))
        PA._rel(f, "IfcRelAggregates", RelatingObject=asm, RelatedObjects=[f.by_guid(ga)])
        asm_g = asm.GlobalId
    ED.apagar(x.s, x.h, [asm_g])
    assert len(x.f.by_type("IfcDoor")) == 0
    assert len(x.f.by_type("IfcOpeningElement")) == 0
    _sem_orfaos(x.f, orfaos0)

    # Vão compartilhado: apagar 1 mantém, apagar 2 fecha
    gb = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w2, 3.0, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="compartilhar"):
        f = esc.arquivo
        op = f.by_guid(gb).FillsVoids[0].RelatingOpeningElement
        gb2_e = f.create_entity("IfcDoor", GlobalId=ifcopenshell.guid.new(), Name="Extra", **V._kw(f))
        PA._rel(f, "IfcRelFillsElement", RelatingOpeningElement=op, RelatedBuildingElement=gb2_e)
        gb2 = gb2_e.GlobalId
    ED.apagar(x.s, x.h, [gb])
    assert len(x.f.by_type("IfcOpeningElement")) == 1
    ED.apagar(x.s, x.h, [gb2])
    assert len(x.f.by_type("IfcOpeningElement")) == 0
    _sem_orfaos(x.f, orfaos0)


def test_13_vao_cisalhado_xdim_neg_extdir_none_e_vao_vazio_e_inclinada(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, tp_w = _parede(x, (0, 0), (6, 0))
    g1 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.5, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    g2 = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 3.5, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    # Vão vazio importado bloqueia sobreposição
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="vao_vazio"):
        f = esc.arquivo
        w_e = f.by_guid(w)
        op_v = f.create_entity("IfcOpeningElement", GlobalId=ifcopenshell.guid.new(), Name="Vão vazio", **V._kw(f))
        _, base = PA._base_parede(f, w_e)
        ES._gravar_vao(f, op_v, w_e, base, 5.0, 0.60, 1.0, 0.5)
        PA._rel(f, "IfcRelVoidsElement", RelatingBuildingElement=w_e, RelatedOpeningElement=op_v)
    with pytest.raises(ES.EsquadriaInvalida, match="cruza outro vão"):
        ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 5.0, 0.80, 2.10, 0.0, True, True, None),
                 fabrica=("Porta 80x210", "Madeira"))

    # Vão cisalhado (sol.Position -45° + ExtrudedDirection +45°)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="cisalhar"):
        f = esc.arquivo
        op = f.by_guid(g1).FillsVoids[0].RelatingOpeningElement
        sol = op.Representation.Representations[0].Items[0]
        c = math.sqrt(0.5)
        sol.Position = f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint((0.0, 0.0, 0.0)),
            f.createIfcDirection((0.0, -c, c)),
            f.createIfcDirection((1.0, 0.0, 0.0)),
        )
        sol.ExtrudedDirection = f.createIfcDirection((0.0, c, c))
        sol.SweptArea.YDim = 600.0
    assert ES.reconhecer_editavel(x.f, g1) == ES.Reconhecimento("travada", "perfil")

    # XDim negativo
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="xdim_neg"):
        f = esc.arquivo
        op = f.by_guid(g2).FillsVoids[0].RelatingOpeningElement
        op.Representation.Representations[0].Items[0].SweptArea.XDim = -800.0
    assert ES.reconhecer_editavel(x.f, g2) == ES.Reconhecimento("travada", "perfil")

    # ExtrudedDirection = None
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="ext_none"):
        f = esc.arquivo
        op = f.by_guid(g2).FillsVoids[0].RelatingOpeningElement
        sol = op.Representation.Representations[0].Items[0]
        sol.SweptArea.XDim = 800.0
        sol.ExtrudedDirection = None
    assert ES.reconhecer_editavel(x.f, g2) == ES.Reconhecimento("travada", "perfil")

    # Parede inclinada
    w_inc, _ = _parede(x, (0, 5), (5, 5), tp=tp_w)
    g_inc = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w_inc, 2.0, 0.80, 2.10, 0.0, True, True, None),
                     fabrica=("Porta 80x210", "Madeira"))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="inclinar"):
        f = esc.arquivo
        w_e = f.by_guid(w_inc)
        sol_w = [r for r in w_e.Representation.Representations if r.RepresentationIdentifier == "Body"][0].Items[0]
        sol_w.ExtrudedDirection = f.createIfcDirection((0.2, 0.0, 0.98))
    assert ES.reconhecer_editavel(x.f, g_inc) == ES.Reconhecimento("travada", "inclinada")


def test_14_mover_noop_normal_travada_parede_outro_nivel_e_undo(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, tp_w = _parede(x, (0, 0), (5, 3))  # parede rotacionada (0,0)->(5,3)
    w_outro, _ = _parede(x, (0, 6), (5, 6), tp=tp_w)
    g = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 2.0, 0.80, 2.10, 0.0, True, True, None),
                 fabrica=("Porta 80x210", "Madeira"))
    # Movimento puramente normal à parede (vetor (-3, 5, 0)) -> retorna None sem abrir transação
    ux, uy = 5.0 / math.hypot(5.0, 3.0), 3.0 / math.hypot(5.0, 3.0)
    foto0 = x.foto()
    assert ED.mover(x.s, x.h, [g], (-uy * 2.0, ux * 2.0, 0.0)) is None
    assert R.diferencas(x.foto(), foto0) == []

    # Porta em parede rotacionada + outra parede no mesmo lote
    ED.mover(x.s, x.h, [g, w_outro], (1.0, 0.0, 0.0))
    assert ES.ler(x.f, g).pos_m == pytest.approx(2.0 + ux, abs=1e-5)
    with x.s.escrever() as esc:
        assert x.h.desfazer(esc)
    assert R.diferencas(x.foto(), foto0) == []

    # Travada recusada em edicao.mover
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="travar"):
        op = esc.arquivo.by_guid(g).FillsVoids[0].RelatingOpeningElement
        pos2d = esc.arquivo.createIfcAxis2Placement2D(esc.arquivo.createIfcCartesianPoint((0.0, 0.0)))
        op.Representation.Representations[0].Items[0].SweptArea = esc.arquivo.createIfcCircleProfileDef("AREA", None, pos2d, 400.0)
    with pytest.raises(ES.EsquadriaInvalida):
        ED.mover(x.s, x.h, [g], (0.5, 0.0, 0.0))


def test_15_ifc2x3_editar_tipo_compartilhado_pset_e_material_none(novo):
    x = novo(casa("IFC2X3", "MILLIMETRE"), 1000.0)
    w, tp_w = _parede(x, (0, 0), (6, 0))
    w2, _ = _parede(x, (0, 4), (6, 4), tp=tp_w)
    t1 = ES.criar_tipo(x.s, x.h, "porta", "Porta A", 0.80, 2.10, "Madeira")
    t2 = ES.criar_tipo(x.s, x.h, "porta", "Porta B", 0.80, 2.10, "Madeira")
    g_ok = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.5, 0.80, 2.10, 0.0, True, True, t1))
    g_tr = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w2, 3.0, 0.80, 2.10, 0.0, True, True, t1))
    # Compartilhar Pset OBIM_Esquadria entre t1 e t2
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="compartilhar_ps"):
        f = esc.arquivo
        tp1, tp2 = f.by_guid(t1), f.by_guid(t2)
        velhos_ps = list(tp2.HasPropertySets or ())
        tp2.HasPropertySets = list(tp1.HasPropertySets)
        ES._limpar_velhos(f, velhos_ps)
        # Travar g_tr com IfcCircleProfileDef válido em IFC2X3
        op_tr = f.by_guid(g_tr).FillsVoids[0].RelatingOpeningElement
        sol_tr = op_tr.Representation.Representations[0].Items[0]
        velho_prof = sol_tr.SweptArea
        pos2d = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0)))
        sol_tr.SweptArea = f.createIfcCircleProfileDef("AREA", None, pos2d, 400.0)
        ES._limpar_velhos(f, [velho_prof])
    orfaos0 = _orfaos(x.f)
    ES.editar_tipo(x.s, x.h, t1, nome="Porta A2", largura=0.90, material=None, continuar_travadas=True)
    # t2 não é afetado pelo Pset compartilhado!
    info2 = next(t for t in ES.listar_tipos(x.f, "porta") if t.guid == t2)
    assert info2.largura == pytest.approx(0.80, abs=1e-5)
    assert ES.ler(x.f, g_ok).largura == pytest.approx(0.90, abs=1e-5)
    # Peça com o nome do tipo acompanha o tipo (PO, 2026-12-23; antes: ajuste 9, nome preservado)
    assert x.f.by_guid(g_ok).Name == "Porta A2"
    assert len(x.f.by_type("IfcDoorStyle")) == 3
    _sem_orfaos(x.f, orfaos0)
    _validar(x.f)


def test_16_mudar_importada_sem_pset_preserva_operation_type(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, _ = _parede(x, (0, 0), (5, 0))
    g = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 2.0, 0.80, 2.10, 0.0, True, True, None),
                 fabrica=("Porta 80x210", "Madeira"))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="importada"):
        f = esc.arquivo
        e = f.by_guid(g)
        e.OperationType = "DOUBLE_DOOR_SINGLE_SWING"
        for rel in list(e.IsDefinedBy or ()):
            if rel.is_a("IfcRelDefinesByProperties") and rel.RelatingPropertyDefinition.Name == "OBIM_Esquadria":
                f.remove(rel)
    foto0 = x.foto()
    assert ES.mudar(x.s, x.h, g, pos_m=2.0) is None
    assert R.diferencas(x.foto(), foto0) == []
    assert x.f.by_guid(g).OperationType == "DOUBLE_DOOR_SINGLE_SWING"
    ES.mudar(x.s, x.h, g, pos_m=2.5)
    assert x.f.by_guid(g).OperationType == "DOUBLE_DOOR_SINGLE_SWING"
    assert ES.ler(x.f, g).abrir_esquerda is None and ES.ler(x.f, g).dobradica_inicio is None
    _validar(x.f)


def test_17_editar_tipo_deduplica_related_objects(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, _ = _parede(x, (0, 0), (5, 0))
    tp = ES.criar_tipo(x.s, x.h, "porta", "Porta Dup", 0.80, 2.10, "Madeira")
    g_ok = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.5, 0.80, 2.10, 0.0, True, True, tp))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="dup_rel"):
        f = esc.arquivo
        tp_e = f.by_guid(tp)
        rel = next(r for r in f.by_type("IfcRelDefinesByType") if r.RelatingType == tp_e)
        rel.RelatedObjects = (*rel.RelatedObjects, f.by_guid(g_ok))
    ES.editar_tipo(x.s, x.h, tp, largura=0.90)
    assert ES.ler(x.f, g_ok).largura == pytest.approx(0.90, abs=1e-5)
