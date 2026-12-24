# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C9, parte b (sonnet): snaps na tela, letras E/M/I/P, Esc em camadas, Shift, duplo clique, fantasma e cartao.
Contrato em test_f2_v2d_c9_oraculo.py. Fantasma: widget.comandos_desenho() ganha Comando(tipo="fantasma") com os 4 lados do contorno
(leve.retangulo_parede da Geo do molde), a linha de localizacao e a seta (>= 6 comandos). Ao sair a ferramenta emite
viewport_3d.ferramenta_mudou("selecionar"). Cena: paredes A (0,0)-(4,0) e B (0,3)-(4,3) no mundo = locais (-10,20)-(-6,20) e (-10,23)-(-6,23)."""
import numpy as np
import pytest
from PySide6.QtCore import Qt

from test_f2_v2d_c9_oraculo import (DESL, K, SEM, abrir, clicar_mundo, digitar, duplo_clique_mundo, enquadrar, erros, esperar, geos,  # noqa: F401
                                    iniciar, janela9, mover_mouse, pos, tecla, _pastas_isoladas)  # noqa: F401
from test_f2_v2d_c7_oraculo import parede

MID_A = (-8.0, 20.0)  # meio do eixo de A, local


@pytest.fixture
def cena(janela9):
    t = janela9
    t.A = parede(t, (0.0, 0.0), (4.0, 0.0))
    t.B = parede(t, (0.0, 3.0), (4.0, 3.0))
    assert t.w.aguardar_3d(15.0)
    t.lig = abrir(t, "Planta Térreo")
    esperar(t, t.lig)
    assert {t.A, t.B} <= set(t.lig.camada.guids())
    t.f = iniciar(t, t.lig)
    enquadrar(t.lig, -7.0, 21.5)
    t.px = t.lig.widget.metros_por_px()
    return t


def mundo(p):
    return (p[0] + DESL[0], p[1] + DESL[1])


def test_04_letra_M_perto_de_parede_comeca_no_meio_dela(cena):
    t, lig, f = cena, cena.lig, cena.f
    pt = (MID_A[0] + 5 * t.px, MID_A[1] + 6 * t.px)  # a 5-6 px do meio, dentro do raio de captura
    mover_mouse(lig, *pt)
    tecla(lig, K.Key_M)
    assert f.snaps.letra == "M"
    clicar_mundo(lig, *pt)
    assert f.snaps.letra is None, "a letra vale so para o proximo clique"
    clicar_mundo(lig, -8.0, 21.5)
    [g] = t.criadas
    [geo] = geos(t, [g])
    x, y = mundo(MID_A)
    assert geo.p1[0] == pytest.approx(x, abs=1e-6), "no meio ao longo da parede, nao onde o mouse estava"
    assert abs(geo.p1[1] - y) <= 0.075 + 1e-6, "dentro da espessura da parede A"
    assert abs(geo.p1[0] - mundo(pt)[0]) > 1e-3


@pytest.mark.parametrize("letra", "EMIP")
def test_05_letra_sem_candidato_bloqueia_o_clique_com_aviso(cena, letra):
    t, lig, f = cena, cena.lig, cena.f
    mover_mouse(lig, -8.0, 21.5)  # 1,5 m das paredes: nada no raio
    tecla(lig, getattr(K, f"Key_{letra}"))
    assert f.snaps.letra == letra
    antes = len(t.avisos)
    clicar_mundo(lig, -8.0, 21.5)
    assert len(t.avisos) > antes and t.avisos[-1].strip(), "clique bloqueado avisa"
    mover_mouse(lig, -7.0, 21.5)
    assert f.desenho.fantasma() is None and t.criadas == [], "o clique nao aconteceu: sem ponto inicial"
    tecla(lig, K.Key_Escape)
    assert f.snaps.letra is None and f.ativa(), "Esc limpa a letra e a ferramenta continua"
    clicar_mundo(lig, -8.0, 21.5)
    mover_mouse(lig, -7.0, 21.5)
    assert f.desenho.fantasma() is not None, "sem letra o clique volta a valer"


def test_06_parede_comecada_em_ponto_final_cai_exatamente_nele(cena):
    t, lig, f = cena, cena.lig, cena.f
    p = lig.camada.peca(t.A)
    alvos = [tuple(v) for anel in p.aneis for v in anel] + ([tuple(v) for v in p.eixo] if p.eixo is not None else [])
    q = pos(lig, -6.0 + 0.05, 20.0 + 0.03)  # cai em meio pixel: vale o ponto do pixel clicado, nao o nominal
    cursor = tuple(float(v) for v in lig.widget.tela_para_mundo(q.x(), q.y()))
    alvo = min((a for a in alvos if abs(a[0] + 6.0) < 1e-3), key=lambda a: np.hypot(a[0] - cursor[0], a[1] - cursor[1]))
    mover_mouse(lig, *cursor)
    clicar_mundo(lig, *cursor)
    clicar_mundo(lig, -4.0, 21.5)
    [geo] = geos(t, t.criadas)
    assert np.allclose(geo.p1, mundo(alvo), atol=1e-6), (geo.p1, mundo(alvo))
    assert np.hypot(alvo[0] - cursor[0], alvo[1] - cursor[1]) > 1e-3, "o ponto veio do snap, nao do mouse"


def test_07_esc_em_camadas_letra_texto_ponto_sai(cena):
    t, lig, f = cena, cena.lig, cena.f
    clicar_mundo(lig, -4.0, 19.0)
    mover_mouse(lig, -4.0, 21.0)
    tecla(lig, K.Key_E)
    digitar(lig, "3")
    assert f.snaps.letra == "E" and f.desenho.texto_digitado == "3"
    tecla(lig, K.Key_Escape)
    assert f.snaps.letra is None and f.desenho.texto_digitado == "3"
    tecla(lig, K.Key_Escape)
    assert f.desenho.texto_digitado == "" and f.desenho.fantasma() is not None
    tecla(lig, K.Key_Escape)
    assert f.desenho.fantasma() is None and f.ativa()
    tecla(lig, K.Key_Escape)
    assert not f.ativa() and lig.ferramenta is None and t.criadas == []
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar" and not t.w.barra_parede_visivel()


def test_08_shift_trava_horizontal(cena):
    t, lig = cena, cena.lig
    clicar_mundo(lig, -4.0, 20.0 + 1.0)
    clicar_mundo(lig, -1.0, 21.4, Qt.KeyboardModifier.ShiftModifier)
    [geo] = geos(t, t.criadas)
    assert geo.p2[1] == pytest.approx(geo.p1[1], abs=1e-6) and geo.p2[0] == pytest.approx(mundo((-1.0, 0))[0], abs=1e-6)


def test_09_duplo_clique_termina_a_cadeia(cena):
    t, lig, f = cena, cena.lig, cena.f
    clicar_mundo(lig, -4.0, 21.0)
    clicar_mundo(lig, -3.0, 21.0)
    duplo_clique_mundo(lig, -2.0, 21.0)
    assert len(t.criadas) == 2, "o duplo clique cria so a parede do seu primeiro clique"
    mover_mouse(lig, -1.0, 21.0)
    assert f.desenho.fantasma() is None and f.ativa(), "cadeia terminou, ferramenta continua"


def test_10_fantasma_com_contorno_e_cartao_com_distancia_e_angulo(cena):
    from openbim_app.planta2d.leve import retangulo_parede
    t, lig, f = cena, cena.lig, cena.f
    clicar_mundo(lig, -4.0, 19.0)
    mover_mouse(lig, -4.0, 21.5)
    texto, invalido = f.cartao_info()
    assert not invalido and "2.5" in texto.replace(",", ".") and "90" in texto, texto
    cmds = [c for c in lig.widget.comandos_desenho() if c.tipo == "fantasma"]
    assert len(cmds) >= 6, "contorno (4) + linha de localizacao + seta"
    esp = t.w.barra_parede.molde().espessura
    tela = lambda x, y: lig.widget.mundo_para_tela(x, y)  # noqa: E731
    for x0, y0, x1, y1 in retangulo_parede((-4.0, 19.0), (-4.0, 21.5), esp, "eixo"):
        a, b = tela(x0, y0), tela(x1, y1)
        assert any(np.allclose(np.array(c.pontos).ravel(), [*a, *b], atol=1.0) or np.allclose(np.array(c.pontos).ravel(), [*b, *a], atol=1.0)
                   for c in cmds), "lado do contorno do fantasma"
    digitar(lig, "1.2.3")
    assert f.cartao_info()[1] is True, "texto invalido: cartao vermelho"
    tecla(lig, K.Key_Return)
    assert t.criadas == [], "Enter com texto invalido nao faz nada"
    tecla(lig, K.Key_Escape)
    tecla(lig, K.Key_Escape)
    assert not [c for c in lig.widget.comandos_desenho() if c.tipo == "fantasma"], "sem ponto inicial, sem fantasma"
