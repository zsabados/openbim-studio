# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C5 (sonnet): distancia + Tab angulo (spec V2D §7.2, decisao 14) em DesenhoParede, DesenhoMover e ControladorParede.
CONTRATO (ver docs/state/reports/F2-V2D/C5-api-oraculo.md). Campos novos em DesenhoParede (DesenhoMover herda):
  campo -> "distancia" (padrao) | "angulo";  texto_angulo -> str ("" padrao);  tab() troca o campo (sem inicio: nada).
  digitar(txt) escreve no campo ativo ("\\b" apaga 1 char dele); sem inicio nao escreve.
  texto_invalido: True se distancia OU angulo nao vazio e invalido. Angulo valido = float finito, virgula = ponto ("-90", "90,5").
  enter(): so distancia -> como hoje (S04); distancia+angulo -> fim = inicio + d(cos a, sin a), a em graus, 0 = +x, anti-horario;
  so angulo -> direcao travada, distancia = |projecao do cursor na direcao| (zero: nada). Invalido: nada muda (textos ficam).
  Depois de fechar uma parede: os dois textos limpos e campo = "distancia". esc(): "texto" (limpa os dois, campo = "distancia",
  inicio fica) | "ponto" | "sair". 3D: Key_Tab e Key_Backtab (so com inicio) trocam o campo; "-" entra so no campo angulo."""
import math

import pytest
from PySide6.QtCore import Qt

from openbim_app.viewport.parede_controle import DesenhoMover
from openbim_app.viewport.parede_desenho import DesenhoParede
from test_f2_s04_c7b_oraculo import SH, digitar, ligar, pn, ponto, qapp, tecla  # noqa: F401  (fixtures)
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

A = lambda p: pytest.approx(p, abs=1e-6)  # noqa: E731


def _d(cls=DesenhoParede, cursor=None, base=(0.0, 0.0, 0.0), **kw):
    d = cls(**kw)
    d.clicar(base)
    if cursor:
        d.mover(cursor)
    return d


def _digitar(d, dist="", ang=None):
    d.digitar(dist)
    if ang is not None:
        d.tab()
        d.digitar(ang)


def test_campos_iniciais_e_tab_alterna():
    d = DesenhoParede()
    d.tab()  # sem inicio: nada
    assert d.campo == "distancia" and d.texto_angulo == ""
    d.clicar((0, 0, 0))
    d.tab()
    assert d.campo == "angulo"
    d.digitar("9")
    assert d.texto_angulo == "9" and d.texto_digitado == ""
    d.tab()
    d.digitar("4")
    assert d.campo == "distancia" and d.texto_digitado == "4" and d.texto_angulo == "9"
    d.tab()
    d.digitar("\b")
    assert d.texto_angulo == "" and d.texto_digitado == "4"


def test_distancia_e_angulo_90():
    d = _d(cursor=(7, 1, 0))
    _digitar(d, "5", "90")
    d.enter()
    (a, b), = d.paredes_pedidas
    assert a == (0, 0, 0) and b == (A(0.0), A(5.0), A(0.0))
    assert d.texto_digitado == d.texto_angulo == "" and d.campo == "distancia" and d._inicio == b  # encadeia


def test_so_distancia_segue_cursor_45():
    d = _d(cursor=(1, 1, 0))
    _digitar(d, "5")
    d.enter()
    assert d.paredes_pedidas[0][1] == (A(3.5355339), A(3.5355339), A(0.0))


def test_so_angulo_180_distancia_do_cursor():
    d = _d(cursor=(2, 0, 0))
    _digitar(d, "", "180")
    d.enter()
    assert d.paredes_pedidas[0][1] == (A(-2.0), A(0.0), A(0.0))


def test_so_angulo_projeta_cursor_fora_do_eixo():
    d = _d(cursor=(3, 4, 0))
    _digitar(d, "", "0")
    d.enter()
    assert d.paredes_pedidas[0][1] == (A(3.0), A(0.0), A(0.0))
    d = _d(cursor=(5, 0, 0))  # projecao zero: nada
    _digitar(d, "", "90")
    d.enter()
    assert d.paredes_pedidas == [] and d.texto_angulo == "90"


@pytest.mark.parametrize("ang,esperado", [("-90", (0, -2)), ("90,5", (2 * math.cos(math.radians(90.5)), 2 * math.sin(math.radians(90.5)))), ("0", (2, 0))])
def test_angulos_aceitos(ang, esperado):
    d = _d(cursor=(1, 1, 0))
    _digitar(d, "2", ang)
    assert not d.texto_invalido
    d.enter()
    assert d.paredes_pedidas[0][1][:2] == (A(esperado[0]), A(esperado[1]))


@pytest.mark.parametrize("ang", ["9x", "-", "9,5,", "nan", "inf"])
def test_angulo_invalido_enter_nada(ang):
    d = _d(cursor=(1, 1, 0))
    _digitar(d, "5", ang)
    assert d.texto_invalido
    d.enter()
    assert d.paredes_pedidas == [] and d._inicio == (0, 0, 0) and d.texto_digitado == "5" and d.texto_angulo == ang


def test_esc_tres_camadas_com_dois_textos():
    d = _d(cursor=(1, 1, 0))
    _digitar(d, "5", "9x")
    assert d.esc() == "texto"
    assert d.texto_digitado == d.texto_angulo == "" and d.campo == "distancia" and d._inicio == (0, 0, 0) and not d.texto_invalido
    d.digitar("2")  # volta a escrever na distancia
    assert d.texto_digitado == "2" and d.texto_angulo == ""
    d.esc()
    _digitar(d, "", "45")  # so angulo tambem conta como texto
    assert d.esc() == "texto" and d._inicio == (0, 0, 0)
    assert d.esc() == "ponto" and d._inicio is None
    assert d.esc() == "sair"


def test_mover_distancia_tab_angulo():
    d = _d(DesenhoMover, cursor=(4, 3, 0), base=(1, 1, 0))
    _digitar(d, "2", "0")
    d.enter()
    assert d.vetores_pedidos == [(A(2.0), A(0.0), 0.0)]
    d = _d(DesenhoMover, cursor=(4, 3, 0), base=(1, 1, 0))  # so angulo 90: projecao de (3,2) em +y = 2
    _digitar(d, "", "90")
    d.enter()
    assert d.vetores_pedidos == [(A(0.0), A(2.0), 0.0)]
    d = _d(DesenhoMover, cursor=(4, 3, 0), base=(1, 1, 0))
    _digitar(d, "5", "x")
    d.enter()
    assert d.vetores_pedidos == [] and d.esc() == "texto"


# ---- 3D (ControladorParede)
def _p0(pn):
    rec = ligar(pn)
    ponto(pn, 0.0, 0.0, clicar=True)
    return rec


def test_3d_tab_distancia_angulo_enter(pn):
    rec = _p0(pn)
    ponto(pn, 3.0, 1.0)
    digitar(pn, "5")
    assert tecla(pn, Qt.Key_Tab)
    digitar(pn, "90")
    assert pn.parede_cartao()[1] is False
    assert tecla(pn, Qt.Key_Return)
    (p1, p2), = rec.pontos
    assert p1 == A((0.0, 0.0)) and p2 == A((0.0, 5.0))


def test_3d_backtab_troca_campo_e_menos_so_no_angulo(pn):
    rec = _p0(pn)
    ponto(pn, 1.0, 1.0)
    assert tecla(pn, Qt.Key_Minus, "-")  # F2-S08 D2: a distancia aceita contas com + e -
    assert tecla(pn, Qt.Key_Backspace)
    digitar(pn, "2")
    assert tecla(pn, Qt.Key_Backtab, "", SH)  # Shift+Tab chega como Key_Backtab
    assert tecla(pn, Qt.Key_Minus, "-")
    digitar(pn, "90")
    tecla(pn, Qt.Key_Return)
    assert rec.pontos[0][1] == A((0.0, -2.0))
    assert tecla(pn, Qt.Key_Tab) and tecla(pn, Qt.Key_Backtab, "", SH)  # voltam ao mesmo campo: idempotente em par
    digitar(pn, "3")
    assert pn.parede_cartao()[0] == "3"  # campo distancia de novo


def test_3d_angulo_invalido_e_esc(pn):
    rec = _p0(pn)
    ponto(pn, 1.0, 1.0)
    digitar(pn, "5")
    assert tecla(pn, Qt.Key_Tab)
    digitar(pn, "9,5,")
    assert pn.parede_cartao()[1] is True
    tecla(pn, Qt.Key_Return)
    assert rec.chamadas == []
    tecla(pn, Qt.Key_Escape)
    assert pn.parede_cartao()[1] is False and pn.parede_ativa() and len(rec.chamadas) == 0


def test_3d_tab_sem_inicio_nao_consome(pn):
    ligar(pn)
    assert not tecla(pn, Qt.Key_Tab) and not tecla(pn, Qt.Key_Backtab, "", SH)


def test_3d_so_distancia_continua_como_s04(pn):
    rec = _p0(pn)
    ponto(pn, 4.0, 0.0)
    digitar(pn, "2")
    tecla(pn, Qt.Key_Return)
    assert rec.pontos[0][1] == A((2.0, 0.0))
