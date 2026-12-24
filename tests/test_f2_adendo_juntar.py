# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adendo do PO (S05-30): "Juntar paredes" liga e desliga em paredes já criadas, pela seleção."""
from PySide6.QtCore import Qt
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import esquadrias as ES, juncoes as J
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import _w
from test_f2_s10_f_painel import _cena, app  # noqa: F401  (fixture)
from test_f2_s10_props_oraculo import esquadria


def test_desliga_e_religa_L_e_T_num_passo(app, novo):  # noqa: F811
    x = _cena(app, novo)  # x.a e x.b formam um canto
    t = _w(x, ((2, 0), (2, 3)))  # T chegando no meio da parede x.a
    pares = lambda: J.pares_unidos(x.f)
    antes = pares()
    assert {x.a, x.b} in antes and {x.a, t} in antes
    x.c.selecao_mudou([x.a])
    ck = x.p.ck_juntar
    assert not ck.isHidden() and ck.checkState() == Qt.CheckState.Checked
    rev = x.h.revisao
    ck.click()  # a contínua do T desligada também solta quem chega nela
    assert ck.checkState() == Qt.CheckState.Unchecked and not any(x.a in p for p in pares()) and len(x.passos) == 1
    with x.s.escrever(espera=0.2) as esc:  # um só desfazer devolve as duas junções
        x.h.desfazer(esc)
    x.c.selecao_mudou([x.a])
    assert pares() == antes and x.h.revisao != rev
    ck.click()
    J.nao_juntar(x.s, x.h, x.b, "fim")
    x.c.selecao_mudou([x.a, x.b])
    assert ck.checkState() == Qt.CheckState.PartiallyChecked
    ck.click()
    assert ck.checkState() == Qt.CheckState.Checked and pares() == antes


def test_X_parede_com_porta_e_varias_num_desfazer(app, novo):  # noqa: F811
    x = _cena(app, novo)
    esquadria(x, x.a, 2.0, ES.FABRICA_PORTAS[1])
    v = _w(x, ((10, 0), (14, 0)))
    w = _w(x, ((12, -2), (12, 2)))  # X
    antes = J.pares_unidos(x.f)
    assert {v, w} in antes and {x.a, x.b} in antes
    x.c.selecao_mudou([x.a, v])
    ck = x.p.ck_juntar
    ck.click()
    assert not any(x.a in p or v in p for p in J.pares_unidos(x.f)) and len(x.passos) == 1
    with x.s.escrever(espera=0.2) as esc:
        x.h.desfazer(esc)
    assert J.pares_unidos(x.f) == antes
    x.c.selecao_mudou([x.a])
    x.p.campos["altura"].setText("abc")
    ck.click()
    assert ck.checkState() == Qt.CheckState.Checked and x.p.campos["altura"].text() == "abc"
