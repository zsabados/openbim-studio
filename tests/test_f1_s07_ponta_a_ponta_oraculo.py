# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07 ponta a ponta de PRECISAO da medicao 3D (spec secao 6, "Ponta a ponta de precisao"). Nao editar na
implementacao. Roda DEPOIS da N6a (precisa do controle de Medir ligado na janela). xvfb, motor real, `MainWindow` real.

Cena: `tests/amostras/casa-simples.ifc` (unidade MILLI METRE; 4 paredes 6000 x 150 e 4000 x 150, altura 2800; as paredes
tem posicao absoluta, sem pai). Para cada medida: camera fixa (de frente, elevacao 25), os pixels vem de `Cena.projetar`
dos cantos conhecidos (caixa LOCAL da peca em `PainelViewport3D._caixas`, a mesma coordenada do motor), os cliques sao
eventos de mouse reais na superficie 3D (passar o mouse, esperar, apertar e soltar), o resultado e lido do sinal
`medida_mudou` do painel E do rotulo fixo da barra de estado (`BarraEstadoStudio.definir_medida`, ligado pela janela).
Esperado (valor em mm; a barra arredonda em 1 mm, que e a tolerancia de aceite de +-1 mm):
  comprimento Parede 1 = 6000, Parede 2 = 4000; espessura (Parede 1) = 150; altura (Parede 1) = 2800 (o arquivo tem
  2799.9999999999995). Mesmos numeros em uma COPIA gerada no teste com o local do terreno em (500 km, 7500 km): as
  posicoes das 4 paredes sao deslocadas em +5e8 e +7.5e9 mm no arquivo (pasta temporaria, nada baixado).
Depois de medir: o IFC nao muda (mesmos bytes, nenhum arquivo novo na pasta), a janela nao fica "alterada"
(`isWindowModified`) e a selecao do 3D continua vazia. [`Historico` de desfazer: hoje a janela nao tem nenhum ligado ao
3D (o grep em `main_window.py` nao acha); o teste so garante que nada foi gravado. Ver PERGUNTA_PO.]
Guarda: pula so sem o modulo `obimcore` ou sem tela virtual (nunca a tela real); com OBIM_S04_OBRIGATORIO=1 vira falha.
Mutantes que este oraculo mata:
- unidade lida errada (mm tratado como m: "6 mm"; ou 1000x) -> test_casa_simples
- medida em float32 do mundo (coordenadas absolutas somadas ao deslocamento): erro de metros a 500 km -> test_copia_a_500_km
- captura pega vertice escondido ou so o ponto na face (erro de ate 150 mm) -> test_casa_simples (espessura e altura)
- Delta com sinal errado ou eixo trocado; distancia sem Z -> test_casa_simples (altura = so DZ)
- medicao que grava no arquivo ou marca a janela como alterada -> `_conferir_nada_mudou`
- resultado que nao chega ao rotulo fixo da barra -> `_ler_barra`
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso xvfb: o modulo nativo entra antes do Qt
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
    import ifcopenshell, obimcore  # noqa: E401,F401

import dataclasses
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from obrigatorio import pular
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

ESTE = Path(__file__).resolve()
AMOSTRA = ESTE.parent / "amostras" / "casa-simples.ifc"
CHAVE = "OBIM_S04_OBRIGATORIO"
P1, P2 = "2RapKV12H4oxeT$5We4qlM", "0GBGGdY41A1eOq891RNJpG"  # GlobalId de Parede 1 e Parede 2
SEM = Qt.KeyboardModifier.NoModifier
DESLOCAMENTO_MM = (5e8, 7.5e9)  # 500 km e 7500 km, em milimetros (a unidade do arquivo)


def gerar_copia_longe(destino: Path) -> Path:
    """Copia da amostra com as 4 paredes (posicao absoluta, sem pai) deslocadas para (500 km, 7500 km)."""
    import ifcopenshell
    m = ifcopenshell.open(str(AMOSTRA))
    n = 0
    for lp in m.by_type("IfcLocalPlacement"):
        if lp.PlacementRelTo is None:
            loc = lp.RelativePlacement.Location
            x, y, z = loc.Coordinates
            loc.Coordinates = (x + DESLOCAMENTO_MM[0], y + DESLOCAMENTO_MM[1], z)
            n += 1
    assert n == 4, f"esperava 4 posicoes absolutas na amostra, achei {n}"
    m.write(str(destino))
    return destino


