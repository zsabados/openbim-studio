# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C11 (sonnet; so o autor do oraculo edita): medir na planta (spec §7.5).
Contrato fixado aqui:
  ME (atalho, sem Ctrl/Alt) com a aba da planta na frente arma a medicao NA PLANTA: lig.ferramenta espera ponto
  (ferramenta de pontos do C9, snaps 2D e letras E/M/I/P); viewport_3d._medicao_ctrl fica em "selecionar" (o 3D nao entra).
  Os cliques entregam os pontos a viewport.medicao.Medicao (z ignorado: distancia em planta) e o texto sai pela mesma
  `viewport_3d.medida_mudou` do 3D, logo no rodape (BarraEstadoStudio.definir_medida):
  "Distância <valor> <unidade>  ΔX <..>  ΔY <..>  ΔZ <..>" na unidade do projeto (§7.5).
  Letra do snap (§7.1): E ponto final, P perpendicular (pe da perpendicular do ponto inicial no segmento sob o cursor);
  vale so para o proximo clique. Esc em camadas (§8): letra, texto, ponto, sai; Esc depois da medida limpa o rodape e sai.
  Enquanto a ferramenta espera ponto ela entrega E/M/I/P ao snap, entao ME (e MM, MI, PI) so dispara depois de Esc.
