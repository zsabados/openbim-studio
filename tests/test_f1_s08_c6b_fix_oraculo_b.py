# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b-fix parte B: B3 (sem pasta de recuperacao), M2 (excecao no closeEvent), M4 (menu Arquivo)."""
from __future__ import annotations

import threading
from pathlib import Path

import ifcopenshell
from PySide6.QtGui import QCloseEvent, QKeySequence

from openbim_app import caminhos, diario as D, obim_zip, pastas_projeto
from openbim_app.caminhos import ErroCaminho
from test_f1_s08_c5_oraculo_a import _app
from test_f1_s08_c6a2_oraculo_a import _aguardar, _botao_contendo, _criar_ifc_com_parede, _responder_dialogo
from test_f1_s08_c6a2_oraculo_b import _preparar_par_com_pasta, _trava_esta_livre
from test_f1_s08_c6a3_oraculo import _texto_completo
from test_f1_s08_c6b1_oraculo import (
    _abrir_e_esperar,
    _botao_sem,
    _janela_c6b,
    _limpar_barra,
    _sem_dialogo,
    _texto_barra,
)
from test_main_window import _titles


def _forcar_erro_caminho_recuperacao(monkeypatch) -> None:
    def _falhar():
        raise ErroCaminho("pasta de recuperacao indisponivel")

    monkeypatch.setattr(caminhos, "pasta_recuperacao", _falhar)


def _nomes_pastas(lateral) -> list[str]:
    return [p.nome for p in pastas_projeto.carregar_pastas(lateral)]


def test_b3_sem_pasta_recuperacao_asterisco_e_ctrl_s_grava_obim(tmp_path, monkeypatch):
    # B3: com ErroCaminho (autosave=None), editar marca '*', Ctrl+S grava Casa.obim ao lado do IFC e limpa '*'.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")
    _forcar_erro_caminho_recuperacao(monkeypatch)

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        assert w.projeto.autosave is None and w.projeto.somente_leitura is False
        assert "*" not in w.windowTitle()

        w.painel_modelo.sessao_pastas.criar("PastaSemRec")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0), "edicao sem autosave deve marcar '*'"

        with _sem_dialogo():
            w.action_save.trigger()
        assert obim.exists(), "Ctrl+S sem pasta de recuperacao deve gravar Casa.obim ao lado do IFC"
        assert "*" not in w.windowTitle(), "salvar sem autosave deve limpar '*'"
        assert _nomes_pastas(obim_zip.ler(obim).lateral) == ["PastaSemRec"]


def test_b3_sem_pasta_recuperacao_fechar_pergunta_cancelar_e_salvar(tmp_path, monkeypatch):
    # B3: com ErroCaminho (autosave=None) e alteracao pendente, fechar pergunta; Cancelar mantem aberta e Salvar grava.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")
    _forcar_erro_caminho_recuperacao(monkeypatch)

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        _abrir_e_esperar(w, casa)
        assert w.projeto.autosave is None and w.projeto.somente_leitura is False
        w.show()
        _app().processEvents()

        w.painel_modelo.sessao_pastas.criar("PastaFecharSemRec")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "cancelar", "cancel")) as vistos_c:
            w.close()
            _app().processEvents()
        assert len(vistos_c) >= 1, "closeEvent sem autosave deve perguntar antes de descartar alteracoes"
        assert w.isVisible() and "*" in w.windowTitle() and not obim.exists()

        with _responder_dialogo(lambda _b, btns: _botao_sem(btns, "como", "salvar", "save")) as vistos_s:
            w.close()
            assert _aguardar(lambda: len(vistos_s) >= 1 and not w.isVisible(), timeout=10.0)
        assert obim.exists()
        assert _nomes_pastas(obim_zip.ler(obim).lateral) == ["PastaFecharSemRec"]


def test_m2_close_event_excecao_em_aceitar_ifc_atual_mantem_janela_e_religa_autosave(tmp_path, monkeypatch):
    # M2 (gatilho real): IFC alterado + aceitar_ifc_atual levanta OSError no closeEvent -> nao fecha, avisa e religa autosave.
    base = tmp_path / "rec"
    casa, obim, meta = _preparar_par_com_pasta(tmp_path / "obra", base, "PastaInicial")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    obim_antes = obim.read_bytes()
    fechou_diario, religou_autosave = threading.Event(), threading.Event()

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        _abrir_e_esperar(w, casa)
        w.show()
        _app().processEvents()
        w.painel_modelo.sessao_pastas.criar("PastaM2Ifc")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        arq = ifcopenshell.open(str(casa))
        arq.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Parede M2")
        arq.write(str(casa))

        orig_fechar, orig_iniciar = w.projeto.diario.fechar, w.projeto.autosave.iniciar
        w.projeto.diario.fechar = lambda: (fechou_diario.set(), orig_fechar())[1]
        w.projeto.autosave.iniciar = lambda: (religou_autosave.set(), orig_iniciar())[1]
        _limpar_barra(w, avisos_bar)

        def _escolher(_b, btns):
            if _botao_contendo(btns, "descartar"):
                return _botao_sem(btns, "como", "salvar", "save")
            if _botao_contendo(btns, "ifc novo"):
                return _botao_sem(btns, "como", "ifc novo")
            return _botao_contendo(btns, "cancelar", "fechar", "ok")

        ev = QCloseEvent()
        with monkeypatch.context() as mp:
            mp.setattr(
                w.projeto.autosave,
                "aceitar_ifc_atual",
                lambda: (_ for _ in ()).throw(PermissionError("arquivo IFC preso por outro programa")),
            )
            with _responder_dialogo(_escolher) as vistos:
                w.closeEvent(ev)
                assert _aguardar(lambda: len(vistos) >= 2, timeout=10.0)
                _app().processEvents()

        assert not ev.isAccepted(), "excecao em aceitar_ifc_atual no closeEvent deve ignorar o fechamento"
        assert w.isVisible() and w.projeto is not None and "*" in w.windowTitle()
        assert not fechou_diario.is_set() and not _trava_esta_livre(pasta_proj, casa)
        assert religou_autosave.is_set(), "autosave parado antes do salvar deve ser religado apos falha"
        assert obim.read_bytes() == obim_antes
        msg = (_texto_barra(w, avisos_bar) + " " + " ".join(_texto_completo(v) for v in vistos)).strip()
        assert msg != ""


