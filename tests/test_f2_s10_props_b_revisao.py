# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S10-B, itens da revisão sem oráculo: troca de tipo da parede com desenho próprio; vão acima da porta."""
import pytest

from openbim_app import esquadrias as ES, paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, _abrir, _w
from test_f2_s10_props_oraculo import _limpa, esquadria, geo, ler, pe, recusa, tipo_esq  # noqa: F401  (_limpa: autouse)
from test_f2_s10_props_oraculo_b2 import _desenhar


def test_trocar_tipo_da_parede_nao_redesenha_porta_propria(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    p = esquadria(x, a, 2.0)
    _desenhar(x, p, "varios_itens")
    t = PA.criar_tipo(x.s, x.h, "P25", 0.25, "Tijolo")
    c = ler(x, a)["tipo"]
    assert not c.editavel and c.motivo and c.valor == geo(x, a).tipo
    recusa(x, pe().PropriedadeInvalida, a, tipo=t)


@pytest.mark.parametrize("nome,larg,alt", [("Alta", 0.8, 2.5), ("Larga", 0.9, 2.1), ("Mais que a parede", 0.8, 3.0)])
def test_porta_com_janela_acima_nao_cresce(novo, nome, larg, alt):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    p = esquadria(x, a, 2.0)
    j = esquadria(x, a, 3.4, ("Baixa", 0.6, 0.4, "Alumínio"), 2.2)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="janela sobre a porta"):  # o programa não cria assim
        ES.N._mover(esc.arquivo, [x.f.by_guid(j).FillsVoids[0].RelatingOpeningElement.GlobalId], (-1.4 * x.k, 0.0, 0.0))
    assert ES.ler(x.f, j).pos_m == pytest.approx(2.0, abs=1e-6)
    t = ES.criar_tipo(x.s, x.h, "porta", nome, larg, alt, "Madeira")
    for c in (False, True):
        assert not isinstance(recusa(x, pe().PropriedadeInvalida, p, tipo=t, continuar=c), pe().PrecisaContinuar)
