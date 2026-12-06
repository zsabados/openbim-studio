# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S07-N6a: controle da medicao no 3D (eventos, captura ao passar o mouse, linhas, barra de estado). T2.

Nao editar na implementacao. Spec `docs/state/reports/F1-S07/spec.md` secoes 3.1, 3.2, 6 (N6a) e "Ajuste de 06/12".
Dubles de `Cena` gravando chamadas (S06 N7) + 1 caso nativo xvfb. A regua (`test_regua_*`) roda HOJE e confere o proprio
duble, os pixels e os valores esperados SEM o controle: se ela falhar o erro e do oraculo, nao da implementacao.

API fixada aqui (nomes que a spec deixou em aberto estao marcados com [ESCOLHA] e listados na PERGUNTA_PO):
- modulo novo `openbim_app.viewport.medicao_controle` (nome da classe livre).
- `PainelViewport3D.definir_ferramenta(nome)`: "selecionar" | "medir"; outro nome: `ValueError`, estado intacto [ESCOLHA].
  NAO emite `ferramenta_mudou` (a coluna so acompanha, sem laco) [ESCOLHA]. Ligar Medir sai do voo. Sem `Cena`, ou com `Cena`
  sem os 4 pedidos (`acertos`, `visiveis`, `geometria`, `projetar`): nao levanta e nao consome evento nenhum. A checagem dos
  4 pedidos e PREGUICOSA (feita ao ligar Medir, nao no `__init__`): os testes injetam `_cena` depois de construir.
- `PainelViewport3D.ferramenta_mudou(str)`: so emitido quando o PAINEL sai de Medir (Esc em OCIOSO) -> "selecionar".
- `PainelViewport3D.definir_modo_medicao(modo)`: `medicao.MODOS_VALIDOS` ("dois_pontos" | "soma") [ESCOLHA]; a coluna usa
  "somar": quem liga os dois traduz.
- `PainelViewport3D.definir_unidade_comprimento(simbolo, metros_por_unidade)`; `limpar()` limpa a medida.
- `PainelViewport3D.medida_mudou(str)`: texto do resultado (`medicao.texto_barra`), "" quando limpa; tambem na previa [ESCOLHA].
  A janela liga este sinal a `BarraEstadoStudio.definir_medida(texto)` (rotulo fixo, fonte mono, a direita).
- Instrucoes por `aviso_estado(texto, 0)`: "Medir: clique o primeiro ponto", "Clique o segundo ponto (Shift trava eixo, Tab
  troca a captura)", "Clique o proximo ponto (Enter conclui)". Sair de Medir: `aviso_estado("", 0)`. Clique sem ponto:
  `aviso_estado("Sem ponto do modelo aqui.", 3000)`.
Contrato de comportamento (spec 3.2):
- Medir ligada: o controle processa o evento ANTES de alca e plano solto do corte; clique curto (<= 4 px) vira ponto no
  ponto de captura da posicao do SOLTAR (sem passar o mouse antes tambem vale); nunca seleciona; Ctrl nao soma selecao.
  Mais de 4 px com o esquerdo preso: repassa pressionar + movimento a navegacao (modo B + Shift orbita; modo A nada).
  Meio, direito e roda: da navegacao. Duplo clique esquerdo consumido (nao enquadra, nao seleciona).
- Esc, Enter/Return e Tab: consumidos (`eventFilter` devolve True) so com Medir ligada; Shift nunca. Medir desligada: caminho do
  `eventFilter` e chamadas de `definir_linhas` iguais aos de hoje.
- Passar o mouse: rastreio do mouse ligado so com Medir; movimentos juntados (1 processamento por volta do laco, o ULTIMO);
  cada processamento chama `Cena.acertos` com 17 pixels (cursor, 8 a 5 px, 8 a 10 px); `Cena.geometria` por GUID novo
  (cache); camera mudou: reprocessa a ultima posicao.
