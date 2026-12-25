# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-janela-corte: quando só um lado do contorno da janela fica à vista, o miolo visível continua clicável.
Primeiro no programa (varanda na frente da janela), depois no motor, com a conta à mão: u = x, v = z, olhando +y."""
import pytest

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b2_oraculo import solido
from test_f2_v2d_b3_oraculo import _pastas_isoladas, base, erros, janela7  # noqa: F401  (fixtures)
from test_f2_v2d_c7_oraculo import parede
from test_f2_v2d_janela_corte import abrir, casa, clique_em  # noqa: F401  (casa: fixture)
from test_f2_v2d_janela_corte_borda import cena, marca


@pytest.mark.parametrize("x,quem", [(3.71, "janela"), (3.8, "janela"), (3.85, "janela"), (3.9, "janela"),
                                    (4.0, "lado"), (4.01, "lado"), (4.02, "lado")])
def test_programa_janela_atras_da_varanda(casa, erros, x, quem):
    """Guarda-corpo até 1,3 m, viga a partir de 1,9 m, parede de x = 4 em diante; janela de x = 3,7 a 4,3.
    Vê-se x de 3,7 a 4 e z de 1,3 a 1,9: do contorno da janela, só o lado esquerdo."""
    casa.g["guarda"] = parede(casa, (1.0, 0.8), (4.0, 0.8), altura=1.3)
    casa.g["viga"] = parede(casa, (1.0, 0.8), (4.0, 0.8), base=1.9, altura=0.9)
    casa.g["lado"] = parede(casa, (4.0, 0.8), (5.5, 0.8))
    assert casa.w.aguardar_3d(15.0)
    lig = abrir(casa, 0.0, 5.0)
    assert clique_em(casa, lig, x, 1.6, y=0.8 if quem == "lado" else 1.5) == [quem]
    assert erros == []


def frente(xs, zs, vazios):
    return solido(xs, (1, 1.15), zs, vazios)


# vão da parede da frente que pega um lado só da janela (u de -0,5 a 0,5; v de 1 a 2,1) e passa dele para fora
UM_LADO = {
    "esquerda": ((-4, -.8, 0, 4), (0, 1.2, 1.9, 2.8), (-.25, 1.5), (0, 1.5), (1, 0)),
    "direita": ((-4, 0, .8, 4), (0, 1.2, 1.9, 2.8), (.25, 1.5), (0, 1.5), (-1, 0)),
    "baixo": ((-4, -.3, .3, 4), (0, .7, 1.6, 2.8), (0, 1.3), (0, 1.6), (0, 1)),
    "cima": ((-4, -.3, .3, 4), (0, 1.5, 2.4, 2.8), (0, 1.8), (0, 1.5), (0, -1)),
}


@pytest.mark.parametrize("lado", UM_LADO)
def test_miolo_com_um_lado_so_do_contorno_a_vista(lado):
    xs, zs, miolo, _, _ = UM_LADO[lado]
    assert marca(cena(frente(xs, zs, {(1, 0, 1)})), *miolo) == "janela"


@pytest.mark.parametrize("d", [0.0, 0.01, 0.02])  # m, da borda para dentro da peça da frente
@pytest.mark.parametrize("lado", UM_LADO)
def test_borda_da_frente_com_um_lado_so_e_da_frente(lado, d):
    xs, zs, _, (u, v), (du, dv) = UM_LADO[lado]
    assert marca(cena(frente(xs, zs, {(1, 0, 1)})), u + du * d, v + dv * d) == "frente"


def test_lado_num_vao_e_miolo_noutro_os_dois_se_clicam():
    """Vão de u -0,8 a -0,3 mostra o lado esquerdo da janela; o de u 0 a 0,3 mostra só miolo; entre eles, a parede."""
    c = cena(frente((-4, -.8, -.3, 0, .3, 4), (0, 1.2, 1.9, 2.8), {(1, 0, 1), (3, 0, 1)}))
    assert [marca(c, u, 1.5) for u in (-.4, .15)] == ["janela", "janela"]
    assert [marca(c, u, 1.5) for u in (-.29, -.01, .31)] == ["frente"] * 3
