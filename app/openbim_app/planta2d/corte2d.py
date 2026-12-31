# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor puro do corte (F2-V2D-B2): malhas + QuadroCorte -> dados de peca para CamadaLeve.aplicar. Sem Qt."""
from __future__ import annotations

import copy
import logging
import math
import os
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from openbim_app.planta2d import leve

_log = logging.getLogger(__name__)
_Z = namedtuple("_Z", "origem u v w")((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))  # malha ja em (u, v, w)
_FOLGA = 0.2  # m; maior que a margem do motor e a grade de solda
# metodo do shapely (a.intersection) segura o GIL e para a tela; usar sempre a funcao (shapely.intersection)


def _linhas(geom) -> np.ndarray:
    """So as linhas de uma geometria shapely, em pares (n, 4)."""
    import shapely
    p = shapely.get_parts(geom)
    c, i = shapely.get_coordinates(p[shapely.get_type_id(p) == 1], return_index=True)  # 1 = LineString
    mesma = i[1:] == i[:-1]
    s = np.hstack([c[:-1][mesma], c[1:][mesma]])
    return s[np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]) >= 1e-4]


def _sem_furos(p):
    """Parte o poligono em retas verticais por dentro de cada furo (a selecao testa anel a anel)."""
    import shapely
    if not p.interiors:
        return [p]
    x0, y0, x1, y1 = p.bounds
    x = shapely.Polygon(p.interiors[0]).representative_point().x
    meios = shapely.intersection(p, [shapely.box(x0, y0, x, y1), shapely.box(x, y0, x1, y1)])
    return [r for m in meios for q in shapely.get_parts(m) if q.geom_type == "Polygon" for r in _sem_furos(q)]


def _anel(linha) -> np.ndarray:
    return leve._limpar_colineares(np.asarray(linha.coords, float)[:-1])


def _soldar(v):
    """(primeiro indice de cada ponto da grade, indice novo de cada vertice): np.unique(axis=0) sem prender o GIL."""
    if len(v) == 0:
        return np.empty(0, np.int64), np.empty(0, np.int64)
    r = np.round(v / leve._GRADE_SOLDA)
    if r.ndim == 2 and r.shape[1] == 3:
        rmin_f, rmax_f = float(r.min()), float(r.max())
        if math.isfinite(rmin_f) and math.isfinite(rmax_f) and max(abs(rmin_f), abs(rmax_f)) < 2**62:
            ri = r.astype(np.int64)
            rmin, rmax = ri.min(0), ri.max(0)
            sx, sy, sz = (int(rmax[k]) - int(rmin[k]) + 1 for k in range(3))
            if sx * sy * sz < 2**63:
                key = ((ri[:, 0] - rmin[0]) * sy + (ri[:, 1] - rmin[1])) * sz + (ri[:, 2] - rmin[2])
                ordem = np.argsort(key)
                ks = key[ordem]
                novo = np.empty(len(v), bool)
                novo[0] = True
                np.not_equal(ks[1:], ks[:-1], out=novo[1:])
                inv_ord = np.cumsum(novo) - 1
                n_u = int(inv_ord[-1]) + 1
                if n_u == len(v):
                    prim = ordem
                else:
                    prim = np.full(n_u, len(v), np.int64)
                    np.minimum.at(prim, inv_ord, ordem)
                inv = np.empty(len(v), np.int64)
                inv[ordem] = inv_ord
                return prim, inv
    ordem = np.lexsort(r.T[::-1])  # estavel: o primeiro do grupo e o menor indice
    r = r[ordem]
    novo = np.r_[True, (r[1:] != r[:-1]).any(axis=1)]
    inv = np.empty(len(v), np.int64)
    inv[ordem] = np.cumsum(novo) - 1
    return ordem[novo], inv


def _fora(v, quadro, eixos) -> bool:
    """Caixa da peca toda na frente do plano, alem do fundo ou fora da janela: nao aparece nem tapa."""
    q = (v - quadro.origem) @ eixos.T
    u0, u1, v0, v1 = quadro.janela
    return bool((q.min(axis=0) > (u1 + _FOLGA, v1 + _FOLGA, _FOLGA)).any()
                or (q.max(axis=0) < (u0 - _FOLGA, v0 - _FOLGA, -quadro.profundidade - _FOLGA)).any())


