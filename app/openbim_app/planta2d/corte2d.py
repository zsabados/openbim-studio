# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor puro do corte (F2-V2D-B2): malhas + QuadroCorte -> dados de peca para CamadaLeve.aplicar. Sem Qt."""
from __future__ import annotations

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


def _silhueta(tri, caixa_so):
    """Aneis de fora do que a peca mostra (serve ao clique); roda em thread, o shapely solta o GIL na uniao."""
    import shapely
    if caixa_so:
        pols = [shapely.box(*tri[..., :2].min((0, 1)), *tri[..., :2].max((0, 1)))]
    else:
        faces = shapely.polygons(tri[..., :2])
        pols = shapely.get_parts(shapely.union_all(faces[shapely.area(faces) > 1e-9], grid_size=1e-6))
    return tuple(_anel(r.exterior) for x in pols for r in _sem_furos(x))


def _sobra(tri, outras, z_topo, tapado, moldura):
    """Contorno (linhas) do que se ve de uma porta ou janela: a silhueta menos as faces na frente dela.
    A esquadria recuada no vao tem as arestas coincidentes com a borda da parede, que o motor da por tapadas."""
    # shortcut: "na frente" e alem do ponto mais saliente (macaneta, folha aberta); o que fica entre ele e o
    # caixilho nao tapa. Usar profundidade por face se aparecer contorno atraves de peca.
    import shapely
    from obim_geometria.visibilidade import _recortar_semi_espaco

    def uniao(f):
        f = shapely.polygons(f[..., :2])
        return shapely.union_all(f[shapely.area(f) > 1e-9], grid_size=1e-6)

    mn, mx = tri[..., :2].min((0, 1)), tri[..., :2].max((0, 1))
    frente = [np.zeros((0, 3, 3))]
    for q, t in outras:
        f = q[t]
        t = t[(f[..., :2].max(1) > mn).all(1) & (f[..., :2].min(1) < mx).all(1) & (f[..., 2].max(1) > z_topo + 1e-4)]
        p, t = _recortar_semi_espaco(q, t, q[:, 2])
        p, t = _recortar_semi_espaco(p, t, z_topo + 1e-4 - p[:, 2])
        frente.append(p[t])
    silhueta = uniao(tri)
    resto = shapely.difference(shapely.difference(silhueta, tapado), uniao(np.concatenate(frente)))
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
                   max_triangulos=leve.MAX_TRIANGULOS_CAPTURA) -> dict:
    """guid -> dados, ou None quando a peca nao aparece. Nao muda a entrada; peca ruim vira None."""
    import shapely
    from obim_geometria.corte_plano import cortar_malha_no_plano
    from obim_geometria.visibilidade import _limpar_malha, _recortar_semi_espaco, linhas_visiveis_vista, secao_plana

    u0, u1, v0, v1 = quadro.janela
    janela, eixos = shapely.box(u0, v0, u1, v1), np.array((quadro.u, quadro.v, quadro.w), float)
    saida, boas, regioes = dict.fromkeys(malhas), {}, []
    for g, m in malhas.items():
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
            pols = secao_plana(q, t, _Z)
            aneis, aberta = [], np.zeros((0, 4))
            for p in shapely.get_parts(shapely.intersection(pols, janela)):
                if p.geom_type == "Polygon" and p.area > 1e-12 and not _na_moldura(*p.bounds, quadro.janela):
                    regioes.append(p)
                    aneis += [_anel(a) for a in (p.exterior, *p.interiors)]
            if not pols and q[:, 2].min() < 0 < q[:, 2].max():  # malha aberta: so a linha
                s = cortar_malha_no_plano(q, t, 0.0)[2]
                aberta = _linhas(shapely.intersection(shapely.MultiLineString(list(s.reshape(-1, 2, 2))), janela))
                regioes += list(shapely.linestrings(aberta.reshape(-1, 2, 2)))
            boas[g] = m, q, t, tuple(aneis), aberta
        except Exception:
            _log.warning("peca %s: corte falhou, fica fora", g, exc_info=True)

    tapado = shapely.union_all(regioes).buffer(2e-5)  # o motor nao poe tampa no corte: some o que esta no miolo
    vistas = linhas_visiveis_vista([(q, t) for _, q, t, _, _ in boas.values()], _Z,
                                   profundidade=quadro.profundidade, janela=quadro.janela)
    partes = shapely.get_parts(tapado)
    arvore = shapely.STRtree(partes)
    prontas, jobs, sobras = [], {}, {}
    moldura, nomes, caixas = shapely.buffer(shapely.boundary(janela), 1e-5), list(boas), None
    for (g, (m, q, t, aneis, aberta)), polis in zip(boas.items(), vistas):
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
                jobs[g] = tri, np.size(m.tris) // 3 > max_triangulos
                if esq:  # so porta e janela pagam esta conta
                    if caixas is None:  # caixas (u, v, w) min e max de todas as pecas, uma vez
                        caixas = np.array([(*b[1].min(0), *b[1].max(0)) for b in boas.values()])
                    perto_uv = ((caixas[:, 5] > z_topo + 1e-4) & (caixas[:, 3:5] > tri[..., :2].min((0, 1))).all(1)
                                & (caixas[:, :2] < tri[..., :2].max((0, 1))).all(1))
                    outras = [boas[nomes[i]][1:3] for i in np.flatnonzero(perto_uv) if nomes[i] != g]
                    atras = shapely.multipolygons(partes[arvore.query(shapely.box(
                        *tri[..., :2].min((0, 1)), *tri[..., :2].max((0, 1))), predicate="intersects")])
                    sobras[g] = tri, outras, z_topo, atras, moldura
            prontas.append((g, m, aneis, aberta, segs, ar, z_topo))
        except Exception:
            _log.warning("peca %s: vista falhou, fica fora", g, exc_info=True)

    with ThreadPoolExecutor(4) as ex:  # as maiores primeiro
        silhuetas = {g: ex.submit(_silhueta, *jobs[g]) for g in sorted(jobs, key=lambda g: -len(jobs[g][0]))}
        sobras = {g: ex.submit(_sobra, *a) for g, a in sobras.items()}
    for g, m, aneis, aberta, segs, ar, z_topo in prontas:
        try:
            vista = silhuetas[g].result() if g in silhuetas else ()
            if g in sobras:
                try:
                    ar = np.vstack([ar, sobras[g].result()])
                except Exception:  # fica com as linhas do motor
                    _log.warning("peca %s: contorno da esquadria falhou", g, exc_info=True)
                if not len(ar):
                    continue
            saida[g] = {"nivel": m.nivel, "outro": False, "eixo": None, "prov": False, "eh_viga": False,
                        "eh_rodape": bool(m.eh_rodape), "z_topo": z_topo, "segs": segs, "aneis": aneis, "ar": ar,
                        "caixa": leve._caixa_de(segs, ar), "aneis_vista": vista, "aberta": bool(len(aberta)),
                        "hachura": leve.hachura_com_teto(aneis, (materiais or {}).get(g), escala_denominador)
                        if aneis else None}
        except Exception:
            _log.warning("peca %s: vista falhou, fica fora", g, exc_info=True)
    return saida
