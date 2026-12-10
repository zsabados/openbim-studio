# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b1: Salvar basico (action_save, regra 'confere', camera, D2 'Usar', disco atual, somente leitura, '*', apos_gravacao_normal).

Contrato sincrono (M1):
- `MainWindow.salvar_projeto()` e `MainWindow.salvar_projeto_como()` sao SINCRONOS:
  voltam somente depois de gravar, conferir ou desistir (dialogos usam `exec()`).

API esperada (spec §2, §3, §4, §6 e decisoes C6b):
- `MainWindow.action_save` (Ctrl+S), `MainWindow.salvar_projeto()`
- `MainWindow.abrir_projeto_ui(caminho)`, `MainWindow.projeto` (contrato C6a)
- `autosave.py` entra nos arquivos permitidos do C6b (M10: `apos_gravacao_normal` e `aceitar_ifc_atual`).
"""
from __future__ import annotations

import hashlib
import os
import threading
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import numpy as np
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.camera_3d import EstadoCamera
from openbim_app.lateral import Lateral
from openbim_app.trava import TravaProjeto
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar, _botao_contendo, _criar_ifc_com_parede, _descartar_ao_fechar, _janela_isolada, _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta


@contextmanager
def _janela_c6b(tmp_path: Path, monkeypatch):
    """MainWindow isolada com falso padrao de getSaveFileName (M3) e teardown com Descartar."""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
    with _janela_isolada(tmp_path, monkeypatch) as (w, _aberturas):
        avisos_bar: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos_bar.append(msg))
        try:
            yield w, avisos_bar
        finally:
            if w.isVisible() or getattr(w, "projeto", None) is not None:
                with _descartar_ao_fechar():
                    w.close()
                    _app().processEvents()


def _abrir_e_esperar(w, caminho: Path) -> None:
    assert hasattr(w, "abrir_projeto_ui"), "MainWindow deve expor abrir_projeto_ui (contrato C6a)"
    w.abrir_projeto_ui(str(caminho))
    assert _aguardar(
        lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == caminho.resolve(),
        timeout=10.0,
    ), f"projeto nao abriu: {caminho}"


def _limpar_barra(w, avisos_bar: list[str]) -> None:
    avisos_bar.clear()
    w.statusBar().clearMessage()
    if hasattr(w, "last_error"):
        w.last_error = None


def _texto_barra(w, avisos_bar: list[str]) -> str:
    atual = w.statusBar().currentMessage().strip()
    partes = list(avisos_bar) + ([atual] if atual and atual.casefold() != "pronto" else [])
    if getattr(w, "last_error", None):
        partes.append(str(w.last_error))
    return " ".join(partes)


@contextmanager
def _sem_dialogo():
    """Garante que nenhum QMessageBox abriu durante a operacao (M3)."""
    with _responder_dialogo(lambda _b, btns: btns[0] if btns else None) as vistos:
        yield vistos
    assert vistos == [], f"dialogo inesperado: {vistos}"


def _casas_decimais_ok(valor: float, maximo: int = 6) -> bool:
    return abs(valor - round(valor, maximo)) <= 1e-12


def test_02_salvar_regra_confere_nao_reescreve_disco_com_camera_6_casas_e_sem_proporcao(tmp_path, monkeypatch):
    # Spec §2.2 + M2/M3/M4: action_save.trigger() grava; ruido <1e-7 e proporcao nao regravam; sem dialogo; avisa na barra.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "action_save"), "MainWindow deve expor action_save"
        assert hasattr(w, "salvar_projeto"), "MainWindow deve expor salvar_projeto"
        assert w.action_save.shortcut() == QKeySequence(QKeySequence.StandardKey.Save)
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaEstavel")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        with _sem_dialogo():
            w.action_save.trigger()
        assert obim.exists() and "*" not in w.windowTitle()

        obim_bytes_antes = obim.read_bytes()
        obim_mtime_antes = os.stat(obim).st_mtime_ns
        cam = w.viewport_3d.estado_camera()
        w.viewport_3d.aplicar_camera(
            EstadoCamera(cam.alvo, cam.distancia + 1e-8, cam.azimute, cam.elevacao, cam.fov, cam.proporcao * 1.37)
        )

        gravacoes: list[Path] = []
        orig_gravar = GP.gravar_somente_obim
        monkeypatch.setattr(GP, "gravar_somente_obim", lambda *a, **kw: (gravacoes.append(Path(a[0])), orig_gravar(*a, **kw))[1])
        _limpar_barra(w, avisos_bar)
        with _sem_dialogo():
            w.salvar_projeto()

        assert gravacoes == [], "regra 'confere' nao deve chamar gravar_somente_obim"
        assert obim.read_bytes() == obim_bytes_antes and os.stat(obim).st_mtime_ns == obim_mtime_antes
        assert "*" not in w.windowTitle()
        assert _texto_barra(w, avisos_bar).strip() != ""


def test_02b_camera_sozinha_sem_asterisco_grava_no_ctrl_s_fora_do_historico(tmp_path, monkeypatch):
    # B2 (spec §3): girar a camera nao marca '*', mas Ctrl+S regrava .obim com camera nova (6 casas, sem proporcao) fora do Historico.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaCam")
        with _sem_dialogo():
            w.salvar_projeto()
        assert obim.exists() and "*" not in w.windowTitle()

        cam = w.viewport_3d.estado_camera()
        nova_dist = cam.distancia + 5.12345678
        novo_azim = cam.azimute + 20.98765432
        w.viewport_3d.aplicar_camera(EstadoCamera(cam.alvo, nova_dist, novo_azim, cam.elevacao, cam.fov, cam.proporcao))
        _app().processEvents()
        assert "*" not in w.windowTitle()
        pode_desfazer_antes = w.projeto.historico.pode_desfazer

        gravacoes: list[Path] = []
        orig_gravar = GP.gravar_somente_obim
        monkeypatch.setattr(GP, "gravar_somente_obim", lambda *a, **kw: (gravacoes.append(Path(a[0])), orig_gravar(*a, **kw))[1])
        _limpar_barra(w, avisos_bar)
        with _sem_dialogo():
            w.salvar_projeto()

        assert len(gravacoes) == 1, "camera alterada deve regravar .obim mesmo sem '*'"
        cam_json = obim_zip.ler(obim).lateral.obter("camera", "atual")
        assert cam_json is not None and "proporcao" not in cam_json
        assert abs(cam_json["distancia"] - round(nova_dist, 6)) < 1e-6
        assert abs(cam_json["azimute"] - round(novo_azim, 6)) < 1e-6
        assert _casas_decimais_ok(cam_json["distancia"]) and _casas_decimais_ok(cam_json["azimute"])
        assert w.projeto.historico.pode_desfazer == pode_desfazer_antes


def test_02c_d2_usar_obim_antigo_ctrl_s_sem_mexer_atualiza_manifesto(tmp_path, monkeypatch):
    # B3 (spec §2.2, §4.1): apos D2 'Usar .obim antigo', Ctrl+S sem mexer atualiza ifc_sha256/ifc_size e reabrir nao cai em D2.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", tmp_path / "rec", "PastaD2Usar")
    arq = ifcopenshell.open(str(casa))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Nova D2")
    arq.write(str(casa))
    sha_novo = hashlib.sha256(casa.read_bytes()).hexdigest()
    tam_novo = os.stat(casa).st_size

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "salvar_projeto")
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "usar", "antigo")) as vistos_d2:
            _abrir_e_esperar(w, casa)
        assert len(vistos_d2) >= 1
        with _sem_dialogo():
            w.salvar_projeto()
        lido = obim_zip.ler(obim)
        assert lido.manifesto["ifc_sha256"] == sha_novo and lido.manifesto["ifc_size"] == tam_novo
        assert [p.nome for p in pastas_projeto.carregar_pastas(lido.lateral)] == ["PastaD2Usar"]

    with _janela_c6b(tmp_path, monkeypatch) as (w2, _):
        with _sem_dialogo():
            _abrir_e_esperar(w2, casa)
