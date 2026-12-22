# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07b rodape D (motor): quina de 45 graus com paredes de espessuras diferentes, ao criar. Mede a geometria gerada."""
import math

import numpy
import pytest
from openbim_app import paredes as PA
from shapely.geometry import Polygon
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s07b_rodape_oraculo import E, H, RETO, _forma, _niveis, _ro, _volume

CHANFRO = ((0.0, 0.0), (4.0, 0.0), (6.0, 2.0), (6.0, 5.0), (0.0, 5.0))  # eixos, anti-horario; a parede 1 e a inclinada
FORA = ((2.0, -1.0), (6.0, 0.0), (7.0, 4.0), (3.0, 7.0), (-1.0, 3.0))  # um ponto por fora de cada parede


def sala_chanfrada(novo, esp_inclinada):
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tipos = {e: PA.criar_tipo(x.s, x.h, f"Alv {round(e * 100)}", e, "Alvenaria") for e in (0.10, 0.15, 0.25)}
    esps = [0.15, esp_inclinada, 0.15, 0.15, 0.15]
    ws = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, e, "eixo", tipos[e]), juntar=True)
          for a, b, e in zip(CHANFRO, CHANFRO[1:] + CHANFRO[:1], esps)]
    return x, n0, tipos, ws


def por_rodapes(x, n0, ws, onde):
    """Uma peca por parede, na ordem de `ws`."""
    RO = _ro()
    if onde == "fora":
        return [RO.criar(x.s, x.h, (RO.face_da_parede(x.f, w, p),), fabrica=RETO)[0] for w, p in zip(ws, FORA)]
    gs = {RO.ler(x.f, g).parede: g for g in RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, (3.0, 3.0)), fabrica=RETO)}
    return [gs[w] for w in ws]


def _quinas(esps, onde):
    """Encontro das faces vizinhas: contas com as retas dos eixos afastadas de meia espessura, sem usar o programa."""
    sinal, retas = (1 if onde == "dentro" else -1), []
    for a, b, e in zip(CHANFRO, CHANFRO[1:] + CHANFRO[:1], esps):
        u = (numpy.array(b) - a) / math.dist(a, b)
        m = numpy.array((-u[1], u[0])) * sinal  # do eixo para o lado do rodape
        retas.append((m, float(m @ a) + e / 2.0))
    return [numpy.linalg.solve([retas[i - 1][0], retas[i][0]], [retas[i - 1][1], retas[i][1]]) for i in range(len(retas))]


def confere_volta(x, gs, esps, onde):
    """Cada peca vai de quina a quina na face da parede, e a volta inteira fecha em meia-esquadria."""
    q = _quinas(esps, onde)
    for i, g in enumerate(gs):
        a, b = q[i], q[(i + 1) % len(q)]
        u = (b - a) / math.dist(a, b)
        v = _forma(x.f, g)[0][:, :2] - a
        na_face = v[abs(v @ (-u[1], u[0])) < 1e-5] @ u
        assert (na_face.min(), na_face.max()) == pytest.approx((0.0, math.dist(a, b)), abs=2e-5), f"parede {i}, {onde}"
    p = Polygon(q)
    anel = abs(p.buffer(E if onde == "fora" else -E, join_style=2).area - p.area)
    assert _volume(x.f, gs) == pytest.approx(anel * H, rel=1e-4)


@pytest.mark.parametrize("onde", ["dentro", "fora"])
@pytest.mark.parametrize("esp", [0.10, 0.15, 0.25])
def test_criar_em_quina_de_45_com_espessura_diferente(novo, esp, onde):
    x, n0, _tipos, ws = sala_chanfrada(novo, esp)
    confere_volta(x, por_rodapes(x, n0, ws, onde), [0.15, esp, 0.15, 0.15, 0.15], onde)
    valido(x.f)
