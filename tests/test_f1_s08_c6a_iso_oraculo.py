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
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar, _botao_contendo, _criar_ifc_com_parede, _janela_isolada, _patch_abrir_projeto, _responder_dialogo,
)
from test_f1_s08_c6a3_oraculo import _criar_sessao_caida
from test_f1_s08_c6a_fix_oraculo import _abrir_projeto_pronto, _concluir_carga_3d, _mutar_paineis_e_conferir_a_intacto

_CORTE_NEUTRO = {"versao": 1, "ativo": False, "modo": "caixa", "caixa": None, "plano": None}
_CAM_A = EstadoCamera(alvo=(99.0, 88.0, 77.0), distancia=55.0, azimute=123.0, elevacao=44.0, fov=45.0)
_POS = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float64)
_NOR = np.array([[0.0, 0.0, 1.0]] * 3, dtype=np.float32)
_COR = np.array([[200, 200, 200, 255]] * 3, dtype=np.uint8)
_IDX = np.array([0, 1, 2], dtype=np.uint32)


def _par_obras(tmp_path: Path):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")
    return casa_a, guid_a, casa_b, guid_b


def _instalar_adaptador_limpando(w, monkeypatch) -> threading.Event:
    sinal = threading.Event()
    monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda _cam: (w.viewport_3d.limpar(), sinal.set()))
    return sinal


def _instalar_adaptador_lotes(w, mapa_guids: dict[Path, str], monkeypatch) -> list[str]:
    cena: list[str] = []

    def fake_abrir(cam, **_opcoes):
        w.viewport_3d.limpar()
        cena.clear()
        guid = mapa_guids.get(Path(cam).resolve())
        if guid is not None:
            w.viewport_3d.adicionar_lote(montar_lote(0, [(1, guid, _POS, _NOR, _COR, _IDX)], np.zeros(3), 1, 1))
            cena.append(guid)
            w.viewport_3d.enquadrar()
        w.viewport_3d._adaptador.terminou.emit(ResumoCarga(estado="concluido", erro=None))

    monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", fake_abrir)
    return cena


def _trocar_para_b(w, casa_b: Path, guid_b: str, monkeypatch, *, enquadrar: bool = False, ao_meio=None) -> None:
    b_entrou, liberar_b, real_abrir = threading.Event(), threading.Event(), A.abrir_projeto

    def fake_abrir(ifc_caminho, *args, **kwargs):
        if Path(ifc_caminho).resolve() == casa_b.resolve():
            b_entrou.set()
            liberar_b.wait(timeout=10.0)
        return real_abrir(ifc_caminho, *args, **kwargs)

    vp_b = _instalar_adaptador_limpando(w, monkeypatch)
    _patch_abrir_projeto(monkeypatch, fake_abrir)
    try:
        w.abrir_projeto_ui(str(casa_b))
        assert _aguardar(b_entrou.is_set, timeout=10.0)
        assert not vp_b.is_set(), "3D de B nao pode comecar antes de B ser aceito"
        if ao_meio is not None:
            ao_meio()
            assert not vp_b.is_set(), "3D de B iniciou durante a thread de B"
        liberar_b.set()
        assert _aguardar(lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == casa_b.resolve() and vp_b.is_set(), timeout=10.0)
        if enquadrar:
            w.viewport_3d._caixas[guid_b] = ([0.0, 0.0, 0.0], [2.0, 2.0, 2.0])
            w.viewport_3d.enquadrar()
        _concluir_carga_3d(w, guid_b)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
    finally:
        liberar_b.set()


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


def test_iso_corte_a_ativo_para_b_sem_corte(tmp_path, monkeypatch):
    # N1: A com corte ativo -> B sem corte: corte de B neutro e corte/atual None, inclusive apos 1o ajuste.
    casa_a, guid_a, casa_b, guid_b = _par_obras(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.viewport_3d.ligar_corte("caixa")
        assert w.viewport_3d.estado_corte_completo()["ativo"] is True
        w.projeto.autosave.gravar_normal_somente_obim()
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch)
        assert w.viewport_3d.estado_corte_completo() == _CORTE_NEUTRO, "corte de A vazou para o 3D de B"
        assert w.projeto.lateral.obter("corte", "atual") is None, "corte/atual de B deveria ser None"
        w.viewport_3d.desligar_corte()
        w.painel_modelo.sessao_pastas.criar("PrimeiroAjusteB")
        assert w.viewport_3d.estado_corte_completo() == _CORTE_NEUTRO
        assert w.projeto.lateral.obter("corte", "atual") is None
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