def _fundir_borda_colinear(borda, pontos):
    """Funde arestas de borda consecutivas colineares e no mesmo sentido (int Python exato)."""
    n = len(pontos)
    u_arr, v_arr = np.divmod(borda, n)
    g_out = np.bincount(u_arr, minlength=n)
    g_in = np.bincount(v_arr, minlength=n)
    ant = np.full(n, -1, np.int64)
    prox = np.full(n, -1, np.int64)
    ant[v_arr] = u_arr
    prox[u_arr] = v_arr
    px = (pontos >> 32).tolist()
    py = (pontos & 0xffffffff).tolist()
    ant_l, prox_l = ant.tolist(), prox.tolist()
    remov = [False] * n
    for v in np.flatnonzero((g_in == 1) & (g_out == 1)).tolist():
        u, w = ant_l[v], prox_l[v]
        dx1, dy1 = px[v] - px[u], py[v] - py[u]
        dx2, dy2 = px[w] - px[v], py[w] - py[v]
        if dx1 * dy2 == dy1 * dx2 and dx1 * dx2 + dy1 * dy2 > 0:
            remov[v] = True
    segs = []
    for u, v in zip(u_arr.tolist(), v_arr.tolist()):
        if not remov[u]:
            cur = v
            while remov[cur]:
                cur = prox_l[cur]
            segs.append((u, cur))
    return segs, px, py


