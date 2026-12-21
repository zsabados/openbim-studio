# SPDX-License-Identifier: AGPL-3.0-or-later
"""Detecção de região fechada por paredes (cômodo) na planta 2D. Puro, sem Qt."""

import math


def _meio_parede(cantos):
    """Linha do meio real (entre lados curtos) da pegada retangular de 4 cantos."""
    p0, p1, p2, p3 = cantos
    d01 = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    d03 = math.hypot(p3[0] - p0[0], p3[1] - p0[1])
    if d01 >= d03:
        a = ((p0[0] + p3[0]) / 2.0, (p0[1] + p3[1]) / 2.0)
        b = ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0)
    else:
        a = ((p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0)
        b = ((p3[0] + p2[0]) / 2.0, (p3[1] + p2[1]) / 2.0)
    return a, b


def regiao_por_ponto(pegadas, ponto, borda="face_interna", *, tol_toque=1e-3):
    """Devolve (contorno_xy_aberto, paredes_ligadas_ordenadas) para a menor região fechada contendo `ponto`."""
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import polygonize, unary_union

    if borda not in ("face_interna", "eixo"):
        raise ValueError("borda inválida")
    if not pegadas:
        raise ValueError("aberto")
    if len(ponto) != 2 or not all(math.isfinite(float(c)) for c in ponto):
        raise ValueError("dados inválidos")
    for cantos, esp in pegadas.values():
        if not math.isfinite(float(esp)) or any(not math.isfinite(float(c)) for p in cantos for c in p):
            raise ValueError("dados inválidos")
    pt = Point(float(ponto[0]), float(ponto[1]))
    if borda == "face_interna":
        polys = []
        for g, (cantos, _esp) in pegadas.items():
            poly = Polygon(cantos)
            if not poly.is_valid or poly.is_empty:
                continue
            polys.append((g, poly))
        if not polys:
            raise ValueError("aberto")
        uniao = unary_union([p for _, p in polys])
        geoms = list(uniao.geoms) if hasattr(uniao, "geoms") else [uniao]
        candidatas = []
        for gm in geoms:
            if gm.geom_type != "Polygon":
                continue
            if gm.covers(pt):
                raise ValueError("aberto")
            for ring in gm.interiors:
                fp = Polygon(ring)
                if fp.contains(pt):
                    candidatas.append(fp)
        if not candidatas:
            raise ValueError("aberto")
        reg = min(candidatas, key=lambda p: p.area)
        ligadas = tuple(sorted(g for g, poly in polys if poly.distance(reg.boundary) <= tol_toque))
        coords = [(float(x), float(y)) for x, y in list(reg.exterior.coords)[:-1]]
        return tuple(coords), ligadas

    # borda == "eixo"
    eixos = []
    max_esp = 0.0
    for g, (cantos, esp) in pegadas.items():
        a, b = _meio_parede(cantos)
        dx, dy = b[0] - a[0], b[1] - a[1]
        comp = math.hypot(dx, dy)
        if comp <= 1e-9:
            continue
        max_esp = max(max_esp, float(esp))
        eixos.append((g, LineString([a, b]), a, b, dx / comp, dy / comp))
    if not eixos:
        raise ValueError("aberto")
    ext = max_esp / 2.0 + 0.01
    linhas_est = [
        LineString([(a[0] - ux * ext, a[1] - uy * ext), (b[0] + ux * ext, b[1] + uy * ext)])
        for _, _, a, b, ux, uy in eixos
    ]
    faces = [fc for fc in polygonize(unary_union(linhas_est)) if fc.contains(pt)]
    if not faces:
        raise ValueError("aberto")
    reg = min(faces, key=lambda p: p.area)
    ligadas = tuple(sorted(
        g for g, ln, *_ in eixos if ln.buffer(1e-6).intersection(reg.boundary).length > tol_toque
    ))
    coords = [(float(x), float(y)) for x, y in list(reg.exterior.coords)[:-1]]
    return tuple(coords), ligadas
