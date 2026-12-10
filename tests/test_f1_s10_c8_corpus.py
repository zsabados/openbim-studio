# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aceite F1-S10-C8: o corpus publico abre (3D concluido E arvore montada) em >= 95% de `corpus/lista.json`.

Cada modelo abre na janela real em processo separado, a partir de uma copia (nada e gravado no corpus).
Tempos e memoria sao relatados, nao cobrados. Rodar como script abre varios modelos na MESMA janela (troca):
`python tests/test_f1_s10_c8_corpus.py saida.json pasta_trabalho a.ifc b.ifc`.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_f1_s08_c7_aceite_a import (
    RAIZ, _aguardar, _app, _descobrir_modelos_corpus_local, _fechar_janela_limpa,
)

ESPERA_S = 300.0


def _abrir(w, ifc: Path, excecoes: list[str]) -> dict:
    marcas: dict = {}
    excecoes.clear()
    w.last_error = None
    ligacoes = [
        (w.viewport_3d.carga_primeiro_lote, lambda: marcas.setdefault("lote_s", time.perf_counter() - t0)),
        (w.viewport_3d.carga_terminou,
         lambda r: marcas.update(resumo=r, concluido_s=time.perf_counter() - t0)),
        (w.viewport_3d.carga_erro, lambda e: marcas.update(erro=e)),
    ]
    for sinal, fn in ligacoes:
        sinal.connect(fn)

    def pronto() -> bool:
        r = marcas.get("resumo")
        if "erro" in marcas or (r is not None and r.estado != "concluido"):
            return True
        if w.abertura_em_curso():
            return False
        return bool(w.last_error) or (r is not None and w._arvore_pronta)

    t0 = time.perf_counter()
    w.abrir_projeto_ui(str(ifc))
    terminou = _aguardar(pronto, timeout=ESPERA_S)
    total = time.perf_counter() - t0
    for sinal, fn in ligacoes:
        sinal.disconnect(fn)

    r = marcas.get("resumo")
    abre = bool(
        terminou and r is not None and r.estado == "concluido" and w._arvore_pronta
        and w.painel_modelo._raiz_original is not None and not w.last_error
        and "erro" not in marcas and not excecoes
    )
    motivo = "" if abre else " | ".join(str(x) for x in (
        None if terminou else f"nao terminou em {ESPERA_S:.0f} s",
        marcas.get("erro"), w.last_error, r and r.erro, r and f"estado={r.estado}", *excecoes) if x)
    pecas = w._pecas_sem_desenho if abre else []
    return {
        "modelo": ifc.stem, "abre": abre, "motivo": motivo, "total_s": total,
        "lote_s": marcas.get("lote_s"), "concluido_s": marcas.get("concluido_s"),
        "pecas": r.produtos_total if r else None, "sem_desenho": len(pecas),
        "caixas": sum(p.como_caixa for p in pecas), "filho_mb": r.pico_filho_mb if r else None,
    }


def _filho(saida: str, trabalho: str, *modelos: str) -> None:
    os.environ["OBIM_PASTA_RECUPERACAO"] = str(Path(trabalho, "rec"))
    os.environ["OBIM_PASTA_CONFIG"] = str(Path(trabalho, "cfg"))
    os.environ["OPENBIM_LOG_DIR"] = str(Path(trabalho, "logs"))
    from openbim_app.main_window import MainWindow

    excecoes: list[str] = []
    sys.excepthook = lambda tipo, valor, _tb: excecoes.append(f"{tipo.__name__}: {valor}")
    _app()
    w = MainWindow()
    w.show_error_dialogs = False
    w.preferencias.modo_mouse = "A"
    w.resize(1200, 800)
    w.show()
    linhas = []
    for i, origem in enumerate(modelos):
        copia = Path(trabalho, str(i), Path(origem).name)
        copia.parent.mkdir(parents=True)
        shutil.copy2(origem, copia)
        linhas.append(_abrir(w, copia, excecoes))
        status = Path("/proc/self/status")  # VmHWM zera no exec; ru_maxrss herdaria o pico do pytest
        if status.exists():  # shortcut: sem pico do pai no Windows, medir com psutil se precisar
            linhas[-1]["pai_mb"] = int(status.read_text().split("VmHWM:")[1].split()[0]) / 1024
        Path(saida).write_text(json.dumps(linhas), encoding="utf-8")
    _fechar_janela_limpa(w)


def _esquema(ifc: Path) -> str:
    import ifcopenshell

    nome = ifcopenshell.open(str(ifc)).schema_identifier.upper()
    return next((e for e in ("IFC4X3", "IFC2X3", "IFC4") if nome.startswith(e)), nome)


def _rodar(ifc: Path, trabalho: Path) -> dict:
    trabalho.mkdir()
    saida = trabalho / "saida.json"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LC_ALL="C",
               PYTHONPATH=os.pathsep.join(str(RAIZ / p) for p in ("app", "geometria", "tests")))
    try:
        p = subprocess.run([sys.executable, __file__, str(saida), str(trabalho), str(ifc)], env=env,
                           capture_output=True, text=True, errors="replace", timeout=ESPERA_S + 60)
        falha = f"processo saiu com {p.returncode}: {p.stderr[-300:]}"
        codigo = p.returncode
    except subprocess.TimeoutExpired:
        falha, codigo = "processo travado", None
    linha = json.loads(saida.read_text(encoding="utf-8"))[0] if saida.exists() else {"abre": False, "motivo": falha}
    if codigo != 0 and linha["abre"]:
        linha.update(abre=False, motivo=falha)
    return linha


def test_corpus_publico_abre(tmp_path):
    lista = [m["nome"] for m in json.loads((RAIZ / "corpus" / "lista.json").read_text(encoding="utf-8"))]
    _, pasta, validos, descartados = _descobrir_modelos_corpus_local()
    presentes = {p.stem: p for p in validos if p.stem in lista}
    if not presentes:
        pytest.skip("sem corpus publico (definir OBIM_CORPUS ou rodar scripts/baixar_corpus.py)")
    motivos = {p.stem: m for p, m in descartados}
    linhas = []
    for nome in lista:
        if nome in presentes:
            linha = _rodar(presentes[nome], tmp_path / nome)
            linha["esquema"] = _esquema(presentes[nome])
        else:
            linha = {"abre": False, "motivo": motivos.get(nome, f"ausente em {pasta}")}
        linhas.append(dict(linha, modelo=nome))
        print("[C8] " + json.dumps(linhas[-1], ensure_ascii=False), flush=True)

    abertos = [x for x in linhas if x["abre"]]
    falhas = {x["modelo"]: x["motivo"] for x in linhas if not x["abre"]}
    assert len(abertos) * 100 >= 95 * len(lista), f"{len(abertos)}/{len(lista)} abriram: {falhas}"
    assert {"IFC2X3", "IFC4", "IFC4X3"} <= {x["esquema"] for x in abertos}, falhas


if __name__ == "__main__":
    _filho(*sys.argv[1:])
