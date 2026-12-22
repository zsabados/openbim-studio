# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pintura em lote da planta (F2-DESEMP C1). Bloco = (tipo, guid, linhas_mundo (n, 4), cor, largura, tracejado,
opacidade, camada). Só blocos vizinhos de mesmo estilo se juntam: a ordem de pintura não muda."""
from __future__ import annotations

import numpy as np
import shiboken6
from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtGui import QColor, QPen

_LOTE = 8192
_MARGEM_PX = 4.0  # caneta e antialias: linha toda além disto não toca a janela
# QLineF/QPointF fixos sobre arrays numpy: nenhum objeto novo por linha. Só a thread da tela pinta.
_buf = np.zeros((_LOTE, 4))
_bufp = np.zeros((_LOTE, 2))  # outro endereço: o shiboken guarda um objeto por endereço
_linhas = [shiboken6.wrapInstance(_buf.ctypes.data + 32 * i, QLineF) for i in range(_LOTE)]
_pontos = [shiboken6.wrapInstance(_bufp.ctypes.data + 16 * i, QPointF) for i in range(_LOTE)]


def montar(blocos):
    """(linhas (N, 4) em metros, trechos [inicio, fim, (cor, largura, tracejado, opacidade, ponto)])."""
    arrays, trechos, n = [], [], 0
    for tipo, _g, a, cor, largura, tracejado, opacidade, _camada in blocos:
        if not len(a):
            continue
        cortes, pontos = [0, len(a)], None
        if tipo == "hachura":  # hachura de pontos: segmento de comprimento zero vira ponto redondo
            pontos = (a[:, 0] == a[:, 2]) & (a[:, 1] == a[:, 3])
            cortes[1:1] = (np.flatnonzero(pontos[1:] != pontos[:-1]) + 1).tolist()
        for i, f in zip(cortes, cortes[1:]):
            ponto = pontos is not None and bool(pontos[i])
            estilo = (cor, max(largura, 1.5) if ponto else largura, tracejado, opacidade, ponto)
            if trechos and trechos[-1][2] == estilo:
                trechos[-1][1] = n + f
            else:
                trechos.append([n + i, n + f, estilo])
        arrays.append(a)
        n += len(a)
    return (np.concatenate(arrays) if arrays else np.zeros((0, 4))), trechos


def pintar(pt, montado, largura_px, altura_px, centro, mpp):
    a, trechos = montado
    if not len(a):
        return
    s = np.empty_like(a)  # mesma conta de mundo_para_tela, em bloco
    s[:, 0::2] = largura_px / 2 + (a[:, 0::2] - centro[0]) / mpp
    s[:, 1::2] = altura_px / 2 - (a[:, 1::2] - centro[1]) / mpp
    x0, y0, x1, y1 = s.T
    m = _MARGEM_PX
    dentro = np.flatnonzero(((x0 >= -m) | (x1 >= -m)) & ((x0 <= largura_px + m) | (x1 <= largura_px + m))
                            & ((y0 >= -m) | (y1 >= -m)) & ((y0 <= altura_px + m) | (y1 <= altura_px + m)))
    s = s[dentro]  # descarta a linha inteira, nunca recorta (o tracejado não muda de fase)
    faixas = np.searchsorted(dentro, [t[:2] for t in trechos]).tolist()
    for (ini, fim), (_i, _f, (cor, larg, tracejado, opacidade, ponto)) in zip(faixas, trechos):
        if ini == fim:
            continue
        pt.setOpacity(opacidade)
        pt.setPen(QPen(QColor(cor), larg, Qt.DashLine if tracejado else Qt.SolidLine,
                       Qt.RoundCap if ponto else Qt.SquareCap))
        destino, colunas = (_bufp, 2) if ponto else (_buf, 4)
        for i in range(ini, fim, _LOTE):
            k = min(_LOTE, fim - i)
            destino[:k] = s[i:i + k, :colunas]
            if ponto:  # um a um: drawPoints junta pontos sobrepostos num caminho só e o antialias muda
                for p in _pontos[:k]:
                    pt.drawPoint(p)
            else:
                pt.drawLines(_linhas if k == _LOTE else _linhas[:k])
    pt.setOpacity(1.0)
