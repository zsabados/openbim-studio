# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04: o ímã da planta pega o eixo (linha de localização) da parede, além das faces."""
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import esquadrias as ES
from test_f2_v2d_c10b_oraculo import (abrir, cena, clicar_mundo, enquadrar, erros, esperar, local,  # noqa: F401
                                      parede)


def _eixo(lig, g):
    e = lig.camada.peca(g).eixo
    return None if e is None else tuple(float(v) for v in e.ravel())


def _em_local(a, b):
    return pytest.approx((*local(a), *local(b)), abs=1e-6)


def _ferramenta(t):
    t.w._iniciar_parede()
    QApplication.processEvents()  # a barra de opções muda a altura da vista
    enquadrar(t.lig, *local((2.0, 1.0)))
    return t.lig.ferramenta


@pytest.mark.parametrize("y_cursor,y_esperado", [(0.01, 0.0), (0.08, 0.075)])
def test_t_encaixa_no_eixo_e_ainda_na_face(cena, erros, y_cursor, y_esperado):
    t = cena
    f = _ferramenta(t)
    criadas = []
    t.v.parede_criada.connect(criadas.append)
    clicar_mundo(t.lig, *local((1.0, 1.5)))
    clicar_mundo(t.lig, *local((1.0, y_cursor)))
    assert f is t.lig.ferramenta and len(criadas) == 1
    with t.w.projeto.sessao.ler() as a:
        from openbim_app import paredes as PA
        geo = PA._analisar(a, criadas[0], permitir_abertura=True)[1]
    assert geo.p2[1] == pytest.approx(y_esperado, abs=1e-6)


def test_parede_nova_tem_eixo_antes_e_depois_do_3d(cena, erros):
    t = cena
    _ferramenta(t)
    criadas = []
    t.v.parede_criada.connect(criadas.append)
    clicar_mundo(t.lig, *local((1.0, 1.0)))
    clicar_mundo(t.lig, *local((3.0, 1.0)))
    assert _eixo(t.lig, criadas[0]) == _em_local((1.0, 1.0), (3.0, 1.0))  # forma provisória
    assert t.w.aguardar_3d(15.0)
    esperar(t, t.lig)
    assert _eixo(t.lig, criadas[0]) == _em_local((1.0, 1.0), (3.0, 1.0))


def test_parede_com_porta_tem_eixo(cena, erros):
    t = cena
    pr = t.w.projeto
    tp = ES.criar_tipo(pr.sessao, pr.historico, "porta", *ES.FABRICA_PORTAS[1])
    ES.criar(pr.sessao, pr.historico, ES.GeoEsquadria("porta", t.A, 2.0, 0.80, 2.10, None, True, False, tp))
    t.lig.camada.eixos(t.A, None)
    t.lig._eixos.clear()
    t.lig._carga_inicial()
    esperar(t, t.lig)
    assert _eixo(t.lig, t.A) == _em_local((0.0, 0.0), (4.0, 0.0))


def test_religar_o_nivel_de_baixo_mantem_o_eixo(cena, erros):
    t = cena
    lig = abrir(t, "Planta Cobertura")
    lig.definir_nivel_baixo(True)
    esperar(t, lig)
    antes = _eixo(lig, t.A)
    assert antes == _em_local((0.0, 0.0), (4.0, 0.0))
    for ligado in (False, True):
        lig.definir_nivel_baixo(ligado)
        esperar(t, lig)
    assert _eixo(lig, t.A) == antes


def test_primeiro_clique_encaixa_no_eixo(cena, erros):
    t = cena
    _ferramenta(t)
    criadas = []
    t.v.parede_criada.connect(criadas.append)
    clicar_mundo(t.lig, *local((1.0, 0.01)))
    clicar_mundo(t.lig, *local((1.0, 1.5)))
    assert _eixo(t.lig, criadas[0])[1] == pytest.approx(local((1.0, 0.0))[1], abs=1e-6)
