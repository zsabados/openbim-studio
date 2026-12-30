# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vista 2D da planta (F2-V2D-A-C6): widget Qt sobre a CamadaLeve. Coordenadas do mundo em metros (y para cima).
O desenho e a inspecao saem da mesma lista de Comando (comandos_desenho). Selecao e caixa vem de selecao2d (C4).
Mover arrastando (C10b): aperto numa peca ja selecionada + movimento passa de LIMITE_ARRASTO_PX; base com snap no
aperto, fantasma transladado, destino com snap (Shift trava H/V); soltar emite mover_pedido, Esc cancela sem emitir."""
from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QT_TR_NOOP, QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLineEdit, QWidget

from openbim_app import unidades
from openbim_app.planta2d import corte_edicao, corte_linha, desenho2d_estilo, ferramentas, hachura, leve, lote, selecao2d, snaps2d

MPP_INICIAL = 0.01
MPP_MIN = 1e-4
MPP_MAX = 1e3
FATOR_ZOOM = 1.25
MARGEM_ENQUADRAMENTO_PX = 24.0
LIMITE_ARRASTO_PX = 3.0
RETO_PX = 5.0  # corte: desvio ate aqui conta como so lados ou so altura
LADO_ALCA = 9.0  # px (tela 06 do design v4)
COR_CORTE = "#000000"
LARGURA_CORTE = 2.0
COR_VISTA = "#374C69"
LARGURA_VISTA = 1.0
COR_HACHURA = COR_CORTE
LARGURA_HACHURA = 0.5
ORCAMENTO_HACHURA_S = 0.008  # hachura de desenho 2D calculada por quadro
COR_REALCE = "#0D99FF"
LARGURA_REALCE = 2.0
OPACIDADE_OUTRO_NIVEL = 0.4
COR_FANTASMA = "#33CC66"
LARGURA_FANTASMA = 1.5
COR_SNAP = "#0D99FF"
COR_COTA_TEMP = "#1D3557"
ALTURA_ROTULO = 18.0
COR_CARTAO_INVALIDO = "#C00000"
_NOME_SNAP = {"final": QT_TR_NOOP("Ponto final"), "meio": QT_TR_NOOP("Meio"), "intersecao": QT_TR_NOOP("Interseção"),
              "perpendicular": QT_TR_NOOP("Perpendicular"), "centro": QT_TR_NOOP("Centro"),
              "paralelo": QT_TR_NOOP("Paralelo"), "alinhamento": QT_TR_NOOP("Alinhado"), "bloqueado": QT_TR_NOOP("Sem snap")}


def lados_peca(p):
    """Lados do contorno (anel fechado do corte, senao segmentos/arestas), em metros locais."""
    if not len(p.aneis):
        segs = p.segmentos if len(p.segmentos) else p.arestas
        if len(p.segmentos) and len(p.arestas):
            segs = np.vstack([p.segmentos, p.arestas])
        return [tuple(float(v) for v in lado) for lado in segs]
    return [(float(a[i][0]), float(a[i][1]), float(a[(i + 1) % len(a)][0]), float(a[(i + 1) % len(a)][1]))
            for a in p.aneis for i in range(len(a))]


@dataclass(frozen=True)
class Comando:
    tipo: str  # "corte" | "vista" | "preselecao" | "selecao" | "caixa"
    guid: str | None
    pontos: tuple
    cor: str
    largura: float
    tracejado: bool = False
    opacidade: float = 1.0
    camada: str = "leve"  # "leve" | "completo"


def _xy(p):
    """Aceita tupla, QPoint ou QPointF."""
    return (float(p.x()), float(p.y())) if hasattr(p, "x") else (float(p[0]), float(p[1]))


def _hachura_do_grupo(grupo, mat, esc):
    """Linhas (n, 4) da hachura de um grupo do completo que nao a traz pronta, ou None."""
    if grupo.hachura:
        return None
    aneis = [a for a in grupo.corte if len(a) >= 3]
    if not aneis:
        return None
    nome, cat_ifc = (mat[0], mat[1]) if mat is not None else (None, None)
    padrao = hachura.PADROES[hachura.categoria_de(nome, cat_ifc)]
    if leve._estimar_hachura(aneis, padrao, esc) > leve.MAX_SEGMENTOS_HACHURA:
        padrao = hachura.PADROES["generica"]
    if leve._estimar_hachura(aneis, padrao, esc) > leve.MAX_SEGMENTOS_HACHURA:
        return None
    segs = hachura.linhas_hachura(aneis, padrao, esc)
    return segs if len(segs) else None


log = logging.getLogger(__name__)
FATIA_S, PAUSA_S = 0.005, 0.002  # fundo: trabalha 5 ms, dorme 2 ms


def calcular_hachuras(grupos, materiais, esc, *caches, calcular=True) -> dict:
    """guid -> (grupo, material, escala, linhas). Reaproveita a entrada de um cache com os mesmos tres. Pura: roda no fundo.
    calcular=False: so reaproveita; o que faltar fica de fora."""
    saida = {}
    fundo = threading.current_thread() is not threading.main_thread()
    vez = time.perf_counter()
    for g, grupo in grupos.items() if materiais else ():
        if fundo and time.perf_counter() - vez > FATIA_S:  # cede o GIL: sem isso a tela espera o lote todo
            time.sleep(PAUSA_S)
            vez = time.perf_counter()
        mat = materiais.get(g)
        for cache in caches:
            e = cache.get(g)
            if e is not None and e[0] is grupo and e[1] == mat and e[2] == esc:
                break
        else:
            if not calcular:
                continue
            try:
                linhas = _hachura_do_grupo(grupo, mat, esc)
            except Exception:  # uma peca ruim nao tira a hachura das outras; None evita repetir
                log.warning("hachura-falhou:%s", g, exc_info=True)
                linhas = None
            e = (grupo, mat, esc, linhas)
        saida[g] = e
    return saida


class _PecasComVertices(ferramentas.PecasDaCamada):
    """Snap com desenho marcado: os vertices dos desenhos entram junto com as pecas."""

    def __init__(self, camada, vertices):
        super().__init__(camada)
        self._vertices, self._junto = vertices, (None, None)

    def segmentos(self, ocultos=()):
        base = super().segmentos(ocultos)
        if self._junto[0] is not base:
            self._junto = base, np.vstack([base, self._vertices])
        return self._junto[1]


class VistaPlanta(QWidget):
    selecao_pedida = Signal(tuple)
    desenhos_mudaram = Signal()  # selecao de desenhos 2D; separada da de pecas (o 3D nao conhece desenho)
    mover_pedido = Signal(tuple, tuple)
    realce_mudou = Signal(object)
    cursor_movido = Signal(float, float)
    vista_mudou = Signal()
    menu_contexto_pedido = Signal(object, object)
    snap_capturado = Signal(object, bool)
    cota_editada = Signal(str, str, float, object)
    alca_pedida = Signal(str, int, float, float)  # guid, 0|1|2, cursor local
    corte_pedido = Signal(str)  # duplo clique na linha do corte (B7)
    menu_corte_pedido = Signal(str, object, float, float)  # gid, pos global, clique local

    corte_marcado_mudou = Signal(str)  # "" = nenhum (F2-S13-V08)
    corte_movido = Signal(str, float, float)  # gid, deslocamento em metros
    corte_esticado = Signal(str, str, float)  # gid, ponta "p1"|"p2", metros ao longo da linha
    corte_invertido = Signal(str)

    def __init__(self, camada, parent=None):
        super().__init__(parent)
        self.camada = camada
        self._unioes, self._uniao_cache = frozenset(), None
        self.fantasma_fn = self.cartao_fn = None  # corte: linhas do fantasma e texto do cartao do movimento
        self.corte = False  # vista de corte: sem hachura na silhueta; uniao so entre cortadas, sem perder o fundo
        self._camadas: dict = {}  # guid -> ((True, linhas), dados da peca quando chegaram)
        self._base = None  # (camada, versao, lote.montar(...), blocos): desenho sem os realces
        self._blocos_de: dict = {}  # guid -> (origem, blocos): editar uma peca refaz so os dela
        self._sem_cache = None
        self._centro = (0.0, 0.0)
        self._mpp = MPP_INICIAL
        self._sel: tuple = ()
        self._pre = None
        self._esc: tuple = ()
        self._completo: dict = {}  # guid -> completo.Grupo ja filtrado pela ligacao (C8c)
        self._hach_comp: dict = {}  # guid -> (grupo, material, escala, linhas ou None): cache do C7d
        self._desenhos: tuple = ()  # desenho2d_estilo.Desenho, na ordem de criacao (F2-S11)
        self._cortes, self._corte_pre = (), None  # corte_linha.LinhaCorte (B7) e o gid sob o cursor
        self.edicao_corte = corte_edicao.EdicaoCorte(self, LIMITE_ARRASTO_PX)
        self._niveis, self._janela_u = (), (0.0, 0.0)  # aba do corte: ((texto, v), ...) e a largura do corte
        self._desenhos_prontos = None  # (escala, desenhos, preparados, pendente)
        self._fundo_pixmap = None  # (base_montado, des_prontos, (w, h, dpr, centro, mpp, esc, corte), QPixmap)
        self._sel_des: tuple = ()
        self._des_indice = None  # (desenhos, selecao2d.Desenhos)
        self._ciclo = selecao2d.Ciclo()
        self._caixa = None  # (x0, y0, x1, y1) em px
        self._cx_blocos = None  # (camada, versao, {guid: blocos}) do realce durante a caixa
        self._cx_pintado = None  # (camada, chave, QPixmap) do mesmo realce: quadro sem peca nova so copia
        self._press = None  # (pos QPointF, ctrl, candidato) do botao esquerdo
        self._mv = None  # {"base": ponto do snap no aperto, "delta": (dx, dy), "ativo": bool} do arrasto de mover
        self._pan = None  # ultima posicao do arrasto com o botao do meio
        self._pecas = None  # PecasDaCamada: vista viva da camada para os snaps do arrasto
        self._snaps_ativos = set(snaps2d.LETRAS.values()) | {"alinhamento"}
        self._prover_cotas = None
        self._simbolo_cota = "m"
        self._cotas_cache = None  # (guid, esc, lista)
        self._rects_cotas = []
        self._prover_alcas = None
        self._alcas_cache = None  # (guid, esc, pontos)
        self._ed_cota = None
        self._cota_em_edicao = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    # --- estado ---
    def selecionados(self):
        return self._sel

    def desenhos_selecionados(self):
        return self._sel_des

    def definir_desenhos_selecionados(self, guids):
        if (novos := tuple(guids)) != self._sel_des:
            self._sel_des = novos
            if novos:
                self.edicao_corte.marcar(None)
            self.update()
            self.desenhos_mudaram.emit()

    def caixas_desenhos(self) -> list:
        """Caixas (x0, y0, x1, y1) dos desenhos selecionados, em metros."""
        return [self._indice_des().caixa_de(g) for g in self._sel_des]

    def _indice_des(self):
        if self._des_indice is None or self._des_indice[0] is not self._desenhos:
            self._des_indice = self._desenhos, selecao2d.Desenhos(self._desenhos)
        return self._des_indice[1]

    def pecas_snap(self):
        if self._sel_des:
            return _PecasComVertices(self.camada, self._indice_des().vertices)
        if self._pecas is None:
            self._pecas = ferramentas.PecasDaCamada(self.camada)
        return self._pecas

    def preselecionado(self):
        return self._pre

    def escondidos(self):
        return self._esc

    def metros_por_px(self):
        return self._mpp

    def centro(self):
        return self._centro

    def caixa_ativa(self):
        return self._caixa

    def _ferramenta(self):
        """Ferramenta de pontos da aba (C9): a que a ligacao da janela guardou para esta vista."""
        ativa = getattr(self.window(), "ligacao_ativa", None)  # vista fora da janela: sem ferramenta
        lig = None if ativa is None else ativa()
        return None if lig is None or lig.widget is not self else lig.ferramenta

    def _ferramenta_mouse(self):
        """So a ferramenta que trata o mouse de verdade (a das letras de snap do C7 nao trata)."""
        return f if (f := self._ferramenta()) is not None and hasattr(f, "mouse_clicar") else None

    def mundo_para_tela(self, x, y):
        return (self.width() / 2 + (x - self._centro[0]) / self._mpp, self.height() / 2 - (y - self._centro[1]) / self._mpp)

    def tela_para_mundo(self, px, py):
        return (self._centro[0] + (px - self.width() / 2) * self._mpp, self._centro[1] - (py - self.height() / 2) * self._mpp)

    def definir_selecao(self, guids):
        novos = tuple(guids)
        if novos != self._sel:
            self._fechar_editor_cota()
            self._cotas_cache = None
        self._sel = novos
        if novos:
            self.edicao_corte.marcar(None)
        self.update()

    def definir_preselecao(self, guid):
        if guid != self._pre:
            self._pre = guid
            self.realce_mudou.emit(guid)
            self.update()

    def definir_escondidos(self, guids):
        self._esc, self._base, self._fundo_pixmap = tuple(guids), None, None
        self._cotas_cache = None
        self.update()

    def snaps_ativos(self) -> set[str]:
        return set(self._snaps_ativos)

    def definir_snaps_ativos(self, ativos) -> None:
        self._snaps_ativos = set(ativos)
        f = self._ferramenta()
        if f is not None and hasattr(f, "snaps"):
            f.snaps.ativos = set(self._snaps_ativos)

    def definir_snap_habilitado(self, tipo: str, ligado: bool) -> None:
        if ligado:
            self._snaps_ativos.add(tipo)
        else:
            self._snaps_ativos.discard(tipo)
        f = self._ferramenta()
        if f is not None and hasattr(f, "snaps"):
            f.snaps.ativos = set(self._snaps_ativos)

    def notificar_snap(self, tipo, forcado: bool = False) -> None:
        self.snap_capturado.emit(tipo, bool(forcado))

    def definir_simbolo_cota(self, simbolo: str) -> None:
        if simbolo and simbolo != self._simbolo_cota:
            self._simbolo_cota = simbolo
            self.update()

    def invalidar_cotas(self) -> None:
        self._cotas_cache = self._alcas_cache = None
        self.update()

    def definir_unioes(self, pares):
        """{frozenset({g1, g2})} das paredes que se desenham como um sólido só na camada leve."""
        pares = frozenset(pares)
        if pares != self._unioes:
            self._unioes, self._uniao_cache, self._base, self._fundo_pixmap = pares, None, None, None
            self.update()

    def definir_camadas(self, tracos):
        """{guid: (m,4) locais} das linhas de camada na camada leve. Peca mexida depois disto perde as linhas.
        Devolve os guids cujas linhas mudaram."""
        antes, self._camadas = self._camadas, {}
        for g, s in tracos.items():
            p, e = self.camada._p.get(g), antes.get(g)
            self._camadas[g] = e if e is not None and e[0][1] is s and e[1] is p else ((True, s), p)
        self._base = self._fundo_pixmap = None
        self.update()
        vazio = np.zeros((0, 4))
        return {g for g in {*antes, *tracos}
                if not np.array_equal(antes[g][0][1] if g in antes else vazio, tracos.get(g, vazio))}

    def _camadas_de(self, g):
        e = self._camadas.get(g)
        p = self.camada._p.get(g)
        return e[0] if e is not None and e[1] is p and p is not None and len(p["segs"]) else None

    def _tracos_unidos(self) -> dict:
        """guid -> (cortada, segmentos) das peças unidas; refeito só quando a camada, os pares ou os escondidos mudam."""
        chave = (self.camada.versao, self._esc)
        if not self._unioes:
            return {}
        from openbim_app import juncoes  # tardio: paredes puxa a geometria (regra 9)
        if self._uniao_cache is None or self._uniao_cache[0] != chave:
            info, polis = {}, {}
            vivos = set(self.camada.guids()) - set(self._esc)
            for g in {g for p in self._unioes if p <= vivos for g in p}:
                p = self.camada.peca(g)
                if self.corte:
                    aneis = len(p.aneis) and leve._aneis(p.segmentos)
                else:
                    aneis = leve._aneis(self._contorno(p))
                if aneis:
                    info[g], polis[g] = (len(p.segmentos) > 0, p.z_topo), aneis
            pares = [p for p in self._unioes if p <= set(info) and juncoes.mesmo_plano(*(info[g] for g in p))]
            unidas = {g for p in pares for g in p}
            segs = juncoes.tracos_visiveis({g: polis[g] for g in unidas}, pares)
            self._uniao_cache = chave, {g: (info[g][0], s) for g, s in segs.items()}
        return self._uniao_cache[1]

    def definir_completo(self, grupos, materiais=None, pronto=None, calcular=True):
        """pronto: saida de calcular_hachuras feita no fundo; o que faltar ou mudou e calculado aqui (se calcular)."""
        self._completo, self._sem_cache, self._base, self._fundo_pixmap = dict(grupos), None, None, None
        esc = getattr(self.camada, "escala_denominador", leve.ESCALA_PADRAO)
        self._hach_comp = calcular_hachuras(self._completo, materiais, esc, self._hach_comp, pronto or {}, calcular=calcular)
        if materiais and not calcular:  # ate a hachura chegar, a peca fica na camada leve (com a hachura dela)
            leves = set(self.camada.guids())
            self._completo = {g: x for g, x in self._completo.items() if g in self._hach_comp or g not in leves}
        self.update()

    def definir_desenhos(self, desenhos):
        self._desenhos, self._fundo_pixmap = tuple(desenhos), None
        self.update()
        if self._sel_des:  # o que sumiu (desfazer, apagar) sai da selecao
            vivos = {d.guid for d in self._desenhos}
            novos = tuple(g for g in self._sel_des if g in vivos)
            if novos != self._sel_des:
                self.definir_desenhos_selecionados(novos)
            else:
                self.vista_mudou.emit()  # mudou de lugar: a mini-barra acompanha

    def cortes(self) -> tuple:
        return self._cortes

    def definir_cortes(self, cortes):
        if tuple(cortes) != self._cortes:
            self._cortes = tuple(cortes)
            if self._corte_pre not in {c.gid for c in self._cortes}:
                self._soltar_corte()
            if self.edicao_corte.corte() is None:
                self.edicao_corte.marcar(None)
            self.update()

    def niveis(self) -> tuple:
        return self._niveis

    def definir_niveis(self, niveis, janela_u):
        if (novo := (tuple(niveis), tuple(janela_u))) != (self._niveis, self._janela_u):
            self._niveis, self._janela_u = novo
            self.update()

    def _soltar_corte(self):
        if self._corte_pre is not None:
            self._corte_pre = None
            self.unsetCursor()
            self.update()

    def corte_marcado(self):
        return self.edicao_corte.gid

    def hideEvent(self, ev):  # trocou de aba: a marca não fica escondida
        if not ev.spontaneous():
            self.edicao_corte.marcar(None)
        super().hideEvent(ev)

    def _corte_em(self, pos):
        return corte_linha.acertar(self._cortes, self.mundo_para_tela, pos.x(), pos.y())

    # --- vista ---
    def definir_vista(self, centro, metros_por_px):
        self._centro = (float(centro[0]), float(centro[1]))
        self._mpp = min(max(float(metros_por_px), MPP_MIN), MPP_MAX)
        self._fundo_pixmap = None
        self.update()
        self.vista_mudou.emit()

    def aplicar_zoom(self, fator, ancora_tela=None):
        ax, ay = _xy(ancora_tela) if ancora_tela is not None else (self.width() / 2, self.height() / 2)
        mx, my = self.tela_para_mundo(ax, ay)
        mpp = min(max(self._mpp / fator, MPP_MIN), MPP_MAX)
        # no limite do zoom o ponto pode sair da ancora (aceito)
        self.definir_vista((mx - (ax - self.width() / 2) * mpp, my + (ay - self.height() / 2) * mpp), mpp)

    def arrastar(self, dx_px, dy_px):
        self.definir_vista((self._centro[0] - dx_px * self._mpp, self._centro[1] + dy_px * self._mpp), self._mpp)

    def enquadrar(self, margem_px=MARGEM_ENQUADRAMENTO_PX):
        caixas = [self.camada.peca(g).caixa for g in self.camada.guids() if g not in self._esc]
        if not caixas:
            return
        x0, y0 = min(c[0] for c in caixas), min(c[1] for c in caixas)
        x1, y1 = max(c[2] for c in caixas), max(c[3] for c in caixas)
        if self._niveis:  # o texto do nível (mm de papel, à direita) e os níveis acima das peças
            x1 = max(x1, self._janela_u[1] + 0.03 * getattr(self.camada, "escala_denominador", leve.ESCALA_PADRAO))
            y0, y1 = min(y0, *(v for _, v in self._niveis)), max(y1, *(v for _, v in self._niveis))
        w, h = self.width(), self.height()
        uw = w - 2 * margem_px if w > 2 * margem_px else w
        uh = h - 2 * margem_px if h > 2 * margem_px else h
        mpp = max((x1 - x0) / uw, (y1 - y0) / uh)
        self.definir_vista(((x0 + x1) / 2, (y0 + y1) / 2), mpp if mpp > 0 else self._mpp)

    # --- desenho ---
    def _contorno(self, p):
        if len(p.segmentos) and len(p.arestas):
            return np.vstack([p.segmentos, p.arestas])
        return p.segmentos if len(p.segmentos) else p.arestas

    def _bloco(self, tipo, guid, linhas, cor, largura, tracejado=False, opacidade=1.0, camada="leve"):
        """Linhas em metros, com o estilo (ver lote.py), numa lista para somar a outras."""
        a = np.array(linhas, float).reshape(-1, 4)
        return [(tipo, guid, a, cor, largura, tracejado, opacidade, camada)]

    def _expandir(self, bloco):
        tipo, guid, a, *estilo = bloco  # mundo_para_tela em bloco: ponto a ponto pesava
        meio, centro = (self.width() / 2, self.height() / 2), self._centro
        xs = (meio[0] + (a[:, 0::2] - centro[0]) / self._mpp).tolist()
        ys = (meio[1] - (a[:, 1::2] - centro[1]) / self._mpp).tolist()
        return [Comando(tipo, guid, ((x0, y0), (x1, y1)), *estilo) for (x0, x1), (y0, y1) in zip(xs, ys)]

    def _perto_de_escondida(self) -> set:
        """Peças vivas do grupo de alguma escondida: a linha some pela união de todos, não só do par."""
        esc = set(self._esc)
        perto, antes = set(esc), set()
        while perto != antes:
            antes, perto = perto, perto.union(*(p for p in self._unioes if p & perto))
        return perto - esc

    def _tracos_sem_escondida(self) -> dict:
        """guid -> (cortada, segmentos) das peças do completo que perderam vizinha unida: só os pares vivos contam."""
        esc = set(self._esc)
        soltas = {g for g in self._perto_de_escondida() if g in self._completo}
        if not soltas:
            return {}
        chave = (self.camada.versao, self._esc, self._unioes)
        if self._sem_cache is None or self._sem_cache[0] != chave:
            from openbim_app import juncoes  # tardio: paredes puxa a geometria (regra 9)
            info, polis = {}, {}
            for g in {g for p in self._unioes for g in p} - esc:
                p = self.camada.peca(g)
                if p is None:
                    continue
                # vizinha só na camada leve também conta; mureta não tem `corte` no completo (linhas de vista aparadas)
                aneis = (g in self._completo and self._completo[g].corte) or leve._aneis(self._contorno(p))
                if aneis:
                    info[g], polis[g] = (len(p.segmentos) > 0, p.z_topo), aneis
            pares = [p for p in self._unioes if p <= set(info) and juncoes.mesmo_plano(*(info[g] for g in p))]
            segs = juncoes.tracos_visiveis({g: polis[g] for g in soltas if g in polis} |
                                           {g: polis[g] for p in pares for g in p}, pares)
            self._sem_cache = chave, {g: (info[g][0], segs[g]) for g in soltas if g in segs}
        return self._sem_cache[1]

    def _cmds_completo(self, g, grupo, solta=None):
        saida = []
        if grupo.hachura:
            for a in grupo.hachura:
                saida += self._bloco("hachura", g, np.hstack([a[:-1], a[1:]]), COR_HACHURA, LARGURA_HACHURA, camada="completo")
        elif (hc := self._hach_de_completo(g)) is not None:
            saida += self._bloco("hachura", g, hc, COR_HACHURA, LARGURA_HACHURA, camada="completo")
        elif (not self.corte and not grupo.corte and grupo.classe in ("IfcSlab", "IfcSlabStandardCase")
              and (hl := self.camada.hachura_vista(g)) is not None and len(hl)):
            saida += self._bloco("hachura", g, hl, COR_VISTA, LARGURA_HACHURA, False, 0.35, camada="completo")
        corte, vista = grupo.corte if grupo.tracos is None else grupo.tracos, grupo.vista
        if solta is not None:
            cortada, segs = solta
            if cortada:
                # com camadas, o contorno das vivas vai por cima das linhas (preto sobre preto)
                corte = (*(corte if grupo.tracos is not None and g in self._camadas else ()), *segs.reshape(-1, 2, 2))
            else:
                corte, vista = (), (*vista, *segs.reshape(-1, 2, 2))
        for tipo, polis, cor, larg in (("corte", corte, COR_CORTE, LARGURA_CORTE),
                                       ("vista", vista, COR_VISTA, LARGURA_VISTA)):
            for a in polis:
                saida += self._bloco(tipo, g, np.hstack([a[:-1], a[1:]]), cor, larg, camada="completo")
        return saida

    def _hach_de_completo(self, g):
        e = self._hach_comp.get(g)
        return None if e is None else e[3]

    def _hachura_de(self, g):
        """(linhas (n, 4), camada) da hachura da peca g (completo ou leve), ou (None, camada)."""
        if g in self._completo:
            grupo = self._completo[g]
            if grupo.hachura:
                return np.concatenate([np.hstack([a[:-1], a[1:]]) for a in grupo.hachura]), "completo"
            return self._hach_de_completo(g), "completo"
        p = self.camada.peca(g)
        return (None if p is None else p.hachura), "leve"

    def _blocos_leve(self, g, unido):
        p = self.camada.peca(g)
        op = OPACIDADE_OUTRO_NIVEL if p.outro_nivel else 1.0
        saida = []
        if p.hachura is not None and len(p.hachura):
            saida += self._bloco("hachura", g, p.hachura, COR_HACHURA, LARGURA_HACHURA, False, op)
        if not self.corte and (hl := self.camada.hachura_vista(g)) is not None and len(hl):
            saida += self._bloco("hachura", g, hl, COR_VISTA, LARGURA_HACHURA, False, 0.35 * op)
        segs, arestas = p.segmentos, p.arestas
        if unido is not None:
            cortada, linhas = unido
            segs, arestas = (linhas, arestas if self.corte else ()) if cortada else ((), linhas)
        saida += self._bloco("corte", g, segs, COR_CORTE, LARGURA_CORTE,
                            p.provisoria or bool(getattr(p, "tracejada", False)), op)
        saida += self._bloco("vista", g, arestas, COR_VISTA, LARGURA_VISTA,
                             p.provisoria or bool(getattr(p, "eh_viga", False) or getattr(p, "tracejada", False)), op)
        return saida

    def _desenho_base(self):
        """Completo + leve, sem realces; refeito so quando a camada, o completo, as unioes ou os escondidos mudam."""
        b = self._base
        if b is not None and b[0] is self.camada and b[1] == self.camada.versao:
            return b
        esc, antes, self._blocos_de, blocos = set(self._esc), self._blocos_de, {}, []
        unidos, soltas, perto = self._tracos_unidos(), self._tracos_sem_escondida(), self._perto_de_escondida()

        def reusar(g, origem, fazer):  # origem igual (os mesmos objetos) = blocos iguais
            e = antes.get(g)
            if e is None or any(x is not y for x, y in zip(e[0], origem)):
                e = (origem, fazer())
            self._blocos_de[g] = e
            blocos.extend(e[1])

        for g, grupo in self._completo.items():
            if g not in esc:
                hv = (self.camada._p.get(g) if (not self.corte and not grupo.corte and not grupo.hachura
                      and grupo.classe in ("IfcSlab", "IfcSlabStandardCase")) else None)
                origem = ("completo", grupo, self._hach_comp.get(g), soltas.get(g), hv)
                reusar(g, origem, lambda: self._cmds_completo(g, grupo, soltas.get(g)))
        for g in self.camada.guids():
            if g not in esc and g not in self._completo:  # a camada leve segue dona de clique e realce
                linhas, cam = unidos.get(g), self._camadas_de(g)
                if cam is not None and g in perto:  # vizinha escondida: fecha o contorno
                    fecha = linhas[1] if linhas else self._contorno(self.camada.peca(g))
                    linhas = True, np.vstack([cam[1], fecha])
                else:
                    linhas = cam or linhas
                reusar(g, ("leve", self.camada._p[g], linhas), lambda: self._blocos_leve(g, linhas))
        self._base = self.camada, self.camada.versao, lote.montar(blocos), blocos
        return self._base

    def _blocos_realce(self, achado=None, com_caixa=True):
        """O que muda sem a planta mudar: preselecao, selecao, fantasma, ferramenta e previa."""
        esc, saida, des = set(self._esc), [], self._indice_des().por
        pre, sel = (self._pre,) if self._pre else (), (*self._sel, *self._sel_des)
        if self._caixa:  # o que o soltar vai selecionar; sem Ctrl a marcada antiga sai, entao apaga
            pre = ()
            if achado := achado or self._achado_caixa():
                pecas, desenhos = achado
                if com_caixa:
                    saida = self._blocos_caixa(pecas, desenhos)
                if not (self._press and self._press[1]):
                    sel = ()
                elif pecas:  # com Ctrl pecas e desenhos continuam nunca juntos
                    sel = self._sel
                elif desenhos:
                    sel = self._sel_des
        for tipo, guids in (("preselecao", pre), ("selecao", sel)):
            for g in guids:
                if g in des:
                    saida += self._bloco(tipo, g, des[g], COR_REALCE, LARGURA_REALCE)
                    continue
                if g in esc or g not in self.camada.guids():
                    continue
                if tipo == "selecao":
                    hl, cam = self._hachura_de(g)
                    if hl is not None and len(hl):
                        saida += self._bloco("hachura", g, hl, COR_REALCE, LARGURA_HACHURA, camada=cam)
                saida += self._bloco(tipo, g, self._contorno(self.camada.peca(g)), COR_REALCE, LARGURA_REALCE)
        if self._mv is not None and self._mv["ativo"]:  # fantasma do arrasto: contorno transladado pelo destino
            dx, dy = self._mv["delta"]
            for g in self._sel_des:
                saida += self._bloco("fantasma", g, des[g] + (dx, dy, dx, dy), COR_FANTASMA, LARGURA_FANTASMA)
            if self.corte and self._sel:
                saida += self._bloco("fantasma", None, self.fantasma_fn(self._sel, dx, dy), COR_FANTASMA, LARGURA_FANTASMA)
            for g in () if self.corte else self._sel:
                if g in esc or g not in self.camada.guids():
                    continue
                linhas = [(x0 + dx, y0 + dy, x1 + dx, y1 + dy) for x0, y0, x1, y1 in lados_peca(self.camada.peca(g))]
                saida += self._bloco("fantasma", g, linhas, COR_FANTASMA, LARGURA_FANTASMA)
        f = self._ferramenta()
        desenhar = None if f is None else getattr(f, "comandos", None)
        if desenhar is not None:
            for tipo, linhas in desenhar():
                saida += self._bloco(tipo, None, linhas, COR_FANTASMA, LARGURA_FANTASMA)
        previa = None if f is None else getattr(f, "previa", None)
        if previa is not None:  # estado final: tracejado = como vai ficar; cheio = realce do que fica
            for tipo, linhas in previa():
                cheio = tipo == "previa_fica"
                saida += self._bloco(tipo, None, linhas, COR_REALCE, LARGURA_REALCE if cheio else LARGURA_FANTASMA, not cheio)
        return saida

    @staticmethod
    def _arrastou(x0, y0, x1, y1):
        """Alem disto (px) o soltar vale como caixa; aquem, como clique."""
        return math.hypot(x1 - x0, y1 - y0) > LIMITE_ARRASTO_PX

    def _na_caixa(self, x0, y0, x1, y1):
        """(pecas, desenhos) da caixa em px: o criterio unico do realce e do soltar. Com peca, so pecas."""
        a, b = self.tela_para_mundo(x0, y0), self.tela_para_mundo(x1, y1)
        if pecas := selecao2d.caixa(self.camada, a, b, self._esc):
            return pecas, ()
        return (), self._indice_des().na_caixa(a, b)

    def _achado_caixa(self):
        return self._na_caixa(*self._caixa) if self._caixa and self._arrastou(*self._caixa) else None

    def _pintar_cortes(self, pt, cortes):
        """Linhas de nivel e de corte: o que fica entre o fundo e o realce."""
        marcado = self.edicao_corte.gid
        mm = corte_linha.px_por_mm(getattr(self.camada, "escala_denominador", leve.ESCALA_PADRAO), self._mpp)
        if self._niveis:
            corte_linha.pintar_niveis(pt, self._niveis, self._janela_u, self.mundo_para_tela, COR_VISTA, mm)
        corte_linha.pintar(pt, [c for c in cortes if c.gid != marcado], self.mundo_para_tela, self._corte_pre, COR_CORTE,
                           COR_REALCE, mm)
        corte_linha.pintar(pt, [c for c in cortes if c.gid == marcado], self.mundo_para_tela, marcado,
                           COR_CORTE, COR_REALCE, mm)

    def _com_realce_caixa(self, fundo, cortes, achado):
        """Copia opaca do fundo com o realce da caixa: camada transparente a parte mudaria o antialias."""
        chave = (achado, self.camada.versao, fundo.cacheKey(), cortes, self.edicao_corte.gid, self._corte_pre,
                 self._niveis, self._janela_u)
        c = self._cx_pintado
        if c is None or c[0] is not self.camada or c[1] != chave:
            pm = QPixmap(fundo)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setFont(self.font())  # o pixmap não herda a fonte da tela
            self._pintar_cortes(p, cortes)
            lote.pintar(p, lote.montar(self._blocos_caixa(*achado)), self.width(), self.height(), self._centro, self._mpp)
            p.end()
            c = self._cx_pintado = self.camada, chave, pm
        return c[2]

    def _blocos_caixa(self, pecas, desenhos):
        """Contorno de cada peca na caixa, montado uma vez por arrasto (modelo grande)."""
        c = self._cx_blocos
        if c is None or c[0] is not self.camada or c[1] != self.camada.versao:
            c = self._cx_blocos = self.camada, self.camada.versao, {}
        saida, por = [], self._indice_des().por
        for g in desenhos:
            saida += self._bloco("preselecao", g, por[g], COR_REALCE, LARGURA_REALCE)
        for g in pecas:
            if (b := c[2].get(g)) is None:
                b = c[2][g] = self._bloco("preselecao", g, self._contorno(self.camada.peca(g)), COR_REALCE, LARGURA_REALCE)
            saida += b
        return saida

    def comandos_desenho(self):
        cmds = [c for b in (*self._desenho_base()[3], *self._blocos_realce()) for c in self._expandir(b)]
        if self._caixa:
            x0, y0, x1, y1 = self._caixa
            cmds.append(Comando("caixa", None, ((x0, y0), (x1, y1)), COR_REALCE, 1.0, tracejado=x1 < x0))
        return tuple(cmds)

    def paintEvent(self, ev):
        pm = self._obter_fundo_pixmap()
        cortes, achado = self.edicao_corte.na_tela(), self._achado_caixa()
        if pronto := achado and pm is not None:
            pm = self._com_realce_caixa(pm, cortes, achado)
        pt = QPainter(self)
        pt.setRenderHint(QPainter.Antialiasing)
        if pm is not None:
            pt.drawPixmap(0, 0, pm)
        else:
            pt.fillRect(self.rect(), Qt.white)
        if not pronto:
            self._pintar_cortes(pt, cortes)
        lote.pintar(pt, lote.montar(self._blocos_realce(achado, False)), self.width(), self.height(), self._centro, self._mpp)
        if self._caixa:
            x0, y0, x1, y1 = self._caixa
            pt.setPen(QPen(QColor(COR_REALCE), 1.0, Qt.DashLine if x1 < x0 else Qt.SolidLine, Qt.SquareCap))
            pt.drawRect(QRectF(QPointF(x0, y0), QPointF(x1, y1)).normalized())
        self._pintar_ferramenta(pt)
        if self.corte and self._mv is not None and self._mv["ativo"]:
            self._pintar_cartao(pt, self.cartao_fn(*self._mv["delta"]), self._mv["cursor"])
        self._pintar_rotulos(pt)
        self._pintar_cotas_temporarias(pt)
        pt.setPen(QPen(QColor(COR_REALCE), 1.5))
        pt.setBrush(QColor("#FFFFFF"))
        for r in self.rects_alcas():
            pt.drawRoundedRect(r, 2.0, 2.0)
        self.edicao_corte.pintar(pt, COR_REALCE)
        pt.end()

    def _preparar_desenhos(self):
        if not self._desenhos:
            return None
        esc = getattr(self.camada, "escala_denominador", leve.ESCALA_PADRAO)
        ant = self._desenhos_prontos
        if ant is None or ant[0] != esc or ant[1] is not self._desenhos or ant[3]:
            antes = ant[2] if ant is not None and ant[0] == esc else ()
            prontos, pendente = desenho2d_estilo.preparar(self._desenhos, esc, antes, ORCAMENTO_HACHURA_S)
            self._desenhos_prontos = esc, self._desenhos, prontos, pendente
            if pendente:
                self.update()  # o resto da hachura vem no proximo quadro
        return self._desenhos_prontos[2]

    def _obter_fundo_pixmap(self):
        base_montado = self._desenho_base()[2]
        des_prontos = self._preparar_desenhos()
        w, h, dpr = self.width(), self.height(), self.devicePixelRatioF()
        if w <= 0 or h <= 0:
            return None
        esc = getattr(self.camada, "escala_denominador", leve.ESCALA_PADRAO)
        chave = (w, h, dpr, tuple(self._centro), self._mpp, esc, self.corte)
        c = self._fundo_pixmap
        if c is not None and c[0] is base_montado and c[1] is des_prontos and c[2] == chave:
            return c[3]
        pm = QPixmap(self.size() * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.white)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        lote.pintar(p, base_montado, w, h, self._centro, self._mpp)
        if des_prontos is not None:
            desenho2d_estilo.pintar(p, des_prontos, esc, w, h, self._centro, self._mpp)
        p.end()
        self._fundo_pixmap = base_montado, des_prontos, chave, pm
        return pm

    def _pintar_ferramenta(self, pt):
        f = self._ferramenta()
        if f is None or not hasattr(f, "indicador"):
            return
        if hasattr(f, "guias"):
            for tipo_g, (gx0, gy0, gx1, gy1) in f.guias():
                sx0, sy0 = self.mundo_para_tela(gx0, gy0)
                sx1, sy1 = self.mundo_para_tela(gx1, gy1)
                cor_g = "#2984CA" if tipo_g == "paralelo" else COR_SNAP
                pt.setPen(QPen(QColor(cor_g), 1.0, Qt.DashLine))
                pt.drawLine(QPointF(sx0, sy0), QPointF(sx1, sy1))
        if (ind := f.indicador()) is not None:  # o cartao nao depende do snap: segue o mouse livre
            tipo, ponto = ind
            px, py = self.mundo_para_tela(*ponto)
            self._pintar_snap(pt, tipo, px, py)
            if (nome := _NOME_SNAP.get(tipo)) is not None:
                pt.setPen(QPen(QColor(COR_SNAP), 1.0))
                pt.drawText(QPointF(px + 12, py - 10), self.tr(nome))
        texto, invalido = f.cartao_info()
        if texto and (cur := f.ponto_cursor()) is not None:
            self._pintar_cartao(pt, texto, cur, invalido)

    def _pintar_cartao(self, pt, texto, cur, invalido=False):
        cx, cy = self.mundo_para_tela(*cur)
        r = QRectF(cx + 14, cy + 12, pt.fontMetrics().horizontalAdvance(texto) + 12, 20.0)
        pt.setPen(QPen(QColor(COR_CARTAO_INVALIDO if invalido else COR_VISTA), 1.0))
        pt.setBrush(QColor("#FFFFFF"))
        pt.drawRoundedRect(r, 3.0, 3.0)
        pt.setPen(QPen(QColor(COR_CARTAO_INVALIDO if invalido else COR_CORTE), 1.0))
        pt.drawText(r, Qt.AlignmentFlag.AlignCenter, texto)
        pt.setBrush(Qt.BrushStyle.NoBrush)

    def _pintar_rotulos(self, pt):
        """Numero da medida ao lado do meio do trecho (C11b): caixa clara para ler sobre o desenho."""
        f = self._ferramenta()
        rotulos = None if f is None else getattr(f, "rotulos", None)
        if rotulos is None:
            return
        fm = pt.fontMetrics()
        for texto, ponto in rotulos():
            cx, cy = self.mundo_para_tela(*ponto)
            largura = fm.horizontalAdvance(texto) + 10.0
            r = QRectF(cx - largura / 2, cy - ALTURA_ROTULO - 6.0, largura, ALTURA_ROTULO)
            if not r.intersects(QRectF(self.rect())):
                continue
            pt.setPen(QPen(QColor(COR_VISTA), 1.0))
            pt.setBrush(QColor("#FFFFFF"))
            pt.drawRoundedRect(r, 3.0, 3.0)
            pt.setPen(QPen(QColor(COR_CORTE), 1.0))
            pt.drawText(r, Qt.AlignmentFlag.AlignCenter, texto)
        pt.setBrush(Qt.BrushStyle.NoBrush)

    def _cotas_atuais(self):
        if self._ferramenta() is not None or len(self._sel) != 1 or self._mv is not None or self._prover_cotas is None:
            return ()
        guid = self._sel[0]
        if self._cotas_cache is not None and self._cotas_cache[0] == guid and self._cotas_cache[1] == self._esc:
            return self._cotas_cache[2]
        cotas = tuple(self._prover_cotas(guid))
        self._cotas_cache = (guid, self._esc, cotas)
        return cotas

    def alcas(self) -> list:
        """Alças da única parede selecionada (ou os vértices do único desenho), sem ferramenta nem arrasto; some se
        a peça fica pequena demais na tela."""
        if self._ferramenta() is not None or self._mv is not None:
            return []
        if len(self._sel_des) == 1:
            guid = self._sel_des[0]
            d = next((d for d in self._desenhos if d.guid == guid), None)
            if d is None:
                return []
            x0, y0, x1, y1 = self._indice_des().caixa_de(guid)
            return list(d.pontos) if math.hypot(x1 - x0, y1 - y0) >= 4 * LADO_ALCA * self._mpp else []
        if len(self._sel) != 1 or self._prover_alcas is None:
            return []
        guid = self._sel[0]
        if guid in self._esc:
            return []
        if self._alcas_cache is None or self._alcas_cache[0] != guid:
            if (achou := self._prover_alcas(guid)) is None:  # ocupado: não guarda
                return []
            self._alcas_cache = (guid, tuple(achou))
        pts = self._alcas_cache[1]
        return list(pts) if pts and math.dist(pts[0], pts[1]) >= 4 * LADO_ALCA * self._mpp else []

    def rects_alcas(self) -> list:
        """Alças em px (para pintar e para a mini-barra desviar)."""
        meio = LADO_ALCA / 2
        return [QRectF(x - meio, y - meio, LADO_ALCA, LADO_ALCA).toAlignedRect()
                for x, y in (self.mundo_para_tela(*p) for p in self.alcas())]

    def _hit_alca(self, pos):
        perto = []  # vértices juntos: vale o mais perto do cursor
        for i, p in enumerate(self.alcas()):
            x, y = self.mundo_para_tela(*p)
            if max(abs(pos.x() - x), abs(pos.y() - y)) <= LADO_ALCA / 2 + 2:
                perto.append((math.hypot(pos.x() - x, pos.y() - y), i))
        return min(perto)[1] if perto else None

    def _rect_cota(self, cota, fm):
        sx0, sy0 = self.mundo_para_tela(*cota.p0)
        sx1, sy1 = self.mundo_para_tela(*cota.p1)
        mx, my = (sx0 + sx1) / 2.0, (sy0 + sy1) / 2.0
        texto = unidades.formatar(cota.valor_m, self._simbolo_cota)
        w = max(48.0, fm.horizontalAdvance(texto) + 12.0)
        h = 20.0
        return QRectF(mx - w / 2.0, my - h / 2.0, w, h), texto

    def rects_cotas(self) -> list:
        """Caixas das cotas temporarias em px (para a mini-barra desviar)."""
        fm = self.fontMetrics()
        return [self._rect_cota(c, fm)[0].toAlignedRect() for c in self._cotas_atuais()]

    def _pintar_cotas_temporarias(self, pt):
        self._rects_cotas = []
        cotas = self._cotas_atuais()
        if not cotas:
            return
        fm = pt.fontMetrics()
        pen_cota = QPen(QColor(COR_COTA_TEMP), 1.0)
        pen_ext = QPen(QColor(COR_COTA_TEMP), 0.75, Qt.DashLine)
        for cota in cotas:
            p0 = QPointF(*self.mundo_para_tela(*cota.p0))
            p1 = QPointF(*self.mundo_para_tela(*cota.p1))
            a0 = QPointF(*self.mundo_para_tela(*cota.anc0))
            a1 = QPointF(*self.mundo_para_tela(*cota.anc1))
            pt.setPen(pen_ext)
            if (p0 - a0).manhattanLength() > 1.0:
                pt.drawLine(a0, p0)
            if (p1 - a1).manhattanLength() > 1.0:
                pt.drawLine(a1, p1)
            pt.setPen(pen_cota)
            pt.drawLine(p0, p1)
            for q in (p0, p1):
                pt.drawLine(QPointF(q.x() - 3.0, q.y() + 3.0), QPointF(q.x() + 3.0, q.y() - 3.0))
            rect, texto = self._rect_cota(cota, fm)
            pt.setBrush(QColor("#FFFFFF"))
            pt.drawRoundedRect(rect, 4.0, 4.0)
            pt.drawText(rect, Qt.AlignmentFlag.AlignCenter, texto)
            self._rects_cotas.append((rect, cota))
        pt.setBrush(Qt.BrushStyle.NoBrush)

    def _hit_cota(self, pos):
        cotas = self._cotas_atuais()
        if not cotas:
            return None
        fm = self.fontMetrics()
        for cota in cotas:
            rect, _texto = self._rect_cota(cota, fm)
            if rect.contains(pos):
                return rect, cota
        return None

    def _fechar_editor_cota(self):
        self._cota_em_edicao = None
        if self._ed_cota is not None:
            self._ed_cota.hide()

    def _abrir_editor_cota(self, rect: QRectF, cota):
        if self._ed_cota is None:
            ed = QLineEdit(self)
            ed.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ed.installEventFilter(self)
            ed.returnPressed.connect(self._confirmar_editor_cota)
            self._ed_cota = ed
        self._cota_em_edicao = cota
        ed = self._ed_cota
        from openbim_app.planta2d.cotas_temp import estilo_editor  # tardio: cotas_temp puxa a geometria
        ed.setStyleSheet(estilo_editor(COR_COTA_TEMP, COR_REALCE))
        val_u = cota.valor_m / unidades.metros_por(self._simbolo_cota)
        ed.setText(unidades.numero(val_u, self._simbolo_cota))
        w_ed = max(rect.width() + 24.0, 88.0)
        cx, cy, h_ed = rect.center().x(), rect.center().y(), rect.height() + 4.0
        ed.setGeometry(QRectF(cx - w_ed / 2.0, cy - h_ed / 2.0, w_ed, h_ed).toRect())
        ed.show()
        ed.selectAll()
        ed.setFocus()

    def _confirmar_editor_cota(self):
        cota = self._cota_em_edicao
        if cota is None or self._ed_cota is None:
            return
        try:
            val_m = unidades.ler_comprimento(self._ed_cota.text(), self._simbolo_cota) * unidades.metros_por(self._simbolo_cota)
        except ValueError:
            val_m = float("nan")
        min_ok = val_m >= 0.0 if cota.chave.startswith("esquadria_") else val_m > 0.0
        if not math.isfinite(val_m) or not min_ok:
            from openbim_app.planta2d.cotas_temp import estilo_editor
            self._ed_cota.setStyleSheet(estilo_editor("#C92A2A", "#C92A2A", fundo="#FFF5F5"))
            return
        self._fechar_editor_cota()
        self.setFocus()
        self.cota_editada.emit(cota.guid, cota.chave, float(val_m), cota.extra)

    def eventFilter(self, obj, ev):
        if obj is self._ed_cota and ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape:
            self._fechar_editor_cota()
            self.setFocus()
            return True
        return super().eventFilter(obj, ev)

    @staticmethod
    def _pintar_snap(pt, tipo, px, py):
        cor = QColor(COR_CARTAO_INVALIDO if tipo == "bloqueado" else COR_SNAP)
        pt.setPen(QPen(cor, 1.5))
        d = 5.0
        if tipo == "intersecao" or tipo == "bloqueado":
            pt.drawLine(QPointF(px - d, py - d), QPointF(px + d, py + d))
            pt.drawLine(QPointF(px - d, py + d), QPointF(px + d, py - d))
        elif tipo == "meio":
            pt.drawPolygon([QPointF(px, py - d - 1), QPointF(px - d, py + d), QPointF(px + d, py + d)])
        elif tipo == "perpendicular":
            pt.drawLine(QPointF(px - d, py - d), QPointF(px - d, py + d))
            pt.drawLine(QPointF(px - d, py + d), QPointF(px + d, py + d))
        elif tipo == "alinhamento":
            pt.drawLine(QPointF(px - d, py), QPointF(px + d, py))
            pt.drawLine(QPointF(px, py - d), QPointF(px, py + d))
        elif tipo == "centro":
            pt.drawEllipse(QPointF(px, py), d, d)
        elif tipo == "paralelo":
            pt.drawLine(QPointF(px - d, py + d - 1.5), QPointF(px + d - 2.5, py - d))
            pt.drawLine(QPointF(px - d + 2.5, py + d), QPointF(px + d, py - d + 1.5))
        else:
            pt.drawRect(QRectF(px - d, py - d, 2 * d, 2 * d))

    # --- entrada ---
    def _hover(self, px, py):
        x, y = self.tela_para_mundo(px, py)
        self._ciclo.atualizar(self.camada, x, y, self._mpp, self._esc, self._indice_des())
        c = self._corte_em(QPointF(px, py))
        if (gid := None if c is None else c.gid) != self._corte_pre:
            self._corte_pre = gid
            self.setCursor(Qt.CursorShape.PointingHandCursor) if gid else self.unsetCursor()
            self.update()
        self.definir_preselecao(None if gid else self._ciclo.atual)
        return x, y

    def _snap(self, x, y):
        """Ponto do snap sob o cursor (prioridade do C3), senao o proprio ponto."""
        cands = snaps2d.candidatos(self.pecas_snap(), (x, y), self._mpp, None, set(self._esc), ativos=self._snaps_ativos)
        return tuple(cands[0].ponto) if cands else (float(x), float(y))

    def _delta_mover(self, x, y, shift):
        """Translacao do fantasma: destino com snap; Shift trava na horizontal/vertical do ponto base."""
        base = self._mv["base"]
        dx, dy = self._snap(x, y)
        if shift:
            dx, dy = (dx, base[1]) if abs(x - base[0]) >= abs(y - base[1]) else (base[0], dy)
        elif self.corte and (dx, dy) == (x, y):  # ponto de snap manda; o desvio e o do cursor, nao o do ima no aperto
            a = self._mv["bruto"]
            return self.reto(dx - base[0], dy - base[1], x - a[0], y - a[1])
        return (dx - base[0], dy - base[1])

    def reto(self, dx, dy, cx=None, cy=None):
        """Zera o eixo em que o cursor (cx, cy; por omissao o proprio vetor) quase nao andou."""
        cx, cy = (dx, dy) if cx is None else (cx, cy)
        limite = RETO_PX * self._mpp + 1e-9
        if abs(cx) >= abs(cy):
            return (dx, 0.0 if abs(cy) <= limite else dy)
        return (0.0 if abs(cx) <= limite else dx, dy)

    def wheelEvent(self, ev):
        d = ev.angleDelta().y()
        if d:
            self.aplicar_zoom(FATOR_ZOOM ** (d / 120.0), ev.position())

    def event(self, ev):
        if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape and self._mv is not None:
            self._mv = self._press = None  # Esc cancela o arrasto: nada grava e o fantasma some
            self.update()
            return True
        if ev.type() in (QEvent.ShortcutOverride, QEvent.KeyPress) and ev.key() == Qt.Key_Escape \
                and self.edicao_corte.gid is not None and self._ferramenta_mouse() is None:
            if ev.type() == QEvent.KeyPress and not self.edicao_corte.cancelar():
                self.edicao_corte.marcar(None)
            ev.accept()
            return True
        if ev.type() == QEvent.KeyPress and not ev.isAutoRepeat():
            f = self._ferramenta()
            if f is not None and hasattr(f, "tecla") and f.tecla(ev.key(), ev.text(), ev.modifiers()):
                return True
        # Tab/Shift+Tab ciclam candidatos e nao trocam o foco; Ctrl+Tab e da janela
        if ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Tab, Qt.Key_Backtab) and not ev.modifiers() & Qt.ControlModifier:
            (self._ciclo.proximo if ev.key() == Qt.Key_Tab else self._ciclo.anterior)()
            self.definir_preselecao(self._ciclo.atual)
            return True
        return super().event(ev)

    def mousePressEvent(self, ev):
        pos = ev.position()
        if ev.button() == Qt.MiddleButton:
            self._pan = pos
        elif ev.button() == Qt.LeftButton:
            if (i := self._hit_alca(pos)) is not None and not ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self._fechar_editor_cota()
                self.setFocus()
                self.alca_pedida.emit((self._sel_des or self._sel)[0], i, *self.tela_para_mundo(pos.x(), pos.y()))
                return
            if (f := self._ferramenta_mouse()) is not None:
                self._fechar_editor_cota()
                self.setFocus()
                x, y = self.tela_para_mundo(pos.x(), pos.y())
                f.mouse_clicar(x, y, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                return
            if (hit := self._hit_cota(pos)) is not None:
                self._abrir_editor_cota(hit[0], hit[1])
                return
            self._fechar_editor_cota()
            self.setFocus()
            self._hover(pos.x(), pos.y())
            if self.edicao_corte.apertar(pos):
                return  # aperto no corte: não seleciona, não arrasta a peça de baixo (B7)
            cand, ctrl = self._ciclo.atual, bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
            # desenho marcado sob o cursor move mesmo com piso ou parede por cima dele (PO, 24/12)
            des = not ctrl and any(c.guid in self._sel_des for c in self._ciclo.candidatos)
            if des or (cand is not None and cand in self._sel and not ctrl):  # ja selecionado: o arrasto move (C10b)
                x, y = self.tela_para_mundo(pos.x(), pos.y())
                self._mv = {"base": self._snap(x, y), "bruto": (x, y), "delta": (0.0, 0.0), "ativo": False, "des": des}
            # caixa: no vazio ou por dentro de area de desenho nao marcada (PO, 24/12)
            dentro = self._ciclo.dentro  # com peca embaixo da area tambem; borda de outro desenho nao abre
            abre = self._mv is None and (cand is None or bool(dentro) and (cand in dentro or cand not in self._indice_des().por))
            self._press = (pos, ctrl, cand, abre)

    def mouseDoubleClickEvent(self, ev):
        f = self._ferramenta_mouse() if ev.button() == Qt.LeftButton else None
        if f is None:
            if self.edicao_corte.alca_em(ev.position()):
                return  # o primeiro aperto já valeu
            if ev.button() == Qt.LeftButton and (c := self._corte_em(ev.position())) is not None:
                return self.corte_pedido.emit(c.gid)  # sem super(): ele repetiria o aperto
            return super().mouseDoubleClickEvent(ev)
        x, y = self.tela_para_mundo(ev.position().x(), ev.position().y())
        f.mouse_duplo(x, y, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._pan is not None:
            self.arrastar(pos.x() - self._pan.x(), pos.y() - self._pan.y())
            self._pan = pos
            return
        if (f := self._ferramenta_mouse()) is not None:
            x, y = self.tela_para_mundo(pos.x(), pos.y())
            self._soltar_corte()
            f.mouse_mover(x, y, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            self.cursor_movido.emit(x, y)
            return
        x, y = self._hover(pos.x(), pos.y())
        self.cursor_movido.emit(x, y)
        if self.edicao_corte.mover(pos, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)):
            return
        if not self._press:
            return
        p0, abre_caixa = self._press[0], self._press[3]
        longe = math.hypot(pos.x() - p0.x(), pos.y() - p0.y()) > LIMITE_ARRASTO_PX
        if self._mv is not None:  # arrasto de mover iniciado no aperto
            if longe:
                self._mv["ativo"] = True
                self._mv["delta"] = self._delta_mover(x, y, bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                self._mv["cursor"] = (x, y)
                self.update()
            return
        if abre_caixa and (self._caixa or longe):  # no vazio continua a caixa de selecao (C6)
            self._caixa = (p0.x(), p0.y(), pos.x(), pos.y())
            self.update()

    def focusOutEvent(self, ev):
        # release perdido (alt-tab, popup): sem isto o arrasto do meio fica preso
        self._pan = self._press = self._caixa = self._mv = None
        self.edicao_corte.cancelar()
        if hasattr(f := self._ferramenta_mouse(), "mouse_soltar"):  # alça armada: sem foco, não grava no próximo clique
            f.parar()
        self.update()
        super().focusOutEvent(ev)

    def contextMenuEvent(self, ev):
        if self._ferramenta_mouse() is None and (c := self._corte_em(ev.pos())) is not None:
            return self.menu_corte_pedido.emit(c.gid, ev.globalPos(), *self.tela_para_mundo(ev.pos().x(), ev.pos().y()))
        self.menu_contexto_pedido.emit(ev.globalPos(), tuple(self._sel))

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MiddleButton:
            self._pan = None
        elif ev.button() == Qt.LeftButton and (f := self._ferramenta_mouse()) is not None:
            self._press = None
            if hasattr(f, "mouse_soltar"):
                p = ev.position()
                f.mouse_soltar(*self.tela_para_mundo(p.x(), p.y()), bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        elif ev.button() == Qt.LeftButton and self.edicao_corte.soltar():
            return
        elif ev.button() == Qt.LeftButton and self._press:
            mv, self._mv = self._mv, None
            (p0, ctrl, cand, abre_caixa), self._press, self._caixa = self._press, None, None
            self._cx_blocos = self._cx_pintado = None
            pos = ev.position()
            if mv is not None and mv["ativo"]:  # soltar grava UM passo pela mesma via do MM; a selecao nao muda
                dx, dy = mv["delta"]
                self.update()
                if math.hypot(dx, dy) > 0:
                    self.mover_pedido.emit(tuple(self._sel_des if mv["des"] else self._sel), (dx, dy))
                return
            sel, des = self._sel, self._sel_des  # pecas e desenhos nunca juntos (PO, 23/12)
            if not self._arrastou(p0.x(), p0.y(), pos.x(), pos.y()):
                if cand is None:
                    if not ctrl:
                        sel = des = ()
                elif cand in self._indice_des().por:
                    sel, des = (), selecao2d.clique(des, cand, ctrl)
                else:
                    sel, des = selecao2d.clique(sel, cand, ctrl), ()
            elif abre_caixa:
                pecas, novos = self._na_caixa(p0.x(), p0.y(), pos.x(), pos.y())
                if pecas:
                    sel, des = tuple(dict.fromkeys((*sel, *pecas))) if ctrl else pecas, ()
                elif novos or not ctrl:
                    sel, des = (), tuple(dict.fromkeys((*des, *novos))) if ctrl else novos
            else:
                self.update()
                return  # arrasto comecado em peca nao selecionada nao move (C6)
            mudou, self._sel, self._sel_des = des != self._sel_des, sel, des
            self.selecao_pedida.emit(self._sel)
            if mudou:
                self.desenhos_mudaram.emit()
            self.update()
