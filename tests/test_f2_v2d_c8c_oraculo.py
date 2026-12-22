# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8c, parte a (so o autor do oraculo edita): troca peca a peca do desenho completo na tela.
Parte b: pedido, espera de 800 ms, falha, incompleto, fechar, thread. Parte c: casos X1 a X7 do completo (emenda do C8b).
Contrato: docs/state/reports/F2-V2D/C8c-api-oraculo.md. Resumo:
  w.gerente_planta() -> GerenteDesenho da janela (o teste troca por um gerente falso que responde quando o teste manda).
  lig pede gerente.pedir("planta", ifc_da_sessao, lig.gid, caminho_ifc=None, revisao=historico.revisao, leitura=sessao.ler)
  ao abrir e ATRASO_COMPLETO_MS (800) depois do ultimo passo; pronto(chave, dados) -> completo.ler(dados["svg"], desl[:2])
  fora da tela -> troca. Revisao de cada peca da camada leve = historico.revisao quando ela muda na camada; grupo do
  completo da revisao R so aparece se a peca nao mudou depois de R. Comando ganha o campo `camada` ("leve" padrao,
  "completo"); o completo usa tipo "corte", "vista" ou "hachura" com guid (o tipo dos oraculos C6/C7 nao muda: um teste
  antigo que procura "corte" acha a peca nas duas camadas). Peca trocada nao desenha o leve, mas fica na camada.
  lig.simplificada() + QLabel "aviso_planta_simplificada" na barra ("Planta simplificada"), visivel so com a aba na frente.
