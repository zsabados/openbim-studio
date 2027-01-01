# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-AJ-AVISO: faixa sobre a planta/corte enquanto o desenho completo ainda esta sendo gerado."""
import gc
import weakref
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from test_f2_v2d_c7_oraculo import abrir, ligar_cena, mover, parede
from test_f2_v2d_c8c_oraculo import _pastas_isoladas, erros, janela8  # noqa: F401


class Ger(QObject):
    progresso = Signal(str, str)


class Lig:
    def __init__(self, widget, corte=False):
        self.widget, self._ger, self._chave = widget, Ger(), "k"
        self.widget.corte = corte
        self.ocupado, self.falha, self.agendado = False, None, False

    def aberta(self):
        return True

    def gerando(self):
        return self.ocupado

    def so_agendado(self):
        return self.agendado


@pytest.fixture
def av():
    QApplication.instance() or QApplication([])
    from openbim_app.planta2d.aviso_geracao import AvisoGeracao
    w = QWidget()
    w.resize(600, 400)
    lig = Lig(w)
    a = AvisoGeracao(lig)
    a._relogio.stop()  # o teste manda no tempo
    yield SimpleNamespace(a=a, lig=lig, w=w, vis=lambda: a.isVisibleTo(w))
    w.deleteLater()


def test_geracao_curta_nao_aparece(av):
    av.lig.ocupado = True
    av.a.atualizar(0.0)
    av.a.atualizar(0.4)
    av.lig.ocupado = False
    av.a.atualizar(0.45)
    av.a.atualizar(1.0)
    assert not av.vis()


def test_longa_aparece_com_tempo_e_some_ao_terminar(av):
    av.lig.ocupado = True
    av.a.atualizar(0.0)
    av.a.atualizar(3.2)
    assert av.vis() and "Gerando a planta completa…" in av.a.texto() and "3 s" in av.a.texto()
    assert av.a.barra.maximum() == 0  # indeterminada
    av.lig.ocupado = False
    av.a.atualizar(3.3)
    av.a.atualizar(3.7)
    assert not av.vis()


def test_intervalo_curto_entre_etapas_nao_pisca(av):
    av.lig.ocupado = True
    av.a.atualizar(0.0)
    av.a.atualizar(1.0)
    av.lig.ocupado = False
    av.a.atualizar(1.1)
    assert av.vis()
    av.lig.ocupado = True
    av.a.atualizar(1.2)
    assert av.vis() and "1 s" in av.a.texto()  # o mesmo tempo, nao recomeca


def test_nao_bloqueia_clique_e_fica_no_topo(av):
    assert av.a.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    av.lig.ocupado = True
    av.a.atualizar(0.0)
    av.a.atualizar(1.0)
    assert av.a.y() < 20 and av.a.height() < 60 and av.a.geometry().right() <= av.w.width()


def test_andamento_real_das_pecas_pesadas(av):
    av.lig.ocupado = True
    av.a.atualizar(0.0)
    av.lig._ger.progresso.emit("outro", "peça 9/9 refinada (x): g")
    av.lig._ger.progresso.emit("k", "calculando")
    av.a.atualizar(1.0)
    assert av.a.barra.maximum() == 0
    av.lig._ger.progresso.emit("k", "peça 2/5 refinada (occt): g")
    av.a.atualizar(1.1)
    assert (av.a.barra.value(), av.a.barra.maximum()) == (2, 5) and "2 de 5" in av.a.texto()


@pytest.mark.parametrize("falha, trecho", [("erro", "Não foi possível"), ("cancelada", "cancelada"),
                                           ("incompleta", "incompleta")])
def test_falha_vira_mensagem_e_some_na_proxima(av, falha, trecho):
    av.lig.falha = falha
    av.a.atualizar(0.0)
    av.a.atualizar(0.5)
    assert av.vis() and trecho in av.a.texto() and not av.a.barra.isVisibleTo(av.a)
    av.lig.falha = None
    av.a.atualizar(0.6)
    assert not av.vis()


def test_corte_tem_texto_proprio(av):
    av.lig.widget.corte, av.lig.ocupado = True, True
    av.a.atualizar(0.0)
    av.a.atualizar(1.0)
    assert "Gerando o corte…" in av.a.texto()


