# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b3: dialogos do Ctrl+S (pos-D2 com .bak, erros de escrita, IfcAlteradoNaSessao) e closeEvent/Ctrl+Q.

Contrato sincrono (M1):
- `MainWindow.salvar_projeto()` e `MainWindow.salvar_projeto_como()` sao SINCRONOS:
  voltam somente depois de gravar, conferir ou desistir (dialogos usam `exec()`).

API nova esperada (B4 e spec §4, §5, §6):
- `Autosave.aceitar_ifc_atual()`: recalcula sha256, tamanho e mtime_ns do IFC atual e permite gravar.
- `MainWindow.salvar_projeto()`, `MainWindow.salvar_projeto_como()`.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
from pathlib import Path

import ifcopenshell
import pytest

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from openbim_app.gravacao_atomica import FalhaGravacao
from test_f1_s08_c5_oraculo_a import _app, _criar_ifc
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta, _trava_esta_livre
from test_f1_s08_c6a3_oraculo import _contem_tamanho, _texto_completo
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _botao_sem, _janela_c6b, _limpar_barra, _sem_dialogo, _texto_barra


def test_03_salvar_apos_d2_abrir_sem_obim_cancelar_salvar_como_e_substituir_com_bak(tmp_path, monkeypatch):
    # Spec §2.2, §4 + M2/M3/L2: apos D2 'Abrir sem .obim', Ctrl+S pede confirmacao, oferece Salvar como e cria .obim.bak.
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", tmp_path / "rec", "PastaAntiga")
    obim_antigo_bytes = obim.read_bytes()
    obim_bak = obim.with_name(obim.name + ".bak")

    arq = ifcopenshell.open(str(casa))
    arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Externa D2")
    arq.write(str(casa))

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto")
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "sem")) as vistos_d2:
            _abrir_e_esperar(w, casa)
        assert len(vistos_d2) >= 1
        w.painel_modelo.sessao_pastas.criar("PastaNovaPosD2")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        # 1) Cancelar preserva .obim antigo e mantem *
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos_cancel:
            w.salvar_projeto()
        assert len(vistos_cancel) >= 1
        assert "salvar como" in " ".join(vistos_cancel[0]["botoes"]).casefold()
        assert obim.read_bytes() == obim_antigo_bytes and "*" in w.windowTitle()

        # 2) Clicar em "Salvar como..." chama salvar_projeto_como (L2)
        chamou_como: list[bool] = []
        orig_como = w.salvar_projeto_como
        monkeypatch.setattr(w, "salvar_projeto_como", lambda: chamou_como.append(True))
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "salvar como")):
            w.salvar_projeto()
        assert chamou_como == [True], "botao 'Salvar como...' deve chamar salvar_projeto_como"
        monkeypatch.setattr(w, "salvar_projeto_como", orig_como)

        # 3) Confirmar substituicao (evitando 'como', M3) cria .obim.bak e grava novo .obim
        _limpar_barra(w, avisos_bar)
        with _responder_dialogo(lambda _b, btns: _botao_sem(btns, "como", "substituir", "sobrescrever", "salvar", "sim")) as vistos_ok:
            w.salvar_projeto()
        assert len(vistos_ok) >= 1 and "*" not in w.windowTitle() and obim_bak.exists() and obim_bak.read_bytes() == obim_antigo_bytes
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim).lateral)] == ["PastaNovaPosD2"]
        assert _texto_barra(w, avisos_bar).strip() != ""


@pytest.mark.parametrize("motivo", ["arquivo_em_uso", "sem_permissao", "disco_cheio"])
def test_04_salvar_falha_escrita_erros_claros_oferece_salvar_como_mantem_memoria(tmp_path, monkeypatch, motivo):
    # Spec §2.2, §5.4 + M2/L1/L2: erros de gravacao exibem aviso claro sem jargao, oferecem Salvar como e mantem memoria.
    casa, _ = _criar_ifc(tmp_path / "obra")
    obim = casa.with_suffix(".obim")
    mensagens = {
        "arquivo_em_uso": f"Não foi possível gravar {obim.name}: o arquivo está em uso por outro programa.",
        "sem_permissao": f"Não foi possível gravar {obim.name}: sem permissão de escrita na pasta.",
        "disco_cheio": f"Não foi possível gravar {obim.name}: espaço insuficiente em disco.",
    }

    def falhar_escrita(*_args, **_kwargs):
        raise FalhaGravacao("trocar", motivo, obim, False, mensagens[motivo])

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaNaoPerdida")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        monkeypatch.setattr(GP, "gravar_somente_obim", falhar_escrita)
        _limpar_barra(w, avisos_bar)

        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "fechar", "ok")) as vistos:
            w.salvar_projeto()
        assert len(vistos) >= 1
        assert "salvar como" in " ".join(vistos[0]["botoes"]).casefold()
        txt = (_texto_completo(vistos[0]) + " " + _texto_barra(w, avisos_bar)).casefold()
        for jargao in ("falhagravacao", "arquivo_em_uso", "sem_permissao", "disco_cheio", "traceback", "errno"):
            assert jargao not in txt, f"erro de gravacao vazou jargao {jargao!r}: {txt}"
        assert any(k in txt for k in ("uso", "permiss", "espaço", "espaco", "disco", "gravar"))
        assert "*" in w.windowTitle()
        assert [p.nome for p in w.painel_modelo.sessao_pastas.pastas()] == ["PastaNaoPerdida"]

        if motivo == "arquivo_em_uso":
            chamou_como: list[bool] = []
            monkeypatch.setattr(w, "salvar_projeto_como", lambda: chamou_como.append(True))
            with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "salvar como")):
                w.salvar_projeto()
            assert chamou_como == [True]


