"""Oraculo T2 (N4): testes unitarios em Python puro para ``openbim_app.viewport.corte_3d``.

Contratos de assinatura adotados (o implementador deve segui-los):
- ``caixa_inicial(mn, mx) -> (novo_mn, novo_mx)``
    Recebe ``mn=(xmin, ymin, zmin)`` e ``mx=(xmax, ymax, zmax)`` (tuplas/listas de 3 floats)
    e retorna ``((xmin', ymin', zmin'), (xmax', ymax', zmax'))`` com folga
    ``max(0.01 * diagonal, 0.01)`` em cada lado.
- ``planos_da_caixa(mn, mx) -> list[tuple[float, float, float, float]]``
    Retorna 6 planos ``(nx, ny, nz, d)`` na ordem das faces
    ``0: xmin, 1: xmax, 2: ymin, 3: ymax, 4: zmin, 5: zmax``, na convencao
    ``nx*px + ny*py + nz*pz + d >= 0`` para pontos mantidos, com normais unitarias.
- ``contorno_e_alcas(mn, mx, alca_ativa=None) -> (segmentos, cores)``
    Retorna ``segmentos`` (sequencia de 36 segmentos ``((x1, y1, z1), (x2, y2, z2))``:
    12 arestas da caixa + 4 segmentos por face formando o quadrado da alca de lado
    ``0.15 * min(dim1, dim2)`` centrado na face) e ``cores`` (sequencia de 36 triplas
    ``(r, g, b)`` em ``[0.0, 1.0]``). ``alca_ativa`` e ``None`` ou inteiro ``0..5``;
    quando definida, os 4 segmentos da face ativa tem cor diferente dos demais.
- ``alca_em(raio, mn, mx) -> int | None``
    ``raio = (origem, direcao)``, onde ``origem=(ox, oy, oz)`` e ``direcao=(dx, dy, dz)``
    unitaria. Retorna o indice da face ``0..5`` de menor ``t > 0`` cuja intersecao cai
    no quadrado da alca aumentado em 50% (lado ``0.225 * min_dim``) e cuja face nao
    esta vista de lado (``|cos| >= 0.05``); caso contrario, ``None``.
- ``arrastar(face, mn, mx, raio_inicio, raio_atual, limites) -> (novo_mn, novo_mx)``
    ``face`` em ``0..5``, ``limites = (lim_mn, lim_mx)`` da caixa inicial. Move apenas
    a coordenada da face ao longo do eixo pelo ponto mais proximo entre ``raio_atual``
    e a reta pelo ponto agarrado em ``raio_inicio``; nao move se ``|cos| > 0.98``;
    limita dentro de ``limites`` e mantem vao minimo ``max(0.01 * ext_inicial, 0.01)``.
- ``plano_de_dois_pontos(p1, p2, camera) -> tuple[float, float, float, float] | None``
    Plano vertical (``nz == 0``) com normal unitaria horizontal pela reta de ``p1`` a
    ``p2`` em planta (``z`` ignorado), com ``camera`` no lado removido (``< 0``).
    Retorna ``None`` se o comprimento em planta for menor que ``0.01``.
- ``ponto_do_clique(raio, ponto_no_modelo, z_ref) -> tuple[float, float, float] | None``
    Retorna ``ponto_no_modelo`` quando nao for ``None``; senao, intersecao de ``raio``
    com ``z = z_ref``. Raio quase horizontal (``|dz| < 0.05``) sem acerto no modelo
    retorna ``None``.
- ``fora_do_corte(caixa_obj, planos) -> bool``
    ``caixa_obj = (mn, mx)``, ``planos`` lista de ``(nx, ny, nz, d)``. Retorna ``True``
    somente quando toda a caixa esta no lado removido (``< 0``) de ao menos um plano.

Lista de mutantes mortos pelos testes:
- ``caixa_inicial``: folga fixa sem considerar ``0.01 * diagonal``; folga zero em caixa degenerada sem minimo ``0.01``; sinal trocado na expansao de ``mn`` ou ``mx``.
- ``planos_da_caixa``: normal invertida (descarta o centro); ``d`` com sinal errado; troca de eixo em alguma face; normal nao unitaria.
- ``contorno_e_alcas``: numero errado de arestas ou segmentos de alca; lado da alca usando maior dimensao da face em vez da menor ou fator diferente de 15%; cor da alca ativa igual a das inativas; cor fora de ``[0, 1]``.
- ``alca_em``: esquecer aumento de 50% na area da alca; aceitar face vista de lado (``|cos| < 0.05``); devolver face de maior ``t`` em vez de menor ``t``; aceitar intersecao atras da camera (``t < 0``).
- ``arrastar``: usar coordenada bruta da origem do raio sem reta mais proxima; mover quando ``|cos| > 0.98``; ultrapassar ``limites`` da caixa inicial; invadir face oposta ou violar vao minimo (1% ou 0.01).
- ``plano_de_dois_pontos``: normal com ``nz != 0``; considerar ``dz`` no teste de distancia minima ``0.01``; orientar plano com camera no lado mantido; retornar plano nao normalizado.
- ``ponto_do_clique``: ignorar ``ponto_no_modelo``; rejeitar ``ponto_no_modelo`` quando raio e horizontal; calcular intersecao com ``z = z_ref`` errada; nao retornar ``None`` quando ``|dz| < 0.05`` e sem ponto no modelo.
- ``fora_do_corte``: retornar ``True`` para caixa parcial (cruzando o plano); testar apenas centro da caixa; ignorar planos inclinados; retornar ``True`` com lista de planos vazia.
"""

