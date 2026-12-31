# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B7: linha do corte na planta (nome, setas, duplo clique abre, botão direito muda a profundidade)."""
import math

import pytest
from PySide6 import QtWidgets
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from openbim_app import vistas_ifc
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    A_, B_, DESL, _aguardar, _pastas_isoladas, abrir, base, carregar, erros, gravar, janela7, peca)

PLANTA = "Planta Térreo"


@pytest.fixture
def planta(base):
    t = base
    t.avisos = []
    t.v.aviso_estado.connect(lambda m, _ms: t.avisos.append(m))
    t.A = peca(t, nivel="Térreo")
    carregar(t, {t.A: A_})
    t.w._aplicar_resumo(gravar(t, lambda f: vistas_ifc.apagar_vista(f, t.gid))[1])  # o corte da fixture `base`
    t.gid = novo(t, "Corte A", (-2.0, 0.5), (4.0, 0.5 + 6.0 * math.tan(math.radians(30))), (0.0, 8.0))
    t.w.abrir_planta(t.vistas[PLANTA])
    t.lig = t.w.ligacao_ativa()
    assert _aguardar(t.lig.pronta, 15.0) and _aguardar(lambda: linhas(t), 15.0)
    wg = t.lig.widget
    wg.enquadrar()
    dx, dy = t.lig._desl_3d()[:2]
    wg.definir_vista((1.0 - dx, 2.0 - dy), 0.02)
    QApplication.processEvents()
    return t


def novo(t, nome, p1, p2, lado, prof=4.0):
    g, resumo = gravar(t, lambda f: vistas_ifc.criar_corte(f, nome, p1, p2, lado, prof, (-5.0, 8.0)))
    t.w._aplicar_resumo(resumo)
    return g


def linhas(t, lig=None):
    return (lig or t.lig).widget.cortes()


def quadro(t, gid=None):
    with t.w.projeto.sessao.ler() as f:
        return vistas_ifc.ler_quadro(f, gid or t.gid)


def mundo(t, ponto):
    dx, dy = t.lig._desl_3d()[:2]
    return ponto[0] + dx, ponto[1] + dy


def pixel(t, fracao=0.5):
    (c,) = linhas(t)
    a, b = c.p1, c.p2
    px, py = t.lig.widget.mundo_para_tela(a[0] + (b[0] - a[0]) * fracao, a[1] + (b[1] - a[1]) * fracao)
    return QPoint(round(px), round(py))


