# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adendo do PO (S05-30): "Juntar paredes" liga e desliga em paredes já criadas, pela seleção."""
from PySide6.QtCore import Qt
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import juncoes as J
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import _w
from test_f2_s10_f_painel import _cena, app  # noqa: F401  (fixture)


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
