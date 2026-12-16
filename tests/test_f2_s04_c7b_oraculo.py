# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C7b parte 1 (sonnet): desenho de parede no 3D (spec F2-S04 §4.2/§4.3, decisoes 5, 15, 17, 20). Hoje: ImportError.
CONTRATO. Modulo novo `openbim_app.viewport.parede_controle`: `ControladorParede(QObject)` e `COR_FANTASMA` (RGB 0..1, diferente da
cor do corte (1,0.85,0.2) e da dos eixos (0.93,0.31,0.62)). O painel cria 1 em `painel._parede_ctrl`. Reaproveita `DesenhoParede` (C7a)
e `MotorCaptura` (medicao). Mudancas em `PainelViewport3D` (so nele; main_window e o C7c):
  parede_criada = Signal(str)  GlobalId de cada parede criada (a janela atualiza a cena por ele).
  iniciar_parede(sessao, historico, molde, *, cota, simbolo="m", encadear=True, topo_preso=False, fabrica=None, criar=None) -> bool
      molde: `paredes.Geo` (nivel, base, altura, espessura, linha, tipo valem; p1 e p2 sao ignorados). cota: z do plano de trabalho
      em metros no MUNDO (o nivel). simbolo: unidade dos textos (`unidades`). criar: padrao `paredes.criar`, chamado como
      criar(sessao, historico, geo, topo_preso, fabrica=fabrica) por trecho (1 transacao cada); geo = molde com p1, p2 no MUNDO
      (ponto da cena + deslocamento do 1o lote; z fica do molde). True se ligou; sem cena ou cena sem captura: False + aviso.
      Liga o rastreio do mouse e avisa "Clique o início da parede"; depois do 1o clique "Clique o fim (Shift ortogonal, digite
      o comprimento)". Desliga Medir. `definir_ferramenta(qualquer)` desliga a parede.
  parar_parede(): desliga, tira fantasma, cartao e rastreio, aviso ("", 0). parede_ativa() -> bool.
  encerrar_cadeia_parede(): termina a cadeia sem criar (o C7c liga o Ctrl+Z da janela nisto, spec §4.2).
  parede_cartao() -> (texto, invalido): texto digitado, ou o comprimento do fantasma (`unidades.formatar`), "" sem fantasma.
