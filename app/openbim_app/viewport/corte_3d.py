"""Matematica pura da caixa e do plano de corte 3D (sem dependencias de Qt)."""

from __future__ import annotations

import math
from typing import Sequence

Ponto3D = tuple[float, float, float]
Raio = tuple[Ponto3D, Ponto3D]
Plano = tuple[float, float, float, float]
Segmento = tuple[Ponto3D, Ponto3D]
CorRGB = tuple[float, float, float]

_COR_ARESTA: CorRGB = (0.75, 0.75, 0.75)
_COR_ALCA_INATIVA: CorRGB = (0.2, 0.7, 1.0)
_COR_ALCA_ATIVA: CorRGB = (1.0, 0.55, 0.1)

_EIXOS_TANGENTES: tuple[tuple[int, int], ...] = (
    (1, 2),  # face 0: xmin
    (1, 2),  # face 1: xmax
    (0, 2),  # face 2: ymin
    (0, 2),  # face 3: ymax
    (0, 1),  # face 4: zmin
    (0, 1),  # face 5: zmax
)


def caixa_inicial(
    mn: Sequence[float],
    mx: Sequence[float],
) -> tuple[Ponto3D, Ponto3D]:
    """Retorna a caixa inicial com folga de ``max(0.01 * diagonal, 0.01)`` em cada lado."""
    dx = float(mx[0]) - float(mn[0])
    dy = float(mx[1]) - float(mn[1])
    dz = float(mx[2]) - float(mn[2])
    diagonal = math.sqrt(dx * dx + dy * dy + dz * dz)
    folga = max(0.01 * diagonal, 0.01)
    novo_mn: Ponto3D = (
        float(mn[0]) - folga,
        float(mn[1]) - folga,
        float(mn[2]) - folga,
    )
    novo_mx: Ponto3D = (
        float(mx[0]) + folga,
        float(mx[1]) + folga,
        float(mx[2]) + folga,
    )
    return novo_mn, novo_mx


def planos_da_caixa(
    mn: Sequence[float],
    mx: Sequence[float],
) -> list[Plano]:
    """Retorna os 6 planos da caixa na ordem ``xmin, xmax, ymin, ymax, zmin, zmax``."""
    return [
        (1.0, 0.0, 0.0, -float(mn[0])),
        (-1.0, 0.0, 0.0, float(mx[0])),
        (0.0, 1.0, 0.0, -float(mn[1])),
        (0.0, -1.0, 0.0, float(mx[1])),
        (0.0, 0.0, 1.0, -float(mn[2])),
        (0.0, 0.0, -1.0, float(mx[2])),
    ]


def _arestas_da_caixa(mn: Ponto3D, mx: Ponto3D) -> list[Segmento]:
    """Gera os 12 segmentos correspondentes as arestas da caixa."""
    x0, y0, z0 = mn
    x1, y1, z1 = mx
    segmentos: list[Segmento] = []
    for y in (y0, y1):
        for z in (z0, z1):
            segmentos.append(((x0, y, z), (x1, y, z)))
    for x in (x0, x1):
        for z in (z0, z1):
            segmentos.append(((x, y0, z), (x, y1, z)))
    for x in (x0, x1):
        for y in (y0, y1):
            segmentos.append(((x, y, z0), (x, y, z1)))
    return segmentos


def _quadrado_da_alca(
    face: int,
    mn: Ponto3D,
    mx: Ponto3D,
) -> list[Segmento]:
    """Gera os 4 segmentos do quadrado da alca centrado na ``face``."""
    eixo = face // 2
    coord = mn[eixo] if face % 2 == 0 else mx[eixo]
    u_eixo, v_eixo = _EIXOS_TANGENTES[face]

    dim_u = mx[u_eixo] - mn[u_eixo]
    dim_v = mx[v_eixo] - mn[v_eixo]
    meio_lado = 0.5 * 0.15 * min(dim_u, dim_v)

    cu = 0.5 * (mn[u_eixo] + mx[u_eixo])
    cv = 0.5 * (mn[v_eixo] + mx[v_eixo])

    cantos_uv = (
        (cu - meio_lado, cv - meio_lado),
        (cu + meio_lado, cv - meio_lado),
        (cu + meio_lado, cv + meio_lado),
        (cu - meio_lado, cv + meio_lado),
    )

    pontos: list[Ponto3D] = []
    for u, v in cantos_uv:
        pt = [0.0, 0.0, 0.0]
        pt[eixo] = coord
        pt[u_eixo] = u
        pt[v_eixo] = v
        pontos.append((pt[0], pt[1], pt[2]))

    return [
        (pontos[0], pontos[1]),
        (pontos[1], pontos[2]),
        (pontos[2], pontos[3]),
        (pontos[3], pontos[0]),
    ]