def test_iso_visibilidade_e_isolamento(tmp_path, monkeypatch):
    casa_a, guid_a, casa_b, guid_b = _par_obras(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        _acao_por_texto(w.controle_visibilidade.menu([guid_a]), "Isolar elemento").trigger()
        _acao_por_texto(w.controle_visibilidade.menu([guid_a]), "Ocultar elemento").trigger()
        assert w.controle_visibilidade.vis._isolados is not None and guid_a in w.controle_visibilidade.vis.ocultos()
        w.projeto.autosave.gravar_normal_somente_obim()
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch)
        vis_b = w.controle_visibilidade.vis
        assert vis_b is not None and vis_b.ocultos() == frozenset() and vis_b._isolados is None
        assert not vis_b.alterada() and w.viewport_3d._guids_ocultos == ()
        assert w.projeto.lateral.ids("visibilidade") == []
        _acao_por_texto(w.controle_visibilidade.menu([guid_b]), "Ocultar elemento").trigger()
        assert guid_b in vis_b.ocultos()
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


def test_iso_camera(tmp_path, monkeypatch):
    casa_a, guid_a, casa_b, guid_b = _par_obras(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.viewport_3d.aplicar_camera(_CAM_A)
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch, enquadrar=True)
        cam_b = w.viewport_3d.estado_camera()
        assert w.projeto.lateral.obter("camera", "atual") is None
        assert not (cam_b.azimute == pytest.approx(_CAM_A.azimute, abs=1e-4) and cam_b.elevacao == pytest.approx(_CAM_A.elevacao, abs=1e-4)), f"orientacao de camera de A vazou para B: {cam_b}"
        assert cam_b.alvo != pytest.approx(_CAM_A.alvo, abs=1e-4)
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


def test_iso_selecao(tmp_path, monkeypatch):
    casa_a, guid_a, casa_b, guid_b = _par_obras(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.viewport_3d.definir_selecao((guid_a,))
        assert w.viewport_3d.guids_selecionados() == (guid_a,) and w.painel_modelo._guids_selecionados == (guid_a,)
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch)
        assert w.viewport_3d.guids_selecionados() == () and w.painel_modelo._guids_selecionados == ()
        w.viewport_3d.definir_selecao((guid_b,))
        assert w.viewport_3d.guids_selecionados() == (guid_b,)
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


def test_iso_pastas_e_ctrl_z(tmp_path, monkeypatch):
    casa_a, guid_a, casa_b, guid_b = _par_obras(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.painel_modelo.sessao_pastas.criar("PastaA")
        w.projeto.autosave.gravar_normal_somente_obim()
        assert w.painel_modelo.sessao_pastas.pode_desfazer is True
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch, ao_meio=lambda: _mutar_paineis_e_conferir_a_intacto(w, pr_a, lat_a, seq_a, guid_b))
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == []
        assert w.painel_modelo.sessao_pastas.pode_desfazer is False
        w._atualizar_menu_editar()  # mesmo que abrir o menu Editar: habilita a acao conforme o historico
        w.action_desfazer.trigger()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == []
        w.painel_modelo.sessao_pastas.criar("PastaB")
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaB"]
        w._atualizar_menu_editar()  # mesmo que abrir o menu Editar: habilita a acao conforme o historico
        w.action_desfazer.trigger()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == []
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


