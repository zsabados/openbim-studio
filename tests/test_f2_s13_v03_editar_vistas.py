# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13-V03: renomear, duplicar e apagar vista no navegador (menu, F2, Ctrl+D, Del), com a aba acompanhando."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QToolTip

import openbim_app.vistas_ifc as V
from openbim_app import desenho2d
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v01_navegador import aplicar, cortes_e_forro, duplo_clique, item, itens
from test_f2_v2d_c7_oraculo import _aguardar, _pastas_isoladas, janela7  # noqa: F401  (fixtures)

TERREO, COPIA = "Planta Térreo", "Planta Térreo (2)"


def arvore(t):
    return t.w.painel_modelo.painel_vistas.arvore


def clicar(t, nome):
    a = arvore(t)
    QTest.mouseClick(a.viewport(), Qt.MouseButton.LeftButton, pos=a.visualItemRect(item(t, nome)).center())
    QApplication.processEvents()


def tecla(t, k, mod=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(QApplication.focusWidget(), k, mod)
    QApplication.processEvents()


def plantas(t):
    QApplication.processEvents()
    return itens(t)["Plantas"]


def abas(t):
    return [t.w.abas.titulo_aba(i) for i in range(t.w.abas.barra.count())]


def apagar_espiao(t):
    """Conta os disparos do atalho Apagar da janela (o que apaga peça e desenho)."""
    disparos = []
    t.w.action_apagar.triggered.connect(lambda _c=False: disparos.append(1))
    t.w.action_apagar.setEnabled(True)
    return disparos


def renomear(t, nome, novo):
    clicar(t, nome)
    tecla(t, Qt.Key.Key_F2)
    ed = arvore(t).findChild(QLineEdit)
    assert ed is not None, "F2 não abriu o campo"
    ed.setText(novo)
    QTest.keyClick(ed, Qt.Key.Key_Return)
    QApplication.processEvents()
    QApplication.processEvents()


def confirmacoes(t, monkeypatch, resposta):
    pedidos = []
    monkeypatch.setattr(t.w, "_confirmar_apagar_vista", lambda *a: pedidos.append(a) or resposta)
    return pedidos


def test_f2_renomeia_lista_e_aba_e_desfazer_refazer(janela7):
    t = janela7
    duplo_clique(t, TERREO)
    renomear(t, TERREO, "  Baixa  ")
    assert plantas(t) == ["Baixa", "Planta Cobertura"] and abas(t)[1] == "Planta: Baixa"
    t.w.desfazer_global()
    assert plantas(t)[0] == TERREO and abas(t)[1] == "Planta: " + TERREO
    t.w.desfazer_global(refazer=True)
    assert plantas(t)[0] == "Baixa" and abas(t)[1] == "Planta: Baixa"


@pytest.mark.parametrize("ruim", ["", "   ", "planta COBERTURA"])
def test_nome_vazio_ou_repetido_e_recusado_com_aviso(janela7, ruim):
    t = janela7
    passo = t.w.projeto.historico.ultimo_resumo
    renomear(t, TERREO, ruim)
    assert plantas(t) == [TERREO, "Planta Cobertura"]
    assert t.w.projeto.historico.ultimo_resumo is passo and QToolTip.text()


def test_enter_no_campo_nao_abre_a_vista(janela7):
    renomear(janela7, TERREO, "Baixa")
    assert abas(janela7) == ["3D"] and plantas(janela7)[0] == "Baixa"


def test_mesmo_nome_nao_cria_passo(janela7):
    t = janela7
    passo = t.w.projeto.historico.ultimo_resumo
    renomear(t, TERREO, TERREO)
    assert t.w.projeto.historico.ultimo_resumo is passo


def test_ctrl_d_duplica_e_ctrl_z_desfaz(janela7):
    t = janela7
    clicar(t, TERREO)
    tecla(t, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert plantas(t) == [TERREO, "Planta Cobertura", COPIA]
    tecla(t, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert plantas(t) == [TERREO, "Planta Cobertura"]


def test_del_na_lista_apaga_a_vista_e_nunca_a_peca(janela7, monkeypatch):
    t = janela7
    pedidos = confirmacoes(t, monkeypatch, True)
    disparos = apagar_espiao(t)
    duplo_clique(t, TERREO)
    clicar(t, TERREO)
    tecla(t, Qt.Key.Key_Delete)
    assert pedidos == [(TERREO, 0, 0)] and disparos == []  # vista simples também pergunta
    assert plantas(t) == ["Planta Cobertura", "Térreo"] and len(abas(t)) == 1  # aba fechou
    t.w.action_apagar.setEnabled(True)
    tecla(t, Qt.Key.Key_Delete)  # nada escolhido na lista: ainda não cai na peça
    assert disparos == [] and plantas(t) == ["Planta Cobertura", "Térreo"]
    t.w.desfazer_global()
    assert TERREO in plantas(t)


def test_depois_de_clicar_no_desenho_del_volta_a_ser_da_peca(janela7):
    t = janela7
    disparos = apagar_espiao(t)
    duplo_clique(t, TERREO)
    clicar(t, TERREO)
    assert QApplication.focusWidget() is arvore(t)
    QTest.mouseClick(t.w.ligacao_ativa().widget, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert not arvore(t).hasFocus()
    t.w.action_apagar.setEnabled(True)
    QTest.keyClick(t.w.ligacao_ativa().widget, Qt.Key.Key_Delete)
    assert disparos == [1] and TERREO in plantas(t)


def test_depois_de_clicar_no_3d_del_volta_a_ser_da_peca(janela7):
    t = janela7
    disparos = apagar_espiao(t)
    clicar(t, TERREO)
    superficie = t.v._superficies[0]
    QTest.mouseClick(superficie, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert not arvore(t).hasFocus()
    t.w.action_apagar.setEnabled(True)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Delete)
    assert disparos == [1] and TERREO in plantas(t)


def test_del_nao_apaga_vista_de_grupo_recolhido(janela7):
    t = janela7
    clicar(t, TERREO)
    item(t, TERREO).parent().setExpanded(False)
    tecla(t, Qt.Key.Key_Delete)
    assert len(V_nomes(t)) == 2


def test_del_e_ctrl_d_com_o_campo_aberto_nao_mexem_na_vista(janela7):
    t = janela7
    disparos = apagar_espiao(t)
    clicar(t, TERREO)
    tecla(t, Qt.Key.Key_F2)
    tecla(t, Qt.Key.Key_Delete)
    tecla(t, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert disparos == [] and len(V_nomes(t)) == 2
    tecla(t, Qt.Key.Key_Escape)


def V_nomes(t):
    with t.w.projeto.sessao.ler() as a:
        return [v["nome"] for v in V.listar_vistas(a)]


def em_prancha(t):
    def por(f):
        for n in ("01", "02"):
            V.criar_prancha(f, n, "Plantas " + n)
            V.colocar_vista(f, n, t.vistas[TERREO]["gid"])
    aplicar(t, por)
    return (2, 0)


def com_desenho(t):
    gid = t.vistas[TERREO]["gid"]
    r = desenho2d.criar_linha(t.w.projeto.sessao, t.w.projeto.historico, gid, [(0.0, 0.0), (1.0, 1.0)],
                              next(iter(desenho2d.LINHAS)))
    assert r
    return (0, 1)


@pytest.mark.parametrize("preparo", [em_prancha, com_desenho])
def test_apagar_pergunta_quando_tem_prancha_ou_desenho(janela7, monkeypatch, preparo):
    t = janela7
    esperado = preparo(t)
    pedidos = confirmacoes(t, monkeypatch, False)
    clicar(t, TERREO)
    tecla(t, Qt.Key.Key_Delete)
    assert pedidos == [(TERREO, *esperado)] and TERREO in plantas(t)  # cancelar não muda nada
    monkeypatch.setattr(t.w, "_confirmar_apagar_vista", lambda *a: True)
    tecla(t, Qt.Key.Key_Delete)
    assert TERREO not in plantas(t)
    t.w.desfazer_global()
    assert TERREO in plantas(t)


def test_dialogo_diz_quantos_e_o_padrao_e_cancelar(janela7, monkeypatch):
    visto = {}

    def exec_(cx):
        visto.update(texto=cx.text(), padrao=cx.defaultButton().text())
        return 0

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    assert janela7.w._confirmar_apagar_vista(TERREO, 2, 1) is False
    assert "2" in visto["texto"] and "1" in visto["texto"] and visto["padrao"] == "Cancelar"


def test_menu_do_botao_direito(janela7, monkeypatch):
    t = janela7
    confirmacoes(t, monkeypatch, True)
    aplicar(t, cortes_e_forro)
    painel = t.w.painel_modelo.painel_vistas
    painel.menu(item(t, "Corte A")).actions()[1].trigger()
    campo = arvore(t).findChild(QLineEdit)
    assert campo is not None and campo.text() == "Corte A"
    QTest.keyClick(campo, Qt.Key.Key_Escape)
    QApplication.processEvents()
    menu = painel.menu(item(t, "Corte A"))
    assert [a.text().split("\t")[0] for a in menu.actions()] == ["Abrir", "Renomear", "Duplicar", "Apagar"]
    menu.actions()[2].trigger()
    assert _aguardar(lambda: itens(t)["Cortes"] == ["Corte A", "Corte A (2)"], 3.0)
    painel.menu(item(t, "Corte A (2)")).actions()[3].trigger()
    assert _aguardar(lambda: itens(t)["Cortes"] == ["Corte A"], 3.0)
    assert painel.menu(arvore(t).topLevelItem(0)) is None  # grupo não tem menu


def test_somente_leitura_nao_edita(janela7):
    t = janela7
    t.w.projeto.somente_leitura = True
    painel = t.w.painel_modelo.painel_vistas
    assert [a.isEnabled() for a in painel.menu(item(t, TERREO)).actions()] == [True, False, False, False]
    clicar(t, TERREO)
    tecla(t, Qt.Key.Key_Delete)
    tecla(t, Qt.Key.Key_F2)
    assert arvore(t).findChild(QLineEdit) is None and len(V_nomes(t)) == 2
