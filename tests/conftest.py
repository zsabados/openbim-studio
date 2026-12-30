# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuração do pytest: põe app/ no caminho e força Qt sem tela."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# O Qt aplica a localidade do sistema ao processo ao criar o QApplication; em pt_BR o IfcOpenShell passa a gravar
# números com vírgula nos modelos gerados nos testes. Localidade "C" mantém a saída igual em todas as máquinas.
os.environ["LC_ALL"] = "C"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "geometria"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from obrigatorio import ligar_ci  # noqa: E402

ligar_ci()  # OBIM_CI=1: liga as chaves de obrigatório antes de qualquer teste ler o ambiente

if os.environ.get("GITHUB_ACTIONS"):
    # Guarda de travamento no CI: se a sessão passar de 50 min, grava no pytest.log o teste em andamento e a pilha de
    # todas as threads e encerra (o pytest captura o stderr, então o resumo é o único lugar que sobrevive).
    import threading
    import time
    import traceback

    _atual = {"id": "?", "t": time.monotonic()}

    def pytest_runtest_logstart(nodeid, location):
        _atual["id"], _atual["t"] = nodeid, time.monotonic()

    def _vigia():
        time.sleep(3000)
        destino = "pytest.log"  # o passo do CI redireciona a saída do pytest para este arquivo e depois o imprime
        linhas = [f"### TRAVADO: teste em andamento {_atual['id']} ha {time.monotonic() - _atual['t']:.0f} s"]
        nomes = {t.ident: t.name for t in threading.enumerate()}
        for tid, fr in sys._current_frames().items():
            linhas.append(f"thread {tid} ({nomes.get(tid, '?')}):")
            linhas.extend("    " + x.rstrip() for x in traceback.format_stack(fr)[-30:])
        if destino:
            with open(destino, "a", encoding="utf-8") as f:
                f.write("\n".join(linhas) + "\n")
        os._exit(1)

    threading.Thread(target=_vigia, daemon=True).start()


def pytest_terminal_summary(terminalreporter):
    """RG-03: a contagem de pulos aparece sempre; no CI também vai para o resumo do job (GITHUB_STEP_SUMMARY)."""
    pulados = terminalreporter.stats.get("skipped", [])
    passou = len(terminalreporter.stats.get("passed", []))
    falhou = len(terminalreporter.stats.get("failed", [])) + len(terminalreporter.stats.get("error", []))
    linha = f"pytest: {passou} passaram, {falhou} falharam, {len(pulados)} PULADOS"
    terminalreporter.write_line(linha)
    destino = os.environ.get("GITHUB_STEP_SUMMARY")
    if destino:
        try:
            with open(destino, "a", encoding="utf-8") as f:
                f.write(f"{linha} ({' '.join(terminalreporter.config.args) or 'tests'})\n\n")
        except OSError:
            pass

import pytest  # noqa: E402

# O render 3D é sob demanda (cena parada = 0 quadros). Estes arquivos contam quadros com a cena parada (régua anterior):
# só eles rodam no modo contínuo. O sob demanda é provado em test_f2_desemp_a1_sob_demanda_oraculo.py.
_QUADROS_CONTINUOS = frozenset("""
test_f1_s02_n9c_oraculo test_f1_s05_n3a_oraculo test_f1_s05_n3b_oraculo test_f1_s05_n3c2_oraculo
test_f1_s05_n6_destaque_transparente_oraculo test_f1_s06_n10_oraculo test_f1_s06_n1a_oraculo test_f1_s06_n1b_oraculo
test_f1_s06_n2_oraculo test_f1_s06_n3_oraculo test_f1_s06_tampa_oraculo_a test_f1_s06_tampa_oraculo_b
test_f1_s07_n1_oraculo test_s04_cena test_s04_fluxo_a test_s04_fluxo_a_camera_selecao test_s04_fluxo_b_janela
test_s04_metas test_s04_t07e_parar_oraculo test_s04_viewport test_s04_viewport_b
""".split())


@pytest.fixture(scope="module", autouse=True)
def _render_continuo(request):
    with pytest.MonkeyPatch.context() as mp:
        if request.path.stem in _QUADROS_CONTINUOS:
            mp.setenv("OBIM_RENDER_CONTINUO", "1")  # os subprocessos dos casos herdam
        yield


def _recolher_janelas_fechadas():
    """MainWindow fechada nao se libera sozinha (laco C++/Python via lambdas): sem isto o shard acumula centenas de janelas,
    cada setStyleSheet global fica mais lento (minutos no Windows) e o GC apaga objetos Qt em thread de trabalho (segfault)."""
    import sys
    mw = sys.modules.get("openbim_app.main_window")
    if mw is None:
        return
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    fechadas = [w for w in QApplication.topLevelWidgets() if isinstance(w, mw.MainWindow) and w._filtro_atalhos is None]  # None = closeEvent rodou
    import threading
    for th in threading.enumerate():  # thread de abertura ainda emite sinal do objeto que vai morrer (RuntimeError / segfault)
        if th.name.startswith("abrir-projeto") and th is not threading.current_thread():
            th.join(15)
    for w in fechadas:
        w.deleteLater()
    if fechadas:
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


@pytest.fixture(autouse=True)
def _registro_isolado(tmp_path, monkeypatch):
    """O registro de erros grava numa pasta do teste e solta os ganchos ao fim; nada vai à pasta real do usuário."""
    monkeypatch.setenv("OPENBIM_LOG_DIR", str(tmp_path / "logs-openbim"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "config-openbim"))
    # Hipótese forte (F1-LIMPEZA-REG): lixo cíclico de testes anteriores (objetos Qt) era coletado pelo GC dentro da thread
    # do gancho, num ponto de alocação da formatação, e o destrutor travava com o lock do handler preso pela main.
    # Coletar aqui, na thread principal, tira esse lixo do caminho.
    import gc
    gc.collect()
    yield
    from openbim_app import registro
    registro.parar()
    _recolher_janelas_fechadas()


@pytest.fixture(autouse=True)
def _menu_linux_isolado(tmp_path, monkeypatch):
    """Remove APPIMAGE e isola XDG_DATA_HOME para nenhum teste tocar ~/.local/share ou abrir diálogo de AppImage."""
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))


@pytest.fixture(autouse=True)
def _cache_3d_isolado(tmp_path, monkeypatch):
    """Isola OBIM_CACHE_DIR por teste e desliga o cache 3D e hibrido de moveis por padrão para não afetar oráculos antigos."""
    monkeypatch.setenv("OBIM_CACHE_DIR", str(tmp_path / "cache-openbim"))
    monkeypatch.setenv("OBIM_CACHE_3D", "0")
    monkeypatch.setenv("OBIM_HIBRIDO_MOVEIS", "0")
