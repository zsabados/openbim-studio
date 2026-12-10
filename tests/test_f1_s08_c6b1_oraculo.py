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
from test_f1_s08_c5_oraculo_a import _acao_por_texto, _app, _criar_ifc
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar, _botao_contendo, _criar_ifc_com_parede, _descartar_ao_fechar, _esperar_fechamento, _janela_isolada, _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta
from test_f1_s08_c6a3_oraculo import _texto_completo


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
    _esperar_fechamento(w)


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


def _botao_sem(botoes, evitar: str, *trechos: str):
    ev = evitar.casefold()
    for trecho in trechos:
        alvo = trecho.casefold()
        for b in botoes:
            txt = b.text().replace("&", "").casefold()
            if alvo in txt and ev not in txt:
                return b
    return None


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


def test_02d_regra_confere_olha_disco_atual_se_obim_apagado_ou_trocado(tmp_path, monkeypatch):
    # M6: regra 'confere' compara com o .obim atual no disco; se apagado ou trocado fora, Ctrl+S sem mexer regrava.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaDisco")
        with _sem_dialogo():
            w.salvar_projeto()
        lido_orig = obim_zip.ler(obim)

        # 1) .obim apagado no disco
        obim.unlink()
        with _sem_dialogo():
            w.salvar_projeto()
        assert obim.exists()
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim).lateral)] == ["PastaDisco"]

        # 2) .obim substituido no disco por outro valido com estado diferente
        lat_outro = Lateral({
            pastas_projeto.COLECAO: {
                "pasta_externa": {"nome": "PastaExterna", "ordem": 0, "ifc_guids": []},
            }
        })
        obim_zip.escrever(obim, lat_outro, lido_orig.manifesto)
        with _sem_dialogo():
            w.salvar_projeto()
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim).lateral)] == ["PastaDisco"]


def test_05_salvar_somente_leitura_nao_grava_e_avisa(tmp_path, monkeypatch):
    # Spec §2.2, §3 + M2: projeto somente leitura nao grava .obim e emite aviso novo de somente leitura.
    casa, meta = _criar_ifc(tmp_path / "obra")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=tmp_path / "rec")
    obim = casa.with_suffix(".obim")

    trava_externa = TravaProjeto.adquirir(pasta_proj, ifc_caminho=casa)
    try:
        with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
            assert hasattr(w, "salvar_projeto")
            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "somente leitura")):
                _abrir_e_esperar(w, casa)
            assert w.projeto.somente_leitura is True
            _limpar_barra(w, avisos_bar)

            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "ok", "fechar", "cancelar")) as vistos:
                w.salvar_projeto()
                _app().processEvents()

            assert not obim.exists(), "somente leitura nunca deve gravar Casa.obim"
            msg = (_texto_barra(w, avisos_bar) + " " + " ".join(_texto_completo(v) for v in vistos)).casefold()
            assert "leitura" in msg, f"esperado aviso novo de somente leitura, veio: {msg!r}"
    finally:
        trava_externa.soltar()


def test_08_asterisco_titulo_pastas_visibilidade_corte_e_camera_nao_marca(tmp_path, monkeypatch):
    # Spec §2, §3 + M3: '*' liga em pastas, visibilidade e corte, limpa ao salvar, e NAO liga por movimento de camera.
    casa, _, guid_wall = _criar_ifc_com_parede(tmp_path / "obra")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "salvar_projeto")
        vp_chamado = threading.Event()
        orig_vp = w.viewport_3d.abrir_ifc
        monkeypatch.setattr(w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_chamado.set(), orig_vp(cam, resumo=resumo)))
        _abrir_e_esperar(w, casa)
        assert _aguardar(vp_chamado.is_set, timeout=10.0)
        w.viewport_3d._caixas[guid_wall] = (np.array([0.0, 0.0, 0.0]), np.array([4.0, 4.0, 4.0]))
        w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
        assert "*" not in w.windowTitle()

        cam = w.viewport_3d.estado_camera()
        w.viewport_3d.aplicar_camera(EstadoCamera(cam.alvo, cam.distancia + 5.0, cam.azimute + 20.0, cam.elevacao, cam.fov, cam.proporcao))
        _app().processEvents()
        assert "*" not in w.windowTitle(), "girar/mover camera nao pode marcar '*'"

        for acao in (
            lambda: w.painel_modelo.sessao_pastas.criar("PastaAsterisco"),
            lambda: _acao_por_texto(w.controle_visibilidade.menu([guid_wall]), "Ocultar elemento").trigger(),
            lambda: w.viewport_3d.ligar_corte("caixa"),
        ):
            acao()
            assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
            with _sem_dialogo():
                w.salvar_projeto()
            assert "*" not in w.windowTitle()


def test_09_apos_gravacao_normal_nao_zera_modificado_se_entrou_transacao_durante_ctrl_s(tmp_path, monkeypatch):
    # Opus 109 + M3/M10: apos_gravacao_normal(seq) nao zera modificado nem '*' se entrou transacao nova durante Ctrl+S.
    base = tmp_path / "rec"
    casa_unit, _ = _criar_ifc(tmp_path / "unit", "Unit.ifc")
    pr = A.abrir_projeto(casa_unit, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "AntesDoSalvar")
        seq_1 = pr.diario.ultimo_seq
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "DuranteOSalvar")
        assert pr.diario.ultimo_seq > seq_1
        pr.autosave.apos_gravacao_normal(seq_1)
        assert pr.autosave.modificado is True, "apos_gravacao_normal(seq_antigo) nao pode zerar modificado"
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()

    casa_ui, _ = _criar_ifc(tmp_path / "ui", "Ui.ifc")
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa_ui)
        w.painel_modelo.sessao_pastas.criar("Edicao1")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        orig_gravar, injetou = GP.gravar_somente_obim, [False]

        def gravar_com_edicao(*args, **kwargs):
            res = orig_gravar(*args, **kwargs)
            if not injetou[0]:
                injetou[0] = True
                w.projeto.autosave.anotar("lado", None, {"edicao": "durante_ctrl_s"})
            return res

        monkeypatch.setattr(GP, "gravar_somente_obim", gravar_com_edicao)
        with _sem_dialogo():
            w.salvar_projeto()
        assert injetou[0] is True and w.projeto.autosave.modificado is True and "*" in w.windowTitle()
