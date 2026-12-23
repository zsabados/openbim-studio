# SPDX-License-Identifier: AGPL-3.0-or-later
"""Encontro das camadas de parede em planta (spec F2-S04b §4). Só desenho: lê o IFC e não grava. Metros, mundo.
As estruturas se juntam como paredes simples (contas de `juncoes`); o acabamento é o resto dos corpos da S04c."""
from collections import namedtuple
from types import SimpleNamespace

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from openbim_app import esquadrias as ES
from openbim_app import juncoes as J
from openbim_app import paredes as PA

Regiao = namedtuple("Regiao", "indice funcao material poligonos")
_G = 1000.0
_Q = dict(join_style=2, mitre_limit=1000)


def planta(f, guids, altura_corte):
    """(regioes {guid: [Regiao]}, tracos {guid: (m,4)}) das paredes legíveis de `guids` cortadas pelo plano."""
    paredes, corpos, z = {}, {}, {}
    for w in f.by_type("IfcWall"):
        if w.GlobalId not in guids or (p := J._ler(f, w, False)) is None:
            continue
        try:
            z0, z1, anel = J.contorno_corpo(f, p.guid)
            cam = PA._camadas(f, f.by_guid(p.geo.tipo))[1]
        except Exception:  # noqa: BLE001  arquivo estragado de fora: sem camadas
            continue
        if z0 < altura_corte < z1:
            p.camadas = cam
            paredes[p.guid], corpos[p.guid], z[p.guid] = p, Polygon(anel), z0
    regioes, tracos = {}, {}
    resta = set(paredes)
    while resta:  # um grupo ligado por relação de cada vez
        grupo, fila = set(), [resta.pop()]
        while fila:
            g = fila.pop()
            grupo.add(g)
            novas = {x.GlobalId for x in J._ligadas(paredes[g].w)} & resta
            resta -= novas
            fila += novas
        _grupo(f, sorted((paredes[g] for g in grupo), key=lambda p: p.w.id()), corpos, z, altura_corte, regioes, tracos)
    return regioes, tracos


def _ordem_camadas(p):  # índices do tipo, da face direita para a esquerda; 1º e último do núcleo nessa ordem
    ordem = list(range(len(p.camadas)))[::-1 if p.geo.invertida else 1]
    est = [n for n, i in enumerate(ordem) if p.camadas[i][2] == "estrutura"] or [0, len(ordem) - 1]
    ys = np.cumsum([0.0] + [p.camadas[i][1] for i in ordem])
    return ordem, est[0], est[-1], ys


def _nucleo(p):  # a parede simples com a largura e o eixo do núcleo; `t` (quem passa) continua o da parede inteira
    _, a, b, ys = _ordem_camadas(p)
    t, desvio = float(ys[b + 1] - ys[a]), p.n * float((ys[a] + ys[b + 1]) / 2 - p.h)
    return _retangulo(p, (p.fim[0] + desvio, p.fim[1] + desvio), t / 2)


def _retangulo(p, fim, h):
    q = SimpleNamespace(**{**vars(p), "fim": fim, "h": h})
    lado = p.n * q.h
    q.ret = [fim[0] - lado, fim[1] - lado, fim[1] + lado, fim[0] + lado]
    q.poli = Polygon(q.ret)
    return q


def _faixas(p, fim0, idx, ys):  # [(índice, semiplano ou faixa)]; as das pontas não têm fim
    for n, i in enumerate(idx):
        lo = -_G if n == 0 else ys[n]
        hi = _G if n == len(idx) - 1 else ys[n + 1]
        a, b = fim0 - p.u * _G, fim0 + p.u * _G
        yield i, Polygon([a + p.n * lo, b + p.n * lo, b + p.n * hi, a + p.n * hi])


def _partes(g):  # polígonos de verdade: sem lascas de arredondamento
    g = g.buffer(-2e-5, **_Q).buffer(2e-5, **_Q)
    return [x for x in getattr(g, "geoms", [g]) if x.geom_type == "Polygon" and x.area > 1e-7]


def _divisa(a, b):  # trecho (m,4) do contorno comum a duas camadas
    if not a or not b:
        return np.zeros((0, 4))
    comum = unary_union([LineString([*r, r[0]]) for r in a]).intersection(unary_union([Polygon(r) for r in b]).buffer(1e-4))
    return np.array([(*q, *r) for t in getattr(comum, "geoms", [comum]) if t.length > 5e-4
                     for q, r in zip(t.coords, t.coords[1:])], float).reshape(-1, 4)


def _vaos(f, p, z, altura_corte):  # retângulos (mundo) dos vãos que o plano corta, na espessura toda
    k = PA._k(f)
    if not p.w.HasOpenings:
        return
    mot, base = PA._base_parede(f, p.w)
    if mot is not None:
        return
    for r in p.w.HasOpenings:
        # shortcut: só vão retangular reconhecido (o nosso); outro perfil fica com as linhas por cima
        iv = ES._intervalo_vao_na_parede(f, p.w, base, r.RelatedOpeningElement)
        if iv is None or not z + iv[2] < altura_corte < z + iv[2] + iv[3]:
            continue
        a, b = (p.fim[0] + p.u * s for s in iv[:2])  # `iv` mede do começo desenhado (x0 = p1)
        lado = p.n * (p.h + 1e-3)
        yield Polygon([a - lado, b - lado, b + lado, a + lado])


