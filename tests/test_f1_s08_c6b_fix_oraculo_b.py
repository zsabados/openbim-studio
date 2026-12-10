# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b-fix parte B: B3 (sem pasta de recuperacao), M2 (excecao no closeEvent), M4 (menu Arquivo)."""
from __future__ import annotations

import threading
from pathlib import Path

import ifcopenshell
from PySide6.QtGui import QCloseEvent, QKeySequence

from openbim_app import caminhos, diario as D, obim_zip, pastas_projeto
from openbim_app.caminhos import ErroCaminho
from test_f1_s08_c6a2_oraculo_a import _criar_ifc_com_parede
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _janela_c6b, _sem_dialogo
from test_main_window import _titles


def _nomes_pastas(lateral) -> list[str]:
    return [p.nome for p in pastas_projeto.carregar_pastas(lateral)]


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
