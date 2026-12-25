# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-DESEMP-ifc (Opus; so o autor do oraculo edita). Contrato: docs/state/reports/F2-DESEMP/spec-ifc.md.
O pedido da tela (`gerar_planta(..., por_peca=True)`, modelo em memoria) le o IFC UMA vez: o texto da copia reduzida serve de
arquivo para o desenho e de chave do cache. A copia sai byte a byte igual a de antes (`_velho`, congelada aqui).
Sem cronometro: conta leituras do modelo. Modelos sinteticos, sem nada de projeto real.
Hoje falham test_2, test_3 e test_6; os outros sao guardas e passam."""
import collections
import json
import locale
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid
import pytest

import s06_t07_aux as S7
from openbim_app.desenho import auxiliar, cache as C, reduzido
from openbim_app.desenho.planta import gerar_planta
from openbim_app.vistas_ifc import criar_vista
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_desemp_planta_oraculo import Casa, OP, _iguais, _lido, rapida, referencia

TELA = {"pesados": "silhueta", "componentes": True, "motor_visivel": True, "sem_projecao": True, "por_peca": True}
ENT = ifcopenshell.entity_instance
ESQUEMAS = ("IFC4", "IFC2X3")


# --- a copia de antes deste cartao, congelada ---
_RELS = {"IfcRelVoidsElement", "IfcRelFillsElement", "IfcRelAggregates", "IfcRelContainedInSpatialStructure",
         "IfcRelAssociatesMaterial", "IfcRelDefinesByType", "IfcRelProjectsElement", "IfcRelDefinesByProperties"}
_UM = {"IfcRelAggregates": "RelatingObject", "IfcRelContainedInSpatialStructure": "RelatingStructure",
       "IfcRelAssociatesMaterial": "RelatingMaterial", "IfcRelDefinesByType": "RelatingType",
       "IfcRelDefinesByProperties": "RelatingPropertyDefinition"}


def _velho(f, ids, anot):
    incl, rels, fila, vistos, escolhidos = set(), {}, [], set(), set(ids)

    def refs(v, pilha):
        if isinstance(v, ENT):
            pilha.append(v)
        elif isinstance(v, tuple):
            for x in v:
                refs(x, pilha)

    def fecho(raizes):
        pilha = list(raizes)
        while pilha:
            e = pilha.pop()
            if e.id() == 0 or e.id() in incl:
                continue
            incl.add(e.id())
            if e.is_a("IfcObjectDefinition"):
                fila.append(e)
            for a in e:
                refs(a, pilha)

    def aceita(rel, e):
        cls = rel.is_a()
        if cls in ("IfcRelVoidsElement", "IfcRelProjectsElement"):
            return True
        if cls == "IfcRelFillsElement":
            p = rel.RelatedBuildingElement
            return p is not None and (p.id() in incl or p.id() in escolhidos)
        if cls == "IfcRelDefinesByProperties" and e.id() != anot:
            return False
        um = getattr(rel, _UM[cls], None)
        return um is None or um.id() != e.id()

    fecho([f.by_id(i) for i in ids] + [f.by_id(anot), f.by_type("IfcProject")[0]])
    for e in fila:  # cresce durante a volta
        if e.id() in vistos:
            continue
        vistos.add(e.id())
        for rel in f.get_inverse(e):
            if rel.is_a() in _RELS and rel.id() not in rels and aceita(rel, e):
                rels[rel.id()] = rel
                for a in rel:
                    if isinstance(a, ENT):
                        fecho([a])
    linhas = {i: f.by_id(i).to_string() for i in incl}
    for i, rel in rels.items():
        s = rel.to_string()
        for a in rel:
            if not isinstance(a, tuple) or not a or not all(isinstance(x, ENT) for x in a):
                continue
            todos = "(" + ",".join(f"#{x.id()}" for x in a) + ")"
            if todos not in s:
                continue
            ficam = [f"#{x.id()}" for x in a if x.id() in incl]
            if not ficam:
                s = None
                break
            s = s.replace(todos, "(" + ",".join(ficam) + ")", 1)
        if s is not None:
            linhas[i] = s
    cab = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('ViewDefinition [ReferenceView]'),'2;1');\n"
           "FILE_NAME('reduzido.ifc','',(''),(''),'','','');\n"
           f"FILE_SCHEMA(('{f.schema_identifier}'));\nENDSEC;\nDATA;\n")
    return cab + ";\n".join(linhas[i] for i in sorted(linhas)) + ";\nENDSEC;\nEND-ISO-10303-21;\n"


# --- modelo sintetico ---
def _trocar_forma(e, tipo, *itens):
    rep = e.Representation.Representations[0]
    rep.Items, rep.RepresentationType = itens, tipo


def _faces(f, n, furo=False, pontos=None):
    """n quadrados soltos de 10 cm; `pontos`: reaproveitados entre formas."""
    ks = f.create_entity
    pts = {} if pontos is None else pontos

    def laco(*cs):
        for c in cs:
            if c not in pts:
                pts[c] = ks("IfcCartesianPoint", Coordinates=tuple(map(float, c)))
        return ks("IfcPolyLoop", Polygon=[pts[c] for c in cs])
    saida = []
    for i in range(n):
        x, z = (i % 50) * .1, (i // 50) * .1
        lados = [ks("IfcFaceOuterBound", Bound=laco((x, 0, z), (x + .1, 0, z), (x + .1, 0, z + .1), (x, 0, z + .1)), Orientation=True)]
        if furo and i == 0:
            lados.append(ks("IfcFaceBound", Bound=laco((x + .02, 0, z + .02), (x + .05, 0, z + .02), (x + .05, 0, z + .05)), Orientation=False))
        saida.append(ks("IfcFace", Bounds=lados))
    return saida


def _poligonal(f, n):
    pts = [(.1 * (i % 50), 0.0, .1 * (i // 50)) for i in range(n + 53)]
    faces = [f.create_entity("IfcIndexedPolygonalFace", CoordIndex=(i + 1, i + 2, i + 52)) for i in range(n - 1)]
    faces.append(f.create_entity("IfcIndexedPolygonalFaceWithVoids", CoordIndex=(1, 2, 52), InnerCoordIndices=((1, 2, 3),)))
    return f.create_entity("IfcPolygonalFaceSet", Closed=False, Faces=faces,
                           Coordinates=f.create_entity("IfcCartesianPointList3D", CoordList=pts))


class Modelo:
    """Parede com camadas, vao e porta com tipo; moveis em casca, casca aberta, malha poligonal e copias mapeadas; conjunto;
    e outro pavimento, que nao entra na vista."""

    def __init__(self, esq="IFC4", n=12):
        f, pavs = S7.estrutura(esq)
        self.f, self.pav, ks = f, pavs[0], f.create_entity
        movel = S7.MOVEL[f.schema]
        rel = lambda cls, **k: ks(cls, GlobalId=ifcopenshell.guid.new(), **k)  # noqa: E731
        self.parede = P = S7.caixa(f, "IfcWall", "Parede D'Ávila \\ ação", 0, 0, 0, 6, .25, 2.75)
        self.camada = ks("IfcMaterialLayer", Material=ks("IfcMaterial", Name="Bloco"), LayerThickness=.25)
        self.vao = S7.caixa(f, "IfcOpeningElement", "Vao", 1, 0, 0, 1, .25, 2)
        self.porta = S7.caixa(f, "IfcDoor", "Porta", 1, 0, 0, 1, .25, 2)
        rel("IfcRelVoidsElement", RelatingBuildingElement=P, RelatedOpeningElement=self.vao)
        rel("IfcRelFillsElement", RelatingOpeningElement=self.vao, RelatedBuildingElement=self.porta)
        self.tipo = rel("IfcDoorType", PredefinedType="DOOR", OperationType="SINGLE_SWING_LEFT") if esq == "IFC4" else rel(
            "IfcDoorStyle", OperationType="SINGLE_SWING_LEFT", ConstructionType="NOTDEFINED", ParameterTakesPrecedence=False, Sizeable=False)
        self.longe = S7.caixa(f, movel, "Longe", 0, 0, 3, 1, 1, 1)
        porta_longe = S7.caixa(f, "IfcDoor", "Porta longe", 3, 0, 3, 1, .25, 2)
        rel("IfcRelDefinesByType", RelatedObjects=[self.porta, porta_longe], RelatingType=self.tipo)
        rel("IfcRelAssociatesMaterial", RelatedObjects=[P, self.longe], RelatingMaterial=ks("IfcMaterialLayerSet", MaterialLayers=[self.camada]))
        S7.conter(f, pavs[1], self.longe, porta_longe)

        pecas, pontos = [], {}
        casca = ks("IfcClosedShell", CfsFaces=_faces(f, n, True, pontos))
        for nome in ("Casca", "Mesma casca"):  # a casca e de duas pecas
            pecas.append(S7.caixa(f, movel, nome, 1, 2, 0, 1, 1, 2))
            _trocar_forma(pecas[-1], "Brep", ks("IfcFacetedBrep", Outer=casca))
        pecas.append(S7.caixa(f, movel, "Casca aberta", 3, 2, 0, 1, 1, 2))
        _trocar_forma(pecas[-1], "SurfaceModel", ks("IfcShellBasedSurfaceModel", SbsmBoundary=[ks("IfcOpenShell", CfsFaces=_faces(f, n, False, pontos))]))
        pecas.append(S7.caixa(f, movel, "Superficie", 4, 2, 0, 1, 1, 2))
        _trocar_forma(pecas[-1], "SurfaceModel", ks("IfcFaceBasedSurfaceModel", FbsmFaces=[ks("IfcConnectedFaceSet", CfsFaces=_faces(f, n))]))
        if esq == "IFC4":
            pecas.append(S7.caixa(f, movel, "Malha", 5, 2, 0, 1, 1, 2))
            _trocar_forma(pecas[-1], "Tessellation", _poligonal(f, n))
        # curva com selecao misturada: valor sem identidade ao lado de ponto
        circ = ks("IfcCircle", Position=ks("IfcAxis2Placement2D", Location=ks("IfcCartesianPoint", Coordinates=(0., 0.))), Radius=1.)
        arco = ks("IfcTrimmedCurve", BasisCurve=circ, Trim1=[ks("IfcParameterValue", 0.), ks("IfcCartesianPoint", Coordinates=(1., 0.))],
                  Trim2=[ks("IfcParameterValue", 90.)], SenseAgreement=True, MasterRepresentation="PARAMETER")
        fonte = ks("IfcRepresentationMap", MappingOrigin=ks("IfcAxis2Placement3D", Location=S7._pt(f, 0, 0, 0)),
                   MappedRepresentation=ks("IfcShapeRepresentation", ContextOfItems=P.Representation.Representations[0].ContextOfItems,
                                           RepresentationIdentifier="Body", RepresentationType="SurfaceModel",
                                           Items=[*pecas[2].Representation.Representations[0].Items, arco]))
        for i in range(3):
            pecas.append(S7.caixa(f, movel, f"Copia {i}", 1 + i, 4, 0, 1, 1, 2))
            _trocar_forma(pecas[-1], "MappedRepresentation", ks("IfcMappedItem", MappingSource=fonte, MappingTarget=ks(
                "IfcCartesianTransformationOperator3D", LocalOrigin=S7._pt(f, .125 * i, 0, 0))))
        self.conjunto = S7.elemento(f, "IfcElementAssembly", "Conjunto")
        parte = S7.caixa(f, movel, "Parte", 6, 4, 0, 1, 1, 2)
        S7.agregar(f, self.conjunto, parte)
        S7.conter(f, self.pav, P, self.porta, *pecas, self.conjunto)
        self.movel = pecas[0]
        self.gid = criar_vista(f, "P", "PLANTA", origem=(0, 0, 1.2))
        S7.conter(f, self.pav, f.by_guid(self.gid))


class Executor:
    """No lugar do processo de desenho: guarda o arquivo que ele leria e responde vazio."""

    def __init__(self):
        self.textos, self.pedidos = [], []

    def __call__(self, pedido):
        self.textos.append(Path(pedido["arquivo"]).read_bytes().decode("utf-8"))
        self.pedidos.append(json.loads(json.dumps(pedido)))
        ids = [i for i, _g in pedido["elementos"]]
        return {"ok": True, "svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>', "n_paths": 0, "tempos": {}, "enviados": ids,
                "motor_pecas": [], **({"parcial": list(pedido["so_ids"])} if "so_ids" in pedido else {})}


def pedir(m, ex, **op):
    return gerar_planta(m.f, m.gid, executor=ex, **{**TELA, **op})


class Leituras:
    """Conta as leituras do modelo feitas pelo programa."""

    def __init__(self, mp):
        self.textos, self.n, self.maior = collections.Counter(), collections.Counter(), 0
        self.ao_escrever = lambda e: None
        texto, percorrer = ENT.to_string, ifcopenshell.file.traverse

        def to_string(e, *a, **k):
            self.textos[e.id()] += 1
            self.ao_escrever(e)
            return texto(e, *a, **k)

        def traverse(f, *a, **k):
            r = percorrer(f, *a, **k)
            self.maior = max(self.maior, len(r))
            return r
        mp.setattr(ENT, "to_string", to_string)
        mp.setattr(ifcopenshell.file, "traverse", traverse)
        for dono, nome in ((ifcopenshell.file, "by_id"), (ENT, "__getitem__"), (ENT, "__len__"), (ENT, "__iter__"), (C, "_serializar")):
            if hasattr(dono, nome):
                mp.setattr(dono, nome, self._contar(getattr(dono, nome), nome))

    def _contar(self, original, nome):
        def f(*a, **k):
            self.n[nome] += 1
            return original(*a, **k)
        return f


@pytest.fixture
def temporarios(tmp_path, monkeypatch):
    pasta = tmp_path / "tmp"
    pasta.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(pasta))
    return pasta


@pytest.mark.parametrize("esq", ESQUEMAS)
@pytest.mark.parametrize("n", [1, 60])
def test_1_copia_byte_a_byte_igual(tmp_path, esq, n):
    m, ex = Modelo(esq, n), Executor()
    ids = list(pedir(m, ex).selecao.ids)
    assert m.longe.id() not in ids and {m.parede.id(), m.porta.id(), m.movel.id()} <= set(ids)
    velho = _velho(m.f, ids, m.f.by_guid(m.gid).id())
    assert velho.count("=IFCFACE(") >= 3 * n and "Porta longe" not in velho
    pedir(m, ex, cache=C.CacheDesenho(tmp_path / "c"))
    pedir(m, ex, so_guids=[m.movel.GlobalId])
    assert "so_ids" in ex.pedidos[-1]
    pedir(m, ex, por_peca=False)  # prancha
    assert [t == velho for t in ex.textos] == [True] * 4
    dados = reduzido.escrever_reduzido(m.f, ids, m.f.by_guid(m.gid).id(), str(tmp_path / "r.ifc"))
    assert (tmp_path / "r.ifc").read_bytes().decode("utf-8") == velho
    assert set(dados) >= {"n_entidades", "mb"} and dados["n_entidades"] == velho.count("\n#")


@pytest.mark.parametrize("esq", ESQUEMAS)
def test_2_modelo_lido_uma_vez_so(tmp_path, monkeypatch, esq):
    """Chave e copia saem da mesma leitura; no acerto do cache nem o arquivo e escrito."""
    m, ex, cache = Modelo(esq), Executor(), C.CacheDesenho(tmp_path / "c")
    preparados, preparar = [], auxiliar.preparar
    monkeypatch.setattr(auxiliar, "preparar", lambda *a, **k: preparados.append(1) or preparar(*a, **k))
    for vez, chamadas in (("erra", 1), ("acerta", 1)):
        with monkeypatch.context() as mp:
            lido = Leituras(mp)
            pedir(m, ex, cache=cache)
        assert len(ex.textos) == len(preparados) == chamadas, vez
        assert lido.n["_serializar"] == 0, f"{vez}: a chave percorreu o modelo de novo"
        assert set(lido.textos.values()) == {1}, f"{vez}: entidade escrita mais de uma vez"


@pytest.mark.parametrize("esq", ESQUEMAS)
@pytest.mark.parametrize("parcial", [False, True])
def test_3_leitura_nao_cresce_com_as_faces(monkeypatch, esq, parcial):
    """Movel detalhado nao custa uma volta em Python por face; e nenhuma chamada longa (prende a tela) leva a casca inteira."""
    medidas = []
    for n in (50, 1000):
        m = Modelo(esq, n)
        with monkeypatch.context() as mp:
            lido = Leituras(mp)
            pedir(m, Executor(), **({"so_guids": [m.movel.GlobalId]} if parcial else {}))
        medidas.append(lido)
    a, b = medidas
    assert len(b.textos) > len(a.textos) + 9000, "pre-condicao: muito mais entidades"
    for nome in ("by_id", "__getitem__", "__len__", "__iter__"):
        assert b.n[nome] <= a.n[nome] + 50, f"{nome}: {a.n[nome]} -> {b.n[nome]}"
    assert b.maior <= 500, "percurso longo numa chamada so"


def _andar(e, dx=.5):
    p = e.ObjectPlacement.RelativePlacement.Location
    velho = p.Coordinates
    p.Coordinates = (velho[0] + dx, *velho[1:])
    return lambda: setattr(p, "Coordinates", velho)


def _atributo(e, nome, valor):
    velho = getattr(e, nome)
    setattr(e, nome, valor)
    return lambda: setattr(e, nome, velho)


def _ponto_da_casca(m):
    p = m.movel.Representation.Representations[0].Items[0].Outer.CfsFaces[-1].Bounds[0].Bound.Polygon[0]
    return _atributo(p, "Coordinates", (9., 9., 9.))


MUDA = {
    "parede": lambda m: _andar(m.parede), "movel": lambda m: _andar(m.movel), "porta": lambda m: _andar(m.porta),
    "vao": lambda m: _andar(m.vao), "conjunto": lambda m: _andar(m.f.by_type("IfcRelAggregates")[-1].RelatedObjects[0]),
    "pavimento": lambda m: _andar(m.pav), "um ponto da casca": _ponto_da_casca,
    "copia mapeada": lambda m: _atributo(m.f.by_type("IfcCartesianTransformationOperator3D")[1].LocalOrigin, "Coordinates", (3., 0., 0.)),
    "tipo da porta": lambda m: _atributo(m.tipo, "OperationType", "SINGLE_SWING_RIGHT"),
    "camada": lambda m: _atributo(m.camada, "LayerThickness", .19),
}


@pytest.mark.parametrize("caso", MUDA)
def test_4_desenho_guardado_so_serve_ao_mesmo_modelo(tmp_path, caso):
    m, ex, cache = Modelo(), Executor(), C.CacheDesenho(tmp_path / "c")
    pedir(m, ex, cache=cache)
    voltar = MUDA[caso](m)
    pedir(m, ex, cache=cache)
    assert len(ex.textos) == 2 and ex.textos[0] != ex.textos[1], "mudou a peca: desenha de novo"
    voltar()
    pedir(m, ex, cache=cache)
    assert len(ex.textos) == 2, "voltou ao que era (desfazer): sai do cache"
    _andar(m.longe)
    pedir(m, ex, cache=cache)
    assert len(ex.textos) == 2, "peca de outro pavimento nao refaz este"


def test_5_pedido_versao_e_motor_entram_na_chave(tmp_path, monkeypatch):
    m, ex, cache = Modelo(), Executor(), C.CacheDesenho(tmp_path / "c")
    pedir(m, ex, cache=cache, threads=1)
    pedir(m, ex, cache=cache, threads=2)
    assert len(ex.textos) == 1, "numero de threads nao muda o desenho"
    n = 1
    for op in ({"limiar_pesado": 7}, {"motor_visivel": False}, {"sem_projecao": False}, {"moveis_como_caixa": True},
               {"categorias_ocultas": ("IfcDoor",)}):
        pedir(m, ex, cache=cache, **op)
        n += 1
        assert len(ex.textos) == n, op
    monkeypatch.setattr(C, "VERSAO_MODULO", C.VERSAO_MODULO + "x")
    pedir(m, ex, cache=cache)
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "0" if os.environ.get("OBIM_VISIB_NATIVO") == "1" else "1")
    pedir(m, ex, cache=cache)
    assert len(ex.textos) == n + 2


@pytest.mark.parametrize("com_cache", [True, False])
def test_6_cancelar_no_meio_da_copia_sai_logo(tmp_path, monkeypatch, temporarios, com_cache):
    """Passo novo cancela o anterior: ele larga o modelo no meio da leitura, e a leitura cede a vez a tela."""
    m, ex, cancelar, pausas = Modelo(n=1000), Executor(), threading.Event(), []
    dormir = time.sleep
    cache = C.CacheDesenho(tmp_path / "c") if com_cache else None
    with monkeypatch.context() as mp:
        lido = Leituras(mp)
        mp.setattr(time, "sleep", lambda s: pausas.append(s) or dormir(s))
        pedir(m, ex, cache=cache)
    total = sum(lido.textos.values())
    assert total > 10000 and len(pausas) >= total // 5000, "a leitura cede a vez"
    _andar(m.movel)
    with monkeypatch.context() as mp:
        lido = Leituras(mp)
        lido.ao_escrever = lambda _e: sum(lido.textos.values()) == 100 and cancelar.set()
        with pytest.raises(auxiliar.DesenhoCancelado):
            pedir(m, ex, cache=cache, cancelar=cancelar)
    assert sum(lido.textos.values()) <= 3000 and lido.n["_serializar"] == 0
    assert len(ex.textos) == 1 and not list(temporarios.iterdir())
    assert not com_cache or len(list((tmp_path / "c").iterdir())) == 1, "nada gravado pelo cancelado"


def test_7_copia_que_falha_cai_no_ifc_inteiro(tmp_path, monkeypatch, temporarios):
    m, ex, cache = Modelo(), Executor(), C.CacheDesenho(tmp_path / "c")

    def quebrar(_e):
        raise RuntimeError("simulado")
    with monkeypatch.context() as mp:
        Leituras(mp).ao_escrever = quebrar
        p = pedir(m, ex, cache=cache)
    assert not p.incompleta and "Longe" in ex.textos[0], "veio o arquivo inteiro"
    _andar(m.parede)
    pedir(m, ex, cache=cache)
    assert len(ex.textos) == 2 and "Longe" not in ex.textos[1]
    assert not list(temporarios.iterdir())


def test_10_numero_com_ponto_em_sistema_com_virgula(tmp_path):
    m, ex, antigo = Modelo(), Executor(), locale.setlocale(locale.LC_NUMERIC)
    for nome in ("pt_BR.UTF-8", "de_DE.UTF-8", "fr_FR.UTF-8", "de_DE"):
        try:
            locale.setlocale(locale.LC_NUMERIC, nome)
            break
        except locale.Error:
            continue
    else:
        pytest.skip("sem localidade com virgula decimal instalada")
    try:
        ids = pedir(m, ex, cache=C.CacheDesenho(tmp_path / "c")).selecao.ids
        assert locale.setlocale(locale.LC_NUMERIC) == nome, "devolve a localidade do programa"
        locale.setlocale(locale.LC_NUMERIC, "C")
        assert ex.textos[0] == _velho(m.f, ids, m.f.by_guid(m.gid).id())
    finally:
        locale.setlocale(locale.LC_NUMERIC, antigo)


OUTRO = """
import sys, ifcopenshell
from test_f2_desemp_ifc_oraculo import C, Executor, TELA, gerar_planta
ex = Executor()
gerar_planta(ifcopenshell.open(sys.argv[1]), sys.argv[2], executor=ex, cache=C.CacheDesenho(sys.argv[3]), **TELA)
print("chamadas", len(ex.textos))
"""


def test_8_salvar_e_reabrir_noutro_processo_aproveita_o_cache(tmp_path):
    m, ex, arq = Modelo(), Executor(), tmp_path / "m.ifc"
    m.f.write(str(arq))
    gerar_planta(ifcopenshell.open(str(arq)), m.gid, executor=ex, cache=C.CacheDesenho(tmp_path / "c"), **TELA)
    r = subprocess.run([sys.executable, "-c", OUTRO, str(arq), m.gid, str(tmp_path / "c")], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "PYTHONHASHSEED": "7", "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)})
    assert "chamadas 0" in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("laje", [None, "baixo", "cima"])
def test_9_desenho_igual(monkeypatch, tmp_path, laje):
    """Gerador de verdade, com cache: zero peca diferente, e o acerto devolve o mesmo SVG."""
    c, cache = Casa(laje), C.CacheDesenho(tmp_path / "c")
    ref, _ = referencia(monkeypatch, c.f, c.gid, **OP)
    p, r, _aj = rapida(monkeypatch, c.f, c.gid, cache=cache, **OP)
    _iguais(_lido(p.svg), _lido(ref.svg), c.nome)
    p2, r2, _aj = rapida(monkeypatch, c.f, c.gid, cache=cache, **OP)
    assert r is not None and r2 is None and p2.svg == p.svg
