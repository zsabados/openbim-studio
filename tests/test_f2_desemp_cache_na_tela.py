# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP: a planta pelo cache precisa chegar a tela igual a normal. Hoje nao chega, por isso o cache segue desligado."""
import numpy as np
import pytest

from obim_geometria import planta_cache
from openbim_app.planta2d import completo

_GUID = "0" * 22


class _Peca:
    def is_a(self):
        return "IfcSlab"


class _Arquivo:
    def by_id(self, _i):
        return _Peca()


@pytest.mark.xfail(strict=True, reason="planta_cache grava as linhas de vista sem guid; completo.ler as descarta")
def test_linha_de_vista_do_cache_aparece_na_tela():
    # piso inteiro abaixo do corte: so tem linha de vista
    v = np.array([[0, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], dtype=np.float64)
    t = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    pedido = {"vista": {"pavimento": "1" * 22, "altura_corte_m": 1.2}}
    r, motivo = planta_cache.desenhar_planta_cache(_Arquivo(), pedido, {_GUID: (v, t)}, [(1, _GUID)])
    assert motivo is None and r["n_paths"] > 0
    assert completo.ler(r["svg"]).grupos[_GUID].vista
