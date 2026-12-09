# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a-iso: isolamento total na troca de projeto A -> B.

Regra: ao trocar do projeto A para o B, NADA de A chega a B nem a tela de B,
e nada de B ou da tela e gravado em A depois que a troca comeca.
Em troca cancelada (Esc na recuperacao) ou com erro, A continua inteiro,
funcionando e com o mesmo estado na tela.
"""
from __future__ import annotations

import threading
from pathlib import Path

import pytest

from openbim_app import autosave as A
from openbim_app.camera_3d import EstadoCamera
from test_f1_s08_c5_oraculo_a import _acao_por_texto
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _janela_isolada,
    _patch_abrir_projeto,
    _responder_dialogo,
)
from test_f1_s08_c6a3_oraculo import _criar_sessao_caida
from test_f1_s08_c6a_fix_oraculo import (
    _abrir_projeto_pronto,
    _concluir_carga_3d,
    _mutar_paineis_e_conferir_a_intacto,
)

_CORTE_NEUTRO = {"versao": 1, "ativo": False, "modo": "caixa", "caixa": None, "plano": None}
_CAM_A = EstadoCamera(alvo=(99.0, 88.0, 77.0), distancia=55.0, azimute=123.0, elevacao=44.0, fov=45.0)


def _instalar_adaptador_limpando(w, monkeypatch) -> threading.Event:
    """Espiao do adaptador 3D que chama viewport.limpar() como o AdaptadorCarga real."""
    sinal = threading.Event()

    def fake_abrir(_cam):
        w.viewport_3d.limpar()
        sinal.set()

    monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", fake_abrir)
    return sinal


def _trocar_para_b(
    w, casa_b: Path, guid_b: str, monkeypatch, ordem: str,
    *, enquadrar: bool = False, ao_meio=None,
) -> None:
    b_entrou, liberar_b, real_abrir = threading.Event(), threading.Event(), A.abrir_projeto

    def fake_abrir(ifc_caminho, *args, **kwargs):
        if Path(ifc_caminho).resolve() == casa_b.resolve():
            b_entrou.set()
            liberar_b.wait(timeout=10.0)
        return real_abrir(ifc_caminho, *args, **kwargs)

    def _fechar_3d() -> None:
        if enquadrar:
            w.viewport_3d._caixas[guid_b] = ([0.0, 0.0, 0.0], [2.0, 2.0, 2.0])
            w.viewport_3d.enquadrar()
        _concluir_carga_3d(w, guid_b)

    vp_b = _instalar_adaptador_limpando(w, monkeypatch)
    _patch_abrir_projeto(monkeypatch, fake_abrir)
    try:
        w.abrir_projeto_ui(str(casa_b))
        assert _aguardar(lambda: b_entrou.is_set() and vp_b.is_set(), timeout=10.0)
        if ordem == "3d_antes":
            _fechar_3d()
        if ao_meio is not None:
            ao_meio()
        liberar_b.set()
        assert _aguardar(
            lambda: getattr(w, "projeto", None) is not None
            and Path(w.projeto.caminho).resolve() == casa_b.resolve(),
            timeout=10.0,
        )
        if ordem == "3d_depois":
            _fechar_3d()
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
    finally:
        liberar_b.set()


def _preparar_a_com_estado_na_tela(w, guid_a: str):
    w.painel_modelo.sessao_pastas.criar("PastaA")
    w.viewport_3d.ligar_corte("caixa")
    _acao_por_texto(w.controle_visibilidade.menu([guid_a]), "Ocultar elemento").trigger()
    w.viewport_3d.definir_selecao((guid_a,))
    w.viewport_3d.aplicar_camera(_CAM_A)
    w.projeto.autosave.gravar_normal_somente_obim()
    w._atualizar_titulo()
    return {
        "pr_a": w.projeto,
        "lat_a": w.projeto.lateral.canonico(),
        "seq_a": w.projeto.diario.ultimo_seq,
        "corte_a": w.viewport_3d.estado_corte_completo(),
    }


def _conferir_a_preservado_e_funcional(w, casa_a: Path, guid_a: str, snap: dict, nova_pasta: str) -> None:
    pr_a = snap["pr_a"]
    assert w.projeto is pr_a
    assert Path(w.projeto.caminho).resolve() == casa_a.resolve()
    assert pr_a.lateral.canonico() == snap["lat_a"]
    assert pr_a.diario.ultimo_seq == snap["seq_a"]
    assert casa_a.name in w.windowTitle()
    assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaA"]
    assert w.viewport_3d.estado_corte_completo() == snap["corte_a"]
    assert w.controle_visibilidade.vis is not None and guid_a in w.controle_visibilidade.vis.ocultos()
    assert guid_a in w.viewport_3d._guids_ocultos
    assert w.viewport_3d.guids_selecionados() == (guid_a,)
    cam = w.viewport_3d.estado_camera()
    assert cam.alvo == pytest.approx(_CAM_A.alvo, abs=1e-4)
    assert cam.distancia == pytest.approx(_CAM_A.distancia, abs=1e-4)
    assert cam.azimute == pytest.approx(_CAM_A.azimute, abs=1e-4)
    assert cam.elevacao == pytest.approx(_CAM_A.elevacao, abs=1e-4)

    w.painel_modelo.sessao_pastas.criar(nova_pasta)
    assert nova_pasta in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]
    assert pr_a.diario.ultimo_seq > snap["seq_a"]
    menu_a = w.controle_visibilidade.menu([guid_a])
    assert menu_a.actions()
    _acao_por_texto(menu_a, "Mostrar elemento").trigger()
    assert guid_a not in w.controle_visibilidade.vis.ocultos()


@pytest.mark.parametrize("ordem", ["3d_antes", "3d_depois"])
def test_iso_corte_a_ativo_para_b_sem_corte(tmp_path, monkeypatch, ordem):
    # N1: A com corte ativo -> B sem corte: corte de B neutro e corte/atual None, inclusive apos 1o ajuste.
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.viewport_3d.ligar_corte("caixa")
        assert w.viewport_3d.estado_corte_completo()["ativo"] is True
        w.projeto.autosave.gravar_normal_somente_obim()
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch, ordem)

        assert w.viewport_3d.estado_corte_completo() == _CORTE_NEUTRO, "corte de A vazou para o 3D de B"
        assert w.projeto.lateral.obter("corte", "atual") is None, "corte/atual de B deveria ser None"

        # Primeiro ajuste em B nao pode materializar corte vindo de A
        w.viewport_3d.desligar_corte()
        w.painel_modelo.sessao_pastas.criar("PrimeiroAjusteB")
        assert w.viewport_3d.estado_corte_completo() == _CORTE_NEUTRO
        assert w.projeto.lateral.obter("corte", "atual") is None
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


@pytest.mark.parametrize("ordem", ["3d_antes", "3d_depois"])
def test_iso_visibilidade_e_isolamento(tmp_path, monkeypatch, ordem):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        _acao_por_texto(w.controle_visibilidade.menu([guid_a]), "Isolar elemento").trigger()
        _acao_por_texto(w.controle_visibilidade.menu([guid_a]), "Ocultar elemento").trigger()
        assert w.controle_visibilidade.vis._isolados is not None
        assert guid_a in w.controle_visibilidade.vis.ocultos()
        w.projeto.autosave.gravar_normal_somente_obim()
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch, ordem)

        vis_b = w.controle_visibilidade.vis
        assert vis_b is not None
        assert vis_b.ocultos() == frozenset()
        assert vis_b._isolados is None
        assert not vis_b.alterada()
        assert w.viewport_3d._guids_ocultos == ()
        assert w.projeto.lateral.ids("visibilidade") == []

        _acao_por_texto(w.controle_visibilidade.menu([guid_b]), "Ocultar elemento").trigger()
        assert guid_b in vis_b.ocultos()
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


@pytest.mark.parametrize("ordem", ["3d_antes", "3d_depois"])
def test_iso_camera(tmp_path, monkeypatch, ordem):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.viewport_3d.aplicar_camera(_CAM_A)
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch, ordem, enquadrar=True)

        cam_b = w.viewport_3d.estado_camera()
        assert w.projeto.lateral.obter("camera", "atual") is None
        assert not (
            cam_b.azimute == pytest.approx(_CAM_A.azimute, abs=1e-4)
            and cam_b.elevacao == pytest.approx(_CAM_A.elevacao, abs=1e-4)
        ), f"orientacao de camera de A vazou para B: {cam_b}"
        assert cam_b.alvo != pytest.approx(_CAM_A.alvo, abs=1e-4)
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


@pytest.mark.parametrize("ordem", ["3d_antes", "3d_depois"])
def test_iso_selecao(tmp_path, monkeypatch, ordem):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.viewport_3d.definir_selecao((guid_a,))
        assert w.viewport_3d.guids_selecionados() == (guid_a,)
        assert w.painel_modelo._guids_selecionados == (guid_a,)
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(w, casa_b, guid_b, monkeypatch, ordem)

        assert w.viewport_3d.guids_selecionados() == ()
        assert w.painel_modelo._guids_selecionados == ()
        w.viewport_3d.definir_selecao((guid_b,))
        assert w.viewport_3d.guids_selecionados() == (guid_b,)
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


@pytest.mark.parametrize("ordem", ["3d_antes", "3d_depois"])
def test_iso_pastas_e_ctrl_z(tmp_path, monkeypatch, ordem):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.painel_modelo.sessao_pastas.criar("PastaA")
        w.projeto.autosave.gravar_normal_somente_obim()
        assert w.painel_modelo.sessao_pastas.pode_desfazer is True
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        _trocar_para_b(
            w, casa_b, guid_b, monkeypatch, ordem,
            ao_meio=lambda: _mutar_paineis_e_conferir_a_intacto(w, pr_a, lat_a, seq_a, guid_b),
        )

        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == []
        assert w.painel_modelo.sessao_pastas.pode_desfazer is False
        w.painel_modelo.painel_pastas._atalho_desfazer.activated.emit()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == []

        w.painel_modelo.sessao_pastas.criar("PastaB")
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaB"]
        w.painel_modelo.painel_pastas._atalho_desfazer.activated.emit()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == []
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


@pytest.mark.parametrize("ordem", ["3d_antes", "3d_depois"])
def test_iso_titulo_e_asterisco(tmp_path, monkeypatch, ordem):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, guid_b = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        w.painel_modelo.sessao_pastas.criar("SujoA")
        assert _aguardar(lambda: "*" in w.windowTitle() and "A.ifc" in w.windowTitle(), timeout=5.0)
        pr_a, lat_a, seq_a = w.projeto, w.projeto.lateral.canonico(), w.projeto.diario.ultimo_seq

        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "descartar", "discard")) as vistos:
            _trocar_para_b(w, casa_b, guid_b, monkeypatch, ordem)

        assert len(vistos) >= 1
        w._atualizar_fps()
        titulo_b = w.windowTitle()
        assert "B.ifc" in titulo_b and "A.ifc" not in titulo_b
        assert "*" not in titulo_b, f"asterisco de A vazou para B: {titulo_b!r}"
        w.painel_modelo.sessao_pastas.criar("SujoB")
        assert _aguardar(lambda: "*" in w.windowTitle() and "B.ifc" in w.windowTitle(), timeout=5.0)
        assert pr_a.lateral.canonico() == lat_a and pr_a.diario.ultimo_seq == seq_a


def test_iso_troca_cancelada_esc_na_recuperacao_preserva_a_inteiro(tmp_path, monkeypatch):
    base = tmp_path / "rec"
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    casa_b, _, _ = _criar_ifc_com_parede(tmp_path / "obra_b", "B.ifc")
    _criar_sessao_caida(casa_b, base, "PastaRecB")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        snap = _preparar_a_com_estado_na_tela(w, guid_a)
        _instalar_adaptador_limpando(w, monkeypatch)

        with _responder_dialogo(lambda _b, _btns: "ESC") as vistos:
            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(lambda: len(vistos) >= 1 and w._abertura_em_curso is None, timeout=10.0)

        _conferir_a_preservado_e_funcional(w, casa_a, guid_a, snap, "DepoisEscA")


def test_iso_troca_com_erro_em_b_preserva_a_inteiro(tmp_path, monkeypatch):
    casa_a, _, guid_a = _criar_ifc_com_parede(tmp_path / "obra_a", "A.ifc")
    pasta_b = tmp_path / "obra_b"
    pasta_b.mkdir(parents=True, exist_ok=True)
    casa_b = pasta_b / "B_quebrado.ifc"
    casa_b.write_text("NAO E UM IFC VALIDO\n", encoding="utf-8")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_projeto_pronto(w, casa_a, guid_a, monkeypatch)
        snap = _preparar_a_com_estado_na_tela(w, guid_a)
        _instalar_adaptador_limpando(w, monkeypatch)

        w.last_error = None
        w.abrir_projeto_ui(str(casa_b))
        assert _aguardar(lambda: bool(w.last_error) and w._abertura_em_curso is None, timeout=10.0)

        _conferir_a_preservado_e_funcional(w, casa_a, guid_a, snap, "DepoisErroA")
