# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N4c: 3 defeitos achados pelo PO no app (voo sem foco, W engolido, selecao pega a caixa envolvente).

Diferente dos oraculos N3/N4b/N7, aqui o teclado e o mouse entram pelo caminho REAL do Qt (QWindow da MainWindow ->
foco do widget), nao por sendEvent direto na superficie. Motor de reserva (offscreen): superficie = CuboViewport.
Premissas de interface: `painel._superficies[0]` e a superficie ativa; `painel._caixas` (guid -> (min,max)) une os lotes da
mesma peca; o nome do estado "botao direito pressionado" na navegacao fica a criterio do implementador (so o efeito conta).
Fora do alcance (sem teste aqui): pick C++ do obimcore, foco com janela real/WM, motor obimcore.
MUTANTES -> teste: sem ClickFocus -> test_clique_direito_*; sem setFocus ao entrar em voo -> test_entrar_em_voo_*;
despachante sem bloqueio pelo direito -> test_direito_*, test_*_nao_arma; filtro de contencao ausente/invertido ->
test_pick_*, test_painel_*; `_caixas` sem uniao -> test_painel_peca_dividida*.
"""
import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from openbim_app.camera_3d import EstadoCamera, enquadrar_caixa
from openbim_app.localidade import criar_aplicacao
from openbim_app.viewport.formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha
from openbim_app.viewport.viewport_qrhi.camera import Camera
from openbim_app.viewport.viewport_qrhi.selecao import CaixasObjetos, pick_caixas, pick_caixas_raio

W_, C_, P_ = "W" * 22, "C" * 22, "P" * 22
PAREDE = ((0, 0, 0), (10, 10, 3))   # caixa grande que ENVOLVE a cadeira
CADEIRA = ((4, 4, 0), (4.5, 4.5, 1))
CEN_C = np.array([4.25, 4.25, 0.5])
R, SEM = Qt.RightButton, Qt.NoModifier
DESLOC = [(0.0, 0.0, 0.0), (1.2e6, 5.3e6, 0.0)]


def lote(pecas, desl=(0.0, 0.0, 0.0), ids=None):
    """pecas: lista de (guid, (min, max)); um triangulo por peca. ids: id_step de cada uma (padrao 10+i)."""
    n = len(pecas)
    v = np.zeros(3 * n, dtype=DTYPE_VERTICE)
    o = np.zeros(n, dtype=DTYPE_OBJETO)
    for i, (g, (mn, mx)) in enumerate(pecas):
        v["pos"][3 * i:3 * i + 3] = [mn, (mx[0], mn[1], mx[2]), (mn[0], mx[1], mx[2])]
        o[i] = ((ids[i] if ids else 10 + i), g.encode(), 3 * i, 3, 3 * i, 3, mn, mx)
    return LoteMalha(0, v, np.arange(3 * n, dtype=np.uint32), o, np.array(desl, np.float64), 1, 1)


CENA = [(W_, PAREDE), (C_, CADEIRA)]


@pytest.fixture(scope="module")
def qapp():
    return criar_aplicacao([])


@pytest.fixture(autouse=True)
def _config_isolada(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))


# ---------- D1/D2: teclado e mouse reais na MainWindow ----------

@pytest.fixture
def jan(qapp):
    from openbim_app.main_window import MainWindow
    w = MainWindow()
    w.show_error_dialogs = False
    w.show()
    QTest.qWaitForWindowActive(w)
    v = w.viewport_3d
    assert v.motor_ativo() == "qrhi"
    v.adicionar_lote(lote(CENA))
    v.aplicar_camera(EstadoCamera(alvo=(5.0, 5.0, 1.5), distancia=30.0, azimute=-90.0, elevacao=30.0))
    w.sup = v._superficies[0]
    w.wh = w.windowHandle()
    w.pt = w.sup.mapTo(w, QPoint(w.sup.width() // 2, w.sup.height() // 2))
    w.cmds, w.ecos = [], []
    w.despachante_atalhos.comando_acionado.connect(w.cmds.append)
    w.despachante_atalhos.eco_mudou.connect(w.ecos.append)
    yield w
    w.viewport_3d.fechar()
    w.close()
    w.deleteLater()


def _pos(w):
    return np.asarray(w.viewport_3d.estado_camera().posicao, float)


def _foco_na_superficie(w):
    return QApplication.focusWidget() is w.sup


def _andou(w, p0):
    QTest.qWait(150)
    return float(np.linalg.norm(_pos(w) - p0))


def _w(k):
    return Qt.Key(ord(k))


@pytest.mark.parametrize("foco_antes", ["nenhum", "botao"])
@pytest.mark.parametrize("como", ["atalho_VO", "metodo"])
def test_entrar_em_voo_foca_superficie_e_wasd_anda(jan, foco_antes, como):
    w, nav = jan, jan.viewport_3d.navegacao
    if foco_antes == "botao":  # o PO clicou antes em outro controle da janela
        b = QPushButton("x", w)
        b.show()
        b.setFocus()
        assert QApplication.focusWidget() is b
    elif QApplication.focusWidget() is not None:
        QApplication.focusWidget().clearFocus()
    if como == "atalho_VO":
        QTest.keyClick(w.wh, _w("V"))
        QTest.keyClick(w.wh, _w("O"))
    else:
        nav.iniciar_voo_teclado()
    assert nav.em_voo()
    assert _foco_na_superficie(w), "sem foco, as teclas vao a MainWindow e nunca chegam ao painel"
    p0 = _pos(w)
    QTest.keyPress(w.wh, Qt.Key_W)
    assert nav.teclas_voo_ativas()
    assert _andou(w, p0) > 1e-3
    QTest.keyRelease(w.wh, Qt.Key_W)
    assert not nav.teclas_voo_ativas()
    p1 = _pos(w)
    assert _andou(w, p1) < 1e-9  # soltou: para


def test_clique_direito_foca_superficie(jan):
    w = jan
    if QApplication.focusWidget() is not None:
        QApplication.focusWidget().clearFocus()
    QTest.mousePress(w.wh, R, SEM, w.pt)
    try:
        assert _foco_na_superficie(w)
    finally:
        QTest.mouseRelease(w.wh, R, SEM, w.pt)


@pytest.mark.parametrize("tecla", "WASD")
def test_direito_mais_tecla_entra_em_voo_e_anda(jan, tecla):
    w, nav = jan, jan.viewport_3d.navegacao
    if QApplication.focusWidget() is not None:
        QApplication.focusWidget().clearFocus()
    QTest.mousePress(w.wh, R, SEM, w.pt)
    p0 = _pos(w)
    try:
        QTest.keyPress(w.wh, _w(tecla))
        assert _foco_na_superficie(w)
        assert nav.em_voo() and nav.teclas_voo_ativas()
        assert _andou(w, p0) > 1e-3
        # D2: nenhuma letra de voo armou atalho de duas letras (W de "WA", A de "AL")
        assert w.despachante_atalhos.pendente() == "" and w.ecos == [] and w.cmds == []
    finally:
        QTest.keyRelease(w.wh, _w(tecla))
        QTest.mouseRelease(w.wh, R, SEM, w.pt)
    assert not nav.em_voo() and not nav.teclas_voo_ativas()


@pytest.mark.parametrize("voou", [True, False])
def test_soltar_direito_devolve_atalho_de_duas_letras(jan, voou):
    w = jan
    QTest.mousePress(w.wh, R, SEM, w.pt)
    if voou:
        QTest.keyPress(w.wh, Qt.Key_W)
        QTest.keyRelease(w.wh, Qt.Key_W)
    QTest.mouseRelease(w.wh, R, SEM, w.pt)
    assert not w.viewport_3d.navegacao.em_voo()
    w.ecos.clear()
    QTest.keyClick(w.wh, _w("W"))
    assert w.despachante_atalhos.pendente() == "W" and w.ecos == ["W"]
    QTest.keyClick(w.wh, _w("A"))
    assert w.cmds == ["parede"] and w.despachante_atalhos.pendente() == ""


def test_sem_direito_e_sem_voo_wa_continua_atalho(jan):
    QTest.keyClick(jan.wh, _w("W"))
    QTest.keyClick(jan.wh, _w("A"))
    assert jan.cmds == ["parede"] and not jan.viewport_3d.navegacao.em_voo()


# ---------- D3: selecao nao pega a caixa envolvente ----------

def _raio(c, o, d):
    return pick_caixas_raio(c, np.array(o, float), np.array(d, float))


@pytest.mark.parametrize("desl", DESLOC)
def test_pick_cadeira_dentro_da_parede(desl):
    c = CaixasObjetos([lote(CENA, desl)])
    d = np.array(desl)
    for o, t_esp in (((4.25, 4.25, 20.0), 19.0), ((4.25, 4.25, 0.5), 0.0)):  # de fora e com a origem DENTRO das duas caixas
        r = _raio(c, np.array(o) + d, (0, 0, -1))
        assert r[1] == C_ and r[0] == 11 and r[2] == pytest.approx(t_esp), o
    # raio so na parede (erra a cadeira) continua devolvendo a parede
    rw = _raio(c, np.array((1.0, 1.0, 20.0)) + d, (0, 0, -1))
    assert rw[1] == W_ and rw[2] == pytest.approx(17.0)
    # raio que erra tudo
    assert _raio(c, np.array((50.0, 50.0, 20.0)) + d, (0, 0, -1)) == (None, None, np.inf)


def test_pick_caixas_vazio():
    for c in (CaixasObjetos([]), CaixasObjetos([lote([])])):
        assert len(c) == 0
        assert _raio(c, (0, 0, 10), (0, 0, -1)) == (None, None, np.inf)
        assert pick_caixas(c, Camera(alvo=(0, 0, 0), distancia=10.0), 400, 300, 800, 600) is None


def test_pick_grande_na_frente_de_pequena_fora_dela_vence():
    grande = ((0, 0, 5), (4, 4, 9))   # vol = 64, nao contem a pequena
    pequena = ((1, 1, 0), (3, 3, 2))  # vol = 8, separada em Z
    c = CaixasObjetos([lote([("G" * 22, grande), ("S" * 22, pequena)])])
    rg = _raio(c, (2, 2, 20), (0, 0, -1))
    assert rg[1] == "G" * 22 and rg[2] == pytest.approx(11.0)
    rs = _raio(c, (2, 2, -20), (0, 0, 1))
    assert rs[1] == "S" * 22 and rs[2] == pytest.approx(20.0)


def test_pick_interna_rente_a_face_maxima_mx_vence():
    env = ((0, 0, 0), (10, 10, 3))
    interna = ((4, 4, 2), (10, 10, 3))  # mx igual ao da envolvente nos 3 eixos
    c = CaixasObjetos([lote([(W_, env), ("I" * 22, interna)])])
    ri = _raio(c, (7, 7, 20), (0, 0, -1))
    assert ri[1] == "I" * 22 and ri[2] == pytest.approx(17.0)


def test_pick_ordem_dos_lotes_nao_importa():
    c = CaixasObjetos([lote(CENA[::-1], ids=[11, 10])])
    assert _raio(c, (4.25, 4.25, 20), (0, 0, -1))[1] == C_


def test_pick_cadeia_de_caixas_aninhadas_pega_a_mais_interna():
    pecas = [("A" * 22, ((0, 0, 0), (10, 10, 10))), ("B" * 22, ((3, 3, 0), (6, 6, 5))), ("C" * 22, ((4, 4, 0), (5, 5, 2)))]
    for p in (pecas, pecas[::-1]):
        assert _raio(CaixasObjetos([lote(p)]), (4.5, 4.5, 30), (0, 0, -1))[1] == "C" * 22


def test_pick_irmas_dentro_da_parede_vence_a_mais_proxima():
    pecas = [(W_, PAREDE), ("A" * 22, ((4, 4, 0), (5, 5, 1))), ("B" * 22, ((4, 4, 1.5), (5, 5, 2.5)))]
    c = CaixasObjetos([lote(pecas)])
    assert _raio(c, (4.5, 4.5, 20), (0, 0, -1))[1] == "B" * 22   # de cima, B esta na frente
    assert _raio(c, (4.5, 4.5, -20), (0, 0, 1))[1] == "A" * 22   # de baixo, A esta na frente


def test_pick_caixas_identicas_ainda_devolvem_uma_delas():
    caixa = ((0, 0, 0), (2, 2, 2))
    r = _raio(CaixasObjetos([lote([("A" * 22, caixa), ("B" * 22, caixa)])]), (1, 1, 20), (0, 0, -1))
    assert r[1] in ("A" * 22, "B" * 22)  # uma contem a outra nos dois sentidos: nao pode anular as duas


def test_pick_sobrepostas_sem_conter_a_mais_proxima_ganha():
    pecas = [("A" * 22, ((0, 0, 0), (2, 2, 2))), ("B" * 22, ((1, 1, 1), (3, 3, 3)))]
    c = CaixasObjetos([lote(pecas)])
    assert _raio(c, (-5, 1.5, 1.5), (1, 0, 0))[1] == "A" * 22
    assert _raio(c, (8, 1.5, 1.5), (-1, 0, 0))[1] == "B" * 22


def test_pick_de_tela_cadeira_com_camera_dentro_da_parede():
    c = CaixasObjetos([lote(CENA)])
    cam = Camera(alvo=tuple(CEN_C), distancia=3.0, azimute=-45.0, elevacao=30.0)
    assert pick_caixas(c, cam, 400, 300, 800, 600) == (11, C_)


# ---------- D3 no painel real ----------

@pytest.fixture
def painel(qapp):
    from openbim_app.viewport.painel_3d import PainelViewport3D
    p = PainelViewport3D()
    p.resize(1200, 800)
    p.show()
    QTest.qWait(10)
    yield p
    p.fechar()
    p.deleteLater()


def _cam(alvo, dist, az=-45.0, el=30.0):
    return EstadoCamera(alvo=tuple(float(x) for x in alvo), distancia=dist, azimute=az, elevacao=el)


def _centro(p):
    s = p._superficies[0]
    return s.width() / 2.0, s.height() / 2.0


@pytest.mark.parametrize("desl", DESLOC)
@pytest.mark.parametrize("dist", [25.0, 3.0])  # fora da parede e com a camera DENTRO da caixa da parede
def test_painel_clique_na_cadeira_seleciona_cadeira_e_enquadra_ela(painel, desl, dist):
    p = painel
    p.adicionar_lote(lote(CENA, desl))
    p.aplicar_camera(_cam(CEN_C, dist))
    assert p.selecionar_em(*_centro(p)) == C_ and p.guid_selecionado() == C_
    assert np.allclose(p.pivo_atual(), CEN_C, atol=1e-6)
    p.aplicar_camera(_cam((0.0, 0.0, 0.0), dist))  # afasta o alvo antes de enquadrar
    esp = enquadrar_caixa(p.estado_camera(), *CADEIRA)
    assert p.enquadrar_selecao(duracao_ms=0)
    cam_pos = p.estado_camera()
    assert np.allclose(cam_pos.alvo, CEN_C, atol=1e-6)
    assert cam_pos.distancia == pytest.approx(esp.distancia, rel=1e-6)
    assert abs(cam_pos.distancia - dist) > 0.5


def test_painel_clique_na_parede_longe_da_cadeira_seleciona_parede(painel):
    p = painel
    p.adicionar_lote(lote(CENA))
    p.aplicar_camera(_cam((1.0, 1.0, 1.5), 25.0))  # olha para o canto da parede, longe da cadeira
    assert p.selecionar_em(*_centro(p)) == W_


def test_painel_sobrepostas_sem_conter_a_mais_proxima_ganha(painel):
    p = painel
    p.adicionar_lote(lote([("A" * 22, ((0, 0, 0), (2, 2, 2))), ("B" * 22, ((1, 1, 1), (3, 3, 3)))]))
    alvo = (1.5, 1.5, 1.5)
    ganha = {}
    for az in (-90.0, 90.0):
        p.aplicar_camera(_cam(alvo, 20.0, az=az, el=0.0))
        ganha[az] = p.selecionar_em(*_centro(p))
    assert set(ganha.values()) == {"A" * 22, "B" * 22} and ganha[-90.0] != ganha[90.0]


def test_painel_peca_dividida_em_2_lotes_une_as_caixas_no_enquadrar_e_no_pivo(painel):
    p = painel
    p.adicionar_lote(lote([(P_, ((2, 0, 3), (5, 4, 6)))], ids=[10]))
    p.adicionar_lote(lote([(P_, ((0, 2, 1), (4, 6, 8)))], ids=[10]))  # extremos intercalados nos 3 eixos
    mn_esp, mx_esp = (0.0, 0.0, 1.0), (5.0, 6.0, 8.0)
    uniao = np.array([2.5, 3.0, 4.5])
    p.aplicar_camera(_cam(uniao, 15.0))
    assert p.selecionar_em(*_centro(p)) == P_
    assert np.allclose(p.pivo_atual(), uniao, atol=1e-6)
    p.aplicar_camera(_cam((-10.0, -10.0, -10.0), 30.0))
    esp = enquadrar_caixa(p.estado_camera(), mn_esp, mx_esp)
    assert p.enquadrar_selecao(duracao_ms=0)
    cam_pos = p.estado_camera()
    assert np.allclose(cam_pos.alvo, uniao, atol=1e-6)
    assert cam_pos.distancia == pytest.approx(esp.distancia, rel=1e-6)


def test_painel_limpar_esquece_a_uniao(painel):
    p = painel
    p.adicionar_lote(lote([(P_, ((0, 0, 0), (1, 1, 1)))], ids=[10]))
    p.aplicar_camera(_cam((0.5, 0.5, 0.5), 5.0))
    assert p.selecionar_em(*_centro(p)) == P_
    p.limpar()
    assert p.guid_selecionado() is None
    assert p.enquadrar_selecao(duracao_ms=0) is False
    assert np.allclose(p.pivo_atual(), (0.0, 0.0, 0.0), atol=1e-6)
    assert p.selecionar_em(*_centro(p)) is None
    p.adicionar_lote(lote([(P_, ((5, 5, 5), (6, 6, 6)))], ids=[10]))
    assert np.allclose(p.pivo_atual(), (5.5, 5.5, 5.5), atol=1e-6)
    p.aplicar_camera(_cam((5.5, 5.5, 5.5), 10.0))
    assert p.selecionar_em(*_centro(p)) == P_
    esp = enquadrar_caixa(p.estado_camera(), (5, 5, 5), (6, 6, 6))
    assert p.enquadrar_selecao(duracao_ms=0)
    cam_pos = p.estado_camera()
    assert np.allclose(cam_pos.alvo, (5.5, 5.5, 5.5), atol=1e-6)
    assert cam_pos.distancia == pytest.approx(esp.distancia, rel=1e-6)
