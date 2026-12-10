# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C3 parte C: achados da revisao Opus (LOTE_OPUS_120).

P1/P2: erro na troca nao deixa o estado preso em "abrindo".
M1: abrir C durante a troca para B nao reaproveita o estado da abertura de B.
M2: troca com erro de 3D ou de arvore deixa o projeto que fica vivo com autosave ligado.
Desde o C4 (D4): erro na troca volta ao projeto anterior (A), que redesenha e fica pronto.
P3: durante a abertura, menu do corte (Caixa, Plano, Redefinir), alca e plano por
dois cliques nao gravam no diario e avisam; o botao do corte segue habilitado.
"""
from __future__ import annotations

import contextlib
import multiprocessing
import threading

import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import arvore_painel
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _criar_ifc_com_parede,
    _esperar_fechamento,
    _janela_isolada,
    _responder_dialogo,
)

AVISO = "Aguarde terminar de abrir."


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def _abrir_completo(w, ifc, guid=None):
    w.abrir_projeto_ui(str(ifc))
    assert _aguardar(lambda: w.projeto is not None and str(w.projeto.caminho).endswith(ifc.name), timeout=10.0)
    if guid is not None:
        w.viewport_3d._caixas[guid] = ((0.0, 0.0, 0.0), (4.0, 4.0, 4.0))
    w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
    _esperar_fechamento(w)


def _trocar_para(w, ifc):
    w.abrir_projeto_ui(str(ifc))
    assert _aguardar(lambda: w.projeto is not None and str(w.projeto.caminho).endswith(ifc.name), timeout=10.0)


def _autosave_rodando(pr) -> bool:
    t = getattr(pr.autosave, "_thread", None)
    return t is not None and t.is_alive()


def _voltou_a(w, ab3d, n_antes, pr_a, *, recarga: bool | None) -> None:
    """Erro na troca (C4 item 4/6b): A volta, redesenha se o 3D foi tocado e fica pronto."""
    assert _aguardar(lambda: w.projeto is pr_a, timeout=10.0), (
        f"erro na troca nao voltou ao anterior: {getattr(w.projeto, 'caminho', None)}"
    )
    redesenhou = len(ab3d) > n_antes
    if recarga is not None:
        assert redesenhou is recarga, f"recarga de A esperada={recarga}: {ab3d[n_antes:]}"
    if redesenhou:
        assert ab3d[-1].endswith("A.ifc"), ab3d[n_antes:]
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
    assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0), "estado preso em abrindo"
    _estado_livre(w)
    assert str(w.projeto.caminho).endswith("A.ifc")
    assert _autosave_rodando(w.projeto), "projeto que ficou vivo sem autosave (M2)"


def _estado_livre(w) -> None:
    assert w.abertura_em_curso() is False, "estado preso em abrindo"
    assert w._abertura_s10 is None
    assert w.action_save.isEnabled() and w.action_save_as.isEnabled()
    assert w.painel_modelo.painel_pastas.isEnabled()


# P1 --------------------------------------------------------------------------------


def test_p1_troca_com_carga_erro_solta_estado_e_liga_autosave(tmp_path, monkeypatch):
    a, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "A.ifc")
    b, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "B.ifc")
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, ab3d):
        w.show_error_dialogs = False
        _abrir_completo(w, a)
        pr_a = w.projeto
        _trocar_para(w, b)
        n = len(ab3d)
        assert w.abertura_em_curso() is True
        texto = "a carga anterior ainda não terminou; tente de novo em instantes"
        w.viewport_3d.carga_erro.emit(texto)
        QApplication.processEvents()
        _voltou_a(w, ab3d, n, pr_a, recarga=True)
        assert w.last_error == texto
        assert w.cancelar_abertura() is False


# P2 --------------------------------------------------------------------------------


def test_p2_troca_com_erro_ao_ligar_projeto_nao_fica_preso(tmp_path, monkeypatch):
    a, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "A.ifc")
    b, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "B.ifc")
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, ab3d):
        w.show_error_dialogs = False
        _abrir_completo(w, a)
        pr_a = w.projeto
        orig = w.controle_visibilidade.vincular

        def _falha(*args, **kw):
            # so o projeto novo (B) falha ao ligar; A precisa religar ao voltar
            if args and args[0] is not None and args[0] is not pr_a.sessao:
                raise RuntimeError("falha forcada")
            return orig(*args, **kw)

        monkeypatch.setattr(w.controle_visibilidade, "vincular", _falha)
        n = len(ab3d)
        w.abrir_projeto_ui(str(b))
        assert _aguardar(lambda: bool(w.last_error), timeout=10.0)
        _voltou_a(w, ab3d, n, pr_a, recarga=True)


# M1 --------------------------------------------------------------------------------


def test_m1_abrir_c_durante_troca_para_b_recria_estado_da_abertura(tmp_path, monkeypatch):
    a, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "A.ifc")
    b, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "B.ifc")
    c, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "C.ifc")
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        w.show_error_dialogs = False
        _abrir_completo(w, a)
        _trocar_para(w, b)
        _trocar_para(w, c)
        ab = w._abertura_s10
        assert ab is not None
        assert ab["caminho"] == c.resolve(), f"estado da abertura ainda aponta {ab['caminho'].name}"
        assert ab["trocando"] is True
        assert ab["desenho_pronto"] is False
        # o 3D de C fecha a abertura de C
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _esperar_fechamento(w)
        assert str(w.projeto.caminho).endswith("C.ifc")


# M2 --------------------------------------------------------------------------------


@pytest.mark.parametrize("onde", ["3d", "arvore"])
def test_m2_troca_com_erro_de_3d_ou_arvore_mantem_projeto_com_autosave(tmp_path, monkeypatch, onde):
    a, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "A.ifc")
    b, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "B.ifc")
    entrou, liberar, segurar = threading.Event(), threading.Event(), [False]
    real = arvore_painel.construir_arvore

    def fake(modelo):
        if segurar[0]:
            entrou.set()
            liberar.wait(timeout=10.0)
            return None
        return real(modelo)

    monkeypatch.setattr(arvore_painel, "construir_arvore", fake)
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, ab3d):
            w.show_error_dialogs = False
            _abrir_completo(w, a)
            pr_a = w.projeto
            segurar[0] = onde == "arvore"
            _trocar_para(w, b)
            n = len(ab3d)
            assert w.abertura_em_curso() is True
            if onde == "3d":
                w.viewport_3d.carga_terminou.emit(ResumoCarga("erro", "falha"))
            else:
                # a arvore so nasce depois do 3D concluido
                w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
                assert _aguardar(entrou.is_set, timeout=10.0)
                assert w.abertura_em_curso() is True
                segurar[0] = False  # a thread de B ja entrou e devolve None; a arvore de A carrega normal
                liberar.set()
            assert _aguardar(lambda: bool(w.last_error), timeout=10.0)
            _voltou_a(w, ab3d, n, pr_a, recarga=True)
            assert w.last_error
    finally:
        segurar[0] = False
        liberar.set()


# P3 --------------------------------------------------------------------------------


@contextlib.contextmanager
def _reabrir_com_corte_e_arvore_presa(tmp_path, monkeypatch):
    """Salva um corte caixa ativo, reabre o arquivo e segura a arvore: abertura em curso com corte restaurado."""
    casa, _, g = _criar_ifc_com_parede(tmp_path / "obra", "Corte.ifc")
    entrou, liberar, segurar = threading.Event(), threading.Event(), [False]
    real = arvore_painel.construir_arvore

    def fake(modelo):
        if segurar[0]:
            entrou.set()
            liberar.wait(timeout=10.0)
        return real(modelo)

    monkeypatch.setattr(arvore_painel, "construir_arvore", fake)
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            w.show_error_dialogs = False
            _abrir_completo(w, casa, g)
            v = w.viewport_3d
            v.botao_corte.click()
            assert v.estado_corte()["ativo"]
            v._corte_caixa = ((0.5, 0.5, 0.5), (1.0, 1.0, 1.0))
            v._persistir_corte()
            assert w.salvar_projeto()
            segurar[0] = True
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            v._caixas[g] = ((0.0, 0.0, 0.0), (4.0, 4.0, 4.0))
            v.carga_terminou.emit(ResumoCarga("concluido", None))
            assert _aguardar(entrou.is_set, timeout=10.0)
            assert w.abertura_em_curso()
            assert v.estado_corte()["ativo"], "corte salvo nao restaurado"
            avisos: list[str] = []
            v.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
            yield w, v, casa, avisos

            def _soltar():
                segurar[0] = False
                liberar.set()

            # cancela, solta a arvore e reabre: nada gravado durante a abertura, logo sem recuperacao
            seq = w.projeto.diario.ultimo_seq
            w.cancelar_abertura()
            _soltar()
            with _responder_dialogo(lambda _b, btns: btns[-1] if btns else None, timeout_ms=4000) as vistos:
                w.abrir_projeto_ui(str(casa))
                assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            assert len(vistos) == 0, f"recuperacao oferecida apos editar o corte na abertura (seq {seq})"
    finally:
        segurar[0] = False
        liberar.set()


def test_p3_menu_do_corte_bloqueado_durante_abertura_botao_habilitado(tmp_path, monkeypatch):
    with _reabrir_com_corte_e_arvore_presa(tmp_path, monkeypatch) as (w, v, _casa, avisos):
        seq0 = w.projeto.diario.ultimo_seq
        assert v.botao_corte.isEnabled(), "botao do corte deve seguir habilitado (o clique avisa)"
        menu = v.botao_corte.menu()
        assert menu is not None
        menu.aboutToShow.emit()
        QApplication.processEvents()
        acoes = [ac for ac in menu.actions() if not ac.isSeparator()]
        assert len(acoes) >= 3, "menu deve ter Caixa, Plano e Redefinir"
        aviso_menu = any(AVISO in a for a in avisos + [w.statusBar().currentMessage()])
        ligadas = [ac.text() for ac in acoes if ac.isEnabled()]
        for ac in acoes:
            ac.trigger()
        v._ac_corte_plano.trigger()
        v._ac_corte_caixa.trigger()
        avisos.clear()
        v.redefinir_corte()
        QApplication.processEvents()
        assert w.projeto.diario.ultimo_seq == seq0, "menu do corte gravou no diario durante a abertura"
        assert not ligadas, f"acoes do menu do corte ligadas durante a abertura: {ligadas}"
        assert aviso_menu, "abrir o menu do corte durante a abertura sem aviso"
        assert any(AVISO in a for a in avisos), "Redefinir durante a abertura sem aviso"
        assert v.estado_corte()["ativo"] and v.estado_corte_completo()["modo"] == "caixa"


def test_p3_menu_do_corte_volta_ao_fechar_abertura(tmp_path, monkeypatch):
    casa, _, g = _criar_ifc_com_parede(tmp_path / "obra", "Menu.ifc")
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        w.show_error_dialogs = False
        _abrir_completo(w, casa, g)
        menu = w.viewport_3d.botao_corte.menu()
        menu.aboutToShow.emit()
        QApplication.processEvents()
        acoes = [ac for ac in menu.actions() if not ac.isSeparator()]
        assert acoes and all(ac.isEnabled() for ac in acoes), "acoes do menu do corte desligadas fora da abertura"


def test_p3_alca_e_plano_por_dois_cliques_nao_gravam_durante_abertura(tmp_path, monkeypatch):
    with _reabrir_com_corte_e_arvore_presa(tmp_path, monkeypatch) as (w, v, _casa, avisos):
        seq0 = w.projeto.diario.ultimo_seq
        # alca: fim de um arrasto que mudou a caixa
        caixa0 = v._corte_caixa
        monkeypatch.setattr(v, "_alca_no_ponto", lambda _ev: (None, None))
        v._corte_arrasto = (0, None, caixa0)
        v._corte_caixa = ((0.2, 0.5, 0.5), (1.0, 1.0, 1.0))
        v._encerrar_arrasto_alca(None)
        assert v._corte_arrasto is None
        assert w.projeto.diario.ultimo_seq == seq0, "alca gravou no diario durante a abertura"
        assert any(AVISO in a for a in avisos), "fim do arrasto da alca sem aviso"
        # plano por dois cliques
        avisos.clear()
        v._corte_modo, v._corte_plano, v._corte_plano_p1 = "plano", None, None
        pontos = iter([(0.0, 0.0, 0.0), (3.0, 0.0, 0.0)])
        monkeypatch.setattr(v, "_ponto_em_pos", lambda _x, _y: next(pontos))
        v._registrar_ponto_plano(10.0, 10.0)
        v._registrar_ponto_plano(50.0, 10.0)
        QApplication.processEvents()
        assert w.projeto.diario.ultimo_seq == seq0, "plano por dois cliques gravou no diario durante a abertura"
        assert v._corte_plano is None, "plano definido por dois cliques durante a abertura"
        assert any(AVISO in a for a in avisos), "dois cliques do plano sem aviso"
        # volta ao modo salvo para nao gravar nada ao cancelar
        v._corte_modo, v._corte_caixa = "caixa", caixa0
