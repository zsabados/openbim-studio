# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N5b: botao Camadas no 3D e menu de contexto no 3D (oraculo do lider).

Decisoes do PO (05/12): botao Camadas no canto superior direito da area 3D (desenho v4), SEM atalho de teclado; menu de
contexto provisorio (sera retrabalhado no design). Botao direito no 3D tambem faz o voo (WASD), entao o menu so abre
quando o direito e solto SEM arrasto e SEM voo.
Contrato:
1. `ControladorNavegacao3D.menu_pedido = Signal(float, float)` (x, y locais): emitido ao soltar o botao direito sem arrasto
   (> LIMITE_ARRASTO) e sem voo; nunca com esquerdo/meio, nem apos arrasto, nem se WASD entrou em voo.
2. `PainelViewport3D._ao_pedir_menu(x, y)` e `PainelViewport3D.menu_contexto_pedido = Signal(tuple, object)` (guids, pos global):
   peca sob o ponto fora da selecao -> emite (peca,) SEM mudar a selecao (decisao N4a.1 da S02: o direito nao altera a selecao); peca dentro da selecao -> emite a selecao inteira
   sem mexer nela; fundo -> emite ((), pos) sem limpar a selecao.
3. `PainelViewport3D.botao_camadas` (QAbstractButton, objectName "BotaoCamadas", visivel e dentro da area, topo-direita, sem
   cobrir o cubo de vistas) e `camadas_pedido = Signal()` emitido ao clicar. Sem atalho (nenhum QShortcut/QAction com tecla).
4. `ControladorVisibilidade.pedir_menu(guids, pos)` (publico) e `abrir_camadas(ancora) -> PopoverCamadas | None`
   (um so aberto por vez; None sem modelo).
5. MainWindow liga: `viewport_3d.menu_contexto_pedido -> controle_visibilidade.pedir_menu`, `viewport_3d.camadas_pedido ->
   controle_visibilidade.abrir_camadas(viewport_3d.botao_camadas)`.
