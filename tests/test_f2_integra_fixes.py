"""Achados 1 e 2 da revisão Opus do PR 239: filho preso ao placement da parede e vizinha que não regrava."""
import ifcopenshell.guid
import ifcopenshell.util.placement as U
import numpy
import pytest
import s05_conteudo_aux as R

from openbim_app import edicao as ED
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s04b_alcas import _eixo, _porta
from test_f2_s07_m1_oraculo import _orfaos, _parede, _sem_orfaos, _validar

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
