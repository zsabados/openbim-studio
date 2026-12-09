# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S08-C6a parte A: menu Abrir projeto, drop .obim, abertura em thread, 1o desenho 3D, geracao e erros.

API nova minima esperada (spec secoes 2, 3, 4 e 6):
- `MainWindow.abrir_projeto_ui(caminho)` (spec secao 6): abre .ifc ou .obim em thread fora da UI.
- `MainWindow.projeto` (atributo ou property): instancia atual de `autosave.Projeto | None`.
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
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from openbim_app import autosave as A, diario as D, main_window as mw_mod
from openbim_app.camera_3d import EstadoCamera
from openbim_app.main_window import MainWindow, _ifc_paths
from openbim_app.trava import ProjetoJaAberto, TravaProjeto
from openbim_app.viewport.viewport_qrhi.carregador import ResumoCarga
from test_f1_s08_c5_oraculo_a import _app, _criar_ifc
from test_main_window import _mime, _titles


def _criar_ifc_com_parede(pasta: Path, nome: str = "Casa.ifc", guid_parede: str | None = None) -> tuple[Path, dict, str]:
    pasta.mkdir(parents=True, exist_ok=True)
    ifc = ifcopenshell.file(schema="IFC4")
    gid_proj = ifcopenshell.guid.new()
    proj = ifc.create_entity("IfcProject", GlobalId=gid_proj, Name=Path(nome).stem)
    site = ifc.create_entity("IfcSite", GlobalId=ifcopenshell.guid.new(), Name="Terreno")
    bldg = ifc.create_entity("IfcBuilding", GlobalId=ifcopenshell.guid.new(), Name="Edificio")
    storey = ifc.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="Terreo")
    g_wall = guid_parede or ifcopenshell.guid.new()
    wall = ifc.create_entity("IfcWall", GlobalId=g_wall, Name="Parede 1")
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=proj, RelatedObjects=[site])
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=site, RelatedObjects=[bldg])
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=bldg, RelatedObjects=[storey])
    ifc.create_entity(
        "IfcRelContainedInSpatialStructure",
        GlobalId=ifcopenshell.guid.new(),
        RelatingStructure=storey,
        RelatedElements=[wall],
    )
    destino = pasta / nome
    ifc.write(str(destino))
    bruto = destino.read_bytes()
    meta = {
        "ifc_name": nome,
        "ifc_sha256": hashlib.sha256(bruto).hexdigest(),
        "ifc_size": len(bruto),
        "ifc_project_globalid": gid_proj,
    }
    return destino, meta, g_wall


def _aguardar(condicao, timeout: float = 3.0) -> bool:
    app = _app()
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        app.processEvents()
        if condicao():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(condicao())


def _patch_abrir_projeto(monkeypatch, fake) -> None:
    monkeypatch.setattr(A, "abrir_projeto", fake)
    if hasattr(mw_mod, "abrir_projeto"):
        monkeypatch.setattr(mw_mod, "abrir_projeto", fake)


@contextmanager
def _responder_dialogo(escolher_botao):
    """Observa QMessageBox top-level visiveis e clica no botao retornado por `escolher_botao(box)`."""
    vistos: list[dict] = []
    respondidos: set[int] = set()

    def _varrer():
        for w in list(QApplication.topLevelWidgets()):
            if isinstance(w, QMessageBox) and w.isVisible() and id(w) not in respondidos:
                botoes = list(w.buttons())
                info = {
                    "titulo": w.windowTitle(),
                    "texto": w.text(),
                    "detalhe": w.informativeText(),
                    "botoes": [b.text() for b in botoes],
                }
                vistos.append(info)
                alvo = escolher_botao(w, botoes)
                if alvo is not None:
                    respondidos.add(id(w))
                    alvo.click()

    timer = QTimer()
    timer.setInterval(15)
    timer.timeout.connect(_varrer)
    timer.start()
    try:
        yield vistos
    finally:
        timer.stop()


def _botao_contendo(botoes, *trechos: str):
    for trecho in trechos:
        alvo = trecho.casefold()
        for b in botoes:
            if alvo in b.text().replace("&", "").casefold():
                return b
    return None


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
        w.close()
        _app().processEvents()


