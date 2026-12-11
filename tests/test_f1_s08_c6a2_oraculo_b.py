# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a2 parte B: geracao, reabertura, erros, falha pos-thread, Ctrl+Z e closeEvent.

Contrato dos falsos (M11):
- Os testes que interceptam a abertura chamam `_patch_abrir_projeto`: a tela deve chamar
  `autosave.abrir_projeto` via atributo do modulo (`A.abrir_projeto`) ou pelo nome
  importado em `openbim_app.main_window`.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest

from openbim_app import autosave as A, diario as D, divergencia as DIV, estado_projeto as ep, pastas_projeto
from openbim_app.trava import ProjetoJaAberto, TravaProjeto
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c5_oraculo_a import _acao_por_texto, _criar_ifc
from test_f1_s08_c6a2_oraculo_a import (
    _aguardar,
    _criar_ifc_com_parede,
    _descartar_ao_fechar,
    _esperar_fechamento,
    _janela_isolada,
    _patch_abrir_projeto,
    _responder_dialogo,
)


def _preparar_par_com_pasta(pasta: Path, base: Path, nome_pasta: str, nome_ifc: str = "Casa.ifc") -> tuple[Path, Path, dict]:
    ifc, meta, _ = _criar_ifc_com_parede(pasta, nome_ifc)
    pr = A.abrir_projeto(ifc, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as t:
            pastas_projeto.criar_pasta(t.lado, nome_pasta)
        pr.autosave.gravar_normal_somente_obim()
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()
    return ifc, ifc.with_suffix(".obim"), meta


def _trava_esta_livre(pasta_proj: Path, ifc: Path) -> bool:
    try:
        t = TravaProjeto.adquirir(pasta_proj, ifc_caminho=ifc)
    except ProjetoJaAberto:
        return False
    t.soltar()
    return True


def test_05_troca_de_projeto_descarta_geracao_velha_e_solta_trava(tmp_path, monkeypatch):
    # Spec §4 + M2: resultado tardio de A e descartado, paineis ficam em B, e trava/diario/Historico de A fecham.
    base = tmp_path / "rec"
    casa_a, _, meta_a = _preparar_par_com_pasta(tmp_path / "obra_a", base, "PastaA", "A.ifc")
    casa_b, _, meta_b = _preparar_par_com_pasta(tmp_path / "obra_b", base, "PastaB", "B.ifc")
    pasta_a = D.pasta_projeto(D.chave_local(casa_a, meta_a["ifc_project_globalid"]), pasta_base=base)
    pasta_b = D.pasta_projeto(D.chave_local(casa_b, meta_b["ifc_project_globalid"]), pasta_base=base)

    a_iniciou, liberar_a, a_terminou = threading.Event(), threading.Event(), threading.Event()
    diario_a_fechado, hist_a_encerrado = threading.Event(), threading.Event()
    real_abrir = A.abrir_projeto

    def fake_abrir(ifc_caminho, *args, **kwargs):
        if Path(ifc_caminho).resolve() == casa_a.resolve():
            a_iniciou.set()
            liberar_a.wait(timeout=10.0)
            try:
                pr = real_abrir(ifc_caminho, *args, **kwargs)
                orig_fechar = pr.diario.fechar
                orig_encerrar = pr.historico.encerrar
                pr.diario.fechar = lambda: (diario_a_fechado.set(), orig_fechar())[1]
                pr.historico.encerrar = lambda: (hist_a_encerrado.set(), orig_encerrar())[1]
                return pr
            finally:
                a_terminou.set()
        return real_abrir(ifc_caminho, *args, **kwargs)

    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            assert hasattr(w, "abrir_projeto_ui")
            _patch_abrir_projeto(monkeypatch, fake_abrir)

            w.abrir_projeto_ui(str(casa_a))
            assert _aguardar(a_iniciou.is_set, timeout=10.0)

            w.abrir_projeto_ui(str(casa_b))
            assert _aguardar(
                lambda: getattr(w, "projeto", None) is not None
                and Path(w.projeto.caminho).resolve() == casa_b.resolve(),
                timeout=10.0,
            )

            liberar_a.set()
            assert _aguardar(
                lambda: a_terminou.is_set()
                and diario_a_fechado.is_set()
                and hist_a_encerrado.is_set()
                and _trava_esta_livre(pasta_a, casa_a),
                timeout=10.0,
            )
            assert Path(w.projeto.caminho).resolve() == casa_b.resolve()
            assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaB"]
            with pytest.raises(ProjetoJaAberto):
                TravaProjeto.adquirir(pasta_b, ifc_caminho=casa_b)
    finally:
        liberar_a.set()


def test_05b_reabrir_projeto_ja_aberto_e_dupla_abertura_sem_trava_presa(tmp_path, monkeypatch):
    # M4: reabrir A ja aberto (ou chamar abrir_projeto_ui(A) duas vezes durante carga) nao dispara "ja aberto".
    casa_a, meta_a = _criar_ifc(tmp_path / "obra_a", "A.ifc")
    base = tmp_path / "rec"
    pasta_a = D.pasta_projeto(D.chave_local(casa_a, meta_a["ifc_project_globalid"]), pasta_base=base)

    # 1) A ja aberto -> reabrir A
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        with _responder_dialogo(lambda _box, btns: btns[0] if btns else None) as vistos:
            w.abrir_projeto_ui(str(casa_a))
            assert _aguardar(
                lambda: getattr(w, "projeto", None) is not None
                and Path(w.projeto.caminho).resolve() == casa_a.resolve(),
                timeout=10.0,
            )
            _esperar_fechamento(w)
            pr_antigo = w.projeto
            w.abrir_projeto_ui(str(casa_a))
            assert _aguardar(
                lambda: getattr(w, "projeto", None) is not None and w.projeto is not pr_antigo,
                timeout=10.0,
            )
            _esperar_fechamento(w)
        assert vistos == [], f"reabrir A nao deve exibir dialogo de trava: {vistos}"
        assert w.projeto.somente_leitura is False

    assert _trava_esta_livre(pasta_a, casa_a)

    # 2) Dois abrir_projeto_ui(A) seguidos durante a carga
    entrou_1, liberar_1 = threading.Event(), threading.Event()
    chamadas = [0]
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        chamadas[0] += 1
        if chamadas[0] == 1:
            entrou_1.set()
            liberar_1.wait(timeout=10.0)
        return real_abrir(*args, **kwargs)

    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            with _responder_dialogo(lambda _box, btns: btns[0] if btns else None) as vistos:
                w.abrir_projeto_ui(str(casa_a))
                assert _aguardar(entrou_1.is_set, timeout=10.0)
                w.abrir_projeto_ui(str(casa_a))
                liberar_1.set()
                assert _aguardar(
                    lambda: getattr(w, "projeto", None) is not None
                    and Path(w.projeto.caminho).resolve() == casa_a.resolve(),
                    timeout=10.0,
                )
                _esperar_fechamento(w)
            assert vistos == [], f"dupla abertura de A nao deve exibir dialogo de trava: {vistos}"
            assert w.projeto.somente_leitura is False
    finally:
        liberar_1.set()
    assert _trava_esta_livre(pasta_a, casa_a)


def test_06_erro_na_thread_vira_aviso_sem_trava_presa(tmp_path, monkeypatch):
    # Spec §4: erro na thread de abertura vira aviso na barra/dialogo, nao derruba a UI e nao deixa trava presa.
    casa, meta = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)

    def fake_abrir(*_args, **_kwargs):
        raise DIV.LateralRecusado("Casa.obim corrompido ou ilegivel")

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        w.show_error_dialogs = False
        avisos: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
        _patch_abrir_projeto(monkeypatch, fake_abrir)

        w.abrir_projeto_ui(str(casa))
        assert _aguardar(
            lambda: bool(avisos)
            or bool(w.last_error)
            or "corrompido" in w.statusBar().currentMessage().casefold(),
            timeout=10.0,
        )
        msg_total = " ".join(avisos + [w.last_error or "", w.statusBar().currentMessage()]).casefold()
        assert "corrompido" in msg_total or "ilegivel" in msg_total or "obim" in msg_total
        assert _trava_esta_livre(pasta_proj, casa)


