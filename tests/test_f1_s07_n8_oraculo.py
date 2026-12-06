# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N8: ajustes do teste do PO em 06/12 (T1/T2).

Contrato fixado aqui (cartao F1-S07-N8):
- N8a: `viewport.captura._projetar_seguro(pontos, projetar)` nao pode mandar mais de 4096 linhas por chamada a `projetar`
  (a `Cena.projetar` recusa com `ValueError: projetar: maximo de 4096 itens`). Fatia em pedaços de ate 4096, chama o
  `projetar` o minimo de vezes (ceil(n/4096)), junta NA ORDEM e devolve (n, 2) float64, igual a projetar ponto a ponto.
  Zero pontos devolve (0, 2) sem chamar. `captura.candidatos` com mais de 4096 vertices nao levanta e acha o mais proximo.
- N8b: arrastar a alca da coluna (`objectName` "AlcaColuna") troca o formato DURANTE o arrasto (mover com o botao
  esquerdo apertado chama `definir_largura` com a posicao do mouse em px da borda esquerda da coluna, via `mapFromGlobal`
  porque a alca anda junto com a coluna). Soltar nao muda mais nada. Sem botao, ou com o botao direito, mover nao muda.
  Mover dentro do mesmo formato nao reemite `largura_mudou`.
- N8c: clique direito no botao Medir abre o menu dos modos ("Dois pontos" / "Somar trechos"); escolher la muda
  `modo_medir()`. Clique direito em Selecionar nao abre menu; com Medir desativada o menu nao abre.
  O menu pode abrir por `popup()` ou `exec()`: um temporizador acha o menu visivel, anota e escolhe/fecha. O clique
  direito vai primeiro como mouse (o Qt gera o evento de menu de contexto sozinho); se nada abrir, vai o
  `QContextMenuEvent` direto ao botao (cobre quem trata so o menu de contexto). Nao se emite
  `customContextMenuRequested` na mao, porque isso pularia a regra "desativado nao abre".
