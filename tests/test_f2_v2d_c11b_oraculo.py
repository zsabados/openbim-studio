# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C11b: medida temporaria desenhada (linha e numero no desenho).
Contrato (card F2-V2D-A-C11b; planta2d/ferramentas.py e planta2d/vista.py): `lig.ferramenta.rotulos()`
(FerramentaMedir2D; vazio em FerramentaPontos2D) devolve `((texto, (x, y)),)` em metros locais: `texto` na
unidade e nas casas do projeto ("3,15 m", "315,0 cm") e (x, y) o MEIO do trecho medido, onde o numero fica
no desenho. Depois do 1o ponto o trecho vai do ponto ao cursor (linha e numero seguem o cursor, o numero
muda com a distancia); depois do 2o ficam ate o Esc; vazio quando nao ha medicao (Esc, troca de ferramenta).
A linha ja sai do C11 por `comandos_desenho()`; o numero e pintado pela vista ao lado do meio, com caixa
clara opaca atras do texto (como o cartao do fantasma do C9). Sem cor nem nome interno aqui: o oraculo acha
o trecho nos comandos e mede a mancha clara na pintura.
Hoje nao ha `rotulos()` nem numero pintado: so a linha verde do C11 (vermelho pelo motivo certo)."""
import math

from PySide6.QtWidgets import QApplication

from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_v2d_c11_oraculo import (K, abrir, armar_medicao, clicar_mundo, mover_mouse, parede_local,  # noqa: F401
                                     tecla)
from test_f2_v2d_c11_oraculo import janela11  # noqa: F401  (fixture)


def quase(p, q, tol=1e-6):
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


def rotulos(lig):
    assert lig.ferramenta is not None and hasattr(lig.ferramenta, "rotulos"), "numero no desenho: ferramenta.rotulos() (C11b)"
    return tuple(lig.ferramenta.rotulos())


def so_um(achados):
    assert len(achados) == 1, f"um numero no desenho: {achados}"
    return achados[0]


def linha_entre(w, a, b, tol=1.0):
    """Ha um comando de linha (de qualquer tipo) desenhando o trecho a-b, em px de tela?"""
    for c in w.comandos_desenho():
        if len(c.pontos) != 2 or c.tipo == "caixa":
            continue
        p, q = c.pontos
        if (quase(p, a, tol) and quase(q, b, tol)) or (quase(p, b, tol) and quase(q, a, tol)):
            return True
    return False


def desvio(a, b, p):
    """(ao longo, perpendicular) de p ate o meio do trecho a-b, em px."""
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    assert L > 20.0, "trecho longo o bastante para o numero caber ao lado"
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    dx, dy = p[0] - (a[0] + b[0]) / 2, p[1] - (a[1] + b[1]) / 2
    return abs(dx * ux + dy * uy), abs(dy * ux - dx * uy)


def maior_sequencia(valores):
    return max((len(r) for r in "".join("1" if v else " " for v in valores).split()), default=0)


def test_01_depois_do_primeiro_ponto_linha_e_numero_seguem_o_cursor(janela11):
    t = janela11
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    w, tp = lig.widget, lig.widget.mundo_para_tela
    a = tp(0.6, 1.2)
    clicar_mundo(lig, 0.6, 1.2)
    mover_mouse(lig, 1.6, 1.2)
    assert linha_entre(w, a, tp(1.6, 1.2)), "linha do 1o ponto ao cursor"
    texto, ponto = so_um(rotulos(lig))
    assert texto == "1,00 m" and quase(ponto, (1.1, 1.2)), f"numero no meio do trecho: {texto} {ponto}"
    mover_mouse(lig, 0.6, 2.7)  # 1,50 m para cima
    assert not linha_entre(w, a, tp(1.6, 1.2)), "a linha antiga saiu"
    assert linha_entre(w, a, tp(0.6, 2.7)), "a linha acompanha o cursor"
    texto, ponto = so_um(rotulos(lig))
    assert texto == "1,50 m" and quase(ponto, (0.6, 1.95)), f"o numero muda com a distancia: {texto} {ponto}"


def test_02_depois_do_segundo_ponto_linha_e_numero_ficam_na_tela(janela11):
    t = janela11
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    clicar_mundo(lig, 0.5, 2.0)
    clicar_mundo(lig, 3.65, 2.0)  # 3,15 m
    texto, ponto = so_um(rotulos(lig))
    assert texto == "3,15 m" and quase(ponto, (2.075, 2.0)), f"{texto} {ponto}"
    mover_mouse(lig, 1.0, 0.4)  # pronta: nao segue mais o cursor
    texto, ponto = so_um(rotulos(lig))
    assert texto == "3,15 m" and quase(ponto, (2.075, 2.0)), "o numero fica no meio do trecho medido"
    tp = lig.widget.mundo_para_tela
    assert linha_entre(lig.widget, tp(0.5, 2.0), tp(3.65, 2.0)), "linha entre os dois pontos"  # nao some


def test_03_numero_sai_com_a_unidade_e_as_casas_do_projeto(janela11):
    t = janela11
    lig = abrir(t, "Planta Térreo")
    t.w._unidades_alteradas({"unidade_comprimento": "cm", "unidade_area": None, "unidade_volume": None,
                             "casas": {"comprimento": None, "area": None, "volume": None}})
    QApplication.processEvents()  # preferencia gravada no projeto: a medicao armada ja le cm
    armar_medicao(t, lig)
    clicar_mundo(lig, 0.5, 2.0)
    mover_mouse(lig, 1.5, 2.0)
    assert so_um(rotulos(lig))[0] == "100,0 cm", "cm do projeto ja na previa"
    clicar_mundo(lig, 3.65, 2.0)
    assert so_um(rotulos(lig))[0] == "315,0 cm", "cm do projeto na medida pronta"


def test_04_esc_e_troca_de_ferramenta_apagam_linha_e_numero(janela11):
    t = janela11
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    clicar_mundo(lig, 0.5, 2.0)
    clicar_mundo(lig, 3.65, 2.0)
    w, tp = lig.widget, lig.widget.mundo_para_tela
    a, b = tp(0.5, 2.0), tp(3.65, 2.0)  # primeiro e segundo ponto do trecho
    assert rotulos(lig) and linha_entre(w, a, b)
    tecla(lig, K.Key_Escape)
    assert rotulos(lig) == () and not linha_entre(w, a, b), "Esc apaga linha e numero"
    clicar_mundo(lig, 0.5, 2.0)
    clicar_mundo(lig, 3.65, 2.0)
    assert rotulos(lig) and linha_entre(w, a, b), "medida nova desenha de novo"
    t.w.coluna_ferramentas.escolher_ferramenta("selecionar")
    QApplication.processEvents()
    assert lig.ferramenta is None and not linha_entre(w, a, b), "trocar de ferramenta apaga linha e numero"


def test_05_numero_legivel_sobre_o_desenho_com_fundo_claro(janela11):
    t = janela11
    lig = abrir(t, "Planta Térreo")
    armar_medicao(t, lig)
    clicar_mundo(lig, 0.5, 2.0)
    clicar_mundo(lig, 3.65, 2.0)
    w = lig.widget
    x, y = so_um(rotulos(lig))[1]
    guids = [parede_local(t, (x - 1.5, y + i * 0.1), (x + 1.5, y + i * 0.1)) for i in range(-9, 10)]
    assert _aguardar(lambda: all(g in lig.camada.guids() for g in guids), 8.0), "parede escura atras do numero"
    QApplication.processEvents()
    img, (mx, my), dpr = w.grab().toImage(), w.mundo_para_tela(x, y), w.devicePixelRatio()
    luz = lambda px, py: img.pixelColor(round(px * dpr), round(py * dpr)).lightness()  # noqa: E731
    xs, ys = [mx + i for i in range(-30, 31)], [my + i for i in range(-32, 29)]
    claros = [(px, py) for px in xs for py in ys if luz(px, py) >= 235]
    assert sum(1 for px in xs for py in ys if luz(px, py) < 128) >= 0.55 * len(xs) * len(ys), "desenho escuro"
    assert len(claros) >= 250, f"caixa clara atras do numero ({len(claros)} px claros)"
    assert max(maior_sequencia([luz(px, py) >= 235 for px in xs]) for py in ys) >= 25, "caixa clara inteira"
    tinta = sum(1 for px in xs for py in ys if luz(px, py) <= 120 and any(luz(px - k, py) >= 235 for k in range(1, 9))
                and any(luz(px + k, py) >= 235 for k in range(1, 9)))
    assert tinta >= 10, "os algarismos aparecem sobre a caixa clara"
    tp = w.mundo_para_tela
    par, perp = desvio(tp(0.5, 2.0), tp(3.65, 2.0),
                       (sum(p[0] for p in claros) / len(claros), sum(p[1] for p in claros) / len(claros)))
    assert par <= 30.0 and 8.0 <= perp <= 45.0, f"numero ao lado do meio do trecho: {par:.1f} {perp:.1f}"