def test_01_menu_arquivo_abrir_projeto_e_filtro_seletor(tmp_path, monkeypatch):
    # Spec §2: Ctrl+O renomeia "Abrir IFC..." para "Abrir projeto..." e seletor aceita *.ifc e *.obim.
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        menus = {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions()}
        assert "Abrir projeto…" in _titles(menus["Arquivo"])
        assert w.action_open.text() == "Abrir projeto…"
        assert w.action_open.shortcut() == QKeySequence(QKeySequence.StandardKey.Open)

        capturado: list[tuple] = []

        def fake_dialog(parent, caption, dir_, filtro):
            capturado.append((caption, filtro))
            return ("", "")

        monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_dialog)
        w._choose_and_open()
        assert len(capturado) == 1
        filtro = capturado[0][1].casefold()
        assert "*.ifc" in filtro and "*.obim" in filtro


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
        enter = QDragEnterEvent(
            QPoint(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        )
        w.dragEnterEvent(enter)
        assert enter.isAccepted()

        drop = QDropEvent(
            QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        )
        w.dropEvent(drop)
        assert drop.isAccepted()
        assert abertos == [str(tmp_path / "Casa.obim")]


def test_03_abertura_em_thread_nao_trava_ui(tmp_path, monkeypatch):
    # Spec §4, §6: abrir_projeto roda fora da thread da UI; loop de eventos continua respondendo enquanto bloqueia.
    casa, _ = _criar_ifc(tmp_path / "obra")
    entrou = threading.Event()
    liberar = threading.Event()
    thread_chamada: list[threading.Thread] = []
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        thread_chamada.append(threading.current_thread())
        entrou.set()
        liberar.wait(timeout=5.0)
        return real_abrir(*args, **kwargs)

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui"), "MainWindow deve expor abrir_projeto_ui (spec §6)"
        _patch_abrir_projeto(monkeypatch, fake_abrir)

        w.abrir_projeto_ui(str(casa))
        assert _aguardar(entrou.is_set, timeout=2.0), "abrir_projeto nao iniciou em thread"
        assert thread_chamada and thread_chamada[0] is not threading.main_thread()

        # Enquanto abrir_projeto esta bloqueado, a UI processa timers normalmente (nao travou)
        tick = []
        QTimer.singleShot(20, lambda: tick.append(True))
        assert _aguardar(lambda: bool(tick), timeout=1.0), "loop de eventos da UI ficou travado"

        liberar.set()
        assert _aguardar(lambda: getattr(w, "projeto", None) is not None, timeout=3.0)


def test_04_primeiro_desenho_3d_nao_espera_abrir_projeto_nem_recuperacao(tmp_path, monkeypatch):
    # Spec §4: primeiro desenho 3D inicia antes de abrir_projeto/recuperacao e aplica estado do .obim ao chegar.
    casa, _, guid_wall = _criar_ifc_com_parede(tmp_path / "obra")
    base = tmp_path / "rec"
    # Prepara .obim com elemento oculto, corte ativo e camera salva
    pr_prep = A.abrir_projeto(casa, perguntar=lambda _m: False, pasta_base=base)
    try:
        with pr_prep.sessao.escrever() as esc, pr_prep.historico.transacao(esc) as t:
            t.lado.criar("visibilidade", f"elem_{guid_wall.replace('$', '-')}", {"versao": 1, "guid": guid_wall, "oculto": True})
            t.lado.criar(
                "corte",
                "atual",
                {"versao": 1, "ativo": True, "modo": "caixa", "caixa": {"min": [0.0, 0.0, 0.0], "max": [4.0, 4.0, 4.0]}, "plano": None},
            )
            t.lado.criar("camera", "atual", {"versao": 1, "alvo": [1.0, 2.0, 3.0], "distancia": 12.0, "azimute": 30.0, "elevacao": 25.0, "fov": 45.0})
        pr_prep.autosave.gravar_normal_somente_obim()
    finally:
        pr_prep.diario.fechar()
        pr_prep.trava.soltar()
        pr_prep.historico.encerrar()

    ordem: list[str] = []
    entrou = threading.Event()
    liberar = threading.Event()
    real_abrir = A.abrir_projeto

    def fake_abrir(*args, **kwargs):
        ordem.append("abrir_projeto_inicio")
        entrou.set()
        liberar.wait(timeout=5.0)
        res = real_abrir(*args, **kwargs)
        ordem.append("abrir_projeto_fim")
        return res

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        _patch_abrir_projeto(monkeypatch, fake_abrir)
        orig_vp_abrir = w.viewport_3d.abrir_ifc

        def spy_vp_abrir(caminho, resumo=""):
            ordem.append("viewport_abrir_ifc")
            orig_vp_abrir(caminho, resumo=resumo)

        monkeypatch.setattr(w.viewport_3d, "abrir_ifc", spy_vp_abrir)
        w.abrir_projeto_ui(str(casa))

        assert _aguardar(lambda: "viewport_abrir_ifc" in ordem and entrou.is_set(), timeout=2.0)
        assert "abrir_projeto_fim" not in ordem, "viewport esperou abrir_projeto terminar"

        # Simula 1o desenho 3D concluido com caixa da parede, depois libera abrir_projeto
        w.viewport_3d._caixas[guid_wall] = ([0.0, 0.0, 0.0], [2.0, 2.0, 2.0])
        w.viewport_3d.carga_terminou.emit(ResumoCarga(estado="concluido", erro=None))
        liberar.set()

        assert _aguardar(
            lambda: getattr(w, "projeto", None) is not None
            and w.controle_visibilidade.vis is not None
            and guid_wall in w.controle_visibilidade.vis.ocultos(),
            timeout=3.0,
        )
        assert w.viewport_3d.estado_corte_completo()["ativo"] is True
        cam: EstadoCamera = w.viewport_3d.estado_camera()
        assert cam.distancia == pytest.approx(12.0, abs=1e-4)


def test_05_troca_de_projeto_descarta_geracao_velha_e_solta_trava(tmp_path, monkeypatch):
    # Spec §4: abrir A (lento) e depois B (rapido) descarta resultado tardio de A, mantendo B e soltando trava/diario de A.
    casa_a, meta_a = _criar_ifc(tmp_path / "obra_a", "A.ifc")
    casa_b, meta_b = _criar_ifc(tmp_path / "obra_b", "B.ifc")
    base = tmp_path / "rec"
    pasta_a = D.pasta_projeto(D.chave_local(casa_a, meta_a["ifc_project_globalid"]), pasta_base=base)
    pasta_b = D.pasta_projeto(D.chave_local(casa_b, meta_b["ifc_project_globalid"]), pasta_base=base)

    a_iniciou = threading.Event()
    liberar_a = threading.Event()
    a_terminou = threading.Event()
    real_abrir = A.abrir_projeto

    def fake_abrir(ifc_caminho, *args, **kwargs):
        if Path(ifc_caminho).resolve() == casa_a.resolve():
            a_iniciou.set()
            liberar_a.wait(timeout=5.0)
            try:
                return real_abrir(ifc_caminho, *args, **kwargs)
            finally:
                a_terminou.set()
        return real_abrir(ifc_caminho, *args, **kwargs)

    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        assert hasattr(w, "abrir_projeto_ui")
        _patch_abrir_projeto(monkeypatch, fake_abrir)

        w.abrir_projeto_ui(str(casa_a))
        assert _aguardar(a_iniciou.is_set, timeout=2.0)

        w.abrir_projeto_ui(str(casa_b))
        assert _aguardar(
            lambda: getattr(w, "projeto", None) is not None and Path(w.projeto.caminho).resolve() == casa_b.resolve(),
            timeout=3.0,
        )

        # Libera A atrasado: deve ser descartado sem trocar B e com trava/diario de A fechados
        liberar_a.set()
        assert _aguardar(a_terminou.is_set, timeout=3.0)
        _aguardar(lambda: False, timeout=0.15)

        assert Path(w.projeto.caminho).resolve() == casa_b.resolve()
        # Trava de A deve estar livre; trava de B deve continuar ocupada
        trava_a = TravaProjeto.adquirir(pasta_a, ifc_caminho=casa_a)
        trava_a.soltar()
        with pytest.raises(ProjetoJaAberto):
            TravaProjeto.adquirir(pasta_b, ifc_caminho=casa_b)