Hoje: ME com a planta na frente arma o medidor do 3D e a planta nao tem ferramenta de medicao (vermelho pelo motivo certo)."""
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_v2d_c7_oraculo import DESL, _pastas_isoladas, abrir, erros, ligar_cena, parede  # noqa: F401  (fixtures)

K = Qt.Key
SEM = Qt.KeyboardModifier.NoModifier
MPP = 0.025  # metros por pixel: 0,075 (meia espessura) e 3,15 caem em pixel inteiro


@pytest.fixture
def janela11(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        t = SimpleNamespace(w=w, v=w.viewport_3d, vistas={}, niveis={})
        t.v._adaptador.deslocamento = np.array(DESL)
        t.v._eixos_desl = np.array(DESL)  # como o app real (painel_3d.py:605): 3D e planta usam o mesmo deslocamento
        with w.projeto.sessao.ler() as a:
            t.vistas = {x["nome"]: x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA"}
            t.niveis = {n.Name: n.GlobalId for n in a.by_type("IfcBuildingStorey")}
        ligar_cena(t, monkeypatch)
        # a cena falsa faz as vezes de obimcore: a coluna liga Medir como no app real (main_window.py:154)
        w.coluna_ferramentas.definir_medir_disponivel(t.v.motor_ativo() == "obimcore")
        t.paredes = []
        t.v.parede_criada.connect(t.paredes.append)
        yield t


# --- ajudas de tela (coordenadas locais da cena, em metros; local = mundo - DESL) ---
def mundo(loc):
    return (loc[0] + DESL[0], loc[1] + DESL[1])


def parede_local(t, p1, p2):
    return parede(t, mundo(p1), mundo(p2))


def enquadrar(lig, cx, cy):
    QApplication.processEvents()  # a coluna e a barra mudam de altura com a ferramenta: enquadrar depois de armar
    w = lig.widget
    w.definir_vista((cx - (w.width() % 2) * MPP / 2, cy + (w.height() % 2) * MPP / 2), MPP)
    QApplication.processEvents()


def pos(lig, x, y):
    px, py = lig.widget.mundo_para_tela(x, y)
    return QPoint(round(px), round(py))


def mover_mouse(lig, x, y):
    p = QPointF(pos(lig, x, y))
    QApplication.sendEvent(lig.widget, QMouseEvent(QEvent.Type.MouseMove, p, lig.widget.mapToGlobal(p),
                                                   Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, SEM))
    QApplication.processEvents()


def clicar_mundo(lig, x, y):
    QTest.mouseClick(lig.widget, Qt.MouseButton.LeftButton, SEM, pos(lig, x, y))
    QApplication.processEvents()


def tecla(lig, k):
    QTest.keyClick(lig.widget, k)
    QApplication.processEvents()


def digitar(lig, texto):
    QTest.keyClicks(lig.widget, texto)
    QApplication.processEvents()


def rodape(w):
    """Texto do rotulo fixo da medida no rodape: comeca com 'Distância' ou 'Total' (como no 3D)."""
    achados = [r.text() for r in w.statusBar().findChildren(QLabel) if r.text().startswith(("Distância", "Total"))]
    assert len(achados) <= 1, achados
    return achados[0] if achados else ""


def ferramenta_3d(t):
    return t.v._medicao_ctrl._ferramenta


def conferir(texto, valor, unidade, eixo="ΔY", delta=None):
    """Rodape do 3D (mesmo formato, §7.5): 'Distância <valor> <unidade>  ΔX ..  ΔY ..  ΔZ ..'."""
    assert texto.startswith(f"Distância {valor}"), texto
    assert f" {unidade} " in texto, f"unidade do projeto no rodape: {texto!r}"
    assert "ΔX" in texto and "ΔZ" in texto, f"texto como no 3D: {texto!r}"
    if delta is not None:
        assert f"{eixo} {delta}" in texto, texto


def armar_medicao(t, lig):
    lig.widget.setFocus()
    assert t.w.ligacao_ativa() is lig and not t.w.abas.aba_3d_ativa()
    digitar(lig, "ME")
    assert t.w.coluna_ferramentas.ferramenta() == "medir", "ME troca a coluna para Medir"
    assert lig.ferramenta is not None and lig.ferramenta.espera_ponto(), "medicao armada na planta (espera ponto)"
    assert ferramenta_3d(t) == "selecionar" and not t.v._medicao_ctrl.ativo(), "o medidor do 3D nao entra"
    enquadrar(lig, 2.0, 1.575)


def medir_3_15(t, lig):
    """Pontos finais das duas paredes paralelas: 3,15 m no rodape (snap E nos quatro cantos)."""
    armar_medicao(t, lig)
    tecla(lig, K.Key_E)  # letra do snap: so ponto final no proximo clique
    clicar_mundo(lig, 0.075, -0.05)
    tecla(lig, K.Key_E)
    clicar_mundo(lig, 0.075, 3.10)
    return rodape(t.w)


def test_01_me_com_a_planta_na_frente_arma_a_medicao_da_planta_e_nao_a_do_3d(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    clicar_mundo(lig, 0.075, -0.05)  # no medidor da planta o clique e ponto de medida, nao parede
    assert t.paredes == [], "medir nao cria parede"
    assert t.v._medicao_ctrl._med.pontos == [], "o 3D nao recebe os cliques da planta"
    assert lig.ferramenta.espera_ponto() and lig.ferramenta.ativa()


def test_02_pontos_finais_de_duas_paredes_paralelas_dao_3_15_m_no_rodape(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    parede_local(t, (0.0, 3.15), (4.0, 3.15))
    lig = abrir(t, "Planta Térreo")
    conferir(medir_3_15(t, lig), "3,15", "m", delta="3,15")
    rotulo = t.w.barra_estado._medida
    assert rotulo.isVisible() and rotulo.text().startswith("Distância 3,15"), "rodape visivel com a medida"


def test_03_unidade_do_projeto_cm_muda_o_rodape_para_315_cm(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    parede_local(t, (0.0, 3.15), (4.0, 3.15))
    lig = abrir(t, "Planta Térreo")
    t.w._unidades_alteradas({"unidade_comprimento": "cm", "unidade_area": None, "unidade_volume": None,
                             "casas": {"comprimento": None, "area": None, "volume": None}})
    QApplication.processEvents()
    assert t.w.barra_estado._unidade.text() == "Unidade: cm", "preferencia gravada no projeto"
    conferir(medir_3_15(t, lig), "315", "cm", delta="315")


def test_04_letra_p_da_o_pe_da_perpendicular_do_ponto_inicial_na_parede(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))  # eixo em y=0; faces em y=-0,075 e +0,075
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    clicar_mundo(lig, 2.0, -1.075)  # ponto inicial, longe das paredes: sem snap
    tecla(lig, K.Key_P)
    mover_mouse(lig, 3.0, -0.05)  # cursor 1 m a direita do pe, colado na face de baixo
    clicar_mundo(lig, 3.0, -0.05)
    conferir(rodape(t.w), "1", "m", eixo="ΔX", delta="0")  # x volta a 2,0: o 2o ponto e o pe, nao o cursor
    assert "ΔY 1" in rodape(t.w), rodape(t.w)


def test_05_com_a_parede_esperando_ponto_me_so_depois_do_esc(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    lig = abrir(t, "Planta Térreo")
    lig.widget.setFocus()
    assert t.w._iniciar_parede() is True and lig.ferramenta is not None and lig.ferramenta.espera_ponto()
    digitar(lig, "ME")  # M e E sao letras de snap enquanto a ferramenta espera ponto (§8)
    assert t.w.coluna_ferramentas.ferramenta() == "parede" and lig.ferramenta.espera_ponto(), "ME nao troca"
    assert ferramenta_3d(t) != "medir" and not t.v._medicao_ctrl.ativo(), "medidor do 3D nao entra pelo ME da planta"
    for _ in range(3):  # Esc em camadas: letra, texto, ponto, sai
        tecla(lig, K.Key_Escape)
        if lig.ferramenta is None:
            break
    assert lig.ferramenta is None and t.w.coluna_ferramentas.ferramenta() == "selecionar", "Esc sai da parede"
    digitar(lig, "ME")
    assert lig.ferramenta is not None and lig.ferramenta.espera_ponto(), "agora ME arma a medicao da planta"
    assert t.w.coluna_ferramentas.ferramenta() == "medir" and ferramenta_3d(t) == "selecionar"


def test_06_esc_depois_da_medida_limpa_o_rodape_e_sai_da_ferramenta(janela11):
    t = janela11
    parede_local(t, (0.0, 0.0), (4.0, 0.0))
    parede_local(t, (0.0, 3.15), (4.0, 3.15))
    lig = abrir(t, "Planta Térreo")
    conferir(medir_3_15(t, lig), "3,15", "m")
    tecla(lig, K.Key_Escape)
    assert rodape(t.w) == "", "Esc limpa o rodape"
    for _ in range(2):  # o 1o Esc ja pode ter saido: os dois niveis do §8 valem
        if lig.ferramenta is None:
            break
        tecla(lig, K.Key_Escape)
    assert lig.ferramenta is None, "Esc sai da medicao"
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar" and rodape(t.w) == ""
    assert ferramenta_3d(t) == "selecionar"
