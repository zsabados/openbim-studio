# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04b, volta do cartão C (Opus; só o Opus edita): os 4 defeitos de `revisao-opus-camadas-c.md` (spec §4, 3, 4 e 6).
Critérios, todos por área e sem usar contas de `camadas_parede`:
  ladrilho  as camadas somam a união dos corpos, sem fresta nem sobreposição;
  no lugar  a mais de 30 cm das outras paredes, cada camada é a faixa reta dela, na ordem e no lado do tipo.
Coordenadas com todas as casas de propósito: o defeito depende do arredondamento. Não arredondar.
`test_guarda_*` JÁ PASSA hoje e prova que os critérios são cumpríveis; o resto do arquivo falha."""
import math
import random

import pytest
import shapely
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from shapely.affinity import rotate
from shapely.geometry import Polygon, box

from openbim_app import juncoes as J
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import M, _faixa, _tipo, _wc
from test_f2_s04b_camadas_oraculo_c import _planta
from test_f2_s04b_camadas_c2 import D
from test_f2_s04c_oraculo import ESQ, _abrir, _corpo, _w

TOL = 1e-4  # m²; o menor defeito medido na revisão foi 1,5e-3
GRADE = 1e-6  # o próprio teste também sofre com arredondamento: toda conta daqui usa grade fixa
SIM = (("R", 0.025, "acabamento"), ("B", 0.14, "estrutura"), ("R", 0.025, "acabamento"))
F3 = (("Fora", 0.02, "acabamento"), ("Meio", 0.03, "acabamento"), ("Bloco", 0.10, "estrutura"))
SANDUICHE = (("Bloco", 0.05, "estrutura"), ("Isolante", 0.05, "acabamento"), ("Bloco", 0.05, "estrutura"))
SIMPLES = (("Alvenaria", 0.15, "estrutura"),)


def _une(ps):
    return shapely.union_all(list(ps), grid_size=GRADE)


def _so_area(g):  # recorte que só encosta devolve linha junto; aqui ela não conta
    return _une(p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon")


def _corta(a, b):
    return _so_area(shapely.intersection(a, b, grid_size=GRADE))


def _dif(a, b):
    return shapely.symmetric_difference(a, b, grid_size=GRADE).area


def _cria(x, paredes):  # paredes = [(segmento, camadas, invertida)], na ordem de criação
    tipos, gs = {}, []
    for seg, camadas, inv in paredes:
        if camadas is SIMPLES:
            gs.append(_w(x, seg))
            continue
        if camadas not in tipos:
            tipos[camadas] = _tipo(x, camadas, f"T{len(tipos)}")
        gs.append(_wc(x, seg, tipos[camadas], inv=inv))
    return gs


def _camada(regioes, g, i):
    return _une(Polygon(p) for r in regioes[g] if r.indice == i for p in r.poligonos)


def _faixas(seg, camadas, inv):  # {índice: retângulo da camada}, com sobra nas pontas; linha no eixo
    (ax, ay), (bx, by) = seg
    c = math.hypot(bx - ax, by - ay)
    dx, dy = (bx - ax) / c, (by - ay) / c
    y, out = -sum(e for _, e, _ in camadas) / 2, {}
    for i in range(len(camadas))[::-1] if inv else range(len(camadas)):
        out[i] = Polygon(_faixa((ax - dx, ay - dy), (bx + dx, by + dy), y, y + camadas[i][1]))
        y += camadas[i][1]
    return out


def _ladrilho(x, gs, regioes):
    ps = [Polygon(p) for g in gs for r in regioes[g] for p in r.poligonos]
    if not all(p.is_valid and p.area > 1e-8 for p in ps):
        return ["pedaço degenerado"]
    corpos = _une(_corpo(x, g) for g in gs)
    sobra, falta = sum(p.area for p in ps) - corpos.area, _dif(_une(ps), corpos)
    return [f"ladrilho: soma {sobra:+.5f} m², contorno {falta:.5f} m²"] if max(abs(sobra), falta) > TOL else []


def _no_lugar(x, gs, paredes, regioes, soltas=()):
    """`soltas`: par de paredes que não se juntam; uma não altera a outra nem encostada, então ali não há folga."""
    corpos, erros = [_corpo(x, g) for g in gs], []
    for n, (g, (seg, camadas, inv)) in enumerate(zip(gs, paredes)):
        perto = [c.buffer(0.3) for m, c in enumerate(corpos) if m != n and not {n, m} <= set(soltas)]
        longe = _so_area(shapely.difference(corpos[n], _une(perto), grid_size=GRADE))
        assert longe.area > 0.02, "o caso não mede nada nesta parede"
        assert [r.indice for r in regioes[g]] == list(range(len(camadas)))
        for i, faixa in _faixas(seg, camadas, inv).items():
            d = _dif(_corta(_camada(regioes, g, i), longe), _corta(faixa, longe))
            if d > TOL:
                erros.append(f"parede {n}, camada {i}: {d:.5f} m² fora da faixa")
    return erros


def _erros(x, paredes):
    gs = _cria(x, paredes)
    try:
        regioes, _ = _planta(x, gs)
    except shapely.errors.ShapelyError as ex:  # só a do programa: a das contas daqui estoura o teste
        return [f"exceção: {ex}"[:90]]
    return _ladrilho(x, gs, regioes) + _no_lugar(x, gs, paredes, regioes)


# ---- 1. exceção em casa girada ou com ângulos
def test_casa_com_angulos_nao_quebra(novo):  # noqa: F811
    segs = [((3.253, 8.972), (-1.424, 10.848)), ((-1.424, 10.848), (0.75, 13.929)),
            ((5.142, 11.832), (3.253, 8.972)), ((0.761, 9.972), (2.298, 13.191))]
    assert _erros(_abrir(novo), [(s, M, False) for s in segs]) == []


def _casa(semente, modo):  # 4 paredes e uma divisória, coordenadas ao milímetro
    r = random.Random(semente)
    tipos = (M, D, SIM)
    um = r.choice(tipos)
    a, b = r.uniform(3, 6), r.uniform(2.5, 5)
    c = r.uniform(1, a - 1)
    q = [(0, 0), (a, 0), (a, -b), (0, -b)]
    if "angulos" in modo:
        q = [(0, 0), (a, r.uniform(-1, 1)), (a + r.uniform(-1, 1), -b), (r.uniform(-1, .8), -b)]
    segs = [(q[i], q[(i + 1) % 4]) for i in range(4)] + [((c, q[1][1] * c / a), (c, -b))]
    t = 0.0 if "reta" in modo else math.radians(r.uniform(0, 360))
    ox, oy = r.uniform(-20, 20), r.uniform(-20, 20)
    cs, sn = math.cos(t), math.sin(t)
    p = lambda v: (round(ox + v[0] * cs - v[1] * sn, 3), round(oy + v[0] * sn + v[1] * cs, 3))  # noqa: E731
    usa = [um if "1 tipo" in modo else r.choice(tipos) for _ in segs]
    return [((p(s), p(e)), cam, False) for (s, e), cam in zip(segs, usa)]


def _sorteio(novo, modo, sementes):  # noqa: F811
    ruins = {}
    for s in sementes:
        if e := _erros(_abrir(novo), _casa(s, modo)):
            ruins[s] = e
    return ruins


# as sementes soltas quebram hoje; as 12 primeiras são casas comuns, que não podem piorar
@pytest.mark.parametrize("modo,quebram", [("girada, tipos misturados", (58, 73, 96)), ("angulos, 1 tipo", (102,)),
                                          ("angulos, tipos misturados", (102, 124))])
def test_sorteio_de_casas(novo, modo, quebram):  # noqa: F811
    assert _sorteio(novo, modo, (*range(12), *quebram)) == {}


def test_guarda_casa_reta(novo):  # noqa: F811
    assert _sorteio(novo, "reta, tipos misturados", range(12)) == {}


# ---- 2 e 4. camada errada sem aviso
ENCONTROS = {
    # a estrutura da 2ª some da conta e o acabamento cobre a parede inteira
    "no_68_graus": (2, [(((0.0, 0.0), (-3.0, 0.0)), SIMPLES, False), (((3.0, 0.0), (0.0, 0.0)), M, False),
                        (((1.1276077820327735, -2.780018109635103), (0.0, 0.0)), SANDUICHE, True)]),
    # o acabamento de metade de uma parede vai para a outra
    "x_35_graus": (3, [(((3.0, 0.0), (-3.0, 0.0)), F3, False),
                       (((2.4715945144268066, -1.7003589492384594), (-2.4715945144268066, 1.7003589492384594)), F3, True)]),
    # a estrutura para antes do nó: os dois acabamentos viram um pedaço só e o gesso some
    "no_camada_some": (1, [(((0.0, 0.0), (-3.0, 0.0)), M, False), (((3.0, 0.0), (0.0, 0.0)), M, True),
                           (((0.0, 0.0), (1.8897292828993684, -2.330004986551024)), SIMPLES, False)]),
}


@pytest.mark.parametrize("nome", ENCONTROS)
def test_encontro_mantem_cada_camada_na_faixa(novo, nome):  # noqa: F811
    esq, paredes = ENCONTROS[nome]
    assert _erros(_abrir(novo, *ESQ[esq]), paredes) == []


@pytest.mark.parametrize("nome", ("no_68_graus", "x_35_graus"))
def test_guarda_encontro_vizinho(novo, nome):  # noqa: F811  o mesmo encontro, com a ponta solta da última 3 cm mais longe
    esq, paredes = ENCONTROS[nome]
    ((ax, ay), b), camadas, inv = paredes[-1]
    paredes = [*paredes[:-1], (((ax * 1.01, ay * 1.01), b), camadas, inv)]
    assert _erros(_abrir(novo, *ESQ[esq]), paredes) == []


# ---- 3. "não juntar" num canto de cômodo fechado
CANTOS = [(0.0, 0.0), (4.0, 0.0), (4.0, -3.0), (0.0, -3.0)]  # a 1ª camada (2 cm) fica para dentro da sala


def _sala(giro):
    c, s = math.cos(math.radians(giro)), math.sin(math.radians(giro))
    q = [(x * c - y * s, x * s + y * c) for x, y in CANTOS]
    return [((q[i], q[(i + 1) % 4]), M, False) for i in range(4)]


def _aneis():  # camada i da sala toda junta: anel entre dois retângulos
    def ret(o):
        return box(-o, -3 - o, 4 + o, o)
    lim = (-.095, -.075, .065, .095)
    return [ret(q).difference(ret(p)) for p, q in zip(lim, lim[1:])]


def _confere_sala(x, gs, paredes, giro, canto=None, soltas=()):
    regioes, _ = _planta(x, gs)
    erros = _no_lugar(x, gs, paredes, regioes, soltas)  # sem folga entre as soltas: faixa reta até a ponta do corpo
    fora = box(-9, -9, 9, 9)
    if canto is not None:
        cx, cy = CANTOS[canto]
        fora = fora.difference(box(cx - .3, cy - .3, cx + .3, cy + .3))
    for i, anel in enumerate(_aneis()):  # os outros cantos continuam juntos
        tem = rotate(_une(_camada(regioes, g, i) for g in gs), -giro, origin=(0, 0))
        d = _dif(_corta(tem, fora), _corta(anel, fora))
        if d > TOL:
            erros.append(f"camada {i} dos outros cantos: {d:.5f} m²")
    return erros


@pytest.mark.parametrize("giro", (0, 37))
@pytest.mark.parametrize("ponta", ("inicio", "fim"))
@pytest.mark.parametrize("n", range(4))
def test_nao_juntar_em_comodo_fechado_corta_reto(novo, n, ponta, giro):  # noqa: F811
    x, paredes = _abrir(novo), _sala(giro)
    gs = _cria(x, paredes)
    J.nao_juntar(x.s, x.h, gs[n], ponta)
    canto = (n + 1) % 4 if ponta == "fim" else n
    soltas = ((canto - 1) % 4, canto)
    for m in soltas:
        (p1, p2), _, _ = paredes[m]
        jan = Polygon(_faixa(p1, p2, -.095, .095)).intersection(shapely.Point(paredes[canto][0][0]).buffer(.5))
        assert jan.difference(_corpo(x, gs[m])).area < TOL, "o corpo já deveria ser reto no canto bloqueado (S04c)"
    assert _confere_sala(x, gs, paredes, giro, canto, soltas) == []


@pytest.mark.parametrize("giro", (0, 37))
def test_guarda_sala_toda_junta(novo, giro):  # noqa: F811
    x, paredes = _abrir(novo), _sala(giro)
    assert _confere_sala(x, _cria(x, paredes), paredes, giro) == []


def test_guarda_canto_solto_so_com_as_duas(novo):  # noqa: F811
    x, paredes = _abrir(novo), _sala(0)[:2]
    gs = _cria(x, paredes)
    J.nao_juntar(x.s, x.h, gs[0], "fim")
    assert _no_lugar(x, gs, paredes, _planta(x, gs)[0], (0, 1)) == []
