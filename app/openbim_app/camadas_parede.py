# SPDX-License-Identifier: AGPL-3.0-or-later
"""Encontro das camadas de parede em planta (spec F2-S04b §4). Só desenho: lê o IFC e não grava. Metros, mundo.
As estruturas se juntam como paredes simples (contas de `juncoes`); o acabamento é o resto dos corpos da S04c."""
from collections import namedtuple
from types import SimpleNamespace

import numpy as np
import shapely
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from openbim_app import esquadrias as ES
from openbim_app import juncoes as J
from openbim_app import paredes as PA

Regiao = namedtuple("Regiao", "indice funcao material poligonos")
_G = 1000.0
_Q = dict(join_style=2, mitre_limit=1000)
_GRADE = 1e-7  # m; sem grade fixa o arredondamento some com área ou levanta exceção


def _areas(g):  # recorte que só encosta devolve linha ou ponto junto, e a conta seguinte não aceita a mistura
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    return shapely.union_all([x for x in getattr(g, "geoms", [g]) if x.geom_type.endswith("Polygon")], grid_size=_GRADE)


def _corta(a, b):
    return _areas(shapely.intersection(a, b, grid_size=_GRADE))


def _tira(a, b):
    return _areas(shapely.difference(a, b, grid_size=_GRADE))


def _soma(polis):
    return _areas(shapely.union_all(list(polis), grid_size=_GRADE))


def planta(f, guids, altura_corte, so_camadas=False, mexidas=None, grupos=None):
    """(regioes {guid: [Regiao]}, tracos {guid: (m,4)}) das paredes legíveis de `guids` cortadas pelo plano.
    so_camadas: pula grupo só de paredes simples. mexidas: só os grupos que têm alguma delas.
    grupos (dict): recebe guid -> grupo calculado, para o chamador saber quem refazer depois."""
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
        if so_camadas and all(len(paredes[g].camadas) < 2 for g in grupo):
            continue
        if mexidas is not None and not grupo & mexidas:
            continue
        if grupos is not None:
            grupos.update(dict.fromkeys(grupo, frozenset(grupo)))
        _grupo(f, sorted((paredes[g] for g in grupo), key=lambda p: p.w.id()), corpos, z, altura_corte, regioes, tracos)
    return regioes, tracos


def tem_camadas(f):
    return any(len(s.MaterialLayers or ()) > 1 for s in f.by_type("IfcMaterialLayerSet"))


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


def _lado(q, s, desde):  # semiplano do lado `s` (-1 direita, 1 esquerda) do eixo de `q`, a partir de `desde`
    return next(_faixas(q, q.fim[0] + q.n * s * (desde + _G), [0], None))[1]


def _ao_lado(q, parte, nucleo):  # `parte` encosta nas duas faces laterais do núcleo (a dobra além da ponta não conta)
    if nucleo.is_empty:
        return False
    pts = shapely.get_coordinates(nucleo) - q.fim[0]
    faces = [pts[np.abs(pts @ q.n - s * q.h) < 1e-4] @ q.u for s in (-1, 1)]
    if not all(len(x) for x in faces):
        return False
    ini, fim = max(x.min() for x in faces) + 1e-3, min(x.max() for x in faces) - 1e-3  # onde o núcleo tem as duas faces
    perto = parte.buffer(1e-5, **_Q)
    return ini < fim and all(
        LineString([q.fim[0] + q.u * t + q.n * s * q.h for t in (ini, fim)]).intersection(perto).length > 1e-3
        for s in (-1, 1))


def _acabar(p, q, parte, nucleo, pedacos):  # reparte `parte` pelas camadas de um lado de `p`, à volta de `nucleo`
    lados = _lados(p)
    dois = bool(lados[0][0] and lados[1][0])
    if dois and _ao_lado(q, parte, nucleo):  # os dois acabamentos ligados pela ponta: separa no eixo
        for s in (-1, 1):
            for x in _partes(_corta(parte, _lado(q, s, 0.0))):
                _acabar(p, q, x, nucleo, pedacos)
        return
    fora = [_corta(parte, _lado(q, s, q.h)).area for s in (-1, 1)]
    esq = fora[1] > fora[0] if dois else bool(lados[1][0])
    idx, fundo = lados[esq]
    dentro = Polygon()
    for n, i in enumerate(idx):  # à volta da ponta do núcleo: no canto, a camada de fora dobra a esquina
        ate = parte if n == len(idx) - 1 else _corta(parte, nucleo.buffer(float(fundo[n]), **_Q))
        pedacos.setdefault((p.guid, i), []).append(_tira(ate, dentro))
        dentro = ate


