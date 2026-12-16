# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S04-C10b (rodada 2): estado do Mover nao vaza para Parede; iniciar_mover 2x substitui a 1a. Hoje: restos de _mv."""
import sys
import numpy as np
import pytest
from openbim_app import paredes
from openbim_app.viewport import medicao_captura
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f1_s07_n6a_oraculo import GA, qapp  # noqa: F401
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s04_c7c2_oraculo import m, tela  # noqa: F401
from test_f2_s04_c10_oraculo import ligar, mv, pn  # noqa: F401
from test_f2_s04_c7b_oraculo import fant, ponto, tem

MOLDE = paredes.Geo("N", (0, 0), (1, 0), 0.0, 2.8, 0.15, "eixo", None)

@pytest.fixture
def exc():
    erros, antigo = [], sys.excepthook
    sys.excepthook = lambda t, v, tb: erros.append(v)
    yield erros
    sys.excepthook = antigo

def _parede_normal(pn, exc):  # fluxo normal do C7b, com Mover antes
    ch, pn.criadas = [], []
    pn.parede_criada.connect(pn.criadas.append)
    pn.iniciar_parede(None, None, MOLDE, cota=0.0, criar=lambda *a, **k: ch.append(a[2]) or "G")
    assert pn._parede_ctrl._mv is None and "Clique o início da parede" in pn.avisos[-1][0]
    ponto(pn, 0.5, 0.25, clicar=True)
    ponto(pn, 3.0, 1.5, clicar=True)
    assert exc == [] and len(ch) == 1 and np.allclose(ch[0].p1, (0.5, 0.25)) and np.allclose(ch[0].p2, (3.0, 1.5)) and pn.criadas == ["G"]

@pytest.mark.parametrize("base_dada", [False, True])
def test_parede_depois_de_mover_sem_restos(pn, exc, base_dada):
    rec = ligar(pn)
    if base_dada:
        ponto(pn, 1.0, 1.0, clicar=True)
    _parede_normal(pn, exc)
    assert rec == [] and pn.parede_ativa()

def test_mover_depois_de_parede_continua_valido(pn, exc):
    pn.iniciar_parede(None, None, MOLDE, cota=0.0, criar=lambda *a, **k: pytest.fail("criou parede"))
    rec = ligar(pn)
    ponto(pn, 0.5, 0.25, clicar=True)
    ponto(pn, 3.0, 1.5, clicar=True)
    assert exc == [] and rec == [pytest.approx((2.5, 1.25, 0.0))] and not pn.parede_ativa()

def test_mover_duas_vezes_substitui_a_primeira(pn, exc):
    pn._caixas["X"] = ((10.0, 10.0, 0.0), (11.0, 11.0, 1.0))
    r1, r2 = [], []
    pn._parede_ctrl.iniciar_mover((GA,), r1.append); ponto(pn, 1.0, 1.0, clicar=True)  # base da 1a ja dada
    pn._parede_ctrl.iniciar_mover(("X",), r2.append)
    ponto(pn, 0.0, 0.0, clicar=True)
    ponto(pn, 3.0, 1.0)
    assert tem(fant(pn), (13, 11, 0), (14, 11, 0)) and not tem(fant(pn), (3, 1, 0), (5, 1, 0))  # so a caixa nova
    ponto(pn, 3.0, 1.0, clicar=True)
    assert exc == [] and r1 == [] and r2 == [pytest.approx((3.0, 1.0, 0.0))]

def test_wa_depois_de_mover_na_janela(tela, mv, monkeypatch, exc):
    w, v = tela.w, tela.w.viewport_3d
    monkeypatch.undo()  # iniciar_parede e parede_ativa de verdade
    monkeypatch.setattr(w, "_edicao_ligada", lambda: True)
    monkeypatch.setattr(medicao_captura, "cena_suportada", lambda c: True)
    monkeypatch.setattr(v, "_atualizar_linhas", lambda: None)
    monkeypatch.setattr(v, "_sincronizar_mouse_tracking", lambda: None)
    ex, ctrl = [], v._parede_ctrl
    ctrl.iniciar_mover(("G",), ex.append)
    w._acionar_comando("parede")
    assert ctrl._mv is None and ctrl.ativo() and ctrl._ctx is not None and ex == [] and exc == []
