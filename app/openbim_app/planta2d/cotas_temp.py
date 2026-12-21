# SPDX-License-Identifier: AGPL-3.0-or-later
"""Calculo de cotas temporarias para peca selecionada na planta 2D (F2-S08 D3). Sem Qt."""
from __future__ import annotations

import math
from dataclasses import dataclass

from openbim_app import eixos, esquadrias, estrutura, paredes


def estilo_editor(cor: str, borda: str, fundo: str = "#FFFFFF") -> str:
    """Folha de estilo do campo que edita a cota."""
    return f"QLineEdit {{ background: {fundo}; color: {cor}; border: 1.5px solid {borda}; border-radius: 4px; padding: 0 4px; }}"


@dataclass(frozen=True)
class CotaTemp:
    chave: str
    guid: str
    p0: tuple[float, float]
    p1: tuple[float, float]
    anc0: tuple[float, float]
    anc1: tuple[float, float]
    valor_m: float
    extra: tuple = ()


def _paredes_nivel(arquivo, nivel_guid, desl, ocultos, ignorar=None):
    dx, dy = float(desl[0]), float(desl[1])
    out = []
    for w in (*arquivo.by_type("IfcWall"), *arquivo.by_type("IfcWallStandardCase")):
        wg = w.GlobalId
        if wg == ignorar or wg in ocultos:
            continue
        mot, geo = paredes._analisar(arquivo, wg, permitir_abertura=True)
        if mot is not None or geo.nivel != nivel_guid:
            continue
        out.append((wg, (geo.p1[0] - dx, geo.p1[1] - dy), (geo.p2[0] - dx, geo.p2[1] - dy), geo.espessura))
    return out


def _cotas_parede(arquivo, guid, desl, ocultos) -> list[CotaTemp]:
    mot, geo = paredes._analisar(arquivo, guid, permitir_abertura=True)
    if mot is not None:
        return []
    dx, dy = float(desl[0]), float(desl[1])
    a = (geo.p1[0] - dx, geo.p1[1] - dy)
    b = (geo.p2[0] - dx, geo.p2[1] - dy)
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    if L < 1e-6:
        return []
    u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    n = (-u[1], u[0])
    off = geo.espessura / 2.0 + 0.35
    q0 = (a[0] + n[0] * off, a[1] + n[1] * off)
    q1 = (b[0] + n[0] * off, b[1] + n[1] * off)
    cotas = [CotaTemp("parede_comprimento", guid, q0, q1, a, b, L)]

    mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
    melhor = None
    for _wg, wa, wb, _esp in _paredes_nivel(arquivo, geo.nivel, desl, ocultos, ignorar=guid):
        Lw = math.hypot(wb[0] - wa[0], wb[1] - wa[1])
        if Lw < 1e-6:
            continue
        uw = ((wb[0] - wa[0]) / Lw, (wb[1] - wa[1]) / Lw)
        if abs(u[0] * uw[1] - u[1] * uw[0]) > 0.02:
            continue
        s_wa = (wa[0] - a[0]) * u[0] + (wa[1] - a[1]) * u[1]
        s_wb = (wb[0] - a[0]) * u[0] + (wb[1] - a[1]) * u[1]
        s_min, s_max = min(s_wa, s_wb), max(s_wa, s_wb)
        if s_max < -0.1 or s_min > L + 0.1:
            continue
        d_signed = (wa[0] - mid[0]) * n[0] + (wa[1] - mid[1]) * n[1]
        d_abs = abs(d_signed)
        if 0.05 < d_abs <= 25.0 and (melhor is None or d_abs < melhor[0]):
            melhor = (d_abs, d_signed, s_min, s_max)
    if melhor is not None:
        d_abs, d_signed, s_min, s_max = melhor
        s_ov_a, s_ov_b = max(0.0, s_min), min(L, s_max)
        s_m = 0.5 * (s_ov_a + s_ov_b) if s_ov_b > s_ov_a else 0.5 * L
        p_sel = (a[0] + s_m * u[0], a[1] + s_m * u[1])
        p_ref = (p_sel[0] + d_signed * n[0], p_sel[1] + d_signed * n[1])
        s_dir = -1.0 if d_signed > 0 else 1.0
        dir_sel = (s_dir * n[0], s_dir * n[1])
        cotas.append(CotaTemp("parede_paralela", guid, p_sel, p_ref, p_sel, p_ref, d_abs, extra=(d_abs, *dir_sel)))
    return cotas