- Linhas: UMA chamada de `definir_linhas` com as linhas do corte (S06) e as da medida; nunca uma sem a outra.
Mutantes que este oraculo mata (arquivo -> teste):
- clique curto seleciona / nao vira ponto / Ctrl soma selecao -> test_dois_cliques_medem_e_nao_selecionam, test_ctrl_*
- tremida de 3 px vira arrasto, ou 5 px vira clique -> test_tremida_*, test_arrastar_*
- navegacao nao recebe o pressionar repassado (Shift+arrastar nao orbita) / modo A orbita -> test_arrastar_*
- meio, roda ou direito consumidos pelo controle -> test_meio_roda_e_direito_navegam
- duplo clique enquadra ou seleciona -> test_duplo_clique_*
- Tab/Enter/Esc consumidos com Medir desligada, ou nao consumidos ligada; Shift consumido -> test_teclas_*
- Tab nao percorre a pilha / nao volta ao inicio -> test_tab_percorre_a_pilha
- Shift lido so de KeyPress; eixo reescolhido a cada movimento; trava vaza apos soltar -> test_shift_*
- Esc limpa so um nivel, ou sai da ferramenta com medida em curso -> test_esc_*
- alca do corte reage ao mouse com Medir; plano solto registra ponto -> test_alca_*, test_plano_solto_*
- medida sobrescreve as linhas do corte (ou o contrario) -> test_linhas_do_corte_e_da_medida_*
- cache nao limpo em `limpar` / em lote novo do mesmo GUID, ou sem cache; peca grande demais sem cache -> test_cache_*, test_peca_grande_*
- cada movimento processado (sem juntar) -> test_movimentos_juntados; camera mudou sem reprocessar -> test_camera_mudou_*
- processamento lento com 500 arestas -> test_custo_*
- unidade do projeto ignorada -> test_unidade_*; voo captura -> test_voo_*
- `limpar` deixa medida velha -> test_limpar_*; Medir desligada muda alguma chamada -> test_medir_desligada_*
- rotulo fixo apagado por outro aviso -> test_rotulo_fixo_*
- ponto atras de outra peca capturado (visivel ignorado) -> test_nativo_*
"""
from __future__ import annotations

if __name__ == "__main__":  # subprocesso xvfb: o modulo nativo entra antes do Qt
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
    import ifcopenshell, obimcore  # noqa: E401,F401

import collections
import dataclasses
import importlib
import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import shiboken6
from obrigatorio import pular
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QFont, QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QStatusBar, QToolButton

from openbim_app.viewport import captura, captura_geometria, corte_3d, medicao

ESTE = Path(__file__).resolve()
CHAVE = "OBIM_S04_OBRIGATORIO"
GA, GB = "A" * 22, "B" * 22
SEM = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
CTRL = Qt.KeyboardModifier.ControlModifier
TXT_1 = "Medir: clique o primeiro ponto"
TXT_2 = "Clique o segundo ponto (Shift trava eixo, Tab troca a captura)"
TXT_N = "Clique o próximo ponto (Enter conclui)"
TXT_SEM_PONTO = "Sem ponto do modelo aqui."


# ---------- geometria do duble: vista de topo ortografica, 100 px por metro ----------
def px(x, y):
    """Pixel do ponto de mundo (x, y): origem em (100, 300), Y do mundo para cima."""
    return (100.0 + 100.0 * x, 300.0 - 100.0 * y)


V00, V10, V11, V01 = (0.0, 0.0, 2.0), (2.0, 0.0, 2.0), (2.0, 2.0, 2.0), (0.0, 2.0, 2.0)  # cantos do topo do cubo 0..2
P00, P10, P11, P01 = px(0, 0), px(2, 0), px(2, 2), px(0, 2)  # (100,300) (300,300) (300,100) (100,100)
PERTO_V11 = (297.0, 103.0)  # 3 px do canto V11, dentro do topo: pilha vertice, 2 arestas, face
CENTRO = px(1, 1)  # (200, 200): centro da face de cima


def _malha_caixa(mn, mx):
    """8 pontos e 12 triangulos de uma caixa (indices por canto, como `analisar` espera)."""
    pts = np.array(list(itertools.product((mn[0], mx[0]), (mn[1], mx[1]), (mn[2], mx[2]))), float)
    idx = {tuple(p): i for i, p in enumerate(pts)}

    def q(a, b, c, d):
        return [(idx[a], idx[b], idx[c]), (idx[a], idx[c], idx[d])]
    x0, y0, z0 = mn
    x1, y1, z1 = mx
    tri = []
    for z in (z0, z1):
        tri += q((x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z))
    for y in (y0, y1):
        tri += q((x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1))
    for x in (x0, x1):
        tri += q((x, y0, z0), (x, y1, z0), (x, y1, z1), (x, y0, z1))
    return pts, np.array(tri, np.uint32)


def _malha_grade(n=125):
    """500 arestas vivas (apos juntar) cruzando a regiao de captura: n triangulos finos horizontais e n verticais."""
    P, T = [], []
    for i in range(n):
        y = 0.1 + 1.8 * i / (n - 1)
        b = len(P)
        P += [(0.1, y, 2.0), (1.9, y, 2.0), (1.0, y + 0.001, 2.0)]
        T.append((b, b + 1, b + 2))
    for i in range(n):
        x = 0.1 + 1.8 * i / (n - 1)
        b = len(P)
        P += [(x, 0.1, 2.0), (x, 1.9, 2.0), (x + 0.001, 1.0, 2.0)]
        T.append((b, b + 1, b + 2))
    return np.array(P, float), np.array(T, np.uint32)


class _CenaAntiga:
    """O que a S05/S06 usam (sem os 4 pedidos novos): copia enxuta do duble de `test_f1_s06_n7_plano_solto.py`."""

    def __init__(self):
        self.linhas_historico = []
        self.planos_historico = []
        self.cameras = []
        self.selecionar_chamadas = []
        self.ocultos = []

    def adicionar_lote(self, lote):
        pass

    def limpar(self):
        pass

    def definir_selecao(self, guids):
        pass

    def definir_camera(self, alvo, distancia, azimute, elevacao):
        self.cameras.append((tuple(alvo), float(distancia), float(azimute), float(elevacao)))

    def definir_corte(self, planos):
        self.planos_historico.append([tuple(float(v) for v in p) for p in planos])

    def definir_linhas(self, segmentos, cores):
        self.linhas_historico.append((np.array(segmentos), np.array(cores)))  # sem converter: o dtype conta

    def selecionar(self, x, y):
        self.selecionar_chamadas.append((float(x), float(y)))
        return None

    def raio(self, x, y):
        wx, wy = (float(x) - 100.0) / 100.0, (300.0 - float(y)) / 100.0
        return ((wx, wy, 10.0), (0.0, 0.0, -1.0))

    def ponto_em(self, x, y):
        return None

    @staticmethod
    def _mundo(x, y):
        return (float(x) - 100.0) / 100.0, (300.0 - float(y)) / 100.0


class _CenaMedida(_CenaAntiga):
    """Camera de topo ortografica fixa. Pecas = caixas; `acertos` devolve a de cima; `visiveis` = nao esta embaixo de outra."""

    def __init__(self):
        super().__init__()
        self.pecas = {GA: ((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))}
        self.malhas = {}  # guid -> (pontos, triangulos) para trocar a malha da peca
        self.grandes = set()  # guid -> `geometria` devolve None (peca grande demais)
        self.chamadas = collections.defaultdict(list)

    def _topo(self, wx, wy):
        melhor = (None, None)
        for g, (mn, mx) in self.pecas.items():
            if mn[0] - 1e-9 <= wx <= mx[0] + 1e-9 and mn[1] - 1e-9 <= wy <= mx[1] + 1e-9:
                if melhor[0] is None or mx[2] > melhor[1]:
                    melhor = (g, mx[2])
        return melhor

    @staticmethod
    def _validar(a, colunas, maximo):
        a = np.asarray(a, float)
        if a.ndim != 2 or a.shape[1] != colunas or len(a) > maximo or not np.all(np.isfinite(a)):
            raise ValueError("entrada invalida")
        return a

    def acertos(self, pixels):
        a = self._validar(pixels, 2, 64)
        self.chamadas["acertos"].append(a.copy())
        saida = []
        for x, y in a:
            wx, wy = self._mundo(x, y)
            g, z = self._topo(wx, wy)
            saida.append(None if g is None else (g, (wx, wy, z)))
        return saida

    def ponto_em(self, x, y):
        wx, wy = self._mundo(x, y)
        g, z = self._topo(wx, wy)
        return None if g is None else (wx, wy, z)

    def selecionar(self, x, y):
        self.selecionar_chamadas.append((float(x), float(y)))
        return self._topo(*self._mundo(x, y))[0]

    def visiveis(self, pontos):
        a = self._validar(pontos, 3, 256)
        self.chamadas["visiveis"].append(a.copy())
        saida = []
        for x, y, z in a:
            _, ztopo = self._topo(x, y)
            saida.append(True if ztopo is None else bool(z >= ztopo - 1e-6))
        return saida

    def geometria(self, guid, max_triangulos):
        self.chamadas["geometria"].append((guid, max_triangulos))
        if guid not in self.pecas:
            raise ValueError("guid desconhecido")
        if guid in self.grandes:
            return None
        if guid in self.malhas:
            return self.malhas[guid]
        return _malha_caixa(*self.pecas[guid])

    def projetar(self, pontos):
        a = self._validar(pontos, 3, 4096)
        self.chamadas["projetar"].append(len(a))
        return np.c_[100.0 + 100.0 * a[:, 0], 300.0 - 100.0 * a[:, 1]]


class _LoteFalso:
    def __init__(self, *itens):
        self.objetos = [{"guid": g.encode().ljust(22, b"\0"), "caixa_min": tuple(float(v) for v in mn),
                         "caixa_max": tuple(float(v) for v in mx)} for g, mn, mx in itens]


def _lote_padrao():
    return _LoteFalso((GA, (0.0, 0.0, 0.0), (2.0, 2.0, 2.0)))


# ---------- ajudantes ----------
@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _construir(qapp, tmp_path, monkeypatch, cena_cls=_CenaMedida, com_lote=True, com_cena=True):
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod
    app = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n6a"))
    monkeypatch.setattr(mod, "_nome_plataforma", lambda: "offscreen")
    p = mod.PainelViewport3D()
    p.mostrar_dialogos = False
    if com_cena:
        p._cena = cena_cls()  # injetada depois de construir (padrao S06): a checagem dos 4 pedidos e preguicosa
    if com_lote:
        p.adicionar_lote(_lote_padrao())
    p.resize(600, 400)
    p.show()
    app.processEvents()
    p.avisos, p.medidas, p.ferramentas, p.cortes = [], [], [], []
    p.aviso_estado.connect(lambda t, ms: p.avisos.append((t, ms)))
    p.corte_mudou.connect(lambda: p.cortes.append(1))
    if hasattr(p, "ferramenta_mudou"):
        p.ferramenta_mudou.connect(p.ferramentas.append)
    if hasattr(p, "medida_mudou"):
        p.medida_mudou.connect(p.medidas.append)
    return p


def _fechar(p):
    p._cena = None
    p.fechar()
    p.close()
    shiboken6.delete(p)
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()


@pytest.fixture
def painel(qapp, tmp_path, monkeypatch):
    p = _construir(qapp, tmp_path, monkeypatch)
    for nome in ("definir_ferramenta", "ferramenta_mudou", "medida_mudou", "definir_modo_medicao",
                 "definir_unidade_comprimento"):
        if not hasattr(p, nome):
            _fechar(p)
            pytest.fail(f"PainelViewport3D.{nome} ausente (nasce na N6a)")
    yield p
    _fechar(p)


@pytest.fixture
def painel_regua(qapp, tmp_path, monkeypatch):
    """Sem exigir a API nova: a regua roda hoje."""
    p = _construir(qapp, tmp_path, monkeypatch)
    yield p
    _fechar(p)


def _evento(p, tipo, x, y, botao=Qt.NoButton, botoes=Qt.NoButton, mods=SEM):
    pos = QPointF(float(x), float(y))
    return QApplication.sendEvent(p._superficies[0], QMouseEvent(tipo, pos, pos, botao, botoes, mods))


def _esperar(ms=40):
    QTest.qWait(ms)


def _mover(p, x, y, mods=SEM, botoes=Qt.NoButton):
    _evento(p, QEvent.MouseMove, x, y, Qt.NoButton, botoes, mods)


def _clicar(p, x, y, mods=SEM, botao=Qt.LeftButton):
    _evento(p, QEvent.MouseButtonPress, x, y, botao, botao, mods)
    _evento(p, QEvent.MouseButtonRelease, x, y, botao, Qt.NoButton, mods)


def _marcar(p, xy, mods=SEM):
    """Passa o mouse, espera o processamento e clica (o caminho do usuario)."""
    _mover(p, *xy, mods=mods)
    _esperar()
    _clicar(p, *xy, mods=mods)
    _esperar()


def _tecla(p, tecla, mods=SEM):
    """Devolve o que o `eventFilter` do painel respondeu (True = consumido)."""
    return bool(p.eventFilter(p._superficies[0], QKeyEvent(QEvent.KeyPress, tecla, mods)))


def _ligar(p):
    p.definir_ferramenta("medir")
    _esperar()


def _txt(pontos, modo="dois_pontos", simbolo="m", mpu=1.0):
    return medicao.texto_barra(medicao.resultado(pontos, None, modo), simbolo, mpu)


def _ultima(p):
    return p._cena.linhas_historico[-1]


def _extremos_de(seg, ponto, tol=1e-9):
    """Pontas opostas dos segmentos (n, 2, 3) que tem uma ponta em `ponto`."""
    saida = []
    for a, b in np.asarray(seg, float).reshape(-1, 2, 3):
        if np.allclose(a, ponto, atol=tol):
            saida.append(tuple(b))
        elif np.allclose(b, ponto, atol=tol):
            saida.append(tuple(a))
    return saida


def _previa(p, p1):
    """(ponta, cor) do segmento da previa que sai de `p1` na ULTIMA chamada de `definir_linhas`."""
    seg, cor = _ultima(p)
    seg = np.asarray(seg, float).reshape(-1, 2, 3)
    achados = []
    for i, (a, b) in enumerate(seg):
        if np.allclose(a, p1, atol=1e-9):
            achados.append((tuple(b), cor[i]))
        elif np.allclose(b, p1, atol=1e-9):
            achados.append((tuple(a), cor[i]))
    assert len(achados) == 1, f"esperava 1 segmento saindo de {p1}, achei {achados}"
    return achados[0]


def _tem_segmento(seg, a, b, tol=1e-9):
    return any((np.allclose(s0, a, atol=tol) and np.allclose(s1, b, atol=tol))
               or (np.allclose(s0, b, atol=tol) and np.allclose(s1, a, atol=tol))
               for s0, s1 in np.asarray(seg, float).reshape(-1, 2, 3))


def _contorno(alca=None):
    """Segmentos e cores do contorno do corte da caixa (0..2)^3, como o painel os monta (S06)."""
    seg, cor = corte_3d.contorno_e_alcas(*corte_3d.caixa_inicial((0, 0, 0), (2, 2, 2)), alca_ativa=alca)
    return np.array(seg, float), np.array(cor, float)


def _cores_do_contorno(seg_call, cor_call):
    """Cor de cada uma das 36 linhas do contorno dentro de uma chamada (a ordem na chamada e livre)."""
    seg_c, _ = _contorno()
    saida = []
    for s in seg_c:
        achou = [cor_call[i] for i, t in enumerate(np.asarray(seg_call, float).reshape(-1, 2, 3))
                 if np.allclose(t, s, atol=1e-9)]
        assert achou, "linha do contorno do corte ausente na chamada de definir_linhas"
        saida.append(achou[0])
    return np.array(saida)


def _wheel(p, x, y, delta=120):
    pos = QPointF(float(x), float(y))
    ev = QWheelEvent(pos, pos, QPoint(0, 0), QPoint(0, delta), Qt.NoButton, SEM, Qt.NoScrollPhase, False)
    QApplication.sendEvent(p._superficies[0], ev)


# ======================= REGUA: roda hoje, sem o controle =======================
def test_regua_duble_pixels_e_valores_esperados(painel_regua):
    """O duble, o mapa de pixels e as respostas de `captura.candidatos` que os testes abaixo assumem."""
    cena = painel_regua._cena
    g = captura_geometria.analisar(*cena.geometria(GA, 200_000))
    assert (len(g.vertices), len(g.arestas), len(g.faces), len(g.arcos)) == (8, 12, 6, 0)

    def cand(xy):
        wx, wy = cena._mundo(*xy)
        face = cena.ponto_em(*xy)
        return captura.candidatos([g], xy, cena.raio(*xy), face, cena.projetar, cena.visiveis)

    assert [(c.tipo, np.round(c.ponto, 9).tolist()) for c in cand(P11)] == [("vertice", [2.0, 2.0, 2.0])]
    assert [(c.tipo, np.round(c.ponto, 9).tolist()) for c in cand(CENTRO)] == [("centro", [1.0, 1.0, 2.0])]
    pilha = cand(PERTO_V11)
    assert [c.tipo for c in pilha] == ["vertice", "aresta", "aresta", "face"]
    assert np.allclose(pilha[0].ponto, V11)
    assert {tuple(np.round(c.ponto, 6)) for c in pilha[1:3]} == {(1.97, 2.0, 2.0), (2.0, 1.97, 2.0)}
    assert np.allclose(pilha[3].ponto, (1.97, 1.97, 2.0))
    assert cand((500.0, 380.0)) == []  # fora do modelo: nada
    # ponto escondido sob o topo nao e candidato
    assert cena.visiveis([[0, 0, 0], [0, 0, 2]]) == [False, True]
    assert cena.acertos([P00, (500.0, 380.0)])[0] == (GA, V00) and cena.acertos([(500.0, 380.0)]) == [None]
    # a alca do topo do corte e acertada pelo raio vertical no centro (e nao no canto)
    caixa = corte_3d.caixa_inicial((0, 0, 0), (2, 2, 2))
    assert corte_3d.alca_em(cena.raio(*CENTRO), *caixa) == 5
    assert corte_3d.alca_em(cena.raio(*P00), *caixa) is None
    # texto esperado (literal): fixa o formato da barra
    assert _txt([V10, V00]) == "Distância 2 m  ΔX -2  ΔY 0  ΔZ 0"
    assert _txt([V10, V00], simbolo="mm", mpu=0.001) == "Distância 2000 mm  ΔX -2000  ΔY 0  ΔZ 0"
    assert _txt([V00, V10, V11], "soma") == "Total 4 m  Trecho 2 m  (3 pontos)"


def test_regua_custo_de_500_arestas_sem_o_controle():
    """Pre-condicao do caso de custo: a malha tem 500 arestas e a captura pura (N3) responde em < 30 ms (warm)."""
    g = captura_geometria.analisar(*_malha_grade())
    assert len(g.arestas) == 500
    cena = _CenaMedida()
    for _ in range(2):
        t0 = time.perf_counter()
        captura.candidatos([g], CENTRO, cena.raio(*CENTRO), cena.ponto_em(*CENTRO), cena.projetar, cena.visiveis)
        dt = time.perf_counter() - t0
    assert dt < 0.03, f"captura pura levou {dt * 1000:.0f} ms: oraculo de custo precisa de outra malha"


# ======================= API e ferramenta =======================
def test_modulo_e_api_do_painel_existem(painel):
    importlib.import_module("openbim_app.viewport.medicao_controle")
    for nome in ("definir_ferramenta", "definir_modo_medicao", "definir_unidade_comprimento"):
        assert callable(getattr(painel, nome))
    painel.definir_modo_medicao("soma")
    painel.definir_modo_medicao("dois_pontos")
    with pytest.raises(ValueError):
        painel.definir_modo_medicao("somar")  # o nome da coluna nao vale no painel


def test_definir_ferramenta_nome_desconhecido_levanta_e_nao_muda(painel):
    with pytest.raises(ValueError):
        painel.definir_ferramenta("lapis")
    assert _tecla(painel, Qt.Key_Tab) is False  # continua em Selecionar
    _ligar(painel)
    with pytest.raises(ValueError):
        painel.definir_ferramenta("lapis")
    assert _tecla(painel, Qt.Key_Tab) is True  # continua em Medir


def test_ligar_e_sair_de_medir(painel):
    sup = painel._superficies[0]
    assert not sup.hasMouseTracking()
    painel.definir_ferramenta("medir")
    _esperar()
    assert sup.hasMouseTracking() and (TXT_1, 0) in painel.avisos
    painel.definir_ferramenta("medir")  # repetir nao quebra
    painel.definir_ferramenta("selecionar")
    _esperar()
    assert not sup.hasMouseTracking()
    assert painel.avisos[-1] == ("", 0) and painel.medidas[-1:] in ([], [""])
    assert painel.ferramentas == []  # definir_ferramenta nao reemite: a coluna so acompanha


def test_sem_cena_ou_cena_sem_os_pedidos_novos_medir_nao_consome(qapp, tmp_path, monkeypatch):
    for kwargs in ({"com_cena": False, "com_lote": False}, {"cena_cls": _CenaAntiga}):
        p = _construir(qapp, tmp_path, monkeypatch, **kwargs)
        try:
            p.definir_ferramenta("medir")  # nao levanta
            _esperar()
            assert _tecla(p, Qt.Key_Tab) is False and _tecla(p, Qt.Key_Escape) is False
            assert not p._superficies[0].hasMouseTracking()
            if p._cena is not None:
                _clicar(p, *P11)
                assert p._cena.selecionar_chamadas == [P11]  # o clique continua sendo selecao
        finally:
            _fechar(p)


# ======================= clique, arrasto, navegacao =======================
def test_dois_cliques_medem_e_nao_selecionam(painel):
    painel.definir_selecao((GA,))
    sel = []
    painel.selecao_mudou.connect(sel.append)
    _ligar(painel)
    _marcar(painel, P10)
    assert (TXT_2, 0) in painel.avisos
    _mover(painel, *P00)
    _esperar()
    esperado = "Distância 2 m  ΔX -2  ΔY 0  ΔZ 0"
    assert painel.medidas[-1] == esperado  # previa na barra antes do 2o clique
    _clicar(painel, *P00)
    _esperar()
    assert painel.medidas[-1] == esperado
    assert painel._cena.selecionar_chamadas == [] and sel == []
    assert painel.guids_selecionados() == (GA,)
    seg, _ = _ultima(painel)
    assert _tem_segmento(seg, V10, V00)  # a linha da medida
    _marcar(painel, P11)  # CONCLUIDA: novo clique limpa e comeca outra
    assert painel.avisos[-1] == (TXT_2, 0)
    assert painel.medidas[-1] != esperado
    assert not _tem_segmento(_ultima(painel)[0], V10, V00)


def test_clique_sem_posicao_previa_captura_no_soltar(painel):
    """Sem passar o mouse antes: o clique da o vertice (nem ponto velho nem so a face)."""
    _ligar(painel)
    _clicar(painel, *P10)
    _esperar()
    _clicar(painel, *P00)
    _esperar()
    assert painel.medidas[-1] == _txt([V10, V00])


def test_ctrl_clique_tambem_e_ponto_e_nao_soma_selecao(painel):
    painel.definir_selecao((GA,))
    _ligar(painel)
    _marcar(painel, P00, mods=CTRL)
    _marcar(painel, P10, mods=CTRL)
    assert painel.medidas[-1] == _txt([V00, V10])
    assert painel._cena.selecionar_chamadas == [] and painel.guids_selecionados() == (GA,)


def test_clique_sem_ponto_avisa_e_nao_muda_o_estado(painel):
    _ligar(painel)
    antes = len(painel.avisos)
    _marcar(painel, (550.0, 380.0))
    assert (TXT_SEM_PONTO, 3000) in painel.avisos[antes:]
    assert (TXT_2, 0) not in painel.avisos[antes:] and painel.medidas[-1:] in ([], [""])


def test_tremida_ate_4px_e_clique(painel):
    _ligar(painel)
    _mover(painel, *P11)
    _esperar()
    _evento(painel, QEvent.MouseButtonPress, 300, 100, Qt.LeftButton, Qt.LeftButton)
    _evento(painel, QEvent.MouseMove, 302, 101, Qt.NoButton, Qt.LeftButton)
    _evento(painel, QEvent.MouseButtonRelease, 302, 101, Qt.LeftButton, Qt.NoButton)
    _esperar()
    assert (TXT_2, 0) in painel.avisos  # virou ponto
    assert painel._cena.cameras == []
    _tecla(painel, Qt.Key_Escape)
    _esperar()
    antes = len(painel.avisos)
    _evento(painel, QEvent.MouseButtonPress, 200, 200, Qt.LeftButton, Qt.LeftButton)  # 5,5 px: ja e arrasto
    _evento(painel, QEvent.MouseMove, 205.5, 200, Qt.NoButton, Qt.LeftButton)
    _evento(painel, QEvent.MouseButtonRelease, 205.5, 200, Qt.LeftButton, Qt.NoButton)
    _esperar()
    assert (TXT_2, 0) not in painel.avisos[antes:]


def test_arrastar_modo_b_com_shift_orbita_e_nao_marca(painel):
    painel.navegacao.definir_modo("B")
    _ligar(painel)
    antes = len(painel.avisos)
    _evento(painel, QEvent.MouseButtonPress, 200, 200, Qt.LeftButton, Qt.LeftButton, SHIFT)
    _evento(painel, QEvent.MouseMove, 230, 200, Qt.NoButton, Qt.LeftButton, SHIFT)
    _evento(painel, QEvent.MouseMove, 260, 205, Qt.NoButton, Qt.LeftButton, SHIFT)
    _evento(painel, QEvent.MouseButtonRelease, 260, 205, Qt.LeftButton, Qt.NoButton, SHIFT)
    _esperar()
    assert len(painel._cena.cameras) >= 1  # a navegacao recebeu o pressionar repassado e orbitou
    assert (TXT_2, 0) not in painel.avisos[antes:] and painel._cena.selecionar_chamadas == []
    assert painel.medidas[-1:] in ([], [""])
    _marcar(painel, P00)  # depois do arrasto o estado continua OCIOSO: este clique e o 1o ponto
    assert (TXT_2, 0) in painel.avisos


def test_arrastar_modo_b_com_ctrl_aproxima(painel):
    painel.navegacao.definir_modo("B")
    _ligar(painel)
    _evento(painel, QEvent.MouseButtonPress, 200, 200, Qt.LeftButton, Qt.LeftButton, CTRL)
    _evento(painel, QEvent.MouseMove, 200, 230, Qt.NoButton, Qt.LeftButton, CTRL)
    _evento(painel, QEvent.MouseButtonRelease, 200, 230, Qt.LeftButton, Qt.NoButton, CTRL)
    _esperar()
    assert len(painel._cena.cameras) >= 1 and painel._cena.selecionar_chamadas == []


def test_arrastar_modo_a_nao_faz_nada(painel):
    _ligar(painel)
    antes = len(painel.avisos)
    _evento(painel, QEvent.MouseButtonPress, 200, 200, Qt.LeftButton, Qt.LeftButton, SHIFT)
    _evento(painel, QEvent.MouseMove, 240, 200, Qt.NoButton, Qt.LeftButton, SHIFT)
    _evento(painel, QEvent.MouseButtonRelease, 240, 200, Qt.LeftButton, Qt.NoButton, SHIFT)
    _esperar()
    assert painel._cena.cameras == [] and painel._cena.selecionar_chamadas == []
    assert (TXT_2, 0) not in painel.avisos[antes:]


def test_meio_roda_e_direito_navegam(painel):
    _ligar(painel)
    _marcar(painel, P10)  # medida em curso: a navegacao nao a desfaz
    n = len(painel._cena.cameras)
    _evento(painel, QEvent.MouseButtonPress, 200, 200, Qt.MiddleButton, Qt.MiddleButton)
    _evento(painel, QEvent.MouseMove, 230, 215, Qt.NoButton, Qt.MiddleButton)
    _evento(painel, QEvent.MouseButtonRelease, 230, 215, Qt.MiddleButton, Qt.NoButton)
    assert len(painel._cena.cameras) > n
    n = len(painel._cena.cameras)
    _wheel(painel, 200, 200)
    assert len(painel._cena.cameras) > n
    menus = []
    painel.menu_contexto_pedido.connect(lambda g, pos: menus.append(g))
    _clicar(painel, 150, 150, botao=Qt.RightButton)
    assert len(menus) == 1
    _mover(painel, *P00)
    _esperar()
    assert painel.medidas[-1] == _txt([V10, V00])  # o 1o ponto continua valendo


def test_duplo_clique_nao_enquadra_nem_seleciona(painel):
    _ligar(painel)
    x, y = P11
    _evento(painel, QEvent.MouseButtonPress, x, y, Qt.LeftButton, Qt.LeftButton)
    _evento(painel, QEvent.MouseButtonRelease, x, y, Qt.LeftButton, Qt.NoButton)
    _evento(painel, QEvent.MouseButtonDblClick, x, y, Qt.LeftButton, Qt.LeftButton)
    _evento(painel, QEvent.MouseButtonRelease, x, y, Qt.LeftButton, Qt.NoButton)
    _esperar(350)  # `enquadrar_selecao` anima 150 ms
    assert painel._cena.cameras == [] and painel._cena.selecionar_chamadas == []
    _marcar(painel, P01)  # o 1o clique marcou p1 e o duplo nao repetiu: p1 = P11
    assert painel.medidas[-1] == _txt([V11, V01])


# ======================= teclado =======================
def test_teclas_so_sao_consumidas_com_medir(painel):
    for t in (Qt.Key_Tab, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
        assert _tecla(painel, t) is False
    _ligar(painel)
    assert _tecla(painel, Qt.Key_Shift, SHIFT) is False  # Shift nunca
    assert _tecla(painel, Qt.Key_Tab) is True
    assert _tecla(painel, Qt.Key_Return) is True and _tecla(painel, Qt.Key_Enter) is True
    assert _tecla(painel, Qt.Key_Escape) is True  # em OCIOSO: sai da ferramenta
    assert painel.ferramentas == ["selecionar"]
    assert _tecla(painel, Qt.Key_Tab) is False  # ja saiu de Medir


def test_tab_percorre_a_pilha_e_volta(painel):
    _ligar(painel)
    _marcar(painel, P00)
    _mover(painel, *PERTO_V11)
    _esperar()
    assert np.allclose(_previa(painel, V00)[0], V11)  # 1o da pilha: vertice
    vistos = []
    for _ in range(3):
        assert _tecla(painel, Qt.Key_Tab) is True
        _esperar()
        vistos.append(tuple(np.round(_previa(painel, V00)[0], 6)))
    assert set(vistos[:2]) == {(1.97, 2.0, 2.0), (2.0, 1.97, 2.0)}  # as 2 arestas (ordem livre)
    assert vistos[2] == (1.97, 1.97, 2.0)  # a face
    assert _tecla(painel, Qt.Key_Tab) is True
    _esperar()
    assert np.allclose(_previa(painel, V00)[0], V11)  # voltou ao inicio
    _tecla(painel, Qt.Key_Tab)
    _esperar()
    _mover(painel, 296.0, 103.0)  # pilha nova: o indice volta a 0
    _esperar()
    assert np.allclose(_previa(painel, V00)[0], V11)
    # o clique usa o ponto escolhido pelo Tab
    _tecla(painel, Qt.Key_Tab)
    _esperar()
    escolhido = _previa(painel, V00)[0]
    _clicar(painel, 296.0, 103.0)
    _esperar()
    assert painel.medidas[-1] == _txt([V00, escolhido])


# ======================= Shift: trava de eixo =======================
def test_shift_lido_do_evento_do_mouse_trava_eixo(painel):
    """Nenhum KeyPress de Shift e enviado: so `modifiers()` dos eventos de mouse."""
    cores = medicao.CORES_EIXO
    _ligar(painel)
    _marcar(painel, P00)
    _mover(painel, 250.0, 330.0, mods=SHIFT)  # fora do modelo: cursor a direita de p0 -> eixo X
    _esperar()
    ponta, cor = _previa(painel, V00)
    assert np.allclose(ponta, (1.5, 0.0, 2.0), atol=1e-6) and np.allclose(cor, cores[0])
    _mover(painel, 115.0, 120.0, mods=SHIFT)  # quase na vertical, mas o eixo fica FIXO enquanto o Shift segue
    _esperar()
    ponta, cor = _previa(painel, V00)
    assert np.allclose(ponta, (0.15, 0.0, 2.0), atol=1e-6) and np.allclose(cor, cores[0])
    _mover(painel, 115.0, 120.0)  # soltou: trava sai, previa na cor de comando e no ponto capturado (face)
    _esperar()
    ponta, cor = _previa(painel, V00)
    assert np.allclose(ponta, (0.15, 1.8, 2.0), atol=1e-6) and np.allclose(cor, medicao.COR_COMANDO)
    _mover(painel, 115.0, 120.0, mods=SHIFT)  # Shift de novo: reescolhe (agora Y), com captura projetada no eixo
    _esperar()
    ponta, cor = _previa(painel, V00)
    assert np.allclose(ponta, (0.0, 1.8, 2.0), atol=1e-6) and np.allclose(cor, cores[1])


def test_shift_clique_fora_do_modelo_marca_ponto_no_eixo(painel):
    _ligar(painel)
    _marcar(painel, P00)
    _mover(painel, 250.0, 330.0, mods=SHIFT)
    _esperar()
    _clicar(painel, 250.0, 330.0, mods=SHIFT)
    _esperar()
    assert painel.medidas[-1] == "Distância 1,5 m  ΔX 1,5  ΔY 0  ΔZ 0"
    # sem Shift, o mesmo clique fora do modelo nao da ponto
    _tecla(painel, Qt.Key_Escape)
    _marcar(painel, P00)
    antes = len(painel.avisos)
    _marcar(painel, (250.0, 330.0))
    assert (TXT_SEM_PONTO, 3000) in painel.avisos[antes:]


# ======================= Esc, Enter, duplo clique, soma =======================
def test_esc_em_dois_niveis(painel):
    _ligar(painel)
    _marcar(painel, P00)
    assert _tecla(painel, Qt.Key_Escape) is True  # nivel 1: limpa a medida, segue em Medir
    _esperar()
    assert painel.medidas[-1:] in ([], [""]) and painel.ferramentas == []
    assert painel.avisos[-1] == (TXT_1, 0)
    assert _extremos_de(_ultima(painel)[0], V00) == []
    assert painel._superficies[0].hasMouseTracking()
    assert _tecla(painel, Qt.Key_Escape) is True  # nivel 2: sai da ferramenta e avisa a coluna
    _esperar()
    assert painel.ferramentas == ["selecionar"] and not painel._superficies[0].hasMouseTracking()
    painel._cena.selecionar_chamadas.clear()
    _clicar(painel, *P11)
    assert painel._cena.selecionar_chamadas == [P11]  # voltou a selecionar


def test_esc_depois_de_concluida_limpa_e_so_o_segundo_sai(painel):
    _ligar(painel)
    _marcar(painel, P00)
    _marcar(painel, P10)
    assert painel.medidas[-1] == _txt([V00, V10])
    _tecla(painel, Qt.Key_Escape)
    _esperar()
    assert painel.medidas[-1] == "" and painel.ferramentas == []
    _tecla(painel, Qt.Key_Escape)
    assert painel.ferramentas == ["selecionar"]


def test_modo_soma_enter_e_duplo_clique_concluem(painel):
    painel.definir_modo_medicao("soma")
    _ligar(painel)
    _marcar(painel, P00)
    assert (TXT_N, 0) in painel.avisos
    _marcar(painel, P10)
    _marcar(painel, P11)
    _mover(painel, *P11)  # cursor parado sobre o ultimo ponto
    _esperar()
    assert _tecla(painel, Qt.Key_Return) is True  # conclui com 3 pontos
    _esperar()
    assert painel.medidas[-1] == "Total 4 m  Trecho 2 m  (3 pontos)"
    seg, _ = _ultima(painel)
    assert _tem_segmento(seg, V00, V10) and _tem_segmento(seg, V10, V11)
    assert _extremos_de(seg, V11) == [V10]  # sem previa depois de concluir
    _mover(painel, *P01)
    _esperar()
    assert _extremos_de(_ultima(painel)[0], V11) == [V10]  # concluido nao tem previa
    _marcar(painel, P01)  # CAMINHO_CONCLUIDO: clique comeca outro caminho
    assert not _tem_segmento(_ultima(painel)[0], V00, V10)
    # duplo clique conclui (com 2 pontos ou mais)
    _tecla(painel, Qt.Key_Escape)
    _marcar(painel, P00)
    _marcar(painel, P10)
    x, y = P11
    _mover(painel, x, y)
    _esperar()
    _evento(painel, QEvent.MouseButtonPress, x, y, Qt.LeftButton, Qt.LeftButton)
    _evento(painel, QEvent.MouseButtonRelease, x, y, Qt.LeftButton, Qt.NoButton)
    _evento(painel, QEvent.MouseButtonDblClick, x, y, Qt.LeftButton, Qt.LeftButton)
    _evento(painel, QEvent.MouseButtonRelease, x, y, Qt.LeftButton, Qt.NoButton)
    _esperar(350)
    assert painel.medidas[-1] == "Total 4 m  Trecho 2 m  (3 pontos)"
    assert painel._cena.cameras == []  # e nao enquadrou


def test_enter_em_dois_pontos_nao_faz_nada(painel):
    _ligar(painel)
    _marcar(painel, P00)
    assert _tecla(painel, Qt.Key_Return) is True
    _esperar()
    _mover(painel, *P10)
    _esperar()
    assert painel.medidas[-1] == _txt([V00, V10])  # segue em UM_PONTO com previa


# ======================= corte: alca, plano solto, linhas juntas =======================
def test_alca_do_corte_nao_reage_enquanto_mede(painel):
    painel.ligar_corte("caixa")
    _esperar()
    _mover(painel, *CENTRO)  # controle: com Medir desligada a alca do topo acende
    _esperar()
    seg, cor = _ultima(painel)
    assert np.allclose(_cores_do_contorno(seg, cor), _contorno(5)[1])
    _mover(painel, *P00)
    _esperar()
    _ligar(painel)
    n = len(painel._cena.linhas_historico)
    painel.cortes.clear()
    _mover(painel, *CENTRO)
    _esperar()
    _clicar(painel, *CENTRO)  # clique em cima da alca: vira ponto, nao arrasto
    _esperar()
    for seg, cor in painel._cena.linhas_historico[n - 1:]:
        assert np.allclose(_cores_do_contorno(seg, cor), _contorno(None)[1]), "alca acendeu enquanto mede"
    assert painel.cortes == [] and (TXT_2, 0) in painel.avisos


def test_plano_solto_nao_registra_ponto_enquanto_mede(painel):
    painel.ligar_corte("plano")
    _ligar(painel)
    _marcar(painel, P00)
    _marcar(painel, P10)
    assert painel.estado_corte()["planos"] == []  # o clique nao virou ponto do plano de corte
    assert painel.medidas[-1] == _txt([V00, V10])


def test_linhas_do_corte_e_da_medida_na_mesma_chamada(painel):
    painel.ligar_corte("caixa")
    _esperar()
    n = len(painel._cena.linhas_historico)
    _ligar(painel)
    _marcar(painel, P00)
    _mover(painel, *PERTO_V11)
    _esperar()
    seg, cor = _ultima(painel)
    seg_c, _ = _contorno()
    assert all(_tem_segmento(seg, a, b) for a, b in seg_c), "contorno do corte sumiu"
    assert _previa(painel, V00)[0] is not None  # e a previa da medida esta na MESMA chamada
    for s, c in painel._cena.linhas_historico[n - 1:]:  # nenhuma chamada solta so a medida ou so o corte
        assert all(_tem_segmento(s, a, b) for a, b in seg_c)
    _tecla(painel, Qt.Key_Escape)
    _esperar()
    seg, _ = _ultima(painel)
    assert _extremos_de(seg, V00) == [] and all(_tem_segmento(seg, a, b) for a, b in seg_c)
    painel.definir_ferramenta("selecionar")
    painel.desligar_corte()
    _esperar()
    assert len(_ultima(painel)[0]) == 0


# ======================= cache, grande demais, juntar movimentos, camera, custo =======================
def _n(p, nome):
    return len(p._cena.chamadas[nome])


def test_cache_limpo_em_limpar_e_em_lote_novo_do_mesmo_guid(painel):
    _ligar(painel)
    _mover(painel, *P11)
    _esperar()
    assert painel._cena.chamadas["geometria"] == [(GA, captura_geometria.MAX_TRIANGULOS_CAPTURA)]
    _mover(painel, *PERTO_V11)
    _esperar()
    _mover(painel, 200.0, 250.0)
    _esperar()
    assert _n(painel, "geometria") == 1  # cache
    painel.adicionar_lote(_lote_padrao())  # lote novo do mesmo GUID
    _mover(painel, 205.0, 255.0)
    _esperar()
    assert _n(painel, "geometria") == 2
    _mover(painel, 210.0, 260.0)
    _esperar()
    assert _n(painel, "geometria") == 2
    painel.limpar()
    painel.adicionar_lote(_lote_padrao())
    painel.definir_ferramenta("medir")
    _mover(painel, 215.0, 265.0)
    _esperar()
    assert _n(painel, "geometria") == 3


def test_peca_grande_demais_so_ponto_na_face_e_cache(painel):
    painel._cena.grandes.add(GA)
    _ligar(painel)
    _mover(painel, *P11)  # em cima do vertice, mas a peca nao foi analisada
    _esperar()
    _mover(painel, 250.0, 250.0)
    _esperar()
    assert _n(painel, "geometria") == 1  # "grande demais" tambem fica em cache
    _marcar(painel, (250.0, 250.0))
    _marcar(painel, (150.0, 250.0))
    assert painel.medidas[-1] == _txt([(1.5, 0.5, 2.0), (0.5, 0.5, 2.0)])  # pontos na face: o acerto do pixel


def test_movimentos_juntados(painel):
    _ligar(painel)
    painel._cena.chamadas["acertos"].clear()
    for i in range(10):
        _mover(painel, 150.0 + 2 * i, 200.0)
    _esperar()
    chamadas = painel._cena.chamadas["acertos"]
    assert len(chamadas) == 1, f"{len(chamadas)} processamentos para 10 movimentos"
    a = chamadas[0]
    assert a.shape == (17, 2) and np.allclose(a[0], (168.0, 200.0), atol=1e-6)  # o ULTIMO movimento
    d = np.linalg.norm(a - a[0], axis=1)
    assert np.allclose(sorted(d), [0.0] + [5.0] * 8 + [10.0] * 8, atol=1e-6)  # cursor, 8 a 5 px, 8 a 10 px


def test_camera_mudou_reprocessa_a_ultima_posicao(painel):
    _ligar(painel)
    _mover(painel, *CENTRO)
    _esperar()
    n = _n(painel, "acertos")
    painel.aplicar_camera(dataclasses.replace(painel.estado_camera(), azimute=painel.estado_camera().azimute + 5))
    _esperar(150)
    assert _n(painel, "acertos") > n


def test_custo_de_500_arestas_por_movimento(painel):
    painel._cena.malhas[GA] = _malha_grade()
    _ligar(painel)
    _mover(painel, 203.0, 201.0)  # aquece: analisa a peca (cache)
    _esperar()
    medidas = []
    for i in range(5):
        n = _n(painel, "acertos")
        t0 = time.perf_counter()
        _mover(painel, 200.0 + i, 200.0)
        while _n(painel, "acertos") == n and time.perf_counter() - t0 < 2.0:
            QApplication.processEvents()
        medidas.append(time.perf_counter() - t0)
        assert _n(painel, "acertos") == n + 1
    mediana = sorted(medidas)[2]
    assert mediana < 0.1, f"{mediana * 1000:.0f} ms por movimento com 500 arestas (limite 100 ms)"


# ======================= unidade, voo, limpar, Medir desligada =======================
def test_unidade_do_projeto_na_medida(painel):
    painel.definir_unidade_comprimento("mm", 0.001)
    _ligar(painel)
    _marcar(painel, P00)
    _marcar(painel, P10)
    assert painel.medidas[-1] == "Distância 2000 mm  ΔX 2000  ΔY 0  ΔZ 0"
    _tecla(painel, Qt.Key_Escape)
    painel.definir_unidade_comprimento("cm", 0.01)
    _marcar(painel, P00)
    _marcar(painel, P10)
    assert painel.medidas[-1] == "Distância 200 cm  ΔX 200  ΔY 0  ΔZ 0"
    _tecla(painel, Qt.Key_Escape)
    painel.definir_unidade_comprimento("pé", 0.3048)  # nao metrica: cai em metro
    _marcar(painel, P00)
    _marcar(painel, P10)
    assert painel.medidas[-1] == "Distância 2 m  ΔX 2  ΔY 0  ΔZ 0"


def test_unidade_padrao_e_metro(painel):
    _ligar(painel)
    _marcar(painel, P00)
    _marcar(painel, P10)
    assert painel.medidas[-1] == "Distância 2 m  ΔX 2  ΔY 0  ΔZ 0"


def test_voo_ligar_medir_sai_do_voo_e_voo_nao_captura(painel):
    painel.navegacao.iniciar_voo_teclado()
    assert painel.navegacao.em_voo()
    painel.definir_ferramenta("medir")
    assert not painel.navegacao.em_voo()
    _esperar()
    painel.navegacao.iniciar_voo_teclado()  # voo depois de Medir: o controle nao captura nada
    n = _n(painel, "acertos")
    _mover(painel, *P11)
    _esperar()
    assert _n(painel, "acertos") == n
    antes = len(painel.avisos)
    _clicar(painel, *P11)  # o clique sai do voo (navegacao) e nao vira ponto
    _esperar()
    assert not painel.navegacao.em_voo() and (TXT_2, 0) not in painel.avisos[antes:]
    _marcar(painel, P11)  # fora do voo volta a medir
    assert (TXT_2, 0) in painel.avisos


def test_limpar_do_painel_limpa_a_medida_e_nao_deixa_ponto_velho(painel):
    _ligar(painel)
    _marcar(painel, P00)
    _marcar(painel, P10)
    painel.limpar()
    _esperar()
    assert painel.medidas[-1] == "" and len(_ultima(painel)[0]) == 0
    painel.adicionar_lote(_lote_padrao())
    painel.definir_ferramenta("medir")
    _marcar(painel, P01)
    _marcar(painel, P11)
    assert painel.medidas[-1] == _txt([V01, V11])  # so os 2 pontos novos


def test_medir_desligada_nada_muda(painel):
    cena = painel._cena
    _mover(painel, *P11)
    _esperar()
    _clicar(painel, *P11)
    assert cena.selecionar_chamadas == [P11] and painel.guids_selecionados() == (GA,)
    for nome in ("acertos", "visiveis", "geometria", "projetar"):
        assert cena.chamadas[nome] == [], f"{nome} chamado com Medir desligada"
    assert cena.linhas_historico == [] and not painel._superficies[0].hasMouseTracking()
    assert painel.medidas == [] and painel.avisos == []
    painel.ligar_corte("caixa")
    _esperar()
    rastreio = painel._superficies[0].hasMouseTracking()  # o corte da caixa usa o rastreio (como hoje)
    seg_c, cor_c = _contorno()
    for seg, cor in cena.linhas_historico:  # cada chamada: so o corte, mesmo formato de hoje
        assert seg.shape == (36, 2, 3) and seg.dtype == np.float64 and cor.shape == (36, 3)
        assert np.array_equal(seg, seg_c) and np.array_equal(cor, cor_c)
    # ligar e desligar Medir devolve tudo como era
    _ligar(painel)
    painel.definir_ferramenta("selecionar")
    _esperar()
    seg, cor = _ultima(painel)
    assert seg.shape == (36, 2, 3) and seg.dtype == np.float64 and np.array_equal(seg, seg_c) and np.array_equal(cor, cor_c)
    assert painel._superficies[0].hasMouseTracking() == rastreio


# ======================= barra de estado (sem janela) =======================
def _rotulos(barra, texto):
    return [r for r in barra.findChildren(QLabel) if r.text() == texto]


def test_rotulo_fixo_da_medida_nao_e_apagado_por_outro_aviso(qapp):
    from openbim_app.barra_estado import BarraEstadoStudio
    barra = QStatusBar()
    be = BarraEstadoStudio(barra)
    texto = "Distância 6000 mm  ΔX 6000  ΔY 0  ΔZ 0"
    be.definir_medida(texto)
    rot = _rotulos(barra, texto)
    assert len(rot) == 1 and rot[0].font().styleHint() == QFont.StyleHint.Monospace
    be.mostrar_aviso("Outro aviso", 20)
    be.definir_dica("Orbitar")
    be.definir_eco("ME")
    be.definir_voo(True, 3.0)
    be.definir_unidade("mm")
    QTest.qWait(120)  # o aviso expira
    assert barra.currentMessage() == "" and len(_rotulos(barra, texto)) == 1
    barra.showMessage("aviso longo", 5000)
    assert len(_rotulos(barra, texto)) == 1
    be.definir_medida("")
    assert _rotulos(barra, texto) == []


# ======================= janela: GRUPO QUE EXIGE `main_window.py` (ver PERGUNTA_PO) =======================
@pytest.fixture
def nova(qapp, tmp_path, monkeypatch):
    from openbim_app.main_window import MainWindow
    from openbim_app.viewport.painel_3d import PainelViewport3D
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-janela"))
    chamadas = []
    monkeypatch.setattr(PainelViewport3D, "definir_ferramenta", lambda self, nome: chamadas.append(("ferramenta", nome)),
                        raising=False)
    monkeypatch.setattr(PainelViewport3D, "definir_modo_medicao", lambda self, m: chamadas.append(("modo", m)),
                        raising=False)
    abertas = []

    def f():
        w = MainWindow()
        w.show_error_dialogs = False
        w.chamadas = chamadas
        abertas.append(w)
        return w
    yield f
    for w in abertas:
        w.close()


def test_janela_liga_a_medida_do_painel_ao_rotulo_fixo_da_barra(nova):
    w = nova()
    if not hasattr(w.viewport_3d, "medida_mudou"):
        pytest.fail("PainelViewport3D.medida_mudou ausente (nasce na N6a)")
    texto = "Distância 2 m  ΔX 2  ΔY 0  ΔZ 0"
    w.viewport_3d.medida_mudou.emit(texto)
    assert len(_rotulos(w.statusBar(), texto)) == 1
    w.viewport_3d.aviso_estado.emit("um aviso", 30)
    QTest.qWait(100)
    assert len(_rotulos(w.statusBar(), texto)) == 1
    w.viewport_3d.medida_mudou.emit("")
    assert _rotulos(w.statusBar(), texto) == []


def test_janela_manda_o_modo_somar_ao_painel_antes_de_ligar_medir(nova):
    w = nova()
    c = w.coluna_ferramentas
    c.definir_medir_disponivel(True)
    menu = c.findChild(QAction, "FerramentaMedir").menu()
    assert [a.text() for a in menu.actions()] == ["Dois pontos", "Somar trechos"]
    assert [a.isChecked() for a in menu.actions()] == [True, False]
    menu.actions()[1].trigger()
    assert c.modo_medir() == "somar" and [a.isChecked() for a in menu.actions()] == [False, True]
    c.escolher_ferramenta("medir")  # o que o atalho ME faz
    chamadas = w.chamadas
    assert ("ferramenta", "medir") in chamadas
    modos = [m for k, m in chamadas[:chamadas.index(("ferramenta", "medir"))] if k == "modo"]
    assert modos and modos[-1] == "soma", f"o painel deve receber 'soma' (nome de medicao.MODOS_VALIDOS): {chamadas}"
    c.escolher_ferramenta("selecionar")
    c.findChild(QAction, "FerramentaMedir").menu().actions()[0].trigger()
    assert c.modo_medir() == "dois_pontos"
    chamadas.clear()
    c.escolher_ferramenta("medir")
    assert ("ferramenta", "medir") in chamadas and c.ferramenta() == "medir"
    modos = [m for k, m in chamadas[:chamadas.index(("ferramenta", "medir"))] if k == "modo"]
    assert modos and modos[-1] == "dois_pontos", f"modo volta a 'dois_pontos' antes de ligar: {chamadas}"
    botao = c.widgetForAction(c.findChild(QAction, "FerramentaMedir"))
    assert isinstance(botao, QToolButton) and botao.popupMode() == QToolButton.MenuButtonPopup


def test_janela_me_com_o_painel_em_voo_nao_liga_medir(nova):
    """O despachante fica bloqueado no voo (E, W, A, S, D, Q sao teclas de voo): ME nao liga Medir."""
    w = nova()
    c = w.coluna_ferramentas
    c.definir_medir_disponivel(True)
    alvo = w.viewport_3d._superficies[0]
    w.viewport_3d.navegacao.iniciar_voo_teclado()
    for ch in "ME":
        QTest.keyClick(alvo, Qt.Key(ord(ch)), SEM)
    QTest.qWait(1)
    assert c.ferramenta() == "selecionar" and ("ferramenta", "medir") not in w.chamadas
    w.viewport_3d.navegacao.sair_voo()
    for ch in "ME":
        QTest.keyClick(alvo, Qt.Key(ord(ch)), SEM)
    QTest.qWait(1)
    assert c.ferramenta() == "medir"


# ======================= caso nativo: Cena real sob xvfb =======================
def test_nativo_xvfb_medida_com_deslocamento_grande_e_ponto_escondido():
    if importlib.util.find_spec("obimcore") is None:
        pular("obimcore ausente: caso nativo da N6a NAO EXECUTADO", CHAVE)
    win = sys.platform == "win32"
    virtual = os.environ.get("CI") or os.environ.get("OBIM_S04_TELA_VIRTUAL") == "1"
    if not virtual if win else not shutil.which("xvfb-run"):
        pular("sem tela virtual (xvfb-run; Windows so no CI): caso nativo da N6a NAO EXECUTADO", CHAVE)
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")} | {"LC_ALL": "C"}
    env.update(QT_QPA_PLATFORM="windows", RHI="d3d11") if win else env.update(QT_QPA_PLATFORM="xcb", LIBGL_ALWAYS_SOFTWARE="1")
    pre = [] if win else ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24"]
    proc = subprocess.run([*pre, sys.executable, str(ESTE)], env=env, capture_output=True, text=True, timeout=240)
    linhas = [x for x in proc.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert proc.returncode == 0 and linhas, f"subprocesso xvfb falhou ({proc.returncode}):\n{proc.stdout[-1500:]}\n{proc.stderr[-2500:]}"
    dados = json.loads(linhas[-1][10:])
    assert dados.get("ok") is True, dados.get("erro")


def _caso_nativo():
    """Cena real: cubo de 1 m com deslocamento de 500 km; mede uma aresta do topo; o canto escondido nao e capturado."""
    from test_f1_s02_n9b_oraculo import _lote, _paleta
    from openbim_app.camera_3d import EstadoCamera
    from openbim_app.viewport.painel_3d import PainelViewport3D
    gd = "D" * 22
    cubo = ((0.1, 0.3, 0.2), (1.1, 1.3, 1.2))
    app = QApplication.instance() or QApplication([])
    p = PainelViewport3D()
    p.mostrar_dialogos = False
    p.resize(800, 600)
    p.show()
    app.processEvents()
    assert p.motor_ativo() == "obimcore", p.motor_ativo()
    medidas, avisos = [], []
    p.medida_mudou.connect(medidas.append)
    p.aviso_estado.connect(lambda t, ms: avisos.append((t, ms)))
    lt = dataclasses.replace(_lote({gd: cubo}, {gd: _paleta()[0]}, 0), deslocamento=np.array([500000.0, 7500000.0, 100.0]))
    p.adicionar_lote(lt)
    p.aplicar_camera(EstadoCamera(alvo=(0.6, 0.8, 0.7), distancia=6.0, azimute=-70.0, elevacao=20.0))
    c = p._cena

    def quadros(n=3, ms=8000):
        import obimcore
        t0, ini = obimcore.agora(), time.perf_counter()
        while time.perf_counter() - ini < ms / 1000:
            app.processEvents()
            time.sleep(0.02)
            if len([x for x in c.relogio() if x[0] >= t0]) >= n:
                return
        raise AssertionError("a cena parou de apresentar quadros")

    quadros()
    p.definir_ferramenta("medir")
    app.processEvents()
    a, b, escondido = (0.1, 0.3, 1.2), (1.1, 0.3, 1.2), (0.1, 1.3, 0.2)
    pa, pb, pe = (tuple(float(v) for v in r) for r in c.projetar(np.array([a, b, escondido], float)))

    def evento(tipo, xy, botao, botoes):
        pos = QPointF(*xy)
        QApplication.sendEvent(p._superficies[0], QMouseEvent(tipo, pos, pos, botao, botoes, SEM))

    def marcar(xy):
        evento(QEvent.MouseMove, xy, Qt.NoButton, Qt.NoButton)
        QTest.qWait(150)
        evento(QEvent.MouseButtonPress, xy, Qt.LeftButton, Qt.LeftButton)
        evento(QEvent.MouseButtonRelease, xy, Qt.LeftButton, Qt.NoButton)
        QTest.qWait(150)

    marcar(pa)
    marcar(pb)
    assert medidas[-1] == "Distância 1 m  ΔX 1  ΔY 0  ΔZ 0", medidas[-3:]
    assert p.guids_selecionados() == ()
    # o canto de tras (escondido pelo proprio cubo) nao e capturado: a medida ate ele NAO e a do vertice de tras
    p.definir_ferramenta("selecionar")
    p.definir_ferramenta("medir")
    marcar(pa)
    marcar(pe)
    escondido_txt = medicao.texto_barra(medicao.resultado([a, escondido], None, "dois_pontos"), "m", 1.0)
    assert medidas[-1] != escondido_txt, f"capturou o vertice escondido: {medidas[-1]}"
    p.fechar()
    p.close()


if __name__ == "__main__":
    try:
        _caso_nativo()
        print("RESULTADO " + json.dumps({"ok": True}))
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("RESULTADO " + json.dumps({"ok": False, "erro": f"{type(exc).__name__}: {exc}"}))
        sys.exit(1)
    sys.exit(0)
