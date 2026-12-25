# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C5: desenho 2D do IFC para a aba da vista. `ler` e `guids` rodam sob `sessao.ler`; `na_cena` na tela."""
import ifcopenshell.util.placement as UP
import ifcopenshell.util.unit as UU
import numpy as np

from openbim_app import desenho2d
from openbim_app.planta2d.desenho2d_estilo import Desenho


def guids(a) -> set:
    """Todos os desenhos nossos do arquivo, de qualquer vista."""
    return {o.GlobalId for o in desenho2d.ceder(a.by_type("IfcAnnotation")) if desenho2d.eh_desenho(o)}


def _eixos(a, vista):
    M = UP.get_local_placement(a.by_guid(vista).ObjectPlacement)
    return M[:2, 3] * UU.calculate_unit_scale(a), M[:2, :2]


def para_vista(a, vista, mundo) -> list:
    """Inverso de `ler`: pontos do mundo (m) nos eixos (u, v) da vista."""
    origem, giro = _eixos(a, vista)
    return [tuple(p) for p in ((np.asarray(mundo, float) - origem) @ giro).tolist()]


def vetor_para_vista(a, vista, vetor) -> tuple:
    """Vetor do mundo (m) nos eixos (u, v) da vista: a origem nao entra."""
    return tuple((np.asarray(vetor[:2], float) @ _eixos(a, vista)[1]).tolist())


def ler(a, vista) -> tuple:
    """Desenhos da vista na ordem de criação, ainda no mundo (m): ((guid, classe, xy, tipo, preenchimento), ...)."""
    lidos = desenho2d.ler_desenhos(a, vista)
    if not lidos:
        return ()
    origem, giro = _eixos(a, vista)
    saida = []
    for d in lidos:
        tipo, preenchimento = d.tipo, None
        if d.classe == "area":
            tipo, preenchimento = d.contorno, {"linhas_45": "45"}.get(d.tipo, d.tipo)
        saida.append((d.guid, d.classe, np.asarray(d.pontos) @ giro.T + origem, tipo, preenchimento))
    return tuple(saida)


def na_cena(lidos, desl) -> tuple:
    """Para a pintura: mundo menos o deslocamento da cena."""
    d = np.asarray(desl[:2], float)
    return tuple(Desenho(g, c, tuple(map(tuple, (xy - d).tolist())), t, p) for g, c, xy, t, p in lidos)