def test_06b_falha_ao_aplicar_estado_apos_thread_avisa_e_nao_prende_trava(tmp_path, monkeypatch):
    # M10: thread devolve Projeto, mas .obim tem entrada invalida em visibilidade (EstadoProjetoInvalido ao ligar).
    casa, meta, guid_wall = _criar_ifc_com_parede(tmp_path / "obra")
    base = tmp_path / "rec"
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)

    pr = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc, desfazivel=False) as t:
            # Entrada propositalmente malformada para disparar EstadoProjetoInvalido em aplicar_estado_salvo
            t.lado.criar(
                "visibilidade",
                f"elem_{ep.codificar_guid_id(guid_wall)}",
                {"versao": 1, "guid": guid_wall, "oculto": True},
            )
        pr.autosave.gravar_normal_somente_obim()
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()

    obim = casa.with_suffix(".obim")
    obim_bytes = obim.read_bytes()

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        w.show_error_dialogs = False
        avisos: list[str] = []
        w.viewport_3d.aviso_estado.connect(lambda msg, _ms: avisos.append(msg))
        vp_chamado = threading.Event()
        orig_vp = w.viewport_3d.abrir_ifc
        monkeypatch.setattr(
            w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_chamado.set(), orig_vp(cam, resumo=resumo))
        )

        w.abrir_projeto_ui(str(casa))
        assert _aguardar(vp_chamado.is_set, timeout=10.0)
        w.viewport_3d._caixas[guid_wall] = ([0.0, 0.0, 0.0], [2.0, 2.0, 2.0])
        w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))

        def _status_aviso() -> str:
            txt = w.statusBar().currentMessage().strip()
            return "" if txt.casefold() in ("", "pronto") else txt

        assert _aguardar(
            lambda: bool(avisos) or bool(w.last_error) or bool(_status_aviso()),
            timeout=10.0,
        )
        assert obim.read_bytes() == obim_bytes, ".obim deve permanecer intacto apos falha ao aplicar estado"
        if getattr(w, "projeto", None) is None:
            assert _trava_esta_livre(pasta_proj, casa)

    assert _trava_esta_livre(pasta_proj, casa)


