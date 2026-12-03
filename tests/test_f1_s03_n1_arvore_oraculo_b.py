# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S03-N1 (parte 2): mesmas regras e mutantes do arquivo principal (`test_f1_s03_n1_arvore_oraculo.py`); separado so pelo limite de 400 linhas por PR."""
from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from n1_apoio import *  # noqa: F403,E402
from n1_apoio import _m  # noqa: E402


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_globalid_repetido_conta_uma_vez(esquema):
    f, proj = novo(esquema)
    s, b = ent(f, "IfcSite", "S"), ent(f, "IfcBuilding", "B")
    agrega(f, proj, s), agrega(f, s, b)
    p = pav(f, b, "P", 0.0)
    gid = ifcopenshell.guid.compress("%032x" % 99)
    contem(f, p, ent(f, "IfcWall", "A", gid))
    contem(f, p, ent(f, "IfcWall", "A", gid))
    raiz = _m().construir_arvore(f)
    assert raiz.contagem == 1 and len(elementos(raiz)) == 1
    assert _m().guids_do_no(raiz) == (gid,)
    confere_contagens(raiz)


def _estrutura(esquema, sem_terreno, sem_edificio):
    f, proj = novo(esquema)
    pai = proj
    if not sem_terreno:
        s = ent(f, "IfcSite", "S")
        agrega(f, proj, s), (pai := s)
    if not sem_edificio:
        b = ent(f, "IfcBuilding", "B")
        agrega(f, pai, b), (pai := b)
    contem(f, pav(f, pai, "P", 0.0), ent(f, "IfcWall", "W"))
    return f


@pytest.mark.parametrize("esquema", ESQUEMAS)
@pytest.mark.parametrize(("sem_t", "sem_e", "niveis"), [
    (True, False, ["edificio", "pavimento"]),
    (False, True, ["terreno", "pavimento"]),
    (True, True, ["pavimento"]),
])
def test_falta_terreno_ou_edificio_sem_no_inventado(esquema, sem_t, sem_e, niveis):
    raiz = _m().construir_arvore(_estrutura(esquema, sem_t, sem_e))
    caminho, no = [], raiz
    while no.filhos and no.filhos[0].tipo != "categoria":
        assert len(no.filhos) == 1
        no = no.filhos[0]
        caminho.append(no.tipo)
    assert caminho == niveis
    assert raiz.contagem == 1 and not any(n.tipo == "sem_pavimento" for n in percorre(raiz))
    confere_contagens(raiz)


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_modelo_vazio_ou_sem_projeto(esquema):
    vazio = _m().No(tipo="projeto", nome="Sem nome", guid=None, classe=None, contagem=0, filhos=())
    assert _m().construir_arvore(ifcopenshell.file(schema=esquema)) == vazio
    f = ifcopenshell.file(schema=esquema)
    f.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Solta")
    assert _m().construir_arvore(f) == vazio
    f, proj = novo(esquema, nome=None)
    r = _m().construir_arvore(f)
    assert (r.tipo, r.nome, r.guid, r.contagem, r.filhos) == ("projeto", "Sem nome", proj.GlobalId, 0, ())


def test_no_e_imutavel():
    n = _m().construir_arvore(modelo_completo("IFC4"))
    with pytest.raises(dataclasses.FrozenInstanceError):
        n.nome = "x"
    assert dataclasses.is_dataclass(n)


# ---------------------------------------------------------------- filtro
@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_filtro_por_classe_remove_vazios_e_recalcula(esquema):
    m = _m()
    raiz = m.construir_arvore(modelo_completo(esquema))
    antes = resumo(raiz)
    r = m.filtrar_classes(raiz, {"IfcWall"})
    assert (r.tipo, r.nome, r.contagem) == ("projeto", "Casa Teste", 6)
    terrenos, sem = divide(r)
    assert terrenos == (N("terreno", "Terreno A", 4, N("edificio", "Bloco 1", 4,
                                                       N("pavimento", "Terreo", 4, C("IfcWall", "IfcWall", "Parede A", "Parede B", "Parede na sala")))),)
    assert sem == [N("sem_pavimento", "Sem pavimento", 2, C("IfcWall", "Parede em sala solta", "Solta"))]
    confere_contagens(r)
    assert resumo(raiz) == antes == resumo(m.construir_arvore(modelo_completo(esquema)))  # original intacto


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_filtro_varias_classes_e_sem_pavimento_some(esquema):
    m = _m()
    r = m.filtrar_classes(m.construir_arvore(modelo_completo(esquema)), frozenset({"IfcDoor", "IfcSlab"}))
    assert r.contagem == 3
    assert [n.nome for n in percorre(r) if n.tipo == "pavimento"] == ["Terreo", "Cobertura", "B Terreo"]
    assert [n.nome for n in percorre(r) if n.tipo == "pavimento" and n.nome == "Terreo"] and not any(
        n.tipo == "sem_pavimento" for n in percorre(r))
    assert {n.classe for n in elementos(r)} == {"IfcDoor", "IfcSlab"}
    confere_contagens(r)


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_filtro_none_igual_e_vazio_deixa_so_raiz(esquema):
    m = _m()
    raiz = m.construir_arvore(modelo_completo(esquema))
    assert m.filtrar_classes(raiz, None) == raiz
    for classes in (set(), {"IfcInexistente"}):
        r = m.filtrar_classes(raiz, classes)
        assert (r.tipo, r.nome, r.guid, r.contagem, r.filhos) == ("projeto", "Casa Teste", raiz.guid, 0, ())
    assert resumo(raiz) == resumo(m.construir_arvore(modelo_completo(esquema)))