def _cotas_esquadria(arquivo, guid, desl) -> list[CotaTemp]:
    mot, d = esquadrias._analisar(arquivo, guid)
    if mot is not None:
        return []
    _cat, _el, _op, _w, base, s0, s1, *_ = d
    k, _, _, _, _, Mw, _, x0, y0, _, y1, t = base
    comp, esp, larg = (base[9] - x0) / k, t / k, s1 - s0
    ux, uy = esquadrias._eixo_mundo_parede(base)
    nx, ny = -uy, ux
    dx, dy = float(desl[0]), float(desl[1])
    orig_w = (Mw @ (x0, (y0 + y1) / 2.0, 0.0, 1.0))[:2] / k
    ox, oy = float(orig_w[0]) - dx, float(orig_w[1]) - dy
    off = esp / 2.0 + 0.30
    a0 = (ox, oy)
    a1 = (ox + s0 * ux, oy + s0 * uy)
    q0 = (a0[0] + nx * off, a0[1] + ny * off)
    q1 = (a1[0] + nx * off, a1[1] + ny * off)
    b0 = (ox + s1 * ux, oy + s1 * uy)
    b1 = (ox + comp * ux, oy + comp * uy)
    r0 = (b0[0] + nx * off, b0[1] + ny * off)
    r1 = (b1[0] + nx * off, b1[1] + ny * off)
    return [
        CotaTemp("esquadria_ini", guid, q0, q1, a0, a1, s0, extra=(comp, larg)),
        CotaTemp("esquadria_fim", guid, r0, r1, b0, b1, comp - s1, extra=(comp, larg)),
    ]


def _cotas_pilar(arquivo, guid, desl, ocultos) -> list[CotaTemp]:
    if estrutura.reconhecer_editavel_pilar(arquivo, guid).estado != "editavel":
        return []
    geo = estrutura.ler_pilar(arquivo, guid)
    dx, dy = float(desl[0]), float(desl[1])
    px, py = float(geo.ponto[0]) - dx, float(geo.ponto[1]) - dy
    melhor = None
    for _wg, wa, wb, _esp in _paredes_nivel(arquivo, geo.nivel, desl, ocultos):
        abx, aby = wb[0] - wa[0], wb[1] - wa[1]
        l2 = abx * abx + aby * aby
        if l2 <= 1e-12:
            continue
        t = max(0.0, min(1.0, ((px - wa[0]) * abx + (py - wa[1]) * aby) / l2))
        qx, qy = wa[0] + t * abx, wa[1] + t * aby
        dist = math.hypot(px - qx, py - qy)
        if 1e-4 < dist <= 25.0 and (melhor is None or dist < melhor[0]):
            melhor = (dist, qx, qy)
    grade = eixos.ler_grade(arquivo)
    if grade is not None:
        for e in grade.eixos_u:
            if e.posicao is not None:
                ey = float(e.posicao) - dy
                dist = abs(py - ey)
                if 1e-4 < dist <= 25.0 and (melhor is None or dist < melhor[0]):
                    melhor = (dist, px, ey)
        for e in grade.eixos_v:
            if e.posicao is not None:
                ex = float(e.posicao) - dx
                dist = abs(px - ex)
                if 1e-4 < dist <= 25.0 and (melhor is None or dist < melhor[0]):
                    melhor = (dist, ex, py)
    if melhor is None:
        return []
    dist, qx, qy = melhor
    dir_sel = ((px - qx) / dist, (py - qy) / dist)
    return [CotaTemp("pilar_dist", guid, (px, py), (qx, qy), (px, py), (qx, qy), dist, extra=(dist, *dir_sel))]


def calcular_cotas(arquivo, guid: str, desl=(0.0, 0.0, 0.0), ocultos=()) -> list[CotaTemp]:
    """Cotas temporarias clicaveis para 1 peca selecionada (parede, porta/janela ou pilar)."""
    try:
        ent = arquivo.by_guid(guid)
    except (RuntimeError, TypeError, ValueError):
        return []
    ocultos_set = set(ocultos)
    if guid in ocultos_set:
        return []
    if ent.is_a("IfcWall") or ent.is_a("IfcWallStandardCase"):
        return _cotas_parede(arquivo, guid, desl, ocultos_set)
    if ent.is_a("IfcDoor") or ent.is_a("IfcDoorStandardCase") or ent.is_a("IfcWindow") or ent.is_a("IfcWindowStandardCase"):
        return _cotas_esquadria(arquivo, guid, desl)
    if ent.is_a("IfcColumn") or ent.is_a("IfcColumnStandardCase"):
        return _cotas_pilar(arquivo, guid, desl, ocultos_set)
    return []