def _lados(p):  # direita e esquerda: (índices do núcleo para fora, profundidade onde cada camada acaba)
    ordem, a, b, ys = _ordem_camadas(p)
    return [(ordem[:a][::-1], ys[a] - ys[:a][::-1]), (ordem[b + 1:], ys[b + 2:] - ys[b + 1])]


def _acabar(p, q, parte, nucleo, pedacos):  # reparte `parte` pelas camadas de um lado de `p`, à volta de `nucleo`
    lados = _lados(p)
    fora = [parte.intersection(next(_faixas(q, q.fim[0] + q.n * s * (q.h + _G), [0], None))[1]).area for s in (-1, 1)]
    esq = fora[1] > fora[0] if lados[0][0] and lados[1][0] else bool(lados[1][0])
    idx, fundo = lados[esq]
    dentro = Polygon()
    for n, i in enumerate(idx):  # à volta da ponta do núcleo: no canto, a camada de fora dobra a esquina
        ate = parte if n == len(idx) - 1 else parte.intersection(nucleo.buffer(float(fundo[n]), **_Q))
        pedacos.setdefault((p.guid, i), []).append(ate.difference(dentro))
        dentro = ate


def _grupo(f, ps, corpos, z, altura_corte, regioes, tracos):
    sem_bloqueio = SimpleNamespace(obter=lambda *_: None)  # o que não junta já está sem relação
    nuc = {p.guid: _nucleo(p) for p in ps}
    metades, _ = J._juncoes(f, ps, sem_bloqueio, set(), lambda p: nuc[p.guid])
    uniao = J._uniao([np.asarray(corpos[p.guid].exterior.coords[:-1]) for p in ps])
    usado, pedacos, nucleos = Polygon(), {}, {}
    for q in sorted(nuc.values(), key=J._ordem):  # no X o cruzamento é de quem passa
        s = [float(np.dot(c - q.fim[0], q.u)) for c in np.asarray(corpos[q.guid].exterior.coords)]
        fim = tuple(q.fim[i] if (q.guid, i) in metades else q.fim[0] + q.u * (max(s) if i else min(s)) for i in (0, 1))
        r = _retangulo(q, fim, q.h)  # ponta sem junção vai até onde o corpo dela vai
        core = Polygon(J._contorno(r, metades) or r.ret).intersection(uniao).difference(usado)
        usado = usado.union(core)
        nucleos[q.guid] = core
        ordem, a, b, ys = _ordem_camadas(q)
        for i, faixa in _faixas(q, q.fim[0], ordem[a:b + 1], ys[a:b + 2] - (ys[a] + ys[b + 1]) / 2):
            pedacos.setdefault((q.guid, i), []).append(core.intersection(faixa))
    com = [p for p in sorted(ps, key=J._ordem) if len(_lados(p)[0][0]) + len(_lados(p)[1][0])]
    for resto in _partes(uniao.difference(usado)):
        feito = Polygon()
        for p in com:
            parte = resto.intersection(corpos[p.guid]).difference(feito)
            if parte.area < 1e-8:
                continue
            feito = feito.union(parte)
            _acabar(p, nuc[p.guid], parte, nucleos[p.guid], pedacos)
        for sobra in _partes(resto.difference(feito)) if com else ():
            # ponta de uma parede simples que passa além do núcleo de quem cede: é o acabamento deste que dobra
            p = min(com, key=lambda p: corpos[p.guid].distance(sobra))
            _acabar(p, nuc[p.guid], sobra, usado, pedacos)
    cortes = [v for p in ps for v in _vaos(f, p, z[p.guid], altura_corte)]
    vao = unary_union(cortes) if cortes else Polygon()
    aneis, chave = {}, {}
    for p in ps:
        regioes[p.guid] = []
        for i, (material, _, funcao) in enumerate(p.camadas):
            polis = _partes(unary_union(pedacos.get((p.guid, i), [])).difference(vao))
            regioes[p.guid].append(Regiao(i, funcao, material, [np.asarray(x.exterior.coords[:-1]) for x in polis]))
            aneis[p.guid, i] = [np.asarray(r.coords[:-1]) for x in polis for r in (x.exterior, *x.interiors)]
            chave[p.guid, i] = funcao, material
    pares = {frozenset((a, b)) for a in chave for b in chave if a[0] != b[0] and chave[a] == chave[b]}
    segs = J.tracos_visiveis(aneis, pares)
    for p in ps:
        juntas = [_divisa(aneis[p.guid, i], aneis[p.guid, i + 1]) for i in range(len(p.camadas) - 1)
                  if chave[p.guid, i] == chave[p.guid, i + 1]]  # o grupo pode tê-las juntado através da vizinha
        tracos[p.guid] = np.concatenate([segs[p.guid, i] for i in range(len(p.camadas))] + juntas)
