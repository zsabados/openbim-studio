# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b parte B: Salvar como, '*' no titulo, apos_gravacao_normal (Opus 109) e closeEvent.

Nota sobre C6a2: o `test_15b` em `test_f1_s08_c6a2_oraculo_b.py` chama `w.close()` com `*` ativo;
a guarda de `closeEvent` com `*` (dialogo Salvar/Descartar/Cancelar) entra no C6b.
Nao editamos C6a2 neste cartao.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.camera_3d import EstadoCamera
from openbim_app.trava import ProjetoJaAberto, TravaProjeto
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c5_oraculo_a import _acao_por_texto, _app, _criar_ifc
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _botao_contendo,
    _criar_ifc_com_parede,
    _responder_dialogo,
)
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta, _trava_esta_livre
from test_f1_s08_c6b_oraculo_a import _abrir_e_esperar, _janela_c6b, _texto_barra


def test_07_salvar_como_copia_ifc_novo_sideid_troca_diario_trava_e_preserva_original(tmp_path, monkeypatch):
    # Spec §2.3: Salvar como copia IFC byte-a-byte, gera SideId novo, fecha diario/trava antigos, abre novos e preserva original.
    base = tmp_path / "rec"
    casa, obim_orig, meta = _preparar_par_com_pasta(tmp_path / "origem", base, "PastaOrigem")
    ifc_orig_bytes = casa.read_bytes()
    obim_orig_bytes = obim_orig.read_bytes()
    side_id_orig = obim_zip.ler(obim_orig).manifesto["SideId"]
    pasta_antiga = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)

    destino_ifc = tmp_path / "copia" / "NovaCasa.ifc"
    destino_ifc.parent.mkdir(parents=True, exist_ok=True)
    destino_obim = destino_ifc.with_suffix(".obim")
    pasta_nova = D.pasta_projeto(D.chave_local(destino_ifc, meta["ifc_project_globalid"]), pasta_base=base)

    diario_antigo_fechado = threading.Event()
    trava_antiga_solta = threading.Event()

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto_como"), "MainWindow deve expor salvar_projeto_como (spec §6)"
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaCopia")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        diario_antigo = w.projeto.diario
        orig_fechar = diario_antigo.fechar
        orig_soltar = w.projeto.trava.soltar
        diario_antigo.fechar = lambda: (diario_antigo_fechado.set(), orig_fechar())[1]
        w.projeto.trava.soltar = lambda: (trava_antiga_solta.set(), orig_soltar())[1]

        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(destino_ifc), "*.ifc"))
        avisos_bar.clear()

        w.salvar_projeto_como()
        assert _aguardar(
            lambda: Path(w.projeto.caminho).resolve() == destino_ifc.resolve() and "*" not in w.windowTitle(),
            timeout=10.0,
        )

        # Antes de liberar a tela: diario antigo fechado e trava antiga solta; nova trava adquirida e diario novo zerado
        assert diario_antigo_fechado.is_set(), "Salvar como deve fechar o diario da pasta antiga"
        assert trava_antiga_solta.is_set(), "Salvar como deve soltar a trava da pasta antiga"
        assert _trava_esta_livre(pasta_antiga, casa), "trava da pasta antiga deve estar livre"
        with pytest.raises(ProjetoJaAberto):
            TravaProjeto.adquirir(pasta_nova, ifc_caminho=destino_ifc)
        assert w.projeto.diario is not None and w.projeto.diario is not diario_antigo
        assert w.projeto.diario.ultimo_seq == 0 or not w.projeto.autosave.modificado

        # Copia byte-a-byte, SideId novo, pastas gravadas, original intocado
        assert destino_ifc.exists() and destino_ifc.read_bytes() == ifc_orig_bytes
        assert destino_obim.exists()
        lido_novo = obim_zip.ler(destino_obim)
        assert lido_novo.manifesto["SideId"] != side_id_orig, "Salvar como deve gerar SideId novo"
        assert [p.nome for p in pastas_projeto.carregar_pastas(lido_novo.lateral)] == ["PastaOrigem", "PastaCopia"]
        assert casa.read_bytes() == ifc_orig_bytes and obim_orig.read_bytes() == obim_orig_bytes
        assert _texto_barra(w, avisos_bar).strip() != ""


