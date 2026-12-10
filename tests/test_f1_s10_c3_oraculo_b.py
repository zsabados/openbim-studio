# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C3 parte B: casos 7-15 (reabrir com thread viva, fechamento/autosave, barra, closeEvent, bloqueio, arvore None, zero lotes, D17)."""
from __future__ import annotations

import multiprocessing
import threading
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app import arvore_painel, autosave as A, diario as D, obim_zip
from openbim_app.trava import TravaProjeto
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _janela_isolada,
    _patch_abrir_projeto,
    _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta, _trava_esta_livre
from test_f1_s10_c3_oraculo_a import _drenar, _gerar_ifc_3d, _observar_lotes, _verificar_tela_vazia


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def test_07_cancelar_e_reabrir_mesmo_arquivo_com_thread_velha_viva(tmp_path, monkeypatch):
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra", "Reabrir.ifc")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=tmp_path / "rec")
    travou_1, liberar_1 = threading.Event(), threading.Event()
    chamadas, real_abrir = [0], A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        chamadas[0] += 1
        pr = real_abrir(*args, **kwargs)
        if chamadas[0] == 1:
            travou_1.set()
            liberar_1.wait(timeout=10.0)
        return pr

    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, aberturas_3d):
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            with _responder_dialogo(lambda _b, btns: btns[0] if btns else None, timeout_ms=5000) as vistos:
                w.abrir_projeto_ui(str(casa))
                assert _aguardar(travou_1.is_set, timeout=10.0)
                assert w.cancelar_abertura() is True
                w.abrir_projeto_ui(str(casa))
                assert w.abertura_em_curso() is True
                liberar_1.set()
                assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
                w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
                assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0)
            assert vistos == [], f"nao pode abrir dialogo de projeto travado: {vistos}"
            assert w.projeto is not None and w.projeto.somente_leitura is False
            assert Path(w.projeto.caminho).resolve() == casa.resolve()
            assert len(aberturas_3d) >= 2
        assert _trava_esta_livre(pasta_proj, casa)
    finally:
        liberar_1.set()


def test_08_salvar_desligado_durante_abertura_e_autosave_so_no_fechamento(tmp_path, monkeypatch):
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "Fechamento.ifc")
    arvore_entrou, liberar_arvore = threading.Event(), threading.Event()
    real_construir, real_abrir = arvore_painel.construir_arvore, A.abrir_projeto
    autosave_iniciou = [0]

    def fake_construir(modelo):
        arvore_entrou.set()
        liberar_arvore.wait(timeout=10.0)
        return real_construir(modelo)

    def fake_abrir(*args, **kwargs):
        pr = real_abrir(*args, **kwargs)
        orig = pr.autosave.iniciar
        pr.autosave.iniciar = lambda: (autosave_iniciou.__setitem__(0, autosave_iniciou[0] + 1), orig())[1]
        return pr

    monkeypatch.setattr(arvore_painel, "construir_arvore", fake_construir)
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            w.abrir_projeto_ui(str(casa))
            assert w.abertura_em_curso() is True
            assert not w.action_save.isEnabled() and not w.action_save_as.isEnabled()

            assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            assert w.abertura_em_curso() is True and autosave_iniciou[0] == 0
            assert not w.action_save.isEnabled() and not w.action_save_as.isEnabled()

            w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
            assert _aguardar(arvore_entrou.is_set, timeout=10.0)
            assert w.abertura_em_curso() is True and autosave_iniciou[0] == 0
            assert not w.action_save.isEnabled() and not w.action_save_as.isEnabled()

            liberar_arvore.set()
            assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0)
            assert w.action_save.isEnabled() is True and w.action_save_as.isEnabled() is True
            assert autosave_iniciou[0] == 1
            assert not w.barra_estado._timer_progresso.isActive()
    finally:
        liberar_arvore.set()


