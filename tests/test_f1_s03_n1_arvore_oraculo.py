# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S03-N1: arvore do modelo (`openbim_app.arvore_modelo`).

Oraculo: modelos sinteticos pequenos montados com `ifcopenshell` (criacao direta de entidades e relacoes; a API exige usuario no IFC2X3) (IFC2X3 e IFC4) e a arvore esperada escrita a mao,
campo a campo (tipo, nome, classe, contagem, ordem). Invariantes gerais (contagem = elementos abaixo; GlobalId dos nos)
sao conferidos por um percorredor independente, escrito aqui.

Pontos de leitura do cartao fixados por este teste (o implementador deve seguir):
- IfcSpace ligado ao pavimento por IfcRelAggregates (sem conteiner) fica no pavimento; IfcSpace solto vai a `sem_pavimento`.
- Modelo sem IfcProject: raiz projeto vazia (contagem 0, sem filhos), mesmo que existam produtos.
- `filtrar_classes(raiz, None)` devolve arvore igual a recebida (nenhum ramo vazio some).
- A posicao do no `sem_pavimento` entre os filhos da raiz nao e fixada (o teste procura por tipo).
- Casos com `OBIM_IFC_REF`: parte agregada a elemento (regra 5) nao entra na soma esperada.

Mutantes que este teste deve matar:
 1. nao ordenar pavimentos por elevacao (ou por nome no empate; sem elevacao nao vai por ultimo);
 2. listar IfcOpeningElement (contido ou solto);
 3. contar/listar parte agregada (IfcBuildingElementPart sob elemento, com ou sem conteiner);
 4. ignorar IfcSpace (ou IfcAnnotation) como elemento;
 5. elemento em IfcSpace nao subir ate o pavimento (vai a sem_pavimento ou se perde);
 6. filtro que nao recalcula contagem (pavimento, edificio, terreno, raiz);
 7. filtro que deixa ramo vazio, ou que remove a raiz;
 8. filtro que muda a arvore original;
 9. GlobalId repetido contado 2x (arvore ou guids_do_no);
