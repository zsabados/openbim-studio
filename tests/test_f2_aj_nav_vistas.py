# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ajustes do PO na lista de vistas: apagar sempre pergunta, desmarcar (vazio e Esc) e divisória arrastável."""
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s13_v01_navegador import aplicar, cortes_e_forro, duplo_clique, item
from test_f2_s13_v03_editar_vistas import TERREO, V_nomes, arvore, clicar, confirmacoes, renomear, tecla
from test_f2_v2d_c7_oraculo import _pastas_isoladas, janela7  # noqa: F401  (fixtures)

E = Qt.MouseButton.LeftButton


@pytest.mark.parametrize("sim", [False, True])
def test_vista_vazia_tambem_pergunta(janela7, monkeypatch, sim):
    t = janela7
    pedidos = confirmacoes(t, monkeypatch, sim)
    clicar(t, TERREO)
    tecla(t, Qt.Key.Key_Delete)
    assert pedidos == [(TERREO, 0, 0)] and (TERREO in V_nomes(t)) is not sim


def test_dialogo_da_vista_vazia_pergunta_o_nome(janela7, monkeypatch):
    visto = []
    monkeypatch.setattr(QMessageBox, "exec", lambda cx: visto.append((cx.text(), cx.defaultButton().text())) or 0)
    assert janela7.w._confirmar_apagar_vista(TERREO, 0, 0) is False
    (texto, padrao), = visto
    assert texto.startswith(f"Apagar {TERREO}?") and "prancha" not in texto and padrao == "Cancelar"


def esc_na_lista(t):
    tecla(t, Qt.Key.Key_Escape)


def vazio_da_lista(t):
    a = arvore(t)
    ponto = QPoint(a.viewport().width() // 2, a.viewport().height() - 2)
    assert a.itemAt(ponto) is None
    QTest.mouseClick(a.viewport(), E, pos=ponto)


def vazio_do_desenho(t):
    lig = t.w.ligacao_ativa()
    alvo = t.v._superficies[0] if lig is None else lig.widget
    QTest.mouseClick(alvo, E, pos=QPoint(5, 5))


def esc_no_desenho(t):
    t.w.ligacao_ativa().widget.setFocus()
    tecla(t, Qt.Key.Key_Escape)


@pytest.mark.parametrize("gesto, na_planta", [(esc_na_lista, False), (vazio_da_lista, False), (vazio_do_desenho, False),
                                              (vazio_do_desenho, True), (esc_no_desenho, True)])
def test_desmarca_a_vista_e_o_painel_volta_para_a_aba(janela7, monkeypatch, gesto, na_planta):
    t = janela7
    pedidos = confirmacoes(t, monkeypatch, True)
    if na_planta:
        duplo_clique(t, TERREO)
    a = arvore(t)
    a.setMinimumHeight(300)  # sobra área vazia embaixo das linhas
    QApplication.processEvents()
    clicar(t, "Planta Cobertura")
    ctrl = t.w._ctrl_propriedades
    assert ctrl._clicada == t.vistas["Planta Cobertura"]["gid"]
    gesto(t)
    QApplication.processEvents()
    assert a.currentItem() is None and not a.selectedItems()
    assert ctrl._clicada is None
    if gesto in (esc_na_lista, vazio_da_lista):
        tecla(t, Qt.Key.Key_Delete)
        assert pedidos == [] and len(V_nomes(t)) == 2


def arrastar_divisoria(t, dy):
    h = t.w.painel_modelo._divisor.handle(1)
    a = h.rect().center()
    b = a + QPoint(0, dy)
    QTest.mousePress(h, E, pos=a)
    QApplication.sendEvent(h, QMouseEvent(QEvent.Type.MouseMove, QPointF(b), QPointF(h.mapToGlobal(b)),
                                          Qt.MouseButton.NoButton, E, Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(h, E, pos=a)
    QApplication.processEvents()


def test_divisoria_aumenta_a_lista_e_a_altura_fica(janela7):
    t = janela7
    t.w.resize(1200, 900)
    QApplication.processEvents()
    d, painel = t.w.painel_modelo._divisor, t.w.painel_modelo.painel_vistas
    minimo = t.w.minimumSizeHint().height()
    antes, conteudo = d.sizes()[0], painel.sizeHint().height()
    arrastar_divisoria(t, 120)
    grande = d.sizes()[0]
    assert grande > max(antes, conteudo) + 40
    assert t.w.minimumSizeHint().height() <= minimo  # medido antes de o painel de Ajustes mudar
    renomear(t, TERREO, "Baixa")
    painel.filtrar("baixa")
    painel.filtrar("")
    for _ in range(3):
        QApplication.processEvents()
    assert d.sizes()[0] == grande
    arrastar_divisoria(t, -2000)
    assert d.sizes()[0] >= painel.minimumSizeHint().height()  # não some


def test_sem_arrastar_a_lista_acompanha_o_grupo_recolhido(janela7):
    t = janela7
    t.w.resize(1200, 900)
    t.w.resizeDocks([t.w.painel_modelo], [700], Qt.Orientation.Vertical)  # lista longe do mínimo de 3 linhas
    aplicar(t, cortes_e_forro)
    for _ in range(3):
        QApplication.processEvents()
    d = t.w.painel_modelo._divisor
    antes = d.sizes()[0]
    a = arvore(t)
    for i in range(a.topLevelItemCount()):
        a.topLevelItem(i).setExpanded(False)
    for _ in range(3):
        QApplication.processEvents()
    assert d.sizes()[0] < antes


def test_lista_grande_nao_some_com_a_arvore_do_modelo_quando_o_painel_encolhe(janela7):
    t = janela7
    t.w.resize(1600, 1000)
    t.w.resizeDocks([t.w.painel_modelo], [700], Qt.Orientation.Vertical)
    for _ in range(4):
        QApplication.processEvents()
    d, painel = t.w.painel_modelo._divisor, t.w.painel_modelo.painel_vistas
    antes = d.sizes()
    arrastar_divisoria(t, antes[1] - 40)  # sobra pouco para o MODELO
    grande, resto = d.sizes()[:2]
    assert grande > antes[0] and resto > 0
    t.w.resizeDocks([t.w.painel_modelo], [350], Qt.Orientation.Vertical)
    for _ in range(4):
        QApplication.processEvents()
    painel.filtrar("")
    for _ in range(4):
        QApplication.processEvents()
    assert d.sizes()[1] > 0
