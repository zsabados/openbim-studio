# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13-V01: o navegador do projeto lista as vistas (Plantas, Forros, Cortes), abre e marca a aba da frente."""
import threading
from contextlib import contextmanager

import ifcopenshell
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import openbim_app.vistas_ifc as V
import test_f2_v2d_c7_oraculo as C7
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b3_oraculo import gravar
from test_f2_v2d_c7_oraculo import _aguardar, _pastas_isoladas, janela7  # noqa: F401  (fixtures)


def itens(t):
    """{grupo: [nomes visíveis]}, na ordem da tela."""
    a = t.w.painel_modelo.painel_vistas.arvore
    return {g.text(0): [g.child(i).text(0) for i in range(g.childCount()) if not g.child(i).isHidden()]
            for g in (a.topLevelItem(i) for i in range(a.topLevelItemCount())) if not g.isHidden()}


def item(t, nome):
    a = t.w.painel_modelo.painel_vistas.arvore
    return a.findItems(nome, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive)[0]


def aplicar(t, fn):
    r, resumo = gravar(t, fn)
    t.w._aplicar_resumo(resumo)
    QApplication.processEvents()
    return r


def cortes_e_forro(f):
    V.criar_corte(f, "Corte A", (-2.0, 0.0), (8.0, 0.0), (0.0, 5.0), 4.0, (-5.0, 8.0))
    V.criar_planta_do_pavimento(f, f.by_type("IfcBuildingStorey")[0], "Forro Térreo", tipo="FORRO")


def duplo_clique(t, nome):
    a = t.w.painel_modelo.painel_vistas.arvore
    ponto = a.visualItemRect(item(t, nome)).center()
    QTest.mouseClick(a.viewport(), Qt.MouseButton.LeftButton, pos=ponto)
    QTest.mouseDClick(a.viewport(), Qt.MouseButton.LeftButton, pos=ponto)
    QApplication.processEvents()


def azul(t, nome):
    QApplication.processEvents()
    a = t.w.painel_modelo.painel_vistas.arvore
    r = a.visualItemRect(item(t, nome))
    return a.viewport().grab().toImage().pixelColor(a.viewport().width() - 4, r.center().y()) == QColor("#0D99FF")


@contextmanager
def ocupado(t):
    """Outra thread segura a escrita da sessão."""
    presa, soltar = threading.Event(), threading.Event()

    def segurar():
        with t.w.projeto.sessao.escrever():
            presa.set()
            soltar.wait(30)

    th = threading.Thread(target=segurar)
    th.start()
    try:
        assert presa.wait(5)
        yield
    finally:
        soltar.set()
        th.join(5)


def test_grupos_e_ordem(janela7):
    t = janela7
    assert itens(t) == {"Plantas": ["Planta Térreo", "Planta Cobertura"]}  # Forros e Cortes vazios somem
    aplicar(t, cortes_e_forro)
    assert list(itens(t)) == ["Plantas", "Forros", "Cortes"]
    assert itens(t)["Forros"] == ["Forro Térreo"] and itens(t)["Cortes"] == ["Corte A"]


def test_duplo_clique_abre_a_mesma_aba_do_menu(janela7):
    t = janela7
    aplicar(t, cortes_e_forro)
    t.w.menu_cortes.aboutToShow.emit()
    t.w.menu_cortes.actions()[0].trigger()
    n = t.w.abas.barra.count()
    duplo_clique(t, "Corte A")
    assert t.w.abas.barra.count() == n
    duplo_clique(t, "Planta Térreo")
    assert t.w.abas.barra.count() == n + 1 and t.w.ligacao_ativa().gid == t.vistas["Planta Térreo"]["gid"]


def test_azul_segue_a_aba_da_frente(janela7):
    t = janela7
    a = t.w.painel_modelo.painel_vistas.arvore
    QTest.mouseClick(a.viewport(), Qt.MouseButton.LeftButton, pos=a.visualItemRect(item(t, "Planta Térreo")).center())
    assert not azul(t, "Planta Térreo") and t.w.abas.barra.count() == 1  # um clique só seleciona
    duplo_clique(t, "Planta Térreo")
    duplo_clique(t, "Planta Cobertura")
    assert azul(t, "Planta Cobertura") and not azul(t, "Planta Térreo")
    t.w.abas.barra.setCurrentIndex(1)
    assert azul(t, "Planta Térreo")
    t.w.fechar_aba(1)
    assert azul(t, "Planta Cobertura") and not azul(t, "Planta Térreo")
    t.w.abas.barra.setCurrentIndex(0)
    assert not azul(t, "Planta Cobertura")


