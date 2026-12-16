# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C7, parte e (emenda OR-C7, depois do LOTE_OPUS_V2D2; so o autor do oraculo edita): redesenho da planta
(itens 1), carga inicial quando os parametros falham no abrir (item 2) e ciclo de vida da ligacao (item 3). Parte f: mutantes
vivos do lote (M04, M05, M06, M07, M09, M13). Contrato: docs/state/reports/F2-V2D/C7-api-oraculo.md, secao "Emenda OR-C7".
Redesenho observado pelo paintEvent real (filtro no QApplication): a ultima pintura de cada VistaPlanta tem de mostrar a camada
como ela esta. Helpers copiados de a/b (nao importa os oraculos c7 antigos).
Hoje: test_01..04 falham (pintura velha; B nunca entra; ligacao fica no dicionario e viva)."""
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QObject
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_s01_c7a_oraculo import _Cena as _CenaC7a
from test_f2_v2d_c2_oraculo import _caixa

DESL = (10.0, -20.0, 3.0)
TOL = 1e-4


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))


@pytest.fixture(autouse=True)
def erros(monkeypatch):
    lista = []
    monkeypatch.setattr(sys, "excepthook", lambda _t, e, _tb: lista.append(e))
    monkeypatch.setattr(threading, "excepthook", lambda a: lista.append(a.exc_value))
    return lista


def malhas_de(lote):
    saida = {}
    for o in lote.objetos:
        pv, nv, pi, ni = (int(o[k]) for k in ("primeiro_vertice", "n_vertices", "primeiro_indice", "n_indices"))
        v = np.asarray(lote.vertices["pos"][pv:pv + nv], np.float32).copy()
        saida[bytes(o["guid"]).rstrip(b"\0").decode("ascii")] = (v, (np.asarray(lote.indices[pi:pi + ni], np.int64) - pv).reshape(-1, 3))
    return saida


class CenaFalsa(_CenaC7a):
    def __init__(self):
        super().__init__()
        self.malhas = {}

    def adicionar_lote(self, lote):
        self.malhas.update(malhas_de(lote))

    def atualizar(self, lote, remover):
        for g in remover:
            self.malhas.pop(g, None)
        if lote is not None:
            self.malhas.update(malhas_de(lote))
        return 1

    def geometria(self, guid, maximo):
        return self.malhas.get(guid)

    def limpar(self):
        self.malhas.clear()


class _Pinturas(QObject):
    """Filtro no QApplication: a cada QEvent.Paint de uma VistaPlanta guarda o que a camada tinha naquela hora."""

    def __init__(self):
        super().__init__()
        from openbim_app.planta2d.vista import VistaPlanta
        self._cls, self.ultima = VistaPlanta, {}

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Paint and isinstance(obj, self._cls):
            self.ultima[id(obj)] = estado(obj.camada)
        return False


def estado(camada):
    return {g: tuple(np.round(camada.peca(g).caixa, 4)) for g in camada.guids()}


def pintado(pint, lig):
    """Processa os eventos (UpdateRequest -> Paint) e devolve a ultima pintura da vista da ligacao."""
    for _ in range(3):
        QApplication.processEvents()
        time.sleep(0.02)
    return pint.ultima.get(id(lig.widget))


@pytest.fixture
def janela7(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        v = w.viewport_3d
        v._adaptador.deslocamento = np.array(DESL)
        with w.projeto.sessao.ler() as a:
            vistas = {x["nome"]: x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA"}
            niveis = {n.Name: n.GlobalId for n in a.by_type("IfcBuildingStorey")}
        pint = _Pinturas()
        QApplication.instance().installEventFilter(pint)
        try:
            yield SimpleNamespace(w=w, v=v, vistas=vistas, niveis=niveis, pint=pint)
        finally:
            QApplication.instance().removeEventFilter(pint)


def parede(t, p1, p2, *, base=0.0, altura=2.8, nivel="Térreo"):
    from openbim_app import paredes as P
    pr = t.w.projeto
    g = P.criar(pr.sessao, pr.historico, P.Geo(t.niveis[nivel], tuple(p1), tuple(p2), base, altura, 0.15, "eixo", None),
                fabrica=("Parede 15 cm", "Bloco cerâmico"))
    t.w._parede_criada(g)
    return g


def mover(t, guids, dx):
    from openbim_app import paredes as P
    pr = t.w.projeto
    r = P.mover(pr.sessao, pr.historico, list(guids), [dx, 0.0, 0.0])
    t.w._aplicar_resumo(r)
    return r


def abrir(t, nome="Planta Térreo"):
    vista = t.vistas[nome]
    t.w.abrir_planta(vista)
    lig = t.w.ligacao_planta(vista["gid"])
    assert lig is not None and lig.aguardar(15.0) and lig.pronta()
    return lig


def lote(pecas, desl=DESL):
    from openbim_app.viewport.viewport_qrhi.carregador import montar_lote
    d, prods = np.array(desl, float), []
    for i, (g, (v, t)) in enumerate(pecas.items()):
        v = np.asarray(v, float)
        prods.append((i + 1, g, v + d, np.zeros((len(v), 3), np.float32), np.full((len(v), 4), 200, np.uint8),
                      np.asarray(t).reshape(-1).astype(np.uint32)))
    return montar_lote(0, prods, d, len(prods), len(prods))


def caixa_em(x, y=20.0):
    return _caixa(x, y, -4.0, x + 1.0, y + 0.5, 0.0)


def desenhados(lig, tipo=None):
    return {c.guid for c in lig.widget.comandos_desenho() if c.guid and (tipo is None or c.tipo == tipo)}


@pytest.fixture
def cena_ab(janela7, monkeypatch):
    """Com obimcore falso e as paredes A e B no 3D, planta ainda fechada."""
    t = janela7
    t.cena = CenaFalsa()
    monkeypatch.setattr(t.v, "_cena", t.cena)
    monkeypatch.setattr(t.v, "amostras_relogio_ms", lambda: ([], 0.0))
    t.A = parede(t, (0.0, 0.0), (4.0, 0.0))
    t.B = parede(t, (0.0, 3.0), (4.0, 3.0))
    assert t.w.aguardar_3d(15.0) and {t.A, t.B} <= set(t.v._caixas) and {t.A, t.B} <= set(t.cena.malhas)
    return t


@pytest.fixture
def com_cena(cena_ab):
    cena_ab.lig = abrir(cena_ab)
    return cena_ab


def apagar_adiados():
    """deleteLater pedido dentro de outro DeferredDelete (fechar() no destroyed do widget) so roda num laco de eventos de
    verdade, como no programa: qWait roda um QEventLoop."""
    for _ in range(3):
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QTest.qWait(20)


def test_01_com_cena_a_vista_repinta_depois_de_abrir_lote_e_limpeza(com_cena, erros):
    t, lig, pint = com_cena, com_cena.lig, com_cena.pint
    assert {t.A, t.B} <= set(lig.camada.guids())
    assert pintado(pint, lig) == estado(lig.camada), "abrir: a ultima pintura ainda e a planta vazia (sem update)"
    mover(t, [t.A], 0.5)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert pintado(pint, lig) == estado(lig.camada), "passo/lote: camada mudou e a vista nao repintou"
    t.v.atualizar_pecas(lote({t.B: caixa_em(5.0)}), [t.B])
    assert lig.aguardar(15.0) and np.allclose(lig.camada.peca(t.B).caixa, (5.0, 20.0, 6.0, 20.5), atol=TOL)
    assert pintado(pint, lig) == estado(lig.camada), "lote do 3D: a vista nao repintou"
    t.v.limpar()
    assert lig.camada.guids() == [] and pintado(pint, lig) == {}, "limpeza: a vista continua mostrando as pecas"
    assert erros == []


def test_02_sem_cena_a_vista_repinta_depois_do_parcial_proprio(janela7, monkeypatch, erros):
    t = janela7
    monkeypatch.setattr(t.v, "_cena", None)
    lig = abrir(t)
    g = parede(t, (0.0, 0.0), (4.0, 0.0))
    assert lig.aguardar(15.0) and g in lig.camada.guids()
    assert pintado(t.pint, lig) == estado(lig.camada), "parcial proprio aplicado e a vista nao repintou"
    assert erros == []


def test_03_parametros_falham_no_abrir_carga_inicial_na_primeira_vez_que_chegam(cena_ab, erros):
    """Escritor segura a trava alem dos 5 s do ler(espera=5.0): o pedido de parametros do abrir falha (ModeloOcupado).
    Quando os parametros chegam depois (por qualquer resultado), a carga inicial e feita: B, que nao mudou, aparece."""
    t, pr = cena_ab, cena_ab.w.projeto
    segura, solta = threading.Event(), threading.Event()

    def escritor():
        with pr.sessao.escrever():
            segura.set()
            solta.wait(20.0)
    th = threading.Thread(target=escritor, daemon=True)
    th.start()
    assert segura.wait(5.0)
    vista = t.vistas["Planta Térreo"]
    try:
        t.w.abrir_planta(vista)
        lig = t.w.ligacao_planta(vista["gid"])
        assert lig is not None
        fim = time.monotonic() + 8.0  # ler(espera=5.0) desiste; folga para o fundo terminar
        while lig.ocupada() and time.monotonic() < fim:  # sem processar eventos: o fundo nao precisa da tela
            time.sleep(0.02)
    finally:
        solta.set()
        th.join(5.0)
    mover(t, [t.A], 0.5)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0) and lig.pronta()
    assert t.A in lig.camada.guids() and t.B in lig.camada.guids(), "B nunca entra: carga inicial nao refeita"
    assert pintado(t.pint, lig) == estado(lig.camada)
    assert [e for e in erros if type(e).__name__ != "ModeloOcupado"] == []


def test_04_ciclo_de_vida_x_da_aba_fechar_aba_e_fechar_tudo(cena_ab, erros):
    from openbim_app.planta2d.ligacao import LigacaoPlanta
    t, w = cena_ab, cena_ab.w
    gid = t.vistas["Planta Térreo"]["gid"]
    base = set(threading.enumerate())
    jeitos = [("X da aba", lambda: w.abas.barra.tabCloseRequested.emit(w.abas.indice_da_vista(gid))),
              ("fechar_aba", lambda: w.fechar_aba(w.abas.indice_da_vista(gid))),
              ("X da aba (2)", lambda: w.abas.barra.tabCloseRequested.emit(w.abas.indice_da_vista(gid))),
              ("fechar tudo (projeto/janela)", lambda: (w._fechar_ligacoes(), w.abas.fechar_plantas()))]
    for nome, fechar in jeitos:
        lig = abrir(t)
        assert len(lig.camada.guids()) >= 2
        fechar()
        apagar_adiados()
        assert w.ligacao_planta(gid) is None and not lig.aberta(), nome
        assert gid not in w._ligacoes, f"{nome}: a ligacao fechada continua no dicionario da janela"
        assert not shiboken6.isValid(lig), f"{nome}: ligacao fechada nao foi destruida (deleteLater)"
        assert _aguardar(lambda: not [x for x in threading.enumerate() if x not in base], 3.0), \
            f"{nome}: thread de fundo da ligacao continua viva"
        assert erros == [], f"{nome}: excecao ao fechar (ex.: desligar sinal do widget ja em destruicao): {erros}"
    assert w.findChildren(LigacaoPlanta) == [] and w._ligacoes == {}, "abrir/fechar 4 vezes deixa 0 ligacoes vivas"
