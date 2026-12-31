# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13-V05: nível clicado no navegador mostra nome e cota no painel Ajustes, com o mesmo resultado da janela Níveis."""
import pytest
from PySide6.QtCore import QItemSelectionModel, QModelIndex
from PySide6.QtTest import QTest

import openbim_app.niveis as N
from openbim_app.dialogo_niveis import COTA, DialogoNiveis
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v01_navegador import ocupado
from test_f2_s13_v04_painel_vista import abas, escrever, ev, nomes, passo
from test_f2_v2d_c7_oraculo import _aguardar, _pastas_isoladas, janela7, parede  # noqa: F401  (fixtures)


def pn(t):
    return t.w.painel_propriedades.painel_nivel


def carregada(t):  # a árvore chega depois da janela e religa a sessão (limpa o painel)
    assert _aguardar(lambda: t.w.painel_modelo._raiz_original is not None, 10.0)
    ev()


def clicar(t, nome="Térreo"):
    carregada(t)
    t.w.painel_modelo.pavimento_pedido.emit(t.niveis[nome])
    ev()


def niveis(t):
    with t.w.projeto.sessao.ler() as a:
        return {n.nome: round(n.cota, 4) for n in N.ler_niveis(a)}


def respostas(monkeypatch, sim):
    vistas = []
    monkeypatch.setattr(DialogoNiveis, "_caixa_confirmar", lambda self, texto, *a, **k: vistas.append(texto) or sim)
    return vistas


def test_clique_no_nivel_mostra_nome_e_cota_e_peca_esconde(janela7):
    t = janela7
    clicar(t, "Cobertura")
    p = pn(t)
    assert p.isVisible() and p.edt_nome.text() == "Cobertura" and p.edt_cota.text() == "+3,00"
    assert p.edt_nome.isEnabled() and p.edt_cota.isEnabled()
    g = parede(t, (0, 0), (3, 0))
    t.w.viewport_3d.selecao_mudou.emit((g,))  # o clique no desenho
    ev()
    assert not p.isVisible()


def test_nome_e_um_passo_e_a_planta_acompanha(janela7):
    t = janela7
    clicar(t)
    antes = passo(t)
    escrever(pn(t).edt_nome, " Baixo ")
    assert "Baixo" in niveis(t) and "Planta Baixo" in nomes(t) and passo(t) is not antes
    assert pn(t).isVisible() and pn(t).edt_nome.text() == "Baixo"
    t.w.desfazer_global()
    ev()
    assert "Térreo" in niveis(t) and pn(t).edt_nome.text() == "Térreo"


def continua(t, cota):  # espera a árvore e o 3D recarregarem: o painel segue no nível
    QTest.qWait(1500)
    assert _aguardar(lambda: t.w._grav_cancel is None and not t.w.abertura_em_curso(), 10.0)
    QTest.qWait(500)
    ev()
    assert pn(t).isVisible() and pn(t).gid == t.niveis["Cobertura"] == t.w._pavimento_ativo and pn(t).edt_cota.text() == cota


def test_cota_igual_a_da_janela_niveis_e_com_a_mesma_pergunta(janela7, monkeypatch):
    t = janela7
    g = parede(t, (0, 0), (3, 0), nivel="Cobertura")
    perguntas = respostas(monkeypatch, True)
    pr = t.w.projeto
    d = DialogoNiveis(pr.sessao, pr.historico, "m", 1.0, parent=t.w)
    linha = next(i for i in range(d.tabela_niveis.rowCount()) if d.tabela_niveis.item(i, 1).text() == "Cobertura")
    d.tabela_niveis.item(linha, COTA).setText("4")
    d.btn_ok.click()
    pela_janela, da_janela = niveis(t), list(perguntas)
    assert da_janela
    t.w._aplicar_resumo()
    t.w.desfazer_global()
    ev()
    perguntas.clear()
    clicar(t, "Cobertura")
    t.w._produtos_3d.setdefault(g, ("IfcWall", None))  # com peça no 3D, mudar a cota recarrega o 3D inteiro
    recargas, recarregar = [], t.w._recarregar_3d
    monkeypatch.setattr(t.w, "_recarregar_3d", lambda a: (recargas.append(1), recarregar(a)))
    escrever(pn(t).edt_cota, "4")
    assert niveis(t) == pela_janela and perguntas == da_janela
    continua(t, "+4,00")
    assert recargas
    t.w.desfazer_global()
    continua(t, "+3,00")


