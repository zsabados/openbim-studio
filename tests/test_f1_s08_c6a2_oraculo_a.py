# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a2 parte A: menu Abrir projeto, drop .obim, thread, 1o desenho 3D (2 ordens).

Contrato dos falsos (M11):
- Os testes que interceptam a abertura chamam `_patch_abrir_projeto`: a tela deve chamar
  `autosave.abrir_projeto` via atributo do modulo (`A.abrir_projeto`) ou pelo nome
  importado em `openbim_app.main_window`.

API nova minima esperada (spec secoes 2, 3, 4 e 6):
- `MainWindow.abrir_projeto_ui(caminho)`: abre .ifc ou .obim em thread fora da UI.
- `MainWindow.projeto`: instancia atual de `autosave.Projeto | None`.
"""
from __future__ import annotations

import hashlib
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import ifcopenshell
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from openbim_app import autosave as A, estado_projeto as ep, main_window as mw_mod
from openbim_app.camera_3d import EstadoCamera
from openbim_app.lateral import Lateral
from openbim_app.main_window import MainWindow, _ifc_paths
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c5_oraculo_a import _app
from test_main_window import _mime, _titles


_PROP_DIALOGO_RESPONDIDO = "_obim_dialogo_respondido"


@contextmanager
def _responder_dialogo(escolher_botao, *, timeout_ms: int = 5000):
    """Observa QMessageBox top-level na thread UI e clica no botao retornado (ou envia Esc se 'ESC')."""
    vistos: list[dict] = []
    timeout_erros: list[str] = []
    thread_ui = _app().thread()

    def _caixas_visiveis() -> list[QMessageBox]:
        return [w for w in list(QApplication.topLevelWidgets()) if isinstance(w, QMessageBox) and w.isVisible()]

    def _estourar_seguranca():
        abertas = _caixas_visiveis()
        if not abertas:
            return
        desc = "; ".join(f"{w.windowTitle()!r} botoes={[b.text() for b in w.buttons()]}" for w in abertas)
        timeout_erros.append(desc)
        for w in abertas:
            w.done(0)
            w.close()

    guarda = QTimer()
    guarda.setSingleShot(True)
    guarda.timeout.connect(_estourar_seguranca)

    def _varrer():
        abertas = _caixas_visiveis()
        if abertas:
            if not guarda.isActive():
                guarda.start(timeout_ms)
        elif guarda.isActive():
            guarda.stop()
        for w in abertas:
            if not w.property(_PROP_DIALOGO_RESPONDIDO):
                botoes = list(w.buttons())
                info = {
                    "titulo": w.windowTitle(),
                    "texto": w.text(),
                    "detalhe": w.informativeText(),
                    "botoes": [b.text() for b in botoes],
                    "na_thread_ui": w.thread() is thread_ui,
                }
                vistos.append(info)
                alvo = escolher_botao(w, botoes)
                if alvo == "ESC":
                    w.setProperty(_PROP_DIALOGO_RESPONDIDO, True)
                    QTest.keyClick(w, Qt.Key.Key_Escape)
                elif alvo is not None:
                    w.setProperty(_PROP_DIALOGO_RESPONDIDO, True)
                    alvo.click()

    timer = QTimer()
    timer.setInterval(15)
    timer.timeout.connect(_varrer)
    timer.start()
    try:
        yield vistos
    finally:
        timer.stop()
        guarda.stop()
    if timeout_erros:
        pytest.fail(f"_responder_dialogo: dialogo nao fechou em {timeout_ms / 1000:.1f}s ({timeout_erros[0]})")


def _botao_contendo(botoes, *trechos: str):
    for trecho in trechos:
        alvo = trecho.casefold()
        for b in botoes:
            if alvo in b.text().replace("&", "").casefold():
                return b
    return None


@contextmanager
def _descartar_ao_fechar():
    """Responde 'Descartar' em QMessageBox de fechamento com alteracoes pendentes."""
    with _responder_dialogo(lambda _b, btns: _botao_contendo(btns, "descartar", "discard")) as vistos:
        yield vistos


@contextmanager
def _janela_isolada(tmp_path: Path, monkeypatch, *, desativar_adaptador: bool = True):
    _app()
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    w = MainWindow()
    w.preferencias.modo_mouse = "A"
    aberturas_3d: list[str] = []
    if desativar_adaptador:
        monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", lambda cam: aberturas_3d.append(str(cam)))
    try:
        yield w, aberturas_3d
    finally:
        with _descartar_ao_fechar():
            w.close()
            _app().processEvents()


def test_01_menu_arquivo_abrir_projeto_e_filtro_seletor(tmp_path, monkeypatch):
    # Spec §2 + M1: Ctrl+O abre "Abrir projeto...", aceita *.ifc/*.obim e envia escolha para abrir_projeto_ui.
    obim_escolhido = str(tmp_path / "Casa.obim")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui"), "MainWindow deve expor abrir_projeto_ui (spec §6)"
        menus = {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions()}
        assert "Abrir projeto…" in _titles(menus["Arquivo"])
        assert w.action_open.text() == "Abrir projeto…"
        assert w.action_open.shortcut() == QKeySequence(QKeySequence.StandardKey.Open)

        capturado: list[str] = []
        respostas = iter([("", ""), (obim_escolhido, "*.obim")])

        def fake_dialog(*args, **kwargs):
            filtro = args[3] if len(args) > 3 else kwargs.get("filter", "")
            capturado.append(str(filtro))
            return next(respostas)

        abertos: list[str] = []
        monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_dialog)
        monkeypatch.setattr(w, "abrir_projeto_ui", lambda p: abertos.append(str(p)))

        w._choose_and_open()
        assert len(capturado) == 1
        assert "*.ifc" in capturado[0].casefold() and "*.obim" in capturado[0].casefold()
        assert abertos == []

        w._choose_and_open()
        assert abertos == [obim_escolhido]


def test_02_arrastar_soltar_aceita_obim(tmp_path, monkeypatch):
    # Spec §2: _ifc_paths, dragEnterEvent e dropEvent aceitam .obim (e .ifc) e rejeitam outros formatos.
    assert _ifc_paths(_mime("/tmp/Casa.obim")) == ["/tmp/Casa.obim"]
    assert _ifc_paths(_mime("/tmp/CASA.OBIM")) == ["/tmp/CASA.OBIM"]
    assert _ifc_paths(_mime("/tmp/Casa.ifc")) == ["/tmp/Casa.ifc"]
    assert _ifc_paths(_mime("/tmp/foto.png")) == []

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        abertos: list[str] = []
        assert hasattr(w, "abrir_projeto_ui"), "MainWindow deve expor abrir_projeto_ui (spec §6)"
        monkeypatch.setattr(w, "abrir_projeto_ui", lambda p: abertos.append(str(p)))

        mime = _mime(str(tmp_path / "Casa.obim"))
        enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        w.dragEnterEvent(enter)
        assert enter.isAccepted()
        drop = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        w.dropEvent(drop)
        assert drop.isAccepted() and abertos == [str(tmp_path / "Casa.obim")]