def _uniao(tri):
    """Uniao dos triangulos em (u, v) so pelas arestas de borda: o miolo nao vai para o shapely."""
    import shapely
    p = np.rint(tri[..., :2] * 1e6).astype(np.int64)  # grade de 1e-6 m
    if not len(p):
        return shapely.MultiPolygon()
    base = p.min((0, 1))
    p -= base
    if p.max() >= 2**31:  # mais de 2 km: x e y nao cabem num inteiro de 64 bits
        f = shapely.polygons(tri[..., :2])
        return shapely.union_all(f[shapely.area(f) > 1e-9], grid_size=1e-6)
    a, b = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    area = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]  # dobro, em 1e-12 m2
    p, area = p[np.abs(area) > 2000], area[np.abs(area) > 2000]
    if not len(p):
        return shapely.MultiPolygon()
    p[area < 0] = p[area < 0][:, ::-1]  # todos no mesmo sentido
    pontos, i = np.unique((p[..., 0] << 32 | p[..., 1]).ravel(), return_inverse=True)
    i, n = i.reshape(-1, 3), len(pontos)
    j = np.roll(i, -1, axis=1)
    ida, volta = (i * n + j).ravel(), (j * n + i).ravel()
    borda = np.unique(ida[~np.isin(ida, volta)])  # com vizinho dos dois lados nao e borda; dobra continua
    if not len(borda):
        return shapely.MultiPolygon()
    segs, px, py = _fundir_borda_colinear(borda, pontos)
    if not segs:
        return shapely.MultiPolygon()
    if len(segs) == 4:
        bx0, by0 = int(p[..., 0].min()), int(p[..., 1].min())
        bx1, by1 = int(p[..., 0].max()), int(p[..., 1].max())
        if bx0 < bx1 and by0 < by1:
            lados = {(min(px[u], px[v]), min(py[u], py[v]), max(px[u], px[v]), max(py[u], py[v]))
                     for u, v in segs}
            if lados == {(bx0, by0, bx1, by0), (bx1, by0, bx1, by1),
                         (bx0, by1, bx1, by1), (bx0, by0, bx0, by1)}:
                b0x, b0y = int(base[0]), int(base[1])
                return shapely.box((bx0 + b0x) / 1e6, (by0 + b0y) / 1e6,
                                   (bx1 + b0x) / 1e6, (by1 + b0y) / 1e6)
    coords = np.array([((px[u], py[u]), (px[v], py[v])) for u, v in segs], np.float64)
    linhas = shapely.linestrings((coords + base) / 1e6)
    faces = shapely.get_parts(shapely.polygonize(shapely.get_parts(shapely.union_all(linhas, grid_size=1e-6))))
    if not len(faces):
        return shapely.MultiPolygon()
    pt_geom = shapely.point_on_surface(faces)
    pts = shapely.get_coordinates(pt_geom)
    q_rel = pts * 1e6 - base
    eps_m = 16.0 * float(np.finfo(np.float64).eps)
    b0_abs = max(abs(float(base[0])), abs(float(base[1])))
    tx0, ty0 = p[..., 0].min(1), p[..., 1].min(1)
    tx1, ty1 = p[..., 0].max(1), p[..., 1].max(1)
    pf = p.astype(np.float64)
    v0x, v0y = pf[:, 0, 0], pf[:, 0, 1]
    v1x, v1y, v2x, v2y = pf[:, 1, 0], pf[:, 1, 1], pf[:, 2, 0], pf[:, 2, 1]
    e0x, e0y = v1x - v0x, v1y - v0y
    e1x, e1y = v2x - v1x, v2y - v1y
    e2x, e2y = v0x - v2x, v0y - v2y

    def _testar_pares(qx, qy, ti, err_q):
        dq0x, dq0y = qx - v0x[ti], qy - v0y[ti]
        dq1x, dq1y = qx - v1x[ti], qy - v1y[ti]
        dq2x, dq2y = qx - v2x[ti], qy - v2y[ti]
        ae0x, ae0y = np.abs(e0x[ti]), np.abs(e0y[ti])
        ae1x, ae1y = np.abs(e1x[ti]), np.abs(e1y[ti])
        ae2x, ae2y = np.abs(e2x[ti]), np.abs(e2y[ti])
        c0 = e0x[ti] * dq0y - e0y[ti] * dq0x
        c1 = e1x[ti] * dq1y - e1y[ti] * dq1x
        c2 = e2x[ti] * dq2y - e2y[ti] * dq2x
        tol0 = 1e-3 + (ae0x + ae0y) * err_q + eps_m * (ae0x * np.abs(dq0y) + ae0y * np.abs(dq0x))
        tol1 = 1e-3 + (ae1x + ae1y) * err_q + eps_m * (ae1x * np.abs(dq1y) + ae1y * np.abs(dq1x))
        tol2 = 1e-3 + (ae2x + ae2y) * err_q + eps_m * (ae2x * np.abs(dq2y) + ae2y * np.abs(dq2x))
        return c0, c1, c2, tol0, tol1, tol2

    if len(faces) * len(p) > 2_000_000:
        arvore = shapely.STRtree(shapely.box(
            (tx0 + base[0]) / 1e6, (ty0 + base[1]) / 1e6,
            (tx1 + base[0]) / 1e6, (ty1 + base[1]) / 1e6,
        ))
        fi, ti = arvore.query(pt_geom, predicate=None)
        dentro_mask = np.zeros(len(faces), bool)
        err_q_all = eps_m * np.maximum(1.0, np.maximum(np.maximum(np.abs(pts[:, 0]) * 1e6, np.abs(pts[:, 1]) * 1e6), b0_abs))
        for i0 in range(0, len(fi), 500_000):
            fi_s, ti_s = fi[i0:i0 + 500_000], ti[i0:i0 + 500_000]
            rem = ~dentro_mask[fi_s]
            if not rem.any():
                continue
            fi_s, ti_s = fi_s[rem], ti_s[rem]
            c0, c1, c2, tol0, tol1, tol2 = _testar_pares(q_rel[fi_s, 0], q_rel[fi_s, 1], ti_s, err_q_all[fi_s])
            certo = (c0 > tol0) & (c1 > tol1) & (c2 > tol2)
            if certo.any():
                dentro_mask[fi_s[certo]] = True
            amb = (~dentro_mask[fi_s]) & (c0 >= -tol0) & (c1 >= -tol1) & (c2 >= -tol2)
            if amb.any():
                hit = shapely.intersects(shapely.polygons((p[ti_s[amb]] + base) / 1e6), pt_geom[fi_s[amb]])
                if hit.any():
                    dentro_mask[fi_s[amb][hit]] = True
        dentro = np.flatnonzero(dentro_mask)
    else:
        dentro_l = []
        for k in range(len(faces)):
            qx, qy = q_rel[k, 0], q_rel[k, 1]
            err_q = eps_m * max(1.0, abs(float(pts[k, 0]) * 1e6), abs(float(pts[k, 1]) * 1e6), b0_abs)
            marg = 1.0 + err_q
            cand = np.flatnonzero((tx0 <= qx + marg) & (tx1 >= qx - marg) & (ty0 <= qy + marg) & (ty1 >= qy - marg))
            if not len(cand):
                continue
            c0, c1, c2, tol0, tol1, tol2 = _testar_pares(qx, qy, cand, err_q)
            if ((c0 > tol0) & (c1 > tol1) & (c2 > tol2)).any():
                dentro_l.append(k)
            elif ((c0 < -tol0) | (c1 < -tol1) | (c2 < -tol2)).all():
                continue
            else:
                amb = cand[(c0 >= -tol0) & (c1 >= -tol1) & (c2 >= -tol2)]
                if len(amb) and shapely.intersects(shapely.polygons((p[amb] + base) / 1e6), pt_geom[k]).any():
                    dentro_l.append(k)
        dentro = np.asarray(dentro_l, np.int64)
    if len(dentro) == 1:
        return faces[dentro[0]]
    return shapely.coverage_union_all(faces[dentro]) if len(dentro) else shapely.MultiPolygon()


