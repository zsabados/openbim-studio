# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V4-C14, parte c: guarda de malhas da referencia (apagar e limpar).
Contrato e fixtures nas partes a e b.
Mutantes sobreviventes cobertos:
  S1: guarda nao remove peca apagada (ligacao.py, pop em _guarda).
  S2: _ao_limpar nao limpa a guarda (ligacao.py, _guarda.clear())."""
from test_f2_v2d_c8c_oraculo import _pastas_isoladas, erros, janela8  # noqa: F401  (fixtures)
from test_f2_v4_c14_oraculo_a import TUDO, _ref, t14  # noqa: F401  (fixture)
from test_f2_v4_c14_oraculo_b import ref  # noqa: F401  (fixture)


def test_01_apagar_referencia_tira_da_guarda_e_nao_volta_ao_religar(ref, erros):
    t, lig, w = ref, ref.lig, ref.w
    t.v.definir_selecao((t.R,))
    lig.widget.setFocus()
    w._atualizar_menu_editar()
    assert w.action_apagar.isEnabled()
    w.action_apagar.trigger()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert lig.camada.peca(t.R) is None and t.R not in set(lig.camada.consultar_caixa(*TUDO))
    lig.definir_nivel_baixo(False)
    assert lig.aguardar(15.0) and not lig.nivel_baixo_ligado()
    assert lig.camada.peca(t.Q) is None
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0) and lig.nivel_baixo_ligado()
    assert lig.camada.peca(t.R) is None and t.R not in set(lig.camada.consultar_caixa(*TUDO)), "apagada voltou como fantasma"
    _ref(lig, t.Q, t.ter)
    assert erros == []


def test_02_limpar_esvazia_a_guarda_e_religar_nao_ressuscita_modelo_velho(ref, erros):
    t, lig = ref, ref.lig
    lig.definir_nivel_baixo(False)
    assert lig.aguardar(15.0) and not lig.nivel_baixo_ligado()
    lig._ao_limpar()
    assert lig.camada.guids() == []
    lig.definir_nivel_baixo(True)
    assert lig.aguardar(15.0) and lig.nivel_baixo_ligado()
    for g in (t.R, t.Q):
        assert lig.camada.peca(g) is None, f"{g}: peca do modelo velho voltou apos limpar e ligar"
    assert set(lig.camada.consultar_caixa(*TUDO)) == set()
    assert erros == []