from __future__ import annotations

import math
import pytest


@pytest.fixture
def corte_3d():
    """Importa o modulo sob teste dentro da fixture (ausencia deve falhar)."""
    from openbim_app.viewport import corte_3d as mod

    return mod


def _aplica_plano(plano, p):
    nx, ny, nz, d = plano
    return nx * p[0] + ny * p[1] + nz * p[2] + d


def _mantido(planos, p):
    return all(_aplica_plano(pl, p) >= -1e-9 for pl in planos)


def _norma(v):
    return math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)


# ---------------------------------------------------------------------------
# caixa_inicial
# ---------------------------------------------------------------------------


def test_caixa_inicial_folga_proporcional_a_diagonal(corte_3d):
    mn = (0.0, 0.0, 0.0)
    mx = (3.0, 4.0, 0.0)  # diagonal = 5.0 -> 0.01 * 5.0 = 0.05 > 0.01
    n_mn, n_mx = corte_3d.caixa_inicial(mn, mx)

    assert n_mn == pytest.approx((-0.05, -0.05, -0.05), abs=1e-9)
    assert n_mx == pytest.approx((3.05, 4.05, 0.05), abs=1e-9)
    # Contem integralmente a caixa original
    for i in range(3):
        assert n_mn[i] < mn[i]
        assert n_mx[i] > mx[i]


def test_caixa_inicial_folga_minima_em_caixa_pequena_ou_degenerada(corte_3d):
    # Diagonal = 0.5 -> 0.01 * 0.5 = 0.005 < 0.01 -> folga deve ser 0.01
    n_mn, n_mx = corte_3d.caixa_inicial((1.0, 2.0, 3.0), (1.3, 2.4, 3.0))
    assert n_mn == pytest.approx((0.99, 1.99, 2.99), abs=1e-9)
    assert n_mx == pytest.approx((1.31, 2.41, 3.01), abs=1e-9)

    # Caixa degenerada em um ponto: diagonal = 0 -> folga 0.01
    p_mn, p_mx = corte_3d.caixa_inicial((5.0, 5.0, 5.0), (5.0, 5.0, 5.0))
    assert p_mn == pytest.approx((4.99, 4.99, 4.99), abs=1e-9)
    assert p_mx == pytest.approx((5.01, 5.01, 5.01), abs=1e-9)


# ---------------------------------------------------------------------------
# planos_da_caixa
# ---------------------------------------------------------------------------