def test_09_botao_cancelar_da_barra_chama_cancelar_abertura(tmp_path, monkeypatch):
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra", "Botao.ifc")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=tmp_path / "rec")
    iniciou, liberar, terminou = threading.Event(), threading.Event(), threading.Event()
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        iniciou.set()
        liberar.wait(timeout=10.0)
        try:
            return real_abrir(*args, **kwargs)
        finally:
            terminou.set()

    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            marcar_cancelado, lotes_apos = _observar_lotes(w)
            avisos = []
            w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
            w.show()
            QApplication.processEvents()

            w.abrir_projeto_ui(str(casa))
            assert _aguardar(iniciou.is_set, timeout=10.0)
            assert w.abertura_em_curso() is True

            w.barra_estado._relogio.elapsed = lambda: 12000
            w.barra_estado._reavaliar_modo()
            QApplication.processEvents()
            assert w.barra_estado._btn_cancelar.isVisible()

            marcar_cancelado()
            QTest.mouseClick(w.barra_estado._btn_cancelar, Qt.MouseButton.LeftButton)
            QApplication.processEvents()

            _verificar_tela_vazia(w)
            assert any("Abertura cancelada." in a for a in avisos + [w.statusBar().currentMessage()])

            liberar.set()
            assert _aguardar(terminou.is_set, timeout=10.0)
            _drenar(1.0)
            assert lotes_apos() == 0 and _trava_esta_livre(pasta_proj, casa)
    finally:
        liberar.set()


def test_10_cancelar_abertura_apos_fechamento_retorna_false_sem_mudar_estado(tmp_path, monkeypatch):
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "Pronto.ifc")
    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        w.abrir_projeto_ui(str(casa))
        assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0)

        pr_antes, titulo_antes = w.projeto, w.windowTitle()
        assert pr_antes is not None and not w.painel_modelo.esta_vazio()
        assert w.cancelar_abertura() is False
        assert w.projeto is pr_antes and w.windowTitle() == titulo_antes
        assert not w.painel_modelo.esta_vazio() and w.abertura_em_curso() is False


def test_11_close_event_no_meio_da_carga_fecha_sem_pergunta_filho_nem_trava(tmp_path, monkeypatch):
    casa, gid_proj, gid_wall = _gerar_ifc_3d(tmp_path / "obra_close", paredes=30)
    pasta_proj = D.pasta_projeto(D.chave_local(casa, gid_proj), pasta_base=tmp_path / "rec")
    monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{gid_wall}=5")

    with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
        w.show()
        QApplication.processEvents()
        w.abrir_projeto_ui(str(casa))
        assert _aguardar(lambda: w.projeto is not None and w.viewport_3d.carga_em_curso(), timeout=20.0)
        assert w.abertura_em_curso() is True

        with _responder_dialogo(lambda _b, btns: btns[0] if btns else None, timeout_ms=5000) as vistos:
            w.close()
            _drenar(0.3)

        assert vistos == [], f"closeEvent durante abertura nao pode perguntar: {vistos}"
        assert not w.isVisible()
        assert multiprocessing.active_children() == []
        assert _trava_esta_livre(pasta_proj, casa)


def test_12_edicoes_bloqueadas_durante_carga_com_aviso_e_reabertura_limpa(tmp_path, monkeypatch):
    casa, _, g_wall = _criar_ifc_com_parede(tmp_path / "obra", "Bloqueio.ifc")
    arvore_entrou, liberar_arvore = threading.Event(), threading.Event()
    real_construir, segurar = arvore_painel.construir_arvore, [True]

    def fake_construir(modelo):
        if segurar[0]:
            arvore_entrou.set()
            liberar_arvore.wait(timeout=10.0)
        return real_construir(modelo)

    monkeypatch.setattr(arvore_painel, "construir_arvore", fake_construir)
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            avisos = []
            w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
            w.statusBar().messageChanged.connect(lambda msg: avisos.append(msg) if msg else None)
            marcar_cancelado, lotes_apos = _observar_lotes(w)

            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
            w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
            assert _aguardar(arvore_entrou.is_set, timeout=10.0)
            assert w.abertura_em_curso() is True

            avisos.clear()
            w.viewport_3d.botao_corte.click()
            QApplication.processEvents()
            assert not w.viewport_3d.estado_corte()["ativo"]
            assert any("Aguarde terminar de abrir." in a for a in avisos)

            avisos.clear()
            w.viewport_3d.menu_contexto_pedido.emit((g_wall,), QPoint(10, 10))
            QApplication.processEvents()
            assert any("Aguarde terminar de abrir." in a for a in avisos)

            avisos.clear()
            w.viewport_3d.camadas_pedido.emit()
            QApplication.processEvents()
            assert any("Aguarde terminar de abrir." in a for a in avisos)

            marcar_cancelado()
            assert w.cancelar_abertura() is True
            segurar[0] = False
            liberar_arvore.set()
            _drenar(1.0)
            assert lotes_apos() == 0
            _verificar_tela_vazia(w)

            with _responder_dialogo(lambda _b, btns: btns[0] if btns else None, timeout_ms=5000) as vistos:
                w.abrir_projeto_ui(str(casa))
                assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
                w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
                assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0)
            assert vistos == [], f"reabertura nao pode oferecer recuperacao: {vistos}"
            assert w.projeto.recuperado is False
    finally:
        segurar[0] = False
        liberar_arvore.set()


