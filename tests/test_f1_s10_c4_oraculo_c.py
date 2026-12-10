# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C4 parte C: achados da revisao Opus (LOTE_OPUS_123).

B1: fechar a janela durante a recarga de A (troca ja cancelada) pergunta pelas alteracoes de A.
B2: abrir C durante A->B (B ligado) e C falhar ou ser cancelado em `abrir_projeto`: A redesenha e fica pronto.
M1: erro na recarga de A nao deixa estado pendente e Ctrl+S nao grava a camera do 3D vazio.
Cenario: ver `test_f1_s10_c4_oraculo_a`.
"""
from __future__ import annotations

import multiprocessing
import threading
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import autosave as A, estado_projeto as ep, obim_zip
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _patch_abrir_projeto,
    _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _trava_esta_livre
from test_f1_s10_c3_oraculo_a import _drenar
from test_f1_s10_c4_oraculo_a import (
    DESCARTAR,
    _a_sem_soltar,
    _cam_igual,
    _cancelar,
    _cenario,
    _concluir_recarga_a,
    _sha,
    _voltou_a,
)


def CANCELAR(_b, btns):
    return _botao_contendo(btns, "cancelar", "cancel")


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def _cancelar_e_recarregar_a(c) -> None:
    """Cancela A->B com B ligado: A volta com '*' e comeca a recarga do 3D (sem concluir)."""
    w = c.w
    _cancelar(c)
    assert w.projeto is c.pr_a
    assert _aguardar(lambda: len(c.ab3d) > c.n3d_antes and c.ab3d[-1].endswith("A.ifc"), timeout=10.0), (
        "A nao comecou a redesenhar"
    )
    assert w.abertura_em_curso() is True, "recarga de A deve estar em curso"
    assert "*" in w.windowTitle(), w.windowTitle()


# B1 --------------------------------------------------------------------------------


def test_b1_fechar_durante_recarga_de_a_pergunta_e_descartar_fecha_tudo(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        w.show()
        QApplication.processEvents()
        _cancelar_e_recarregar_a(c)
        with _responder_dialogo(DESCARTAR) as vistos:
            w.close()
            _drenar(0.3)
        assert len(vistos) == 1, f"fechar com alteracoes de A (troca ja cancelada) deve perguntar: {vistos}"
        assert "A.ifc" in vistos[0]["texto"], vistos[0]
        assert not w.isVisible()
        assert multiprocessing.active_children() == []
        assert _aguardar(lambda: c.fechou_a.is_set() and _trava_esta_livre(c.pasta_a, c.casa_a), timeout=10.0)
        assert _trava_esta_livre(c.pasta_b, c.casa_b)
        assert _sha(c.casa_a.with_suffix(".obim")) == c.obim_a_antes, "Descartar gravou o .obim de A"


def test_b1_fechar_durante_recarga_de_a_cancelar_mantem_a_pronto(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        w.show()
        QApplication.processEvents()
        _cancelar_e_recarregar_a(c)
        with _responder_dialogo(CANCELAR) as vistos:
            w.close()
            _drenar(0.3)
        assert len(vistos) == 1, f"fechar com alteracoes de A deve perguntar: {vistos}"
        assert w.isVisible(), "Cancelar no fechamento deve manter a janela aberta"
        assert w.projeto is c.pr_a and w.windowTitle().startswith("*A.ifc"), w.windowTitle()
        _a_sem_soltar(c)
        assert not _trava_esta_livre(c.pasta_a, c.casa_a)
        # A segue utilizavel: o redesenho (o mesmo ou um novo) termina e A fica pronto
        _concluir_recarga_a(c)
        assert w.projeto is c.pr_a and "NaoSalvaA" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
        assert _cam_igual(w.viewport_3d.estado_camera(), c.cam_a), "camera de A nao voltou"
        assert _sha(c.casa_a.with_suffix(".obim")) == c.obim_a_antes


# B2 --------------------------------------------------------------------------------


def test_b2_abrir_c_invalido_durante_troca_a_b_volta_a_redesenhado(tmp_path, monkeypatch):
    ruim = tmp_path / "obra_c" / "C.ifc"
    ruim.parent.mkdir(parents=True)
    ruim.write_text("lixo")
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        w.last_error = None
        with _responder_dialogo(DESCARTAR) as vistos:
            w.abrir_projeto_ui(str(ruim))
            assert _aguardar(lambda: bool(w.last_error), timeout=10.0), "falha ao abrir C sem mensagem"
            _drenar(0.3)
        assert len(vistos) <= 1, vistos
        assert w.projeto is c.pr_a, f"C invalido deve voltar a A: {getattr(w.projeto, 'caminho', None)}"
        assert w.abertura_em_curso() is True and c.ab3d[-1].endswith("A.ifc"), (
            f"A voltou sem redesenho (3D vazio, arvore limpa): {c.ab3d[c.n3d_antes:]}"
        )
        _voltou_a(c)


def test_b2_cancelar_c_em_abrir_projeto_durante_troca_a_b_volta_a_redesenhado(tmp_path, monkeypatch):
    casa_c, _, _ = _criar_ifc_com_parede(tmp_path / "obra_c", "C.ifc")
    entrou_c, liberar_c, fechou_c = threading.Event(), threading.Event(), threading.Event()
    try:
        with _cenario(tmp_path, monkeypatch) as c:
            w = c.w
            anterior_fake = A.abrir_projeto

            def fake_c(ifc, *args, **kwargs):
                if Path(ifc).resolve() != casa_c.resolve():
                    return anterior_fake(ifc, *args, **kwargs)
                entrou_c.set()
                liberar_c.wait(timeout=10.0)
                pr = anterior_fake(ifc, *args, **kwargs)
                orig = pr.diario.fechar
                pr.diario.fechar = lambda: (fechou_c.set(), orig())[1]
                return pr

            _patch_abrir_projeto(monkeypatch, fake_c)
            with _responder_dialogo(DESCARTAR):
                w.abrir_projeto_ui(str(casa_c))
                assert _aguardar(entrou_c.is_set, timeout=10.0)
            assert w.abertura_em_curso() is True
            _cancelar(c)
            assert _aguardar(lambda: w.projeto is c.pr_a, timeout=10.0), (
                f"cancelar C nao voltou a A: {getattr(w.projeto, 'caminho', None)}"
            )
            assert _aguardar(lambda: w.abertura_em_curso() and c.ab3d[-1].endswith("A.ifc"), timeout=10.0), (
                f"A voltou sem redesenho (3D vazio, arvore limpa): {c.ab3d[c.n3d_antes:]}"
            )
            _voltou_a(c)
            liberar_c.set()
            assert _aguardar(fechou_c.is_set, timeout=10.0), "C aberto depois do cancelamento nao foi encerrado"
            _drenar(0.3)
            assert w.projeto is c.pr_a and not c.ab3d[-1].endswith("C.ifc")
            _a_sem_soltar(c)
    finally:
        liberar_c.set()


# M1 --------------------------------------------------------------------------------


def test_m1_erro_na_recarga_de_a_sem_pendencia_e_salvar_nao_grava_camera_do_3d_vazio(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        obim_a = c.casa_a.with_suffix(".obim")
        cam_antes = obim_zip.ler(obim_a).lateral.obter("camera", "atual")
        assert cam_antes is not None
        _cancelar_e_recarregar_a(c)
        w.viewport_3d.carga_terminou.emit(ResumoCarga("erro", "x"))
        assert _aguardar(lambda: not w.abertura_em_curso(), timeout=10.0), "erro na recarga deixou A em abrindo"
        _drenar(0.2)
        assert w.projeto is c.pr_a
        assert w._abertura_s10 is None
        assert w._estado_inicial_pendente is None, "estado inicial de A ficou pendente depois do erro"
        _a_sem_soltar(c)
        assert w.action_save.isEnabled(), "A vivo com alteracoes deve poder salvar"
        with _responder_dialogo(DESCARTAR) as vistos:
            assert w.salvar_projeto() is True
        assert vistos == []
        cam = obim_zip.ler(obim_a).lateral.obter("camera", "atual")
        assert cam is not None
        cam_r = ep.restaurar_camera(cam)
        assert _cam_igual(cam_r, c.cam_a) or _cam_igual(cam_r, ep.restaurar_camera(cam_antes)), (
            f"Ctrl+S depois do erro na recarga gravou a camera do 3D vazio: {cam}"
        )
