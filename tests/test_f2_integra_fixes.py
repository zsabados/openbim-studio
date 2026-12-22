"""Achados 1 e 2 da revisão Opus do PR 239: filho preso ao placement da parede e vizinha que não regrava."""
import ifcopenshell.guid
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R

from openbim_app import edicao as ED
from openbim_app import esquadrias as ES
from openbim_app import estrutura as ET
from openbim_app import paredes as PA
from openbim_app import pisos as PS
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s04b_alcas import _eixo, _porta
from test_f2_s07_m1_oraculo import _n0, _orfaos, _parede, _sem_orfaos, _validar

OPS = {
    "alca_meio": lambda x, a: ED.mover_pontas(x.s, x.h, a, (0.0, -1.0), (4.0, -1.0)),
    "alca_ponta": lambda x, a: ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (5.0, 0.5)),
    "redim": lambda x, a: ED.redimensionar_parede(x.s, x.h, a, 5.0),
    "alinhar": lambda x, a: ED.alinhar(x.s, x.h, a, ((0.0, -1.0), (9.0, -1.0))),
    "girar": lambda x, a: ED.girar(x.s, x.h, [a], (0.0, 0.0), 0.3),
}


def _movel(x, parede, k):  # peça presa ao placement da parede, com rotação própria
    f = x.f
    with x.s.escrever() as e, x.h.transacao(e):
        m = f.create_entity("IfcFurnishingElement", ifcopenshell.guid.new(), f.by_guid(parede).OwnerHistory)
        m.ObjectPlacement = f.createIfcLocalPlacement(f.by_guid(parede).ObjectPlacement, f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint((1.0 * k, 0.2 * k, 0.1 * k)), f.createIfcDirection((0.0, 0.0, 1.0)),
            f.createIfcDirection((0.6, 0.8, 0.0))))
    return m.GlobalId


@pytest.mark.parametrize("porta", [False, True])
@pytest.mark.parametrize("op", OPS)
@pytest.mark.parametrize("esq,un,k", [("IFC2X3", "METRE", 1.0), ("IFC4", "MILLIMETRE", 1000.0)])
def test_filho_preso_segue_valido_e_parado(novo, esq, un, k, op, porta):  # noqa: F811
    x = novo(casa(esq, un), k)
    a, _ = _parede(x, (0.0, 0.0), (4.0, 0.0))
    if porta:
        _porta(x, a, 1.5)
    m = _movel(x, a, k)
    mundo = U.get_local_placement(x.f.by_guid(m).ObjectPlacement)
    orfaos, antes = _orfaos(x.f), x.foto()
    OPS[op](x, a)
    depois, pl = x.foto(), x.f.by_guid(m).ObjectPlacement
    numpy.testing.assert_allclose(U.get_local_placement(pl), mundo, atol=1e-6 * k)
    assert pl.PlacementRelTo == x.f.by_guid(a).ObjectPlacement
    _validar(x.f)
    _sem_orfaos(x.f, orfaos)
    with x.s.escrever() as e:
        x.h.desfazer(e)
    assert not R.diferencas(antes, x.foto())
    with x.s.escrever() as e:
        x.h.refazer(e)
    assert not R.diferencas(depois, x.foto())


def _sem_tipo(x, b):
    with x.s.escrever() as e, x.h.transacao(e):
        for r in list(x.f.by_guid(b).IsTypedBy):
            if len(r.RelatedObjects) > 1:
                r.RelatedObjects = [o for o in r.RelatedObjects if o.GlobalId != b]
            else:
                x.f.remove(r)


def _vao_vazio(x, b):
    p = _porta(x, b, 1.5)
    with x.s.escrever() as e, x.h.transacao(e):
        x.f.remove(x.f.by_guid(p).FillsVoids[0])


