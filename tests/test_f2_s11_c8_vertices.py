# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C8, testes do implementador: alças dos vértices e troca de tipo do desenho 2D marcado."""
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from test_f2_s11_c7_oraculo import (  # noqa: F401  (fixtures)
    CTRL, LINHA, OUTRA, QUADRO, SHIFT, _limpa, _pastas_isoladas, abrir, apertar, arrastar, clicar, com_cena, criar,
    erros, janela8, no_mundo, novo, passos, so_pecas, soltar, t)

from test_f1_s08_c6a2_oraculo_a import _aguardar

from openbim_app import desenho2d


def lido(t, g):
    return next(d for d in desenho2d.ler_desenhos(t.w.projeto.sessao._arquivo, t.lig.gid) if d.guid == g)


def alcas(t):
    return np.array(t.lig.widget.alcas())


def esperar(cond):  # a releitura do desenho é no fundo
    assert _aguardar(cond, 10.0)


def visivel(t):
    return t.w._acao_barra_desenho2d_sel.isVisible()


def tipos(t):
    return [d.tipo for d in t.lig.widget._desenhos]


def puxar(t, de, para, mods=Qt.KeyboardModifier.NoModifier):
    apertar(t.lig, *de)
    arrastar(t.lig, *para, mods)
    soltar(t.lig, *para, mods)


def test_alcas_so_com_um_desenho_marcado(t):  # noqa: F811
    a, b = criar(t, LINHA), criar(t, OUTRA)
    assert t.lig.widget.alcas() == []
    clicar(t, -8, 21)
    assert np.allclose(alcas(t), LINHA, atol=1e-6)
    clicar(t, -8, 22, CTRL)
    assert t.lig.widget.alcas() == [] and b


def test_puxar_vertice_grava_um_passo_so_nele(t, erros):  # noqa: F811
    g = criar(t, QUADRO, "solido")
    clicar(t, -5, 21)
    n, antes = passos(t), no_mundo(t, g)
    puxar(t, QUADRO[0], (-5.5, 20.2))
    esperar(lambda: np.allclose(alcas(t)[0], (-5.5, 20.2), atol=0.02))
    depois = no_mundo(t, g)
    assert passos(t) == n + 1 and np.allclose(depois[0] - antes[0], (-0.5, -0.3), atol=0.02)
    assert np.allclose(depois[1:4], antes[1:4])
    assert t.lig.ferramenta is None and t.lig.widget.desenhos_selecionados() == (g,) and erros == []


def test_shift_trava_e_esc_e_mesmo_lugar_nao_gravam(t):  # noqa: F811
    g = criar(t, LINHA)
    clicar(t, -8, 21)
    n, antes = passos(t), no_mundo(t, g)
    apertar(t.lig, *LINHA[1])
    arrastar(t.lig, -6, 22)
    QTest.keyClick(t.lig.widget, Qt.Key_Escape)
    soltar(t.lig, -6, 22)
    assert passos(t) == n and t.lig.ferramenta is None
    apertar(t.lig, *LINHA[1])
    arrastar(t.lig, -6, 22)
    soltar(t.lig, -7.02, 21.0)  # voltou ao próprio vértice (1 px): não grava
    clicar(t, -7, 21)
    assert passos(t) == n and t.lig.ferramenta is None
    puxar(t, LINHA[1], (-6.0, 21.3), SHIFT)
    assert passos(t) == n + 1 and abs(no_mundo(t, g)[1][1] - antes[1][1]) < 1e-6


def test_vertice_cola_no_vertice_de_outro_desenho(t):  # noqa: F811
    g, o = criar(t, LINHA), criar(t, OUTRA)
    t.lig.widget.definir_snaps_ativos({"final"})
    clicar(t, -8, 21)
    puxar(t, LINHA[0], (-8.95, 21.96))
    assert np.allclose(no_mundo(t, g)[0], no_mundo(t, o)[0], atol=1e-6)


def test_contorno_cruzado_recusa_e_volta(t):  # noqa: F811
    g = criar(t, QUADRO, "solido")
    clicar(t, -5, 21)
    n, antes, avisos = passos(t), no_mundo(t, g), len(t.avisos)
    puxar(t, QUADRO[0], (-3.5, 21.0))  # cruza o lado direito
    assert passos(t) == n and np.allclose(no_mundo(t, g), antes) and t.lig.ferramenta is None
    assert any("cruzado" in a for a in t.avisos[avisos:]) and np.allclose(alcas(t), QUADRO, atol=1e-6)


def test_linha_de_200_vertices_puxa_o_mais_perto_e_move_pelo_meio(t):  # noqa: F811
    pts = [(-11 + 0.04 * i, 21.0 + 0.5 * (i % 2)) for i in range(200)]
    g = criar(t, pts)
    t.lig.widget.definir_desenhos_selecionados((g,))
    assert len(t.lig.widget.alcas()) == 200
    px, py = t.lig.widget.mundo_para_tela(*pts[100])
    from PySide6.QtCore import QPointF
    assert t.lig.widget._hit_alca(QPointF(px + 1.6, py)) == 100  # a 101 está a 2 px
    n, antes = passos(t), no_mundo(t, g)
    meio = tuple((np.add(pts[100], pts[101]) / 2).tolist())
    puxar(t, meio, (meio[0], meio[1] + 1.0))
    assert passos(t) == n + 1 and np.allclose(no_mundo(t, g) - antes, (0, 1.0), atol=0.05)


