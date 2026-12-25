# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-janela-corte: no corte, porta e janela vistas de frente se clicam, no meio e no contorno do vão.
Retângulo de paredes 6 x 3 m, porta (x = 2) e janela (x = 4) padrão na parede de cima (y = 1,5); geometria real do IFC.
Vista de dentro (y = 0, olhando +y) e de fora (y = 3, olhando -y)."""
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import esquadrias as ES, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    _aguardar, _pastas_isoladas, base, clicar, completa, erros, gravar, janela7)
from test_f2_v2d_c7_oraculo import parede

# pontos do mundo (x, z) na parede de cima
MEIO = {"janela": (4.0, 1.6), "porta": (2.0, 1.05)}
BORDA = {"janela": (3.7, 1.6), "porta": (1.65, 1.05)}  # lado esquerdo do vão (porta 70, janela 60)
PAREDE = (3.0, 1.0)


@pytest.fixture
def casa(base):
    t = base
    ws = [parede(t, a, b) for a, b in (((0, -1.5), (6, -1.5)), ((6, -1.5), (6, 1.5)),
                                       ((6, 1.5), (0, 1.5)), ((0, 1.5), (0, -1.5)))]
    pr, barra = t.w.projeto, t.w.barra_esquadria
    t.g = {"parede": ws[2], "parede_frente": ws[0]}
    for cat, pos in (("janela", 2.0), ("porta", 4.0)):  # a parede vai de x = 6 para x = 0
        barra.recarregar(cat, [], "m")  # tipo, medidas e peitoril padrão do programa
        larg, alt = barra.dimensoes()
        geo = ES.GeoEsquadria(cat, ws[2], pos, larg, alt, barra.peitoril(), True, True, None)
        t.g[cat] = ES.criar(pr.sessao, pr.historico, geo, fabrica=barra.fabrica())
        t.w._ao_criar_esquadria(t.g[cat], ws[2])
    assert t.w.aguardar_3d(15.0) and set(t.g.values()) <= set(t.v._caixas)
    return t


def abrir(t, y, lado):
    gid = gravar(t, lambda f: V.criar_corte(f, "Corte B", (-2.0, y), (8.0, y), (0.0, lado), 6.0, (-5.0, 8.0)))[0]
    t.w.abrir_planta({"gid": gid, "nome": "Corte B", "tipo": "CORTE", "escala": None})
    QApplication.processEvents()
    lig = t.w.ligacao_ativa()
    assert lig.gid == gid and _aguardar(lig.pronta, 15.0)
    return completa(lig)


def clique_em(t, lig, x, z, y=1.5):
    """Clica onde o ponto (x, y, z) do modelo aparece no corte; devolve os nomes do que ficou marcado."""
    q = lig.quadro()
    u, v = (np.array((q.u, q.v)) @ (np.array((x, y, z)) - lig._desl_3d() - q.origem)).tolist()
    lig.widget.definir_vista((u, v), 0.005)  # 5 px de folga do clique = 2,5 cm
    clicar(lig, u, v)
    nomes = {g: n for n, g in t.g.items()}
    return [nomes.get(g, g) for g in lig.widget._sel]


VISTAS = pytest.mark.parametrize("y,lado", [(0.0, 5.0), (3.0, -5.0)], ids=["de_dentro", "de_fora"])


@VISTAS
@pytest.mark.parametrize("onde", [MEIO, BORDA], ids=["meio", "borda"])
@pytest.mark.parametrize("peca", ["janela", "porta"])
def test_clique_na_esquadria_marca_a_esquadria(casa, erros, y, lado, onde, peca):
    lig = abrir(casa, y, lado)
    assert clique_em(casa, lig, *onde[peca]) == [peca]
    assert erros == []


@VISTAS
def test_clique_na_parede_fora_do_vao_marca_a_parede(casa, erros, y, lado):
    lig = abrir(casa, y, lado)
    assert clique_em(casa, lig, *PAREDE) == ["parede"]
    assert erros == []


@pytest.mark.parametrize("peca", ["janela", "porta"])
def test_esquadria_tapada_por_outra_parede_nao_se_clica(casa, peca):
    """Guarda da correção: com a parede de baixo na frente, o clique é dela, não da esquadria escondida."""
    lig = abrir(casa, -3.0, 5.0)
    for onde in (MEIO, BORDA):
        assert clique_em(casa, lig, *onde[peca], y=-1.5) == ["parede_frente"]