def contorno_e_alcas(
    mn: Sequence[float],
    mx: Sequence[float],
    alca_ativa: int | None = None,
) -> tuple[list[Segmento], list[CorRGB]]:
    """Retorna os 36 segmentos (12 arestas + 24 segmentos das 6 alcas) e suas cores."""
    mn_f: Ponto3D = (float(mn[0]), float(mn[1]), float(mn[2]))
    mx_f: Ponto3D = (float(mx[0]), float(mx[1]), float(mx[2]))

    segmentos = _arestas_da_caixa(mn_f, mx_f)
    cores: list[CorRGB] = [_COR_ARESTA] * 12

    for face in range(6):
        segmentos.extend(_quadrado_da_alca(face, mn_f, mx_f))
        cor = _COR_ALCA_ATIVA if alca_ativa == face else _COR_ALCA_INATIVA
        cores.extend([cor] * 4)

    return segmentos, cores


def alca_em(
    raio: Raio,
    mn: Sequence[float],
    mx: Sequence[float],
) -> int | None:
    """Retorna o indice da face (0..5) cuja alca e acertada pelo raio com menor ``t > 0``."""
    origem, direcao = raio
    melhor_face: int | None = None
    melhor_t = math.inf

    for face in range(6):
        eixo = face // 2
        d_eixo = float(direcao[eixo])
        if abs(d_eixo) < 0.05:
            continue

        coord = float(mn[eixo] if face % 2 == 0 else mx[eixo])
        t = (coord - float(origem[eixo])) / d_eixo
        if t <= 0.0 or t >= melhor_t:
            continue

        u_eixo, v_eixo = _EIXOS_TANGENTES[face]
        dim_u = float(mx[u_eixo]) - float(mn[u_eixo])
        dim_v = float(mx[v_eixo]) - float(mn[v_eixo])
        meio_lado = 0.5 * 0.225 * min(dim_u, dim_v)

        cu = 0.5 * (float(mn[u_eixo]) + float(mx[u_eixo]))
        cv = 0.5 * (float(mn[v_eixo]) + float(mx[v_eixo]))

        pu = float(origem[u_eixo]) + t * float(direcao[u_eixo])
        pv = float(origem[v_eixo]) + t * float(direcao[v_eixo])

        if abs(pu - cu) <= meio_lado and abs(pv - cv) <= meio_lado:
            melhor_t = t
            melhor_face = face

    return melhor_face