def test_13_falha_da_arvore_raiz_none_desfaz_com_erro_e_religa_salvar(tmp_path, monkeypatch):
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra", "SemArvore.ifc")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=tmp_path / "rec")
    monkeypatch.setattr(arvore_painel, "construir_arvore", lambda _m: None)

    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        w.show_error_dialogs = False
        marcar_cancelado, lotes_apos = _observar_lotes(w)
        w.abrir_projeto_ui(str(casa))
        assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
        assert not w.action_save.isEnabled()

        marcar_cancelado()
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0)
        _drenar(1.0)

        assert lotes_apos() == 0
        _verificar_tela_vazia(w)
        assert w.last_error is not None and len(w.last_error.strip()) > 0
        assert w.action_save.isEnabled() is True and w.action_save_as.isEnabled() is True
        assert _trava_esta_livre(pasta_proj, casa)


def test_14_modelo_sem_lotes_fecha_pelo_concluido(tmp_path, monkeypatch):
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra", "ZeroLotes.ifc")
    with _janela_isolada(tmp_path, monkeypatch, desativar_adaptador=False) as (w, _):
        w.abrir_projeto_ui(str(casa))
        assert w.abertura_em_curso() is True
        assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), timeout=20.0)
        assert w.viewport_3d._caixas == {} and not w.painel_modelo.esta_vazio()
        assert w.action_save.isEnabled() is True and w.action_save_as.isEnabled() is True
        assert not w.barra_estado._timer_progresso.isActive()


def test_15_projeto_ja_aberto_e_lateral_incompativel_mantem_s08_e_relogio(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    # 15a) ProjetoJaAberto -> oferta de somente leitura mantem a mesma abertura (relogio nao zera)
    casa1, meta1, _ = _criar_ifc_com_parede(tmp_path / "obra_travada", "Travado.ifc")
    pasta1 = D.pasta_projeto(D.chave_local(casa1, meta1["ifc_project_globalid"]), pasta_base=base)
    trava_externa = TravaProjeto.adquirir(pasta1, ifc_caminho=casa1)
    try:
        with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
            inicios, orig = [0], w.barra_estado.iniciar_progresso
            monkeypatch.setattr(w.barra_estado, "iniciar_progresso", lambda *a, **kw: (inicios.__setitem__(0, inicios[0] + 1), orig(*a, **kw))[1])
            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "somente leitura"), timeout_ms=5000) as vistos:
                w.abrir_projeto_ui(str(casa1))
                assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
                w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
                assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0)
            assert len(vistos) == 1 and w.projeto.somente_leitura is True
            assert inicios[0] == 1 and w.action_save.isEnabled() is True
    finally:
        trava_externa.soltar()

    # 15b) LateralIncompativel -> retentativa somente leitura mantem a mesma abertura (relogio nao zera)
    casa2, obim2, _ = _preparar_par_com_pasta(tmp_path / "obra_inc", base, "PastaFutura", "Futuro.ifc")
    lido = obim_zip.ler(obim2)
    obim_zip.escrever(obim2, lido.lateral, {**lido.manifesto, "format_version": "9.0.0"})

    with _janela_isolada(tmp_path, monkeypatch, concluir_3d=False) as (w, _):
        w.show_error_dialogs = False
        inicios2, orig2 = [0], w.barra_estado.iniciar_progresso
        monkeypatch.setattr(w.barra_estado, "iniciar_progresso", lambda *a, **kw: (inicios2.__setitem__(0, inicios2[0] + 1), orig2(*a, **kw))[1])
        w.abrir_projeto_ui(str(casa2))
        assert _aguardar(lambda: w.projeto is not None, timeout=10.0)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0)
        assert w.projeto.somente_leitura is True and inicios2[0] == 1 and w.action_save.isEnabled() is True
