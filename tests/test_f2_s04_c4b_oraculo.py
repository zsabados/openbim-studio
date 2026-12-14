# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C4b (Opus; só o Opus edita): invertidas I1-I5 (spec F2-S04 §3.4, decisão 9) e apagar parede (§3.1).
API e fixtures: docstring de test_f2_s04_c4a_oraculo. Além dela:
  Invertida = topo preso com altura calculada < 0,01 m (0,01 exato não é). niveis.previa(..., lateral).invertidas lista quem
      fica invertida depois do plano. Continuar = aplicar: a invertida mantém o Depth anterior e o registro passa a
      "invertida": true, no mesmo passo; quando a altura volta a >= 0,01 m, o Depth é recalculado e "invertida" volta a false.
      Desistir = não chamar aplicar: previa não muda nada nem cria passo.
  edicao.apagar(sessao, historico, guids): o registro "paredes" de cada parede apagada sai no mesmo passo; o das outras fica."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c4a_oraculo import ESQ, NOME, _nv, alt, aplicar, cod, nada, novo, parede, passos, reg, um_passo, valido  # noqa: F401

# caso: (base da parede, nível que muda "só este", cota nova em m, cota do Térreo depois, invertida?)
CASOS = {"I1_topo_desce": (0.0, "Cobertura", 0.005, 0.0, True),
         "I2_base_sobe_com_base": (0.5, "Térreo", 2.6, 2.6, True),
         "I3_quase_empate": (0.0, "Térreo", 2.995, 2.995, True),
         "limite_1cm": (0.0, "Térreo", 2.99, 2.99, False)}


@pytest.mark.parametrize("caso", list(CASOS))
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_invertidas(novo, esquema, unidade, caso):
    N, m = _nv(), novo(esquema, unidade)
    base, quem, cota, ter, inv = CASOS[caso]
    k, g, h = m.k, parede(m, preso=True, base=base), parede(m, p1=(0.0, 0.0), p2=(3.0, 0.0))
    alt0, c = alt(m, g), nivel(m.f, "Cobertura").GlobalId
    plano = [N.MudarCota(nivel(m.f, quem).GlobalId, cota * k, False)]
    antes, n = m.foto(), passos(m)
    pv = N.previa(m.f, plano, lateral=m.lat)
    nada(m, antes, n)  # Desistir: nada muda, nenhum passo
    assert pv.invertidas == (((g, NOME),) if inv else ()) and pv.soltas == ()
    aplicar(m, *plano)  # Continuar
    um_passo(m, antes, "Editar níveis")
    alto = (min(3.0, cota) if quem == "Cobertura" else 3.0) - ter - base
    assert reg(m, g) == {"versao": 1, "topo_nivel": c, "invertida": inv}
    assert alt(m, g) == (alt0 if inv else pytest.approx(alto * k, abs=1e-6 * k)), "invertida mantém o Depth anterior"
    assert alt(m, h) == pytest.approx(2.8 * k, abs=1e-6 * k)
    plano = [N.MudarCota(c, 5.0 * k, True)]  # volta a ter folga
    assert N.previa(m.f, plano, lateral=m.lat)[3:] == ((), ())
    aplicar(m, *plano)
    assert reg(m, g)["invertida"] is False and alt(m, g) == pytest.approx((5.0 - ter - base) * k, abs=1e-6 * k), "recalcula ao voltar"
    valido(m.f)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_inserir_e_apagar_topo_nao_invertem(novo, esquema, unidade):  # I4, I5
    N, m = _nv(), novo(esquema, unidade)
    k, g = m.k, parede(m, preso=True, base=2.0)
    c, t = nivel(m.f, "Cobertura").GlobalId, nivel(m.f, "Térreo").GlobalId
    antes, n = m.foto(), passos(m)
    assert N.previa(m.f, [N.Inserir(t, True, "Meio", 2.5 * k)], lateral=m.lat)[3:] == ((), ())
    assert N.previa(m.f, [N.Apagar(c, None)], lateral=m.lat)[3:] == ((), ((g, NOME),))
    nada(m, antes, n)
    aplicar(m, N.Inserir(t, True, "Meio", 2.5 * k))
    assert reg(m, g)["invertida"] is False and alt(m, g) == pytest.approx(1.0 * k, abs=1e-6 * k)
    aplicar(m, N.Apagar(c, None))
    assert reg(m, g) is None and alt(m, g) == pytest.approx(1.0 * k, abs=1e-6 * k)
    valido(m.f)


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_apagar_parede_leva_o_registro(novo, esquema, unidade):
    from openbim_app import edicao as E
    m = novo(esquema, unidade)
    g, h, x = parede(m, preso=True), parede(m, preso=True, p1=(0.0, 0.0), p2=(3.0, 0.0)), parede(m, p1=(0.0, 1.0), p2=(3.0, 1.0))
    antes = m.foto()
    E.apagar(m.s, m.h, [g])
    um_passo(m, antes, "Apagar 1 parede")
    assert m.lat.ids("paredes") == [cod(h)] and reg(m, h)["topo_nivel"] == nivel(m.f, "Cobertura").GlobalId
    antes = m.foto()
    E.apagar(m.s, m.h, [x])  # sem registro: lateral igual
    um_passo(m, antes, "Apagar 1 parede")
    assert m.lat.ids("paredes") == [cod(h)]
    antes, n = m.foto(), passos(m)
    E.apagar(m.s, m.h, ["0" * 22, nivel(m.f, "Térreo").GlobalId])  # nada apagável: sem passo
    nada(m, antes, n)
    E.apagar(m.s, m.h, [h])
    assert m.lat.ids("paredes") == []
    valido(m.f)
