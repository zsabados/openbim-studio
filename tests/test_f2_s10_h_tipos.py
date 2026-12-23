# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S10-H: janela "Tipos do projeto" e "Editar tipo…" também em parede com porta."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app import dialogo_tipos as DT, esquadrias as ES, tipos_projeto as TP
from openbim_app.dialogo_tipo_parede import DialogoTipoParede
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (fixture)
from test_f2_s10_f_painel import _cena, app  # noqa: F401  (fixture)
from test_f2_s10_props_oraculo import esquadria, geo


def _item(d, guid):
    a = d.arvore
    for i in range(a.topLevelItemCount()):
        for j in range(a.topLevelItem(i).childCount()):
            it = a.topLevelItem(i).child(j)
            if it.data(0, Qt.ItemDataRole.UserRole)[1] == guid:
                return it


def test_lista_duplica_e_renomeia_na_linha(app, novo):  # noqa: F811
    x = _cena(app, novo)
    t, avisos = geo(x, x.a).tipo, []
    d = DT.DialogoTipos(x.s, x.h, selecionado=t, aplicar=avisos.append)
    assert d.arvore.currentItem() is _item(d, t) and _item(d, t).text(1) == "2" and d.btn_duplicar.isEnabled()
    d.btn_duplicar.click()
    copia = d.arvore.currentItem()
    nome, guid = copia.text(0), copia.data(0, Qt.ItemDataRole.UserRole)[1]
    assert nome.endswith("(cópia)") and copia.text(1) == "0" and avisos == [None] and len(TP.listar(x.f)) == 2
    copia.setText(0, _item(d, t).text(0))  # repetido: volta o nome e diz por quê
    assert copia.text(0) == nome and d.lbl_erro.text() == "Já existe um tipo com esse nome."
    d.show()
    d.arvore.editItem(copia, 0)
    ed = QApplication.focusWidget() or d.arvore.viewport().findChild(type(x.p.campos["nome"]))
    ed.setText("Muro")
    QTest.keyClick(ed, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert d.isVisible() and x.f.by_guid(guid).Name == "Muro" and d.lbl_erro.text() == "" and avisos[-1] is not None
    d.arvore.setCurrentItem(d.arvore.topLevelItem(0))  # cabeçalho da classe
    assert not d.btn_editar.isEnabled() and not d.btn_duplicar.isEnabled()


def test_parede_com_porta_abre_a_lista_e_muda_a_espessura(app, novo, monkeypatch):  # noqa: F811
    x = _cena(app, novo)
    porta = esquadria(x, x.a, 2.0, ES.FABRICA_PORTAS[1])
    porta = getattr(porta, "guid", porta)
    x.c.selecao_mudou([x.a])
    t, pedidos = geo(x, x.a).tipo, []
    x.p.tipos_pedido.connect(pedidos.append)
    [botao] = [b for b in x.p.botoes_tipo if b.parentWidget() is x.pp.painel_parede.cont_tipo]
    assert x.pp.painel_parede.btn_editar_tipo.isHidden() and botao.isEnabled() and not botao.isHidden()
    botao.click()
    assert pedidos == [t]
    vezes, resumos = [], []

    def lista(self):  # 1ª vez pede Editar; 2ª fecha
        vezes.append(self.arvore.currentItem().data(0, Qt.ItemDataRole.UserRole)[1])
        if len(vezes) == 1:
            self.btn_editar.click()
        return int(self.result())

    def janela(self):
        self.edt_espessura.setText("0,20")
        self.btn_ok.click()
        return int(self.result())
    monkeypatch.setattr(DT.DialogoTipos, "exec", lista)
    monkeypatch.setattr(DialogoTipoParede, "exec", janela)
    DT.abrir(x.s, x.h, ("m", 1.0, 2), selecionado=t, aplicar=resumos.append)
    assert vezes == [t, t] and len(resumos) == 1 and geo(x, x.a).espessura == 0.2
    assert x.f.by_guid(porta).FillsVoids  # a porta fica
