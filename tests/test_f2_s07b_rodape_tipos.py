# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S07b rodape: perfis e tipos (a geometria e o oraculo entram com o motor)."""
import pytest
from openbim_app import forros
from openbim_app import rodapes_tipos as T
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401


@pytest.mark.parametrize("esq", ["IFC4", "IFC2X3"])
def test_criar_e_listar_tipo(novo, esq):
    x = novo(casa(esq))
    g = T.criar_tipo(x.s, x.h, "Meu", "chanfrado", 0.10, 0.02, 0.012, "MDF")
    [t] = T.listar_tipos(x.f)
    assert (t.guid, t.nome, t.perfil, t.material, t.editavel) == (g, "Meu", "chanfrado", "MDF", True)
    assert (t.altura, t.espessura, t.raio) == pytest.approx((0.10, 0.02, 0.012))
    assert forros.listar_tipos(x.f) == []
    with pytest.raises(T.RodapeInvalido, match="repetido"):
        T.criar_tipo(x.s, x.h, "Meu", "reto", 0.07, 0.015, 0.0, "MDF")


def test_perfil_e_recusas():
    assert T.perfil_pontos("reto", 0.07, 0.015, 9.0) == [(0.0, 0.0), (0.015, 0.0), (0.015, 0.07), (0.0, 0.07)]
    assert len(T.perfil_pontos("boleado", 0.07, 0.01, 0.01)) == 11  # raio == espessura nao repete o ponto de tras
    for ruim in (("reto", 0.0, 0.01, 0.0), ("chanfrado", 0.07, 0.015, 0.016), ("friso", 0.03, 0.02, 0.01)):
        with pytest.raises(T.RodapeInvalido):
            T.perfil_pontos(*ruim)
