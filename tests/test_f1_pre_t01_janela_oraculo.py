# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-PRE-T01 parte A: regressao basica da MainWindow em offscreen.

Mutantes cobertos:
- M1 (widget central removido): morto pelos testes de layout, escala e 50 resizes.
- M2 (barra de status escondida): morto pelos mesmos testes de invariantes.
- M3 (closeEvent levanta na segunda chamada): morto por test_fechar_duas_vezes_nao_levanta.
- M4 (restaurar nao volta ao tamanho anterior): morto por
  test_maximizar_e_restaurar_volta_ao_tamanho_anterior e
  test_estados_via_set_window_state_minimizar_maximizar_restaurar.
"""

import inspect
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from openbim_app.main_window import MainWindow

_MARCADOR_JSON = "JANELA_ORACULO_JSON:"

_SCRIPT_SUBPROCESSO_ESCALA = """
import json, sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication
from openbim_app.main_window import MainWindow

app = QApplication([])
j = MainWindow()
j.show()
for _ in range(3):
    app.processEvents()

def pacote(w):
    if w is None:
        return {"presente": False, "visivel": False, "rect": None}
    p = w.mapTo(j, QPoint(0, 0))
    return {"presente": True, "visivel": bool(w.isVisible()), "rect": [p.x(), p.y(), w.width(), w.height()]}