def test_06_ifc_alterado_na_sessao_backend_e_tres_caminhos_dialogo(tmp_path, monkeypatch):
    # B4 (spec §4): Autosave.aceitar_ifc_atual() + dialogo mostra nome, tamanho e data do IFC novo com 3 caminhos.
    base = tmp_path / "rec"
    # 1) Unidade do backend: Autosave.aceitar_ifc_atual()
    casa_u, obim_u, _ = _preparar_par_com_pasta(tmp_path / "unit", base, "PastaUnit", "Unit.ifc")
    pr = A.abrir_projeto(casa_u, perguntar=lambda _m: False, pasta_base=base)
    try:
        arq = ifcopenshell.open(str(casa_u))
        arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Unit")
        arq.write(str(casa_u))
        sha_u = hashlib.sha256(casa_u.read_bytes()).hexdigest()
        tam_u = os.stat(casa_u).st_size
        with pytest.raises(A.IfcAlteradoNaSessao):
            pr.autosave.gravar_normal_somente_obim()
        assert hasattr(pr.autosave, "aceitar_ifc_atual"), "Autosave deve expor aceitar_ifc_atual() (B4)"
        pr.autosave.aceitar_ifc_atual()
        pr.autosave.gravar_normal_somente_obim()
        man_u = obim_zip.ler(obim_u).manifesto
        assert man_u["ifc_sha256"] == sha_u and man_u["ifc_size"] == tam_u
    finally:
        pr.diario.fechar()
        pr.trava.soltar()
        pr.historico.encerrar()

    # 2) Integrado na UI: Cancelar, Salvar como... e Salvar no IFC novo
    casa, obim, _ = _preparar_par_com_pasta(tmp_path / "obra", base, "PastaInicial")
    obim_bytes_antes = obim.read_bytes()
    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        assert hasattr(w, "salvar_projeto")
        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaEmMemoria")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        arq = ifcopenshell.open(str(casa))
        arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Alterada Fora")
        arq.write(str(casa))
        sha_novo = hashlib.sha256(casa.read_bytes()).hexdigest()
        tam_novo = os.stat(casa).st_size
        _limpar_barra(w, avisos_bar)

        # (a) Cancelar: mostra nome, tamanho e data sem jargao; nao grava; mantem * e memoria
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos_c:
            w.salvar_projeto()
        assert len(vistos_c) >= 1
        txt = _texto_completo(vistos_c[0])
        txt_low = txt.casefold()
        assert "Casa.ifc" in txt and _contem_tamanho(txt, tam_novo)
        assert re.search(r"(\d{2}/\d{2}|\d{4}-\d{2}-\d{2}|\d{2}:\d{2})", txt), f"dialogo deve mostrar data/hora do IFC novo: {txt}"
        for jargao in ("traceback", "ifcalteradonasessao", "sha256", "mtime"):
            assert jargao not in txt_low
        botoes_low = " ".join(vistos_c[0]["botoes"]).casefold()
        assert "salvar como" in botoes_low and "ifc novo" in botoes_low and "cancelar" in botoes_low
        assert obim.read_bytes() == obim_bytes_antes and "*" in w.windowTitle()
        assert "PastaEmMemoria" in [p.nome for p in w.painel_modelo.sessao_pastas.pastas()]

        # (b) Salvar como...
        chamou_como: list[bool] = []
        orig_como = w.salvar_projeto_como
        monkeypatch.setattr(w, "salvar_projeto_como", lambda: chamou_como.append(True))
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "salvar como")):
            w.salvar_projeto()
        assert chamou_como == [True]
        monkeypatch.setattr(w, "salvar_projeto_como", orig_como)

        # (c) Salvar no IFC novo: grava .obim com SHA/tamanho novos, limpa * e Ctrl+S seguinte nao erroa
        with _responder_dialogo(lambda _b, btns: _botao_sem(btns, "como", "ifc novo", "salvar")):
            w.salvar_projeto()
        assert "*" not in w.windowTitle()
        lido_novo = obim_zip.ler(obim)
        assert lido_novo.manifesto["ifc_sha256"] == sha_novo and lido_novo.manifesto["ifc_size"] == tam_novo
        assert "PastaEmMemoria" in [p.nome for p in pastas_projeto.carregar_pastas(lido_novo.lateral)]
        with _sem_dialogo():
            w.salvar_projeto()


