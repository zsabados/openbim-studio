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
import os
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
from test_f1_s08_c5_oraculo_a import _app, _criar_ifc
from test_main_window import _mime, _titles


def _criar_ifc_com_parede(pasta: Path, nome: str = "Casa.ifc", guid_parede: str | None = None) -> tuple[Path, dict, str]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc, gid_proj = ifcopenshell.file(schema="IFC4"), ifcopenshell.guid.new()
    proj = ifc.create_entity("IfcProject", GlobalId=gid_proj, Name=Path(nome).stem)
    site = ifc.create_entity("IfcSite", GlobalId=ifcopenshell.guid.new(), Name="Terreno")
    bldg = ifc.create_entity("IfcBuilding", GlobalId=ifcopenshell.guid.new(), Name="Edificio")
    storey = ifc.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="Terreo")
    g_wall = guid_parede or ifcopenshell.guid.new()
    wall = ifc.create_entity("IfcWall", GlobalId=g_wall, Name="Parede 1")
    for pai, filho in ((proj, site), (site, bldg), (bldg, storey)):
        ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=pai, RelatedObjects=[filho])
    ifc.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatingStructure=storey, RelatedElements=[wall])
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    meta = {"ifc_name": nome, "ifc_sha256": hashlib.sha256(bruto).hexdigest(), "ifc_size": len(bruto), "ifc_project_globalid": gid_proj}
    return destino, meta, g_wall


def _aguardar(condicao, timeout: float = 10.0) -> bool:
    app = _app()
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        app.processEvents()
        if condicao():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(condicao())


def _esperar_fechamento(w, timeout: float = 10.0) -> None:
    assert _aguardar(lambda: not w.abertura_em_curso(), timeout=timeout), "abertura nao fechou (S10 D2)"


def _patch_abrir_projeto(monkeypatch, fake) -> None:
    monkeypatch.setattr(A, "abrir_projeto", fake)
    if hasattr(mw_mod, "abrir_projeto"):
        monkeypatch.setattr(mw_mod, "abrir_projeto", fake)


def _preparar_estado_3d(casa: Path, base: Path, guid_wall: str) -> None:
    estado = ep.EstadoProjeto(
        visibilidade={"versao": 1, "ocultos": [guid_wall], "categorias_ocultas": [], "isolados": None, "transparentes": {}},
        corte={"versao": 1, "ativo": True, "modo": "caixa", "caixa": {"min": [0.0, 0.0, 0.0], "max": [4.0, 4.0, 4.0]}, "plano": None},
        camera={"versao": 1, "alvo": [1.0, 2.0, 3.0], "distancia": 12.0, "azimute": 30.0, "elevacao": 25.0, "fov": 45.0},
        preferencias=None,
    )
    lat_ref = ep.gravar_estado_no_lateral(Lateral(), estado)
    pr_prep = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr_prep.sessao.escrever() as esc, pr_prep.historico.transacao(esc, desfazivel=False) as t:
            for col in lat_ref.colecoes():
                for ident in lat_ref.ids(col):
                    t.lado.criar(col, ident, lat_ref.obter(col, ident))
        pr_prep.autosave.gravar_normal_somente_obim()
    finally:
        pr_prep.diario.fechar()
        pr_prep.trava.soltar()
        pr_prep.historico.encerrar()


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
def _janela_isolada(tmp_path: Path, monkeypatch, *, desativar_adaptador: bool = True, concluir_3d: bool = True):
    _app()
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    w = MainWindow()
    w.preferencias.modo_mouse = "A"
    aberturas_3d: list[str] = []
    if desativar_adaptador:
        def _abrir_falso(cam, **_):
            aberturas_3d.append(str(cam))
            if concluir_3d:
                # S08: 3D falso termina na hora, para a abertura da S10 fechar (D2).
                QTimer.singleShot(0, lambda: w.viewport_3d.carga_terminou.emit(ResumoCarga("concluido", None)))

        monkeypatch.setattr(w.viewport_3d._adaptador, "abrir", _abrir_falso)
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
    assert _ifc_paths(_mime("/tmp/Casa.obim")) == [os.path.normpath("/tmp/Casa.obim")]
    assert _ifc_paths(_mime("/tmp/CASA.OBIM")) == [os.path.normpath("/tmp/CASA.OBIM")]
    assert _ifc_paths(_mime("/tmp/Casa.ifc")) == [os.path.normpath("/tmp/Casa.ifc")]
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
        assert drop.isAccepted() and abertos == [os.path.normpath(str(tmp_path / "Casa.obim"))]


