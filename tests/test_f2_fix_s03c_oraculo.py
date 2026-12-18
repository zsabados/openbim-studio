# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-FIX-S03C (lote Opus V2D5): rotulos dos eixos no 3D nao se sobrepoem (zoom out empilhava tudo num ponto).
CONTRATO (soma ao do C7b/C7c):
  1. Nenhum par de rotulos visiveis se sobrepoe: geometry() de quaisquer 2 visiveis nao se intersecta.
  2. Ordem estavel: percorre rotulos_eixos() na ordem; um rotulo que sobreporia outro JA visivel some.
     Vence o primeiro da ordem (grade U, depois V: A, B, C, D, 1, 2, 3). Rotulo escondido nao ocupa lugar.
  3. Sem sobreposicao todos aparecem (dentro da superficie); a regra recalcula a cada reposicionamento:
     zoom in que separa faz os escondidos voltarem.
  4. Regras do C7c continuam: fora da superficie some; fechar() esconde tudo."""
import numpy as np

from test_f2_s03_c7b_oraculo import pn, seg  # noqa: F401  (pn: fixture)
from test_f1_s07_n6a_oraculo import qapp  # noqa: F401
from test_f2_s03_c7c_oraculo import visiveis

TRES = [(n, (x, 0.0, 0.0), (x, 6.0, 0.0)) for n, x in (("A", 0.0), ("B", 4.0), ("C", 8.0))]


def _em(pos):  # projecao fixa por indice do rotulo
    return lambda pts: np.array([pos[i] for i in range(len(pts))], float).reshape(-1, 2)


def _textos(p):
    return [w.text() for w in visiveis(p)]


def _sem_sobreposicao(p):
    v = visiveis(p)
    for i, a in enumerate(v):
        for b in v[i + 1:]:
            assert not a.geometry().intersects(b.geometry()), f"{a.text()} sobrepoe {b.text()}"


def test_01_tres_eixos_no_mesmo_ponto_um_visivel_e_o_primeiro(pn):
    pn.definir_eixos(TRES, [0.0])
    pn._cena.projetar = _em([(100.0, 100.0)] * 3)
    pn._reposicionar_rotulos_eixos()
    assert _textos(pn) == ["A"], "empilhados: so o primeiro da ordem"


def test_02_tres_eixos_espacados_200px_todos_visiveis(pn):
    pn.definir_eixos(TRES, [0.0])
    assert pn._superficies[0].rect().width() > 480
    pn._cena.projetar = _em([(50.0, 100.0), (250.0, 100.0), (450.0, 100.0)])
    pn._reposicionar_rotulos_eixos()
    assert sorted(_textos(pn)) == ["A", "B", "C"]
    _sem_sobreposicao(pn)


def test_03_grade_inteira_empilhada_um_so(pn):
    pn.definir_eixos(seg((0.0,)), [0.0])
    pn._cena.projetar = lambda p: np.full((len(p), 2), 50.0)
    pn._reposicionar_rotulos_eixos()
    assert _textos(pn) == ["A"]


def test_04_zoom_que_separa_faz_voltar(pn):
    pn.definir_eixos(seg((0.0,)), [0.0])
    n = len(pn.rotulos_eixos())
    pn._cena.projetar = lambda p: np.full((len(p), 2), 50.0)  # zoom out: tudo no mesmo pixel
    pn._reposicionar_rotulos_eixos()
    assert len(visiveis(pn)) == 1
    pn._cena.projetar = lambda p: np.c_[40.0 + 70.0 * np.arange(len(p)), np.full(len(p), 50.0)]  # zoom in
    pn._reposicionar_rotulos_eixos()
    assert sorted(_textos(pn)) == sorted(nome for nome, _ in pn.rotulos_eixos()) and len(visiveis(pn)) == n
    _sem_sobreposicao(pn)
    pn._cena.projetar = lambda p: np.full((len(p), 2), 50.0)  # zoom out de novo
    pn._reposicionar_rotulos_eixos()
    assert _textos(pn) == ["A"]


def test_05_grupos_vence_o_primeiro_de_cada_e_ninguem_sobrepoe(pn):
    pn.definir_eixos(seg((0.0,)), [0.0])  # ordem: A B C D 1 2 3
    assert [n for n, _ in pn.rotulos_eixos()] == ["A", "B", "C", "D", "1", "2", "3"]
    pn._cena.projetar = _em([(100, 100), (100, 100), (102, 101),  # A, B, C: grupo 1
                             (300, 100), (301, 102),               # D, 1: grupo 2 (quase no mesmo ponto)
                             (500, 300), (500, 300)])              # 2, 3: grupo 3
    pn._reposicionar_rotulos_eixos()
    assert _textos(pn) == ["A", "D", "2"]
    _sem_sobreposicao(pn)


def test_06_escondido_nao_ocupa_lugar(pn):
    # B sobrepoe A e some; C sobrepoe so B (nao A): C aparece
    pn.definir_eixos(TRES, [0.0])
    pn._reposicionar_rotulos_eixos()
    pn._cena.projetar = _em([(100.0, 100.0)] * 3)
    pn._reposicionar_rotulos_eixos()
    larg = max(w.width() for w in pn.__dict__["_rotulos_w"][:3])
    d = larg * 0.75  # sobrepoe o vizinho, nao o de dois passos (1,5 larguras)
    pn._cena.projetar = _em([(100.0, 100.0), (100.0 + d, 100.0), (100.0 + 2 * d, 100.0)])
    pn._reposicionar_rotulos_eixos()
    assert _textos(pn) == ["A", "C"]
    _sem_sobreposicao(pn)