def _aneis_de_uniao(u):
    """Aneis externos de uma geometria shapely produzida por `_uniao`."""
    import shapely
    return tuple(_anel(r.exterior) for x in shapely.get_parts(u) for r in _sem_furos(x))


def _silhueta(tri, caixa_so):
    """Aneis de fora do que a peca mostra (serve ao clique); roda em thread, o shapely solta o GIL na uniao."""
    import shapely
    if caixa_so:
        pols = [shapely.box(*tri[..., :2].min((0, 1)), *tri[..., :2].max((0, 1)))]
        return tuple(_anel(r.exterior) for x in pols for r in _sem_furos(x))
    return _aneis_de_uniao(_uniao(tri))


def _sobra(tri, outras, z_topo, tapado, moldura, *, _silhueta=None):
    """Contorno (linhas) do que se ve de uma porta ou janela: a silhueta menos as faces na frente dela.
    A esquadria recuada no vao tem as arestas coincidentes com a borda da parede, que o motor da por tapadas."""
    # shortcut: "na frente" e alem do ponto mais saliente (macaneta, folha aberta); o que fica entre ele e o
    # caixilho nao tapa. Usar profundidade por face se aparecer contorno atraves de peca.
    import shapely
    from obim_geometria.visibilidade import _recortar_semi_espaco

    silhueta = _uniao(tri) if _silhueta is None else _silhueta
    resto = shapely.difference(silhueta, tapado)
    for q, t in sorted(outras, key=lambda o: len(o[1])):  # da mais leve a mais pesada, ate nao restar nada
        if resto.is_empty:
            break
        x0, y0, x1, y1 = resto.bounds
        f = q[t]
        t = t[(f[..., :2].max(1) >= (x0, y0)).all(1) & (f[..., :2].min(1) <= (x1, y1)).all(1)
              & (f[..., 2].max(1) > z_topo + 1e-4)]
        if not len(t):
            continue
        p, t = _recortar_semi_espaco(q, t, q[:, 2])
        p, t = _recortar_semi_espaco(p, t, z_topo + 1e-4 - p[:, 2])
        if not len(t):
            continue
        resto = shapely.difference(resto, _uniao(p[t]))
    partes = shapely.get_parts(resto)
    partes = partes[~shapely.is_empty(shapely.buffer(partes, -1e-3))]  # lasca de borda coincidente nao conta
    # sempre as duas familias: contorno proprio no lugar e cortes recuados (cercam cada pedaco)
    proprias = shapely.intersection(shapely.boundary(partes), shapely.buffer(shapely.boundary(silhueta), 1e-5))
    recuo = shapely.boundary(shapely.buffer(partes, -1e-4))  # onde a da frente corta: 0,1 mm para dentro
    cortes = shapely.difference(recuo, shapely.buffer(shapely.boundary(silhueta), 2e-4))
    return np.vstack([_linhas(shapely.difference(proprias, moldura)),  # borda da vista nao vira linha
                      _linhas(shapely.difference(cortes, shapely.buffer(moldura, 2e-4)))])


