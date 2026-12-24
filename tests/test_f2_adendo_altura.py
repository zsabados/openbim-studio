# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adendo do PO (S04-6): um só campo "Altura", com "Altura fixa" (valor) ou "Até nível" (nível à escolha)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import niveis as N, paredes as PA
from openbim_app.viewport import parede_opcoes as PO
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (fixture)
from test_f2_s10_f_painel import _cena, app  # noqa: F401  (fixture)
from test_f2_s10_props_oraculo import geo


def _mais_um_nivel(x):
    cob = N.ler_niveis(x.f)[-1]
    N.aplicar(x.s, x.h, [N.Inserir(cob.guid, True, "Caixa", cob.cota + 1500.0)])
    return N.ler_niveis(x.f)


def _escolher(c, texto):
    i = c.findText(texto)
    assert i >= 0 and c.isEnabled()
    c.setCurrentIndex(i)
    c.activated.emit(i)


def test_painel_um_campo_so_e_escolhe_o_nivel(app, novo):  # noqa: F811
    x = _cena(app, novo)
    terreo, cob, caixa = _mais_um_nivel(x)
    x.c.selecao_mudou([x.a])
    ed, modo, ate = x.p.campos["altura"], x.p.cmb_modo, x.p.cmb_ate
    assert x.pp.painel_parede.rad_fixa.isHidden() and x.pp.painel_parede.rad_nivel.isHidden()
    assert not ed.isHidden() and not modo.isHidden() and ate.isHidden()
    _escolher(modo, "Até nível")
    assert ed.isHidden() and ate.currentText() == cob.nome and geo(x, x.a).altura == pytest.approx(3.0)
    _escolher(ate, "Caixa")
    assert ate.currentText() == "Caixa" and geo(x, x.a).altura == pytest.approx(4.5) and len(x.passos) == 2
    PA.mudar(x.s, x.h, x.a, linha="esquerda")  # outra edição não troca o nível escolhido
    x.c.selecao_mudou([x.a])
    assert ate.currentText() == "Caixa"
    _escolher(x.p.combos["nivel"], cob.nome)  # sobe a base: o topo escolhido fica
    assert ate.currentText() == "Caixa" and geo(x, x.a).altura == pytest.approx(1.5)
    _escolher(modo, "Altura fixa")
    assert not ed.isHidden() and ate.isHidden() and geo(x, x.a).altura == pytest.approx(1.5)
    with pytest.raises(PA.ParedeInvalida):
        PA.mudar(x.s, x.h, x.a, topo_nivel=terreo.guid)  # nível abaixo da base
    x.c.selecao_mudou([x.a, x.b])
    assert modo.isHidden() and ate.isHidden() and not ed.isHidden()


def test_barra_escolhe_o_nivel_do_topo(app, novo):  # noqa: F811
    x = _cena(app, novo)
    terreo, cob, caixa = _mais_um_nivel(x)
    b = PO.BarraOpcoesParede()
    b.recarregar(PO.ler_niveis_validos(x.s), PO.ler_tipos(x.s))
    assert b.topo_nivel() is None and b._cb_ate.isHidden()
    b.definir_topo_preso(True)
    assert b.topo_nivel() == cob.guid and b._ed.isHidden() and not b._cb_ate.isHidden()
    _escolher(b._cb_ate, "Caixa")
    assert b.topo_nivel() == caixa.guid
    g = PA.criar(x.s, x.h, b.molde()._replace(p1=(0, 8), p2=(4, 8)), b.topo_preso(), topo_nivel=b.topo_nivel())
    assert geo(x, g).altura == pytest.approx(4.5)
    b.definir_nivel(cob.guid)
    assert b.topo_nivel() == caixa.guid
    b.definir_nivel(caixa.guid)  # sem nível acima: volta à altura fixa
    assert b.topo_nivel() is None and not b._ed.isHidden()


def test_altura_invalida_nao_troca_o_modo_e_desfazer_e_nivel_movido_seguem(app, novo):  # noqa: F811
    x = _cena(app, novo)
    terreo, cob, caixa = _mais_um_nivel(x)
    x.c.selecao_mudou([x.a])
    ed, modo = x.p.campos["altura"], x.p.cmb_modo
    ed.setText("abc")
    _escolher(modo, "Até nível")
    assert modo.currentText() == "Altura fixa" and ed.text() == "abc" and not x.p.lbl_erro.isHidden()
    ed.setText("2,80")
    PA.mudar(x.s, x.h, x.a, topo_nivel=caixa.guid)
    assert geo(x, x.a).altura == pytest.approx(4.5)
    with x.s.escrever(espera=0.2) as esc:
        x.h.desfazer(esc)
    assert geo(x, x.a).altura == pytest.approx(2.8)
    PA.mudar(x.s, x.h, x.a, topo_nivel=caixa.guid)
    N.aplicar(x.s, x.h, [N.MudarCota(caixa.guid, caixa.cota + 500.0, False)])
    assert geo(x, x.a).altura == pytest.approx(5.0)
