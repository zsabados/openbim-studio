# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F1-S02-N9b (complemento, B1 da revisao Opus): LARGURA do contorno = ESPESSURA_CONTORNO_PX. Nao editar na
implementacao.

Criterio 5 do cartao: a espessura do contorno vem de `destaque.ESPESSURA_CONTORNO_PX`, sem numero solto. O oraculo
principal (test_f1_s02_n9b_oraculo.py) so exige contorno perto da silhueta; aqui medimos a faixa em pixels da imagem.
Medida: camadas de 1 px a distancia k (Chebyshev) da silhueta da peca sozinha, por fora (dilatacao) ou por dentro
(erosao). Largura = quantas camadas seguidas, a partir da 1a, o contorno cobre (>= 70%); a camada seguinte tem de
estar limpa (<= 30%). Exige largura == ESPESSURA_CONTORNO_PX por fora OU por dentro, em 2 cameras (bordas retas e
inclinadas). Pixel da imagem do quadro (grabFramebuffer = pixel fisico); com QT_SCALE_FACTOR=2 roda igual.
Mutantes: espessura fixa 1 px ou 2 px, ESPESSURA+1, ESPESSURA*2 -> test_largura_do_contorno.
Guarda: pula cedo (sem desenhar) em plataforma offscreen/minimal; com OBIM_TELA_OBRIGATORIA=1 o pulo vira falha.
"""
from __future__ import annotations

import numpy as np
import pytest
from obrigatorio import pular_sem_tela
from PySide6.QtGui import QGuiApplication
from test_f1_s02_n9b_oraculo import (  # noqa: F401  (qapp, _isolamento e tela sao fixtures)
    CAM_SEP,
    CAM_SEP2,
    GA,
    SEPARADAS,
    _contorno,
    _destaque,
    _dilatar,
    _erodir,
    _isolamento,
    _preparar,
    qapp,
    tela,
)

COBRE, LIMPA = 0.70, 0.30


@pytest.fixture
def tela_rapida(qapp, request):
    if QGuiApplication.platformName() in ("offscreen", "minimal"):  # sem QRhi: nao espera 5 s pelo quadro
        pular_sem_tela(f"plataforma {QGuiApplication.platformName()}: espessura precisa de tela (xvfb-run/kwin)")
    return request.getfixturevalue("tela")


def _cobertura_camadas(contorno, so, n):
    """Fracao de cada camada k=1..n coberta pelo contorno: (por fora, por dentro)."""
    fora, dentro = [], []
    for k in range(1, n + 1):
        anel = _dilatar(so, k) & ~_dilatar(so, k - 1)
        miolo = _erodir(so, k - 1) & ~_erodir(so, k)
        fora.append(float(contorno[anel].mean()) if anel.any() else 0.0)
        dentro.append(float(contorno[miolo].mean()) if miolo.any() else 0.0)
    return fora, dentro


def _largura(cob):
    """Camadas seguidas cobertas a partir da 1a; -1 se a camada seguinte nao estiver limpa (faixa borrada)."""
    n = 0
    while n < len(cob) and cob[n] >= COBRE:
        n += 1
    return n if n == len(cob) or cob[n] <= LIMPA else -1


def test_regua_largura():
    so = np.zeros((60, 60), bool)
    so[20:40, 20:40] = True
    for e in (1, 2, 3, 4, 6):
        anel = _dilatar(so, e) & ~so
        fora, dentro = _cobertura_camadas(anel, so, 10)
        assert (_largura(fora), _largura(dentro)) == (e, 0), f"regua mede errado a faixa de {e} px por fora"
        fora, dentro = _cobertura_camadas(so & ~_erodir(so, e), so, 10)
        assert (_largura(fora), _largura(dentro)) == (0, e), f"regua mede errado a faixa de {e} px por dentro"
    meio = _dilatar(so, 3) & ~_dilatar(so, 1)  # faixa que nao encosta na silhueta: nao vale
    assert _largura(_cobertura_camadas(meio, so, 10)[0]) == 0


def test_largura_do_contorno(tela_rapida):
    _, cc, esp = _destaque()
    cams = (CAM_SEP, CAM_SEP2)
    _, so, bases = _preparar(tela_rapida, SEPARADAS, [tuple(SEPARADAS)], cams)
    tela_rapida.w.definir_destaque([GA])
    for k, cam in enumerate(cams):
        contorno = _contorno(bases[k][0], tela_rapida.imagem(cam), cc)
        fora, dentro = _cobertura_camadas(contorno, so[GA][k], 2 * esp + 3)
        medidas = (_largura(fora), _largura(dentro))
        assert esp in medidas, (
            f"camera {k}: contorno com largura (fora, dentro) = {medidas} px, exige ESPESSURA_CONTORNO_PX = {esp}; "
            f"cobertura por camada fora={[round(c, 2) for c in fora]} dentro={[round(c, 2) for c in dentro]}")
