# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6b-fix parte A: B1 (confere apos autosave), B2 (falha no Salvar como), M3 (extras no confere)."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from openbim_app import autosave as A, diario as D, gravacao_par as GP, obim_zip, pastas_projeto
from test_f1_s08_c6a2_oraculo_a import _criar_ifc_com_parede
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar, _janela_c6b, _sem_dialogo


def test_m3_regra_confere_nao_reescreve_obim_com_extras_na_abertura(tmp_path, monkeypatch):
    # M3: .obim com entradas extras (views/, sheets/) nao deve ser regravado no Ctrl+S sem alteracao.
    casa, _, _ = _criar_ifc_com_parede(tmp_path / "obra")
    obim = casa.with_suffix(".obim")
    extras_esperados = {
        "anexos/nota.txt": b"nota-original",
        "anexos/carimbo.bin": b"\x01\x02\x03",
    }

    with _janela_c6b(tmp_path, monkeypatch) as (w1, _):
        _abrir_e_esperar(w1, casa)
        w1.painel_modelo.sessao_pastas.criar("PastaExtras")
        with _sem_dialogo():
            assert w1.salvar_projeto() is True

    lido = obim_zip.ler(obim)
    obim_zip.escrever(obim, lido.lateral, lido.manifesto, extras=extras_esperados)
    obim_bytes_antes = obim.read_bytes()
    obim_mtime_antes = os.stat(obim).st_mtime_ns

    with _janela_c6b(tmp_path, monkeypatch) as (w2, _):
        with _sem_dialogo():
            _abrir_e_esperar(w2, casa)
        gravacoes: list[Path] = []
        orig_gravar = GP.gravar_somente_obim
        with monkeypatch.context() as mp:
            mp.setattr(
                GP,
                "gravar_somente_obim",
                lambda *a, **kw: (gravacoes.append(Path(a[0])), orig_gravar(*a, **kw))[1],
            )
            with _sem_dialogo():
                assert w2.salvar_projeto() is True

        assert gravacoes == [], "Ctrl+S sem alteracao em .obim com extras nao deve chamar gravar_somente_obim"
        assert obim.read_bytes() == obim_bytes_antes
        assert os.stat(obim).st_mtime_ns == obim_mtime_antes
        assert obim_zip.ler(obim).extras == extras_esperados