10. ordem de categorias/elementos fora do pedido (nome vazio nao vira nome da classe, sem desempate por GlobalId);
11. Site ou Building ausente gerando no vazio inventado;
12. construir_arvore alterando o modelo (hash do arquivo muda);
13. importar PySide6/obimcore; arvore quadratica (5 mil elementos em mais de 1 s).
"""
from __future__ import annotations

import dataclasses
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ifcopenshell = pytest.importorskip("ifcopenshell")
import ifcopenshell.guid  # noqa: E402

APP = Path(__file__).resolve().parent.parent / "app"
ESQUEMAS = ["IFC2X3", "IFC4"]
ESPACIAIS = ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey")


def _m():
    import importlib

    return importlib.import_module("openbim_app.arvore_modelo")



# ---------------------------------------------------------------- montagem do modelo
def novo(esquema, nome="Casa Teste"):
    f = ifcopenshell.file(schema=esquema)  # criacao direta: no IFC2X3 a API exige OwnerHistory/usuario
    return f, f.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name=nome)


def ent(f, classe, nome=None, guid=None):
    return f.create_entity(classe, GlobalId=guid or ifcopenshell.guid.new(), Name=nome)


def agrega(f, pai, filho):
    f.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=pai, RelatedObjects=[filho])


def contem(f, estrutura, prod):
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatingStructure=estrutura,
                    RelatedElements=[prod])


def pav(f, edif, nome, cota):
    p = ent(f, "IfcBuildingStorey", nome)
    p.Elevation = cota
    agrega(f, edif, p)
    return p


def modelo_completo(esquema):
    f, proj = novo(esquema)
    tb = ent(f, "IfcSite", "Terreno B")  # criados/ligados fora de ordem
    ta = ent(f, "IfcSite", "Terreno A")
    agrega(f, proj, tb), agrega(f, proj, ta)
    b2, b1 = ent(f, "IfcBuilding", "Bloco 2"), ent(f, "IfcBuilding", "Bloco 1")
    ub = ent(f, "IfcBuilding", "Unico")
    agrega(f, tb, ub)
    agrega(f, ta, b2), agrega(f, ta, b1)
    pav(f, b2, "Bloco2 Terreo", 0.0)
    cob, ter = pav(f, b1, "Cobertura", 6.0), pav(f, b1, "Terreo", 0.0)
    sz, sub = pav(f, b1, "Sem cota Z", None), pav(f, b1, "Subsolo", -3.0)
    sa, vaz = pav(f, b1, "Sem cota A", None), pav(f, b1, "Vazio", 3.0)
    btr = pav(f, ub, "B Terreo", 0.0)
    pb, pa = ent(f, "IfcWall", "Parede B"), ent(f, "IfcWall", "Parede A")
    anon = ent(f, "IfcWall")
    sala = ent(f, "IfcSpace", "Sala")
    agrega(f, ter, sala)
    na_sala = ent(f, "IfcWall", "Parede na sala")
    for e in (pb, pa, anon, ent(f, "IfcDoor", "Porta 1"), ent(f, "IfcAnnotation", "Cota"), ent(f, "IfcOpeningElement", "Vao")):
        contem(f, ter, e)
    contem(f, sala, na_sala)
    agrega(f, pa, ent(f, "IfcBuildingElementPart", "Parte sem conteiner"))
    p2 = ent(f, "IfcBuildingElementPart", "Parte com conteiner")
    agrega(f, pb, p2), contem(f, ter, p2)
    contem(f, cob, ent(f, "IfcSlab", "Laje"))
    contem(f, sub, ent(f, "IfcColumn", "Pilar"))
    contem(f, btr, ent(f, "IfcDoor", "Porta B"))
    ent(f, "IfcWall", "Solta")  # sem conteiner
    ent(f, "IfcOpeningElement", "Vao solto")
    solta = ent(f, "IfcSpace", "Sala solta")  # sem pavimento
    contem(f, solta, ent(f, "IfcWall", "Parede em sala solta"))
    assert sz and sa and vaz
    return f


# ---------------------------------------------------------------- arvore esperada e ajudantes
def N(tipo, nome, contagem, *filhos, classe=None):
    return (tipo, nome, classe, contagem, tuple(filhos))


def E(classe, nome):
    return N("elemento", nome, 1, classe=classe)


def C(classe, *elementos):
    return N("categoria", classe, len(elementos), *[E(classe, n) for n in elementos], classe=classe)


def resumo(no):
    return (no.tipo, no.nome, no.classe, no.contagem, tuple(resumo(x) for x in no.filhos))


ESPERADO_TERREO = N("pavimento", "Terreo", 7, C("IfcAnnotation", "Cota"), C("IfcDoor", "Porta 1"), C("IfcSpace", "Sala"),
                    C("IfcWall", "IfcWall", "Parede A", "Parede B", "Parede na sala"))
ESPERADO_TERRENOS = (
    N("terreno", "Terreno A", 9,
      N("edificio", "Bloco 1", 9,
        N("pavimento", "Subsolo", 1, C("IfcColumn", "Pilar")),
        ESPERADO_TERREO,
        N("pavimento", "Vazio", 0),
        N("pavimento", "Cobertura", 1, C("IfcSlab", "Laje")),
        N("pavimento", "Sem cota A", 0),
        N("pavimento", "Sem cota Z", 0)),
      N("edificio", "Bloco 2", 0, N("pavimento", "Bloco2 Terreo", 0))),
    N("terreno", "Terreno B", 1, N("edificio", "Unico", 1, N("pavimento", "B Terreo", 1, C("IfcDoor", "Porta B")))),
)
ESPERADO_SEM_PAV = N("sem_pavimento", "Sem pavimento", 3, C("IfcSpace", "Sala solta"), C("IfcWall", "Parede em sala solta", "Solta"))


def divide(raiz):
    sem = [x for x in raiz.filhos if x.tipo == "sem_pavimento"]
    return tuple(resumo(x) for x in raiz.filhos if x.tipo != "sem_pavimento"), [resumo(x) for x in sem]


def percorre(no):
    yield no
    for x in no.filhos:
        yield from percorre(x)


def elementos(no):
    return [x for x in percorre(no) if x.tipo == "elemento"]


def confere_contagens(raiz):
    for n in percorre(raiz):
        assert n.contagem == (1 if n.tipo == "elemento" else len(elementos(n))), (n.tipo, n.nome)
        assert isinstance(n.filhos, tuple)


def sha(f, caminho):
    f.write(str(caminho))
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


# ---------------------------------------------------------------- testes
@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_hierarquia_completa_ordem_e_contagens(esquema):
    raiz = _m().construir_arvore(modelo_completo(esquema))
    assert (raiz.tipo, raiz.nome, raiz.classe, raiz.contagem) == ("projeto", "Casa Teste", None, 13)
    terrenos, sem = divide(raiz)
    assert terrenos == ESPERADO_TERRENOS
    assert sem == [ESPERADO_SEM_PAV]
    confere_contagens(raiz)


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_guids_dos_nos_e_sem_guid_em_categoria(esquema):
    f = modelo_completo(esquema)
    raiz = _m().construir_arvore(f)
    for n in percorre(raiz):
        if n.tipo in ("categoria", "sem_pavimento"):
            assert n.guid is None
        else:
            e = f.by_guid(n.guid)
            if n.tipo == "elemento":
                assert e.is_a(n.classe) and (e.Name or e.is_a()) == n.nome
            else:
                assert e.is_a({"projeto": "IfcProject", "terreno": "IfcSite", "edificio": "IfcBuilding",
                               "pavimento": "IfcBuildingStorey"}[n.tipo]) and e.Name == n.nome
        assert (n.classe is not None) == (n.tipo in ("categoria", "elemento"))
    guids = [n.guid for n in elementos(raiz)]
    assert len(guids) == len(set(guids)) == 13


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_abertura_parte_e_conteineres_fora(esquema):
    nomes = {n.nome for n in elementos(_m().construir_arvore(modelo_completo(esquema)))}
    assert not nomes & {"Vao", "Vao solto", "Parte sem conteiner", "Parte com conteiner"}
    assert {"Sala", "Sala solta", "Cota"} <= nomes  # IfcSpace e IfcAnnotation contam


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_elemento_em_space_sobe_ao_pavimento(esquema):
    raiz = _m().construir_arvore(modelo_completo(esquema))
    terreo = [n for n in percorre(raiz) if n.tipo == "pavimento" and n.nome == "Terreo"][0]
    assert "Parede na sala" in [e.nome for e in elementos(terreo)]
    sem = [n for n in raiz.filhos if n.tipo == "sem_pavimento"][0]
    assert "Parede na sala" not in [e.nome for e in elementos(sem)]


@pytest.mark.parametrize("esquema", ESQUEMAS)
def test_ordem_empates_e_nome_vazio(esquema):
    f, proj = novo(esquema)
    s, b = ent(f, "IfcSite", "S"), ent(f, "IfcBuilding", "B")
    agrega(f, proj, s), agrega(f, s, b)
    p = pav(f, b, "P", 0.0)
    g = lambda n: ifcopenshell.guid.compress("%032x" % n)  # noqa: E731
    gs = [g(7), g(3), g(11)]
    for gid in gs:
        contem(f, p, ent(f, "IfcWall", "Igual", gid))
    contem(f, p, ent(f, "IfcWall", None, g(5)))
    contem(f, p, ent(f, "IfcBeam", "Viga"))
    cats = [x for x in percorre(_m().construir_arvore(f)) if x.tipo == "categoria"]
    assert [c.nome for c in cats] == ["IfcBeam", "IfcWall"]
    assert [e.nome for e in cats[1].filhos] == ["IfcWall", "Igual", "Igual", "Igual"]
    assert [e.guid for e in cats[1].filhos[1:]] == sorted(gs)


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