def test_iso_titulo_e_asterisco(tmp_path, monkeypatch):
    casa_a, guid_a, casa_b, guid_b = _par_obras(tmp_path)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.painel_modelo.sessao_pastas.criar("SujoA")
        assert _aguardar(lambda: "*" in w.windowTitle() and "A.ifc" in w.windowTitle(), timeout=5.0)
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "descartar", "discard")) as vistos:
            _trocar_para_b(w, casa_b, guid_b, monkeypatch)
        assert len(vistos) >= 1
        w._atualizar_fps()
        titulo_b = w.windowTitle()
        assert "B.ifc" in titulo_b and "A.ifc" not in titulo_b and "*" not in titulo_b
        w.painel_modelo.sessao_pastas.criar("SujoB")
        assert _aguardar(lambda: "*" in w.windowTitle() and "B.ifc" in w.windowTitle(), timeout=5.0)
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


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


def test_iso_cena_3d_lotes_so_trocam_apos_b_aceito(tmp_path, monkeypatch):
    # Adaptador falso carrega lotes reais: cena so tem A durante thread/dialogo/Esc/erro e so tem B apos aceite.
    casa_a, guid_a, casa_b, guid_b = _par_obras(tmp_path)
    _criar_sessao_caida(casa_b, tmp_path / "rec", "PastaRecB")
    casa_err = tmp_path / "obra_err" / "B_quebrado.ifc"
    casa_err.parent.mkdir(parents=True, exist_ok=True)
    casa_err.write_text("NAO E UM IFC VALIDO\n", encoding="utf-8")
    b_entrou, liberar_b, real_abrir = threading.Event(), threading.Event(), A.abrir_projeto

    def fake_abrir(ifc_caminho, *args, **kwargs):
        if Path(ifc_caminho).resolve() == casa_b.resolve():
            b_entrou.set()
            liberar_b.wait(timeout=10.0)
        return real_abrir(ifc_caminho, *args, **kwargs)

    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            w.show_error_dialogs = False
            cena = _instalar_adaptador_lotes(w, {casa_a.resolve(): guid_a, casa_b.resolve(): guid_b}, monkeypatch)

            def _conferir_cena(esperado: str) -> None:
                assert cena == [esperado] and set(w.viewport_3d._caixas) == {esperado}
                if w.viewport_3d._cubo is not None:
                    lotes = w.viewport_3d._cubo._lotes
                    assert {bytes(o["guid"]).rstrip(b"\0").decode("ascii") for e in lotes for o in e["lote"].objetos} == {esperado}

            w.abrir_projeto_ui(str(casa_a))
            assert _aguardar(lambda: w.projeto is not None and w._vp_pronto and cena == [guid_a], timeout=10.0)
            _conferir_cena(guid_a)
            w.last_error = None
            w.abrir_projeto_ui(str(casa_err))
            assert _aguardar(lambda: bool(w.last_error) and w._abertura_em_curso is None, timeout=10.0)
            _conferir_cena(guid_a)

            _patch_abrir_projeto(monkeypatch, fake_abrir)
            for acao in ("ESC", "SIM"):
                b_entrou.clear(), liberar_b.clear()
                dlg_aberto, resp = threading.Event(), [None]

                def _resp(_b, btns, _ev=dlg_aberto, _r=resp):
                    _ev.set()
                    return "ESC" if _r[0] == "ESC" else (_botao_contendo(btns, "sim", "yes") if _r[0] == "SIM" else None)

                with _responder_dialogo(_resp):
                    w.abrir_projeto_ui(str(casa_b))
                    assert _aguardar(b_entrou.is_set, timeout=10.0)
                    _conferir_cena(guid_a)
                    liberar_b.set()
                    assert _aguardar(dlg_aberto.is_set, timeout=10.0)
                    _conferir_cena(guid_a)
                    resp[0] = acao
                    fim = (lambda: w._abertura_em_curso is None) if acao == "ESC" else (lambda: Path(w.projeto.caminho).resolve() == casa_b.resolve() and cena == [guid_b])
                    assert _aguardar(fim, timeout=10.0)
                _conferir_cena(guid_a if acao == "ESC" else guid_b)
                assert Path(w.projeto.caminho).resolve() == (casa_a if acao == "ESC" else casa_b).resolve()
    finally:
        liberar_b.set()
