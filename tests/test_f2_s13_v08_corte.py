# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S13-V08: corte selecionado na planta (mover, esticar, inverter, renomear, apagar)."""
import math

import pytest
from PySide6 import QtWidgets
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app import desenho2d, vistas_ifc
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b7 import (  # noqa: F401  (fixtures)
    PLANTA, _aguardar, _pastas_isoladas, base, botao_direito, erros, janela7, linhas, pixel, planta, quadro)

E, SEM, SHIFT = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier



@pytest.fixture(autouse=True)
def responde_apagar(monkeypatch):  # apagar vista sempre pergunta: responde sim
    from openbim_app.main_window import MainWindow
    monkeypatch.setattr(MainWindow, "_confirmar_apagar_vista", lambda *a: True)


def clicar(t, p):
    QTest.mouseClick(t.lig.widget, E, SEM, p)
    QApplication.processEvents()


def arrastar(t, a, b, mods=SEM):
    wg = t.lig.widget
    QTest.mousePress(wg, E, mods, a)
    # QTest.mouseMove não leva o modificador
    QApplication.sendEvent(wg, QMouseEvent(QEvent.Type.MouseMove, QPointF(b), QPointF(wg.mapToGlobal(b)),
                                           Qt.MouseButton.NoButton, E, mods))
    QTest.mouseRelease(wg, E, mods, b)
    QApplication.processEvents()


def marcar(t):
    clicar(t, pixel(t, 0.3))
    assert t.lig.widget.corte_marcado() == t.gid
    return t.lig.widget


def pontas(t):
    q = quadro(t)
    return [tuple(q.origem[i] + q.u[i] * s for i in (0, 1)) for s in q.janela[:2]]


def rev(t):
    return t.w.projeto.historico.revisao


def alca(t, nome):
    return dict(t.lig.widget.edicao_corte.alcas())[nome].toPoint()


def apertar_del(t):
    t.w.show()
    t.w.activateWindow()
    t.lig.widget.setFocus()
    QApplication.processEvents()
    QTest.keyClick(t.lig.widget, Qt.Key.Key_Delete)
    QApplication.processEvents()


def cortes_no_ifc(t):
    with t.w.projeto.sessao.ler() as f:
        return [v["gid"] for v in vistas_ifc.listar_vistas(f) if v["tipo"] == "CORTE"]


def test_clicar_marca_e_clicar_fora_e_esc_soltam(planta):
    wg = marcar(planta)
    clicar(planta, pixel(planta) + QPoint(0, 90))
    assert wg.corte_marcado() is None
    marcar(planta)
    wg.setFocus()
    QTest.keyClick(wg, Qt.Key.Key_Escape)
    assert wg.corte_marcado() is None


def test_marcar_mostra_o_corte_no_painel(planta):
    t = planta
    marcar(t)
    assert t.w.painel_propriedades.painel_vista.gid == t.gid


def test_arrastar_move_num_passo_e_desfaz(planta):
    t = planta
    marcar(t)
    antes, a = pontas(t), pixel(t, 0.3)
    arrastar(t, a, a + QPoint(0, -50))
    m = t.lig.widget.metros_por_px()
    depois = pontas(t)
    for p, q in zip(antes, depois):
        assert q == pytest.approx((p[0], p[1] + 50 * m), abs=1e-6)
    assert t.lig.widget.corte_marcado() == t.gid
    t.w.desfazer_global()
    assert pontas(t)[0] == pytest.approx(antes[0])


def test_shift_move_so_na_perpendicular(planta):
    t = planta
    marcar(t)
    antes, a = pontas(t), pixel(t, 0.3)
    arrastar(t, a, a + QPoint(0, -50), SHIFT)
    u = quadro(t).u
    d = [pontas(t)[0][i] - antes[0][i] for i in (0, 1)]
    assert math.hypot(*d) > 0.1 and d[0] * u[0] + d[1] * u[1] == pytest.approx(0, abs=1e-6)


def test_esticar_as_duas_pontas_duas_vezes(planta):
    t = planta
    marcar(t)
    ux, uy = quadro(t).u[:2]
    m = t.lig.widget.metros_por_px()
    for nome, i in (("p2", 1), ("p1", 0), ("p1", 0)):
        antes, a = pontas(t), alca(t, nome)
        arrastar(t, a, a + QPoint(40, 0))
        d = 40 * m * ux  # só a componente na direção da linha
        assert pontas(t)[i] == pytest.approx((antes[i][0] + d * ux, antes[i][1] + d * uy), abs=0.01)
        assert pontas(t)[1 - i] == pytest.approx(antes[1 - i], abs=1e-6)


