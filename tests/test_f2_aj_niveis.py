# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-AJ-NIVEIS: linhas de nível na aba do corte; símbolos em mm de papel (escala da vista)."""
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from openbim_app import niveis, vistas_ifc
from openbim_app.planta2d import corte_linha
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b7 import (  # noqa: F401  (fixtures)
    _aguardar, _pastas_isoladas, base, erros, janela7, linhas, planta)


@pytest.fixture
def corte(planta):
    t = planta
    with t.w.projeto.sessao.ler() as f:
        vista = vistas_ifc.ler_vista(f, t.gid)
    t.w.abrir_planta(vista)
    t.corte = t.w.ligacao_ativa()
    assert _aguardar(t.corte.pronta, 15.0) and _aguardar(lambda: t.corte.widget.niveis(), 15.0)
    return t


def lidos(t):
    with t.w.projeto.sessao.ler() as f:
        return niveis.ler_niveis(f)


def test_corte_mostra_cada_nivel_na_altura_certa_com_nome_e_cota(corte):
    t = corte
    esperados = lidos(t)
    mostrados = t.corte.widget.niveis()
    assert [x[0].split(" ")[0] for x in mostrados] == [n.nome for n in esperados]
    assert mostrados[0][0].endswith(" 0,00")
    assert mostrados[-1][0].split(" ")[-1].startswith("+")
    with t.w.projeto.sessao.ler() as f:
        k = __import__("ifcopenshell.util.unit").util.unit.calculate_unit_scale(f)
    difs = [x[1] - mostrados[0][1] for x in mostrados]
    assert difs == pytest.approx([(n.cota - esperados[0].cota) * k for n in esperados])
    assert not t.lig.widget.niveis()  # planta não desenha linha de nível


def test_mudar_nome_e_cota_atualiza_o_corte(corte):
    t = corte
    topo = lidos(t)[-1]
    antes = t.corte.widget.niveis()[-1][1]
    with t.w.projeto.sessao.ler() as f:
        k = __import__("ifcopenshell.util.unit").util.unit.calculate_unit_scale(f)
    sess, hist = t.w.projeto.sessao, t.w.projeto.historico
    plano = [niveis.Renomear(topo.guid, "Laje"), niveis.MudarCota(topo.guid, topo.cota + 0.5 / k, False)]
    t.w._aplicar_resumo(niveis.aplicar(sess, hist, plano))
    assert _aguardar(lambda: t.corte.widget.niveis()[-1][0].startswith("Laje "), 15.0)
    assert t.corte.widget.niveis()[-1][1] == pytest.approx(antes + 0.5)


def pintado(desenhar):
    img = QImage(600, 600, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.white)
    p = QPainter(img)
    desenhar(p)
    p.end()
    a = np.frombuffer(img.constBits(), np.uint8).reshape(600, 600, 4)
    ys, xs = np.nonzero((a[..., :3] < 250).any(axis=2))
    return np.ptp(ys), int((a[..., :3] < 250).any(axis=2).sum())


def test_simbolos_crescem_com_a_escala(planta):
    cortes = (corte_linha.LinhaCorte("g", "A", (0.0, 0.0), (1.0, 0.0), (0.0, 1.0)),)
    tela = lambda x, y: (100 + 300 * x, 300 - 300 * y)
    nivel = (("Terreo 0,00", 0.0),)
    for desenhar in (lambda mm: lambda p: corte_linha.pintar(p, cortes, tela, None, "#000000", "#ff0000", mm),
                     lambda mm: lambda p: corte_linha.pintar_niveis(p, nivel, (0.0, 1.0), tela, "#000000", mm)):
        a1, n1 = pintado(desenhar(4.0))
        a2, n2 = pintado(desenhar(8.0))
        assert a2 > a1 * 1.5 and n2 > n1 * 1.5
    assert corte_linha.px_por_mm(50, 0.02) == pytest.approx(corte_linha.px_por_mm(100, 0.02) / 2)


def test_linha_de_nivel_nao_atrapalha_selecao(corte):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    t = corte
    wg = t.corte.widget
    x, y = wg.mundo_para_tela(t.corte.quadro().janela[1], wg.niveis()[0][1])
    QTest.mouseClick(wg, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x), int(y)))
    QApplication.processEvents()
    assert wg.desenhos_selecionados() == ()


def test_mudar_escala_repinta_planta_e_corte(corte, monkeypatch):
    t = corte
    for lig in (t.lig, t.corte):
        pintou = []
        monkeypatch.setattr(lig.widget, "update", lambda *a, p=pintou: p.append(1))
        lig._mudar_escala(50.0)
        assert pintou
