# SPDX-License-Identifier: AGPL-3.0-or-later
"""Matemática pura da câmera 3D, sem Qt.

Convenção: Z para cima, ângulos em graus, FOV vertical, projeção OpenGL.
Pixel de tela com origem no canto superior esquerdo e y para baixo.
"""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from typing import Sequence, Tuple

import numpy as np

DIST_MIN = 0.1
DIST_MAX = 10000.0
ELEVACAO_MAX = 89.0
FOV_PADRAO = 45.0
DURACAO_TRANSICAO_MS = 150


def _exigir_finito(*valores: float) -> None:
    """Levanta ValueError se algum valor não for finito."""
    for valor in valores:
        if not math.isfinite(float(valor)):
            raise ValueError("entrada com NaN ou Inf")


def _exigir_caixa_finita(*caixas: np.ndarray) -> None:
    """Levanta ValueError se alguma caixa tiver NaN ou Inf."""
    for caixa in caixas:
        if not np.all(np.isfinite(caixa)):
            raise ValueError("caixa com NaN ou Inf")


def _direcao(azimute: float, elevacao: float) -> np.ndarray:
    az, el = math.radians(azimute), math.radians(elevacao)
    return np.array([
        math.cos(el) * math.cos(az),
        math.cos(el) * math.sin(az),
        math.sin(el),
    ])