def _grupo(f, ps, corpos, z, altura_corte, regioes, tracos):
    sem_bloqueio = SimpleNamespace(obter=lambda *_: None)  # o que não junta já está sem relação
    nuc = {p.guid: _nucleo(p) for p in ps}
    metades, _ = J._juncoes(f, ps, sem_bloqueio, set(), lambda p: nuc[p.guid])
    # recorte e união só entre ligadas direto: o canto que não junta continua reto mesmo se o grupo dá a volta
    viz = {p.guid: {x.GlobalId for x in J._ligadas(p.w)} & set(nuc) for p in ps}
    perto = lambda g: [g, *sorted(viz[g])]  # noqa: E731
    nucleos, pedacos = {}, {}
    local = lambda g: _soma(nucleos[h] for h in perto(g) if h in nucleos)  # noqa: E731
    for q in sorted(nuc.values(), key=J._ordem):  # no X o cruzamento é de quem passa
        s = [float(np.dot(c - q.fim[0], q.u)) for c in np.asarray(corpos[q.guid].exterior.coords)]
        fim = tuple(q.fim[i] if (q.guid, i) in metades else q.fim[0] + q.u * (max(s) if i else min(s)) for i in (0, 1))
        r = _retangulo(q, fim, q.h)  # ponta sem junção vai até onde o corpo dela vai
        uniao = _soma(corpos[h].buffer(5e-5, **_Q) for h in perto(q.guid)).buffer(-5e-5, **_Q)  # fecha frestas
        core = _tira(_corta(Polygon(J._contorno(r, metades) or r.ret), uniao), local(q.guid))
        nucleos[q.guid] = core
        ordem, a, b, ys = _ordem_camadas(q)
        for i, faixa in _faixas(q, q.fim[0], ordem[a:b + 1], ys[a:b + 2] - (ys[a] + ys[b + 1]) / 2):
            pedacos.setdefault((q.guid, i), []).append(_corta(core, faixa))
    com = {p.guid: p for p in sorted(ps, key=J._ordem) if len(_lados(p)[0][0]) + len(_lados(p)[1][0])}
    feitos = {}
    for g, p in com.items():
        parte = _tira(_tira(corpos[g], local(g)), _soma(feitos[h] for h in viz[g] if h in feitos))
        feitos[g] = parte
        for x in _partes(parte):
            _acabar(p, nuc[g], x, nucleos[g], pedacos)
    for p in sorted(ps, key=J._ordem):
        donas = [h for h in com if h in viz[p.guid] or viz[h] & viz[p.guid]]  # no nó de 3, também a do vizinho comum
        if p.guid in com or not donas:
            continue
        # ponta de uma parede simples que passa além do núcleo de quem cede: é o acabamento deste que dobra
        resto = _tira(_tira(corpos[p.guid], local(p.guid)), _soma(feitos[h] for h in {*perto(p.guid), *donas} if h in feitos))
        for sobra in _partes(resto):
            g = min(donas, key=lambda h: corpos[h].distance(sobra))
            _acabar(com[g], nuc[g], sobra, local(g), pedacos)
            feitos[g] = _soma((feitos[g], sobra))
    cortes = [v for p in ps for v in _vaos(f, p, z[p.guid], altura_corte)]
    vao = _soma(cortes)
    aneis, chave = {}, {}
    for p in ps:
        regioes[p.guid] = []
        for i, (material, _, funcao) in enumerate(p.camadas):
            polis = _partes(_tira(_soma(pedacos.get((p.guid, i), [])), vao))
            regioes[p.guid].append(Regiao(i, funcao, material, [np.asarray(x.exterior.coords[:-1]) for x in polis]))
            aneis[p.guid, i] = [np.asarray(r.coords[:-1]) for x in polis for r in (x.exterior, *x.interiors)]
            chave[p.guid, i] = funcao, material
    pares = {frozenset((a, b)) for a in chave for b in chave if b[0] in viz[a[0]] and chave[a] == chave[b]}
    segs = J.tracos_visiveis(aneis, pares)
    for p in ps:
        juntas = [_divisa(aneis[p.guid, i], aneis[p.guid, i + 1]) for i in range(len(p.camadas) - 1)
                  if chave[p.guid, i] == chave[p.guid, i + 1]]  # o grupo pode tê-las juntado através da vizinha
        tracos[p.guid] = np.concatenate([segs[p.guid, i] for i in range(len(p.camadas))] + juntas)
