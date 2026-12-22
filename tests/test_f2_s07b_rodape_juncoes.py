# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S07b rodape com paredes juntadas (como a ferramenta cria) e registro ausente."""
import pytest
from openbim_app import edicao as ED
from openbim_app import paredes as PA
from openbim_app import rodapes as RO
from shapely.geometry import Polygon
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s07b_rodape_oraculo import H, RETO, _anel, _manchas, _niveis, _volume


def test_quina_aguda_com_paredes_juntadas(novo):
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    q = ((0.0, 0.0), (4.0, 0.0), (2.0, 2.5))
    ws = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp), juntar=True) for a, b in zip(q, q[1:] + q[:1])]
    gs = RO.criar(x.s, x.h, RO.faces_do_comodo(f, n0, (2.0, 1.0)), fabrica=RETO)
    dentro = Polygon(q).buffer(-0.075, join_style=2)
    assert _volume(f, gs) == pytest.approx(_anel(dentro.exterior.coords) * H, rel=1e-3)
    [fora] = RO.criar(x.s, x.h, (RO.face_da_parede(f, ws[0], (2.0, -1.0)),), fabrica=RETO)
    [m] = _manchas(f, fora)  # 0,09 (frente do rodape) / tan(metade de 51,34 graus)
    assert (m[0], m[2]) == pytest.approx((-0.1873, 4.1873), abs=1e-4)
    # sem registro no .obim nao regrava: recusa em vez de mudar so o nome e o tipo
    outro = RO.criar_tipo(x.s, x.h, "Alto", "reto", 0.15, 0.02, 0.0, "MDF")
    with x.s.escrever(espera=0.2) as esc:
        with x.h.transacao(esc, rotulo="teste") as t:
            t.lado.apagar(RO.COLECAO, RO._cod(fora))
    antes = x.foto()
    with pytest.raises(RO.RodapeInvalido, match="registro"):
        RO.mudar(x.s, x.h, [fora], tipo=outro)
    with pytest.raises(RO.RodapeInvalido, match="registro"):
        RO.editar_tipo(x.s, x.h, RO.ler(f, fora).tipo, altura=0.1)
    assert x.foto() == antes


def test_mover_parede_estica_vizinhas_e_os_quatro_rodapes_acompanham(novo):
    f = casa()  # MILLIMETRE
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    tp = PA.criar_tipo(x.s, x.h, "Alv 15", 0.15, "Alvenaria")
    q = ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0))
    ws = [PA.criar(x.s, x.h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp), juntar=True) for a, b in zip(q, q[1:] + q[:1])]
    gs = RO.criar(x.s, x.h, RO.faces_do_comodo(f, n0, (2.0, 1.5)), fabrica=RETO)
    assert len(gs) == 4
    ED.mover(x.s, x.h, [ws[1]], (1.0, 0.0, 0.0))  # direita vai a x=5; baixo e cima esticam
    dentro = Polygon(((0.0, 0.0), (5.0, 0.0), (5.0, 3.0), (0.0, 3.0))).buffer(-0.075, join_style=2)
    assert _volume(f, gs) == pytest.approx(_anel(dentro.exterior.coords) * H, rel=1e-3)
    assert max(m[2] for g in gs for m in _manchas(f, g)) == pytest.approx(4.925, abs=1e-4)