Hoje: falha no monkeypatch de w.gerente_planta (AttributeError: MainWindow nao tem gerente_planta)."""
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_v2d_c7_oraculo_e import CenaFalsa

DESL = (10.0, -20.0, 3.0)  # deslocamento da cena != 0: o SVG esta no mundo, a camada no espaco da cena
TOL = 1e-6
NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:ifc="http://www.ifcopenshell.org/ns"'
AVISO = "Planta simplificada"


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))


@pytest.fixture(autouse=True)
def erros(monkeypatch):  # excecao em slot do Qt ou em thread vira lista
    lista = []
    monkeypatch.setattr(sys, "excepthook", lambda _t, e, _tb: lista.append(e))
    monkeypatch.setattr(threading, "excepthook", lambda a: lista.append(a.exc_value))
    return lista


class GerenteFalso(QObject):
    """Mesmos sinais e assinatura do GerenteDesenho (C8a). Nao calcula nada: o teste manda responder ou falhar."""
    pronto = Signal(str, object)
    falhou = Signal(str, str)
    previa = Signal(str, object)
    progresso = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.pedidos, self.cancelados, self.fora_da_tela = [], [], []

    def pedir(self, tipo, ifc, vista_guid, *, caminho_ifc=None, revisao_salva=None, revisao=None, leitura=None, **opcoes):
        if threading.current_thread() is not threading.main_thread():
            self.fora_da_tela.append("pedir")
        chave = f"{tipo}|{vista_guid}|{len(self.pedidos)}"
        self.pedidos.append(SimpleNamespace(chave=chave, tipo=tipo, ifc=ifc, vista=vista_guid, caminho_ifc=caminho_ifc,
                                            revisao=revisao, leitura=leitura, opcoes=opcoes, t=time.monotonic()))
        return chave

    def cancelar(self, chave):
        self.cancelados.append(chave)

    def invalidar(self, ifc=None, ids=None):
        pass

    def da_vista(self, gid):
        return [p for p in self.pedidos if p.vista == gid]

    def responder(self, p, svg, *, revisao=None, incompleta=False):
        self.pronto.emit(p.chave, {"svg": svg, "revisao": p.revisao if revisao is None else revisao,
                                   "incompleta": incompleta, "faltantes": [], "tempos": {"trava_n": 1}})

    def falhar(self, p, msg="filho caiu"):
        self.falhou.emit(p.chave, msg)


@pytest.fixture
def janela8(tmp_path, monkeypatch):
    """Janela sem obimcore (reserva), deslocamento DESL, gerente falso no lugar do GerenteDesenho."""
    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        ger = GerenteFalso()
        monkeypatch.setattr(w, "gerente_planta", lambda: ger)
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        w.show()
        QApplication.processEvents()
        v = w.viewport_3d
        v._adaptador.deslocamento = np.array(DESL)
        with w.projeto.sessao.ler() as a:
            vistas = {x["nome"]: x for x in V.listar_vistas(a) if x["tipo"] == "PLANTA"}
            niveis = {n.Name: n.GlobalId for n in a.by_type("IfcBuildingStorey")}
        yield SimpleNamespace(w=w, v=v, vistas=vistas, niveis=niveis, ger=ger)


def parede(t, p1, p2, *, nivel="Térreo"):
    from openbim_app import paredes as P
    pr = t.w.projeto
    g = P.criar(pr.sessao, pr.historico, P.Geo(t.niveis[nivel], tuple(p1), tuple(p2), 0.0, 2.8, 0.15, "eixo", None),
                fabrica=("Parede 15 cm", "Bloco cerâmico"))
    t.w._parede_criada(g)
    return g


def mover(t, guids, dx):
    from openbim_app import paredes as P
    pr = t.w.projeto
    r = P.mover(pr.sessao, pr.historico, list(guids), [dx, 0.0, 0.0])
    t.w._aplicar_resumo(r)
    return r


def ligar_cena(t, monkeypatch):
    t.cena = CenaFalsa()
    monkeypatch.setattr(t.v, "_cena", t.cena)
    monkeypatch.setattr(t.v, "amostras_relogio_ms", lambda: ([], 0.0))


def abrir(t, nome="Planta Térreo"):
    vista = t.vistas[nome]
    t.w.abrir_planta(vista)
    lig = t.w.ligacao_planta(vista["gid"])
    assert lig is not None and lig.aguardar(15.0) and lig.pronta()
    return lig


@pytest.fixture
def com_cena(janela8, monkeypatch):
    """obimcore falso, paredes A e B no 3D, planta do Terreo aberta (carga inicial feita), 1 pedido do abrir."""
    t = janela8
    ligar_cena(t, monkeypatch)
    t.A = parede(t, (0.0, 0.0), (4.0, 0.0))
    t.B = parede(t, (0.0, 3.0), (4.0, 3.0))
    assert t.w.aguardar_3d(15.0) and {t.A, t.B} <= set(t.cena.malhas)
    t.lig = abrir(t)
    assert {t.A, t.B} <= set(t.lig.camada.guids())
    return t


@pytest.fixture
def atraso_longo(monkeypatch):
    """O pedido depois do passo nao sai durante o teste (o completo velho chega antes, como no programa)."""
    from openbim_app.planta2d import ligacao
    monkeypatch.setattr(ligacao, "ATRASO_COMPLETO_MS", 600_000)


def svg_de(lig, guids=None, mover=None, extra="", raiz=""):
    """SVG no formato do gerador (C8b): coordenada = mundo, y com sinal trocado; cada anel da camada leve vira um caminho."""
    dx, dy = DESL[0], DESL[1]
    corpo = []
    for g in (lig.camada.guids() if guids is None else guids):
        ox, oy = (mover or {}).get(g, (0.0, 0.0))
        for anel in lig.camada.peca(g).aneis:
            d = "M" + " L".join(f"{float(x + ox + dx)!r},{float(-(y + oy + dy))!r}" for x, y in np.asarray(anel, float)) + " Z"
            corpo.append(f'<g class="IfcWall" ifc:guid="{g}"><path d="{d}"/></g>')
    return f"<svg {NS}{raiz}>" + "".join(corpo) + extra + "</svg>"


def retangulo_svg(guid, x0, y0, x1, y1):
    """Grupo so do completo, retangulo no espaco da cena."""
    dx, dy = DESL[0], DESL[1]
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    d = "M" + " L".join(f"{float(x + dx)!r},{float(-(y + dy))!r}" for x, y in pts) + " Z"
    return f'<g class="IfcSpace" ifc:guid="{guid}"><path d="{d}"/></g>'


def leve_de(lig, g):
    return [c for c in lig.widget.comandos_desenho() if c.guid == g and c.tipo in ("corte", "vista") and c.camada == "leve"]


def completo_de(lig, g=None):
    return [c for c in lig.widget.comandos_desenho() if c.camada == "completo" and (g is None or c.guid == g)]


def caixa_mundo(lig, comandos):
    pts = np.array([lig.widget.tela_para_mundo(*p) for c in comandos for p in c.pontos], float)
    return (pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max())


def aviso_visivel(w):
    lbl = w.statusBar().findChild(QLabel, "aviso_planta_simplificada")
    return lbl is not None and lbl.isVisibleTo(w) and lbl.text() == AVISO


def contar_update(lig):
    n = [0]
    original = lig.widget.update
    lig.widget.update = lambda *a: (n.__setitem__(0, n[0] + 1), original(*a))[1]
    return n


def clicar(lig, x, y):
    px, py = lig.widget.mundo_para_tela(x, y)
    QTest.mouseClick(lig.widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(px), round(py)))
    QApplication.processEvents()


def centro_de(caixa):
    return (caixa[0] + caixa[2]) / 2, (caixa[1] + caixa[3]) / 2


def test_01_abrir_pede_um_completo_e_a_chegada_troca_sem_mexer_na_camera(com_cena, erros):
    t, lig, ger, pr = com_cena, com_cena.lig, com_cena.ger, com_cena.w.projeto
    ps = ger.da_vista(lig.gid)
    assert len(ps) == 1, "1 pedido ao abrir a aba"
    p = ps[0]
    assert p.tipo == "planta" and p.caminho_ifc is None and p.ifc is pr.sessao._arquivo, "ifc da sessao, sem copia"
    assert p.revisao == pr.historico.revisao, "a revisao da planta e Historico.revisao"
    assert p.leitura == pr.sessao.ler, "o gerente le o ifc so sob sessao.ler (C8a)"
    assert ger.fora_da_tela == []
    assert lig.simplificada() and aviso_visivel(t.w), "sem completo ainda: Planta simplificada (D5)"
    lig.widget.definir_vista((1.25, 2.5), 0.0123)
    centro, mpp = lig.widget.centro(), lig.widget.metros_por_px()
    n = contar_update(lig)
    ger.responder(p, svg_de(lig))
    assert lig.aguardar(15.0)
    for g in (t.A, t.B):
        assert leve_de(lig, g) == [], "peca trocada: o contorno leve nao e desenhado"
        cmds = completo_de(lig, g)
        assert cmds and {c.tipo for c in cmds if c.tipo != "hachura"} == {"corte"}, "caminho fechado do completo = corte (C8b regra 5)"
        assert np.allclose(caixa_mundo(lig, cmds), lig.camada.peca(g).caixa, atol=TOL), "mapa com desl[:2]"
    assert {t.A, t.B} <= set(lig.camada.guids()), "a camada leve continua (clique e snap)"
    assert lig.widget.centro() == centro and lig.widget.metros_por_px() == mpp, "nunca reenquadrar na chegada"
    assert n[0] > 0, "a troca repinta a vista"
    assert not lig.simplificada() and not aviso_visivel(t.w)
    assert erros == []


def test_02_completo_da_revisao_R_chega_depois_de_mover_A(atraso_longo, com_cena, erros):
    """Criterio do cartao: A (mudada em R+1) fica leve na posicao nova; B fica completa; zoom e centro iguais."""
    t, lig, ger, h = com_cena, com_cena.lig, com_cena.ger, com_cena.w.projeto.historico
    (p0,) = ger.da_vista(lig.gid)
    R, svg_R = h.revisao, svg_de(lig)
    caixa_A0 = lig.camada.peca(t.A).caixa
    mover(t, [t.A], 0.5)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0) and h.revisao > R
    caixa_A1 = lig.camada.peca(t.A).caixa
    assert np.isclose(caixa_A1[0], caixa_A0[0] + 0.5, atol=1e-4)
    lig.widget.definir_vista((-3.5, 7.25), 0.0071)
    centro, mpp = lig.widget.centro(), lig.widget.metros_por_px()
    ger.responder(p0, svg_R)
    assert lig.aguardar(15.0)
    assert completo_de(lig, t.A) == [], "A mudou depois de R: o grupo do completo fica escondido"
    leve_a = [c for c in leve_de(lig, t.A) if c.tipo == "corte"]
    assert leve_a and np.allclose(caixa_mundo(lig, leve_a), caixa_A1, atol=TOL), "A leve, na posicao nova"
    assert completo_de(lig, t.B) and leve_de(lig, t.B) == [], "B nao mudou: completo"
    assert lig.widget.centro() == centro and lig.widget.metros_por_px() == mpp
    assert len(ger.da_vista(lig.gid)) == 1
    assert erros == []


def test_03_depois_da_troca_mover_apagar_e_desfazer_voltam_ao_leve(atraso_longo, com_cena, erros):
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    (p0,) = ger.da_vista(lig.gid)
    ger.responder(p0, svg_de(lig))
    assert lig.aguardar(15.0) and completo_de(lig, t.A) and completo_de(lig, t.B)
    n = contar_update(lig)
    mover(t, [t.A], 0.5)
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert completo_de(lig, t.A) == [] and leve_de(lig, t.A), "A mudou depois do completo: volta ao leve"
    assert completo_de(lig, t.B) and leve_de(lig, t.B) == []
    assert n[0] > 0
    t.v.definir_selecao((t.B,))
    lig.widget.setFocus()
    w._atualizar_menu_editar()
    w.action_apagar.trigger()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert completo_de(lig, t.B) == [] and leve_de(lig, t.B) == [], "B apagada: nem completo nem leve"
    w.desfazer_global()
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert t.B in lig.camada.guids() and leve_de(lig, t.B), "Ctrl+Z: B volta pelo leve"
    assert completo_de(lig, t.B) == [], "o completo de antes do apagar nao volta sozinho (B mudou depois dele)"
    assert erros == []


def test_04_clique_no_leve_fundo_so_do_completo_e_ocultos(atraso_longo, com_cena, erros):
    t, lig, ger = com_cena, com_cena.lig, com_cena.ger
    (p0,) = ger.da_vista(lig.gid)
    so_completo = "0" * 21 + "Z"
    ger.responder(p0, svg_de(lig, extra=retangulo_svg(so_completo, 10.0, 10.0, 11.0, 11.0)))
    assert lig.aguardar(15.0)
    lig.widget.enquadrar()
    assert completo_de(lig, so_completo), "grupo so do completo aparece como fundo"
    assert np.allclose(caixa_mundo(lig, completo_de(lig, so_completo)), (10.0, 10.0, 11.0, 11.0), atol=TOL)
    assert so_completo not in lig.camada.guids()
    clicar(lig, 10.5, 10.5)
    assert t.v.guids_selecionados() == () == lig.widget.selecionados(), "fundo do completo nao reage ao clique"
    clicar(lig, *centro_de(lig.camada.peca(t.A).caixa))
    assert t.v.guids_selecionados() == (t.A,) == lig.widget.selecionados(), "clique continua no leve com o completo na tela"
    t.v.definir_ocultos([t.A])
    QApplication.processEvents()
    assert completo_de(lig, t.A) == [] and leve_de(lig, t.A) == [], "oculta no 3D: some do completo tambem"
    t.v.definir_ocultos([])
    QApplication.processEvents()
    assert completo_de(lig, t.A) and leve_de(lig, t.A) == []
    assert erros == []