Mutantes que estes testes matam: fatiar e nao juntar (so o 1o pedaco, ou pedacos fora de ordem ou repetidos); teto 4097
ou maior (o falso estrito levanta); mais chamadas que o minimo (pedaco de 2048, 1 ponto por vez); 0 pontos chamando o
motor; saida com shape ou dtype errado; so `candidatos` consertado e nao `_projetar_seguro`, ou o contrario; formato
trocado so ao soltar; mover sem botao ou com botao direito trocando o formato; sinal reemitido dentro do mesmo formato;
soltar emitindo de novo ou desfazendo; posicao local da alca em vez de `mapFromGlobal` (oscila ao mudar de largura);
menu so no botao esquerdo ou so na seta; menu tambem no Selecionar; menu abrindo com Medir desativada; menu sem uma das
duas opcoes; escolher a opcao sem mudar o modo.
"""
import math

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.viewport import captura
from openbim_app.viewport.captura_geometria import GeometriaCaptura
from test_f1_s07_n5a_oraculo import botao, cfg, qapp  # noqa: F401  (fixtures e ajudantes da N5a)

TETO = 4096
ESQ = Qt.MouseButton.LeftButton
DIR = Qt.MouseButton.RightButton
NB = Qt.MouseButton.NoButton


# ---------- N8a: _projetar_seguro fatia em pedacos de 4096 ----------

class FalsoEstrito:
    """`Cena.projetar` de mentira: levanta com mais de 4096 linhas; senao (x*2, y*3), NaN se z < 0 (atras da camera)."""

    def __init__(self):
        self.tamanhos = []

    def __call__(self, pontos):
        if len(pontos) > TETO:
            raise ValueError("projetar: maximo de 4096 itens")
        self.tamanhos.append(len(pontos))
        saida = np.column_stack([pontos[:, 0] * 2, pontos[:, 1] * 3])
        saida[pontos[:, 2] < 0] = np.nan
        return saida


def _pontos(n):
    r = np.random.default_rng(n + 7)
    return r.uniform(-50.0, 50.0, size=(n, 3))  # todos distintos: ordem trocada ou repetida aparece


def test_zero_pontos_da_shape_0x2_sem_chamar_o_motor():
    f = FalsoEstrito()
    r = captura._projetar_seguro(np.empty((0, 3)), f)
    assert r.shape == (0, 2) and f.tamanhos == []


@pytest.mark.parametrize("n", [1, 4095, 4096, 4097, 8192, 8193, 10000, 20000])
def test_projetar_seguro_igual_ponto_a_ponto_e_nunca_passa_do_teto(n):
    pts = _pontos(n)
    f = FalsoEstrito()
    r = captura._projetar_seguro(pts, f)  # um falso que levanta com > 4096 prova que nenhuma chamada passou do teto
    assert r.shape == (n, 2) and r.dtype == np.float64
    ref = FalsoEstrito()
    esperado = np.vstack([ref(pts[i:i + 1]) for i in range(n)])
    np.testing.assert_array_equal(r, esperado)  # linha a linha, mesma ordem (inclui as linhas NaN)
    assert max(f.tamanhos) <= TETO and sum(f.tamanhos) == n
    assert len(f.tamanhos) == math.ceil(n / TETO)  # o minimo de chamadas


def test_projetar_seguro_4096_e_uma_chamada_so():
    f = FalsoEstrito()
    captura._projetar_seguro(_pontos(TETO), f)
    assert f.tamanhos == [TETO]


def test_candidatos_com_mais_de_4096_vertices_nao_levanta_e_acha_o_mais_proximo():
    """Grade 100 x 50 de vertices (5000, z=0); projecao (x*2, y*3). O cursor cai exatamente sobre o vertice k."""
    n = 5000
    idx = np.arange(n)
    verts = np.column_stack([idx % 100, idx // 100, np.zeros(n)]).astype(np.float64)
    g = GeometriaCaptura(vertices=verts, arestas=np.empty((0, 2, 3)), arcos=(), faces=())
    for k in (10, 4095, 4096, 4500, 4999):  # antes, na borda e depois do 1o pedaco
        f = FalsoEstrito()
        x, y = int(verts[k, 0]), int(verts[k, 1])
        res = captura.candidatos([g], (2.0 * x, 3.0 * y), ((0.0, 0.0, 10.0), (0.0, 0.0, -1.0)), None, f,
                                 lambda p: [True] * len(p))
        assert res, f"vertice {k} nao achado"
        assert res[0].tipo == "vertice" and res[0].dist_px < 1e-9
        assert res[0].ponto == (float(x), float(y), 0.0)
        assert max(f.tamanhos) <= TETO


# ---------- N8b: arrastar a alca troca o formato durante o arrasto ----------

def _evento(tipo, alca, alvo_x, botao_, botoes):
    """Evento do mouse na alca; `alvo_x` e a distancia (px) da borda esquerda da coluna ao cursor (posicao global)."""
    coluna = alca.parent()
    global_ = coluna.mapToGlobal(QPoint(alvo_x, alca.geometry().center().y()))
    local = alca.mapFromGlobal(global_)
    return QMouseEvent(tipo, QPointF(local), QPointF(global_), botao_, botoes, Qt.KeyboardModifier.NoModifier)


class Arrasto:
    """Coluna solta, mostrada, com o sinal gravado; metodos mandam eventos a alca na posicao ATUAL dela."""

    def __init__(self):
        self.c = ColunaFerramentas()
        self.c.show()
        QTest.qWait(30)
        self.sinais = []
        self.c.largura_mudou.connect(self.sinais.append)
        self.alca = self.c.findChild(QWidget, "AlcaColuna")
        assert self.alca is not None, "alca de arrastar nao encontrada"

    def _x_alca(self):
        return self.alca.geometry().center().x()

    def apertar(self, botao_=ESQ):
        QApplication.sendEvent(self.alca, _evento(QEvent.MouseButtonPress, self.alca, self._x_alca(), botao_, botao_))

    def mover(self, x, botoes=ESQ):
        QApplication.sendEvent(self.alca, _evento(QEvent.MouseMove, self.alca, x, NB, botoes))
        QApplication.processEvents()

    def soltar(self, x, botao_=ESQ):
        QApplication.sendEvent(self.alca, _evento(QEvent.MouseButtonRelease, self.alca, x, botao_, NB))
        QTest.qWait(30)


@pytest.fixture
def arr(qapp):  # noqa: F811
    a = Arrasto()
    yield a
    a.c.close()


def test_mover_com_botao_apertado_troca_o_formato_antes_de_soltar(arr):
    c = arr.c
    assert c.largura_formato() == 148
    arr.apertar()
    arr.mover(100)
    assert c.largura_formato() == 76 and arr.sinais == [76]  # ainda NAO soltou
    arr.mover(200)
    assert c.largura_formato() == 148 and arr.sinais == [76, 148]
    arr.mover(30)
    assert c.largura_formato() == 44 and arr.sinais == [76, 148, 44]
    arr.soltar(30)
    assert c.largura_formato() == 44 and arr.sinais == [76, 148, 44]  # soltar nao emite nem desfaz


def test_mover_em_sequencia_148_76_44_148_sem_oscilar(arr):
    """A alca anda junto com a coluna; a posicao tem de vir de mapFromGlobal, senao o formato oscila."""
    c = arr.c
    arr.apertar()
    for x, esperado in ((100, 76), (100, 76), (30, 44), (30, 44), (200, 148), (200, 148), (90, 76), (20, 44)):
        arr.mover(x)
        assert c.largura_formato() == esperado, f"mover para {x}: {c.largura_formato()} em vez de {esperado}"
        QTest.qWait(10)  # deixa o layout da nova largura rodar entre um movimento e outro
        assert c.largura_formato() == esperado
        assert c.width() == esperado
    arr.mover(200)
    arr.soltar(200)
    assert c.largura_formato() == 148 and c.width() == 148
    assert arr.sinais == [76, 44, 148, 76, 44, 148]  # sem emissao repetida nem de ida e volta


def test_larguras_do_arrasto_viram_76_148_44(arr):
    arr.apertar()
    for x, esperado in ((100, 76), (200, 148), (30, 44)):
        arr.mover(x)
        assert arr.c.largura_formato() == esperado
    arr.soltar(30)


def test_mover_dentro_do_mesmo_formato_nao_reemite(arr):
    arr.apertar()
    for x in (120, 140, 300, 148, 200):
        arr.mover(x)
    arr.soltar(200)
    assert arr.c.largura_formato() == 148 and arr.sinais == []
    arr.apertar()
    arr.mover(90)
    for x in (70, 80, 100, 65):
        arr.mover(x)
    assert arr.c.largura_formato() == 76 and arr.sinais == [76]  # antes de soltar
    arr.soltar(65)
    assert arr.c.largura_formato() == 76 and arr.sinais == [76]


def test_mover_sem_botao_apertado_nao_muda_nada(arr):
    arr.mover(30, botoes=NB)
    arr.mover(100, botoes=NB)
    assert arr.c.largura_formato() == 148 and arr.sinais == []
    arr.apertar()
    arr.soltar(148)  # apertou e soltou sem mover: nada muda
    arr.mover(30, botoes=NB)  # depois de soltar, mover sem botao tambem nao muda
    assert arr.c.largura_formato() == 148 and arr.sinais == []


def test_mover_depois_de_soltar_nao_muda(arr):
    arr.apertar()
    arr.mover(100)
    arr.soltar(100)
    arr.mover(30, botoes=ESQ)  # evento atrasado com o botao ainda marcado: o arrasto ja acabou
    assert arr.c.largura_formato() == 76 and arr.sinais == [76]


def test_botao_direito_apertado_e_movido_nao_muda_nada(arr):
    arr.apertar(DIR)
    arr.mover(30, botoes=DIR)
    arr.mover(100, botoes=DIR)
    assert arr.c.largura_formato() == 148 and arr.sinais == []
    arr.soltar(100, botao_=DIR)
    assert arr.c.largura_formato() == 148 and arr.sinais == []


# ---------- N8c: clique direito no Medir abre o menu dos modos ----------

def _menus_visiveis():
    return [m for m in QApplication.allWidgets() if isinstance(m, QMenu) and m.isVisible()]


def _fechar_menus():
    for m in _menus_visiveis():
        m.close()


def _clicar_direito(alvo, escolher=None):
    """Clica com o botao direito em `alvo`. Devolve os textos das acoes do menu visivel (None se nenhum abriu).

    Um temporizador (dentro do `exec()` tambem roda) anota o menu visivel, escolhe a acao `escolher` e fecha.
    """
    achado = {}

    def sondar():
        menus = _menus_visiveis()
        if not menus:
            return
        m = menus[-1]
        achado["textos"] = [a.text() for a in m.actions() if a.text()]
        if escolher:
            alvo_acao = next((a for a in m.actions() if a.text().replace("&", "") == escolher), None)
            assert alvo_acao is not None, f"acao {escolher!r} ausente do menu {achado['textos']}"
            alvo_acao.trigger()
        m.close()

    def uma_rodada(enviar):
        achado.clear()
        QTimer.singleShot(60, sondar)
        enviar()
        QTest.qWait(150)
        _fechar_menus()
        return achado.get("textos")

    _fechar_menus()
    textos = uma_rodada(lambda: QTest.mouseClick(alvo, DIR, Qt.KeyboardModifier.NoModifier, alvo.rect().center()))
    if textos is None and alvo.isEnabled():  # plano B: so o evento de menu de contexto
        textos = uma_rodada(lambda: QApplication.sendEvent(
            alvo, QContextMenuEvent(QContextMenuEvent.Mouse, alvo.rect().center(), alvo.mapToGlobal(alvo.rect().center()))))
    return textos


@pytest.fixture
def col(qapp):  # noqa: F811
    c = ColunaFerramentas()
    c.definir_medir_disponivel(True)
    c.show()
    QTest.qWait(30)
    yield c
    _fechar_menus()
    c.close()


def test_clique_direito_no_medir_abre_o_menu_com_os_dois_modos(col):
    textos = _clicar_direito(botao(col, "FerramentaMedir"))
    assert textos is not None, "o menu dos modos nao abriu"
    assert "Dois pontos" in textos and "Somar trechos" in textos


def test_escolher_somar_trechos_no_menu_muda_o_modo(col):
    assert col.modo_medir() == "dois_pontos"
    textos = _clicar_direito(botao(col, "FerramentaMedir"), escolher="Somar trechos")
    assert textos is not None, "o menu dos modos nao abriu"
    assert col.modo_medir() == "somar"
    _clicar_direito(botao(col, "FerramentaMedir"), escolher="Dois pontos")  # e volta
    assert col.modo_medir() == "dois_pontos"


def test_clique_direito_no_selecionar_nao_abre_menu_de_modos(col):
    assert _clicar_direito(botao(col, "FerramentaSelecionar")) is None


def test_clique_direito_no_medir_desativado_nao_abre_menu(col):
    col.definir_medir_disponivel(False)
    QTest.qWait(30)
    assert _clicar_direito(botao(col, "FerramentaMedir")) is None
    assert col.modo_medir() == "dois_pontos"