def test_planos_da_caixa_centro_mantido_e_fora_descartado(corte_3d):
    mn = (1.0, 2.0, 3.0)
    mx = (5.0, 8.0, 9.0)
    planos = corte_3d.planos_da_caixa(mn, mx)

    assert len(planos) == 6
    for nx, ny, nz, _d in planos:
        assert math.hypot(nx, math.hypot(ny, nz)) == pytest.approx(1.0, abs=1e-9)

    centro = (3.0, 5.0, 6.0)
    assert _mantido(planos, centro)

    # Pontos exatamente sobre as faces sao mantidos (>= 0)
    assert _mantido(planos, (1.0, 5.0, 6.0))
    assert _mantido(planos, (5.0, 5.0, 6.0))

    # Um ponto fora de cada face deve ser descartado (< 0 em exatamente um plano)
    pontos_fora = [
        (0.9, 5.0, 6.0),
        (5.1, 5.0, 6.0),
        (3.0, 1.9, 6.0),
        (3.0, 8.1, 6.0),
        (3.0, 5.0, 2.9),
        (3.0, 5.0, 9.1),
    ]
    for pt in pontos_fora:
        falhas = [pl for pl in planos if _aplica_plano(pl, pt) < -1e-9]
        assert len(falhas) == 1


# ---------------------------------------------------------------------------
# contorno_e_alcas
# ---------------------------------------------------------------------------


def test_contorno_e_alcas_geometria_e_cores(corte_3d):
    mn = (0.0, 0.0, 0.0)
    mx = (10.0, 20.0, 4.0)

    segs_sem, cores_sem = corte_3d.contorno_e_alcas(mn, mx, None)
    assert len(segs_sem) == 36
    assert len(cores_sem) == 36

    for r, g, b in cores_sem:
        assert 0.0 <= r <= 1.0
        assert 0.0 <= g <= 1.0
        assert 0.0 <= b <= 1.0

    # Verifica os 4 segmentos de cada face e o tamanho do quadrado = 15% da menor dimensao
    # Faces 0/1 (x=0, x=10): dims 20x4 -> min=4 -> lado = 0.6, centro (x, 10, 2)
    # Faces 2/3 (y=0, y=20): dims 10x4 -> min=4 -> lado = 0.6, centro (5, y, 2)
    # Faces 4/5 (z=0, z=4):  dims 10x20 -> min=10 -> lado = 1.5, centro (5, 10, z)
    esperado_faces = [
        (0, 0.0, (10.0, 2.0), 0.6),
        (0, 10.0, (10.0, 2.0), 0.6),
        (1, 0.0, (5.0, 2.0), 0.6),
        (1, 20.0, (5.0, 2.0), 0.6),
        (2, 0.0, (5.0, 10.0), 1.5),
        (2, 4.0, (5.0, 10.0), 1.5),
    ]

    def _segmentos_da_face(segs, cores, eixo, coord):
        out = []
        for s, c in zip(segs, cores):
            p1, p2 = s
            if abs(p1[eixo] - coord) < 1e-6 and abs(p2[eixo] - coord) < 1e-6:
                comp = math.dist(p1, p2)
                # Exclui arestas da caixa (que tem comprimento 4, 10 ou 20)
                if comp < 2.0:
                    out.append((s, c, comp))
        return out

    cores_inativas = set()
    for eixo, coord, _centro, lado in esperado_faces:
        achados = _segmentos_da_face(segs_sem, cores_sem, eixo, coord)
        assert len(achados) == 4
        for _s, cor, comp in achados:
            assert comp == pytest.approx(lado, abs=1e-6)
            cores_inativas.add(tuple(cor))
    assert len(cores_inativas) == 1

    # Com alca_ativa = 3 (ymax), apenas os 4 segmentos da face 3 mudam de cor
    segs_act, cores_act = corte_3d.contorno_e_alcas(mn, mx, 3)
    assert len(segs_act) == 36
    assert len(cores_act) == 36

    achados_ativa = _segmentos_da_face(segs_act, cores_act, 1, 20.0)
    assert len(achados_ativa) == 4
    cores_face_ativa = {tuple(c) for _s, c, _comp in achados_ativa}
    assert len(cores_face_ativa) == 1
    assert cores_face_ativa != cores_inativas

    # Demais faces continuam com a cor inativa
    achados_outra = _segmentos_da_face(segs_act, cores_act, 0, 0.0)
    assert {tuple(c) for _s, c, _comp in achados_outra} == cores_inativas


# ---------------------------------------------------------------------------
# alca_em
# ---------------------------------------------------------------------------


