# SPDX-License-Identifier: AGPL-3.0-or-later
"""Modulo puro de medicao no viewport (sem Qt): estado, calculo, formatacao e geometria de apoio."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np

from openbim_app import unidades
from openbim_app.propriedades_modelo import _formatar_valor

OCIOSO = "OCIOSO"
UM_PONTO = "UM_PONTO"
CONCLUIDA = "CONCLUIDA"
CAMINHO = "CAMINHO"
CAMINHO_CONCLUIDO = "CAMINHO_CONCLUIDO"

MODOS_VALIDOS = ("dois_pontos", "soma")
LIMIAR_PONTO_REPETIDO_M = 1e-6
MAX_SEGMENTOS = 1024

COR_COMANDO = np.array([0x0D, 0x99, 0xFF], dtype=float) / 255.0
CORES_EIXO = {
    0: np.array([0.90, 0.20, 0.20], dtype=float),
    1: np.array([0.20, 0.80, 0.20], dtype=float),
    2: np.array([0.20, 0.45, 0.95], dtype=float),
}

_SIMBOLOS_METRICOS = frozenset({"mm", "cm", "dm", "m", "km"})


@dataclass(frozen=True)
class ResultadoMedicao:
    """Resultado calculado de uma medicao em dois pontos ou em soma de trechos."""

    modo: str
    distancia: float
    delta: tuple[float, float, float]
    total: float
    trecho: float
    n_pontos: int


def _para_ponto3(ponto: Sequence[float]) -> tuple[float, float, float]:
    return (float(ponto[0]), float(ponto[1]), float(ponto[2]))


def _distancia(p1: tuple[float, float, float], p2: tuple[float, float, float]) -> float:
    return math.sqrt((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2 + (p2[2] - p1[2]) ** 2)


def _mesmo_ponto(p1: tuple[float, float, float], p2: tuple[float, float, float]) -> bool:
    return _distancia(p1, p2) < LIMIAR_PONTO_REPETIDO_M


class Medicao:
    """Maquina de estados da ferramenta de medicao (dois pontos ou soma)."""

    def __init__(self, modo: str = "dois_pontos") -> None:
        if modo not in MODOS_VALIDOS:
            raise ValueError(f"Modo de medicao invalido: {modo!r}")
        self.modo: str = modo
        self.estado: str = OCIOSO
        self.pontos: list[tuple[float, float, float]] = []

    def definir_modo(self, modo: str) -> None:
        """Altera o modo de medicao e limpa a medida atual se o modo mudar."""
        if modo not in MODOS_VALIDOS:
            raise ValueError(f"Modo de medicao invalido: {modo!r}")
        if modo != self.modo:
            self.modo = modo
            self.pontos = []
            self.estado = OCIOSO

    def clicar(self, ponto: Sequence[float]) -> bool:
        """Processa clique em ponto 3D; retorna False se o ponto for ignorado."""
        pt = _para_ponto3(ponto)
        if self.estado == OCIOSO:
            self.pontos = [pt]
            self.estado = UM_PONTO if self.modo == "dois_pontos" else CAMINHO
            return True
        if self.estado == UM_PONTO:
            if _mesmo_ponto(self.pontos[-1], pt):
                return False
            self.pontos.append(pt)
            self.estado = CONCLUIDA
            return True
        if self.estado == CONCLUIDA:
            self.pontos = [pt]
            self.estado = UM_PONTO
            return True
        if self.estado == CAMINHO:
            if len(self.pontos) >= MAX_SEGMENTOS or _mesmo_ponto(self.pontos[-1], pt):
                return False
            self.pontos.append(pt)
            return True
        # CAMINHO_CONCLUIDO: limpa e inicia novo caminho
        self.pontos = [pt]
        self.estado = CAMINHO
        return True

    def duplo_clique(self, ponto: Sequence[float]) -> bool:
        """Processa duplo clique: no modo soma conclui caminho com 2+ pontos."""
        if self.estado == OCIOSO:
            return self.clicar(ponto)
        if self.estado == CAMINHO and len(self.pontos) >= 2:
            self.estado = CAMINHO_CONCLUIDO
            return True
        return False

    def enter(self) -> bool:
        """Conclui o caminho no modo soma quando ha 2 ou mais pontos."""
        if self.estado == CAMINHO and len(self.pontos) >= 2:
            self.estado = CAMINHO_CONCLUIDO
            return True
        return False

    def esc(self) -> bool:
        """Limpa a medida em curso; retorna True apenas se ja estava OCIOSO."""
        if self.estado == OCIOSO:
            return True
        self.pontos = []
        self.estado = OCIOSO
        return False


def resultado(
    pontos: Sequence[Sequence[float]],
    ponto_em_curso: Sequence[float] | None = None,
    modo: str = "dois_pontos",
) -> ResultadoMedicao | None:
    """Calcula distancia, delta e totais a partir dos pontos e eventual previa."""
    if modo not in MODOS_VALIDOS:
        raise ValueError(f"Modo de medicao invalido: {modo!r}")
    pts = [_para_ponto3(p) for p in pontos]
    if ponto_em_curso is not None and len(pts) >= 1:
        if modo == "dois_pontos" and len(pts) == 1:
            pts.append(_para_ponto3(ponto_em_curso))
        elif modo == "soma":
            pts.append(_para_ponto3(ponto_em_curso))

    if len(pts) < 2:
        return None

    if modo == "dois_pontos":
        p1, p2 = pts[0], pts[1]
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        dz = p2[2] - p1[2]
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        return ResultadoMedicao(
            modo=modo,
            distancia=dist,
            delta=(dx, dy, dz),
            total=dist,
            trecho=dist,
            n_pontos=2,
        )

    total = 0.0
    trecho = 0.0
    dx = dy = dz = 0.0
    for i in range(len(pts) - 1):
        p1, p2 = pts[i], pts[i + 1]
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        dz = p2[2] - p1[2]
        trecho = math.sqrt(dx * dx + dy * dy + dz * dz)
        total += trecho

    return ResultadoMedicao(
        modo=modo,
        distancia=total,
        delta=(dx, dy, dz),
        total=total,
        trecho=trecho,
        n_pontos=len(pts),
    )


def _resolver_unidade(simbolo: str | None, metros_por_unidade: float | None) -> tuple[str, float]:
    if (
        not isinstance(simbolo, str)
        or simbolo not in _SIMBOLOS_METRICOS
        or metros_por_unidade is None
        or not isinstance(metros_por_unidade, (int, float))
        or not math.isfinite(metros_por_unidade)
        or metros_por_unidade <= 0.0
    ):
        return ("m", 1.0)
    return (simbolo, float(metros_por_unidade))


def _formatar_numero(
    metros: float, simbolo: str | None, metros_por_unidade: float | None, casas: int | None = None
) -> tuple[str, str]:
    simb, mpu = _resolver_unidade(simbolo, metros_por_unidade)
    casas = casas if type(casas) is int and 0 <= casas <= 6 else None
    if casas is not None:
        return (unidades.numero(float(metros) / mpu, simb, casas), simb)
    casas = max(0, round(math.log10(mpu / 0.001)))
    valor = round(float(metros) / mpu, casas)
    if valor == 0.0:
        valor = 0.0
    return (_formatar_valor(valor), simb)


def formatar_comprimento(
    metros: float,
    simbolo: str | None,
    metros_por_unidade: float | None,
    casas: int | None = None,
) -> str:
    """Formata comprimento em metros na unidade metrica do projeto com precisao de 1 mm."""
    numero, simb = _formatar_numero(metros, simbolo, metros_por_unidade, casas)
    return f"{numero} {simb}"


def texto_barra(
    res: ResultadoMedicao | None,
    simbolo: str | None,
    metros_por_unidade: float | None,
    casas: int | None = None,
) -> str:
    """Monta texto da barra de estado para o resultado da medicao."""
    if res is None:
        return ""
    if res.modo == "soma":
        total_txt = formatar_comprimento(res.total, simbolo, metros_por_unidade, casas)
        trecho_txt = formatar_comprimento(res.trecho, simbolo, metros_por_unidade, casas)
        return f"Total {total_txt}  Trecho {trecho_txt}  ({res.n_pontos} pontos)"

    dist_txt = formatar_comprimento(res.distancia, simbolo, metros_por_unidade, casas)
    dx_txt, _ = _formatar_numero(res.delta[0], simbolo, metros_por_unidade, casas)
    dy_txt, _ = _formatar_numero(res.delta[1], simbolo, metros_por_unidade, casas)
    dz_txt, _ = _formatar_numero(res.delta[2], simbolo, metros_por_unidade, casas)
    return f"Distância {dist_txt}  ΔX {dx_txt}  ΔY {dy_txt}  ΔZ {dz_txt}"


def linhas(
    pontos: Sequence[Sequence[float]],
    ponto_em_curso: Sequence[float] | None,
    eixo_travado: int | None,
) -> tuple[np.ndarray, np.ndarray]:
    """Gera segmentos (N, 2, 3) e cores (N, 3) para o overlay da medicao."""
    pts = [_para_ponto3(p) for p in pontos]
    if not pts:
        return np.empty((0, 2, 3), dtype=float), np.empty((0, 3), dtype=float)

    segs: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
    cores: list[np.ndarray] = []

    max_fixos = MAX_SEGMENTOS - (1 if ponto_em_curso is not None else 0)
    for i in range(min(len(pts) - 1, max_fixos)):
        segs.append((pts[i], pts[i + 1]))
        cores.append(COR_COMANDO)

    if ponto_em_curso is not None and len(segs) < MAX_SEGMENTOS:
        segs.append((pts[-1], _para_ponto3(ponto_em_curso)))
        cor_previa = CORES_EIXO.get(eixo_travado, COR_COMANDO) if eixo_travado is not None else COR_COMANDO
        cores.append(cor_previa)

    if not segs:
        return np.empty((0, 2, 3), dtype=float), np.empty((0, 3), dtype=float)

    return np.asarray(segs, dtype=float), np.asarray(cores, dtype=float)


def _base_plano(direcao: Sequence[float]) -> tuple[np.ndarray, np.ndarray]:
    d = np.asarray(direcao, dtype=float)
    norma = float(np.linalg.norm(d))
    if norma <= 1e-12:
        d = np.array([0.0, 0.0, 1.0], dtype=float)
    else:
        d = d / norma
    ref = np.array([1.0, 0.0, 0.0], dtype=float) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0], dtype=float)
    u = np.cross(ref, d)
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    v /= np.linalg.norm(v)
    return u, v


def _poligono_fechado(vertices_2d: list[tuple[float, float]]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    n = len(vertices_2d)
    return [(vertices_2d[i], vertices_2d[(i + 1) % n]) for i in range(n)]


def marcador(
    tipo: str,
    ponto: Sequence[float],
    tamanho_m: float,
    direcao: Sequence[float] = (0.0, 0.0, 1.0),
) -> tuple[np.ndarray, np.ndarray]:
    """Gera segmentos (N, 2, 3) e cores (N, 3) do marcador no plano perpendicular a direcao."""
    r = 0.5 * float(tamanho_m)
    if tipo == "quadrado":
        segs_2d = _poligono_fechado([(-r, -r), (r, -r), (r, r), (-r, r)])
    elif tipo == "losango":
        segs_2d = _poligono_fechado([(r, 0.0), (0.0, r), (-r, 0.0), (0.0, -r)])
    elif tipo == "x":
        segs_2d = [((-r, -r), (r, r)), ((-r, r), (r, -r))]
    elif tipo == "cruz":
        segs_2d = [((-r, 0.0), (r, 0.0)), ((0.0, -r), (0.0, r))]
    elif tipo == "triangulo":
        angulos = [math.pi / 2.0 + i * (2.0 * math.pi / 3.0) for i in range(3)]
        segs_2d = _poligono_fechado([(r * math.cos(a), r * math.sin(a)) for a in angulos])
    elif tipo == "circulo":
        angulos = [i * (2.0 * math.pi / 12.0) for i in range(12)]
        segs_2d = _poligono_fechado([(r * math.cos(a), r * math.sin(a)) for a in angulos])
    else:
        raise ValueError(f"Tipo de marcador invalido: {tipo!r}")

    centro = np.asarray(ponto, dtype=float)
    u, v = _base_plano(direcao)
    segs_3d = np.empty((len(segs_2d), 2, 3), dtype=float)
    for i, (a, b) in enumerate(segs_2d):
        segs_3d[i, 0] = centro + a[0] * u + a[1] * v
        segs_3d[i, 1] = centro + b[0] * u + b[1] * v
    cores = np.tile(COR_COMANDO, (len(segs_2d), 1))
    return segs_3d, cores