Mutantes: emite com arrasto; emite com esquerdo; emite apos voo; ignora selecao multipla; limpa selecao no fundo; botao fora
da area/sem sinal; botao cobrindo o cubo; atalho extra; abrir_camadas abre varios; ligacoes da janela ausentes.
"""
import types

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QAction, QKeyEvent, QMouseEvent, QShortcut
from PySide6.QtWidgets import QAbstractButton, QApplication

from openbim_app.camera_3d import EstadoCamera
from openbim_app.main_window import MainWindow
from openbim_app.navegacao_3d import ControladorNavegacao3D
from openbim_app.viewport.painel_3d import PainelViewport3D

CAM0 = EstadoCamera((3.0, 1.0, 0.0), 20.0, 30.0, 25.0, proporcao=800 / 600)
E, D_, M_, NB = Qt.LeftButton, Qt.RightButton, Qt.MiddleButton, Qt.NoButton
ELEM = {"a": ("Parede 1", "IfcWall"), "b": ("Parede 2", "IfcWall"), "c": ("Porta 1", "IfcDoor")}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class _Alvo:
    def estado_camera(self): return CAM0  # noqa: E704
    def pivo_atual(self): return (0.0, 0.0, 0.0)  # noqa: E704
    def limpar_selecao(self): pass  # noqa: E704
    def enquadrar_tudo(self): pass  # noqa: E704
    def enquadrar_selecao(self): pass  # noqa: E704
    def aplicar_camera(self, cam, *a, **k): pass  # noqa: E704
    def selecionar_em(self, x, y, *, somar=False): return False  # noqa: E704


def _ev(ctl, tipo, x, y, botao=NB, botoes=NB):
    return ctl.processar_evento(QMouseEvent(tipo, QPointF(x, y), QPointF(x, y), botao, botoes, Qt.NoModifier), 800.0, 600.0)


@pytest.fixture
def nav(qapp):
    ctl = ControladorNavegacao3D(_Alvo())
    pedidos = []
    assert hasattr(ctl, "menu_pedido"), "ControladorNavegacao3D precisa do sinal menu_pedido(float, float)"
    ctl.menu_pedido.connect(lambda x, y: pedidos.append((x, y)))
    return ctl, pedidos


def test_direito_sem_arrasto_emite_na_posicao(nav):
    ctl, pedidos = nav
    _ev(ctl, QEvent.MouseButtonPress, 100, 120, D_, D_)
    _ev(ctl, QEvent.MouseButtonRelease, 100, 120, D_, NB)
    assert pedidos == [(100.0, 120.0)]


def test_direito_com_pequeno_tremor_ainda_emite(nav):
    ctl, pedidos = nav
    _ev(ctl, QEvent.MouseButtonPress, 100, 120, D_, D_)
    _ev(ctl, QEvent.MouseMove, 101, 121, NB, D_)
    _ev(ctl, QEvent.MouseButtonRelease, 101, 121, D_, NB)
    assert len(pedidos) == 1


def test_direito_com_arrasto_nao_emite(nav):
    ctl, pedidos = nav
    _ev(ctl, QEvent.MouseButtonPress, 100, 120, D_, D_)
    _ev(ctl, QEvent.MouseMove, 160, 150, NB, D_)
    _ev(ctl, QEvent.MouseButtonRelease, 160, 150, D_, NB)
    assert pedidos == []


@pytest.mark.parametrize("botao", [E, M_])
def test_outros_botoes_nao_emitem(nav, botao):
    ctl, pedidos = nav
    _ev(ctl, QEvent.MouseButtonPress, 100, 120, botao, botao)
    _ev(ctl, QEvent.MouseButtonRelease, 100, 120, botao, NB)
    assert pedidos == []


def test_direito_com_voo_wasd_nao_emite(nav):
    ctl, pedidos = nav
    _ev(ctl, QEvent.MouseButtonPress, 100, 120, D_, D_)
    ctl.processar_evento(QKeyEvent(QEvent.KeyPress, Qt.Key_W, Qt.NoModifier), 800.0, 600.0)
    assert ctl.em_voo()
    ctl.processar_evento(QKeyEvent(QEvent.KeyRelease, Qt.Key_W, Qt.NoModifier), 800.0, 600.0)
    _ev(ctl, QEvent.MouseButtonRelease, 100, 120, D_, NB)
    assert pedidos == []


def test_modo_b_direito_sem_arrasto_emite(nav):
    ctl, pedidos = nav
    ctl.definir_modo("B")
    _ev(ctl, QEvent.MouseButtonPress, 50, 60, D_, D_)
    _ev(ctl, QEvent.MouseButtonRelease, 50, 60, D_, NB)
    assert pedidos == [(50.0, 60.0)]


# ---------- painel 3D ----------
class _CenaFake:
    def __init__(self):
        self.alvo = None

    def selecionar(self, x, y):
        return self.alvo

    def definir_selecao(self, guids): pass  # noqa: E704
    def limpar(self): pass  # noqa: E704


@pytest.fixture
def painel(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    p = PainelViewport3D()
    p.mostrar_dialogos = False
    p.resize(600, 400)
    p.show()
    qapp.processEvents()
    yield p
    p._cena = None  # a cena falsa nao sabe parar
    p.fechar()
    p.close()


def test_menu_no_3d_em_peca_fora_da_selecao_emite_so_ela_sem_mexer_na_selecao(painel):
    cena = _CenaFake()
    painel._cena = cena
    painel._caixas = {"a": None, "b": None, "c": None}
    painel._guids_sel = ("b",)
    cena.alvo = "a"
    vistos = []
    painel.menu_contexto_pedido.connect(lambda g, pos: vistos.append(g))
    painel._ao_pedir_menu(50.0, 50.0)
    assert vistos == [("a",)] and painel._guids_sel == ("b",)
    painel._cena = None


def test_menu_no_3d_em_peca_da_selecao_usa_a_selecao_inteira(painel):
    cena = _CenaFake()
    painel._cena = cena
    painel._caixas = {"a": None, "b": None, "c": None}
    painel._guids_sel = ("a", "b")
    cena.alvo = "b"
    vistos = []
    painel.menu_contexto_pedido.connect(lambda g, pos: vistos.append(g))
    painel._ao_pedir_menu(50.0, 50.0)
    assert vistos == [("a", "b")] and painel._guids_sel == ("a", "b")
    painel._cena = None


def test_menu_no_3d_no_fundo_emite_vazio_sem_limpar_selecao(painel):
    cena = _CenaFake()
    painel._cena = cena
    painel._caixas = {"a": None}
    painel._guids_sel = ("a",)
    cena.alvo = None
    vistos = []
    painel.menu_contexto_pedido.connect(lambda g, pos: vistos.append(g))
    painel._ao_pedir_menu(50.0, 50.0)
    assert vistos == [()] and painel._guids_sel == ("a",)
    painel._cena = None


def test_botao_camadas_existe_no_topo_direita_sem_cobrir_o_cubo(janela, qapp):
    janela.show()
    qapp.processEvents()
    painel = janela.viewport_3d
    assert not painel.botao_camadas.isVisible()  # C4a: o botao antigo do canto do 3D fica escondido
    b = janela.abas.botao_camadas
    assert isinstance(b, QAbstractButton) and b.objectName() == "BotaoCamadasAbas" and b.isVisible()
    r = b.geometry()
    assert 0 <= r.left() and r.right() <= janela.abas.width() and r.top() < 60
    assert r.center().x() > janela.abas.width() * 0.5
    cv = painel.cubo_vistas
    if cv.isVisible():
        rc = cv.rect().translated(cv.mapTo(janela.abas, cv.rect().topLeft()))
        assert not r.intersects(rc)


def test_clicar_no_botao_emite_camadas_pedido(painel):
    vistos = []
    painel.camadas_pedido.connect(lambda: vistos.append(1))
    painel.botao_camadas.click()
    assert vistos == [1]


def test_sem_atalho_para_camadas(painel):
    assert painel.botao_camadas.shortcut().isEmpty()
    for a in painel.findChildren(QAction):
        assert "camadas" not in a.text().lower() or a.shortcut().isEmpty()
    for s in painel.findChildren(QShortcut):
        assert not s.key().toString() or "camadas" not in (s.objectName() or "").lower()


# ---------- controlador e janela ----------
@pytest.fixture
def janela(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-j"))
    w = MainWindow()
    w.controle_visibilidade.definir_modelo(ELEM, com_desenho=ELEM)
    yield w
    w.close()


def test_janela_liga_menu_do_3d_ao_controlador(janela):
    vistos = []
    janela.controle_visibilidade._exibir = lambda menu, pos: vistos.append([a.text() for a in menu.actions()])
    janela.viewport_3d.menu_contexto_pedido.emit(("a",), None)
    assert len(vistos) == 1 and "Ocultar elemento" in vistos[0]


def test_janela_liga_botao_camadas_ao_controlador(janela):
    chamadas = []
    janela.controle_visibilidade.abrir_camadas = lambda ancora: chamadas.append(ancora)
    janela.abas.camadas_pedido.emit()
    assert chamadas == [janela.abas.botao_camadas]


def test_abrir_camadas_um_so_por_vez_e_none_sem_modelo(janela, qapp):
    c = janela.controle_visibilidade
    p1 = c.abrir_camadas(janela.viewport_3d.botao_camadas)
    assert p1 is not None and p1.isVisible()
    p2 = c.abrir_camadas(janela.viewport_3d.botao_camadas)
    assert p2 is not None and p2.isVisible() and not p1.isVisible()
    p2.close()
    c.limpar()
    assert c.abrir_camadas(janela.viewport_3d.botao_camadas) is None