# ---------- testes (processo do pytest) ----------
def test_regua_amostra_e_copia_longe_existem(tmp_path):
    """Roda HOJE: a amostra esta no repositorio (em mm, 4 paredes) e a copia a 500 km sai com as paredes deslocadas."""
    import ifcopenshell
    import ifcopenshell.util.placement as pl
    if not AMOSTRA.exists():
        pytest.fail(f"amostra ausente: {AMOSTRA} (o ponta a ponta de precisao depende dela)")
    m = ifcopenshell.open(str(AMOSTRA))
    assert {w.Name for w in m.by_type("IfcWall")} == {"Parede 1", "Parede 2", "Parede 3", "Parede 4"}
    assert m.by_guid(P1).Name == "Parede 1" and m.by_guid(P2).Name == "Parede 2"
    copia = gerar_copia_longe(tmp_path / "longe.ifc")
    c = ifcopenshell.open(str(copia))
    x0, y0 = pl.get_local_placement(m.by_guid(P1).ObjectPlacement)[:2, 3]
    x1, y1 = pl.get_local_placement(c.by_guid(P1).ObjectPlacement)[:2, 3]
    assert (x1 - x0, y1 - y0) == pytest.approx(DESLOCAMENTO_MM) and (x0, y0) == (0.0, 0.0)


