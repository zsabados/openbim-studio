# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N4d: sem pasta do usuario, as preferencias nao podem derrubar a abertura (instalador Windows)."""
from pathlib import Path

import pytest

from openbim_app import caminhos, preferencias


@pytest.fixture
def sem_pasta_do_usuario(monkeypatch):
    for v in ("OBIM_PASTA_CONFIG", "APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(v, raising=False)

    def falha(cls):
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", classmethod(falha))


@pytest.mark.parametrize("plataforma", ["win32", "linux", "darwin"])
def test_carregar_devolve_padrao_com_aviso(sem_pasta_do_usuario, monkeypatch, caplog, plataforma):
    monkeypatch.setattr(caminhos.sys, "platform", plataforma)
    assert preferencias.carregar_preferencias() == preferencias.Preferencias()
    assert any(r.levelname == "WARNING" for r in caplog.records)


def test_salvar_levanta_erro_de_caminho(sem_pasta_do_usuario):
    with pytest.raises(caminhos.ErroCaminho):
        preferencias.salvar_preferencias(preferencias.Preferencias())
