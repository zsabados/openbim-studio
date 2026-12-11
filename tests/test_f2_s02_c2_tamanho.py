# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S02-C2: a caixa da planta mede 10 x 10 x 3 m e nasce na cota do pavimento, em mm e em m."""
import dataclasses

import ifcopenshell.util.unit as UU
import pytest

from openbim_app import novo_projeto as np
from openbim_app import vistas_ifc


@pytest.mark.parametrize("unidade", ["MILLIMETRE", "METRE"])
def test_caixa_da_planta_em_metros(unidade):
    m = dataclasses.replace(np.ler_modelo(np.PASTA_MODELOS / "brasil.json"), length_unit=unidade)
    f = np.construir(m, "X", "pt_BR")
    escala = UU.calculate_unit_scale(f)
    vistas = sorted(vistas_ifc.listar_vistas(f), key=lambda v: v["origem"][2])
    for v in vistas:
        assert [x * escala for x in v["tamanho"]] == pytest.approx([10, 10, 3])
    assert [v["origem"][2] * escala for v in vistas] == pytest.approx([p["elevation"] for p in m.storeys])
