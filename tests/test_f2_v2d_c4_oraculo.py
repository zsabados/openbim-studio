# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C4: selecao 2D, motor puro (planta2d/selecao2d.py). API em docs/state/reports/F2-V2D/C4-api-oraculo.md.

Testa so o motor (sem Qt). Pecas montadas na CamadaLeve do C2 (nivel "N1", z_c 1.2): caixa de z 0..3 corta (anel),
caixa de z 0..1 fica abaixo do corte (so arestas de vista). Distancias em px = metros / metros_por_px.
Valores diadicos (0.125, 0.0625...) para empate exato.
"""
import os
import subprocess
import sys

import numpy as np
import pytest

from openbim_app.planta2d.leve import CamadaLeve, Malha
from openbim_app.planta2d.selecao2d import Candidato, Ciclo, candidatos, caixa, clique

MPP = 0.01  # metros por px
_T = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
               [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])


def _caixa(x0, y0, x1, y1, z0=0.0, z1=3.0, nivel="N1"):
    v = np.array([[x, y, z] for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], float)
    return Malha(v, _T, nivel)


def _camada(**pecas):
    c = CamadaLeve("N1", 1.2, (0.0, 3.0))
    c.adicionar(pecas)
    return c


def _guids(lista):
    return [c.guid for c in lista]


def test_candidato_campos():
    c = _camada(a=_caixa(0, 0, 1, 1))
    (k,) = candidatos(c, 0.5, 0.5, MPP)
    assert isinstance(k, Candidato) and k.guid == "a"
    assert k.corte is True and k.outro_nivel is False
    assert k.distancia_px == pytest.approx(50.0, abs=1e-6)  # 0.5 m ate o contorno / 0.01
    assert k.area == pytest.approx(1.0, abs=1e-6)  # area da caixa 2D


def test_parede_e_pilar_sobrepostos_menor_distancia_primeiro():
    # parede 4 x 0,2; pilar 0,2 x 0,4 no meio. cursor (2.05, 0.1): parede a 0,1 m (10 px), pilar a 0,05 m (5 px)
    c = _camada(parede=_caixa(0, 0, 4, 0.2), pilar=_caixa(1.9, -0.1, 2.1, 0.3))
    lista = candidatos(c, 2.05, 0.1, MPP)
    assert _guids(lista) == ["pilar", "parede"]
    assert [k.distancia_px for k in lista] == pytest.approx([5.0, 10.0], abs=1e-6)
    # cursor mais perto da parede: ordem inverte
    assert _guids(candidatos(c, 1.0, 0.04, MPP)) == ["parede"]  # fora do pilar (anel) e longe (> 5 px)
    assert _guids(candidatos(c, 2.0, 0.05, MPP))[0] == "parede"


def test_empate_corte_antes_de_vista():
    # mesma distancia (0.125 m = 2 px a 0.0625); guids em ordem alfabetica contraria
    c = _camada(z_corte=_caixa(0, 0, 1, 1), a_vista=_caixa(1.25, 0, 2.25, 1, z1=1.0))
    lista = candidatos(c, 1.125, 0.5, 0.0625)
    assert [k.distancia_px for k in lista] == pytest.approx([2.0, 2.0], abs=1e-6)
    assert _guids(lista) == ["z_corte", "a_vista"]
    assert [k.corte for k in lista] == [True, False]


def test_empate_nivel_antes_de_outro_nivel():
    c = _camada(z_aqui=_caixa(0, 0, 1, 1), a_outro=_caixa(1.25, 0, 2.25, 1, nivel="N0", z0=0.5, z1=2.0))
    lista = candidatos(c, 1.125, 0.5, 0.0625)
    assert _guids(lista) == ["z_aqui", "a_outro"]
    assert [k.outro_nivel for k in lista] == [False, True]


def test_empate_menor_area_primeiro():
    c = _camada(a_grande=_caixa(1.25, 0, 3.25, 4), z_peq=_caixa(0, 0, 1, 1))
    lista = candidatos(c, 1.125, 0.5, 0.0625)
    assert [k.distancia_px for k in lista] == pytest.approx([2.0, 2.0], abs=1e-6)
    assert _guids(lista) == ["z_peq", "a_grande"]
    assert [k.area for k in lista] == pytest.approx([1.0, 8.0], abs=1e-6)


def test_cursor_dentro_do_anel_longe_das_linhas_e_candidato():
    c = _camada(parede=_caixa(0, 0, 10, 2))
    (k,) = candidatos(c, 5.0, 1.0, MPP)  # 1 m = 100 px da linha mais proxima
    assert k.guid == "parede" and k.distancia_px == pytest.approx(100.0, abs=1e-6)
    # fora do anel: ate 5 px entra (4 px), acima disso (8 px) nao
    assert _guids(candidatos(c, 5.0, -0.25, 0.0625)) == ["parede"]
    assert candidatos(c, 5.0, -0.5, 0.0625) == []
    assert candidatos(c, 50.0, 50.0, MPP) == []


def test_peca_de_vista_candidata_so_perto_das_arestas():
    c = _camada(vista=_caixa(0, 0, 4, 4, z1=1.0))  # abaixo do corte: sem anel, so arestas
    assert _guids(candidatos(c, 2.0, 2.0, MPP)) == []  # no meio, longe das 4 arestas
    (k,) = candidatos(c, 2.0, 4.03, MPP)  # 3 px
    assert k.guid == "vista" and k.corte is False and k.distancia_px == pytest.approx(3.0, abs=1e-6)


def test_oculta_ou_apagada_nunca_e_candidata():
    c = _camada(a=_caixa(0, 0, 1, 1), b=_caixa(0.2, 0.2, 0.8, 0.8))
    assert _guids(candidatos(c, 0.5, 0.5, MPP, escondidos={"b"})) == ["a"]
    assert _guids(candidatos(c, 0.5, 0.5, MPP, escondidos=["a", "b"])) == []
    c.remover(["a"])  # apagada
    assert _guids(candidatos(c, 0.5, 0.5, MPP)) == ["b"]


def _aninhadas():  # meia-largura 1, 2, 3 em volta de (0,0); cursor (0.5, 0): a (50 px), b (150 px), c (250 px)
    return _camada(a=_caixa(-1, -1, 1, 1), b=_caixa(-2, -2, 2, 2), c=_caixa(-3, -3, 3, 3))


def test_tab_cicla_e_volta_ao_primeiro():
    cic = Ciclo()
    cic.atualizar(_aninhadas(), 0.5, 0.0, MPP)
    assert _guids(cic.candidatos) == ["a", "b", "c"] and cic.atual == "a" and cic.indice == 0
    cic.proximo(); assert cic.atual == "b"
    cic.proximo(); assert cic.atual == "c"
    cic.proximo(); assert cic.atual == "a"  # circular: 3 Tabs voltam ao 1o
    c2 = Ciclo()
    c2.atualizar(_camada(p=_caixa(0, 0, 4, 0.2), q=_caixa(1.9, -0.1, 2.1, 0.3)), 2.05, 0.1, MPP)
    a = c2.atual
    c2.proximo(); c2.proximo()
    assert c2.atual == a  # com 2 candidatos, Tab 2 vezes volta ao 1o


def test_shift_tab_vai_ao_ultimo_e_e_circular():
    cic = Ciclo()
    cic.atualizar(_aninhadas(), 0.5, 0.0, MPP)
    cic.anterior(); assert cic.atual == "c" and cic.indice == 2
    cic.anterior(); assert cic.atual == "b"
    cic.proximo(); cic.proximo(); assert cic.atual == "a"


def test_ciclo_sem_candidatos_e_com_um():
    cic = Ciclo()
    assert cic.atual is None and cic.candidatos == []
    cic.atualizar(_aninhadas(), 50.0, 50.0, MPP)
    cic.proximo(); cic.anterior()
    assert cic.atual is None
    cic.atualizar(_camada(u=_caixa(0, 0, 1, 1)), 0.5, 0.5, MPP)
    cic.proximo(); cic.anterior(); cic.proximo()
    assert cic.atual == "u"


def test_ciclo_volta_ao_primeiro_se_cursor_anda_mais_de_3_px():
    c = _aninhadas()
    m = 0.0625
    cic = Ciclo()
    cic.atualizar(c, 0.5, 0.0, m)
    cic.proximo(); cic.proximo(); assert cic.atual == "c"
    cic.atualizar(c, 0.5 + 3 * m, 0.0, m)  # exatamente 3 px: nao e "mais de 3"
    assert cic.atual == "c"
    cic.atualizar(c, 0.5 + 4 * m, 0.0, m)  # 4 px do ponto onde o ciclo comecou
    assert cic.atual == "a" and cic.indice == 0


def test_ciclo_mede_o_movimento_desde_o_inicio_do_ciclo():
    c = _aninhadas()
    m = 0.0625
    cic = Ciclo()
    cic.atualizar(c, 0.5, 0.0, m)
    cic.proximo(); assert cic.atual == "b"
    cic.atualizar(c, 0.5 + 2 * m, 0.0, m)  # 2 px: mantem
    assert cic.atual == "b"
    cic.atualizar(c, 0.5 + 4 * m, 0.0, m)  # 4 px acumulados desde o inicio (2+2): volta ao 1o
    assert cic.atual == "a"
    cic.atualizar(c, 0.5 + 5 * m, 0.0, m)  # ciclo recomecou em 4 px; 1 px depois: mantem
    cic.proximo(); cic.atualizar(c, 0.5 + 5.5 * m, 0.0, m)
    assert cic.atual == "b"


def test_ciclo_respeita_escondidos():
    cic = Ciclo()
    cic.atualizar(_aninhadas(), 0.5, 0.0, MPP, escondidos={"a"})
    assert _guids(cic.candidatos) == ["b", "c"] and cic.atual == "b"


def _duas():  # A em x 0..4, B em x 5..9 (y 0..1)
    return _camada(A=_caixa(0, 0, 4, 1), B=_caixa(5, 0, 9, 1))


def test_caixa_esquerda_direita_so_o_inteiro_dentro():
    c = _duas()
    assert caixa(c, (-1, -1), (6, 2)) == ("A",)  # pega meia B: nao entra
    assert caixa(c, (-1, -1), (10, 2)) == ("A", "B")
    assert caixa(c, (-1, -1), (3, 2)) == ()  # meia A: nada
    assert caixa(c, (0, 0), (4, 1)) == ("A",)  # caixa igual ao contorno: inteiro dentro (borda inclusa)
    assert caixa(c, (-1, 2), (6, -1)) == ("A",)  # y invertido nao muda a direcao (so x)


def test_caixa_direita_esquerda_dentro_ou_tocando():
    c = _duas()
    assert caixa(c, (6, 2), (-1, -1)) == ("A", "B")  # toca B
    assert caixa(c, (3, 2), (-1, -1)) == ("A",)
    assert caixa(c, (4.5, 0.5), (4, 0.5)) == ("A",)  # so encosta na borda de A
    assert caixa(c, (4.75, 0.5), (4.25, 0.5)) == ()  # vazio entre as duas
    assert caixa(c, (10, 2), (-1, -1)) == ("A", "B")


def test_caixa_ctrl_soma_e_sem_ctrl_substitui():
    c = _duas()
    assert caixa(c, (-1, -1), (4.5, 2), atual=("B",), ctrl=True) == ("B", "A")  # soma depois do atual
    assert caixa(c, (-1, -1), (4.5, 2), atual=("B",), ctrl=False) == ("A",)
    assert caixa(c, (-1, -1), (10, 2), atual=("A",), ctrl=True) == ("A", "B")  # sem repetir
    assert caixa(c, (20, 20), (30, 30), atual=("A",), ctrl=True) == ("A",)  # vazio com Ctrl nao limpa
    assert caixa(c, (20, 20), (30, 30), atual=("A",), ctrl=False) == ()  # vazio sem Ctrl limpa


def test_caixa_ignora_escondidas_e_apagadas():
    c = _duas()
    assert caixa(c, (-1, -1), (10, 2), escondidos={"B"}) == ("A",)
    assert caixa(c, (10, 2), (-1, -1), escondidos=["A", "B"]) == ()
    c.remover(["A"])
    assert caixa(c, (10, 2), (-1, -1)) == ("B",)


def test_clique_ctrl_tira_e_soma_como_no_3d():
    assert clique(("a", "b"), "a", ctrl=True) == ("b",)  # Ctrl tira
    assert clique(("b",), "a", ctrl=True) == ("b", "a")  # Ctrl soma
    assert clique(("a", "b"), None, ctrl=True) == ("a", "b")  # Ctrl no vazio nao limpa
    assert clique(("a", "b"), None, ctrl=False) == ()  # sem Ctrl no vazio limpa
    assert clique(("a", "b"), "c", ctrl=False) == ("c",)
    assert clique((), "c", ctrl=False) == ("c",)


def test_modulo_sem_qt_nem_geom():
    code = ("import sys, openbim_app.planta2d.selecao2d; "
            "bad=[m for m in ('PySide6','ifcopenshell.geom') if m in sys.modules]; assert not bad, bad")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": os.pathsep.join(sys.path)}  # guarda: o subprocesso acha openbim_app como o pytest acha
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