def test_10_close_event_sem_asterisco_fecha_direto_e_libera_recursos(tmp_path, monkeypatch):
    # Spec §2.5, §5.4 + M3: closeEvent sem '*' fecha direto sem dialogo e libera autosave, diario, historico e trava.
    base = tmp_path / "rec"
    casa, meta = _criar_ifc(tmp_path / "obra")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    parou, fechou, encerrou = threading.Event(), threading.Event(), threading.Event()

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        assert "*" not in w.windowTitle()
        orig_p, orig_f, orig_e = w.projeto.autosave.parar, w.projeto.diario.fechar, w.projeto.historico.encerrar
        w.projeto.autosave.parar = lambda: (parou.set(), orig_p())[1]
        w.projeto.diario.fechar = lambda: (fechou.set(), orig_f())[1]
        w.projeto.historico.encerrar = lambda: (encerrou.set(), orig_e())[1]

        with _sem_dialogo():
            w.show()
            _app().processEvents()
            w.close()
            _app().processEvents()
        assert not w.isVisible() and parou.is_set() and fechou.is_set() and encerrou.is_set()
        assert _trava_esta_livre(pasta_proj, casa)


def test_11_close_event_com_asterisco_cancelar_esc_descartar_ctrl_q_e_salvar_ordem(tmp_path, monkeypatch):
    # Spec §2.5, §5.4 + B8/M7/L5: Cancelar e Esc nao liberam nada; Ctrl+Q pergunta; Salvar segue ordem parar < gravar < fechar < soltar.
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
        orig_p, orig_f, orig_e = w.projeto.autosave.parar, w.projeto.diario.fechar, w.projeto.historico.encerrar
        w.projeto.autosave.parar = lambda: (parou_1.set(), orig_p())[1]
        w.projeto.diario.fechar = lambda: (fechou_1.set(), orig_f())[1]
        w.projeto.historico.encerrar = lambda: (encerrou_1.set(), orig_e())[1]

        # 1) Cancelar e 2) Esc: nada liberado (B8 + M7)
        for escolha in (lambda _b, btns: _botao_contendo(btns, "cancelar", "cancel"), lambda _b, _btns: "ESC"):
            with _responder_dialogo(escolha) as vistos:
                w.close()
                assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)
                _app().processEvents()
            assert w.isVisible() and w.projeto is not None and not obim1.exists()
            assert not parou_1.is_set() and not fechou_1.is_set() and not encerrou_1.is_set()
            assert not _trava_esta_livre(pasta1, casa1)

        # 3) Descartar via Ctrl+Q (action_quit, L5) fecha sem gravar e libera tudo
        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "descartar", "discard")) as vistos_d:
            w.action_quit.trigger()
            assert _aguardar(lambda: len(vistos_d) >= 1 and not w.isVisible(), timeout=10.0)
        assert not obim1.exists() and parou_1.is_set() and fechou_1.is_set() and encerrou_1.is_set()
        assert _trava_esta_livre(pasta1, casa1)

    # 4) Salvar no closeEvent segue ordem: parar < gravar < fechar diario < soltar trava (M7)
    casa2, meta2 = _criar_ifc(tmp_path / "obra2", "Casa2.ifc")
    pasta2 = D.pasta_projeto(D.chave_local(casa2, meta2["ifc_project_globalid"]), pasta_base=base)
    obim2 = casa2.with_suffix(".obim")
    ordem: list[str] = []
    encerrou_2 = threading.Event()

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa2)
        w.show()
        _app().processEvents()
        w.painel_modelo.sessao_pastas.criar("SalvaAoFechar")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        orig_p, orig_f, orig_s, orig_e = (
            w.projeto.autosave.parar, w.projeto.diario.fechar, w.projeto.trava.soltar, w.projeto.historico.encerrar
        )
        orig_g = GP.gravar_somente_obim
        w.projeto.autosave.parar = lambda: (ordem.append("parar"), orig_p())[1]
        w.projeto.diario.fechar = lambda: (ordem.append("fechar_diario"), orig_f())[1]
        w.projeto.trava.soltar = lambda: (ordem.append("soltar_trava"), orig_s())[1]
        w.projeto.historico.encerrar = lambda: (encerrou_2.set(), orig_e())[1]
        monkeypatch.setattr(GP, "gravar_somente_obim", lambda *a, **kw: (ordem.append("gravar"), orig_g(*a, **kw))[1])

        with _responder_dialogo(lambda _b, btns: _botao_sem(btns, "como", "salvar", "save")) as vistos_s:
            w.close()
            assert _aguardar(lambda: len(vistos_s) >= 1 and not w.isVisible(), timeout=10.0)
        assert obim2.exists() and encerrou_2.is_set() and _trava_esta_livre(pasta2, casa2)
        assert [p.nome for p in pastas_projeto.carregar_pastas(obim_zip.ler(obim2).lateral)] == ["SalvaAoFechar"]
        assert ordem.index("parar") < ordem.index("gravar") < ordem.index("fechar_diario") < ordem.index("soltar_trava"), f"ordem: {ordem}"