def _rodar(caminho: Path):
    if importlib.util.find_spec("obimcore") is None:
        pular("obimcore ausente: ponta a ponta de precisao NAO EXECUTADO", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("sem tela virtual (xvfb-run; Windows so no CI): ponta a ponta NAO EXECUTADO (nunca tela real)", CHAVE)
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")} | {"LC_ALL": "C"}
    env.update(QT_QPA_PLATFORM="windows", RHI="d3d11") if win else env.update(QT_QPA_PLATFORM="xcb", LIBGL_ALWAYS_SOFTWARE="1")
    env["OBIM_PASTA_CONFIG"] = str(caminho.parent / "cfg")
    pre = [] if win else ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24"]
    proc = subprocess.run([*pre, sys.executable, str(ESTE), str(caminho)], env=env, capture_output=True, text=True,
                          timeout=420)
    linhas = [x for x in proc.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert proc.returncode == 0 and linhas, f"subprocesso xvfb falhou ({proc.returncode}):\n{proc.stdout[-2500:]}\n{proc.stderr[-2500:]}"
    dados = json.loads(linhas[-1][10:])
    assert dados.get("ok") is True, dados.get("erro")


def test_casa_simples(tmp_path):
    """Comprimento 6000 e 4000, espessura 150, altura 2800 (+-1 mm) na amostra do repositorio."""
    copia = tmp_path / "casa-simples.ifc"
    shutil.copyfile(AMOSTRA, copia)  # trabalha numa copia: o arquivo do repositorio nunca e tocado
    _rodar(copia)


def test_copia_a_500_km(tmp_path):
    """Os mesmos 4 numeros com o terreno em (500 km, 7500 km): o deslocamento se cancela, sem perder 1 mm."""
    _rodar(gerar_copia_longe(tmp_path / "longe.ifc"))


# ---------- subprocesso (xvfb): MainWindow real ----------
def _ler_barra(w):
    """Texto do rotulo fixo da medida: o rotulo da barra cujo texto comeca com 'Distância' ou 'Total'."""
    achados = [r.text() for r in w.statusBar().findChildren(QLabel) if r.text().startswith(("Distância", "Total"))]
    assert len(achados) <= 1, f"mais de um rotulo de medida: {achados}"
    return achados[0] if achados else ""


def _caso(caminho: str):
    from openbim_app.camera_3d import EstadoCamera  # noqa: F401
    from openbim_app.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    arquivo = Path(caminho)
    antes = (hashlib.sha256(arquivo.read_bytes()).hexdigest(), sorted(p.name for p in arquivo.parent.iterdir()))
    w = MainWindow()
    w.show_error_dialogs = False
    w.resize(1200, 800)
    w.show()
    app.processEvents()
    v = w.viewport_3d
    assert v.motor_ativo() == "obimcore", f"motor inesperado: {v.motor_ativo()}"
    titulo, alterada = w.windowTitle(), w.isWindowModified()
    medidas, avisos = [], []
    v.medida_mudou.connect(medidas.append)
    v.aviso_estado.connect(lambda t, ms: avisos.append((t, ms)))
    assert w.open_ifc(str(arquivo)) is None
    limite = time.monotonic() + 120.0
    while time.monotonic() < limite and not (w._vp_pronto and w._arvore_pronta and w._modelo_ifc is not None
                                             and P1 in v._caixas and P2 in v._caixas):
        app.processEvents()
        time.sleep(0.02)
    assert w._vp_pronto and w._modelo_ifc is not None and P1 in v._caixas, "o IFC nao carregou a tempo"
    assert w.barra_estado._unidade.text() == "Unidade: mm", w.barra_estado._unidade.text()
    c = v._cena
    v.enquadrar_tudo(duracao_ms=0)

    def quadros(n=3, ms=10000):
        import obimcore
        t0, ini = obimcore.agora(), time.perf_counter()
        while time.perf_counter() - ini < ms / 1000:
            app.processEvents()
            time.sleep(0.02)
            if len([x for x in c.relogio() if x[0] >= t0]) >= n:
                return
        raise AssertionError("a cena parou de apresentar quadros")

    def evento(tipo, xy, botao, botoes):
        pos = QPointF(*xy)
        QApplication.sendEvent(v._superficies[0], QMouseEvent(tipo, pos, pos, botao, botoes, SEM))

    def marcar(xy):
        evento(QEvent.MouseMove, xy, Qt.NoButton, Qt.NoButton)
        QTest.qWait(200)
        evento(QEvent.MouseButtonPress, xy, Qt.LeftButton, Qt.LeftButton)
        evento(QEvent.MouseButtonRelease, xy, Qt.LeftButton, Qt.NoButton)
        QTest.qWait(200)

    w.coluna_ferramentas.escolher_ferramenta("medir")  # o que o atalho ME faz: coluna -> painel
    app.processEvents()
    assert w.coluna_ferramentas.ferramenta() == "medir"

    def medir(nome, a, b, esperado):
        a, b = np.asarray(a, float), np.asarray(b, float)
        L = float(np.linalg.norm(b - a))
        cam = dataclasses.replace(v.estado_camera(), alvo=tuple(float(x) for x in (a + b) / 2),
                                  distancia=max(2.5 * L, 1.5), azimute=-90.0, elevacao=25.0)
        v.aplicar_camera(cam)
        quadros()
        pa, pb = (tuple(float(x) for x in r) for r in c.projetar(np.array([a, b], float)))
        larg, alt = v._superficies[0].width(), v._superficies[0].height()
        for p in (pa, pb):
            assert 10 < p[0] < larg - 10 and 10 < p[1] < alt - 10, f"{nome}: canto fora da vista: {p} em {larg}x{alt}"
        n_avisos = len(avisos)
        marcar(pa)
        marcar(pb)
        assert ("Sem ponto do modelo aqui.", 3000) not in avisos[n_avisos:], f"{nome}: clique sem ponto em {pa} ou {pb}"
        assert medidas and medidas[-1] == esperado, f"{nome}: {medidas[-1:]} != {esperado!r} (cantos {a} -> {b})"
        assert _ler_barra(w) == esperado, f"{nome}: barra mostra {_ler_barra(w)!r}"
        QApplication.sendEvent(v._superficies[0], QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, SEM))  # limpa (1o nivel)
        QTest.qWait(100)
        assert medidas[-1] == "" and _ler_barra(w) == "" and w.coluna_ferramentas.ferramenta() == "medir"

    (a1, b1), (a2, b2) = v._caixas[P1], v._caixas[P2]
    medir("comprimento da Parede 1", (a1[0], a1[1], b1[2]), (b1[0], a1[1], b1[2]),
          "Distância 6000 mm  ΔX 6000  ΔY 0  ΔZ 0")
    medir("comprimento da Parede 2", (b2[0], a2[1], b2[2]), (b2[0], b2[1], b2[2]),
          "Distância 4000 mm  ΔX 0  ΔY 4000  ΔZ 0")
    medir("espessura da Parede 1", (a1[0], a1[1], b1[2]), (a1[0], b1[1], b1[2]),
          "Distância 150 mm  ΔX 0  ΔY 150  ΔZ 0")
    medir("altura da Parede 1", (a1[0], a1[1], a1[2]), (a1[0], a1[1], b1[2]),
          "Distância 2800 mm  ΔX 0  ΔY 0  ΔZ 2800")

    # nada mudou: arquivo, pasta, janela e selecao
    assert v.guids_selecionados() == ()
    assert w.isWindowModified() == alterada and w.windowTitle() == titulo, "a janela ficou marcada como alterada"
    assert (hashlib.sha256(arquivo.read_bytes()).hexdigest(), sorted(p.name for p in arquivo.parent.iterdir() if p.name != "cfg")) == (
        antes[0], [n for n in antes[1] if n != "cfg"]), "a medicao gravou algo na pasta do projeto"
    w.close()


if __name__ == "__main__":
    try:
        _caso(sys.argv[1])
        print("RESULTADO " + json.dumps({"ok": True}))
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("RESULTADO " + json.dumps({"ok": False, "erro": f"{type(exc).__name__}: {exc}"}))
        sys.exit(1)
    sys.exit(0)
