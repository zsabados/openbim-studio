# SPDX-License-Identifier: AGPL-3.0-or-later
"""Revisao Opus do grupo 2 (F2-DESEMP): hibrido de moveis e dedup de item mapeado."""
import ifcopenshell
import ifcopenshell.guid as G
import numpy as np
import pytest

import s06_t07_aux as S7
from obim_geometria import processo_malhas as PM
from openbim_app import paredes as PA
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_desemp_mover_oraculo_b import _andar_movel, _apagar, _mover
from test_f2_desemp_o2_3_hibrido_moveis_oraculo import _hibrido_ligado_padrao, casa_hibrida  # noqa: F401
from test_f2_v2d_c7_oraculo import _pastas_isoladas, abrir, erros, janela7  # noqa: F401


def _quieto(t):
    lig = t.lig
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert _aguardar(lambda: not lig._timer.isActive() and lig._chave is None and not lig.ocupada() and lig._completo is not None, 30.0)
    assert lig.aguardar(15.0)


def _caixas(t, *itens):
    """itens: (classe, x, y, z, dx, dy, dz) em metros, num passo so."""
    def fn(f):
        k = PA._k(f)
        es = [S7.caixa(f, c, "Nova", *(v * k for v in m)) for c, *m in itens]
        S7.conter(f, f.by_guid(t.niveis["Térreo"]), *es)
        return [e.GlobalId for e in es]
    gs = t.bruto(fn)
    _quieto(t)
    return gs


def test_movel_apagado_nao_volta_ao_reabrir(casa_hibrida):  # noqa: F811
    t = casa_hibrida
    _w, m = _caixas(t, ("IfcWall", 40, 5, 0, 3, .2, 2.8), ("IfcFurniture", 40, 0, 0, .5, .5, .7))  # passo misto: movel no completo
    _andar_movel(t, m, 1.0, 0.0)
    _quieto(t)
    _apagar(t, [m])
    _quieto(t)
    assert m not in t.lig.widget._completo
    t.w.fechar_aba(t.w.abas.indice_da_vista(t.lig.gid))
    t.lig = abrir(t)
    _quieto(t)
    assert m not in t.lig.widget._completo


@pytest.mark.parametrize("atrasado", [False, True], ids=["3D antes", "3D depois"])
def test_armario_aereo_nao_aparece(casa_hibrida, atrasado):  # noqa: F811
    """PO (F2-VISTAS 7, vale desde a S13): acima do corte nada aparece. Nao olha `_hibrido_guids`: se o 3D chega depois do
    passo, a peca oculta sai do hibrido; se chega antes, fica. A tela e a mesma."""
    t = casa_hibrida
    lig, presos, segura = t.lig, [], [atrasado]
    ao_lote = lig._ao_lote
    t.v.pecas_mudaram.disconnect(lig._ao_lote)
    t.v.pecas_mudaram.connect(lambda lote, rem: presos.append((lote, rem)) if segura[0] else ao_lote(lote, rem))
    g, = _caixas(t, ("IfcFurniture", 50, 0, 1.5, 1, .4, .6))
    segura[0] = False
    for x in presos:
        ao_lote(*x)
    _quieto(t)
    assert bool(presos) == atrasado and g in t.v._caixas, "pre-condicao: o 3D tem a peca"
    assert g not in lig.camada.guids() and g not in lig.widget._completo
    assert g not in {c.guid for c in lig.widget.comandos_desenho()}


def test_movel_criado_nao_deixa_paredes_na_leve(casa_hibrida):  # noqa: F811
    t = casa_hibrida
    _caixas(t, ("IfcFurniture", 50, 0, 0, 1, 1, .5))
    assert {t.A, t.B, t.D, t.X, t.N} <= set(t.lig.widget._completo)


def test_parede_com_3d_atrasado_e_movel_apagado(casa_hibrida):  # noqa: F811
    t = casa_hibrida
    lig, presos, segura = t.lig, [], [True]
    ao_lote = lig._ao_lote
    t.v.pecas_mudaram.disconnect(lig._ao_lote)
    t.v.pecas_mudaram.connect(lambda lote, rem: presos.append((lote, rem)) if segura[0] else ao_lote(lote, rem))
    _mover(t, [t.N], (0.5, 0.0, 0.0))
    assert _aguardar(lambda: lig._completo[0] == t.pr.historico.revisao and lig._chave is None and not lig._timer.isActive(), 20.0)
    _apagar(t, [t.San])
    assert t.w.aguardar_3d(15.0)
    segura[0] = False
    for x in presos:
        ao_lote(*x)
    _quieto(t)
    assert t.N in lig.widget._completo and not lig.simplificada()