def test_08_asterisco_titulo_pastas_visibilidade_corte_e_camera_nao_marca(tmp_path, monkeypatch):
    # Spec §2, §3: '*' liga em pastas, visibilidade e corte, limpa ao salvar, e NAO liga por movimento de camera.
    casa, _, guid_wall = _criar_ifc_com_parede(tmp_path / "obra")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "salvar_projeto")
        vp_chamado = threading.Event()
        orig_vp = w.viewport_3d.abrir_ifc
        monkeypatch.setattr(
            w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_chamado.set(), orig_vp(cam, resumo=resumo))
        )
        _abrir_e_esperar(w, casa)
        assert _aguardar(vp_chamado.is_set, timeout=10.0)
        w.viewport_3d._caixas[guid_wall] = (np.array([0.0, 0.0, 0.0]), np.array([4.0, 4.0, 4.0]))
        w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, timeout=10.0)
        assert "*" not in w.windowTitle()

        # Camera NAO marca *
        cam = w.viewport_3d.estado_camera()
        w.viewport_3d.aplicar_camera(
            EstadoCamera(
                alvo=cam.alvo,
                distancia=cam.distancia + 5.0,
                azimute=cam.azimute + 20.0,
                elevacao=cam.elevacao,
                fov=cam.fov,
                proporcao=cam.proporcao,
            )
        )
        _app().processEvents()
        assert "*" not in w.windowTitle(), "girar/mover camera nao pode marcar '*'"

        # 1) Pastas marca * e salvar limpa
        w.painel_modelo.sessao_pastas.criar("PastaAsterisco")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        w.salvar_projeto()
        assert _aguardar(lambda: "*" not in w.windowTitle(), timeout=10.0)

        # 2) Visibilidade marca * e salvar limpa
        _acao_por_texto(w.controle_visibilidade.menu([guid_wall]), "Ocultar elemento").trigger()
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        w.salvar_projeto()
        assert _aguardar(lambda: "*" not in w.windowTitle(), timeout=10.0)

        # 3) Corte marca * e salvar limpa
        w.viewport_3d.ligar_corte("caixa")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        w.salvar_projeto()
        assert _aguardar(lambda: "*" not in w.windowTitle(), timeout=10.0)


def test_09_apos_gravacao_normal_nao_zera_modificado_se_entrou_transacao_durante_ctrl_s(tmp_path, monkeypatch):
    # Pendencia Opus 109: apos_gravacao_normal(seq) nao pode zerar modificado nem '*' se entrou transacao nova durante Ctrl+S.
    base = tmp_path / "rec"
    casa_unit, _ = _criar_ifc(tmp_path / "unit", "Unit.ifc")
    pr = A.abrir_projeto(casa_unit, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "AntesDoSalvar")
        seq_1 = pr.diario.ultimo_seq
        assert pr.autosave.modificado is True

        # Simula transacao nova (seq_2 > seq_1) registrada antes de apos_gravacao_normal(seq_1)
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, "DuranteOSalvar")
        assert pr.diario.ultimo_seq > seq_1

        pr.autosave.apos_gravacao_normal(seq_1)
        assert pr.autosave.modificado is True, (
            "apos_gravacao_normal(seq_antigo) nao pode zerar modificado quando ha transacao mais nova"
        )
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()

    # Integrado na MainWindow: nova anotacao entra durante gravar_somente_obim -> '*' permanece no titulo
    casa_ui, _ = _criar_ifc(tmp_path / "ui", "Ui.ifc")
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa_ui)
        w.painel_modelo.sessao_pastas.criar("Edicao1")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        orig_gravar = GP.gravar_somente_obim
        injetou = [False]

        def gravar_com_edicao_concorrente(*args, **kwargs):
            res = orig_gravar(*args, **kwargs)
            if not injetou[0]:
                injetou[0] = True
                w.projeto.autosave.anotar("lado", None, {"edicao": "durante_ctrl_s"})
            return res

        monkeypatch.setattr(GP, "gravar_somente_obim", gravar_com_edicao_concorrente)
        w.salvar_projeto()
        _app().processEvents()

        assert injetou[0] is True
        assert w.projeto.autosave.modificado is True
        assert "*" in w.windowTitle(), "'*' deve permanecer se entrou transacao nova durante o Ctrl+S"