@pytest.mark.parametrize("estraga", [_sem_tipo, _vao_vazio])
def test_vizinha_que_nao_regrava_nao_acompanha_e_avisa(novo, estraga):  # noqa: F811
    x = novo(casa(), 1000.0)
    a, tp = _parede(x, (0.0, 0.0), (4.0, 0.0))
    b, _ = _parede(x, (4.0, 0.0), (4.0, 3.0), tp=tp)
    estraga(x, b)
    assert ED.canto_travado(x.f, a, (0.0, 0.0), (5.0, 0.0))
    assert not ED.canto_travado(x.f, a, (-1.0, 0.0), (4.0, 0.0))  # a ponta do canto não saiu
    assert ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (5.0, 0.0)) is not None
    assert _eixo(x.f, a) == pytest.approx((0, 0, 5, 0), abs=1e-6)
    assert _eixo(x.f, b) == pytest.approx((4, 0, 4, 3), abs=1e-6)


def _laje(x):
    reg = PS.Regiao(((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)), ())
    g = PS.criar(x.s, x.h, PS.GeoPiso(_n0(x.f), (reg,), 0.0, None, False), fabrica=("Laje 10 cm", [("Concreto", 0.1, "estrutura")]))
    return g, g


def _pilar(x):
    g = ET.criar_pilar(x.s, x.h, ET.GeoPilar(_n0(x.f), (1.0, 2.0), 0.0, 2.8, "retangular", 0.25, 0.4, None, 0.0, True, None), fabrica=("Pilar", "Concreto"))
    return g, g


def _viga(x):
    g = ET.criar_viga(x.s, x.h, ET.GeoViga(_n0(x.f), (1.0, 2.0), (4.0, 6.0), -0.1, 0.2, 0.4, None), fabrica=("Viga", "Concreto"))
    return g, g


def _porta_em(dono):
    def cria(x):
        a, _ = _parede(x, (0.0, 0.0), (4.0, 0.0))
        p = _porta(x, a, 1.5)
        return p, (p if dono == "porta" else x.f.by_guid(p).FillsVoids[0].RelatingOpeningElement.GlobalId)
    return cria


def _tipo_de(x, g):
    return x.f.by_guid(g).IsTypedBy[0].RelatingType if x.f.schema == "IFC4" else next(
        r.RelatingType for r in x.f.by_guid(g).IsDefinedBy if r.is_a("IfcRelDefinesByType"))


PECAS = {
    "piso_mudar": (_laje, lambda x, g: PS.mudar(x.s, x.h, g, deslocamento=0.2)),
    "piso_tipo": (_laje, lambda x, g: PS.editar_tipo(x.s, x.h, _tipo_de(x, g).GlobalId, camadas=[("Concreto", 0.2, "estrutura")])),
    "piso_mover": (_laje, lambda x, g: PS.mover(x.s, x.h, [g], (1.0, 1.0, 0.0))),
    "pilar_mudar": (_pilar, lambda x, g: ET.mudar_pilar(x.s, x.h, g, rotacao=30.0)),
    "pilar_tipo": (_pilar, lambda x, g: ET.editar_tipo_pilar(x.s, x.h, _tipo_de(x, g).GlobalId, largura=0.3)),
    "pilar_mover": (_pilar, lambda x, g: ET.mover_pilar(x.s, x.h, [g], (1.0, 1.0, 0.0))),
    "viga_mudar": (_viga, lambda x, g: ET.mudar_viga(x.s, x.h, g, deslocamento=-0.3)),
    "viga_tipo": (_viga, lambda x, g: ET.editar_tipo_viga(x.s, x.h, _tipo_de(x, g).GlobalId, altura=0.5)),
    "viga_mover": (_viga, lambda x, g: ET.mover_viga(x.s, x.h, [g], (1.0, 1.0, 0.0))),
    **{f"{d}_{n}": (_porta_em(d), op) for d in ("porta", "vao") for n, op in (
        ("mudar", lambda x, g: ES.mudar(x.s, x.h, g, pos_m=2.5)),
        ("tipo", lambda x, g: ES.editar_tipo(x.s, x.h, _tipo_de(x, g).GlobalId, largura=0.9)),
        ("parede", lambda x, g: ED.redimensionar_parede(x.s, x.h, x.f.by_guid(g).FillsVoids[0]
                    .RelatingOpeningElement.VoidsElements[0].RelatingBuildingElement.GlobalId, 5.0)))},
}