def arrastar(
    face: int,
    mn: Sequence[float],
    mx: Sequence[float],
    raio_inicio: Raio,
    raio_atual: Raio,
    limites: tuple[Sequence[float], Sequence[float]],
) -> tuple[Ponto3D, Ponto3D]:
    """Move a coordenada da ``face`` pelo ponto mais proximo ao ``raio_atual``."""
    novo_mn = [float(mn[0]), float(mn[1]), float(mn[2])]
    novo_mx = [float(mx[0]), float(mx[1]), float(mx[2])]

    eixo = face // 2
    eh_min = face % 2 == 0
    o_ini, d_ini = raio_inicio
    o_atu, d_atu = raio_atual

    norma_atu = math.sqrt(d_atu[0] ** 2 + d_atu[1] ** 2 + d_atu[2] ** 2)
    if norma_atu < 1e-12 or abs(float(d_atu[eixo])) / norma_atu > 0.98:
        return (novo_mn[0], novo_mn[1], novo_mn[2]), (novo_mx[0], novo_mx[1], novo_mx[2])

    d_ini_eixo = float(d_ini[eixo])
    if abs(d_ini_eixo) < 1e-12:
        return (novo_mn[0], novo_mn[1], novo_mn[2]), (novo_mx[0], novo_mx[1], novo_mx[2])

    coord_ini = novo_mn[eixo] if eh_min else novo_mx[eixo]
    t_ini = (coord_ini - float(o_ini[eixo])) / d_ini_eixo
    p_agarrado = (
        float(o_ini[0]) + t_ini * float(d_ini[0]),
        float(o_ini[1]) + t_ini * float(d_ini[1]),
        float(o_ini[2]) + t_ini * float(d_ini[2]),
    )

    # Distancia minima entre L1(s) = p_agarrado + s * e_axis e L2(t) = o_atu + t * d_atu.
    w0 = (
        p_agarrado[0] - float(o_atu[0]),
        p_agarrado[1] - float(o_atu[1]),
        p_agarrado[2] - float(o_atu[2]),
    )
    b = float(d_atu[eixo])
    c = float(d_atu[0]) ** 2 + float(d_atu[1]) ** 2 + float(d_atu[2]) ** 2
    d = w0[eixo]
    e = float(d_atu[0]) * w0[0] + float(d_atu[1]) * w0[1] + float(d_atu[2]) * w0[2]

    denom = c - b * b
    if denom < 1e-12:
        return (novo_mn[0], novo_mn[1], novo_mn[2]), (novo_mx[0], novo_mx[1], novo_mx[2])

    deslocamento = (b * e - c * d) / denom
    nova_coord = coord_ini + deslocamento

    lim_mn, lim_mx = limites
    ext_inicial = float(lim_mx[eixo]) - float(lim_mn[eixo])
    vao_min = max(0.01 * ext_inicial, 0.01)

    if eh_min:
        piso = float(lim_mn[eixo])
        teto = novo_mx[eixo] - vao_min
        novo_mn[eixo] = min(max(nova_coord, piso), teto)
    else:
        piso = novo_mn[eixo] + vao_min
        teto = float(lim_mx[eixo])
        novo_mx[eixo] = min(max(nova_coord, piso), teto)

    return (novo_mn[0], novo_mn[1], novo_mn[2]), (novo_mx[0], novo_mx[1], novo_mx[2])


def plano_de_dois_pontos(
    p1: Sequence[float],
    p2: Sequence[float],
    camera: Sequence[float],
) -> Plano | None:
    """Cria plano vertical pela reta ``p1-p2`` em planta, com a ``camera`` no lado removido."""
    vx = float(p2[0]) - float(p1[0])
    vy = float(p2[1]) - float(p1[1])
    comp = math.hypot(vx, vy)
    if comp < 0.01:
        return None

    nx = -vy / comp
    ny = vx / comp
    d = -(nx * float(p1[0]) + ny * float(p1[1]))

    if nx * float(camera[0]) + ny * float(camera[1]) + d > 0.0:
        nx = -nx
        ny = -ny
        d = -d

    return (nx, ny, 0.0, d)


def ponto_do_clique(
    raio: Raio,
    ponto_no_modelo: Sequence[float] | None,
    z_ref: float,
) -> Ponto3D | None:
    """Retorna ``ponto_no_modelo`` ou a intersecao do ``raio`` com ``z = z_ref``."""
    if ponto_no_modelo is not None:
        return (
            float(ponto_no_modelo[0]),
            float(ponto_no_modelo[1]),
            float(ponto_no_modelo[2]),
        )

    origem, direcao = raio
    dz = float(direcao[2])
    if abs(dz) < 0.05:
        return None

    t = (float(z_ref) - float(origem[2])) / dz
    if t <= 0.0:
        return None
    return (
        float(origem[0]) + t * float(direcao[0]),
        float(origem[1]) + t * float(direcao[1]),
        float(z_ref),
    )


def fora_do_corte(
    caixa_obj: tuple[Sequence[float], Sequence[float]],
    planos: Sequence[Plano],
) -> bool:
    """Verdadeiro quando toda a ``caixa_obj`` esta no lado removido de ao menos um plano."""
    if not planos:
        return False

    mn, mx = caixa_obj
    for nx, ny, nz, d in planos:
        vx = float(mx[0] if nx >= 0.0 else mn[0])
        vy = float(mx[1] if ny >= 0.0 else mn[1])
        vz = float(mx[2] if nz >= 0.0 else mn[2])
        if nx * vx + ny * vy + nz * vz + d < 0.0:
            return True

    return False