def test_esticar_nao_passa_de_10_cm(planta):
    t = planta
    marcar(t)
    arrastar(t, alca(t, "p2"), alca(t, "p1") - QPoint(80, -60))
    assert math.dist(*pontas(t)) == pytest.approx(0.10, abs=1e-6)


def test_perder_o_foco_cancela_o_arrasto(planta):
    t = planta
    wg = marcar(t)
    a, r = pixel(t, 0.3), rev(t)
    QTest.mousePress(wg, E, SEM, a)
    QTest.mouseMove(wg, a + QPoint(0, -50))
    QApplication.sendEvent(wg, QFocusEvent(QEvent.Type.FocusOut))
    QTest.mouseRelease(wg, E, SEM, a + QPoint(0, -50))
    assert rev(t) == r and wg.corte_marcado() == t.gid


def test_esc_cancela_o_arrasto_e_mantem_marcado(planta):
    t = planta
    wg = marcar(t)
    a, r = pixel(t, 0.3), rev(t)
    QTest.mousePress(wg, E, SEM, a)
    QTest.mouseMove(wg, a + QPoint(0, -50))
    QTest.keyClick(wg, Qt.Key.Key_Escape)
    QTest.mouseRelease(wg, E, SEM, a + QPoint(0, -50))
    assert rev(t) == r and wg.corte_marcado() == t.gid


def test_setinha_inverte_e_o_duplo_clique_nela_nao_volta(planta):
    t = planta
    marcar(t)
    w, linha = quadro(t).w, sorted(pontas(t))
    p = alca(t, "inverter")
    QTest.mouseDClick(t.lig.widget, E, SEM, p)  # aperto extra do duplo clique não inverte de volta
    QTest.mouseRelease(t.lig.widget, E, SEM, p)
    assert quadro(t).w == pytest.approx(w)
    p = alca(t, "inverter")
    clicar(t, p)
    assert quadro(t).w == pytest.approx(tuple(-x for x in w))
    for a, b in zip(sorted(pontas(t)), linha):
        assert a == pytest.approx(b)


def test_inverter_com_desenho_2d_nao_pergunta(planta, monkeypatch):
    """PO, 29/12: o desenho 2D fica preso ao prédio (`test_f2_aj_c2d_oraculo.py`), então inverter não avisa nem pede confirmação."""
    t = planta
    desenho2d.criar_linha(t.w.projeto.sessao, t.w.projeto.historico, t.gid, [(0.0, 0.0), (1.0, 1.0)], "media")
    perguntas = []
    for classe in (QtWidgets.QDialog, QtWidgets.QMessageBox):
        for nome in ("exec", "open"):
            monkeypatch.setattr(classe, nome, lambda *a, **k: perguntas.append(a))
    for nome in ("question", "warning", "information", "critical"):
        monkeypatch.setattr(QtWidgets.QMessageBox, nome, lambda *a, **k: perguntas.append(a))
    marcar(t)
    r, w, linha = rev(t), quadro(t).w, pontas(t)
    clicar(t, alca(t, "inverter"))
    assert perguntas == []
    assert rev(t) != r and quadro(t).w == pytest.approx([-x for x in w])
    for a, b in zip(pontas(t), reversed(linha)):
        assert a == pytest.approx(b)
    t.w.desfazer_global()
    assert quadro(t).w == pytest.approx(w), "um passo só"


def test_del_apaga_o_corte_marcado(planta):
    t = planta
    wg = marcar(t)
    apertar_del(t)
    assert t.gid not in cortes_no_ifc(t)
    assert _aguardar(lambda: wg.corte_marcado() is None, 15.0)
    with t.w.projeto.sessao.ler() as f:
        assert f.by_guid(t.A)


def test_del_com_peca_marcada_nao_apaga_o_corte(planta):
    t = planta
    wg = marcar(t)
    t.v.definir_selecao((t.A,))
    assert wg.corte_marcado() is None
    apertar_del(t)
    assert t.gid in cortes_no_ifc(t)
    with t.w.projeto.sessao.ler() as f, pytest.raises(RuntimeError):
        f.by_guid(t.A)


