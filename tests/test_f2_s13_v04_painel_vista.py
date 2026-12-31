# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13-V04: sem peça selecionada, o painel Ajustes mostra a vista ativa e edita nome, escala e profundidade."""
import ifcopenshell.api.root
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import openbim_app.vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v01_navegador import aplicar, cortes_e_forro, item, ocupado
from test_f2_v2d_c7_oraculo import _aguardar, _pastas_isoladas, janela7, parede  # noqa: F401  (fixtures)

TERREO, COBERTURA = "Planta Térreo", "Planta Cobertura"


def ev():
    QApplication.processEvents()
    QApplication.processEvents()


def pv(t):
    return t.w.painel_propriedades.painel_vista


def abrir(t, nome):
    t.w.abrir_planta(vista(t, nome))  # a linha pode estar fora da área rolada do navegador
    ev()


def escrever(campo, texto):
    campo.setFocus()
    campo.setText(texto)
    QTest.keyClick(campo, Qt.Key.Key_Return)
    ev()


def nomes(t):
    with t.w.projeto.sessao.ler() as a:
        return [v["nome"] for v in V.listar_vistas(a)]


def vista(t, nome):
    with t.w.projeto.sessao.ler() as a:
        return next(v for v in V.listar_vistas(a) if v["nome"] == nome)


def profundidade(t):
    gid = vista(t, "Corte A")["gid"]
    with t.w.projeto.sessao.ler() as a:
        return V.ler_quadro(a, gid).profundidade


def passo(t):
    return t.w.projeto.historico.ultimo_resumo


def abas(t):
    return [t.w.abas.titulo_aba(i) for i in range(t.w.abas.barra.count())]


def test_aba_de_planta_mostra_a_vista_e_o_3d_volta_ao_vazio(janela7):
    t = janela7
    abrir(t, TERREO)
    p = pv(t)
    assert p.isVisible() and p.edt_nome.text() == TERREO and p.cmb_escala.currentText() == vista(t, TERREO)["escala"]
    assert p.lbl_pavimento.text() == "Térreo" and not p.edt_profundidade.isVisible()
    assert t.w.painel_propriedades.lbl_titulo.text() == TERREO
    assert not t.w.painel_propriedades.lbl_vazio.isVisible()
    t.w.abas.barra.setCurrentIndex(0)
    ev()
    assert not p.isVisible() and t.w.painel_propriedades.lbl_vazio.isVisible()


def test_nome_e_um_passo_e_a_aba_acompanha(janela7):
    t = janela7
    abrir(t, TERREO)
    escrever(pv(t).edt_nome, "  Baixa ")
    assert nomes(t)[0] == "Baixa" and abas(t)[1] == "Planta: Baixa" and pv(t).edt_nome.text() == "Baixa"
    t.w.desfazer_global()
    ev()
    assert nomes(t)[0] == TERREO and pv(t).edt_nome.text() == TERREO


@pytest.mark.parametrize("ruim", ["  ", "planta COBERTURA"])
def test_nome_vazio_ou_repetido_e_recusado(janela7, ruim):
    t = janela7
    abrir(t, TERREO)
    antes = passo(t)
    escrever(pv(t).edt_nome, ruim)
    assert passo(t) is antes and nomes(t)[0] == TERREO and pv(t).lbl_erro.isVisible()
    QTest.keyClick(pv(t).edt_nome, Qt.Key.Key_Escape)
    assert pv(t).edt_nome.text() == TERREO and not pv(t).lbl_erro.isVisible()


def test_escala_e_um_passo_e_valor_igual_nao_grava(janela7):
    t = janela7
    abrir(t, TERREO)
    c, antes = pv(t).cmb_escala, passo(t)
    c.activated.emit(c.currentIndex())
    ev()
    assert passo(t) is antes
    velha = c.currentText()
    i = c.findText("1:100" if velha != "1:100" else "1:50")
    c.setCurrentIndex(i)
    c.activated.emit(i)
    ev()
    assert vista(t, TERREO)["escala"] == c.currentText() != velha
    t.w.desfazer_global()
    ev()
    assert vista(t, TERREO)["escala"] == velha == c.currentText()