# ---------------------------------------------------------------- guids_do_no
@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_guids_do_no(esquema):
    m = _m()
    raiz = m.construir_arvore(modelo_completo(esquema))
    todos = tuple(e.guid for e in elementos(raiz))
    assert m.guids_do_no(raiz) == todos and len(todos) == 13 == len(set(todos))
    terreo = [n for n in percorre(raiz) if n.tipo == "pavimento" and n.nome == "Terreo"][0]
    paredes = terreo.filhos[-1]
    assert paredes.classe == "IfcWall"
    assert m.guids_do_no(paredes) == tuple(e.guid for e in paredes.filhos) and len(m.guids_do_no(paredes)) == 4
    assert m.guids_do_no(terreo) == tuple(e.guid for e in elementos(terreo)) and len(m.guids_do_no(terreo)) == 7
    el = paredes.filhos[0]
    assert m.guids_do_no(el) == (el.guid,)
    assert m.guids_do_no(m.filtrar_classes(raiz, {"IfcDoor"})) == tuple(
        e.guid for e in elementos(raiz) if e.classe == "IfcDoor")


def test_guids_do_no_sem_repeticao_em_arvore_montada_a_mao():
    m = _m()
    e = lambda g: m.No("elemento", "x", g, "IfcWall", 1, ())  # noqa: E731
    cat = m.No("categoria", "IfcWall", None, "IfcWall", 3, (e("A"), e("B"), e("A")))
    assert m.guids_do_no(cat) == ("A", "B")


# ---------------------------------------------------------------- invariantes do modelo e do modulo
@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_construir_arvore_nao_altera_o_modelo(esquema, tmp_path):
    f = modelo_completo(esquema)
    antes = sha(f, tmp_path / "a.ifc")
    n_ent = len(list(f))
    _m().construir_arvore(f)
    _m().filtrar_classes(_m().construir_arvore(f), {"IfcWall"})
    assert len(list(f)) == n_ent
    assert sha(f, tmp_path / "b.ifc") == antes


def test_modulo_sem_qt_nem_obimcore():
    codigo = (f"import sys; sys.path.insert(0, {str(APP)!r}); import openbim_app.arvore_modelo; "
              "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('PySide6', 'shiboken6', 'obimcore')); "
              "print('MAU', bad) if bad else print('OK')")
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and r.stdout.strip() == "OK", r.stdout + r.stderr


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_cinco_mil_elementos_em_menos_de_1s(esquema):
    f = ifcopenshell.file(schema=esquema)
    proj = f.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="Grande")
    site = f.create_entity("IfcSite", GlobalId=ifcopenshell.guid.new(), Name="S")
    bld = f.create_entity("IfcBuilding", GlobalId=ifcopenshell.guid.new(), Name="B")
    for pai, filho in ((proj, site), (site, bld)):
        f.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=pai, RelatedObjects=[filho])
    pavs = [f.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name=f"P{i}", Elevation=float(i)) for i in range(10)]
    f.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=bld, RelatedObjects=pavs)
    classes = ["IfcWall", "IfcDoor", "IfcSlab", "IfcBeam", "IfcColumn"]
    for i, p in enumerate(pavs):
        itens = [f.create_entity(classes[k % 5], GlobalId=ifcopenshell.guid.new(), Name=f"E{i}-{k}") for k in range(500)]
        f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatingStructure=p, RelatedElements=itens)
    m = _m()
    t0 = time.perf_counter()
    raiz = m.construir_arvore(f)
    dt = time.perf_counter() - t0
    assert raiz.contagem == 5000 and len(elementos(raiz)) == 5000
    assert dt < 1.0, f"{dt:.2f}s"


@pytest.mark.skipif(not os.environ.get("OBIM_IFC_REF"), reason="sem OBIM_IFC_REF")
def test_ifc_real_soma_dos_pavimentos_e_sem_pavimento():
    f = ifcopenshell.open(os.environ["OBIM_IFC_REF"])
    esperado = set()
    for p in f.by_type("IfcProduct"):
        if p.is_a() in ESPACIAIS or p.is_a("IfcOpeningElement"):
            continue
        pai = next((r.RelatingObject for r in (p.Decomposes or ()) if r.is_a("IfcRelAggregates")), None)
        if pai is not None and pai.is_a() not in ESPACIAIS:
            continue  # parte agregada a elemento (regra 5)
        esperado.add(p.GlobalId)
    raiz = _m().construir_arvore(f)
    soma = sum(n.contagem for n in percorre(raiz) if n.tipo in ("pavimento", "sem_pavimento"))
    assert soma == len(esperado) == raiz.contagem
    confere_contagens(raiz)
