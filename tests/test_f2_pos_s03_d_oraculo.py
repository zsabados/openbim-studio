# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-POS-S03-D (só o autor do oráculo edita): Inserir ignora os níveis que o MESMO plano apaga (achado 2 do C5b0).
  montar3(1000): N0 0, N1 3000 (o do meio), N2 6000. Apagar(N1 -> N0) e Inserir acima de N0 no mesmo plano, em qualquer
  ordem: cota igual à do apagado (3000) ou entre ele e o de cima (4500) e nome igual ao do apagado ("N1") APLICAM em 1 passo;
  níveis finais N0, novo, N2; peças do apagado no destino sem sair do lugar; arquivo limpo. Hoje: com Inserir antes do
  Apagar, recusa indevida (a cota do N1 ainda conta).
  Recusa legítima continua (as duas ordens): cota empatada com nível que FICA, passar nível que FICA, nome de nível que FICA."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import aplicar, novo  # noqa: F401  (novo: fixture)
from test_f2_s03_c2b_oraculo import _recusa
from test_f2_s03_c3_oraculo import _nv, guids, limpo, montar3, mundo, no_lugar, obj, um_passo


@pytest.mark.parametrize("ordem", ["apagar_antes", "inserir_antes"])
@pytest.mark.parametrize("nome,cota", [("Novo", 3000.0), ("N1", 3000.0), ("Novo", 4500.0), ("N1", 4500.0)])
def test_inserir_ignora_apagado(novo, ordem, nome, cota):
    N, f = _nv(), montar3(1000)
    m, g = novo(f), guids(f)
    ap, ins = N.Apagar(g["N1"], g["N0"]), N.Inserir(g["N0"], True, nome, cota)
    plano, antes, foto = ([ap, ins] if ordem == "apagar_antes" else [ins, ap]), mundo(f), m.foto()
    assert N.previa(f, plano).transferidos[g["N1"]] > 0
    assert aplicar(m, *plano) is not None
    ns = N.ler_niveis(f)
    assert [(n.nome, n.cota) for n in ns] == [("N0", pytest.approx(0.0)), (nome, pytest.approx(cota)), ("N2", pytest.approx(6000.0))]
    assert ns[1].guid not in g.values() and obj(f, "N2").GlobalId == g["N2"]
    no_lugar(f, antes, {g["N1"]}, 1000)
    limpo(f)
    um_passo(m, foto)


@pytest.mark.parametrize("ordem", ["apagar_antes", "inserir_antes"])
@pytest.mark.parametrize("caso", ["empata", "passa", "nome"])
def test_recusa_com_nivel_que_fica(novo, ordem, caso):  # apaga N2; N1 (3000) e N0 ficam
    N, f = _nv(), montar3(1000)
    m, g = novo(f), guids(f)
    ins = {"empata": N.Inserir(g["N0"], True, "Novo", 3000.0), "passa": N.Inserir(g["N0"], True, "Novo", 4500.0),
           "nome": N.Inserir(g["N1"], True, "N0", 4500.0)}[caso]
    ap = N.Apagar(g["N2"], g["N1"])
    _recusa(m, [ap, ins] if ordem == "apagar_antes" else [ins, ap])