def test_15_pendencia_d_ctrl_z_pastas_nao_desfaz_visibilidade_nem_corte_na_tela(tmp_path, monkeypatch):
    # Pendencia (d) + M5: espera viewport_3d.abrir_ifc antes de emitir carga_terminou; Ctrl+Z desfaz a pasta,
    # nao o corte nem a visibilidade (F2-S01 §4.1, decisao 1 do PO).
    casa, _, guid_wall = _criar_ifc_com_parede(tmp_path / "obra")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        vp_chamado = threading.Event()
        orig_vp = w.viewport_3d.abrir_ifc
        monkeypatch.setattr(
            w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_chamado.set(), orig_vp(cam, resumo=resumo))
        )

        w.abrir_projeto_ui(str(casa))
        assert _aguardar(vp_chamado.is_set, timeout=10.0)
        w.viewport_3d._caixas[guid_wall] = (np.array([0.0, 0.0, 0.0]), np.array([4.0, 4.0, 4.0]))
        w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))

        assert _aguardar(
            lambda: getattr(w, "projeto", None) is not None and w.controle_visibilidade.vis is not None,
            timeout=10.0,
        )

        sp = w.painel_modelo.sessao_pastas
        pid = sp.criar("Pasta C2")
        _acao_por_texto(w.controle_visibilidade.menu([guid_wall]), "Ocultar elemento").trigger()
        assert guid_wall in w.controle_visibilidade.vis.ocultos()
        assert guid_wall in w.viewport_3d._guids_ocultos

        w.viewport_3d.ligar_corte("caixa")
        assert w.viewport_3d.estado_corte_completo()["ativo"] is True

        sp.desfazer()  # o topo da fila e a pasta: vista e corte ficam
        assert pid not in [p.id for p in sp.pastas()]
        assert w.viewport_3d.estado_corte_completo()["ativo"] is True
        assert guid_wall in w.controle_visibilidade.vis.ocultos()
        assert guid_wall in w.viewport_3d._guids_ocultos
        assert not sp.pode_desfazer


def test_15b_close_event_fecha_projeto_solta_trava_e_titulo_marca_asterisco(tmp_path, monkeypatch):
    # Decisao 1 / B5: alteracao marca '*' no titulo e closeEvent fecha diario, Historico e solta trava imediatamente.
    casa, meta = _criar_ifc(tmp_path / "obra")
    base = tmp_path / "rec"
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)

    diario_fechado, hist_encerrado = threading.Event(), threading.Event()
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        w.abrir_projeto_ui(str(casa))
        assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)

        w.painel_modelo.sessao_pastas.criar("AlteracaoTitulo")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        orig_fechar = w.projeto.diario.fechar
        orig_encerrar = w.projeto.historico.encerrar
        w.projeto.diario.fechar = lambda: (diario_fechado.set(), orig_fechar())[1]
        w.projeto.historico.encerrar = lambda: (hist_encerrado.set(), orig_encerrar())[1]

        with _descartar_ao_fechar():
            w.close()
        assert diario_fechado.is_set(), "closeEvent deve fechar o diario do projeto"
        assert hist_encerrado.is_set(), "closeEvent deve encerrar o Historico do projeto"
        assert _trava_esta_livre(pasta_proj, casa), "closeEvent deve soltar a trava do projeto"
