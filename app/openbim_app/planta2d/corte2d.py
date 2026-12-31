# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor puro do corte (F2-V2D-B2): malhas + QuadroCorte -> dados de peca para CamadaLeve.aplicar. Sem Qt."""
from __future__ import annotations

import copy
import logging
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
    r = np.round(v / leve._GRADE_SOLDA)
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
    k = pontos[np.stack(np.divmod(borda, n), axis=1)]
    linhas = shapely.linestrings((np.stack([k >> 32, k & 0xffffffff], axis=-1) + base) / 1e6)
    faces = shapely.get_parts(shapely.polygonize(shapely.get_parts(shapely.union_all(linhas, grid_size=1e-6))))
    arvore = shapely.STRtree(shapely.polygons((p + base) / 1e6))
    dentro = np.unique(arvore.query(shapely.point_on_surface(faces), predicate="intersects")[0])
    return shapely.coverage_union_all(faces[dentro]) if len(dentro) else shapely.MultiPolygon()


def _silhueta(tri, caixa_so):
    """Aneis de fora do que a peca mostra (serve ao clique); roda em thread, o shapely solta o GIL na uniao."""
    import shapely
    if caixa_so:
        pols = [shapely.box(*tri[..., :2].min((0, 1)), *tri[..., :2].max((0, 1)))]
    else:
        pols = shapely.get_parts(_uniao(tri))
    return tuple(_anel(r.exterior) for x in pols for r in _sem_furos(x))


def _sobra(tri, outras, z_topo, tapado, moldura):
    """Contorno (linhas) do que se ve de uma porta ou janela: a silhueta menos as faces na frente dela.
    A esquadria recuada no vao tem as arestas coincidentes com a borda da parede, que o motor da por tapadas."""
    # shortcut: "na frente" e alem do ponto mais saliente (macaneta, folha aberta); o que fica entre ele e o
    # caixilho nao tapa. Usar profundidade por face se aparecer contorno atraves de peca.
    import shapely
    from obim_geometria.visibilidade import _recortar_semi_espaco

    mn, mx = tri[..., :2].min((0, 1)), tri[..., :2].max((0, 1))
    silhueta = _uniao(tri)
    resto = shapely.difference(silhueta, tapado)
    for q, t in sorted(outras, key=lambda o: len(o[1])):  # da mais leve a mais pesada, ate nao restar nada
        if resto.is_empty:
            break
        x0, y0, x1, y1 = resto.bounds
        f = q[t]
        t = t[(f[..., :2].max(1) >= (x0, y0)).all(1) & (f[..., :2].min(1) <= (x1, y1)).all(1)
              & (f[..., 2].max(1) > z_topo + 1e-4)]
        p, t = _recortar_semi_espaco(q, t, q[:, 2])
        p, t = _recortar_semi_espaco(p, t, z_topo + 1e-4 - p[:, 2])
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
            pols = secao_plana(q, t, _Z) if ((q[:, 2] > 1e-12).any() and (q[:, 2] < -1e-12).any()) else []
            aneis, aberta, regs = [], np.zeros((0, 4)), []
            for p in shapely.get_parts(shapely.intersection(pols, janela)):
                if p.geom_type == "Polygon" and p.area > 1e-12 and not _na_moldura(*p.bounds, quadro.janela):
                    regs.append(p)
                    aneis += [_anel(a) for a in (p.exterior, *p.interiors)]
            if not pols and q[:, 2].min() < 0 < q[:, 2].max():  # malha aberta: so a linha
                s = cortar_malha_no_plano(q, t, 0.0)[2]
                aberta = _linhas(shapely.intersection(shapely.MultiLineString(list(s.reshape(-1, 2, 2))), janela))
                regs += list(shapely.linestrings(aberta.reshape(-1, 2, 2)))
            e["base"], e["caixa"] = (q, t, tuple(aneis), aberta, regs), np.r_[q.min(0), q.max(0)]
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
                                           celula_min=0.05, so=so_sub)
        vistas = [None] * len(nomes)
        for i_orig, pol in zip(mantidos, vistas_sub):
            vistas[i_orig] = pol
    else:
        vistas = linhas_visiveis_vista([(b[1], b[2]) for b in boas.values()], _Z, profundidade=quadro.profundidade,
                                       janela=quadro.janela, celula_min=0.05,
                                       so=list(range(len(nomes))))
    partes = shapely.get_parts(tapado)
    arvore = shapely.STRtree(partes)
    prontas, jobs, sobras = [], {}, {}
    moldura, caixas = shapely.buffer(shapely.boundary(janela), 1e-5), None
    for (g, (m, q, t, aneis, aberta, _)), polis in zip(boas.items(), vistas):
        if g not in so:
            continue
        pecas[g]["d"] = None
        try:
            ar = shapely.multilinestrings(shapely.linestrings(
                np.concatenate([np.zeros((0, 2)), *polis]), indices=np.repeat(np.arange(len(polis)), [len(p) for p in polis])))
            perto = partes[np.sort(arvore.query(ar, predicate="intersects"))]  # so o tapado que encosta na peca
            ar = _linhas(shapely.difference(shapely.intersection(ar, janela), shapely.multipolygons(perto)))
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
                if _na_moldura(*tri[..., :2].min((0, 1)), *tri[..., :2].max((0, 1)), quadro.janela):
                    continue
                z_topo = float(tri[..., 2].max())
                if "sil" not in pecas[g]:  # a silhueta so depende da propria peca
                    jobs[g] = tri, np.size(m.tris) // 3 > max_triangulos
                if esq:  # so porta e janela pagam esta conta
                    if caixas is None:  # caixas (u, v, w) min e max de todas as pecas, uma vez
                        caixas = np.array([pecas[n]["caixa"] for n in nomes])
                    perto_uv = ((caixas[:, 5] > z_topo + 1e-4) & (caixas[:, 3:5] > tri[..., :2].min((0, 1))).all(1)
                                & (caixas[:, :2] < tri[..., :2].max((0, 1))).all(1))
                    outras = [boas[nomes[i]][1:3] for i in np.flatnonzero(perto_uv) if nomes[i] != g]
                    atras = shapely.multipolygons(partes[arvore.query(shapely.box(
                        *tri[..., :2].min((0, 1)), *tri[..., :2].max((0, 1))), predicate="intersects")])
                    sobras[g] = tri, outras, z_topo, atras, moldura
            prontas.append((g, m, aneis, aberta, segs, ar, z_topo))
        except Exception:
            pecas[g]["ent"] = None
            _log.warning("peca %s: vista falhou, fica fora", g, exc_info=True)

    with ThreadPoolExecutor(4) as ex:  # as maiores primeiro
        silhuetas = {g: ex.submit(_silhueta, *jobs[g]) for g in sorted(jobs, key=lambda g: -len(jobs[g][0]))}
        sobras = {g: ex.submit(_sobra, *a) for g, a in sobras.items()}
    for g, m, aneis, aberta, segs, ar, z_topo in prontas:
        try:
            if g in silhuetas:
                pecas[g]["sil"] = silhuetas[g].result()
            if g in sobras:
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
