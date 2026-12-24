# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S10-D: decisões do PO de 23/12 (rodapé fica no piso; parede selecionada leva porta e rodapé)."""
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, _abrir, _w
from test_f2_s10_props_oraculo import esquadria, ler, mudar, um_passo
from test_f2_s10_props_oraculo_d import _em
from test_f2_s10_props_oraculo_d2 import n1_de, no_z, rodape


def test_rodape_fica_no_piso_e_volta(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    r = rodape(x, a)
    for base, z in ((-0.2, 0.0), (0.0, 0.0), (0.4, 0.4), (-0.2, 0.0)):
        mudar(x, a, deslocamento=base)
        no_z(x, r, z)


def test_parede_com_porta_e_rodape_selecionados_leva_tudo(novo):  # noqa: F811
    x = _abrir(novo)
    n1, a = n1_de(x), _w(x, A)
    gs = (a, esquadria(x, a, 2.0), rodape(x, a))
    assert ler(x, *gs)["nivel"].editavel and not ler(x, *gs[1:])["nivel"].editavel
    antes = x.foto()
    mudar(x, gs, nivel=n1)
    assert [_em(x, g) for g in gs] == [n1] * 3
    um_passo(x, antes)


def test_rodape_nunca_desce_do_piso(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A, base=0.4)
    r = rodape(x, a)  # nasce no piso, mesmo com a parede acima
    mudar(x, a, deslocamento=0.0)
    no_z(x, r, 0.0)
