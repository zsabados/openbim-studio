# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-A-C1: abas de vista e menu Vista > Plantas (cartão F2-V2D-A-C1, spec §4).
Contrato completo em docs/state/reports/F2-V2D/C1-api-oraculo.md. Hoje falha por ausência de `openbim_app.vistas_abas`.

API fixada:
  vistas_abas.AbasVistas(QWidget) (objectName "AbasVistas"): `barra: QTabBar` + `pilha: QStackedWidget`;
    __init__(viewport_3d, parent=None) põe viewport_3d na página/aba 0 "3D", fixa (sem botão de fechar);
    indice_3d() -> 0; indice_ativo() -> int; titulo_aba(i) -> str; aba_3d_ativa() -> bool; indice_da_vista(gid) -> int|None;
    abrir_planta(vista: dict) -> int: nova página QWidget vazia (sem layout/filhos), título `Planta: <nome>`, ativa;
      gid já aberto só ativa a existente (sem duplicar);
    fechar_aba(i) -> bool: i==0 ou inválido False (nada muda); planta remove e ativa vizinha/3D; True;
    fechar_plantas() -> None: sobra só a 3D; proxima_aba() -> int: ciclo; tabCloseRequested(0) não fecha a 3D;
    botão × da planta fecha; clique/ação ativa na barra e na pilha.
  MainWindow: `abas` é AbasVistas(self.viewport_3d, self), centralWidget() is abas; viewport_3d segue PainelViewport3D
    filho da pilha; `menu_plantas` (QMenu filho de Vista, título "Plantas") lista só vistas PLANTA de listar_vistas,
    texto = nome, trigger abre `abrir_planta`; `_atualizar_menu_plantas()` reconstrói (aboutToShow, ligar/fechar projeto);
    `abrir_planta(vista)` e `fechar_aba(i)` delegam; Ctrl+Tab ativa `proxima_aba()` mesmo com foco na página da planta;
    atalhos de fábrica WA/MM/ZE continuam chegando ao despachante/ `_acionar_comando` com planta na frente;
    abrir/fechar/ativar aba não altera histórico nem lateral; fechar projeto chama fechar_plantas e esvazia menu;
    importar main_window e vistas_abas em processo limpo não carrega obim_geometria nem planta2d; imports de topo limpos."""
import ast
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStackedWidget, QTabBar, QWidget

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar

APP = Path(__file__).resolve().parent.parent / "app" / "openbim_app"


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))


@pytest.fixture
def janela(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        with w.projeto.sessao.ler() as arq:
            vistas = [v for v in V.listar_vistas(arq) if v["tipo"] == "PLANTA"]
        assert [v["nome"] for v in vistas] == ["Planta Térreo", "Planta Cobertura"]
        w.show()
        QApplication.processEvents()
        yield w, vistas


def _estado_aba(a):
    return (a.barra.count(), a.pilha.count(), a.indice_ativo(), a.aba_3d_ativa())


def test_01_menu_plantas_estrutura_e_abrir_na_frente(janela):
    from openbim_app import vistas_abas as AB
    w, vistas = janela
    a = w.abas
    assert isinstance(a, AB.AbasVistas) and w.centralWidget() is a
    assert isinstance(a.barra, QTabBar) and isinstance(a.pilha, QStackedWidget)
    vista_menu = next(ac.menu() for ac in w.menuBar().actions() if ac.text().replace("&", "") == "Vista")
    assert w.menu_plantas.menuAction() in vista_menu.actions() and w.menu_plantas.title().replace("&", "") == "Plantas"
    assert _estado_aba(a) == (1, 1, 0, True) and a.indice_3d() == 0
    assert a.titulo_aba(0) == "3D" and a.barra.tabText(0) == "3D" and a.pilha.widget(0) is w.viewport_3d
    for lado in (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide):
        assert a.barra.tabButton(0, lado) is None
    w.menu_plantas.aboutToShow.emit()
    acoes = [x for x in w.menu_plantas.actions() if not x.isSeparator()]
    assert [x.text() for x in acoes] == [v["nome"] for v in vistas] == ["Planta Térreo", "Planta Cobertura"]
    assert all(x.isEnabled() for x in acoes)
    acoes[0].trigger()
    assert _estado_aba(a) == (2, 2, 1, False)
    titulo = "Planta: Planta Térreo"
    assert a.titulo_aba(1) == titulo and a.barra.tabText(1) == titulo
    page = a.pilha.widget(1)
    assert isinstance(page, QWidget) and page is not w.viewport_3d
    assert page.layout() is None and page.findChildren(QWidget) == []
    assert a.pilha.currentWidget() is page and a.pilha.currentIndex() == a.barra.currentIndex() == 1
    assert page.isVisible() and not w.viewport_3d.isVisible()
    assert a.indice_da_vista(vistas[0]["gid"]) == 1


def test_02_mesma_vista_nao_duplica_e_outra_abre(janela):
    w, vistas = janela
    a = w.abas
    w.menu_plantas.aboutToShow.emit()
    acao0 = next(x for x in w.menu_plantas.actions() if x.text() == vistas[0]["nome"])
    acao0.trigger()
    page = a.pilha.widget(1)
    acao0.trigger()
    assert _estado_aba(a) == (2, 2, 1, False) and a.pilha.widget(1) is page
    assert w.abrir_planta(vistas[0]) == 1 and _estado_aba(a) == (2, 2, 1, False)
    assert w.abrir_planta(vistas[1]) == 2 and _estado_aba(a) == (3, 3, 2, False)
    assert [a.titulo_aba(i) for i in range(3)] == ["3D", "Planta: Planta Térreo", "Planta: Planta Cobertura"]
    assert w.abrir_planta(vistas[0]) == 1 and _estado_aba(a) == (3, 3, 1, False)
    assert a.indice_da_vista(vistas[1]["gid"]) == 2 and a.indice_da_vista("nao-existe") is None


def test_03_ctrl_tab_ciclico_volta_ao_3d(janela):
    w, vistas = janela
    a = w.abas
    w.abrir_planta(vistas[0])
    page = a.pilha.currentWidget()
    assert _estado_aba(a) == (2, 2, 1, False)
    QTest.keyClick(page, Qt.Key_Tab, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert _estado_aba(a) == (2, 2, 0, True) and a.pilha.currentWidget() is w.viewport_3d
    assert w.viewport_3d.isVisible() and not page.isVisible()
    QTest.keyClick(w.viewport_3d, Qt.Key_Tab, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert _estado_aba(a) == (2, 2, 1, False) and a.pilha.currentWidget() is page


def test_04_botao_x_fecha_planta_e_3d_nao_fecha(janela):
    w, vistas = janela
    a = w.abas
    w.abrir_planta(vistas[0])
    w.abrir_planta(vistas[1])
    assert _estado_aba(a) == (3, 3, 2, False)
    assert w.fechar_aba(0) is False
    a.barra.tabCloseRequested.emit(0)
    QApplication.processEvents()
    assert _estado_aba(a) == (3, 3, 2, False) and a.titulo_aba(0) == "3D"
    botao = a.barra.tabButton(2, QTabBar.ButtonPosition.RightSide) or a.barra.tabButton(2, QTabBar.ButtonPosition.LeftSide)
    assert botao is not None
    botao.click()
    QApplication.processEvents()
    assert (a.barra.count(), a.pilha.count()) == (2, 2)
    assert [a.titulo_aba(i) for i in range(2)] == ["3D", "Planta: Planta Térreo"]
    assert a.pilha.currentWidget() is a.pilha.widget(a.indice_ativo())
    assert w.fechar_aba(1) is True
    assert _estado_aba(a) == (1, 1, 0, True) and a.pilha.widget(0) is w.viewport_3d
    assert w.fechar_aba(5) is False and w.fechar_aba(-1) is False and _estado_aba(a) == (1, 1, 0, True)


def test_05_fechar_projeto_so_3d_e_menu_vazio(janela):
    w, vistas = janela
    a = w.abas
    w.abrir_planta(vistas[0])
    w.abrir_planta(vistas[1])
    assert _estado_aba(a) == (3, 3, 2, False)
    w._fechar_projeto_atual()
    assert w.projeto is None
    assert _estado_aba(a) == (1, 1, 0, True) and a.pilha.widget(0) is w.viewport_3d and a.titulo_aba(0) == "3D"
    w.menu_plantas.aboutToShow.emit()
    assert [x for x in w.menu_plantas.actions() if not x.isSeparator()] == []
    assert w.fechar_aba(0) is False and _estado_aba(a) == (1, 1, 0, True)


def test_06_abrir_fechar_aba_nao_muda_historico(janela):
    w, vistas = janela
    pr, a = w.projeto, w.abas
    w.painel_modelo.sessao_pastas.criar("PastaAba")

    def foto():
        h = pr.historico
        return (h.pode_desfazer, h.pode_refazer, h.rotulo_desfazer, h.rotulo_refazer,
                len(h._lh), len(h._lf), h.revisao, bytes(pr.lateral.canonico()))

    antes = foto()
    assert antes[0] is True
    w.abrir_planta(vistas[0])
    w.abrir_planta(vistas[1])
    assert a.barra.count() == 3
    assert w.fechar_aba(2) is True and w.fechar_aba(1) is True
    w.abrir_planta(vistas[0])
    assert w.fechar_aba(1) is True and _estado_aba(a) == (1, 1, 0, True)
    assert foto() == antes


def test_07_atalhos_fabrica_com_aba_de_planta_na_frente(janela):
    w, vistas = janela
    w.abrir_planta(vistas[0])
    page = w.abas.pilha.currentWidget()
    w.despachante_atalhos.restaurar_fabrica()
    mapa = w.despachante_atalhos.mapa()
    assert (mapa.get("parede"), mapa.get("mover"), mapa.get("enquadrar_tudo")) == ("WA", "MM", "ZE")
    feitos = []
    w._iniciar_parede = lambda: (feitos.append("parede"), True)[1]
    w._iniciar_mover = lambda gs: feitos.append(("mover", tuple(gs))) or True
    w.viewport_3d.enquadrar_tudo = lambda: feitos.append("enquadrar_tudo")

    def teclar(*teclas):
        feitos.clear()
        for t in teclas:
            QTest.keyClick(page, Qt.Key(ord(t)))
        QApplication.processEvents()
        return list(feitos)

    assert teclar("Z", "E") == ["enquadrar_tudo"]
    assert teclar("W", "A") == ["parede"]
    assert teclar("M", "M") == [("mover", tuple(w.viewport_3d.guids_selecionados()))]
    assert w.abas.indice_ativo() == 1


def test_08_import_tardio_sem_geometria_nem_planta2d():
    for nome in ("main_window.py", "vistas_abas.py"):
        caminho = APP / nome
        assert caminho.is_file(), f"módulo ausente: {nome}"
        topo = [n for n in ast.parse(caminho.read_text(encoding="utf-8")).body if isinstance(n, (ast.Import, ast.ImportFrom))]
        assert not [n for n in topo if "planta2d" in ast.dump(n) or "obim_geometria" in ast.dump(n)], nome
    script = """
import sys
sys.path.insert(0, sys.argv[1])
import openbim_app.main_window
import openbim_app.vistas_abas
ruins = [m for m in sys.modules if m in ("obim_geometria", "planta2d", "openbim_app.planta2d")
         or m.startswith(("obim_geometria.", "planta2d.", "openbim_app.planta2d."))]
sys.exit(1 if ruins else 0)
"""
    r = subprocess.run([sys.executable, "-I", "-c", script, str(APP.parent)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-400:]