def test_corte_edita_a_profundidade_e_forro_nao_tem(janela7):
    t = janela7
    aplicar(t, cortes_e_forro)
    abrir(t, "Corte A")
    p = pv(t)
    assert p.edt_profundidade.isVisible() and p.edt_profundidade.text() == "4,00" and not p.lbl_pavimento.isVisible()
    antes = passo(t)
    escrever(p.edt_profundidade, "4")
    assert passo(t) is antes
    escrever(p.edt_profundidade, "-1")
    assert passo(t) is antes and p.lbl_erro.isVisible()
    escrever(p.edt_profundidade, "2,5")
    assert profundidade(t) == pytest.approx(2.5)
    assert p.edt_profundidade.text() == "2,50" and not p.lbl_erro.isVisible()
    abrir(t, "Forro Térreo")
    assert p.isVisible() and p.edt_nome.text() == "Forro Térreo" and not p.edt_profundidade.isVisible()


def test_peca_selecionada_esconde_a_vista_e_limpar_traz_de_volta(janela7):
    t = janela7
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    abrir(t, TERREO)
    t.w._ctrl_propriedades.selecao_mudou((g,))
    ev()
    assert not pv(t).isVisible() and t.w.painel_propriedades.campo_busca.isVisible()
    t.w._ctrl_propriedades.selecao_mudou(())
    ev()
    assert pv(t).isVisible() and pv(t).edt_nome.text() == TERREO


def test_clique_no_navegador_mostra_a_vista_sem_abrir(janela7):
    t = janela7
    a = t.w.painel_modelo.painel_vistas.arvore
    QTest.mouseClick(a.viewport(), Qt.MouseButton.LeftButton, pos=a.visualItemRect(item(t, COBERTURA)).center())
    ev()
    assert abas(t) == ["3D"] and pv(t).isVisible() and pv(t).edt_nome.text() == COBERTURA


def test_campo_pendente_grava_na_vista_certa_antes_de_trocar(janela7):
    t = janela7
    abrir(t, COBERTURA)
    abrir(t, TERREO)
    pv(t).edt_nome.setText("Baixa")  # sem Enter e sem perder o foco: a barra de abas não tira o foco
    t.w.abas.barra.setCurrentIndex(1)
    ev()
    assert sorted(nomes(t)) == ["Baixa", COBERTURA] and pv(t).edt_nome.text() == COBERTURA


def test_campo_pendente_grava_antes_de_desfazer_e_salvar(janela7):
    t = janela7
    abrir(t, TERREO)
    pv(t).edt_nome.setText("Baixa")
    assert t.w._gravar_campo_pendente() and nomes(t)[0] == "Baixa"
    pv(t).edt_nome.setText("")
    assert not t.w._gravar_campo_pendente()


def test_edicao_desligada_deixa_tudo_cinza(janela7, monkeypatch):
    t = janela7
    aplicar(t, cortes_e_forro)
    monkeypatch.setattr(t.w, "_edicao_ligada", lambda: False)
    abrir(t, "Corte A")
    p = pv(t)
    assert p.edt_nome.text() == "Corte A"
    assert not any(c.isEnabled() for c in (p.edt_nome, p.cmb_escala, p.edt_profundidade))


def test_modelo_ocupado_nao_trava(janela7):
    t = janela7
    abrir(t, TERREO)
    antes = passo(t)
    with ocupado(t):
        escrever(pv(t).edt_nome, "Baixa")
        assert pv(t).lbl_erro.isVisible() and pv(t).edt_nome.text() == "Baixa"
    assert passo(t) is antes
    escrever(pv(t).edt_nome, "Baixa")
    assert nomes(t)[0] == "Baixa"


