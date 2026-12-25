# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-janela-corte: na borda da peça que está na frente, e logo para dentro dela, o clique é dela, não da janela de trás.
Primeiro no programa (casa do oráculo da janela no corte), depois no motor, com a conta à mão: u = x, v = z, olhando +y."""
import pytest

from openbim_app.planta2d import selecao2d
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b2_oraculo import camada, cx, malha, solido
from test_f2_v2d_b3_oraculo import _pastas_isoladas, base, erros, janela7  # noqa: F401  (fixtures)
from test_f2_v2d_c7_oraculo import parede
from test_f2_v2d_janela_corte import abrir, casa, clique_em  # noqa: F401  (casa: fixture)

MPP = 0.005  # m por px: os 5 px de folga do clique = 2,5 cm
PARA_DENTRO = pytest.mark.parametrize("d", [0.0, 0.01, 0.02])  # m, da borda para dentro da peça da frente


@PARA_DENTRO
def test_programa_borda_da_parede_que_tapa_meia_janela(casa, erros, d):
    """Parede solta de x = 3 a 4 em y = 0,8: tapa a metade esquerda da janela (x de 3,7 a 4,3)."""
    casa.g["frente"] = parede(casa, (3.0, 0.8), (4.0, 0.8))
    assert casa.w.aguardar_3d(15.0)
    lig = abrir(casa, 0.0, 5.0)
    assert clique_em(casa, lig, 4.0 - d, 1.6, y=0.8) == ["frente"]
    assert clique_em(casa, lig, 4.15, 1.6) == ["janela"]  # a metade livre continua clicável
    assert erros == []


def cena(frente=None, janela=(-.5, .5, 1, 2.1)):
    """Parede com vão de x -0,5 a 0,5 e z 1 a 2,1; janela no meio da espessura; `frente` mais perto de quem olha."""
    x0, x1, z0, z1 = janela
    pecas = {"parede": solido((-4, -.5, .5, 4), (3, 3.15), (0, 1, 2.1, 2.8), {(1, 0, 1)}),
             "janela": malha(cx(x0, x1, 3.05, 3.1, z0, z1), eh_esquadria=True)}
    return camada(pecas | ({"frente": frente} if frente else {}))


def marca(c, u, v):
    return selecao2d.candidatos(c, u, v, MPP)[0].guid


@PARA_DENTRO
@pytest.mark.parametrize("lado", [1, -1], ids=["pilar_a_esquerda", "pilar_a_direita"])
def test_borda_do_pilar_que_tapa_meia_janela(lado, d):
    c = cena(cx(*sorted((-2 * lado, 0)), 1, 1.2, 0, 2.8))
    assert marca(c, -d * lado, 1.5) == "frente"
    assert marca(c, .25 * lado, 1.5) == "janela"


@PARA_DENTRO
@pytest.mark.parametrize("u,v,du,dv", [(-.3, 1.5, -1, 0), (.3, 1.5, 1, 0), (0, 1.2, 0, -1), (0, 1.9, 0, 1)],
                         ids=["esquerda", "direita", "baixo", "cima"])
def test_borda_do_vao_da_parede_da_frente(u, v, du, dv, d):
    """Vão de 0,6 x 0,7 m, menor que a janela de trás: do contorno da janela não se vê nada, só o miolo."""
    c = cena(solido((-4, -.3, .3, 4), (1, 1.15), (0, 1.2, 1.9, 2.8), {(1, 0, 1)}))
    assert marca(c, u + du * d, v + dv * d) == "frente"
    assert marca(c, 0, 1.5) == "janela"


def test_guarda_caixilho_embutido_na_parede_continua_clicavel():
    """Janela 5 cm maior que o vão em cada lado: o contorno fica dentro da parede, mas o miolo se clica."""
    assert marca(cena(janela=(-.55, .55, .95, 2.15)), 0, 1.5) == "janela"