@dataclass(frozen=True)
class EstadoCamera:
    """Estado orbital da câmera, imutável."""

    alvo: Tuple[float, float, float]
    distancia: float
    azimute: float
    elevacao: float
    fov: float = FOV_PADRAO
    proporcao: float = 4 / 3

    @property
    def posicao(self) -> np.ndarray:
        """Posição da câmera no mundo."""
        return np.asarray(self.alvo, float) + self.distancia * _direcao(
            self.azimute, self.elevacao
        )

    def eixos(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(direita, cima, frente); frente aponta para o alvo."""
        frente = -_direcao(self.azimute, self.elevacao)
        direita = np.cross(frente, [0.0, 0.0, 1.0])
        direita /= np.linalg.norm(direita)
        cima = np.cross(direita, frente)
        return direita, cima, frente

    def matriz_vista(self) -> np.ndarray:
        """Matriz de vista 4x4 na convenção OpenGL."""
        direita, cima, frente = self.eixos()
        m = np.eye(4)
        m[0, :3], m[1, :3], m[2, :3] = direita, cima, -frente
        m[:3, 3] = -m[:3, :3] @ self.posicao
        return m

    def matriz_projecao(self, perto: float, longe: float) -> np.ndarray:
        """Projeção perspectiva 4x4 com FOV vertical."""
        t = 1.0 / math.tan(math.radians(self.fov) / 2)
        n, f = float(perto), float(longe)
        m = np.zeros((4, 4))
        m[0, 0] = t / self.proporcao
        m[1, 1] = t
        m[2, 2] = (f + n) / (n - f)
        m[2, 3] = 2 * f * n / (n - f)
        m[3, 2] = -1.0
        return m


def orbitar_em_pivo(
    cam: EstadoCamera,
    dx: float,
    dy: float,
    pivo: Sequence[float],
    graus_por_px: float = 0.4,
) -> EstadoCamera:
    """Orbita a câmera em torno de um pivô, preservando o pixel dele."""
    _exigir_finito(dx, dy, graus_por_px)
    pivo = np.asarray(pivo, float)
    _exigir_caixa_finita(pivo)
    d0, c0, f0 = cam.eixos()
    az = (cam.azimute - dx * graus_por_px) % 360.0
    el = float(np.clip(cam.elevacao + dy * graus_por_px, -ELEVACAO_MAX, ELEVACAO_MAX))
    molde = dataclasses.replace(cam, azimute=az, elevacao=el)
    d1, c1, f1 = molde.eixos()
    v = np.asarray(cam.alvo, float) - pivo
    alvo = pivo + (v @ d0) * d1 + (v @ c0) * c1 + (v @ f0) * f1
    return dataclasses.replace(molde, alvo=tuple(float(x) for x in alvo))


def deslocar(cam: EstadoCamera, dx: float, dy: float, altura_px: float) -> EstadoCamera:
    """Desloca o alvo no plano da tela, seguindo o mouse."""
    _exigir_finito(dx, dy, altura_px)
    direita, cima, _ = cam.eixos()
    altura = max(float(altura_px), 1.0)
    por_px = 2.0 * cam.distancia * math.tan(math.radians(cam.fov) / 2) / altura
    alvo = np.asarray(cam.alvo, float) + (-dx * direita + dy * cima) * por_px
    return dataclasses.replace(cam, alvo=tuple(float(x) for x in alvo))


def aproximar_no_ponteiro(
    cam: EstadoCamera,
    passos: float,
    x: float,
    y: float,
    larg_px: float,
    alt_px: float,
) -> EstadoCamera:
    """Aproxima ou afasta mantendo fixo o ponto sob o ponteiro."""
    _exigir_finito(passos, x, y, larg_px, alt_px)
    larg = max(float(larg_px), 1.0)
    alt = max(float(alt_px), 1.0)
    nx = 2.0 * float(x) / larg - 1.0
    ny = 1.0 - 2.0 * float(y) / alt
    direita, cima, _ = cam.eixos()
    tv = math.tan(math.radians(cam.fov) / 2)
    foco = np.asarray(cam.alvo, float) + cam.distancia * (
        nx * tv * cam.proporcao * direita + ny * tv * cima
    )
    passos_lim = max(-200.0, min(200.0, float(passos)))
    nova = float(np.clip(cam.distancia * (0.9 ** passos_lim), DIST_MIN, DIST_MAX))
    fator = nova / cam.distancia
    alvo = foco + fator * (np.asarray(cam.alvo, float) - foco)
    return dataclasses.replace(
        cam, alvo=tuple(float(v) for v in alvo), distancia=nova
    )


def enquadrar_caixa(
    cam: EstadoCamera, cmin: Sequence[float], cmax: Sequence[float]
) -> EstadoCamera:
    """Enquadra a caixa com folga de 5 por cento."""
    cmin = np.asarray(cmin, float)
    cmax = np.asarray(cmax, float)
    _exigir_caixa_finita(cmin, cmax)
    alvo = (cmin + cmax) / 2.0
    az, el = math.radians(cam.azimute), math.radians(cam.elevacao)
    dir_ = np.array([-math.sin(az), math.cos(az), 0.0])
    cima = np.array([
        -math.sin(el) * math.cos(az),
        -math.sin(el) * math.sin(az),
        math.cos(el),
    ])
    para = np.array([
        math.cos(el) * math.cos(az),
        math.cos(el) * math.sin(az),
        math.sin(el),
    ])
    tv = math.tan(math.radians(cam.fov) / 2)
    th = tv * cam.proporcao
    dist = 0.0
    for m in range(8):
        canto = np.array(
            [(cmax if (m >> k) & 1 else cmin)[k] for k in range(3)], float
        )
        o = canto - alvo
        x = float(o @ dir_)
        y = float(o @ cima)
        z = float(o @ para)
        dist = max(dist, max(abs(x) / th, abs(y) / tv) + z)
    dist = float(np.clip(dist * 1.05, DIST_MIN, DIST_MAX))
    return dataclasses.replace(
        cam, alvo=tuple(float(v) for v in alvo), distancia=dist
    )


def interpolar_camera(
    origem: EstadoCamera, destino: EstadoCamera, t: float
) -> EstadoCamera:
    """Interpola com ease-out cúbico e menor arco no azimute."""
    _exigir_finito(t)
    tc = min(1.0, max(0.0, float(t)))
    e = 1.0 - (1.0 - tc) ** 3
    a = np.asarray(origem.alvo, float)
    b = np.asarray(destino.alvo, float)
    alvo = a + e * (b - a)
    delta = ((destino.azimute - origem.azimute + 180.0) % 360.0) - 180.0
    return EstadoCamera(
        alvo=tuple(float(v) for v in alvo),
        distancia=float(np.clip(
            origem.distancia + e * (destino.distancia - origem.distancia),
            DIST_MIN,
            DIST_MAX,
        )),
        azimute=origem.azimute + e * delta,
        elevacao=float(np.clip(
            origem.elevacao + e * (destino.elevacao - origem.elevacao),
            -ELEVACAO_MAX,
            ELEVACAO_MAX,
        )),
        fov=origem.fov + e * (destino.fov - origem.fov),
        proporcao=origem.proporcao + e * (destino.proporcao - origem.proporcao),
    )


@dataclass(frozen=True)
class AnaliseDistantes:
    """Resultado da separação de peças distantes do núcleo."""

    tem_distantes: bool
    caixa_nucleo: Tuple[np.ndarray, np.ndarray]
    caixa_total: Tuple[np.ndarray, np.ndarray]
    indices_distantes: Tuple[int, ...]


def analisar_elementos_distantes(
    caixas_min: np.ndarray, caixas_max: np.ndarray
) -> AnaliseDistantes:
    """Isola peças além de max(10 x raio mediano, 500 m) do centro mediano."""
    mn = np.asarray(caixas_min, float)
    mx = np.asarray(caixas_max, float)
    _exigir_caixa_finita(mn, mx)
    if mn.ndim != 2 or mn.shape != mx.shape:
        raise ValueError("caixas devem ter a mesma forma (n, 3)")
    total_min = mn.min(axis=0)
    total_max = mx.max(axis=0)
    centros = (mn + mx) / 2.0
    centro_mediano = np.median(centros, axis=0)
    distancias = np.linalg.norm(centros - centro_mediano, axis=1)
    raios = np.linalg.norm((mx - mn) / 2.0, axis=1)
    limite = max(10.0 * float(np.median(raios)), 500.0)
    distantes = distancias > limite
    nucleo = ~distantes
    if int(np.count_nonzero(nucleo)) >= 2 and bool(np.any(distantes)):
        indices = tuple(int(i) for i in np.flatnonzero(distantes))
        nucleo_min = mn[nucleo].min(axis=0)
        nucleo_max = mx[nucleo].max(axis=0)
        return AnaliseDistantes(
            True, (nucleo_min, nucleo_max), (total_min, total_max), indices
        )
    return AnaliseDistantes(False, (total_min, total_max), (total_min, total_max), ())
