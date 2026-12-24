# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C4: tipos de linha e de preenchimento do desenho 2D (linha de detalhe e area) e a pintura deles.
Medidas em mm no papel; valores proprios. Chave desconhecida: linha media, ou area so com o contorno."""
import time
from dataclasses import dataclass
from itertools import islice

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF

from openbim_app.planta2d import hachura, leve, lote

COR_TRACO = "#000000"
COR_SOLIDO = "#A6A6A6"
COR_MASCARA = "#FFFFFF"
LARGURA_HACHURA = 0.5  # px


@dataclass(frozen=True)
class Desenho:
    guid: str
    classe: str  # "linha" ou "area"
    pontos: tuple  # ((x, y), ...) em metros da cena; o contorno da area nao repete o 1o ponto
    tipo: str | None  # linha: chave de LINHAS; area: tipo do contorno (None ou "sem" = sem contorno)
    preenchimento: str | None = None  # so area: chave de PREENCHIMENTOS


@dataclass(frozen=True)
class Linha:
    largura_px: float
    traco_mm: tuple = ()  # (traco, vao) no papel; vazio = cheia


LINHAS = {"fina": Linha(0.5), "media": Linha(1.0), "grossa": Linha(2.0), "tracejada": Linha(1.0, (3.0, 1.5))}

# Cor cheia, ou hachuras (padrao, deslocamento em mm ao longo da normal das retas).
PREENCHIMENTOS = {
    "solido": COR_SOLIDO,
    "45": ((hachura.PADROES["generica"], 0.0),),
    **{k: ((hachura.PADROES[k], 0.0),) for k in ("alvenaria", "concreto", "madeira")},
    # solo: retas a 45 graus em grupos de tres
    "solo": tuple((hachura.Padrao("linhas", (45.0,), 5.0, 0.0), d) for d in (0.0, 0.8, 1.6)),
    "isolante": ((hachura.PADROES["isolante"], 0.0),),
    "mascara": COR_MASCARA,
}


def hachura_area(pontos, preenchimento, escala):
    """Segmentos (n, 4) em metros. None: cor cheia, chave desconhecida ou acima do teto (fica so o contorno)."""
    camadas = PREENCHIMENTOS.get(preenchimento)
    if not isinstance(camadas, tuple):
        return None
    anel = np.asarray(pontos, float)
    if sum(leve._estimar_hachura([anel], p, escala) for p, _ in camadas) > leve.MAX_SEGMENTOS_HACHURA:
        return None
    partes = []
    for p, desloc_mm in camadas:
        t = np.radians(p.angulos[0])
        d = np.array([-np.sin(t), np.cos(t)]) * (desloc_mm * escala / 1000.0)
        partes.append(hachura.linhas_hachura([anel - d], p, escala) + np.tile(d, 2))
    return np.concatenate(partes)


def preparar(desenhos, escala, antes=(), orcamento_s=None):
    """Parte cara, uma vez por lista e escala: areas antes de linhas, na ordem recebida (o mais novo por cima).
    antes: saida anterior na mesma escala; area igual nao e recalculada.
    Devolve (saida, pendente). Estourado o orcamento, o resto fica sem hachura (so contorno) e pendente=True:
    quem chama repinta e chama de novo passando a saida em `antes`."""
    fim = None if orcamento_s is None else time.perf_counter() + orcamento_s
    pendente = calculou = False
    feitos = {des: montado for des, montado in antes if montado is not None}
    saida = []
    for des in sorted(desenhos, key=lambda x: x.classe != "area"):
        montado = feitos.get(des)
        if montado is None and des.classe == "area" and calculou and fim is not None and time.perf_counter() > fim:
            pendente = pendente or isinstance(PREENCHIMENTOS.get(des.preenchimento), tuple)
        elif montado is None and des.classe == "area":
            h = hachura_area(des.pontos, des.preenchimento, escala)
            if h is not None:
                calculou = True  # ao menos 1 por chamada: sempre avança, por lenta que seja a máquina
                montado = lote.montar([("hachura", des.guid, h, COR_TRACO, LARGURA_HACHURA, False, 1.0, "leve")])
        saida.append((des, montado))
    return saida, pendente


def _caneta(linha, escala, mpp):
    caneta = QPen(QColor(COR_TRACO), linha.largura_px, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin)
    if linha.traco_mm:
        px = [mm * escala / 1000.0 / mpp for mm in linha.traco_mm]
        if sum(px) >= 3.0:  # muito longe: o tracejado vira borrao, pinta cheia
            caneta.setDashPattern([v / linha.largura_px for v in px])
    return caneta


def pintar(pt, preparado, escala, largura_px, altura_px, centro, mpp):
    pt.save()
    todos = [p for des, _ in preparado for p in des.pontos]
    px = (np.array(todos, float).reshape(-1, 2) - centro) / (mpp, -mpp) + (largura_px / 2, altura_px / 2)
    pontos = iter([QPointF(x, y) for x, y in px.tolist()])
    canetas = {}
    for des, montado in preparado:
        poli = QPolygonF(list(islice(pontos, len(des.pontos))))
        area = des.classe == "area"
        chave = None if area and des.tipo == "sem" else des.tipo
        if area:
            cheio = PREENCHIMENTOS.get(des.preenchimento)
            if isinstance(cheio, str):
                pt.setPen(Qt.NoPen)
                pt.setBrush(QColor(cheio))
                pt.drawPolygon(poli)
            elif montado is not None:
                lote.pintar(pt, montado, largura_px, altura_px, centro, mpp)
            elif chave is None:  # sem hachura e sem contorno a area sumiria
                chave = "fina"
            if chave is None:
                continue
        caneta = canetas.get(chave)
        if caneta is None:
            caneta = canetas[chave] = _caneta(LINHAS.get(chave, LINHAS["media"]), escala, mpp)
        pt.setPen(caneta)
        pt.setBrush(Qt.NoBrush)
        (pt.drawPolygon if area else pt.drawPolyline)(poli)
    pt.restore()