def duplo(t, p):
    QTest.mouseClick(t.lig.widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseDClick(t.lig.widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseRelease(t.lig.widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QApplication.processEvents()


def botao_direito(t, p, monkeypatch, escolher="Alterar profundidade"):
    vistos = []


    class Menu(QMenu):  # o exec do C++ bloqueia e não aceita troca na classe
        def exec(self, *_):
            vistos.extend(a.text() for a in self.actions())
            for a in self.actions():
                if a.text() == escolher:
                    a.trigger()
    monkeypatch.setattr(QtWidgets, "QMenu", Menu)
    wg = t.lig.widget
    QApplication.sendEvent(wg, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, p, wg.mapToGlobal(p)))
    QApplication.processEvents()
    return vistos


def campo(t):
    from PySide6.QtWidgets import QLineEdit
    eds = [e for e in t.lig.widget.findChildren(QLineEdit, "campo_profundidade") if not e.isHidden()]
    return eds[0] if eds else None


def responder(ed, texto):
    ed.selectAll()
    QTest.keyClick(ed, Qt.Key.Key_Delete)
    QTest.keyClicks(ed, texto)
    QTest.keyClick(ed, Qt.Key.Key_Return)
    QApplication.processEvents()


def test_posicao_a_30_graus_com_deslocamento_nome_e_lado(planta):
    t = planta
    assert t.lig._desl_3d() == pytest.approx(DESL)
    (c,) = linhas(t)
    assert c.nome == "Corte A" and c.gid == t.gid
    pontas = sorted([mundo(t, c.p1), mundo(t, c.p2)])
    assert pontas[0] == pytest.approx((-2.0, 0.5)) and pontas[1] == pytest.approx((4.0, 0.5 + 6 * math.tan(math.radians(30))))
    assert c.olhar == pytest.approx((-math.sin(math.radians(30)), math.cos(math.radians(30))))


def test_position_deslocada_de_outro_programa(planta):
    t = planta
    q = quadro(t)

    def mexer(f):
        bloco = vistas_ifc._bloco(f.by_guid(t.gid))
        k = 1.0 / __import__("ifcopenshell.util.unit").util.unit.calculate_unit_scale(f)
        bloco.Position.Location.Coordinates = (1.0 * k, 0.0, -4.0 * k)
    t.w._aplicar_resumo(gravar(t, mexer)[1])
    esperado = (q.origem[0] + q.u[0], q.origem[1] + q.u[1])
    assert _aguardar(lambda: mundo(t, linhas(t)[0].p1) == pytest.approx(esperado), 15.0)


def test_nas_plantas_de_todos_os_niveis_e_nao_na_aba_do_corte(planta):
    t = planta
    outra = abrir(t, "Planta Cobertura")
    assert _aguardar(lambda: linhas(t, outra), 15.0)
    with t.w.projeto.sessao.ler() as f:
        vista = vistas_ifc.ler_vista(f, t.gid)
    t.w.abrir_planta(vista)
    lig = t.w.ligacao_ativa()
    assert _aguardar(lig.pronta, 15.0) and lig.aguardar(15.0) and not linhas(t, lig)


def test_some_ao_desfazer_e_volta_ao_refazer(planta):
    t = planta
    t.w.desfazer_global()
    assert _aguardar(lambda: not linhas(t), 15.0)
    t.w.desfazer_global(refazer=True)
    assert _aguardar(lambda: linhas(t), 15.0)


def test_corte_sem_direcao_ou_sem_volume_nao_derruba_os_outros(planta):
    t = planta
    g1, r1 = gravar(t, lambda f: vistas_ifc.criar_vista(f, "sem direção", "CORTE"))
    g2 = novo(t, "solto", (0.0, -3.0), (2.0, -3.0), (1.0, -1.0))
    _, r2 = gravar(t, lambda f: setattr(f.by_guid(g2), "Representation", None))
    t.w._aplicar_resumo(r1)
    t.w._aplicar_resumo(r2)
    assert t.lig.aguardar(15.0) and [c.gid for c in linhas(t)] == [t.gid]


def test_cliques_na_linha_nao_mudam_a_selecao(planta, monkeypatch):
    t = planta
    wg = t.lig.widget
    t.v.definir_selecao((t.A,))
    p = pixel(t, 0.55)
    QTest.mouseClick(wg, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert t.v.guids_selecionados() == () and wg.selecionados() == ()
    botao_direito(t, p, monkeypatch, escolher=None)
    duplo(t, p)
    assert t.v.guids_selecionados() == ()
    assert t.w.ligacao_ativa().gid == t.gid and t.w.ligacao_ativa()._tipo == "CORTE"


def test_duplo_clique_abre_mesmo_sem_edicao_e_longe_nao(planta, monkeypatch):
    t = planta
    monkeypatch.setattr(t.w, "_edicao_ligada", lambda: False)
    duplo(t, pixel(t) + QPoint(0, 30))
    assert t.w.ligacao_ativa() is t.lig
    assert not botao_direito(t, pixel(t), monkeypatch)
    duplo(t, pixel(t))
    assert t.w.ligacao_ativa().gid == t.gid


def test_nao_entra_na_caixa_nem_no_ima(planta):
    t = planta
    wg = t.lig.widget
    assert t.gid not in t.lig.camada.guids()
    fora = QPoint(2, 2), QPoint(wg.width() - 2, wg.height() - 2)
    QTest.mousePress(wg, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, fora[0])
    QTest.mouseMove(wg, fora[1])
    QTest.mouseRelease(wg, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, fora[1])
    assert t.gid not in wg.selecionados()
    (c,) = linhas(t)
    assert wg._snap(c.p1[0] + 0.03, c.p1[1]) == pytest.approx((c.p1[0] + 0.03, c.p1[1]))


def test_menu_muda_a_profundidade_num_passo_e_refaz_a_aba(planta, monkeypatch):
    t = planta
    with t.w.projeto.sessao.ler() as f:
        vista = vistas_ifc.ler_vista(f, t.gid)
    t.w.abrir_planta(vista)
    corte = t.w.ligacao_ativa()
    assert _aguardar(corte.pronta, 15.0)
    t.w.abrir_planta(t.vistas[PLANTA])
    antes = linhas(t)
    assert botao_direito(t, pixel(t), monkeypatch) == ["Alterar profundidade"]
    ed = campo(t)
    assert ed is not None and ed.text() == "4,00" and ed.selectedText() == "4,00"
    rev = t.w.projeto.historico.revisao
    responder(ed, "2,5")
    assert quadro(t).profundidade == pytest.approx(2.5) and t.w.projeto.historico.revisao != rev
    assert t.lig.ferramenta is None and campo(t) is None
    assert _aguardar(lambda: corte.quadro().profundidade == pytest.approx(2.5), 15.0)
    assert linhas(t) == antes
    t.w.desfazer_global()
    assert quadro(t).profundidade == pytest.approx(4.0) and linhas(t) == antes


@pytest.mark.parametrize("texto", ["", "0", "-1", "abc"])
def test_valor_invalido_nao_grava_e_esc_sai(planta, monkeypatch, texto):
    t = planta
    botao_direito(t, pixel(t), monkeypatch)
    ed, rev = campo(t), t.w.projeto.historico.revisao
    responder(ed, texto)
    assert campo(t) is ed and t.w.projeto.historico.revisao == rev
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert campo(t) is None and t.lig.ferramenta is None and t.w.projeto.historico.revisao == rev


def test_enter_sem_mudar_nao_grava(planta, monkeypatch):
    t = planta
    botao_direito(t, pixel(t), monkeypatch)
    rev = t.w.projeto.historico.revisao
    QTest.keyClick(campo(t), Qt.Key.Key_Return)
    QApplication.processEvents()
    assert campo(t) is None and t.w.projeto.historico.revisao == rev


@pytest.mark.parametrize("caso,aviso", [
    ("girado", "O volume deste corte está girado; o desenho pode não bater."),
    ("inclinado", "Corte inclinado de outro programa: só dá para ver.")])
def test_de_outro_programa_avisa_e_nao_grava(planta, monkeypatch, caso, aviso):
    t = planta

    def estragar(f):
        a = f.by_guid(t.gid)
        d = lambda *v: f.create_entity("IfcDirection", DirectionRatios=v)
        if caso == "girado":
            pos = vistas_ifc._bloco(a).Position
            pos.Axis, pos.RefDirection = d(0.0, 0.0, 1.0), d(0.0, 1.0, 0.0)
        else:
            eixo = a.ObjectPlacement.RelativePlacement
            eixo.Axis, eixo.RefDirection = d(0.0, -1.0, 0.3), d(1.0, 0.0, 0.0)
    t.w._aplicar_resumo(gravar(t, estragar)[1])
    assert t.lig.aguardar(15.0)
    rev = t.w.projeto.historico.revisao
    botao_direito(t, pixel(t), monkeypatch)
    assert campo(t) is None and t.w.projeto.historico.revisao == rev
    assert any("só dá para ver" in m for m in t.avisos)
    with t.w.projeto.sessao.ler() as f:
        vista = vistas_ifc.ler_vista(f, t.gid)
    t.avisos.clear()
    t.w.abrir_planta(vista)
    assert _aguardar(lambda: aviso in t.avisos, 15.0)


def test_modelo_ocupado_mantem_o_campo(planta, monkeypatch):
    from openbim_app.sessao_modelo import ModeloOcupado
    t = planta
    botao_direito(t, pixel(t), monkeypatch)
    ed = campo(t)

    def ocupado(*a, **k):
        raise ModeloOcupado("x")
    monkeypatch.setattr(t.w.projeto.sessao, "escrever", ocupado)
    responder(ed, "2")
    assert campo(t) is ed


def test_linha_sobre_parede_selecionada_nao_mexe_nela(planta, monkeypatch):
    t = planta
    wg = t.lig.widget
    g = novo(t, "Corte B", (-2.0, 1.1), (6.0, 1.1), (0.0, 5.0))  # passa por dentro da parede A
    assert _aguardar(lambda: len(linhas(t)) == 2, 15.0)
    t.v.definir_selecao((t.A,))
    dx, dy = t.lig._desl_3d()[:2]
    p = QPoint(*(round(v) for v in wg.mundo_para_tela(2.0 - dx, 1.1 - dy)))
    rev = t.w.projeto.historico.revisao
    for mods in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier):
        QTest.mouseClick(wg, Qt.MouseButton.LeftButton, mods, p)
    t.v.definir_selecao((t.A,))  # PO 28/12: com peça marcada o 1º aperto só marca o corte (já marcado, arrastaria)
    QTest.mousePress(wg, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseMove(wg, p + QPoint(0, 20))
    QTest.mouseRelease(wg, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p + QPoint(0, 20))
    assert t.v.guids_selecionados() == () and wg.selecionados() == ()
    assert t.w.projeto.historico.revisao == rev
    duplo(t, p)
    assert t.v.guids_selecionados() == () and t.w.ligacao_ativa().gid == g


def test_digitar_o_valor_arredondado_grava(planta, monkeypatch):
    t = planta
    t.w._aplicar_resumo(gravar(t, lambda f: vistas_ifc.mudar_profundidade(f, t.gid, 2.504))[1])
    assert t.lig.aguardar(15.0)
    botao_direito(t, pixel(t), monkeypatch)
    rev = t.w.projeto.historico.revisao
    QTest.keyClick(campo(t), Qt.Key.Key_Return)
    QApplication.processEvents()
    assert campo(t) is None and t.w.projeto.historico.revisao == rev
    botao_direito(t, pixel(t), monkeypatch)
    responder(campo(t), "2,50")
    assert quadro(t).profundidade == pytest.approx(2.5)
