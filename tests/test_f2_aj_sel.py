# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-AJ-SEL: ao arrastar a caixa, o destaque mostra o que o soltar vai selecionar (planta e corte)."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app.planta2d.desenho2d_estilo import Desenho
from openbim_app.planta2d.vista import VistaPlanta
from test_f2_v2d_c6_oraculo import _camada, _caixa, _q, criar, qapp  # noqa: F401


def _realce(v):
    return ({c.guid for c in v.comandos_desenho() if c.tipo == "preselecao"},
            {c.guid for c in v.comandos_desenho() if c.tipo == "selecao"})


def _duas(criar):  # a cabe inteira na caixa de (-2, -1) a (1, 1); b so encosta
    return criar(_camada(a=_caixa(-1.0, -0.2, 0.0, 0.2), b=_caixa(0.5, -0.2, 2.0, 0.2)))


def _arrastar(v, de, para, mod=Qt.NoModifier):
    QTest.mousePress(v, Qt.LeftButton, mod, _q(v, *de))
    QTest.mouseMove(v, _q(v, *para))
    v.repaint()


@pytest.mark.parametrize("corte", [False, True])
def test_caixa_realca_o_que_vai_ser_selecionado(criar, corte):
    v = _duas(criar)
    v.corte = corte
    pedidos = []
    v.selecao_pedida.connect(pedidos.append)
    _arrastar(v, (-2, -1), (1, 1))  # esquerda para direita: so inteiras
    assert _realce(v)[0] == {"a"}
    QTest.mouseMove(v, _q(v, 3, 1))  # cresce: agora as duas cabem
    assert _realce(v)[0] == {"a", "b"}
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, 3, 1))
    assert pedidos[-1] == ("a", "b") and _realce(v) == (set(), {"a", "b"})


def test_direita_para_esquerda_pega_as_encostadas(criar):
    v = _duas(criar)
    _arrastar(v, (1, 1), (-2, -1))
    assert _realce(v)[0] == {"a", "b"}


def test_sem_ctrl_a_selecao_antiga_apaga_durante_o_arrasto_com_ctrl_fica(criar):
    v = _duas(criar)
    v.definir_selecao(("b",))
    _arrastar(v, (-2, -1), (0.2, 1))
    assert _realce(v) == ({"a"}, set())
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, _q(v, 0.2, 1))
    v.definir_selecao(("b",))
    _arrastar(v, (-2, -1), (0.2, 1), Qt.ControlModifier)
    assert _realce(v) == ({"a"}, {"b"})


def test_voltar_ao_ponto_do_aperto_nao_realca(criar):
    v = _duas(criar)
    _arrastar(v, (-2, -1), (1, 1))
    QTest.mouseMove(v, _q(v, -2, -1) + QPoint(1, 0))  # soltar aqui e clique, nao caixa
    assert _realce(v)[0] == set()


def test_muitos_mouse_move_nao_montam_o_contorno_de_novo(criar, monkeypatch):
    v = criar(_camada(**{f"p{i}": _caixa(-3 + i * 0.01, -0.2, -2.995 + i * 0.01, 0.2) for i in range(500)}))
    chamadas = []
    original = VistaPlanta._contorno
    monkeypatch.setattr(VistaPlanta, "_contorno", lambda self, p: chamadas.append(1) or original(self, p))
    _arrastar(v, (-3.5, -1), (3, 1))
    n = len(chamadas)
    assert len(_realce(v)[0]) == 500
    for k in range(5):
        QTest.mouseMove(v, _q(v, 3, 1) + QPoint(k, 0))
        v.repaint()
    assert len(chamadas) == n


@pytest.mark.parametrize("marcado", ["desenho", "peca"])
def test_com_ctrl_pecas_e_desenhos_nao_ficam_acesos_juntos(criar, marcado):
    v = _duas(criar)
    v.definir_desenhos((Desenho("d1", "linha", ((2.5, 2.0), (3.0, 2.0)), None),))
    if marcado == "desenho":  # caixa pega a peca: o desenho marcado sai ao soltar
        v.definir_desenhos_selecionados(("d1",))
        _arrastar(v, (-2, -1), (0.2, 1), Qt.ControlModifier)
        assert _realce(v) == ({"a"}, set())
    else:  # caixa pega so o desenho: a peca marcada sai ao soltar
        v.definir_selecao(("b",))
        _arrastar(v, (2.2, 1.8), (3.5, 2.3), Qt.ControlModifier)
        assert _realce(v) == ({"d1"}, set())


def test_quadro_com_o_mesmo_conjunto_reusa_o_realce_pintado(criar, monkeypatch):
    v = _duas(criar)
    chamadas = []
    original = VistaPlanta._blocos_caixa
    monkeypatch.setattr(VistaPlanta, "_blocos_caixa", lambda self, *a: chamadas.append(1) or original(self, *a))
    _arrastar(v, (-2, -1), (1, 1))
    n = len(chamadas)
    QTest.mouseMove(v, _q(v, 1.1, 1))  # a caixa muda, o conjunto nao
    v.repaint()
    assert len(chamadas) == n
    QTest.mouseMove(v, _q(v, 3, 1))  # entra b: repinta
    v.repaint()
    assert len(chamadas) > n
    cor = v.grab().toImage().pixelColor(_q(v, -1.0, 0.0))
    assert cor.blue() > 200 and cor.red() < 100  # o realce pintado esta na tela