def test_recusar_a_pergunta_nao_muda_nada(janela7, monkeypatch):
    t = janela7
    parede(t, (0, 0), (3, 0), nivel="Cobertura")
    perguntas = respostas(monkeypatch, False)
    clicar(t, "Cobertura")
    antes, texto, cotas = passo(t), pn(t).edt_cota.text(), niveis(t)
    escrever(pn(t).edt_cota, "4")
    assert len(perguntas) == 1 and passo(t) is antes and niveis(t) == cotas and pn(t).edt_cota.text() == texto


@pytest.mark.parametrize("campo,ruim", [("edt_cota", "-1"), ("edt_cota", "abc"), ("edt_nome", "  "), ("edt_nome", "Térreo")])
def test_cota_cruzada_e_texto_ruim_sao_recusados(janela7, campo, ruim):
    t = janela7
    clicar(t, "Cobertura")
    antes = passo(t)
    escrever(getattr(pn(t), campo), ruim)
    assert passo(t) is antes and pn(t).lbl_erro.isVisible() and pn(t).lbl_erro.text()


def test_pendente_entra_ao_salvar_e_ao_trocar_de_nivel(janela7):
    t = janela7
    clicar(t)
    pn(t).edt_nome.setText("Baixo")
    assert t.w._gravar_campo_pendente() and "Baixo" in niveis(t)
    pn(t).edt_nome.setText("Chão")
    clicar(t, "Cobertura")
    assert "Chão" in niveis(t) and pn(t).edt_nome.text() == "Cobertura"


def test_somente_leitura_mostra_sem_editar_e_modelo_ocupado_avisa(janela7, monkeypatch):
    t = janela7
    clicar(t)
    with ocupado(t):
        escrever(pn(t).edt_nome, "Baixo")
        assert pn(t).lbl_erro.isVisible()
    assert "Térreo" in niveis(t)
    pn(t).reverter()
    monkeypatch.setattr(t.w, "_edicao_ligada", lambda: False)
    clicar(t, "Cobertura")
    assert pn(t).isVisible() and not pn(t).edt_nome.isEnabled() and not pn(t).edt_cota.isEnabled()


def test_pergunta_que_tira_o_foco_nao_grava_duas_vezes(janela7, monkeypatch):
    t = janela7
    parede(t, (0, 0), (3, 0), nivel="Cobertura")
    perguntas = []

    def caixa(self, texto, *a, **k):
        perguntas.append(texto)
        pn(t).edt_cota.editingFinished.emit()
        return True
    monkeypatch.setattr(DialogoNiveis, "_caixa_confirmar", caixa)
    clicar(t, "Cobertura")
    escrever(pn(t).edt_cota, "4")
    assert len(perguntas) == 1 and pn(t).edt_cota.text() == "+4,00"


def test_arquivo_que_a_janela_recusa_fica_so_com_a_ficha(janela7, monkeypatch):
    def recusa(_f):
        raise N.NivelInvalido("x")
    monkeypatch.setattr(N, "ler_niveis", recusa)
    clicar(janela7)
    assert not pn(janela7).isVisible() and janela7.w.painel_propriedades.arvore_view.isVisible()


def test_linha_da_arvore_abre_o_nivel_e_continua_depois_de_renomear(janela7):
    t = janela7
    carregada(t)
    arvore = t.w.painel_modelo.arvore_view
    m = arvore.model()

    def achar(pai):
        for r in range(m.rowCount(pai)):
            i = m.index(r, 0, pai)
            no = i.internalPointer()
            if no.tipo == "pavimento" and no.guid == t.niveis["Cobertura"]:
                return i
            if (f := achar(i)) is not None:
                return f
    modo = QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
    arvore.selectionModel().select(achar(QModelIndex()), modo)
    ev()
    escrever(pn(t).edt_nome, "Telhado")
    assert "Telhado" in niveis(t) and pn(t).isVisible() and pn(t).edt_nome.text() == "Telhado"