def test_11b_close_event_salvar_com_falha_escrita_ou_ifc_alterado_mantem_janela_aberta(tmp_path, monkeypatch):
    # B7: 'Salvar' no closeEvent com erro de escrita ou IfcAlteradoNaSessao mantem janela aberta, '*', trava e diario.
    base = tmp_path / "rec"
    # (a) Falha de escrita
    casa1, meta1 = _criar_ifc(tmp_path / "obra_err", "Erro.ifc")
    pasta1, obim1 = D.pasta_projeto(D.chave_local(casa1, meta1["ifc_project_globalid"]), pasta_base=base), casa1.with_suffix(".obim")
    fechou_1, encerrou_1 = threading.Event(), threading.Event()
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa1)
        w.show()
        _app().processEvents()
        w.painel_modelo.sessao_pastas.criar("NaoPerdeErro")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        orig_f, orig_e = w.projeto.diario.fechar, w.projeto.historico.encerrar
        w.projeto.diario.fechar = lambda: (fechou_1.set(), orig_f())[1]
        w.projeto.historico.encerrar = lambda: (encerrou_1.set(), orig_e())[1]
        with monkeypatch.context() as mp:
            mp.setattr(GP, "gravar_somente_obim", lambda *a, **kw: (_ for _ in ()).throw(FalhaGravacao("trocar", "arquivo_em_uso", obim1, False, "em uso")))
            with _responder_dialogo(
                lambda _b, btns: _botao_sem(btns, "como", "salvar", "save") if _botao_contendo(btns, "descartar") else _botao_contendo(btns, "cancelar", "fechar", "ok")
            ) as vistos:
                w.close()
                assert _aguardar(lambda: len(vistos) >= 2, timeout=10.0)
                _app().processEvents()
        assert w.isVisible() and "*" in w.windowTitle() and not obim1.exists()
        assert not fechou_1.is_set() and not encerrou_1.is_set() and not _trava_esta_livre(pasta1, casa1)

    # (b) IFC alterado no disco -> 'Salvar' no fechar dispara D2; Cancelar mantem janela aberta e .obim intacto
    casa2, obim2, meta2 = _preparar_par_com_pasta(tmp_path / "obra_ifc", base, "BaseIfc", "Alt.ifc")
    pasta2 = D.pasta_projeto(D.chave_local(casa2, meta2["ifc_project_globalid"]), pasta_base=base)
    obim2_bytes = obim2.read_bytes()
    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa2)
        w.show()
        _app().processEvents()
        w.painel_modelo.sessao_pastas.criar("NaoPerdeIfc")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)
        arq = ifcopenshell.open(str(casa2))
        arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede Externa Fechar")
        arq.write(str(casa2))
        with _responder_dialogo(
            lambda _b, btns: _botao_sem(btns, "como", "salvar", "save") if _botao_contendo(btns, "descartar") else _botao_contendo(btns, "cancelar", "cancel")
        ) as vistos:
            w.close()
            assert _aguardar(lambda: len(vistos) >= 2, timeout=10.0)
            _app().processEvents()
        assert w.isVisible() and "*" in w.windowTitle() and obim2.read_bytes() == obim2_bytes
        assert not _trava_esta_livre(pasta2, casa2)
