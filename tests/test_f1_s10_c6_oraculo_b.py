# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C6 (parte b): arvore comeca no primeiro lote.

Casos do cartao: mostrar_carregando desde o inicio, 1 (arvore e propriedades antes do concluido),
D15 (zero lotes: arvore no concluido), 4 (cancelar com arvore carregando), e o fio real
(carregador de verdade: ocultos salvos antes de todo lote e arvore antes do concluido).
Caso 6 (primeiro desenho <= 10 s) e o portao `test_f1_s08_c7_aceite_a.py`, sem teste novo aqui.
"""
from __future__ import annotations

import multiprocessing
import sys
import threading
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import arvore_painel as ap
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _esperar_fechamento, _janela_isolada, _patch_abrir_projeto
from test_f1_s10_c3_oraculo_a import _drenar
from test_f1_s10_c6_oraculo_a import (
    ALFA,
    _abrir_em_tmp,
    _criar_ifc,
    _entregar,
    _gravar_vis_em_pr,
    _preparar,
)

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ / "scripts") not in sys.path:
    sys.path.insert(0, str(RAIZ / "scripts"))

from gerar_modelo_grande import gerar  # noqa: E402

CARREGANDO = "Carregando a árvore"
VAZIO = "Nenhum projeto aberto."


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def _espiar_carregar_arquivo(w) -> list[bool]:
    """Conta inicios da arvore; guarda se o 3D ja estava concluido em cada um."""
    pm = w.painel_modelo
    original = pm.carregar_arquivo
    vp_pronto: list[bool] = []

    def _espiao(caminho):
        vp_pronto.append(bool(w._vp_pronto))
        return original(caminho)

    pm.carregar_arquivo = _espiao
    return vp_pronto


def _texto_arvore(w) -> str:
    return w.painel_modelo.lbl_vazio.text() if w.painel_modelo._pilha.currentWidget() is w.painel_modelo.lbl_vazio else ""


def test_mostrar_carregando_api_e_desde_o_inicio_da_abertura(tmp_path, monkeypatch):
    _app()
    p = ap.PainelModelo()
    assert hasattr(p, "mostrar_carregando"), "API nova: PainelModelo.mostrar_carregando()"
    p.mostrar_carregando()
    assert p.esta_vazio() and p.lbl_vazio.text().startswith(CARREGANDO)
    p.limpar()
    assert p.lbl_vazio.text() == VAZIO

    segurar, iniciou = threading.Event(), threading.Event()
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            ifc, _, _ = _preparar(tmp_path, monkeypatch, w, segurar=segurar, iniciou=iniciou)
            assert _texto_arvore(w) == VAZIO
            w.abrir_projeto_ui(ifc)
            assert _aguardar(iniciou.is_set, timeout=10.0)
            _drenar(0.1)
            assert _texto_arvore(w).startswith(CARREGANDO), "abertura em curso sem 'Carregando a árvore...'"
            segurar.set()
            assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            _drenar(0.1)
            assert _texto_arvore(w).startswith(CARREGANDO), "ligar o projeto apagou o 'Carregando a árvore...'"
    finally:
        segurar.set()


def test_caso1_arvore_e_propriedades_antes_do_concluido(tmp_path, monkeypatch):
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        ifc, produtos, g = _preparar(tmp_path, monkeypatch, w)
        inicios = _espiar_carregar_arquivo(w)

        w.abrir_projeto_ui(ifc)
        assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
        _drenar(0.1)
        assert inicios == [], "arvore comecou antes do primeiro lote"

        w.viewport_3d._adaptador._timer.start(10000)
        w.viewport_3d.carga_produtos.emit(dict(produtos))
        _entregar(w, g["W1"], 0, 4, primeiro=True)
        _drenar(0.05)
        assert inicios == [False], "arvore deve comecar no primeiro lote, com o 3D ainda carregando"

        # Propriedades ligam quando a arvore fica pronta, sem esperar o 3D
        assert _aguardar(lambda: w._ctrl_propriedades._modelo is not None, timeout=15.0)
        assert w.painel_modelo.esta_vazio() is False
        assert w._vp_pronto is False and w.abertura_em_curso() is True

        for i, chave in enumerate(("W2", "W3", "S1"), start=1):
            _entregar(w, g[chave], i, 4, primeiro=False)
        w.viewport_3d._adaptador._timer.stop()
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _esperar_fechamento(w, timeout=15.0)
        _drenar(0.3)
        assert inicios == [False], "arvore iniciada de novo no concluido (uma vez por abertura)"
        assert w.controle_visibilidade.vis is not None


def test_d15_zero_lotes_arvore_comeca_no_concluido(tmp_path, monkeypatch):
    ifc, _, _ = _criar_ifc(tmp_path, "Zero.ifc")
    with _janela_isolada(tmp_path, monkeypatch) as (w, aberturas):  # 3D falso: concluido sem lote
        _patch_abrir_projeto(monkeypatch, lambda c, *a, **k: _abrir_em_tmp(tmp_path, c, *a, **k))
        inicios = _espiar_carregar_arquivo(w)
        w.abrir_projeto_ui(ifc)
        _esperar_fechamento(w, timeout=15.0)
        _drenar(0.3)
        assert aberturas, "3D nao foi pedido"
        assert inicios == [True], f"sem lote, a arvore comeca uma vez, no concluido: {inicios}"
        assert w.painel_modelo.esta_vazio() is False


def test_caso4_cancelar_com_arvore_carregando_nao_reaparece(tmp_path, monkeypatch):
    entrou, soltar = threading.Event(), threading.Event()
    construir_original = ap.construir_arvore

    def _construir_preso(modelo):
        entrou.set()
        soltar.wait(timeout=10.0)
        return construir_original(modelo)

    monkeypatch.setattr(ap, "construir_arvore", _construir_preso)
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            ifc, produtos, g = _preparar(tmp_path, monkeypatch, w)
            prontas: list[int] = []
            w.painel_modelo.arvore_pronta.connect(lambda: prontas.append(1))

            w.abrir_projeto_ui(ifc)
            assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            w.viewport_3d._adaptador._timer.start(10000)
            w.viewport_3d.carga_produtos.emit(dict(produtos))
            _entregar(w, g["W1"], 0, 4, primeiro=True)
            assert _aguardar(entrou.is_set, timeout=5.0), "arvore nao comecou no primeiro lote"
            assert _texto_arvore(w).startswith(CARREGANDO)

            assert w.cancelar_abertura() is True
            soltar.set()
            _drenar(1.0)
            assert prontas == [], "arvore de abertura cancelada apareceu"
            assert w.painel_modelo.esta_vazio() is True
            assert _texto_arvore(w) == VAZIO
            assert w.projeto is None and w.abertura_em_curso() is False
    finally:
        soltar.set()


def test_fio_real_ocultos_antes_de_todo_lote_e_arvore_antes_do_concluido(tmp_path, monkeypatch):
    ifc = tmp_path / "grande.ifc"
    gerar(ifc, paredes=300, por_andar=100)
    paredes = sorted(e.GlobalId for e in ifcopenshell.open(str(ifc)).by_type("IfcWall"))
    p_elem, p_transp, p_fora = paredes[0], paredes[1], paredes[2]
    vis = {
        "versao": 1,
        "ocultos": [p_elem],
        "categorias_ocultas": [],
        "isolados": sorted(set(paredes) - {p_fora}),
        "transparentes": {p_transp: ALFA},
    }
    esperados = {p_elem, p_fora}
    with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
        pr = _abrir_em_tmp(tmp_path, ifc, lambda *_a, **_k: False)
        _gravar_vis_em_pr(pr, vis)
        pr.autosave.gravar_normal()
        w._encerrar_projeto(pr)
        assert ifc.with_suffix(".obim").is_file()
        _patch_abrir_projeto(monkeypatch, lambda c, *a, **k: _abrir_em_tmp(tmp_path, c, *a, **k))

        # Segura o passo real ate o projeto ligar: o 1o lote chega com o estado salvo ja lido
        ad = w.viewport_3d._adaptador
        ad._timer.timeout.disconnect()
        ad._timer.timeout.connect(lambda: w.projeto is not None and ad._passo())

        v = w.viewport_3d
        add_original = v.adicionar_lote
        lotes: list[tuple[set[str], dict[str, float]]] = []

        def _espiao(lote):
            lotes.append((set(v._guids_ocultos), dict(v._transparencias)))
            add_original(lote)

        v.adicionar_lote = _espiao
        inicios = _espiar_carregar_arquivo(w)

        w.abrir_projeto_ui(ifc)
        _esperar_fechamento(w, timeout=60.0)
        _drenar(0.3)

        assert lotes, "carregador real nao entregou lote"
        for i, (ocultos, transp) in enumerate(lotes):
            assert esperados <= ocultos, f"lote {i}: peca oculta entrou visivel ({sorted(esperados - ocultos)})"
            assert p_transp not in ocultos
            assert transp.get(p_transp) == pytest.approx(ALFA), f"lote {i}: transparencia salva ausente"
        assert inicios == [False], f"arvore deve comecar uma vez, antes do concluido: {inicios}"
        assert esperados <= set(v._guids_ocultos)
