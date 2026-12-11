# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C4: a vista (IfcAnnotation DRAWING) fica fora do 3D, da arvore e das camadas (oraculo).

- 3D: nenhuma IfcAnnotation e convertida, seja vista ou nao.
- Arvore e camadas: so a vista sai; IfcAnnotation que nao e vista continua.
- Cache: arquivo ja aberto antes do filtro nao traz a caixa de volta.
"""
import time

import ifcopenshell
import ifcopenshell.api
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import vistas_ifc
from openbim_app.arvore_modelo import construir_arvore
from openbim_app.arvore_painel import mapa_elementos
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, ResumoCarga
from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_ui import PopoverCamadas


def _gerar(caminho, com_nota):
    """1 parede + 1 vista no pavimento + 1 vista solta; com_nota: + IfcAnnotation comum com geometria."""
    api = ifcopenshell.api.run
    f = api("project.create_file", version="IFC4")
    projeto = api("root.create_entity", f, ifc_class="IfcProject", name="Teste")
    api("unit.assign_unit", f)  # milimetro
    ctx = api("context.add_context", f, context_type="Model")
    corpo = api("context.add_context", f, context_type="Model", context_identifier="Body",
                target_view="MODEL_VIEW", parent=ctx)
    pav = api("root.create_entity", f, ifc_class="IfcBuildingStorey", name="Terreo")
    api("aggregate.assign_object", f, products=[pav], relating_object=projeto)

    def peca(classe):
        p = api("root.create_entity", f, ifc_class=classe, name=classe)
        rep = api("geometry.add_wall_representation", f, context=corpo, length=3.0, height=2.8, thickness=0.15)
        api("geometry.assign_representation", f, product=p, representation=rep)
        api("geometry.edit_object_placement", f, product=p)
        api("spatial.assign_container", f, products=[p], relating_structure=pav)
        return p.GlobalId

    ids = {"parede": peca("IfcWall"), "nota": peca("IfcAnnotation") if com_nota else None}
    medidas = (10000.0, 10000.0, 3000.0)
    ids["vista"] = vistas_ifc.criar_vista(f, "Planta", "PLANTA", tamanho=medidas)
    api("spatial.assign_container", f, products=[f.by_guid(ids["vista"])], relating_structure=pav)
    ids["solta"] = vistas_ifc.criar_vista(f, "Planta solta", "PLANTA", tamanho=medidas)  # sem pavimento
    f.write(str(caminho))
    return str(caminho), ids


@pytest.fixture(scope="module", params=[False, True], ids=["so_vista", "vista_e_nota"])
def modelo(request, tmp_path_factory):
    return _gerar(tmp_path_factory.mktemp("c4") / "c4.ifc", request.param)


def _no_3d(caminho, **kw):
    """(guids anunciados por produtos(), guids com malha nos lotes)."""
    car = CarregadorMalhas(caminho, **kw)
    car.iniciar()
    malhas, fim = set(), time.perf_counter() + 120
    try:
        while time.perf_counter() < fim:
            x = car.obter(timeout=0.05)
            if isinstance(x, ResumoCarga):
                assert x.estado == "concluido" and x.erro is None
                return set(car.produtos()), malhas
            if x is not None:
                malhas.update(g.decode("ascii") for g in x.objetos["guid"])
        raise AssertionError("carga nao terminou no tempo")
    finally:
        car.cancelar()


def test_3d_recebe_so_a_parede(modelo):
    caminho, ids = modelo
    produtos, malhas = _no_3d(caminho)
    assert malhas == {ids["parede"]}
    assert produtos == {ids["parede"]}


def test_arvore_e_camadas_sem_a_vista(modelo):
    caminho, ids = modelo
    QApplication.instance() or QApplication([])
    raiz = construir_arvore(ifcopenshell.open(caminho))
    elementos = mapa_elementos(raiz)  # e o que a janela entrega as camadas
    esperado = {ids["parede"]} | ({ids["nota"]} if ids["nota"] else set())
    assert set(elementos) == esperado
    assert raiz.contagem == len(esperado)
    assert "sem_pavimento" not in [n.tipo for n in raiz.filhos]  # a vista solta nao cria o grupo
    camadas = PopoverCamadas(Visibilidade({g: c for g, (_, c) in elementos.items()}, elementos), elementos)
    assert camadas.rotulo_contagem("IfcWall") == "1"
    if ids["nota"]:
        assert elementos[ids["nota"]][1] == "IfcAnnotation"
        assert camadas.rotulo_contagem("IfcAnnotation") == "1"  # so a nota, sem as 2 vistas


def test_reabrir_depois_de_carga_sem_filtro_nao_traz_a_caixa(modelo):
    caminho, ids = modelo
    antigo = ("IfcFeatureElementSubtraction", "IfcSpace")  # o filtro de antes do C4
    _, malhas_antes = _no_3d(caminho, excluir=antigo)
    assert {ids["parede"], ids["vista"], ids["solta"]} <= malhas_antes  # premissa: sem filtro a caixa aparece
    if ids["nota"]:
        assert ids["nota"] in malhas_antes
    assert _no_3d(caminho) == ({ids["parede"]}, {ids["parede"]})
