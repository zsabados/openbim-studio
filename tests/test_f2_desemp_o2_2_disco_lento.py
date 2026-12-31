# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cache 3D em disco lento: o fim da carga e a troca de projeto não esperam o disco."""
import hashlib
import os
import time
import types

from openbim_app.viewport.formato_malha import LoteMalha
from openbim_app.viewport.viewport_qrhi import foto_arquivo
from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas
from test_f2_desemp_o2_2_cache3d_oraculo import _carregar, _modelo_paredes, cache_dir  # noqa: F401


def test_gravar_o_cache_nao_segura_o_fim_da_carga(tmp_path, cache_dir, monkeypatch):  # noqa: F811
    monkeypatch.setattr(os, "fsync", lambda _fd: time.sleep(6.0))
    ifc = _modelo_paredes(tmp_path / "m.ifc")
    t = time.perf_counter()
    lotes, resumo, _ = _carregar(ifc)
    assert time.perf_counter() - t < 5.0, "a carga esperou o disco"
    assert resumo.estado == "concluido" and lotes
    assert _carregar(ifc)[1].cache_hit


def test_cancelar_durante_a_soma_final_sai_logo(tmp_path, cache_dir, monkeypatch):  # noqa: F811
    ifc = _modelo_paredes(tmp_path / "m.ifc")
    ifc.write_bytes(ifc.read_bytes() + b"\n/*" + b"x" * (12 << 20) + b"*/\n")
    lento = []

    class Soma:
        def __init__(self):
            self.h = hashlib.blake2b(digest_size=16)

        def update(self, b):
            time.sleep(0.5 if lento else 0.0)
            self.h.update(b)

        def hexdigest(self):
            return self.h.hexdigest()

    monkeypatch.setattr(foto_arquivo, "hashlib", types.SimpleNamespace(blake2b=lambda digest_size: Soma()))
    car = CarregadorMalhas(str(ifc))
    car.iniciar()
    fim = time.perf_counter() + 60.0
    while not isinstance(car.obter(timeout=0.2), LoteMalha):
        assert time.perf_counter() < fim, "sem lote"
    lento.append(1)
    time.sleep(1.0)  # já na soma final (12 blocos de 0,5 s)
    car.cancelar()
    assert car.aguardar(timeout=2.0), "o cancelamento esperou a leitura do arquivo inteiro"
    assert not list(cache_dir.glob("*.obim3d")) and not list(cache_dir.glob(".*.tmp"))