def test_clicar_na_linha_com_peca_marcada_solta_a_peca_e_del_apaga_o_corte(planta):
    t = planta
    t.v.definir_selecao((t.A,))
    wg = marcar(t)
    assert t.v.guids_selecionados() == () and wg.selecionados() == ()
    apertar_del(t)
    assert t.gid not in cortes_no_ifc(t)
    with t.w.projeto.sessao.ler() as f:
        assert f.by_guid(t.A)


def test_menu_do_corte_marcado_renomeia_por_f2(planta, monkeypatch):
    t = planta
    marcar(t)
    assert botao_direito(t, pixel(t, 0.3), monkeypatch, escolher=None) == [
        "Abrir", "Renomear", "Inverter lado", "Alterar profundidade", "Apagar"]
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *a, **k: ("Corte novo", True))
    t.w.show()
    t.w.activateWindow()
    t.lig.widget.setFocus()
    QApplication.processEvents()
    QTest.keyClick(t.lig.widget, Qt.Key.Key_F2)
    QApplication.processEvents()
    assert _aguardar(lambda: [c.nome for c in linhas(t)] == ["Corte novo"], 15.0)


def test_sem_edicao_marca_sem_alca_e_nao_grava(planta, monkeypatch):
    t = planta
    monkeypatch.setattr(t.w, "_edicao_ligada", lambda: False)
    marcar(t)
    r, a = rev(t), pixel(t, 0.3)
    assert not t.lig.widget.edicao_corte.alcas()
    arrastar(t, a, a + QPoint(0, -50))
    apertar_del(t)
    assert rev(t) == r


def test_desfazer_a_criacao_solta_a_marca(planta):
    t = planta
    wg = marcar(t)
    t.w.desfazer_global()
    assert _aguardar(lambda: not linhas(t), 15.0) and wg.corte_marcado() is None


def test_peca_que_a_planta_nao_mostra_solta_a_marca(planta, monkeypatch):
    t = planta
    wg = marcar(t)
    monkeypatch.setattr(wg, "definir_selecao", lambda g: None)  # a ligação não entrega a peça à planta
    t.v.definir_selecao((t.A,))
    assert wg.corte_marcado() is None


def test_escolher_nivel_solta_a_marca(planta):
    t = planta
    wg = marcar(t)
    with t.w.projeto.sessao.ler() as f:
        nivel = f.by_type("IfcBuildingStorey")[0].GlobalId
    t.w._ao_pedir_pavimento(nivel)
    assert wg.corte_marcado() is None


def test_painel_segue_no_corte_depois_de_gravar(planta):
    t = planta
    wg = marcar(t)
    a = pixel(t, 0.3)
    arrastar(t, a, a + QPoint(0, -50))
    assert t.lig.aguardar(15.0)
    QApplication.processEvents()
    assert wg.corte_marcado() == t.gid and t.w.painel_propriedades.painel_vista.gid == t.gid


def test_corte_que_so_se_ve_nao_muda_a_geometria(planta, monkeypatch):
    t = planta
    wg = t.lig.widget
    wg.definir_cortes([c._replace(vertical=False) for c in wg.cortes()])
    marcar(t)
    assert not wg.edicao_corte.alcas()
    r, a = rev(t), pixel(t, 0.3)
    arrastar(t, a, a + QPoint(0, -50))
    assert rev(t) == r
    assert botao_direito(t, pixel(t, 0.3), monkeypatch, escolher=None) == [
        "Abrir", "Renomear", "Alterar profundidade", "Apagar"]


@pytest.mark.parametrize("ferramenta", ["parede", "linha"])
def test_armar_ferramenta_solta_a_marca(planta, ferramenta):
    t = planta
    wg = marcar(t)
    t.w.coluna_ferramentas.escolher_ferramenta(ferramenta)  # a mesma via dos atalhos
    assert wg.corte_marcado() is None
    apertar_del(t)
    assert t.gid in cortes_no_ifc(t)


def test_clicar_outra_vista_no_navegador_solta_a_marca(planta):
    t = planta
    wg = marcar(t)
    item = t.w.painel_modelo.painel_vistas._item(t.vistas[PLANTA]["gid"])
    t.w._ao_clicar_vista(item)
    assert wg.corte_marcado() is None
    assert t.w.painel_propriedades.painel_vista.gid == t.vistas[PLANTA]["gid"]