def test_busca_filtra_as_vistas_e_fechar_projeto_limpa(janela7):
    t = janela7
    aplicar(t, cortes_e_forro)
    busca = t.w.painel_modelo.campo_busca
    busca.setText("terreo")  # sem acento
    assert itens(t) == {"Plantas": ["Planta Térreo"], "Forros": ["Forro Térreo"]}
    busca.setText("corte")
    assert itens(t) == {"Cortes": ["Corte A"]}
    t.w._fechar_projeto_atual()
    QApplication.processEvents()
    assert itens(t) == {} and not t.w.painel_modelo.painel_vistas.isVisible()


def test_pavimento_sem_planta_cria_uma_e_desfazer_devolve(janela7):
    t = janela7
    aplicar(t, lambda f: V.apagar_vista(f, t.vistas["Planta Cobertura"]["gid"]))
    assert itens(t)["Plantas"] == ["Planta Térreo", "Cobertura"]
    duplo_clique(t, "Cobertura")
    assert itens(t)["Plantas"] == ["Planta Térreo", "Planta Cobertura"] and t.w.abas.barra.count() == 2
    assert azul(t, "Planta Cobertura")
    t.w.desfazer_global()
    QApplication.processEvents()
    assert itens(t)["Plantas"] == ["Planta Térreo", "Cobertura"] and t.w.abas.barra.count() == 1


def test_somente_leitura_nao_mostra_pavimento_sem_planta(janela7):
    t = janela7
    aplicar(t, lambda f: V.apagar_vista(f, t.vistas["Planta Cobertura"]["gid"]))
    t.w.projeto.somente_leitura = True
    t.w._agendar_vistas()
    QApplication.processEvents()
    assert itens(t)["Plantas"] == ["Planta Térreo"]


def test_pavimento_sem_planta_aparece_ao_abrir_sem_editar(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = C7.NP.criar_par(C7.NP.ler_modelo(C7.NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    f = ifcopenshell.open(str(casa))
    V.apagar_vista(f, next(v["gid"] for v in V.listar_vistas(f) if v["nome"] == "Planta Cobertura"))
    f.write(str(casa))
    casa.with_suffix(".obim").unlink()  # IFC de fora
    with C7._janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        C7._abrir_e_esperar(w, casa)
        t = C7.SimpleNamespace(w=w)
        assert _aguardar(lambda: itens(t).get("Plantas") == ["Planta Térreo", "Cobertura"], 10.0), itens(t)


def test_modelo_ocupado_nao_trava_e_corrige_depois(janela7):
    t = janela7
    gravar(t, cortes_e_forro)
    with ocupado(t):
        t.w._agendar_vistas()
        QTest.qWait(300)
        assert list(itens(t)) == ["Plantas"]  # lista antiga continua
    assert _aguardar(lambda: "Cortes" in itens(t), 5.0)


def test_enter_abre(janela7):
    t = janela7
    a = t.w.painel_modelo.painel_vistas.arvore
    a.setCurrentItem(item(t, "Planta Cobertura"))
    QTest.keyClick(a, Qt.Key.Key_Return)
    assert t.w.ligacao_ativa().gid == t.vistas["Planta Cobertura"]["gid"]


def test_selecao_sobrevive_a_remontagem(janela7):
    t = janela7
    a = t.w.painel_modelo.painel_vistas.arvore
    a.setCurrentItem(item(t, "Planta Térreo"))
    aplicar(t, cortes_e_forro)
    assert a.currentItem() is not None and a.currentItem().text(0) == "Planta Térreo"


def test_vista_ja_aberta_vem_para_a_frente_com_o_modelo_ocupado(janela7):
    t = janela7
    duplo_clique(t, "Planta Térreo")
    t.w.abas.barra.setCurrentIndex(0)
    with ocupado(t):
        duplo_clique(t, "Planta Térreo")
        assert t.w.abas.barra.currentIndex() == 1


def test_com_espaco_a_lista_mostra_tudo_sem_rolar(janela7):
    t = janela7
    t.w.resize(1400, 900)
    t.w.resizeDocks([t.w.painel_propriedades, t.w.painel_modelo], [300, 500], Qt.Orientation.Vertical)
    QApplication.processEvents()
    aplicar(t, cortes_e_forro)
    a = t.w.painel_modelo.painel_vistas.arvore
    assert _aguardar(lambda: a.viewport().rect().contains(a.visualItemRect(item(t, "Corte A"))), 3.0)