def test_03_abertura_em_thread_nao_trava_ui(tmp_path, monkeypatch):
    # Spec §4, §6: abrir_projeto roda fora da thread da UI; loop de eventos continua respondendo enquanto bloqueia.
    casa, _ = _criar_ifc(tmp_path / "obra")
    entrou, liberar = threading.Event(), threading.Event()
    thread_chamada: list[threading.Thread] = []
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        thread_chamada.append(threading.current_thread())
        entrou.set()
        liberar.wait(timeout=10.0)
        return real_abrir(*args, **kwargs)

    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            assert hasattr(w, "abrir_projeto_ui")
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(entrou.is_set, timeout=10.0), "abrir_projeto nao iniciou em thread"
            assert thread_chamada and thread_chamada[0] is not threading.main_thread()

            tick: list[bool] = []
            QTimer.singleShot(20, lambda: tick.append(True))
            assert _aguardar(lambda: bool(tick), timeout=5.0), "loop de eventos da UI ficou travado"

            liberar.set()
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=10.0)
    finally:
        liberar.set()


def test_04_primeiro_desenho_3d_nao_espera_abrir_projeto_nem_recuperacao(tmp_path, monkeypatch):
    # Spec §4 (ordem 1): carga 3D inicia e conclui antes de abrir_projeto; estado do .obim e aplicado ao chegar.
    casa, _, guid_wall = _criar_ifc_com_parede(tmp_path / "obra")
    _preparar_estado_3d(casa, tmp_path / "rec", guid_wall)

    ordem: list[str] = []
    entrou, liberar = threading.Event(), threading.Event()
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        ordem.append("abrir_projeto_inicio")
        entrou.set()
        liberar.wait(timeout=10.0)
        res = real_abrir(*args, **kwargs)
        ordem.append("abrir_projeto_fim")
        return res

    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            assert hasattr(w, "abrir_projeto_ui")
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            orig_vp_abrir = w.viewport_3d.abrir_ifc
            monkeypatch.setattr(w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (ordem.append("viewport_abrir_ifc"), orig_vp_abrir(cam, resumo=resumo)))
            w.abrir_projeto_ui(str(casa))
            assert _aguardar(lambda: "viewport_abrir_ifc" in ordem and entrou.is_set(), timeout=10.0)
            assert "abrir_projeto_fim" not in ordem, "viewport esperou abrir_projeto terminar"

            w.viewport_3d._caixas[guid_wall] = ([0.0, 0.0, 0.0], [2.0, 2.0, 2.0])
            w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))
            liberar.set()

            assert _aguardar(
                lambda: getattr(w, "projeto", None) is not None and w.controle_visibilidade.vis is not None and guid_wall in w.controle_visibilidade.vis.ocultos(),
                timeout=10.0,
            )
            assert w.viewport_3d.estado_corte_completo()["ativo"] is True
            cam: EstadoCamera = w.viewport_3d.estado_camera()
            assert cam.distancia == pytest.approx(12.0, abs=1e-4)
    finally:
        liberar.set()


def test_04b_estado_3d_aplicado_quando_abrir_projeto_termina_antes_da_carga(tmp_path, monkeypatch):
    # M3 (ordem 2): abrir_projeto termina ANTES da carga 3D; ao emitir carga_terminou, aplica oculto, corte e camera.
    casa, _, guid_wall = _criar_ifc_com_parede(tmp_path / "obra")
    _preparar_estado_3d(casa, tmp_path / "rec", guid_wall)

    vp_chamado = threading.Event()
    liberar = threading.Event()
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        liberar.wait(timeout=10.0)
        return real_abrir(*args, **kwargs)

    try:
        with _janela_isolada(tmp_path, monkeypatch) as (w, _):
            assert hasattr(w, "abrir_projeto_ui")
            _patch_abrir_projeto(monkeypatch, fake_abrir)
            orig_vp_abrir = w.viewport_3d.abrir_ifc
            monkeypatch.setattr(w.viewport_3d, "abrir_ifc", lambda cam, resumo="": (vp_chamado.set(), orig_vp_abrir(cam, resumo=resumo)))
            w.abrir_projeto_ui(str(casa))
            liberar.set()
            assert _aguardar(lambda: getattr(w, "projeto", None) is not None and vp_chamado.is_set(), timeout=10.0)

            w.viewport_3d._caixas[guid_wall] = ([0.0, 0.0, 0.0], [2.0, 2.0, 2.0])
            w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))

            assert _aguardar(
                lambda: w.controle_visibilidade.vis is not None and guid_wall in w.controle_visibilidade.vis.ocultos(),
                timeout=10.0,
            )
            assert w.viewport_3d.estado_corte_completo()["ativo"] is True
            assert w.viewport_3d.estado_camera().distancia == pytest.approx(12.0, abs=1e-4)
    finally:
        liberar.set()
