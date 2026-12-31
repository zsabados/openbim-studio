# SPDX-License-Identifier: AGPL-3.0-or-later
"""Parede solta movida até o meio de uma parede com rodapé corta o rodapé dela (e afastar devolve)."""
from openbim_app import edicao as ED, paredes as PA, rodapes as RO
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import _niveis
from test_f2_s07b_rodape_oraculo import RETO, _manchas


def test_parede_que_encosta_no_meio_corta_o_rodape(novo):  # noqa: F811
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    q = ((0.0, 0.0), (6.0, 0.0), (6.0, 4.0), (0.0, 4.0))
    ws = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp), juntar=True) for a, b in zip(q, q[1:] + q[:1])]
    rods = RO.criar(x.s, x.h, RO.faces_do_comodo(f, n0, (3.0, 2.0)), fabrica=RETO)
    [r] = [g for g in rods if RO.ler(f, g).parede == ws[0]]
    solta = PA.criar(x.s, x.h, PA.Geo(n0, (3.0, 1.0), (3.0, 3.0), 0.0, 2.8, 0.15, "eixo", tp))
    assert len(_manchas(x.f, r)) == 1
    ED.mover(x.s, x.h, [solta], (0.0, -1.0, 0.0))  # a ponta chega ao eixo da parede de baixo
    assert len(_manchas(x.f, r)) == 2
    ED.mover(x.s, x.h, [solta], (0.0, 1.0, 0.0))
    assert len(_manchas(x.f, r)) == 1
