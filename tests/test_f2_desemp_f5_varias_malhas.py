# SPDX-License-Identifier: AGPL-3.0-or-later
"""Peça com mais de uma representação com malha: a carga do 3D mostra a mesma malha que a edição pequena."""
import ifcopenshell
import ifcopenshell.guid
import numpy as np
import pytest
from obim_geometria import processo_malhas as pm

from openbim_app.viewport.formato_malha import LoteMalha
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas

BIB = "hybrid-cgal-simple-opencascade"


def _modelo(reps, n=3):
    """`n` paredes; `reps` = [(identificador, lado do quadrado ou "area")]."""
    f = ifcopenshell.file(schema="IFC4")
    o = f.createIfcCartesianPoint((0.0, 0.0, 0.0))
    ax = f.createIfcAxis2Placement3D(o)
    c = f.createIfcGeometricRepresentationContext(None, "Model", 3, 1e-5, ax)
    f.createIfcProject(ifcopenshell.guid.new(), None, "p", None, None, None, None, [c],
                       f.createIfcUnitAssignment([f.createIfcSIUnit(None, "LENGTHUNIT", None, "METRE")]))
    subs = {i: f.createIfcGeometricRepresentationSubContext(i, "Model", None, None, None, None, c, None, "MODEL_VIEW", None)
            for i in dict.fromkeys(i for i, _ in reps)}

    def item(lado):
        if lado == "area":
            pts = [f.createIfcCartesianPoint(p) for p in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0), (-1.0, -1.0))]
            return "Annotation2D", f.createIfcAnnotationFillArea(f.createIfcPolyline(pts), None)
        p = f.createIfcRectangleProfileDef("AREA", None, f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0))), lado, lado)
        return "SweptSolid", f.createIfcExtrudedAreaSolid(p, ax, f.createIfcDirection((0.0, 0.0, 1.0)), 1.0)

    for k in range(n):
        rs = [f.createIfcShapeRepresentation(subs[i], i, *(lambda t, it: (t, [it]))(*item(lado))) for i, lado in reps]
        pos = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((10.0 * k, 0.0, 0.0)))
        f.createIfcWall(ifcopenshell.guid.new(), None, f"w{k}", None, None, f.createIfcLocalPlacement(None, pos),
                        f.createIfcProductDefinitionShape(None, None, rs), None)
    return f


def _tamanhos(pos):
    return tuple(np.round(np.ptp(pos, axis=0), 3).tolist())


@pytest.mark.parametrize("reps, lado", [
    ([("FootPrint", "area"), ("Body", 1.0)], 1.0),
    ([("Clearance", 2.0), ("Body", 1.0)], 1.0),
    ([("Body", 1.0), ("Facetation", 2.0)], 1.0),
    ([("Body", 1.0), ("Body", 2.0)], 2.0),
    ([("Body", 1.0)], 1.0),
])
def test_carga_mostra_a_mesma_malha_da_edicao(tmp_path, reps, lado):
    f = _modelo(reps, 12)
    esperado = {g: _tamanhos(pos) for _i, g, pos, *_ in pm.malhas_de_pecas(f, f.by_type("IfcWall"), BIB)}
    assert len(esperado) == 12 and set(esperado.values()) == {(lado, lado, 1.0)}
    arq = tmp_path / "m.ifc"
    f.write(str(arq))
    car = CarregadorMalhas(str(arq), threads=8)
    car.iniciar()
    obtido, ids = {}, []
    while True:
        x = car.obter(timeout=60.0)
        assert x is not None, "carga parada"
        if not isinstance(x, LoteMalha):
            break
        for ob in x.objetos:
            v = x.vertices["pos"][ob["primeiro_vertice"]:ob["primeiro_vertice"] + ob["n_vertices"]]
            obtido[bytes(ob["guid"]).decode()] = _tamanhos(v)
            ids.append(int(ob["id_step"]))
    assert x.estado == "concluido" and not x.sem_malha
    assert ids == sorted(set(ids)), "peça repetida ou fora de ordem"
    assert obtido == esperado
