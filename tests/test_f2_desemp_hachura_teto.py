# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP: nenhuma hachura (vista ou corte) passa de MAX_SEGMENTOS_HACHURA por peca."""
from types import SimpleNamespace

import numpy as np
import pytest

from test_f2_s05_ui2_oraculo import _caixa_malha, app  # noqa: F401
from openbim_app.planta2d import leve, vista

ANEL = np.array([(0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)])


@pytest.mark.parametrize("teto,tem", [(200_000, True), (10, False)])
def test_teto_na_hachura_em_vista(app, monkeypatch, teto, tem):
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.adicionar({"piso": _caixa_malha(0, 0, -0.10, 4, 3, 0.0, "n0", eh_piso=True)})
    monkeypatch.setattr(leve, "MAX_SEGMENTOS_HACHURA", teto)
    tipos = [c.tipo for c in vista.VistaPlanta(cam).comandos_desenho()]
    assert ("hachura" in tipos) is tem and "vista" in tipos


@pytest.mark.parametrize("teto,tem", [(200_000, True), (1, False)])
def test_teto_na_hachura_de_corte_leve(monkeypatch, teto, tem):
    monkeypatch.setattr(leve, "MAX_SEGMENTOS_HACHURA", teto)
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.adicionar({"parede": _caixa_malha(0, 0, 0.0, 4, 0.15, 2.8, "n0")})
    p = cam.peca("parede")
    assert len(p.segmentos) and (p.hachura is not None) is tem


@pytest.mark.parametrize("teto,tem", [(200_000, True), (1, False)])
def test_teto_na_hachura_de_corte_completo(monkeypatch, teto, tem):
    monkeypatch.setattr(leve, "MAX_SEGMENTOS_HACHURA", teto)
    grupo = SimpleNamespace(hachura=(), corte=[ANEL])
    assert (vista._hachura_do_grupo(grupo, None, 100.0) is not None) is tem