def test_barra_troca_o_tipo_do_marcado_sem_mudar_o_da_ferramenta(t, erros):  # noqa: F811
    w, a, b = t.w, criar(t, LINHA), criar(t, OUTRA)
    barra = w.barra_desenho2d_sel
    assert not visivel(t)
    clicar(t, -8, 21)
    assert visivel(t) and barra._combo("tipo").currentData() == "fina"
    n = passos(t)
    barra.escolher("tipo", "grossa")
    assert passos(t) == n + 1 and lido(t, a).tipo == "grossa" and lido(t, b).tipo == "fina"
    assert w.barra_desenho2d._combo("tipo").currentData() == "fina"
    clicar(t, -8, 22, CTRL)
    esperar(lambda: tipos(t) == ["grossa", "fina"])
    assert barra._combo("tipo").currentIndex() == -1  # valores diferentes
    barra.escolher("tipo", "tracejada")
    assert passos(t) == n + 2 and {lido(t, a).tipo, lido(t, b).tipo} == {"tracejada"}
    w.desfazer_global()
    esperar(lambda: tipos(t) == ["grossa", "fina"])
    w.desfazer_global()
    t.lig.widget.definir_desenhos_selecionados((a,))
    esperar(lambda: barra._combo("tipo").currentData() == "fina")  # a barra segue o desfazer
    assert erros == []
    so_pecas(t, t.A, em=(-8, 20))
    assert not visivel(t)


def test_barra_da_area_e_selecao_de_classes_diferentes(t):  # noqa: F811
    barra = t.w.barra_desenho2d_sel
    g, l = criar(t, QUADRO, "linhas_45"), criar(t, LINHA)
    clicar(t, -5, 21)
    assert barra._combo("preenchimento").currentData() == "linhas_45"
    barra.escolher("preenchimento", "concreto")
    esperar(lambda: "concreto" in [d.preenchimento for d in t.lig.widget._desenhos])
    barra.escolher("contorno", "sem")
    assert (lido(t, g).tipo, lido(t, g).contorno) == ("concreto", "sem")
    t.lig.widget.definir_desenhos_selecionados((g, l))
    assert not visivel(t)
    t.lig.widget.definir_desenhos_selecionados((g,))
    t.w._acionar_comando("mover")  # ferramenta armada esconde a barra
    assert not visivel(t)


def test_apertar_a_alca_nao_desloca_a_planta_e_soltar_no_mesmo_lugar_nao_grava(t):  # noqa: F811
    t.w.resize(1300, 800)
    t.w.show()
    criar(t, LINHA)
    clicar(t, -8, 21)
    QApplication.processEvents()
    w, n = t.lig.widget, passos(t)
    onde = lambda: (w.mapTo(t.w, QPoint(0, 0)), w.size())
    antes = onde()
    px = QPoint(*(round(c) for c in w.mundo_para_tela(*LINHA[1])))
    tela = w.mapToGlobal(px)
    QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, px)
    QApplication.processEvents()
    assert t.lig.ferramenta is not None and onde() == antes and not t.w.barra_desenho2d_sel.isEnabled()
    QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, w.mapFromGlobal(tela))
    assert passos(t) == n


def test_teclas_com_o_vertice_na_mao(t, erros, capsys):  # noqa: F811
    criar(t, LINHA)
    clicar(t, -8, 21)
    apertar(t.lig, *LINHA[1])
    f = t.lig.ferramenta
    for tecla in (Qt.Key_Shift, Qt.Key_E, Qt.Key_Escape, Qt.Key_Backspace, Qt.Key_Minus, Qt.Key_Comma, Qt.Key_5):
        QTest.keyClick(t.lig.widget, tecla)
    assert t.lig.ferramenta is f and f.snaps.letra is None
    QTest.keyClick(t.lig.widget, Qt.Key_Escape)
    assert t.lig.ferramenta is None and t.w.barra_desenho2d_sel.isEnabled() and erros == []
    assert "Traceback" not in capsys.readouterr().err


def test_ima_fecha_folga_menor_que_3_px(t):  # noqa: F811
    g, o = criar(t, LINHA), criar(t, ((-9.04, 21.0), (-9.04, 22.0)))  # folga de 2 px
    t.lig.widget.definir_snaps_ativos({"final"})
    t.lig.widget.definir_desenhos_selecionados((g,))
    n = passos(t)
    clicar(t, *LINHA[0])  # arma
    clicar(t, -9.04, 21.0)
    assert passos(t) == n + 1 and np.allclose(no_mundo(t, g)[0], no_mundo(t, o)[0], atol=1e-6)


def test_troca_recusada_volta_o_combo(t, monkeypatch):  # noqa: F811
    criar(t, LINHA)
    clicar(t, -8, 21)
    n = passos(t)
    monkeypatch.setattr(t.w, "_edicao_ligada", lambda: False)
    t.w.barra_desenho2d_sel.escolher("tipo", "grossa")
    assert passos(t) == n and t.w.barra_desenho2d_sel.valor("tipo") == "fina"


def test_desfazer_com_a_alca_armada_solta_a_ferramenta(t, erros):  # noqa: F811
    g = criar(t, LINHA)
    clicar(t, -8, 21)
    clicar(t, *LINHA[1])  # arma a alça
    assert t.lig.ferramenta is not None
    n = passos(t)
    t.w.desfazer_global()
    esperar(lambda: g not in {d.guid for d in t.lig.widget._desenhos})
    assert t.lig.ferramenta is None and passos(t) == n - 1 and erros == []
