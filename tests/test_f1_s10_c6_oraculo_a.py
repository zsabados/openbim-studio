# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C6 (parte a): ocultos e transparencias salvos valem desde o primeiro lote.

Casos do cartao: 2 (ocultos por elemento, categoria e isolamento nunca entram visiveis),
3 (transparencia desde o 1o lote), 5 (definir_modelo uma vez, com todos os desenhados),
5b (conjunto cedo == final, sem partes de montagem), 7 (salvar depois do fechamento).
3D falso guiado por sinais, na mesma ordem do adaptador: produtos -> adicionar_lote -> primeiro_lote.
"""
from __future__ import annotations

import multiprocessing
import threading
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid
import pytest

from openbim_app import autosave as A, estado_projeto as ep
from openbim_app.lateral import Lateral
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c6a2_oraculo_a import _aguardar, _esperar_fechamento, _janela_isolada, _patch_abrir_projeto
from test_f1_s10_c3_oraculo_a import _drenar
from test_f1_s10_c5_camera import _lote

_ABRIR_ORIGINAL = A.abrir_projeto
ALFA = 0.5


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def _abrir_em_tmp(tmp_path: Path, c, *args, **kw):
    kw.setdefault("pasta_base", tmp_path)
    return _ABRIR_ORIGINAL(c, *args, **kw)


def _criar_ifc(pasta: Path, nome: str = "Vis.ifc") -> tuple[Path, dict[str, tuple[str, str]], dict[str, str]]:
    """IFC com 3 paredes e 1 laje (sem partes de montagem). Nome da peca != classe de proposito."""
    pasta.mkdir(parents=True, exist_ok=True)
    f = ifcopenshell.file(schema="IFC4")
    proj = f.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name=Path(nome).stem)
    site = f.create_entity("IfcSite", GlobalId=ifcopenshell.guid.new(), Name="Terreno")
    bldg = f.create_entity("IfcBuilding", GlobalId=ifcopenshell.guid.new(), Name="Edificio")
    andar = f.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="Terreo")
    for pai, filho in ((proj, site), (site, bldg), (bldg, andar)):
        f.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=pai, RelatedObjects=[filho])
    pecas = {"W1": ("IfcWall", "Parede A"), "W2": ("IfcWall", "Parede B"), "W3": ("IfcWall", "Parede C"), "S1": ("IfcSlab", "Laje 1")}
    apelido: dict[str, str] = {}
    produtos: dict[str, tuple[str, str]] = {}
    ents = []
    for chave, (classe, nome_p) in pecas.items():
        g = ifcopenshell.guid.new()
        ents.append(f.create_entity(classe, GlobalId=g, Name=nome_p))
        apelido[chave] = g
        produtos[g] = (classe, nome_p)
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatingStructure=andar, RelatedElements=ents)
    destino = pasta / nome
    f.write(str(destino))
    return destino, produtos, apelido


def _estado_vis(g: dict[str, str]) -> dict:
    # W1 oculta por elemento; IfcSlab oculta por categoria; isolamento {W1, W2, S1} -> W3 oculta; W2 transparente
    return {
        "versao": 1,
        "ocultos": [g["W1"]],
        "categorias_ocultas": ["IfcSlab"],
        "isolados": sorted([g["W1"], g["W2"], g["S1"]]),
        "transparentes": {g["W2"]: ALFA},
    }


def _ocultos_esperados(g: dict[str, str]) -> set[str]:
    return {g["W1"], g["W3"], g["S1"]}


def _gravar_vis_em_pr(pr, vis: dict) -> None:
    lat_ref = ep.gravar_estado_no_lateral(
        Lateral(), ep.EstadoProjeto(visibilidade=vis, corte=None, camera=None, preferencias=None)
    )
    with pr.sessao.escrever(espera=1.0) as esc, pr.historico.transacao(esc, desfazivel=False) as t:
        for col in lat_ref.colecoes():
            for ident in lat_ref.ids(col):
                t.lado.criar(col, ident, lat_ref.obter(col, ident))


def _espiar_lotes(w) -> list[tuple[str, set[str], dict[str, float]]]:
    """Registra, ANTES de cada adicionar_lote, os ocultos e transparencias ja definidos no 3D."""
    v = w.viewport_3d
    original = v.adicionar_lote
    vistos: list[tuple[str, set[str], dict[str, float]]] = []

    def _espiao(lote):
        guid = bytes(lote.objetos[0]["guid"]).rstrip(b"\0").decode("ascii")
        vistos.append((guid, set(v._guids_ocultos), dict(v._transparencias)))
        original(lote)

    v.adicionar_lote = _espiao
    return vistos


def _espiar_definir_modelo(w) -> list[set[str]]:
    ctrl = w.controle_visibilidade
    original = ctrl.definir_modelo
    chamadas: list[set[str]] = []

    def _espiao(elementos, com_desenho, partes=None):
        chamadas.append(set(com_desenho))
        return original(elementos, com_desenho, partes=partes)

    ctrl.definir_modelo = _espiao
    return chamadas


def _entregar(w, guid: str, i: int, total: int, *, primeiro: bool) -> None:
    lote = _lote(guid, (float(i), 0.0, 0.0), (float(i) + 1.0, 1.0, 1.0), i + 1, total)
    w.viewport_3d.adicionar_lote(lote)
    if primeiro:
        w.viewport_3d.carga_primeiro_lote.emit()


def _preparar(tmp_path, monkeypatch, w, *, segurar: threading.Event | None = None, iniciou: threading.Event | None = None):
    ifc, produtos, g = _criar_ifc(tmp_path)

    def _fake_abrir(c, *args, **kw):
        if iniciou is not None:
            iniciou.set()
        if segurar is not None:
            assert segurar.wait(timeout=10.0)
        pr = _abrir_em_tmp(tmp_path, c, *args, **kw)
        _gravar_vis_em_pr(pr, _estado_vis(g))
        return pr

    _patch_abrir_projeto(monkeypatch, _fake_abrir)
    monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda *_a, **_k: None)
    return ifc, produtos, g


def _conferir_lotes(vistos, esperados: set[str], g: dict[str, str]) -> None:
    assert vistos, "nenhum lote entregue"
    for guid, ocultos, transp in vistos:
        assert esperados <= ocultos, f"lote {guid}: ocultos salvos ainda nao aplicados ({sorted(esperados - ocultos)})"
        assert g["W2"] not in ocultos, "W2 e visivel no estado salvo e foi oculta"
        assert transp.get(g["W2"]) == pytest.approx(ALFA), f"lote {guid}: transparencia salva ausente"


def test_caso2_3_ocultos_e_transparencia_antes_de_todo_lote(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        ifc, produtos, g = _preparar(tmp_path, monkeypatch, w)
        vistos = _espiar_lotes(w)

        w.abrir_projeto_ui(ifc)
        assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
        assert w.abertura_em_curso() is True

        w.viewport_3d._adaptador._timer.start(10000)
        w.viewport_3d.carga_produtos.emit(dict(produtos))
        for i, chave in enumerate(("W1", "W2", "W3", "S1")):
            _entregar(w, g[chave], i, 4, primeiro=(i == 0))
            _drenar(0.05)
        _conferir_lotes(vistos, _ocultos_esperados(g), g)
        assert [v[0] for v in vistos] == [g["W1"], g["W2"], g["W3"], g["S1"]]
        w.viewport_3d._adaptador._timer.stop()


def test_caso2b_projeto_liga_depois_do_primeiro_lote_aplica_no_ligar(tmp_path, monkeypatch):
    segurar, iniciou = threading.Event(), threading.Event()
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            ifc, produtos, g = _preparar(tmp_path, monkeypatch, w, segurar=segurar, iniciou=iniciou)
            vistos = _espiar_lotes(w)
            esperados = _ocultos_esperados(g)

            w.abrir_projeto_ui(ifc)
            assert _aguardar(iniciou.is_set, timeout=10.0)
            w.viewport_3d._adaptador._timer.start(10000)
            w.viewport_3d.carga_produtos.emit(dict(produtos))
            _entregar(w, g["W2"], 0, 4, primeiro=True)  # W2 e visivel: pode entrar antes do ligar
            assert w.projeto is None

            segurar.set()
            assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            _drenar(0.1)
            v = w.viewport_3d
            assert esperados <= set(v._guids_ocultos), "ocultos salvos nao aplicados no ligar do projeto"
            assert v._transparencias.get(g["W2"]) == pytest.approx(ALFA)

            for i, chave in enumerate(("W1", "W3", "S1"), start=1):
                _entregar(w, g[chave], i, 4, primeiro=False)
            _conferir_lotes(vistos[1:], esperados, g)

            # Projeto ligado depois do 1o lote: a arvore ainda chega e a abertura fecha no concluido
            w.viewport_3d._adaptador._timer.stop()
            w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
            _esperar_fechamento(w, timeout=15.0)
            assert w.painel_modelo.esta_vazio() is False
    finally:
        segurar.set()


def test_caso5_5b_7_definir_modelo_uma_vez_conjunto_cedo_igual_final_e_salvar(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        ifc, produtos, g = _preparar(tmp_path, monkeypatch, w)
        vistos = _espiar_lotes(w)
        chamadas = _espiar_definir_modelo(w)

        w.abrir_projeto_ui(ifc)
        assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
        w.viewport_3d._adaptador._timer.start(10000)
        w.viewport_3d.carga_produtos.emit(dict(produtos))
        for i, chave in enumerate(("W1", "W2", "W3")):
            _entregar(w, g[chave], i, 4, primeiro=(i == 0))

        # Arvore comeca no 1o lote e fica pronta com o 3D ainda carregando
        assert _aguardar(lambda: w.painel_modelo.esta_vazio() is False, timeout=15.0), "arvore nao comecou no 1o lote"
        _drenar(0.2)
        assert chamadas == [], "definir_modelo antes do 3D concluido (deve seguir exigindo o concluido)"
        assert w.abertura_em_curso() is True

        _entregar(w, g["S1"], 3, 4, primeiro=False)  # lote depois da arvore pronta
        w.viewport_3d._adaptador._timer.stop()
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _esperar_fechamento(w, timeout=15.0)
        _drenar(0.3)

        assert len(chamadas) == 1, f"definir_modelo chamado {len(chamadas)} vezes na abertura"
        assert set(produtos) <= chamadas[0], "com_desenho sem todos os guids desenhados"

        # 5b: sem partes de montagem, o conjunto cedo e igual ao final (restrito as pecas do carregador)
        cedo = vistos[0][1] & set(produtos)
        final = set(w.viewport_3d._guids_ocultos) & set(produtos)
        assert cedo == _ocultos_esperados(g)
        assert final == cedo
        assert w.viewport_3d._transparencias.get(g["W2"]) == pytest.approx(ALFA)

        # 7: depois do fechamento, Salvar nao espera arvore nem cai em ModeloOcupado
        assert w.action_save.isEnabled()
        mensagens: list[str] = []
        w.statusBar().messageChanged.connect(mensagens.append)
        w.viewport_3d.aviso_estado.connect(lambda m, *_: mensagens.append(m))
        assert w.salvar_projeto() is True
        _drenar(0.2)
        assert ifc.with_suffix(".obim").is_file()
        assert not [m for m in mensagens if "ocupado" in m.lower()], mensagens