@pytest.fixture
def planta(janela8, monkeypatch):
    t = janela8
    ligar_cena(t, monkeypatch)
    t.A = parede(t, (0.0, 0.0), (4.0, 0.0))
    assert t.w.aguardar_3d(15.0) and t.A in t.cena.malhas
    t.lig = abrir(t)
    return t


def _ocioso(t):
    assert t.lig.aguardar(15.0)
    t.lig._timer.stop()
    return not t.lig.gerando()


SVG = '<svg xmlns="http://www.w3.org/2000/svg"/>'


def test_planta_gerando_ate_o_completo_chegar(planta, erros):
    t = planta
    assert t.lig.gerando()
    t.lig.aviso._relogio.stop()  # o teste manda no tempo
    t.lig.aviso._inicio = None
    t.lig.aviso.atualizar(0.0)
    t.lig.aviso.atualizar(1.0)
    assert t.lig.aviso.parentWidget() is t.lig.widget and t.lig.aviso.isVisible()
    t.ger.responder(t.ger.pedidos[-1], SVG)
    assert _ocioso(t) and t.lig.falha is None and erros == []


def test_planta_gerando_depois_de_mover_e_com_3d_carregando(planta, monkeypatch):
    t = planta
    t.ger.responder(t.ger.pedidos[-1], SVG)
    assert _ocioso(t)
    mover(t, [t.A], 1.0)
    assert t.lig.gerando()  # esperando o atraso ou o pedido
    assert t.lig.aguardar(15.0)
    t.lig._timer.stop()
    t.lig._chave = None
    monkeypatch.setattr(t.v, "carga_em_curso", lambda: True)
    assert t.lig.gerando()  # pecas ainda chegando do 3D


def test_planta_falha_incompleta_e_cancelamento(planta):
    t = planta
    t.ger.falhou.emit(t.ger.pedidos[-1].chave, "quebrou")
    assert _ocioso(t) and t.lig.falha == "erro"
    t.lig.pedir_completo()
    assert t.lig.falha is None
    t.ger.responder(t.ger.pedidos[-1], SVG, incompleta=True)
    assert _ocioso(t) and t.lig.falha == "incompleta"
    t.lig.pedir_completo()
    t.ger._ativos = {}  # o gerente largou o pedido sem avisar
    assert not t.lig.gerando() and t.lig.falha == "cancelada"


def test_so_a_espera_do_atraso_nao_mostra_nada(planta):
    t = planta
    a = t.lig.aviso
    a._relogio.stop()
    t.ger.responder(t.ger.pedidos[-1], SVG)
    assert _ocioso(t)
    a.atualizar(0.0)
    a.atualizar(1.0)
    mover(t, [t.A], 1.0)
    assert t.lig.aguardar(15.0)
    assert t.lig._timer.isActive()
    a.atualizar(2.0)
    a.atualizar(2.7)
    assert not a.isVisible()
    t.lig._timer.stop()
    t.lig.pedir_completo()
    a.atualizar(3.0)
    a.atualizar(3.7)
    assert a.isVisible()


def test_planta_do_cache_apaga_o_erro(planta, monkeypatch):
    t = planta
    t.lig.falha, t.lig._base = "erro", None
    monkeypatch.setattr(t.lig, "_restaurar_cache_completo", lambda *a: True)
    t.lig.pedir_completo()
    assert t.lig.falha is None


def test_andamento_de_pedido_trocado_nao_vale(av):
    av.lig.ocupado = True
    av.a.atualizar(0.0)
    av.lig._ger.progresso.emit("k", "peça 2/5 refinada (occt): g")
    av.a.atualizar(1.0)
    av.lig._chave = "k2"
    av.a.atualizar(1.1)
    assert av.a.barra.maximum() == 0 and "2 de 5" not in av.a.texto()


@pytest.mark.parametrize("atraso, mostrada", [(1e9, False), (0.0, True)])
def test_fechar_a_aba_libera_a_ligacao(janela8, monkeypatch, atraso, mostrada):
    from openbim_app.planta2d import aviso_geracao
    monkeypatch.setattr(aviso_geracao, "ATRASO_S", atraso)
    t = janela8
    ligar_cena(t, monkeypatch)
    lig = abrir(t)
    QTest.qWait(300)  # o relogio real da faixa bate
    assert (lig.aviso.parentWidget() is not None) is mostrada
    morta = weakref.ref(lig)
    del lig
    t.w.fechar_aba(t.w.abas.indice_ativo())
    QTest.qWait(300)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    gc.collect()
    assert morta() is None
