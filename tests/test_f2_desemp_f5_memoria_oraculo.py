# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F5 de Desempenho (Memoria P3/P4 <= 4 GB)."""
from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import numpy as np
import pytest

from openbim_app.desenho import gerente, planta
from openbim_app.viewport.viewport_qrhi import carregador
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, LoteMalha
import obim_geometria.construtor as construtor
import obim_geometria.desenho as desenho
import obim_geometria.faixas as faixas
import obim_geometria.processo_malhas as pm


def _ifc_paredes(tmp_path: Path, n: int = 8) -> Path:
    api = ifcopenshell.api.run
    f = api("project.create_file", version="IFC4")
    api("root.create_entity", f, ifc_class="IfcProject", name="F5")
    api("unit.assign_unit", f)
    ctx = api("context.add_context", f, context_type="Model")
    corpo = api("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=ctx)
    for i in range(n):
        p = api("root.create_entity", f, ifc_class="IfcWall", name=f"P{i}")
        rep = api("geometry.add_wall_representation", f, context=corpo, length=2.0 + 0.1 * i, height=2.8, thickness=0.15)
        api("geometry.assign_representation", f, product=p, representation=rep)
        m = np.eye(4)
        m[:3, 3] = (i * 3.0, 0.0, 0.0)
        api("geometry.edit_object_placement", f, product=p, matrix=m)
    arq = tmp_path / "paredes.ifc"
    f.write(str(arq))
    return arq


# ---------- 1. CarregadorMalhas adaptativo ----------
@pytest.mark.parametrize(
    "mb,bloco_esp,teto_threads",
    [
        (10, 250, 8),
        (49, 250, 8),
        (50, 64, 4),
        (149, 64, 4),
        (150, 32, 2),
        (303, 32, 2),
    ],
)
def test_carregador_limites_adaptativos_por_tamanho(tmp_path, monkeypatch, mb, bloco_esp, teto_threads):
    arq = tmp_path / "dummy.ifc"
    arq.write_bytes(b"ISO-10303-21;\n")
    monkeypatch.setattr(carregador.os.path, "getsize", lambda _p: mb * 1024 * 1024)
    monkeypatch.setattr(carregador.os, "cpu_count", lambda: 16)
    car = CarregadorMalhas(arq)
    assert car.tamanho_bloco == bloco_esp
    assert car.threads == teto_threads


def test_carregador_override_explicito_e_assinatura(tmp_path, monkeypatch):
    assert inspect.signature(CarregadorMalhas.__init__).parameters["tamanho_bloco"].default == 250
    arq = tmp_path / "grande.ifc"
    arq.write_bytes(b"ISO-10303-21;\n")
    monkeypatch.setattr(carregador.os.path, "getsize", lambda _p: 300 * 1024 * 1024)
    car = CarregadorMalhas(arq, threads=6, tamanho_bloco=250)
    assert car.threads == 6
    assert car.tamanho_bloco == 250


def test_carregador_arquivo_inexistente_cai_no_padrao(tmp_path):
    car = CarregadorMalhas(tmp_path / "nao_existe.ifc")
    assert car.tamanho_bloco == 250
    assert 1 <= car.threads <= 8


# ---------- 2. Streaming de _bloco e _converter em processo_malhas ----------
def test_bloco_streaming_identico_ao_normal(tmp_path):
    arq = _ifc_paredes(tmp_path, n=8)
    f = ifcopenshell.open(str(arq))
    produtos = sorted(f.by_type("IfcProduct"), key=lambda p: p.id())
    cfg = pm.config_geometria()
    params = {
        "threads": 2,
        "biblioteca": "hybrid-cgal-simple-opencascade",
        "isolado": False,
        "max_bytes_lote": 600,
    }
    enviados = []
    normal, sem_n = pm._bloco(ifcopenshell, cfg, f, produtos, params, lambda t, d=None: enviados.append((t, d)), {}, None)
    streamed = []
    ret, sem_s = pm._bloco(
        ifcopenshell, cfg, f, produtos, params,
        lambda t, d=None: enviados.append((t, d)), {}, None, entregar=streamed.append,
    )
    assert ret == []
    assert sem_n == sem_s == []
    assert len(streamed) == len(normal) == 8
    assert [x[0] for x in streamed] == [x[0] for x in normal]
    for a, b in zip(streamed, normal):
        assert a[0] == b[0] and a[1] == b[1]
        for arr_a, arr_b in zip(a[2:], b[2:]):
            assert np.array_equal(arr_a, arr_b)


def test_converter_normal_streaming_preserva_lotes_ordem_e_feitos(tmp_path):
    arq = _ifc_paredes(tmp_path, n=6)
    eventos = []
    params = {
        "caminho": str(arq),
        "threads": 2,
        "tamanho_bloco": 3,
        "excluir": ("IfcFeatureElementSubtraction", "IfcSpace"),
        "biblioteca": "hybrid-cgal-simple-opencascade",
        "max_bytes_lote": 1500,
        "ids": None,
        "isolado": False,
        "desl": None,
        "por_peca": False,
        "foto": None,
    }
    pm._converter(lambda t, d=None: eventos.append((t, d)), params)
    lotes = [d for t, d in eventos if t == "lote"]
    assert len(lotes) >= 2 and all(isinstance(lt, LoteMalha) for lt in lotes)
    assert [lt.indice_lote for lt in lotes] == list(range(len(lotes)))
    ids_lotes = [int(i) for lt in lotes for i in lt.objetos["id_step"]]
    assert ids_lotes == sorted(ids_lotes) and len(ids_lotes) == 6
    assert lotes[-1].produtos_feitos == 6
    # bloco -> bloco_fim -> lote... -> bloco preserva vigia e pos_emitir_mb
    idx_bloco_fim = [i for i, (t, _d) in enumerate(eventos) if t == "bloco_fim"]
    assert len(idx_bloco_fim) == 2
    lotes_antes_primeiro_fim = [i for i, (t, _d) in enumerate(eventos[:idx_bloco_fim[0]]) if t == "lote"]
    assert lotes_antes_primeiro_fim == []


# ---------- 3. 1 ajudante com RSS/arquivo grande e _liberar_memoria ----------
def test_n_ajudantes_reduz_para_um_com_rss_ou_arquivo_grande(tmp_path, monkeypatch):
    arq = tmp_path / "pequeno.ifc"
    arq.write_bytes(b"ifc")
    monkeypatch.setattr(desenho.sys, "platform", "linux")
    monkeypatch.setattr(construtor, "rss_mb", lambda: 400.0)
    assert desenho._n_ajudantes(str(arq)) == 2
    assert desenho._n_ajudantes(None) == 2

    monkeypatch.setattr(construtor, "rss_mb", lambda: 1500.0)
    assert desenho._n_ajudantes(str(arq)) == 1

    monkeypatch.setattr(construtor, "rss_mb", lambda: 400.0)
    monkeypatch.setattr(desenho.os.path, "getsize", lambda _p: 100 * 1024 * 1024)
    assert desenho._n_ajudantes(str(arq)) == 1


def test_planta_por_peca_respeita_um_ajudante(monkeypatch, tmp_path):
    from test_f2_desemp_planta_oraculo import Ajudantes, Casa, OP, rapida

    c = Casa(None)
    aj = Ajudantes(pausa=0.05)
    monkeypatch.setattr(desenho, "_n_ajudantes", lambda _arq: 1)
    p, _r, aj = rapida(monkeypatch, c.f, c.gid, aj, threads=4, **OP)
    assert not p.incompleta
    assert aj.pico == 1


def test_liberar_memoria_seguro_em_todas_plataformas(monkeypatch):
    planta._liberar_memoria()
    desenho._liberar_memoria()
    for plat in ("win32", "darwin", "linux"):
        monkeypatch.setattr(planta.sys, "platform", plat)
        monkeypatch.setattr(desenho.sys, "platform", plat)
        planta._liberar_memoria()
        desenho._liberar_memoria()


def test_gerente_mantem_default_e_main_window_usa_3800(monkeypatch):
    assert inspect.signature(gerente.GerenteDesenho.__init__).parameters["teto_memoria_mb"].default == 6500.0
    from openbim_app.main_window import MainWindow

    criado = {}

    class _FakeMain:
        _gerente_planta = None

    monkeypatch.setattr(gerente, "GerenteDesenho", lambda **kw: criado.update(kw) or object())
    MainWindow.gerente_planta(_FakeMain())
    assert criado.get("teto_memoria_mb") == 3800.0