@pytest.mark.parametrize("caso", PECAS)
@pytest.mark.parametrize("esq,un,k", [("IFC2X3", "METRE", 1.0), ("IFC4", "MILLIMETRE", 1000.0)])
def test_preso_a_outra_peca_segue_valido_e_parado(novo, esq, un, k, caso):  # noqa: F811
    cria, op = PECAS[caso]
    x = novo(casa(esq, un), k)
    g, dono = cria(x)
    m = _movel(x, dono, k)  # peça qualquer presa ao placement de outra
    mundo = U.get_local_placement(x.f.by_guid(m).ObjectPlacement)
    orfaos, antes = _orfaos(x.f), x.foto()
    assert op(x, g) is not None
    depois, pl = x.foto(), x.f.by_guid(m).ObjectPlacement
    numpy.testing.assert_allclose(U.get_local_placement(pl), mundo, atol=1e-6 * k)  # peça solta não anda
    assert pl.PlacementRelTo.PlacesObject, "preso a um placement sem dono"
    _validar(x.f)
    _sem_orfaos(x.f, orfaos)
    with x.s.escrever() as e:
        x.h.desfazer(e)
    assert not R.diferencas(antes, x.foto())
    with x.s.escrever() as e:
        x.h.refazer(e)
    assert not R.diferencas(depois, x.foto())


def _par(x):
    a, tp = _parede(x, (0.0, 0.0), (4.0, 0.0))
    return a, tp


def _duas(cria):  # duas instâncias do mesmo tipo (parede, piso, pilar, viga)
    def f(x):
        a = cria(x)[0]
        with_tipo = _tipo_de(x, a).GlobalId
        if cria is _par:
            _parede(x, (0.0, 5.0), (4.0, 5.0), tp=with_tipo)
        elif cria is _laje:
            reg = PS.Regiao(((5.0, 0.0), (9.0, 0.0), (9.0, 3.0), (5.0, 3.0)), ())
            PS.criar(x.s, x.h, PS.GeoPiso(_n0(x.f), (reg,), 0.0, with_tipo, False))
        return with_tipo
    return f


def _tipo_vazio(x):  # piso apagado: o tipo fica sem instância
    g = _laje(x)[0]
    tp = _tipo_de(x, g).GlobalId
    ED.apagar(x.s, x.h, [g])
    return tp


TIPOS = {
    "piso_esp": (_duas(_laje), lambda x, t: PS.editar_tipo(x.s, x.h, t, camadas=[("Concreto", 0.2, "estrutura")])),
    "piso_mat": (_duas(_laje), lambda x, t: PS.editar_tipo(x.s, x.h, t, camadas=[("Aço", 0.1, "estrutura")])),
    "parede_esp": (_duas(_par), lambda x, t: PA.editar_tipo(x.s, x.h, t, "Nova", 0.2, "Tijolo")),
    "piso_vazio": (_tipo_vazio, lambda x, t: PS.editar_tipo(x.s, x.h, t, camadas=[("Concreto", 0.2, "estrutura")])),
}


@pytest.mark.parametrize("caso", TIPOS)
@pytest.mark.parametrize("esq,un,k", [("IFC2X3", "METRE", 1.0), ("IFC4", "MILLIMETRE", 1000.0)])
def test_editar_tipo_desfaz_e_refaz(novo, esq, un, k, caso):  # noqa: F811
    cria, op = TIPOS[caso]
    x = novo(casa(esq, un), k)
    tp = cria(x)
    antes = x.foto()
    assert op(x, tp) is not None
    depois = x.foto()
    _validar(x.f)
    for passo, esperado in ((x.h.desfazer, antes), (x.h.refazer, depois)):
        with x.s.escrever() as e:
            passo(e)
        assert not R.diferencas(esperado, x.foto())
