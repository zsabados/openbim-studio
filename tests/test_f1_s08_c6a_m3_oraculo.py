# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a-M3: religar paineis de A com sessao.ler() ocupada.

Defeito M3: MainWindow._religar_paineis_projeto_atual pede sessao.escrever(espera=1.0)
so para ler o corte; enquanto autosave segura sessao.ler(), cancelamento (Esc) ou erro
na troca A -> B estoura ModeloOcupado e deixa pastas/corte/visibilidade de A desligados
(e suprime a mensagem de erro no ramo de falha).
"""
from __future__ import annotations

from contextlib import contextmanager
import threading

from test_f1_s08_c5_oraculo_a import _acao_por_texto
from test_f1_s08_c6a2_oraculo_a import _aguardar, _criar_ifc_com_parede, _janela_isolada, _responder_dialogo
from test_f1_s08_c6a3_oraculo import _criar_sessao_caida
from test_f1_s08_c6a_fix_oraculo import _abrir_projeto_pronto
from test_f1_s08_c6a_iso_oraculo import _par_obras, _preparar_a_com_estado_na_tela


@contextmanager
def _segurar_leitura(sessao):
    entrou, soltar = threading.Event(), threading.Event()

    def _leitor():
        with sessao.ler():
            entrou.set()
            soltar.wait(timeout=15.0)

    t = threading.Thread(target=_leitor, daemon=True)
    t.start()
    assert entrou.wait(timeout=5.0), "thread leitora nao entrou em sessao.ler()"
    try:
        yield
    finally:
        soltar.set()
        t.join(timeout=5.0)


def _conferir_paineis_religados_e_editaveis(w, pr_a, guid_a: str, snap: dict, nova_pasta: str) -> None:
    assert w.projeto is pr_a
    assert w.painel_modelo.sessao_pastas._sessao is pr_a.sessao, "painel de pastas ficou desligado de A"
    assert w.viewport_3d._corte_sessao is pr_a.sessao, "corte ficou desligado de A"
    assert w.controle_visibilidade._sessao is pr_a.sessao, "visibilidade ficou desligada de A"

    assert "*" not in w.windowTitle()
    w.painel_modelo.sessao_pastas.criar(nova_pasta)
    assert nova_pasta in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
    assert pr_a.lateral.canonico() != snap["lat_a"], "edicao de pasta nao gravou no Lateral de A"
    assert pr_a.diario.ultimo_seq > snap["seq_a"], "edicao de pasta nao gravou no diario de A"
    assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0), "edicao nao marcou '*' no titulo"

    seq_corte = pr_a.diario.ultimo_seq
    w.viewport_3d.desligar_corte()
    assert pr_a.diario.ultimo_seq > seq_corte, "edicao de corte nao gravou no diario de A"
    assert pr_a.lateral.obter("corte", "atual")["ativo"] is False

    seq_vis = pr_a.diario.ultimo_seq
    _acao_por_texto(w.controle_visibilidade.menu([guid_a]), "Mostrar elemento").trigger()
    assert guid_a not in w.controle_visibilidade.vis.ocultos()
    assert pr_a.diario.ultimo_seq > seq_vis, "edicao de visibilidade nao gravou no diario de A"


def test_m3_cancelamento_esc_com_leitura_ativa_religa_paineis_de_a(tmp_path, monkeypatch):
    casa_a, guid_a, casa_b, _ = _par_obras(tmp_path)
    _criar_sessao_caida(casa_b, tmp_path / "rec", "PastaRecB")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        snap = _preparar_a_com_estado_na_tela(w, guid_a)
        pr_a = snap["pr_a"]

        with _segurar_leitura(pr_a.sessao):
            with _responder_dialogo(lambda _b, _btns: "ESC") as vistos:
                w.abrir_projeto_ui(str(casa_b))
                assert w._abertura_em_curso is not None
                assert _aguardar(lambda: len(vistos) >= 1 and w._abertura_em_curso is None, timeout=10.0)

        _conferir_paineis_religados_e_editaveis(w, pr_a, guid_a, snap, "PosEscOcupado")


def test_m3_erro_troca_com_leitura_ativa_religa_paineis_de_a_e_exibe_erro(tmp_path, monkeypatch):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b = tmp_path / "obra_b" / "B_quebrado.ifc"
    casa_b.parent.mkdir(parents=True, exist_ok=True)
    casa_b.write_text("NAO E UM IFC VALIDO\n", encoding="utf-8")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        snap = _preparar_a_com_estado_na_tela(w, guid_a)
        pr_a = snap["pr_a"]
        w.last_error = None

        with _segurar_leitura(pr_a.sessao):
            w.abrir_projeto_ui(str(casa_b))
            assert w._abertura_em_curso is not None
            assert _aguardar(lambda: w._abertura_em_curso is None, timeout=10.0)

        assert w.last_error, "mensagem de erro de abertura nao apareceu apos falha com leitura ativa"
        _conferir_paineis_religados_e_editaveis(w, pr_a, guid_a, snap, "PosErroOcupado")
