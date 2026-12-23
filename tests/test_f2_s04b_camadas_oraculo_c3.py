# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04b, 2ª volta do cartão C (Opus; só o Opus edita): recheque em `revisao-opus-camadas-c.md`.
  nó de 3 pontas, 1 parede em camadas e 2 simples: as camadas somam a união dos corpos, sem buraco;
  sala triangular com um canto bloqueado: as duas do canto têm vizinha em comum, mas uma não altera a outra.
Critérios de área em test_f2_s04b_camadas_oraculo_c2. `test_guarda_*` já passa e não pode piorar com a correção."""
import math

import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import juncoes as J
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import M, _tipo, _wc
from test_f2_s04b_camadas_oraculo_c import _planta
from test_f2_s04b_camadas_oraculo_c2 import SIMPLES, _cria, _ladrilho, _no_lugar
from test_f2_s04c_oraculo import _abrir, _w


def _no(novo, pos, ang, e1, e2):  # noqa: F811  paredes 0 e 1 em linha, a 2 desce a `ang` graus da 1
    x, t = _abrir(novo), math.radians(ang)
    segs = [((-3.0, 0.0), (0.0, 0.0)), ((0.0, 0.0), (3.0, 0.0)), ((0.0, 0.0), (3 * math.cos(t), -3 * math.sin(t)))]
    esp = iter((e1, e2))  # das simples, na ordem de criação
    gs = [_wc(x, s, _tipo(x)) if n == pos else _w(x, s, next(esp)) for n, s in enumerate(segs)]
    return _ladrilho(x, gs, _planta(x, gs)[0])


@pytest.mark.parametrize("e1,e2", [(0.25, 0.15), (0.15, 0.25), (0.25, 0.25), (0.09, 0.15)])
@pytest.mark.parametrize("ang", (90, 60, 135))
@pytest.mark.parametrize("pos", range(3))
def test_no_de_3_com_uma_em_camadas_sem_buraco(novo, pos, ang, e1, e2):  # noqa: F811
    assert _no(novo, pos, ang, e1, e2) == []


TRI = [(0.0, 0.0), (4.0, 0.0), (1.0, -3.5)]


@pytest.mark.parametrize("ponta", ("inicio", "fim"))
@pytest.mark.parametrize("n", range(3))
@pytest.mark.parametrize("camadas", [(M, M, M), (M, SIMPLES, SIMPLES), (SIMPLES, M, SIMPLES), (SIMPLES, SIMPLES, M)],
                         ids=("todas", "so_a_0", "so_a_1", "so_a_2"))
def test_guarda_triangulo_com_canto_bloqueado(novo, camadas, n, ponta):  # noqa: F811
    x = _abrir(novo)
    paredes = [((TRI[i], TRI[(i + 1) % 3]), camadas[i], False) for i in range(3)]
    gs = _cria(x, paredes)
    J.nao_juntar(x.s, x.h, gs[n], ponta)
    canto = (n + 1) % 3 if ponta == "fim" else n
    assert _no_lugar(x, gs, paredes, _planta(x, gs)[0], ((canto - 1) % 3, canto)) == []
