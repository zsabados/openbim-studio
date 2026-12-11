# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C2: construir o IFC do projeto novo em memoria (oraculo, Opus).

Contrato: `novo_projeto.construir(modelo, nome_projeto, idioma) -> ifcopenshell.file`, sem Qt.
Fixado aqui alem do cartao: cadeia projeto > terreno > edificio > pavimentos por agregacao;
um so contexto Model com um subcontexto Body; ordem dos pavimentos pela cota; unidade de
comprimento do arquivo = `length_unit`; nome da planta = `plan_views.name` com `{storey}` trocado.
"""
import dataclasses
import os
import subprocess
import sys
import time
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element as UE
import ifcopenshell.util.placement as UP
import ifcopenshell.util.unit as UU
import ifcopenshell.validate
import pytest

from openbim_app import novo_projeto as np
from openbim_app import vistas_ifc
from openbim_app.desenho import planta, selecao

PASTA = Path(np.__file__).parent / "modelos_projeto"
TOL = 1e-9


def _modelo(arquivo, **troca):
    m = np.ler_modelo(PASTA / arquivo)
    return dataclasses.replace(m, **troca) if troca else m


def _subsolo():  # 3 pavimentos, cota negativa: nada de 2 pavimentos fixos no codigo
    return ({"name": "Subsolo", "elevation": -2.5}, {"name": "Térreo", "elevation": 0.0},
            {"name": "Cobertura", "elevation": 3.0})


CASOS = [
    ("brasil.json", {}, "pt_BR"),
    ("brasil.json", {"length_unit": "METRE"}, "pt_BR"),
    ("brasil.json", {"length_unit": "METRE", "storeys": _subsolo()}, "pt_BR"),
    ("generico.json", {}, "pt_BR"),
    ("generico.json", {}, "en"),
]
IDS = ["brasil-mm", "brasil-m", "brasil-3pav", "generico-pt_BR", "generico-en"]


@pytest.fixture(params=CASOS, ids=IDS)
def caso(request):
    arquivo, troca, idioma = request.param
    m = _modelo(arquivo, **troca)
    t = time.perf_counter()
    f = np.construir(m, "Casa Teste", idioma)
    print(f"construir {request.node.callspec.id}: {time.perf_counter() - t:.3f} s")  # informativo
    return m, idioma, f


def _pavimentos(f):
    return sorted(f.by_type("IfcBuildingStorey"), key=lambda p: p.Elevation)


def _nome_planta(m, idioma, pavimento):
    return np.texto(m.plan_views["name"], idioma).replace("{storey}", pavimento)


def test_valida_sem_erros_com_regras_express(caso):
    _, _, f = caso
    assert isinstance(f, ifcopenshell.file) and f.schema == "IFC4"
    registro = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, registro, express_rules=True)
    assert registro.statements == []


def test_estrutura_e_agregacao(caso):
    m, idioma, f = caso
    [projeto] = f.by_type("IfcProject")
    [terreno] = f.by_type("IfcSite")
    [edificio] = f.by_type("IfcBuilding")
    assert projeto.Name == "Casa Teste"
    assert terreno.Name == np.texto(m.site, idioma)
    assert edificio.Name == np.texto(m.building, idioma)
    assert UE.get_aggregate(terreno) == projeto
    assert UE.get_aggregate(edificio) == terreno
    pavs = _pavimentos(f)
    assert [p.Name for p in pavs] == [np.texto(s["name"], idioma) for s in m.storeys]
    assert all(UE.get_aggregate(p) == edificio for p in pavs)
    for obj in (terreno, edificio):  # na origem
        if obj.ObjectPlacement is not None:
            assert max(abs(x) for x in UP.get_local_placement(obj.ObjectPlacement)[:3, 3]) < TOL


def test_contextos_model_e_body_unicos(caso):
    _, _, f = caso
    raiz = [c for c in f.by_type("IfcGeometricRepresentationContext")
            if c.is_a() == "IfcGeometricRepresentationContext" and c.ContextType == "Model"]
    assert len(raiz) == 1  # criar_vista nao pode ter criado um segundo
    corpo = [c for c in f.by_type("IfcGeometricRepresentationSubContext")
             if c.ContextIdentifier == "Body" and c.ContextType == "Model"]
    assert len(corpo) == 1 and corpo[0].ParentContext == raiz[0]


def test_unidade_e_cotas(caso):
    m, _, f = caso
    escala = UU.calculate_unit_scale(f)
    assert escala == pytest.approx({"MILLIMETRE": 0.001, "METRE": 1.0}[m.length_unit], abs=1e-15)
    pavs = _pavimentos(f)
    assert len(pavs) == len(m.storeys)
    for pav, s in zip(pavs, m.storeys):
        assert pav.Elevation * escala == pytest.approx(s["elevation"], abs=TOL)
        assert pav.ObjectPlacement is not None
        z = UP.get_local_placement(pav.ObjectPlacement)[2, 3]
        assert z * escala == pytest.approx(s["elevation"], abs=TOL)


def test_cotas_brasil_em_mm_no_arquivo():
    f = np.construir(_modelo("brasil.json"), "X", "pt_BR")
    assert [p.Elevation for p in _pavimentos(f)] == pytest.approx([0.0, 3000.0], abs=TOL)


def test_materiais(caso):
    m, idioma, f = caso
    mats = f.by_type("IfcMaterial")
    pares = [(x.Name, x.Category) for x in mats]
    assert len(set(pares)) == len(pares) == len(m.materials)
    assert set(pares) == {(np.texto(x["name"], idioma), x["category"]) for x in m.materials}


def test_uma_planta_por_pavimento(caso):
    m, idioma, f = caso
    vistas = vistas_ifc.listar_vistas(f)
    assert len(vistas) == len(m.storeys)
    for pav in _pavimentos(f):
        doca = [v for v in vistas
                if selecao._resolver_pavimento(f, f.by_guid(v["gid"]), None) == pav]
        assert len(doca) == 1, pav.Name
        v = doca[0]
        assert v["tipo"] == "PLANTA" and v["escala"] == "1:50"
        assert v["nome"] == _nome_planta(m, idioma, pav.Name)


def test_nomes_fixos_do_cartao():
    br = np.construir(_modelo("brasil.json"), "X", "pt_BR")
    assert sorted(v["nome"] for v in vistas_ifc.listar_vistas(br)) == ["Planta Cobertura", "Planta Térreo"]
    for idioma, nomes in (("en", ["Level 0", "Level 1"]), ("pt_BR", ["Nível 0", "Nível 1"])):
        f = np.construir(_modelo("generico.json"), "X", idioma)
        assert [p.Name for p in _pavimentos(f)] == nomes


def test_planta_de_pavimento_vazio_da_svg_vazio(caso):
    _, _, f = caso
    for v in vistas_ifc.listar_vistas(f):
        r = planta.gerar_planta(f, v["gid"])
        assert r.svg == planta._SVG_VAZIO and r.n_paths == 0


def test_globalids_unicos_no_arquivo_e_entre_chamadas():
    m = _modelo("brasil.json")
    ids = []
    for _ in range(2):
        f = np.construir(m, "X", "pt_BR")
        um = [e.GlobalId for e in f.by_type("IfcRoot")]
        assert len(um) == len(set(um))
        ids += um
    assert len(ids) == len(set(ids))


def test_idioma_nao_vaza_entre_chamadas():
    m = _modelo("generico.json")
    pt = np.construir(m, "X", "pt_BR")
    en = np.construir(m, "X", "en")
    assert {x.Name for x in en.by_type("IfcMaterial")} == {np.texto(x["name"], "en") for x in m.materials}
    assert [p.Name for p in _pavimentos(pt)] == ["Nível 0", "Nível 1"]


def test_sem_qt():
    codigo = (
        "import sys\n"
        "from openbim_app import novo_projeto as np\n"
        "m = np.listar_modelos()[0]\n"
        "np.construir(m, 'X', 'pt_BR')\n"
        "assert not [k for k in sys.modules if k.startswith(('PySide6', 'shiboken6'))], 'Qt carregado'\n"
    )
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