def test_alca_em_acerta_erra_lado_e_menor_t(corte_3d):
    mn = (0.0, 0.0, 0.0)
    mx = (10.0, 10.0, 10.0)
    # Lado da alca = 1.5 (meio-lado 0.75); +50% = 2.25 (meio-lado 1.125 -> [3.875, 6.125])

    # Acerta na margem do aumento de 50% (5.9 esta fora de 5.75, mas dentro de 6.125)
    assert corte_3d.alca_em(((5.0, 5.9, -5.0), (0.0, 0.0, 1.0)), mn, mx) == 4  # zmin

    # Erra fora do quadrado aumentado em 50%
    assert corte_3d.alca_em(((5.0, 6.5, -5.0), (0.0, 0.0, 1.0)), mn, mx) is None

    # Erra quando todas as intersecoes estao atras da camera (t < 0)
    assert corte_3d.alca_em(((20.0, 5.0, 5.0), (1.0, 0.0, 0.0)), mn, mx) is None

    # Duas alcas na mesma linha de visao: devolve a de menor t
    assert corte_3d.alca_em(((20.0, 5.0, 5.0), (-1.0, 0.0, 0.0)), mn, mx) == 1  # xmax
    assert corte_3d.alca_em(((-10.0, 5.0, 5.0), (1.0, 0.0, 0.0)), mn, mx) == 0  # xmin

    # Face vista de lado (|cos| = 0.02 < 0.05) passando pelo centro (0, 5, 5) nao acerta
    dx = 0.02
    dz = math.sqrt(1.0 - dx * dx)
    origem_lado = (-dx, 5.0, 5.0 - dz)  # em t=1.0 passa em (0, 5, 5)
    assert corte_3d.alca_em((origem_lado, (dx, 0.0, dz)), mn, mx) is None


# ---------------------------------------------------------------------------
# arrastar
# ---------------------------------------------------------------------------


def test_arrastar_distancia_limites_vao_minimo_e_raio_paralelo(corte_3d):
    mn = (0.0, 0.0, 0.0)
    mx = (10.0, 10.0, 10.0)
    limites = ((0.0, 0.0, 0.0), (10.0, 10.0, 10.0))  # vao_min = 0.1

    d_diag = (-1.0 / math.sqrt(2.0), -1.0 / math.sqrt(2.0), 0.0)
    raio_ini = ((15.0, 15.0, 5.0), d_diag)  # agarra xmax=10 em (10, 10, 5)

    # Raio atual inclinado passando por (7, 10, 5): deslocamento esperado = -3.0 -> xmax = 7.0
    n_mn, n_mx = corte_3d.arrastar(1, mn, mx, raio_ini, ((12.0, 15.0, 5.0), d_diag), limites)
    assert n_mn == pytest.approx(mn, abs=1e-9)
    assert n_mx == pytest.approx((7.0, 10.0, 10.0), abs=1e-9)

    # Limite superior da caixa inicial (nao passa de 10.0)
    _, n_mx_sup = corte_3d.arrastar(
        1, mn, mx, raio_ini, ((15.0, 15.0, 5.0), (0.0, -1.0, 0.0)), limites
    )
    assert n_mx_sup[0] == pytest.approx(10.0, abs=1e-9)

    # Limite inferior respeitando vao minimo de 1% (0.1) em relacao a face oposta (0.0)
    _, n_mx_inf = corte_3d.arrastar(
        1, mn, mx, raio_ini, ((-5.0, 15.0, 5.0), (0.0, -1.0, 0.0)), limites
    )
    assert n_mx_inf[0] == pytest.approx(0.1, abs=1e-9)

    # Vao minimo absoluto de 0.01 quando 1% da extensao inicial e menor que 0.01
    lim_peq = ((0.0, 0.0, 0.0), (0.5, 0.5, 0.5))
    r_peq = ((1.0, 0.75, 0.25), d_diag)
    _, n_mx_peq = corte_3d.arrastar(
        1, (0.0, 0.0, 0.0), (0.5, 0.5, 0.5), r_peq, ((-1.0, 1.0, 0.25), (0.0, -1.0, 0.0)), lim_peq
    )
    assert n_mx_peq[0] == pytest.approx(0.01, abs=1e-9)

    # Raio quase paralelo ao eixo X (|cos| = 0.99 > 0.98) nao move
    d_par = (0.99, math.sqrt(1.0 - 0.99 * 0.99), 0.0)
    n_mn_par, n_mx_par = corte_3d.arrastar(1, mn, mx, raio_ini, ((0.0, 10.0, 5.0), d_par), limites)
    assert n_mn_par == pytest.approx(mn, abs=1e-9)
    assert n_mx_par == pytest.approx(mx, abs=1e-9)


