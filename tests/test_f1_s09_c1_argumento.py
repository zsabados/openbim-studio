# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testes do cartao F1-S09-C1: abrir arquivo passado por argumento."""
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from openbim_app import registro
from openbim_app.main import _extrair_arquivo_argumento, main
from openbim_app.main_window import MainWindow


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _rodar_main(monkeypatch, qapp, argv, *, apos_abrir=None):
    eventos = []
    janelas = []
    orig_init = MainWindow.__init__
    orig_show = MainWindow.show

    def init_spy(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        self.show_error_dialogs = False
        janelas.append(self)

    def show_spy(self):
        eventos.append("show")
        orig_show(self)
        QTimer.singleShot(50, self.close)

    monkeypatch.setenv("OPENBIM_SEM_DIALOGO", "1")
    monkeypatch.setattr(MainWindow, "__init__", init_spy)
    monkeypatch.setattr(MainWindow, "show", show_spy)
    if apos_abrir is not None:
        monkeypatch.setattr(
            MainWindow,
            "abrir_projeto_ui",
            lambda self, caminho: (eventos.append(("abrir", Path(caminho))), apos_abrir(self)),
        )
    try:
        rc = main(argv)
    finally:
        for w in janelas:
            w.close()
        qapp.processEvents()
        registro.parar()
    return rc, eventos, janelas[-1] if janelas else None


def test_sem_argumento_nao_abre_arquivo(qapp, monkeypatch):
    chamadas = []
    monkeypatch.setattr(MainWindow, "abrir_argumento", lambda self, c: chamadas.append(c))
    rc, eventos, _ = _rodar_main(monkeypatch, qapp, ["openbim"])
    assert rc == 0
    assert "show" in eventos
    assert chamadas == []


def test_opcoes_existentes_continuam_funcionando(qapp, capsys, monkeypatch):
    monkeypatch.setenv("OBIM_VISIB_NATIVO", "0")
    try:
        assert main(["openbim", "--selftest"]) == 0
        assert "OK" in capsys.readouterr().out
        with pytest.raises(RuntimeError, match="falha provocada"):
            main(["openbim", "--selftest-falha"])
    finally:
        with capsys.disabled():
            registro.parar()


@pytest.mark.parametrize("nome", ["Casa João.ifc", "Casa João.obim"])
def test_argumento_ifc_e_obim_com_espaco_e_acento(qapp, tmp_path, monkeypatch, nome):
    pasta = tmp_path / "Projeto Açúcar & Café"
    pasta.mkdir()
    arq = pasta / nome
    arq.write_text("conteudo", encoding="utf-8")

    rc, eventos, _ = _rodar_main(
        monkeypatch, qapp, ["openbim", str(arq)], apos_abrir=lambda w: w.close()
    )
    assert rc == 0
    assert eventos == ["show", ("abrir", arq)]


def test_argumento_inexistente_mostra_mensagem_e_continua_aberto(qapp, tmp_path, monkeypatch):
    arq = tmp_path / "nao_existe.ifc"
    chamadas = []
    monkeypatch.setattr(MainWindow, "abrir_projeto_ui", lambda self, c: chamadas.append(c))
    rc, eventos, win = _rodar_main(monkeypatch, qapp, ["openbim", str(arq)])
    assert rc == 0
    assert "show" in eventos
    assert chamadas == []
    assert "nao_existe.ifc" in win.last_error
    assert "nao_existe.ifc" in win.statusBar().currentMessage()


def test_argumento_extensao_errada_mostra_mensagem_e_continua_aberto(qapp, tmp_path, monkeypatch):
    arq = tmp_path / "foto.png"
    arq.write_bytes(b"png")
    chamadas = []
    monkeypatch.setattr(MainWindow, "abrir_projeto_ui", lambda self, c: chamadas.append(c))
    rc, eventos, win = _rodar_main(monkeypatch, qapp, ["openbim", str(arq)])
    assert rc == 0
    assert "show" in eventos
    assert chamadas == []
    assert "foto.png" in win.last_error
    assert "foto.png" in win.statusBar().currentMessage()


def test_extrair_arquivo_argumento_ignora_flags():
    assert _extrair_arquivo_argumento(["openbim", "--selftest"]) is None
    assert _extrair_arquivo_argumento(["openbim", "-platform", "offscreen", "a.ifc"]) == "a.ifc"
    assert _extrair_arquivo_argumento(["openbim", "-session", "abc123"]) is None
    assert _extrair_arquivo_argumento(["openbim", "--", "-estranho.ifc"]) == "-estranho.ifc"
