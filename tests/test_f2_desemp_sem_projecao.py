# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP: `sem_projecao` pula as linhas de projecao sem guid (a tela as descarta); o desenho na tela e o mesmo."""
import ifcopenshell.guid
import pytest

import s06_t07c_aux as C
from openbim_app.desenho.cache import CacheDesenho
from openbim_app.desenho.planta import gerar_planta
from openbim_app.planta2d import completo
from openbim_app.vistas_ifc import criar_vista


def _lido(r):
    p = completo.ler(r.svg)
    return p.incompleta, {
        g: (x.classe, *([a.tolist() for a in getattr(x, c)] for c in ("corte", "vista", "hachura")))
        for g, x in p.grupos.items()
    }


@pytest.mark.parametrize("opcoes", [{}, {"componentes": True, "motor_visivel": True, "pesados": "silhueta"}, {"faixas": 2}])
def test_tela_igual_sem_projecao(opcoes):
    f, _ = C.modelo("IFC4")
    gid = criar_vista(f, "P", "PLANTA", origem=(0, 0, 1.2))
    pav = f.by_type("IfcBuildingStorey")[0]
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatingStructure=pav,
                    RelatedElements=[f.by_guid(gid)])
    base = gerar_planta(f, gid, **opcoes)
    leve = gerar_planta(f, gid, sem_projecao=True, **opcoes)
    assert _lido(base)[1]
    assert _lido(leve) == _lido(base)
    assert leve.n_paths < base.n_paths  # as linhas sem guid nao foram calculadas
    assert leve.pedido["sem_projecao"] and "sem_projecao" not in base.pedido
    assert CacheDesenho().chave(f, leve.pedido) != CacheDesenho().chave(f, base.pedido)