def test_desfazer_apagar_parede_e_movel_ja_mexido(casa_hibrida):  # noqa: F811
    t = casa_hibrida
    w, m = _caixas(t, ("IfcWall", 40, 5, 0, 3, .2, 2.8), ("IfcFurniture", 40, 0, 0, .5, .5, .7))
    _andar_movel(t, m, 1.0, 0.0)
    _quieto(t)
    _apagar(t, [w, m])
    _quieto(t)
    assert not {w, m} & set(t.lig.widget._completo)
    t.w.desfazer_global()
    _quieto(t)
    assert {w, m} <= set(t.lig.widget._completo) and not t.lig.simplificada()


def test_movel_volta_de_nivel_junto_com_parede(casa_hibrida):  # noqa: F811
    t = casa_hibrida
    m, = _caixas(t, ("IfcFurniture", 40, 0, 0, .5, .5, .7))
    w, = _caixas(t, ("IfcWall", 40, 5, 0, 3, .2, 2.8))

    def levar(nivel, *gs):
        def fn(f):
            n = f.by_guid(t.niveis[nivel])
            for e in map(f.by_guid, gs):
                r = e.ContainedInStructure[0]
                r.RelatedElements = [x for x in r.RelatedElements if x != e]
                S7.conter(f, n, e)
                e.ObjectPlacement.PlacementRelTo = n.ObjectPlacement
        t.bruto(fn)
        _quieto(t)
    levar("Cobertura", m)
    levar("Cobertura", w)
    assert not {w, m} & set(t.lig.widget._completo)
    levar("Térreo", w, m)
    assert {w, m} <= set(t.lig.widget._completo) and not t.lig.simplificada()


def test_parte_de_conjunto_furado_nao_entra_no_dedup():
    f, (pav, _) = S7.estrutura("IFC4")
    k = PA._k(f)
    molde = S7.caixa(f, "IfcPlate", "molde", 0, 0, 0, k, .4 * k, .7 * k)
    corpo = next(r for r in molde.Representation.Representations if r.RepresentationIdentifier == "Body")
    pt = f.create_entity("IfcCartesianPoint", (0., 0., 0.))
    mapa = f.create_entity("IfcRepresentationMap", f.create_entity("IfcAxis2Placement3D", pt), corpo)

    def posto(classe, x, pai=None):
        e = f.create_entity(classe, G.new())
        ax = f.create_entity("IfcAxis2Placement3D", f.create_entity("IfcCartesianPoint", (x * k, 0., 0.)))
        e.ObjectPlacement = f.create_entity("IfcLocalPlacement", pai.ObjectPlacement if pai else None, ax)
        return e

    def peca(classe, x, pai):
        e = posto(classe, x, pai)
        op = f.create_entity("IfcCartesianTransformationOperator3D", None, None, pt, None, None)
        rep = f.create_entity("IfcShapeRepresentation", corpo.ContextOfItems, "Body", "MappedRepresentation",
                              [f.create_entity("IfcMappedItem", mapa, op)])
        e.Representation = f.create_entity("IfcProductDefinitionShape", None, None, [rep])
        return e

    partes, conjuntos = [], [posto("IfcElementAssembly", 5.0 * i) for i in range(2)]
    for c in conjuntos:
        ps = [peca("IfcPlate", 1.5 * j, c) for j in range(2)]
        f.create_entity("IfcRelAggregates", G.new(), RelatingObject=c, RelatedObjects=ps)
        partes += ps
    furo = peca("IfcOpeningElement", .3, conjuntos[1])
    f.create_entity("IfcRelVoidsElement", G.new(), RelatingBuildingElement=conjuntos[1], RelatedOpeningElement=furo)
    dedup, resto = PM._agrupar_mapeados(ifcopenshell, f, partes, 1.0 / k)
    assert [p.id() for g in dedup for p, _, _ in g["insts"]] == [p.id() for p in partes[:2]]
    assert resto == partes[2:]