def test_10_close_event_sem_asterisco_fecha_direto_e_libera_autosave_diario_historico_trava(tmp_path, monkeypatch):
    # Spec §2.5, §5.4: closeEvent sem '*' fecha direto sem dialogo, chama autosave.parar(), diario.fechar(), historico.encerrar() e solta trava.
    base = tmp_path / "rec"
    casa, meta = _criar_ifc(tmp_path / "obra")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)

    parou_auto, fechou_diario, encerrou_hist = threading.Event(), threading.Event(), threading.Event()
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        assert "*" not in w.windowTitle()

        orig_parar = w.projeto.autosave.parar
        orig_fechar = w.projeto.diario.fechar
        orig_encerrar = w.projeto.historico.encerrar
        w.projeto.autosave.parar = lambda: (parou_auto.set(), orig_parar())[1]
        w.projeto.diario.fechar = lambda: (fechou_diario.set(), orig_fechar())[1]
        w.projeto.historico.encerrar = lambda: (encerrou_hist.set(), orig_encerrar())[1]

        with _responder_dialogo(lambda _b, btns: btns[0] if btns else None) as vistos:
            w.show()
            _app().processEvents()
            w.close()
            _app().processEvents()

        assert vistos == [], f"fechar sem '*' nao deve abrir dialogo: {vistos}"
        assert not w.isVisible()
        assert parou_auto.is_set(), "closeEvent deve chamar autosave.parar()"
        assert fechou_diario.is_set(), "closeEvent deve fechar o diario"
        assert encerrou_hist.is_set(), "closeEvent deve encerrar o Historico"
        assert _trava_esta_livre(pasta_proj, casa), "closeEvent deve soltar a trava"


def test_11_close_event_com_asterisco_cancelar_descartar_e_salvar(tmp_path, monkeypatch):
    # Spec §2.5, §5.4: closeEvent com '*' pergunta Salvar/Descartar/Cancelar; Cancelar mantem, Descartar fecha sem gravar, Salvar grava e fecha.
    base = tmp_path / "rec"
    casa1, meta1 = _criar_ifc(tmp_path / "obra1", "Casa1.ifc")
    pasta1 = D.pasta_projeto(D.chave_local(casa1, meta1["ifc_project_globalid"]), pasta_base=base)
    obim1 = casa1.with_suffix(".obim")

    parou_1, fechou_1, encerrou_1 = threading.Event(), threading.Event(), threading.Event()
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa1)
        w.show()
        _app().processEvents()
        w.painel_modelo.sessao_pastas.criar("NaoSalvaFechar")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        orig_parar = w.projeto.autosave.parar
        orig_fechar = w.projeto.diario.fechar
        orig_encerrar = w.projeto.historico.encerrar
        w.projeto.autosave.parar = lambda: (parou_1.set(), orig_parar())[1]
        w.projeto.diario.fechar = lambda: (fechou_1.set(), orig_fechar())[1]
        w.projeto.historico.encerrar = lambda: (encerrou_1.set(), orig_encerrar())[1]

        # 1) Cancelar mantem a janela aberta e a trava presa
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos_c:
            w.close()
            assert _aguardar(lambda: len(vistos_c) >= 1, timeout=10.0)
            _app().processEvents()
        botoes_txt = " ".join(vistos_c[0]["botoes"]).casefold()
        assert "salvar" in botoes_txt and "descartar" in botoes_txt and "cancelar" in botoes_txt
        assert w.isVisible() and w.projeto is not None and not obim1.exists()
        assert not _trava_esta_livre(pasta1, casa1)

        # 2) Descartar fecha sem gravar .obim e libera recursos
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "descartar", "discard")) as vistos_d:
            w.close()
            assert _aguardar(lambda: len(vistos_d) >= 1 and not w.isVisible(), timeout=10.0)
        assert not obim1.exists()
        assert parou_1.is_set() and fechou_1.is_set() and encerrou_1.is_set()
        assert _trava_esta_livre(pasta1, casa1)

    # 3) Salvar grava .obim, libera recursos e fecha
    casa2, meta2 = _criar_ifc(tmp_path / "obra2", "Casa2.ifc")
    pasta2 = D.pasta_projeto(D.chave_local(casa2, meta2["ifc_project_globalid"]), pasta_base=base)
    obim2 = casa2.with_suffix(".obim")
    parou_2, fechou_2, encerrou_2 = threading.Event(), threading.Event(), threading.Event()

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa2)
        w.show()
        _app().processEvents()
        w.painel_modelo.sessao_pastas.criar("SalvaAoFechar")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        orig_parar = w.projeto.autosave.parar
        orig_fechar = w.projeto.diario.fechar
        orig_encerrar = w.projeto.historico.encerrar
        w.projeto.autosave.parar = lambda: (parou_2.set(), orig_parar())[1]
        w.projeto.diario.fechar = lambda: (fechou_2.set(), orig_fechar())[1]
        w.projeto.historico.encerrar = lambda: (encerrou_2.set(), orig_encerrar())[1]

        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "salvar", "save")) as vistos_s:
            w.close()
            assert _aguardar(lambda: len(vistos_s) >= 1 and not w.isVisible(), timeout=10.0)

        assert obim2.exists()
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim2).lateral)] == ["SalvaAoFechar"]
        assert parou_2.is_set() and fechou_2.is_set() and encerrou_2.is_set()
        assert _trava_esta_livre(pasta2, casa2)
