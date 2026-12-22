# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-DESEMP: completo que chega antes dos materiais: a hachura e calculada no fundo, nunca na thread da tela."""
import threading

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_c8c_oraculo import _pastas_isoladas, com_cena, erros, janela8, svg_de  # noqa: F401


def test_materiais_depois_do_completo_nao_calculam_hachura_na_tela(com_cena, monkeypatch, erros):
    from openbim_app.planta2d import vista
    t, lig, ger = com_cena, com_cena.lig, com_cena.ger
    original, na_tela = vista._hachura_do_grupo, []

    def espiao(*a):
        na_tela.append(threading.current_thread() is threading.main_thread())
        return original(*a)
    monkeypatch.setattr(vista, "_hachura_do_grupo", espiao)
    lig.materiais.clear()  # o completo chega antes da carga dos materiais
    (p0,) = ger.da_vista(lig.gid)
    ger.responder(p0, svg_de(lig))
    assert lig.aguardar(15.0)
    mat = ("Concreto", "concrete", [], None)
    lig.materiais.update({t.A: mat, t.B: mat})
    lig._trocar()  # o que aplicar() faz quando a carga chega
    assert lig.aguardar(15.0)
    for g in (t.A, t.B):
        e = lig.widget._hach_comp[g]
        assert e[1] == mat and e[3] is not None, "hachura final com o material certo"
    assert na_tela and not any(na_tela), "hachura calculada na thread da tela"
    assert erros == []
