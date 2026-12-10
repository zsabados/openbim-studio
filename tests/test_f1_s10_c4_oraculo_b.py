# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S10-C4 parte B: troca de projeto (casos 7-10, 8b, 8c).

Cenario e API exigida: ver `test_f1_s10_c4_oraculo_a`.
"""
from __future__ import annotations

import multiprocessing

import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import estado_projeto as ep, obim_zip
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c6a2_oraculo_a import _aguardar, _criar_ifc_com_parede, _esperar_fechamento, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _trava_esta_livre
from test_f1_s10_c3_oraculo_a import _drenar
from test_f1_s10_c4_oraculo_a import (
    CAIXA,
    DESCARTAR,
    _autosave_rodando,
    _cam_igual,
    _cancelar,
    _cenario,
    _concluir_recarga_a,
    _sha,
    _voltou_a,
)


@pytest.fixture(autouse=True)
def _sem_filhos_sobrando():
    yield
    for p in multiprocessing.active_children():
        p.kill()
        p.join(5)


def test_07_abrir_c_durante_troca_a_b_pergunta_de_a_uma_vez_e_so_c_fica(tmp_path, monkeypatch):
    casa_c, _, gc = _criar_ifc_com_parede(tmp_path / "obra_c", "C.ifc")
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        with _responder_dialogo(DESCARTAR) as vistos:
            w.abrir_projeto_ui(str(casa_c))
            assert _aguardar(
                lambda: w.projeto is not None and str(w.projeto.caminho).endswith("C.ifc")
                and c.ab3d[-1].endswith("C.ifc"),
                timeout=10.0,
            ), "C nao ficou ligado"
        assert len(vistos) == 1, f"abrir C deve perguntar uma vez pelas alteracoes de A: {vistos}"
        assert "A.ifc" in vistos[0]["texto"], vistos[0]
        assert _aguardar(lambda: c.fechou_b.is_set() and _trava_esta_livre(c.pasta_b, c.casa_b), timeout=10.0)
        w.viewport_3d._caixas[gc] = CAIXA
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        _esperar_fechamento(w)
        assert str(w.projeto.caminho).endswith("C.ifc") and getattr(w, "_projeto_anterior", 0) is None
        assert _aguardar(c.fechou_a.is_set, timeout=5.0)
        assert _trava_esta_livre(c.pasta_a, c.casa_a), "trava de A presa depois de C fechar"
        assert _trava_esta_livre(c.pasta_b, c.casa_b), "trava de B presa depois de C fechar"
        assert _sha(c.casa_a.with_suffix(".obim")) == c.obim_a_antes, "Descartar gravou o .obim de A"


def test_08_close_event_durante_troca_sem_pergunta_e_tudo_livre(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        w.show()
        QApplication.processEvents()
        assert not _trava_esta_livre(c.pasta_a, c.casa_a), "trava de A deve seguir presa durante a troca"
        with _responder_dialogo(DESCARTAR) as vistos:
            w.close()
            _drenar(0.3)
        assert vistos == [], f"fechar durante a troca nao pergunta de novo (Descartar ja respondido): {vistos}"
        assert not w.isVisible()
        assert multiprocessing.active_children() == []
        assert c.fechou_a.is_set() and c.fechou_b.is_set()
        assert _trava_esta_livre(c.pasta_a, c.casa_a) and _trava_esta_livre(c.pasta_b, c.casa_b)
        assert _sha(c.casa_a.with_suffix(".obim")) == c.obim_a_antes, "Descartar gravou o .obim de A ao fechar"


def test_08b_excecao_ao_iniciar_visibilidade_de_b_volta_a(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        armado = [True]
        orig = w.controle_visibilidade.definir_modelo

        def _falha(*args, **kwargs):
            if armado[0]:
                armado[0] = False
                raise RuntimeError("falha forcada na visibilidade de B")
            return orig(*args, **kwargs)

        monkeypatch.setattr(w.controle_visibilidade, "definir_modelo", _falha)
        w.last_error = None
        w.viewport_3d._caixas[c.gb] = CAIXA
        w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None))
        assert _aguardar(lambda: not armado[0] and w.projeto is c.pr_a and bool(w.last_error), timeout=10.0), (
            f"excecao na visibilidade de B nao voltou para A: {getattr(w.projeto, 'caminho', None)}"
        )
        assert not _trava_esta_livre(c.pasta_a, c.casa_a)
        _voltou_a(c)


def test_08c_salvar_desligado_ate_redesenhar_a_e_salva_camera_de_a(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch) as c:
        w = c.w
        w.show()
        QApplication.processEvents()
        obim_a = c.casa_a.with_suffix(".obim")
        _cancelar(c)
        assert w.projeto is c.pr_a
        w.barra_estado._relogio.elapsed = lambda: 12000
        w.barra_estado._reavaliar_modo()
        QApplication.processEvents()
        assert w.barra_estado._progresso_box.isVisible(), "recarga de A sem barra"
        assert not w.barra_estado._btn_cancelar.isVisible(), "recarga de A nao pode ser cancelavel"
        assert not w.action_save.isEnabled(), "Salvar ligado com A ainda redesenhando"
        w.action_save.trigger()
        _drenar(0.2)
        assert _sha(obim_a) == c.obim_a_antes, "Ctrl+S gravou durante a recarga de A"
        _concluir_recarga_a(c)
        with _responder_dialogo(DESCARTAR) as vistos:
            assert w.salvar_projeto() is True
        assert vistos == []
        cam = obim_zip.ler(obim_a).lateral.obter("camera", "atual")
        assert cam is not None and _cam_igual(ep.restaurar_camera(cam), c.cam_a), f"camera salva nao e a de A: {cam}"


def test_09_a_somente_leitura_volta_somente_leitura_sem_autosave(tmp_path, monkeypatch):
    with _cenario(tmp_path, monkeypatch, somente_leitura=True) as c:
        w = c.w
        assert c.pr_a.somente_leitura is True
        _cancelar(c)
        assert w.projeto is c.pr_a
        _concluir_recarga_a(c)
        assert w.projeto is c.pr_a and w.projeto.somente_leitura is True
        assert "somente leitura" in w.windowTitle()
        assert _cam_igual(w.viewport_3d.estado_camera(), c.cam_a)
        _drenar(0.2)
        assert c.pr_a.autosave is None or not _autosave_rodando(c.pr_a), "autosave ligado em somente leitura"
        assert _aguardar(lambda: _trava_esta_livre(c.pasta_b, c.casa_b), timeout=10.0)


def test_10_descartar_e_cancelar_alteracoes_de_a_voltam(tmp_path, monkeypatch):
    # P1 do PO: Descartar seguido de Cancelar devolve as alteracoes nao salvas de A (nada foi gravado).
    with _cenario(tmp_path, monkeypatch) as c:
        _cancelar(c)
        _voltou_a(c)
        assert "NaoSalvaA" in [p.nome for p in c.w.painel_modelo.sessao_pastas.pastas()]
        assert c.pr_a.autosave.modificado is True and c.w.windowTitle().startswith("*")
        assert _sha(c.casa_a.with_suffix(".obim")) == c.obim_a_antes
