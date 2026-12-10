# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a-iso: isolamento total na troca de projeto A -> B.

Regra: ao trocar A -> B, o 3D de B so comeca depois que B e aceito (thread terminou e
dialogos respondidos). Ate la A fica intacto na tela e em disco; em Esc ou erro nada muda
em A. Depois de aceito, nada de A vaza para B.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest

from openbim_app import autosave as A
from openbim_app.camera_3d import EstadoCamera
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga, montar_lote
from test_f1_s08_c5_oraculo_a import _acao_por_texto
from test_f1_s08_c6a2_oraculo_a import _aguardar, _criar_ifc_com_parede, _janela_isolada, _responder_dialogo
from test_f1_s08_c6a3_oraculo import _criar_sessao_caida
from test_f1_s08_c6a_fix_oraculo import _abrir_projeto_pronto
_CAM_A = EstadoCamera(alvo=(99.0, 88.0, 77.0), distancia=55.0, azimute=123.0, elevacao=44.0, fov=45.0)


def _par_obras(tmp_path: Path):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")
    return casa_a, guid_a, casa_b, guid_b


def _instalar_adaptador_limpando(w, monkeypatch) -> threading.Event:
    sinal = threading.Event()
    monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda _cam: (w.viewport_3d.limpar(), sinal.set()))
    return sinal


def _preparar_a_com_estado_na_tela(w, guid_a: str) -> dict:
    w.painel_modelo.sessao_pastas.criar("PastaA")
    w.viewport_3d.ligar_corte("caixa")
    _acao_por_texto(w.controle_visibilidade.menu([guid_a]), "Ocultar elemento").trigger()
    w.viewport_3d.definir_selecao((guid_a,))
    w.viewport_3d.aplicar_camera(_CAM_A)
    w.projeto.autosave.gravar_normal_somente_obim()
    w._atualizar_titulo()
    return {
        "pr_a": w.projeto, "lat_a": w.projeto.lateral.canonico(),
        "seq_a": w.projeto.diario.ultimo_seq, "corte_a": w.viewport_3d.estado_corte_completo(),
    }


def _conferir_a_preservado_e_funcional(w, casa_a: Path, guid_a: str, snap: dict, nova_pasta: str) -> None:
    pr_a = snap["pr_a"]
    assert w.projeto is pr_a and Path(w.projeto.caminho).resolve() == casa_a.resolve()
    assert pr_a.lateral.canonico() == snap["lat_a"] and pr_a.diario.ultimo_seq == snap["seq_a"]
    assert casa_a.name in w.windowTitle()
    assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaA"]
    assert w.viewport_3d.estado_corte_completo() == snap["corte_a"]
    assert w.controle_visibilidade.vis is not None and guid_a in w.controle_visibilidade.vis.ocultos()
    assert guid_a in w.viewport_3d._guids_ocultos and w.viewport_3d.guids_selecionados() == (guid_a,)
    cam = w.viewport_3d.estado_camera()
    assert cam.alvo == pytest.approx(_CAM_A.alvo, abs=1e-4) and cam.distancia == pytest.approx(_CAM_A.distancia, abs=1e-4)
    assert cam.azimute == pytest.approx(_CAM_A.azimute, abs=1e-4) and cam.elevacao == pytest.approx(_CAM_A.elevacao, abs=1e-4)
    w.painel_modelo.sessao_pastas.criar(nova_pasta)
    assert nova_pasta in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
    assert pr_a.diario.ultimo_seq > snap["seq_a"]
    menu_a = w.controle_visibilidade.menu([guid_a])
    assert menu_a.actions()
    _acao_por_texto(menu_a, "Mostrar elemento").trigger()
    assert guid_a not in w.controle_visibilidade.vis.ocultos()


def test_iso_troca_cancelada_esc_na_recuperacao_preserva_a_inteiro(tmp_path, monkeypatch):
    casa_a, guid_a, casa_b, _ = _par_obras(tmp_path)
    _criar_sessao_caida(casa_b, tmp_path / "rec", "PastaRecB")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        snap = _preparar_a_com_estado_na_tela(w, guid_a)
        vp_b = _instalar_adaptador_limpando(w, monkeypatch)
        with _responder_dialogo(lambda _b, _btns: "ESC") as vistos:
            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(lambda: len(vistos) >= 1 and w._abertura_em_curso is None, timeout=10.0)
        assert not vp_b.is_set(), "3D de B nao pode iniciar em troca cancelada"
        _conferir_a_preservado_e_funcional(w, casa_a, guid_a, snap, "DepoisEscA")


def test_iso_troca_com_erro_em_b_preserva_a_inteiro(tmp_path, monkeypatch):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b = tmp_path / "obra_b" / "B_quebrado.ifc"
    casa_b.parent.mkdir(parents=True, exist_ok=True)
    casa_b.write_text("NAO E UM IFC VALIDO\n", encoding="utf-8")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        snap = _preparar_a_com_estado_na_tela(w, guid_a)
        vp_b = _instalar_adaptador_limpando(w, monkeypatch)
        w.last_error = None
        w.abrir_projeto_ui(str(casa_b))
        assert _aguardar(lambda: bool(w.last_error) and w._abertura_em_curso is None, timeout=10.0)
        assert not vp_b.is_set(), "3D de B nao pode iniciar em troca com erro"
        _conferir_a_preservado_e_funcional(w, casa_a, guid_a, snap, "DepoisErroA")
