# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F5 de Desempenho (Memoria P3/P4 <= 4 GB)."""
from __future__ import annotations

import ctypes
import inspect
from pathlib import Path
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.api
import numpy as np
import pytest

from openbim_app.desenho import corte, gerente, planta
from openbim_app.viewport.viewport_qrhi import carregador
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, LoteMalha
import obim_geometria.construtor as construtor
import obim_geometria.desenho as desenho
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


class _ProdFalso:
    def __init__(self, pid: int, guid: str | None = None):
        self._id = pid
        self.GlobalId = guid or f"G{pid:021d}"

    def id(self):
        return self._id

    def is_a(self):
        return "IfcWall"


def _ifcopenshell_falso(it_factory, log_msg="erro init"):
    return SimpleNamespace(
        geom=SimpleNamespace(iterator=staticmethod(it_factory)),
        get_log=staticmethod(lambda: log_msg),
    )


def _malha_falsa(valor=1.0):
    return (
        np.array([[valor, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64),
        np.array([[0.0, 0.0, 1.0]] * 3, dtype=np.float32),
        np.array([[200, 200, 200, 255]] * 3, dtype=np.uint8),
        np.array([0, 1, 2], dtype=np.uint32),
    )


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
    idx_bloco_fim = [i for i, (t, _d) in enumerate(eventos) if t == "bloco_fim"]
    assert len(idx_bloco_fim) == 2
    assert [i for i, (t, _d) in enumerate(eventos[:idx_bloco_fim[0]]) if t == "lote"] == []


def test_bloco_streaming_fora_de_ordem_duplicado_e_r_none(monkeypatch):
    prods = [_ProdFalso(1), _ProdFalso(2), _ProdFalso(3), _ProdFalso(4)]
    # Ordem de chegada: 3, 2 (sem geometria -> None), 3 (duplicado), 1, 4
    seq = [3, 2, 3, 1, 4]

    class _It:
        def __init__(self):
            self.idx = 0

        def initialize(self):
            return True

        def get(self):
            pid = seq[self.idx]
            return SimpleNamespace(id=pid, geometry=SimpleNamespace(id=pid))

        def next(self):
            self.idx += 1
            return self.idx < len(seq)

    monkeypatch.setattr(pm, "paleta_da_peca", lambda _g: None)
    monkeypatch.setattr(pm, "produto_para_numpy", lambda g, _p: None if g.id == 2 else _malha_falsa(float(g.id)))

    entregues = []
    ret, sem = pm._bloco(
        _ifcopenshell_falso(lambda *a, **k: _It()), None, "x.ifc", prods,
        {"threads": 2, "biblioteca": "x", "isolado": False},
        lambda *a, **k: None, {}, None, entregar=entregues.append,
    )
    assert ret == []
    assert [x[0] for x in entregues] == [1, 3, 4]
    assert [s[0] for s in sem] == [2]


def test_bloco_streaming_excecao_no_iterador_e_initialize_falso(monkeypatch):
    prods = [_ProdFalso(1), _ProdFalso(2)]

    class _ItFalhaInit:
        def initialize(self):
            return False

    ret, sem = pm._bloco(
        _ifcopenshell_falso(lambda *a, **k: _ItFalhaInit(), "sem forma"), None, "x.ifc", prods,
        {"threads": 1, "biblioteca": "x", "isolado": False},
        lambda *a, **k: None, {}, None, entregar=lambda _x: None,
    )
    assert ret == []
    assert [s[0] for s in sem] == [1, 2]
    assert all("initialize() falhou" in s[3] for s in sem)

    class _ItQuebraGet:
        def __init__(self):
            self.n = 0

        def initialize(self):
            return True

        def get(self):
            if self.n == 0:
                return SimpleNamespace(id=2, geometry=SimpleNamespace(id=2))
            raise RuntimeError("boom get")

        def next(self):
            self.n += 1
            return True

    monkeypatch.setattr(pm, "paleta_da_peca", lambda _g: None)
    monkeypatch.setattr(pm, "produto_para_numpy", lambda g, _p: _malha_falsa(float(g.id)))
    entregues = []
    ret2, sem2 = pm._bloco(
        _ifcopenshell_falso(lambda *a, **k: _ItQuebraGet()), None, "x.ifc", prods,
        {"threads": 1, "biblioteca": "x", "isolado": False},
        lambda *a, **k: None, {}, None, entregar=entregues.append,
    )
    assert ret2 == []
    assert [x[0] for x in entregues] == [2]
    assert [s[0] for s in sem2] == [1] and "boom get" in sem2[0][3]


def test_bloco_streaming_excecao_em_entregar_propaga_sem_engolir(monkeypatch):
    prods = [_ProdFalso(1), _ProdFalso(2)]

    class _It:
        def initialize(self):
            return True

        def get(self):
            return SimpleNamespace(id=1, geometry=SimpleNamespace(id=1))

        def next(self):
            return False

    monkeypatch.setattr(pm, "paleta_da_peca", lambda _g: None)
    monkeypatch.setattr(pm, "produto_para_numpy", lambda _g, _p: _malha_falsa())

    def falha_entregar(_item):
        raise ValueError("falha callback")

    with pytest.raises(ValueError, match="falha callback"):
        pm._bloco(
            _ifcopenshell_falso(lambda *a, **k: _It()), None, "x.ifc", prods,
            {"threads": 1, "biblioteca": "x", "isolado": False},
            lambda *a, **k: None, {}, None, entregar=falha_entregar,
        )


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


def test_planta_por_peca_respeita_um_ajudante(monkeypatch):
    from test_f2_desemp_planta_oraculo import Ajudantes, Casa, OP, rapida

    c = Casa(None)
    aj = Ajudantes(pausa=0.05)
    monkeypatch.setattr(desenho, "_n_ajudantes", lambda _arq: 1)
    p, _r, aj = rapida(monkeypatch, c.f, c.gid, aj, threads=4, **OP)
    assert not p.incompleta
    assert aj.pico == 1


def test_liberar_memoria_seguro_em_plataformas_e_falha_cdll(monkeypatch):
    for plat in ("win32", "darwin", "linux"):
        monkeypatch.setattr(planta.sys, "platform", plat)
        monkeypatch.setattr(desenho.sys, "platform", plat)
        planta._liberar_memoria()
        desenho._liberar_memoria()

    monkeypatch.setattr(planta.sys, "platform", "linux")
    monkeypatch.setattr(desenho.sys, "platform", "linux")
    monkeypatch.setattr(ctypes, "CDLL", lambda *_a, **_k: (_ for _ in ()).throw(OSError("sem libc")))
    planta._liberar_memoria()
    desenho._liberar_memoria()


def test_corte_e_desenho_processar_chamam_liberar_memoria(monkeypatch):
    chamadas = []
    monkeypatch.setattr(corte, "_liberar_memoria", lambda: chamadas.append("corte"))
    monkeypatch.setattr(corte.vistas_ifc, "ler_vista", lambda _i, _g: {"tipo": "CORTE"})
    monkeypatch.setattr(corte.ifcopenshell.util.unit, "calculate_unit_scale", lambda _i: 1.0)
    monkeypatch.setattr(corte, "_gerar_corte_uma_vez", lambda *a, **k: "ok")
    assert corte.gerar_corte(SimpleNamespace(schema="IFC4"), "G1") == "ok"
    assert chamadas == ["corte"]

    chamadas_d = []
    monkeypatch.setattr(desenho, "_liberar_memoria", lambda: chamadas_d.append("desenho"))
    monkeypatch.setattr(desenho, "_processar", lambda *_a, **_k: {"ok": True})
    desenho.processar({"elementos": []})
    assert chamadas_d == ["desenho"]

    desenho._LOTE_TLS.cache = {}
    try:
        desenho.processar({"elementos": []})
    finally:
        desenho._LOTE_TLS.cache = None
    assert chamadas_d == ["desenho"]


def test_gerente_mantem_default_e_main_window_usa_3800(monkeypatch):
    assert inspect.signature(gerente.GerenteDesenho.__init__).parameters["teto_memoria_mb"].default == 6500.0
    from openbim_app.main_window import MainWindow

    criado = {}

    class _FakeMain:
        _gerente_planta = None

    monkeypatch.setattr(gerente, "GerenteDesenho", lambda **kw: criado.update(kw) or object())
    MainWindow.gerente_planta(_FakeMain())
    assert criado.get("teto_memoria_mb") == 3800.0