def test_m2_close_event_excecao_inesperada_no_salvar_nao_fecha_janela(tmp_path, monkeypatch):
    # M2 (guarda no closeEvent): excecao inesperada vinda de salvar_projeto() nao fecha janela nem vaza trava/diario.
    base = tmp_path / "rec"
    casa, meta, _ = _criar_ifc_com_parede(tmp_path / "obra")
    pasta_proj = D.pasta_projeto(D.chave_local(casa, meta["ifc_project_globalid"]), pasta_base=base)
    fechou_diario, religou_autosave = threading.Event(), threading.Event()

    with _janela_c6b(tmp_path, monkeypatch) as (w, avisos_bar):
        _abrir_e_esperar(w, casa)
        w.show()
        _app().processEvents()
        w.painel_modelo.sessao_pastas.criar("PastaM2Excecao")
        assert _aguardar(lambda: "*" in w.windowTitle(), timeout=5.0)

        orig_fechar, orig_iniciar = w.projeto.diario.fechar, w.projeto.autosave.iniciar
        w.projeto.diario.fechar = lambda: (fechou_diario.set(), orig_fechar())[1]
        w.projeto.autosave.iniciar = lambda: (religou_autosave.set(), orig_iniciar())[1]
        _limpar_barra(w, avisos_bar)

        ev = QCloseEvent()
        with monkeypatch.context() as mp:
            mp.setattr(w, "salvar_projeto", lambda: (_ for _ in ()).throw(RuntimeError("falha inesperada ao salvar")))
            with _responder_dialogo(
                lambda _b, btns: _botao_sem(btns, "como", "salvar", "save")
                if _botao_contendo(btns, "descartar")
                else _botao_contendo(btns, "ok", "fechar", "cancelar")
            ) as vistos:
                w.closeEvent(ev)
                assert _aguardar(lambda: len(vistos) >= 1, timeout=10.0)
                _app().processEvents()

        assert not ev.isAccepted(), "excecao em salvar_projeto() no closeEvent deve ignorar o fechamento"
        assert w.isVisible() and w.projeto is not None and "*" in w.windowTitle()
        assert not fechou_diario.is_set() and not _trava_esta_livre(pasta_proj, casa)
        assert religou_autosave.is_set(), "autosave deve ser religado quando salvar_projeto() falha no closeEvent"
        msg = (_texto_barra(w, avisos_bar) + " " + " ".join(_texto_completo(v) for v in vistos)).strip()
        assert msg != ""


def test_m4_menu_arquivo_exibe_salvar_e_salvar_como_com_acoes_e_atalhos(tmp_path, monkeypatch):
    # M4: menu Arquivo contem 'Salvar' (action_save) e 'Salvar como…' (action_save_as) funcionais.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")

    with _janela_c6b(tmp_path, monkeypatch) as (w, _):
        menus = {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions()}
        arquivo = menus["Arquivo"]
        acoes = [a for a in arquivo.actions() if not a.isSeparator()]
        titulos = _titles(arquivo)

        assert w.action_save in acoes, "action_save deve estar no menu Arquivo"
        assert w.action_save_as in acoes, "action_save_as deve estar no menu Arquivo"
        assert w.action_save.text().replace("&", "") == "Salvar"
        assert w.action_save_as.text().replace("&", "") == "Salvar como…"
        assert titulos.index("Abrir projeto…") < titulos.index("Salvar") < titulos.index("Salvar como…") < titulos.index("Sair")
        assert w.action_save.shortcut() == QKeySequence(QKeySequence.StandardKey.Save)
        assert w.action_save_as.shortcut() == QKeySequence("Ctrl+Shift+S")

        _abrir_e_esperar(w, casa)
        w.painel_modelo.sessao_pastas.criar("PastaMenu")
        with _sem_dialogo():
            w.action_save.trigger()
        assert obim.exists() and _nomes_pastas(obim_zip.ler(obim).lateral) == ["PastaMenu"]