def clicar(t, nome):
    a = t.w.painel_modelo.painel_vistas.arvore
    a.scrollToItem(item(t, nome))
    QTest.mouseClick(a.viewport(), Qt.MouseButton.LeftButton, pos=a.visualItemRect(item(t, nome)).center())
    ev()


def test_clique_no_navegador_vence_a_peca_e_a_edicao_nao_volta_para_a_peca(janela7):
    t = janela7
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    t.w._ctrl_propriedades.selecao_mudou((g,))
    clicar(t, COBERTURA)
    assert pv(t).isVisible() and pv(t).edt_nome.text() == COBERTURA
    escrever(pv(t).edt_nome, "Telhado")
    assert pv(t).isVisible() and pv(t).edt_nome.text() == "Telhado" and "Telhado" in nomes(t)


def test_campo_pendente_grava_ao_selecionar_peca(janela7):
    t = janela7
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    abrir(t, TERREO)
    pv(t).edt_nome.setText("Baixa")
    t.w._ctrl_propriedades.selecao_mudou((g,))
    ev()
    assert nomes(t)[0] == "Baixa" and not pv(t).isVisible()


def test_troca_de_aba_com_modelo_ocupado_preenche_depois(janela7):
    t = janela7
    abrir(t, COBERTURA)
    abrir(t, TERREO)
    with ocupado(t):
        t.w.abas.barra.setCurrentIndex(1)
        ev()
        assert not pv(t).isVisible()
    assert _aguardar(lambda: pv(t).isVisible() and pv(t).edt_nome.text() == COBERTURA, 3.0)


def test_profundidade_na_unidade_do_projeto(janela7):
    t = janela7
    aplicar(t, cortes_e_forro)
    abrir(t, "Corte A")
    t.w._ctrl_propriedades.definir_unidades({"comprimento": ("cm", 0.01, 0)})
    assert pv(t).edt_profundidade.text() == "400" and pv(t).lbl_unidade.text() == "cm"
    escrever(pv(t).edt_profundidade, "250")
    assert profundidade(t) == pytest.approx(2.5)


def test_projeto_somente_leitura_mostra_cinza(janela7):
    t = janela7
    t.w.projeto.somente_leitura = True
    abrir(t, TERREO)
    assert pv(t).edt_nome.text() == TERREO and not pv(t).edt_nome.isEnabled() and not pv(t).cmb_escala.isEnabled()
    t.w.projeto.somente_leitura = False


def test_texto_pendente_de_peca_apagada_nao_quebra_e_volta_a_vista(janela7):
    t = janela7
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    abrir(t, TERREO)
    t.w._ctrl_propriedades.selecao_mudou((g,))
    t.w.painel_propriedades.painel_campos.campos["nome"].setText("Outra")
    aplicar(t, lambda f: ifcopenshell.api.root.remove_product(f, product=f.by_guid(g)))
    assert not t.w.painel_propriedades.lbl_titulo.text().startswith("Parede")


def test_releitura_com_modelo_ocupado_nao_apaga_o_que_se_digita(janela7):
    t = janela7
    abrir(t, TERREO)
    pv(t).edt_nome.setText("Baix")
    with ocupado(t):
        t.w._ctrl_propriedades.refrescar_vista()
        assert pv(t).isVisible() and pv(t).edt_nome.text() == "Baix"
        assert t.w.painel_propriedades.lbl_titulo.text() == TERREO
    pv(t).reverter()


def test_clicar_a_vista_da_frente_e_o_pavimento_antes(janela7):
    t = janela7
    abrir(t, TERREO)
    t.w._ao_pedir_pavimento(t.niveis["Térreo"])
    clicar(t, TERREO)
    assert pv(t).isVisible() and t.w.painel_propriedades.lbl_subtitulo.text() == "Planta · vista ativa"
    assert t.w._pavimento_ativo is None and not t.w.action_renomear.isEnabled()