Eventos (na superficie, via eventFilter): so botao esquerdo; arrasto > LIMITE_ARRASTO navega; Shift = ortogonal (C7a).
  Ponto: captura da medicao (vertice, aresta...) projetada na vertical no plano; sem captura, raio da cena x plano; raio paralelo
  ou atras da camera: aviso "Sem ponto aqui" e nao clica. Teclas: digitos , . e Backspace (so com inicio; sem inicio nao consome),
  Enter (comprimento digitado), Esc (texto, ponto, depois Selecionar com ferramenta_mudou("selecionar")); duplo clique termina a cadeia.
  Fantasma em `definir_linhas`, cor COR_FANTASMA, no espaco da cena, z = plano + base: 12 arestas da caixa (pegada pela linha:
  eixo +-t/2; esquerda = corpo a direita de quem anda, [-t,0]; direita = corpo a esquerda, [0,t]; altura do molde), a linha de
  localizacao p1->p2 em z da base e a seta de sentido (decisao 15): 2 segmentos saindo do meio, para tras, 1 de cada lado."""
import numpy as np
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s07_n6a_oraculo import SEM, _CenaMedida, _LoteFalso, _clicar, _construir, _esperar, _evento, _fechar, _mover, px, qapp  # noqa: F401
from test_f1_s07_n6a_oraculo import PERTO_V11
from openbim_app import unidades
from openbim_app.paredes import Geo, ParedeInvalida
from openbim_app.viewport import parede_controle as PC

SH = Qt.KeyboardModifier.ShiftModifier
MOLDE = Geo("N" * 22, (0.0, 0.0), (0.0, 0.0), 0.1, 2.8, 0.2, "eixo", "T" * 22)
S, H = object(), object()


class Rec:
    def __init__(s):
        s.chamadas, s.erro = [], None

    def __call__(s, sessao, hist, geo, topo_preso=False, *, fabrica=None):
        if s.erro:
            raise s.erro
        s.chamadas.append((sessao, hist, geo, topo_preso, fabrica))
        return f"G{len(s.chamadas)}"

    @property
    def pontos(s):
        return [(c[2].p1, c[2].p2) for c in s.chamadas]


@pytest.fixture
def pn(qapp, tmp_path, monkeypatch):
    p = _construir(qapp, tmp_path, monkeypatch, com_lote=False)
    p._cena.pecas = {}  # modelo vazio: sem captura, vale raio x plano
    p.criadas = []
    p.parede_criada.connect(p.criadas.append)
    yield p
    _fechar(p)


def ligar(p, molde=MOLDE, **kw):
    rec = Rec()
    kw = {"cota": 0.0, "criar": rec, **kw}
    assert p.iniciar_parede(S, H, molde, **kw) is True
    return rec


def ponto(p, x, y, mods=SEM, clicar=False):
    _mover(p, *px(x, y), mods=mods)
    _esperar()
    if clicar:
        _clicar(p, *px(x, y), mods=mods)
        _esperar()


def tecla(p, k, texto="", mods=SEM):
    return bool(p.eventFilter(p._superficies[0], QKeyEvent(QEvent.KeyPress, k, mods, texto)))


def digitar(p, txt):
    for ch in txt:
        assert tecla(p, Qt.Key(ord(ch)), ch)


def fant(p):  # segmentos do fantasma na ultima chamada de definir_linhas
    s, c = p._cena.linhas_historico[-1]
    m = np.all(np.isclose(np.asarray(c, float).reshape(-1, 3), PC.COR_FANTASMA), axis=1) if len(c) else np.zeros(0, bool)
    return np.asarray(s, float).reshape(-1, 2, 3)[m]


def tem(seg, a, b):
    return any((np.allclose(x, a, atol=1e-9) and np.allclose(y, b, atol=1e-9)) or (np.allclose(x, b, atol=1e-9) and np.allclose(y, a, atol=1e-9)) for x, y in seg)


def test_ativacao_tracking_avisos_e_cor(pn):
    assert isinstance(pn._parede_ctrl, PC.ControladorParede) and not pn.parede_ativa()
    assert tuple(PC.COR_FANTASMA) not in {(1.0, 0.85, 0.2), (0.93, 0.31, 0.62)}
    ligar(pn)
    assert pn.parede_ativa() and pn._superficies[0].hasMouseTracking() and "Clique o início da parede" in pn.avisos[-1][0]
    ponto(pn, 1, 1, clicar=True)
    assert "Clique o fim" in pn.avisos[-1][0]
    pn.parar_parede()
    assert not pn.parede_ativa() and not pn._superficies[0].hasMouseTracking() and pn.avisos[-1] == ("", 0) and len(fant(pn)) == 0


def test_sem_cena_nao_liga_e_nao_levanta(qapp, tmp_path, monkeypatch):
    p = _construir(qapp, tmp_path, monkeypatch, com_cena=False, com_lote=False)
    assert p.iniciar_parede(S, H, MOLDE, cota=0.0, criar=Rec()) is False and not p.parede_ativa() and p.avisos
    _fechar(p)


def test_dois_cliques_chamam_criar_com_geo_certo(pn):
    rec = ligar(pn, topo_preso=True, fabrica=("Parede 20 cm", "Alvenaria"))
    ponto(pn, 0.5, 0.25, clicar=True)
    assert rec.chamadas == []
    ponto(pn, 3.0, 1.5, clicar=True)
    (s, h, g, topo, fab), = rec.chamadas
    assert s is S and h is H and topo is True and fab == ("Parede 20 cm", "Alvenaria")
    assert g[:1] + g[3:] == MOLDE[:1] + MOLDE[3:] and np.allclose(g.p1, (0.5, 0.25)) and np.allclose(g.p2, (3.0, 1.5))
    assert pn.criadas == ["G1"]


def test_encadear_liga_e_desliga(pn):
    rec = ligar(pn)
    for xy in ((0, 0), (2, 0), (2, 3)):
        ponto(pn, *xy, clicar=True)
    assert len(rec.chamadas) == 2 and rec.pontos[1][0] == pytest.approx(rec.pontos[0][1])
    pn.parar_parede()
    rec = ligar(pn, encadear=False)
    for xy in ((0, 0), (2, 0), (5, 5)):
        ponto(pn, *xy, clicar=True)
    assert len(rec.chamadas) == 1  # o 3o clique e um novo inicio


def test_fantasma_segue_o_mouse_e_some_no_esc(pn):
    ligar(pn)
    ponto(pn, 1.0, 1.0)
    assert len(fant(pn)) == 0  # sem inicio nao ha fantasma
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 4.0, 0.0)
    assert len(fant(pn)) == 12 + 1 + 2 and tem(fant(pn), (0, 0, 0.1), (4, 0, 0.1))
    ponto(pn, 4.0, 3.0)
    assert tem(fant(pn), (0, 0, 0.1), (4, 3, 0.1)) and not tem(fant(pn), (0, 0, 0.1), (4, 0, 0.1))
    assert tecla(pn, Qt.Key_Escape) and len(fant(pn)) == 0 and pn.parede_ativa()
    assert tecla(pn, Qt.Key_Escape) and not pn.parede_ativa() and pn.ferramentas == ["selecionar"]


@pytest.mark.parametrize("linha,lo,hi", [("eixo", -0.1, 0.1), ("esquerda", -0.2, 0.0), ("direita", 0.0, 0.2)])
def test_caixa_do_fantasma_pela_linha(pn, linha, lo, hi):  # eixo +x: esquerda de quem anda = +y
    ligar(pn, MOLDE._replace(linha=linha))
    ponto(pn, 1.0, 1.0, clicar=True)
    ponto(pn, 4.0, 1.0)
    c = [(x, 1.0 + y) for x, y in ((1, lo), (4, lo), (4, hi), (1, hi))]
    for i in range(4):
        a, b = c[i], c[(i + 1) % 4]
        assert tem(fant(pn), (*a, 0.1), (*b, 0.1)) and tem(fant(pn), (*a, 2.9), (*b, 2.9)) and tem(fant(pn), (*a, 0.1), (*a, 2.9))


def test_seta_de_sentido_nos_dois_sentidos(pn):
    for p1, p2, u in (((1.0, 1.0), (5.0, 1.0), 1), ((5.0, 1.0), (1.0, 1.0), -1)):
        ligar(pn)
        ponto(pn, *p1, clicar=True)
        ponto(pn, *p2)
        seta = [s for s in fant(pn) if np.allclose(s[0], (3, 1, 0.1)) or np.allclose(s[1], (3, 1, 0.1))]
        assert len(seta) == 2
        pontas = [s[1] if np.allclose(s[0], (3, 1, 0.1)) else s[0] for s in seta]
        assert all((q[0] - 3) * u < 0 for q in pontas) and (pontas[0][1] - 1) * (pontas[1][1] - 1) < 0
        pn.parar_parede()


def test_cartao_comprimento_digitado_e_invalido(pn):
    ligar(pn)
    assert not tecla(pn, Qt.Key_5, "5") and pn.parede_cartao() == ("", False)  # sem inicio nao consome
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 3.0, 0.0)
    assert pn.parede_cartao() == (unidades.formatar(3.0, "m"), False)
    digitar(pn, "2,5")
    assert pn.parede_cartao() == ("2,5", False)
    assert tecla(pn, Qt.Key_Backspace) and pn.parede_cartao() == ("2,", False)
    digitar(pn, "5,")
    assert pn.parede_cartao() == ("2,5,", True)
    assert not tecla(pn, Qt.Key_A, "a") and pn.parede_cartao()[0] == "2,5,"  # letra nao entra
    n = len(pn.criadas)
    tecla(pn, Qt.Key_Return)
    assert len(pn.criadas) == n  # texto invalido: Enter nao faz nada
    tecla(pn, Qt.Key_Escape)  # 1o Esc so apaga o texto, fantasma fica
    assert pn.parede_cartao() == (unidades.formatar(3.0, "m"), False) and len(fant(pn)) == 15
