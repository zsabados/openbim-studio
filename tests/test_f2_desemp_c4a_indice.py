# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP-C4a: peca de caixa enorme nao enche a memoria do indice em grade."""
import numpy as np

from openbim_app.planta2d import leve


def test_peca_de_quilometros_fica_fora_da_grade_e_continua_consultavel():
    c = leve.CamadaLeve("n", 1.2, (0.0, 3.0))
    v = np.array([(0, 0, 0), (50_000, 0, 0), (50_000, 50_000, 0)], float)  # 1e8 celulas de 5 m
    c.adicionar({"g": leve.Malha(v, np.array([(0, 1, 2)]), "n")})
    assert not c._grade and c.consultar_caixa(10, -1, 11, 1) == ["g"] and c.consultar_caixa(-9, -9, -8, -8) == []
    c.transladar(["g"], (1.0, 0.0))
    c.remover(["g"])
    assert c.consultar_caixa(10, -1, 11, 1) == []
