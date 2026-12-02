# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N4d: sem pasta do usuario, as preferencias nao podem derrubar a abertura (instalador Windows)."""
import logging
from pathlib import Path

import pytest
import shiboken6
from PySide6.QtCore import QEvent

from openbim_app import caminhos, preferencias
from openbim_app.localidade import criar_aplicacao
from openbim_app.main_window import MainWindow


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
    with caplog.at_level(logging.WARNING, logger="openbim"):
        assert preferencias.carregar_preferencias() == preferencias.Preferencias()
    assert any(
        r.name == "openbim" and r.levelno == logging.WARNING and "Preferencias ilegiveis" in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.parametrize("plataforma", ["win32", "linux", "darwin"])
def test_salvar_levanta_erro_de_caminho(sem_pasta_do_usuario, monkeypatch, plataforma):
    monkeypatch.setattr(caminhos.sys, "platform", plataforma)
    with pytest.raises(caminhos.ErroCaminho):
        preferencias.salvar_preferencias(preferencias.Preferencias())


def test_normalizar_e_garantir_levantam_erro_de_caminho(tmp_path, monkeypatch):
    assert caminhos._normalizar(str(tmp_path)) == tmp_path.resolve()
    pasta = tmp_path / "nova" / "sub"
    assert caminhos.garantir(pasta) == pasta and pasta.is_dir()

    arq = tmp_path / "arquivo"
    arq.write_text("x", encoding="utf-8")
    with pytest.raises(caminhos.ErroCaminho):
        caminhos.garantir(arq)

    def sem_home(self):
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "expanduser", sem_home)
    with pytest.raises(caminhos.ErroCaminho):
        caminhos._normalizar("~/cfg")


@pytest.mark.parametrize("plataforma", ["win32", "linux", "darwin"])
def test_main_window_abre_e_salva_sem_pasta_do_usuario(sem_pasta_do_usuario, monkeypatch, caplog, plataforma):
    monkeypatch.setattr(caminhos.sys, "platform", plataforma)
    app = criar_aplicacao([])
    w = MainWindow()
    w.show_error_dialogs = False
    avisos = []
    w.viewport_3d.aviso_estado.connect(lambda txt, ms: avisos.append((txt, ms)))
    try:
        assert w.preferencias == preferencias.Preferencias()
        with caplog.at_level(logging.WARNING, logger="openbim"):
            w._modo_escolhido("B")
        assert w.preferencias.modo_mouse == "B" and w._prefs_sujas is True
        assert len(avisos) == 1 and avisos[0][1] == 4000
        assert any(
            r.name == "openbim"
            and r.levelno == logging.WARNING
            and "Nao foi possivel salvar as preferencias" in r.getMessage()
            for r in caplog.records
        )
    finally:
        w.viewport_3d.fechar()
        w.close()
        shiboken6.delete(w)
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