def _na_moldura(x0, y0, x1, y1, janela) -> bool:
    """Sem largura e em cima do limite da janela: so encosta por fora (ou um fio dentro, pelo float32)."""
    u0, u1, v0, v1 = janela
    return ((x1 - x0 < 1e-5 and (x1 <= u0 + 1e-5 or x0 >= u1 - 1e-5))
            or (y1 - y0 < 1e-5 and (y1 <= v0 + 1e-5 or y0 >= v1 - 1e-5)))


def preparar_corte(malhas, quadro, materiais=None, *, escala_denominador=100.0,
                   max_triangulos=leve.MAX_TRIANGULOS_CAPTURA, memo=None) -> dict:
    """guid -> dados, ou None quando a peca nao aparece. Nao muda a entrada; peca ruim vira None.
    `memo` (dicionario de quem chama): so refaz o que mudou desde a ultima conta e quem a mudanca toca."""
    import shapely
    from obim_geometria.corte_plano import cortar_malha_no_plano
    from obim_geometria.visibilidade import _limpar_malha, _recortar_semi_espaco, linhas_visiveis_vista, secao_plana

    u0, u1, v0, v1 = quadro.janela
    janela, eixos = shapely.box(u0, v0, u1, v1), np.array((quadro.u, quadro.v, quadro.w), float)
    chave = quadro, max_triangulos
    antes = memo["pecas"] if memo and memo["chave"] == chave else {}
    # guid -> ent (entrada; None = refazer na proxima), base (q, t, aneis, aberta, regioes), caixa (u, v, w), sil, d
    pecas, mudou = {}, set(malhas.keys() ^ antes.keys())
    for g, m in malhas.items():
        ent = m.verts, m.tris, m.nivel, m.eh_rodape, m.eh_esquadria
        e = antes.get(g)
        if (e and e["ent"] and e["ent"][0] is ent[0] and e["ent"][1] is ent[1] and e["ent"][2:] == ent[2:]):
            pecas[g] = dict(e)  # copia: o memo anterior fica inteiro se der erro
            continue
        mudou.add(g)
        pecas[g] = e = {"ent": ent, "base": None, "caixa": None, "d": None}
        try:
            if m.verts is None or m.tris is None or not len(m.verts):
                continue
            limpa = _limpar_malha(np.asarray(m.verts, float), np.asarray(m.tris).reshape(-1, 3))
            if limpa is None:
                continue
            v, t = limpa
            if _fora(v, quadro, eixos):
                continue
            prim, inv = _soldar(v)
            q, t = (v[prim] - quadro.origem) @ eixos.T, inv[t]  # solda: o recorte compara indices
            q[np.abs(q[:, 2]) < leve._GRADE_SOLDA, 2] = 0.0  # float32: face no plano continua no plano
            q_min, q_max = q.min(0), q.max(0)
            if not (np.isfinite(q_min).all() and np.isfinite(q_max).all()
                    and max(float(np.abs(q_min).max()), float(np.abs(q_max).max())) <= 1e12):
                raise ValueError("coordenadas de verts excedem o limite de 1e12")
            pols = secao_plana(q, t, _Z, _ja_limpa=True) if (q_max[2] > 1e-12 and q_min[2] < -1e-12) else []
            aneis, aberta, regs = [], np.zeros((0, 4)), []
            for p in shapely.get_parts(shapely.intersection(pols, janela)):
                if p.geom_type == "Polygon" and p.area > 1e-12 and not _na_moldura(*p.bounds, quadro.janela):
                    regs.append(p)
                    aneis += [_anel(a) for a in (p.exterior, *p.interiors)]
            if not pols and q_min[2] < 0 < q_max[2]:  # malha aberta: so a linha
                s = cortar_malha_no_plano(q, t, 0.0)[2]
                aberta = _linhas(shapely.intersection(shapely.MultiLineString(list(s.reshape(-1, 2, 2))), janela))
                regs += list(shapely.linestrings(aberta.reshape(-1, 2, 2)))
            e["base"], e["caixa"] = (q, t, tuple(aneis), aberta, regs), np.r_[q_min, q_max]
        except Exception:
            e["ent"] = None
            _log.warning("peca %s: corte falhou, fica fora", g, exc_info=True)

    boas = {g: (malhas[g], *pecas[g]["base"]) for g in malhas if pecas[g]["base"]}
    refaz = [g for g in boas if g in mudou]
    if antes:  # quem a caixa (antiga ou nova) de uma mudada toca em (u, v) e nao esta toda a frente dela
        cx = [p[g]["caixa"] for g in mudou for p in (antes, pecas) if g in p and p[g]["caixa"] is not None]
        cx = np.array(cx).reshape(-1, 6)
        for g in boas.keys() - mudou:
            c = pecas[g]["caixa"]
            if ((cx[:, 3:5] > c[:2] - 1e-3).all(1) & (cx[:, :2] < c[3:5] + 1e-3).all(1) & (c[2] <= cx[:, 5] + 1e-3)).any():
                refaz.append(g)
        ordem = set(refaz)
        refaz = [g for g in boas if g in ordem]

    # o motor nao poe tampa no corte: some o que esta no miolo
    tapado = shapely.union_all([r for b in boas.values() for r in b[5]]).buffer(2e-5)
    nomes = list(boas)
    so = set(refaz)
    if not refaz:
        vistas = []
    elif len(so) < len(nomes):
        c_so = np.array([pecas[g]["caixa"] for g in refaz]).reshape(-1, 6)
        min_w_so = float(c_so[:, 2].min())
        mantidos = []
        for i, g in enumerate(nomes):
            if g in so:
                mantidos.append(i)
            else:
                c = pecas[g]["caixa"]
                if c[5] > min_w_so + 1e-4 and ((c_so[:, 3:5] >= c[:2] - 1e-3).all(1) & (c_so[:, :2] <= c[3:5] + 1e-3).all(1)).any():
                    mantidos.append(i)
        so_sub = [k for k, i in enumerate(mantidos) if nomes[i] in so]
        vistas_sub = linhas_visiveis_vista([boas[nomes[i]][1:3] for i in mantidos], _Z,
                                           profundidade=quadro.profundidade, janela=quadro.janela,
                                           celula_min=0.05, so=so_sub, _ja_limpa=True)
        vistas = [None] * len(nomes)
        for i_orig, pol in zip(mantidos, vistas_sub):
            vistas[i_orig] = pol
    else:
        vistas = linhas_visiveis_vista([(b[1], b[2]) for b in boas.values()], _Z, profundidade=quadro.profundidade,
                                       janela=quadro.janela, celula_min=0.05,
                                       so=list(range(len(nomes))), _ja_limpa=True)
    partes = np.empty(0, dtype=object) if tapado.is_empty else shapely.get_parts(tapado)
    if len(partes):
        shapely.prepare(partes)
    arvore = shapely.STRtree(partes) if len(partes) else None
    prontas, jobs, sobras = [], {}, {}
    moldura, caixas = shapely.buffer(shapely.boundary(janela), 1e-5), None
    itens_so = [((g, dados), polis) for (g, dados), polis in zip(boas.items(), vistas) if g in so]
    ar_por_g, ar_j_por_g, ar_lote, g_lote = {}, {}, [], []
    for (g, _), polis in itens_so:
        pecas[g]["d"] = None
        try:
            if not len(polis):
                ar_por_g[g] = np.zeros((0, 4))
                continue
            ar_raw = shapely.multilinestrings(shapely.linestrings(
                np.concatenate([np.zeros((0, 2)), *polis]),
                indices=np.repeat(np.arange(len(polis)), [len(p) for p in polis]),
            ))
            ar_j = shapely.intersection(ar_raw, janela)
            if ar_j.is_empty:
                ar_por_g[g] = np.zeros((0, 4))
            else:
                ar_j_por_g[g] = ar_j
                ar_lote.append(ar_j)
                g_lote.append(g)
        except Exception:
            pecas[g]["ent"] = None
            _log.warning("peca %s: vista falhou, fica fora", g, exc_info=True)
    hits_por_g = {}
    if ar_lote and len(partes):
        try:
            ars = np.asarray(ar_lote, dtype=object)
            qi, ti = arvore.query(ars, predicate=None)
            if len(qi):
                hit = shapely.intersects(partes[ti], ars[qi])
                if hit.any():
                    qi_h, ti_h = qi[hit], ti[hit]
                    ord_h = np.lexsort((ti_h, qi_h))
                    qi_h, ti_h = qi_h[ord_h], ti_h[ord_h]
                    lims = np.flatnonzero(np.r_[True, qi_h[1:] != qi_h[:-1], True])
                    for p0, p1 in zip(lims[:-1], lims[1:]):
                        hits_por_g[g_lote[int(qi_h[p0])]] = ti_h[p0:p1]
        except Exception:
            for g in g_lote:
                try:
                    ti_g = arvore.query(ar_j_por_g[g], predicate=None)
                    if len(ti_g):
                        hit_g = shapely.intersects(partes[ti_g], ar_j_por_g[g])
                        if hit_g.any():
                            hits_por_g[g] = np.sort(ti_g[hit_g])
                except Exception:
                    ar_j_por_g.pop(g, None)
                    pecas[g]["ent"] = None
                    _log.warning("peca %s: vista falhou, fica fora", g, exc_info=True)
    for (g, (m, q, t, aneis, aberta, _)), _ in itens_so:
        if g not in ar_por_g and g not in ar_j_por_g:
            continue
        try:
            if g in ar_por_g:
                ar = ar_por_g[g]
            else:
                idx_p = hits_por_g.get(g)
                ar = (_linhas(ar_j_por_g[g]) if idx_p is None or not len(idx_p)
                      else _linhas(shapely.difference(ar_j_por_g[g], shapely.multipolygons(partes[idx_p]))))
            segs = np.vstack([aberta, *(np.hstack([a, np.roll(a, -1, axis=0)]) for a in aneis)])
            esq = not len(segs) and getattr(m, "eh_esquadria", False)
            if not len(segs) and not len(ar) and not esq:
                continue
            z_topo = 0.0
            if not len(segs):
                p, tp = _recortar_semi_espaco(q, t, q[:, 2])
                for eixo, sinal, lim in ((2, -1, -quadro.profundidade), (0, -1, u0), (0, 1, u1), (1, -1, v0), (1, 1, v1)):
                    p, tp = _recortar_semi_espaco(p, tp, sinal * (p[:, eixo] - lim))
                if not len(tp):  # so encosta no limite, por fora
                    continue
                tri = p[tp]
                tri_min, tri_max = tri[..., :2].min((0, 1)), tri[..., :2].max((0, 1))
                if _na_moldura(*tri_min, *tri_max, quadro.janela):
                    continue
                z_topo = float(tri[..., 2].max())
                if "sil" not in pecas[g]:  # a silhueta so depende da propria peca
                    jobs[g] = tri, np.size(m.tris) // 3 > max_triangulos
                if esq:  # so porta e janela pagam esta conta
                    if caixas is None:  # caixas (u, v, w) min e max de todas as pecas, uma vez
                        caixas = np.array([pecas[n]["caixa"] for n in nomes])
                    perto_uv = ((caixas[:, 5] > z_topo + 1e-4) & (caixas[:, 3:5] > tri_min).all(1)
                                & (caixas[:, :2] < tri_max).all(1))
                    outras = [boas[nomes[i]][1:3] for i in np.flatnonzero(perto_uv) if nomes[i] != g]
                    atras = (shapely.multipolygons(partes[arvore.query(shapely.box(*tri_min, *tri_max), predicate="intersects")])
                             if len(partes) else shapely.MultiPolygon())
                    sobras[g] = tri, outras, z_topo, atras, moldura
            prontas.append((g, m, aneis, aberta, segs, ar, z_topo))
        except Exception:
            pecas[g]["ent"] = None
            _log.warning("peca %s: vista falhou, fica fora", g, exc_info=True)

    def _sobra_com_sil(tri, outras, z_topo, atras, moldura):
        u = _uniao(tri)
        sil = _aneis_de_uniao(u)
        try:
            return sil, _sobra(tri, outras, z_topo, atras, moldura, _silhueta=u), None
        except Exception as exc:
            return sil, None, exc

    sobras_com_sil = {g for g in sobras if g in jobs and not jobs[g][1]}
    for g in sobras_com_sil:
        del jobs[g]
    if jobs or sobras:
        n_trab = min(8, os.cpu_count() or 4, len(jobs) + len(sobras))
        with ThreadPoolExecutor(n_trab) as ex:  # as maiores primeiro
            silhuetas = {g: ex.submit(_silhueta, *jobs[g]) for g in sorted(jobs, key=lambda g: -len(jobs[g][0]))}
            sobras = {g: ex.submit(_sobra_com_sil if g in sobras_com_sil else _sobra, *a) for g, a in sobras.items()}
    else:
        silhuetas, sobras = {}, {}
    for g, m, aneis, aberta, segs, ar, z_topo in prontas:
        try:
            if g in silhuetas:
                pecas[g]["sil"] = silhuetas[g].result()
            if g in sobras:
                if g in sobras_com_sil:
                    sil, ar_sobra, exc = sobras[g].result()
                    pecas[g]["sil"] = sil
                    if exc is not None:
                        pecas[g]["ent"] = None
                        _log.warning("peca %s: contorno da esquadria falhou", g, exc_info=exc)
                    else:
                        ar = np.vstack([ar, ar_sobra])
                else:
                    try:
                        ar = np.vstack([ar, sobras[g].result()])
                    except Exception:  # fica com as linhas do motor
                        pecas[g]["ent"] = None
                        _log.warning("peca %s: contorno da esquadria falhou", g, exc_info=True)
                if not len(ar):
                    continue
            pecas[g]["d"] = {"nivel": m.nivel, "outro": False, "eixo": None, "prov": False, "eh_viga": False,
                             "eh_rodape": bool(m.eh_rodape), "z_topo": z_topo, "segs": segs, "aneis": aneis, "ar": ar,
                             "caixa": leve._caixa_de(segs, ar), "aberta": bool(len(aberta)),
                             "aneis_vista": () if len(segs) else pecas[g].get("sil", ())}
        except Exception:
            pecas[g]["ent"] = None
            _log.warning("peca %s: vista falhou, fica fora", g, exc_info=True)

    saida = dict.fromkeys(malhas)
    for g, e in pecas.items():
        if e["d"] is None:
            continue
        try:  # a hachura muda sem refazer linha (material ou escala)
            mat = copy.copy((materiais or {}).get(g))
            if "hach" not in e or e["hach"][:2] != (mat, escala_denominador):
                e["hach"] = mat, escala_denominador, (leve.hachura_com_teto(e["d"]["aneis"], mat, escala_denominador)
                                                      if e["d"]["aneis"] else None)
            saida[g] = {**e["d"], "hachura": e["hach"][2]}  # copia: a camada escreve nele
        except Exception:
            _log.warning("peca %s: hachura falhou, fica fora", g, exc_info=True)
    if memo is not None:
        memo.update(chave=chave, pecas=pecas)
    return saida
