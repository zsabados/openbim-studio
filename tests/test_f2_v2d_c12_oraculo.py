# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fumaca do F2-V2D-A-C12: `tools/medir_v2d.py` roda numa casa pequena e devolve numeros de todos os movimentos.
Sem limite de tempo (o oraculo nao julga desempenho; metas e veredito vao em docs/state/reports/F2-V2D/medicao.md).
Metas do cartao fixadas aqui para ninguem afrouxar: movimento <= 0,2 s; realce e snap <= 50 ms; quadro e trava <= 100 ms."""
import importlib.util
import json
import math
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
MEDIDAS = ("arrastar", "soltar", "criar", "apagar", "realce", "snap", "quadro", "trava")


def _medir_v2d():
    spec = importlib.util.spec_from_file_location("medir_v2d", RAIZ / "tools" / "medir_v2d.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture(scope="module")
def medicao(tmp_path_factory):
    pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("ifcopenshell")
    from PySide6.QtWidgets import QApplication
    (QApplication.instance() or QApplication([]))
    return _medir_v2d().medir(casas=(60,), repeticoes=5, repetir_completo=1, pasta=tmp_path_factory.mktemp("c12"))


def test_02_casa_por_codigo_sem_arquivo_do_po(medicao):
    casa = medicao["casas"][60]
    assert casa["pecas"] >= 40, f"casa de 60 m2 com {casa['pecas']} pecas na camada leve"
    assert casa["gid"], "vista de planta criada por codigo"
    assert casa["paths"][0] > 0 and casa["incompleta"] == [False], "completo do gerente com paths e fechado"


@pytest.mark.parametrize("nome", MEDIDAS)
def test_03_numeros_por_movimento(medicao, nome):
    t = medicao["casas"][60]["tempos"][nome]
    assert t["n"] >= (1 if nome in ("quadro", "trava") else 3), f"{nome}: poucas medidas ({t['n']})"
    for campo in ("p50", "p95", "max"):
        assert isinstance(t[campo], (int, float)) and math.isfinite(t[campo]) and t[campo] > 0.0, f"{nome}.{campo} = {t[campo]!r}"
    assert t["p50"] <= t["p95"] <= t["max"], f"{nome}: p50 {t['p50']} / p95 {t['p95']} / max {t['max']}"


def test_04_veredito_compara_com_as_metas(medicao):
    v, metas = medicao["veredito"], _medir_v2d().METAS
    assert {k: metas[k] for k in ("arrastar", "soltar", "criar", "apagar")} == dict.fromkeys(
        ("arrastar", "soltar", "criar", "apagar"), 200.0)  # metas do cartao, para ninguem afrouxar
    assert metas["realce"] == metas["snap"] == 50.0 and metas["quadro"] == metas["trava"] == 100.0
    assert set(v) == set(metas)
    for nome, d in v.items():
        assert d["meta_ms"] == metas[nome] and d["pior_p95_ms"] > 0.0
        assert d["ok"] == (d["pior_p95_ms"] <= d["meta_ms"]), f"{nome}: veredito incoerente com o numero"


def test_05_cli_json(tmp_path, capsys):
    assert _medir_v2d().main(["--casas", "60", "--repeticoes", "3", "--pasta", str(tmp_path), "--json"]) == 0
    saida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert saida["casas"]["60"]["tempos"]["arrastar"]["n"] >= 3 and "veredito" in saida