rj = j.rect()
dados = {
    "dpr": float(j.devicePixelRatio()),
    "janela": [rj.x(), rj.y(), rj.width(), rj.height()],
    "menu": pacote(j.menuBar()),
    "central": pacote(j.centralWidget()),
    "status": pacote(j.statusBar()),
}
print(sys.argv[2] + json.dumps(dados))
j.close()
app.processEvents()
""".strip()


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _processar(qapp, voltas=3):
    for _ in range(voltas):
        qapp.processEvents()


@pytest.fixture
def janela(qapp):
    w = MainWindow()
    w.show()
    _processar(qapp)
    yield w
    w.close()
    _processar(qapp)


def _geometria_na_janela(janela, widget):
    return QRect(widget.mapTo(janela, QPoint(0, 0)), widget.size())


def _mapa_menus(janela):
    resultado = {}
    for acao_menu in janela.menuBar().actions():
        menu = acao_menu.menu()
        if menu is not None:
            titulo = acao_menu.text().replace("&", "")
            resultado[titulo] = [a.text() for a in menu.actions() if not a.isSeparator()]
    return resultado


def _conferir_geometrias(ret_janela, ret_menu, ret_central, ret_status, contexto):
    """Confere contencao na janela, area central positiva, sem sobreposicao e status inteiro."""
    assert ret_janela.width() > 0 and ret_janela.height() > 0, f"[{contexto}] janela vazia: {ret_janela}"
    assert ret_central.width() > 0 and ret_central.height() > 0, (
        f"[{contexto}] area central sem dimensoes positivas: {ret_central}"
    )
    assert ret_janela.contains(ret_central), f"[{contexto}] area central {ret_central} fora de {ret_janela}"
    assert ret_menu.width() > 0 and ret_menu.height() > 0, f"[{contexto}] menu vazio: {ret_menu}"
    assert ret_janela.contains(ret_menu), f"[{contexto}] menu {ret_menu} fora de {ret_janela}"
    assert not ret_central.intersects(ret_menu), f"[{contexto}] central {ret_central} sobrepoe menu {ret_menu}"
    assert ret_status.height() > 0, f"[{contexto}] status sem altura positiva: {ret_status}"
    assert ret_status.width() == ret_janela.width() and ret_status.left() == ret_janela.left(), (
        f"[{contexto}] status {ret_status} nao ocupa toda a largura de {ret_janela}"
    )
    assert ret_janela.contains(ret_status), f"[{contexto}] status {ret_status} fora de {ret_janela}"
    assert not ret_central.intersects(ret_status), f"[{contexto}] central {ret_central} sobrepoe status {ret_status}"
    assert not ret_menu.intersects(ret_status), f"[{contexto}] menu {ret_menu} sobrepoe status {ret_status}"


def _conferir_invariantes_layout(janela, contexto):
    """Confere limites minimos, presenca/visibilidade dos widgets e geometrias."""
    min_sugerido = janela.minimumSizeHint()
    assert min_sugerido.width() > 0 and min_sugerido.height() > 0, (
        f"[{contexto}] minimumSizeHint deve ser positivo, obtido {min_sugerido}"
    )
    assert janela.width() >= min_sugerido.width() and janela.height() >= min_sugerido.height(), (
        f"[{contexto}] tamanho {janela.size()} menor que minimumSizeHint {min_sugerido}"
    )
    assert janela.width() >= janela.minimumWidth() and janela.height() >= janela.minimumHeight(), (
        f"[{contexto}] tamanho {janela.size()} menor que minimumSize {janela.minimumSize()}"
    )

    # Mata M1: widget central removido da janela
    central = janela.centralWidget()
    assert central is not None, f"[{contexto}] widget central ausente na janela"
    assert central.isVisible(), f"[{contexto}] widget central deve estar visivel"

    menu = janela.menuBar()
    assert menu is not None and menu.isVisible(), f"[{contexto}] barra de menus ausente ou invisivel"

    # Mata M2: barra de status escondida
    status = janela.statusBar()
    assert status is not None, f"[{contexto}] barra de status ausente na janela"
    assert status.isVisible(), f"[{contexto}] barra de status deve estar visivel"

    _conferir_geometrias(
        janela.rect(),
        _geometria_na_janela(janela, menu),
        _geometria_na_janela(janela, central),
        _geometria_na_janela(janela, status),
        contexto,
    )


def test_redimensionar_maior_e_menor_preserva_layout(qapp, janela):
    """Caso 1: redimensionar para maior (1600x1000) e menor (800x600). Mata M1 e M2."""
    _conferir_invariantes_layout(janela, "tamanho inicial")

    for largura, altura, rotulo in ((1600, 1000, "maior 1600x1000"), (800, 600, "menor 800x600")):
        janela.resize(largura, altura)
        _processar(qapp)
        assert janela.width() == largura and janela.height() == altura, (
            f"[{rotulo}] esperado ({largura}, {altura}), obtido ({janela.width()}, {janela.height()})"
        )
        _conferir_invariantes_layout(janela, rotulo)


def test_redimensionar_para_minimo_respeita_limite(qapp, janela):
    """Caso 1: minimumSizeHint positivo e resize(1, 1) nunca reduz abaixo do minimo. Mata M1 e M2."""
    min_sugerido = janela.minimumSizeHint()
    assert min_sugerido.width() > 0 and min_sugerido.height() > 0, (
        f"minimumSizeHint deve ser positivo, obtido {min_sugerido}"
    )

    janela.resize(1, 1)
    _processar(qapp)

    assert janela.width() >= min_sugerido.width() and janela.height() >= min_sugerido.height(), (
        f"resize(1, 1) deixou {janela.size()} abaixo de minimumSizeHint {min_sugerido}"
    )
    _conferir_invariantes_layout(janela, "minimo via resize(1, 1)")


def test_maximizar_e_restaurar_volta_ao_tamanho_anterior(qapp, janela):
    """Caso 2: showMaximized e showNormal atualizam windowState e restauram tamanho. Mata M4."""
    janela.resize(900, 620)
    _processar(qapp)
    tamanho_antes = janela.size()
    assert not (janela.windowState() & Qt.WindowState.WindowMaximized), "janela nao deve iniciar maximizada"

    janela.showMaximized()
    _processar(qapp)
    assert bool(janela.windowState() & Qt.WindowState.WindowMaximized), (
        f"showMaximized nao marcou WindowMaximized: {janela.windowState()}"
    )
    _conferir_invariantes_layout(janela, "maximizada via showMaximized")

    janela.showNormal()
    _processar(qapp)
    assert not (janela.windowState() & Qt.WindowState.WindowMaximized), (
        f"showNormal manteve WindowMaximized: {janela.windowState()}"
    )
    assert not (janela.windowState() & Qt.WindowState.WindowMinimized), (
        f"showNormal deixou WindowMinimized: {janela.windowState()}"
    )
    # Mata M4: restaurar nao volta ao tamanho anterior
    assert janela.size() == tamanho_antes, (
        f"showNormal deveria voltar a {tamanho_antes}, obtido {janela.size()}"
    )
    _conferir_invariantes_layout(janela, "restaurada via showNormal")


def test_estados_via_set_window_state_minimizar_maximizar_restaurar(qapp, janela):
    """Caso 2: transicoes por setWindowState (maximizar, restaurar, minimizar). Mata M4."""
    janela.resize(860, 580)
    _processar(qapp)
    tamanho_antes = janela.size()

    janela.setWindowState(Qt.WindowState.WindowMaximized)
    _processar(qapp)
    assert bool(janela.windowState() & Qt.WindowState.WindowMaximized), (
        f"setWindowState(WindowMaximized) falhou: {janela.windowState()}"
    )

    janela.setWindowState(Qt.WindowState.WindowNoState)
    _processar(qapp)
    assert janela.windowState() == Qt.WindowState.WindowNoState, (
        f"setWindowState(WindowNoState) nao limpou estado: {janela.windowState()}"
    )
    assert janela.size() == tamanho_antes, (
        f"restaurar via setWindowState deveria voltar a {tamanho_antes}, obtido {janela.size()}"
    )

    janela.setWindowState(Qt.WindowState.WindowMinimized)
    _processar(qapp)
    assert bool(janela.windowState() & Qt.WindowState.WindowMinimized), (
        f"setWindowState(WindowMinimized) falhou: {janela.windowState()}"
    )

    janela.showNormal()
    _processar(qapp)
    assert not (janela.windowState() & Qt.WindowState.WindowMinimized), (
        f"showNormal apos minimizar manteve WindowMinimized: {janela.windowState()}"
    )
    assert janela.size() == tamanho_antes, (
        f"restaurar apos minimizar alterou tamanho: esperado {tamanho_antes}, obtido {janela.size()}"
    )
    _conferir_invariantes_layout(janela, "restaurada apos minimizar")


def test_fechar_e_reabrir_mantem_titulo_e_menus(qapp):
    """Caso 3: fechar e criar nova MainWindow preserva titulo e menus. Mata M1 e M2."""
    primeira = MainWindow()
    primeira.show()
    _processar(qapp)
    menus_antes = _mapa_menus(primeira)
    assert primeira.windowTitle() == "OpenBIM Studio", f"titulo inesperado: {primeira.windowTitle()!r}"
    assert menus_antes, "barra de menus nao deve estar vazia"

    assert primeira.close() is True, "fechar a primeira janela deveria retornar True"
    _processar(qapp)
    assert not primeira.isVisible(), "primeira janela deveria ficar oculta apos fechar"

    segunda = MainWindow()
    try:
        segunda.show()
        _processar(qapp)
        assert segunda.windowTitle() == "OpenBIM Studio", f"titulo ao reabrir: {segunda.windowTitle()!r}"
        assert _mapa_menus(segunda) == menus_antes, (
            f"menus divergentes ao reabrir: antes={menus_antes}, depois={_mapa_menus(segunda)}"
        )
        _conferir_invariantes_layout(segunda, "reabertura em nova MainWindow")
    finally:
        segunda.close()
        _processar(qapp)


def test_fechar_duas_vezes_nao_levanta(qapp, janela):
    """Caso 3: fechar duas vezes e acionar closeEvent pela segunda vez nao levanta. Mata M3."""
    assert janela.close() is True, "primeiro close() deveria retornar True"
    _processar(qapp)
    assert not janela.isVisible(), "janela deveria estar fechada apos primeiro close()"

    assert janela.close() is True, "segundo close() consecutivo nao deveria falhar"
    _processar(qapp)
    assert not janela.isVisible(), "janela deve permanecer fechada apos segundo close()"

    # Reexibir e fechar aciona closeEvent pela segunda vez no fluxo real do Qt (mata M3)
    janela.show()
    _processar(qapp)
    assert janela.close() is True, "segunda chamada de closeEvent via close() nao deveria falhar"
    _processar(qapp)
    assert not janela.isVisible(), "janela deveria fechar apos segunda chamada de closeEvent"


def test_acao_sair_fecha_janela(qapp, janela):
    """Caso 3: action_quit fecha a janela principal."""
    assert janela.isVisible(), "janela deve iniciar visivel antes de acionar Sair"
    janela.action_quit.trigger()
    _processar(qapp)
    assert not janela.isVisible(), "action_quit nao fechou a janela"


@pytest.mark.parametrize(("fator_texto", "fator_esperado"), [("1", 1.0), ("1.25", 1.25), ("1.5", 1.5)])
def test_escala_de_tela_preserva_geometrias(fator_texto, fator_esperado):
    """Caso 4: escala 100%, 125% e 150% em subprocesso isolado com QT_SCALE_FACTOR. Mata M1 e M2."""
    raiz_app = str(Path(inspect.getfile(MainWindow)).resolve().parent.parent)
    ambiente = dict(os.environ)
    for chave in ("QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR", "QT_ENABLE_HIGHDPI_SCALING"):
        ambiente.pop(chave, None)
    ambiente["QT_QPA_PLATFORM"] = "offscreen"
    ambiente["QT_SCALE_FACTOR"] = fator_texto
    ambiente["LC_ALL"] = "C"

    proc = subprocess.run(
        [sys.executable, "-I", "-c", _SCRIPT_SUBPROCESSO_ESCALA, raiz_app, _MARCADOR_JSON],
        env=ambiente,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"subprocesso falhou na escala {fator_texto}: {proc.stderr}"

    linhas = [l[len(_MARCADOR_JSON):] for l in proc.stdout.splitlines() if l.startswith(_MARCADOR_JSON)]
    assert linhas, f"saida JSON ausente na escala {fator_texto}: stdout={proc.stdout!r}"
    dados = json.loads(linhas[-1])

    assert dados["dpr"] == pytest.approx(fator_esperado, rel=1e-3), (
        f"devicePixelRatio na escala {fator_texto} deveria acompanhar {fator_esperado}, obtido {dados['dpr']}"
    )
    for nome in ("central", "menu", "status"):
        assert dados[nome]["presente"] and dados[nome]["visivel"], (
            f"componente {nome} ausente ou invisivel na escala {fator_texto}"
        )

    _conferir_geometrias(
        QRect(*dados["janela"]),
        QRect(*dados["menu"]["rect"]),
        QRect(*dados["central"]["rect"]),
        QRect(*dados["status"]["rect"]),
        f"escala {fator_texto}",
    )


def test_mudanca_de_monitor_documentada(qapp):
    """Caso 5: documenta que offscreen expoe tela unica; troca de monitor e lacuna conhecida."""
    telas = QGuiApplication.screens()
    assert len(telas) >= 1, "QGuiApplication.screens() deve expor ao menos uma tela"
    if QGuiApplication.platformName() == "offscreen":
        assert len(telas) == 1, (
            f"esperada tela unica no offscreen (lacuna de multimonitor), obtidas {len(telas)}"
        )


def test_redimensionamentos_repetidos_mantem_invariantes(qapp, janela):
    """Caso 6: 50 tamanhos pseudoaleatorios com semente fixa preservam invariantes. Mata M1 e M2."""
    gerador = random.Random(20260401)
    for indice in range(1, 51):
        largura = gerador.randint(1, 2200)
        altura = gerador.randint(1, 1400)
        janela.resize(largura, altura)
        _processar(qapp, voltas=2)
        _conferir_invariantes_layout(janela, f"passo {indice} ({largura}x{altura})")
