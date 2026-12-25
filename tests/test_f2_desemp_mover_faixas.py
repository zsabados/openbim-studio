# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP-MOVER: planta em faixas tem de dizer quais pecas o motor desenhou; `[]` falso liberava o parcial."""
from obim_geometria import desenho as D, faixas


def test_faixas_junta_motor_pecas_dos_filhos(monkeypatch):
    monkeypatch.setattr(faixas, "rodar_filho", lambda q: {"ok": True, "svg": "<svg></svg>",
                                                          "motor_pecas": [i for i, _ in q["elementos"]]})
    monkeypatch.setattr(faixas, "unir_planta", lambda svgs: svgs[0])
    pedido = {"elementos": [[1, "a"], [2, "b"]], "threads": 2, "motor_visivel": True,
              "caixas_coords": {1: (0, 0, 0, 1, 1, 1), 2: (10, 0, 0, 11, 1, 1)}}
    r = D._planta_em_faixas(pedido, None, 2)
    assert r["ok"] and sorted(r["motor_pecas"]) == [1, 2]
    del pedido["motor_visivel"]
    assert "motor_pecas" not in D._planta_em_faixas(pedido, None, 2)