# ---------------------------------------------------------------------------
# plano_de_dois_pontos
# ---------------------------------------------------------------------------


def test_plano_de_dois_pontos_vertical_camera_removida_e_recusa_curto(corte_3d):
    # Reta em planta ao longo de X (y=2), mesmo com z diferentes
    plano = corte_3d.plano_de_dois_pontos((1.0, 2.0, 0.0), (5.0, 2.0, 10.0), (3.0, 6.0, 4.0))
    assert plano is not None
    nx, ny, nz, d = plano

    assert nz == pytest.approx(0.0, abs=1e-9)
    assert math.hypot(nx, ny) == pytest.approx(1.0, abs=1e-9)
    # Passa por p1 e p2
    assert _aplica_plano(plano, (1.0, 2.0, 0.0)) == pytest.approx(0.0, abs=1e-9)
    assert _aplica_plano(plano, (5.0, 2.0, 10.0)) == pytest.approx(0.0, abs=1e-9)
    # Camera em y=6 fica no lado removido (< 0); lado oposto y=-1 fica mantido (> 0)
    assert _aplica_plano(plano, (3.0, 6.0, 4.0)) < 0.0
    assert _aplica_plano(plano, (3.0, -1.0, 4.0)) > 0.0

    # Recusa se distancia em planta < 0.01, mesmo que diferenca em z seja grande
    assert corte_3d.plano_de_dois_pontos((1.0, 2.0, 0.0), (1.005, 2.0, 20.0), (0.0, 0.0, 0.0)) is None


# ---------------------------------------------------------------------------
# ponto_do_clique
# ---------------------------------------------------------------------------


def test_ponto_do_clique_com_e_sem_modelo_e_raio_horizontal(corte_3d):
    # Com acerto no modelo, usa o ponto mesmo se o raio for horizontal
    raio_horiz = ((0.0, 0.0, 5.0), (1.0, 0.0, 0.0))
    assert corte_3d.ponto_do_clique(raio_horiz, (1.0, 2.0, 3.0), 0.0) == pytest.approx(
        (1.0, 2.0, 3.0), abs=1e-9
    )

    # Sem acerto no modelo, intercepta z = z_ref
    raio_inclinado = ((2.0, 3.0, 10.0), (0.6, 0.0, -0.8))  # t = (2 - 10) / -0.8 = 10
    pt = corte_3d.ponto_do_clique(raio_inclinado, None, 2.0)
    assert pt == pytest.approx((8.0, 3.0, 2.0), abs=1e-9)

    # Sem acerto no modelo e raio quase horizontal (|dz| = 0.03 < 0.05) -> None
    dz = -0.03
    dx = math.sqrt(1.0 - dz * dz)
    assert corte_3d.ponto_do_clique(((0.0, 0.0, 10.0), (dx, 0.0, dz)), None, 0.0) is None


# ---------------------------------------------------------------------------
# fora_do_corte
# ---------------------------------------------------------------------------


def test_fora_do_corte_dentro_parcial_e_fora(corte_3d):
    planos_caixa = corte_3d.planos_da_caixa((0.0, 0.0, 0.0), (10.0, 10.0, 10.0))

    assert corte_3d.fora_do_corte(((2.0, 2.0, 2.0), (4.0, 4.0, 4.0)), []) is False
    assert corte_3d.fora_do_corte(((2.0, 2.0, 2.0), (4.0, 4.0, 4.0)), planos_caixa) is False
    assert corte_3d.fora_do_corte(((-1.0, 2.0, 2.0), (1.0, 4.0, 4.0)), planos_caixa) is False
    assert corte_3d.fora_do_corte(((-3.0, 2.0, 2.0), (-1.0, 4.0, 4.0)), planos_caixa) is True

    # Plano inclinado: x + y >= 5
    inv = 1.0 / math.sqrt(2.0)
    plano_diag = [(inv, inv, 0.0, -5.0 * inv)]
    assert corte_3d.fora_do_corte(((0.0, 0.0, 0.0), (2.0, 2.0, 2.0)), plano_diag) is True
    assert corte_3d.fora_do_corte(((2.0, 2.0, 0.0), (4.0, 4.0, 2.0)), plano_diag) is False
