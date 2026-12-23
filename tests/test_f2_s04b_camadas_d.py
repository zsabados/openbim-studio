# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04b cartão D: linhas das camadas na planta (SVG e camada leve). Testes do implementador, não são oráculo."""
import threading

import numpy as np
from PySide6.QtWidgets import QApplication

from openbim_app import paredes as PA, vistas_ifc as V
from openbim_app.desenho import planta as P
from openbim_app.planta2d import completo
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_c7_oraculo import (DESL, _pastas_isoladas, abrir, erros, janela7, ligar_cena,  # noqa: F401
                                    mover, parede)

M = (("Gesso", 0.02, "acabamento"), ("Bloco", 0.14, "estrutura"), ("Reboco", 0.03, "acabamento"))


def camadas(t, p1, p2, tipo):
    pr = t.w.projeto
    g = PA.criar(pr.sessao, pr.historico, PA.Geo(t.niveis["Térreo"], p1, p2, 0.0, 2.8, 0.19, "eixo", tipo), juntar=True)
    t.w._parede_criada(g)
    return g


def _ys(segs):  # alturas (y do mundo) das linhas horizontais longas
    return sorted({round(float(y0) + DESL[1], 3) for x0, y0, x1, y1 in segs if abs(y1 - y0) < 1e-6 and abs(x1 - x0) > 1})


def test_svg_e_camada_leve(janela7, monkeypatch, erros):  # noqa: F811
    t = janela7
    ligar_cena(t, monkeypatch)
    pr = t.w.projeto
    tipo = PA.criar_tipo_camadas(pr.sessao, pr.historico, "Externa 19", M)
    a = camadas(t, (0.0, 0.0), (4.0, 0.0), tipo)
    s = parede(t, (0.0, 3.0), (4.0, 3.0))
    assert t.w.aguardar_3d(15.0)
    lig = abrir(t)
    w = lig.widget
    assert set(w._camadas) == {a}, "grupo só de paredes simples não entra"
    faces = [-0.095, -0.075, 0.065, 0.095]
    assert _ys(w._camadas_de(a)[1]) == faces
    desenho = {tuple(np.round(c.pontos, 1).ravel()) for c in w.comandos_desenho() if c.guid == a and c.tipo == "corte"}
    assert len(desenho) >= 8, "faces + 2 divisas + 2 topos"

    with pr.sessao.ler() as f:
        vista = next(x["gid"] for x in V.listar_vistas(f) if x["nome"] == "Planta Térreo")
        g = completo.ler(P.gerar_planta(f, vista, caminho_ifc=None).svg).grupos
    pts = np.concatenate(g[a].tracos)
    assert {round(float(y), 3) for y in pts[:, 1]} == set(faces) and g[s].tracos is None

    # peça mexida sem recálculo não desenha linha no lugar velho
    lig.camada.transladar([a], (1.0, 0.0))
    assert w._camadas_de(a) is None

    # vizinha nova em L: o grupo todo é refeito; mover a vizinha estica esta e as linhas acompanham
    reto = w._camadas[a][0][1]
    b = camadas(t, (4.0, 0.0), (4.0, 2.0), tipo)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    QApplication.processEvents()
    assert set(w._camadas) == {a, b} and w._camadas_de(a) is not None
    assert not np.array_equal(w._camadas_de(a)[1], reto), "a junção muda as linhas da vizinha"
    mover(t, [b], 3.0)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    QApplication.processEvents()
    xs = w._camadas_de(a)[1][:, 0::2] + DESL[0]
    assert round(float(xs.max()), 3) == 7.095
    assert erros == []


def test_vizinha_com_completo_velho_e_escondida(janela7, monkeypatch, erros):  # noqa: F811
    t = janela7
    ligar_cena(t, monkeypatch)
    pr = t.w.projeto
    tipo = PA.criar_tipo_camadas(pr.sessao, pr.historico, "Externa 19", M)
    a = camadas(t, (0.0, 0.0), (4.0, 0.0), tipo)
    assert t.w.aguardar_3d(15.0)
    lig = abrir(t)
    rev = pr.historico.revisao  # revisão de um completo desenhado agora
    b = camadas(t, (2.0, 2.0), (2.0, 0.0), tipo)  # T: a contínua não muda de corpo
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0)
    QApplication.processEvents()
    assert lig._rev_leve[a] > rev, "o completo velho da vizinha sai e as linhas novas aparecem"
    antes = len([c for c in lig.widget.comandos_desenho() if c.guid == a and c.tipo == "corte"])
    lig.widget.definir_escondidos((b,))
    assert len([c for c in lig.widget.comandos_desenho() if c.guid == a and c.tipo == "corte"]) > antes
    assert erros == []


def test_fundo_ocupado_dois_passos_em_grupos_separados(janela7, monkeypatch, erros):  # noqa: F811
    t = janela7
    ligar_cena(t, monkeypatch)
    pr = t.w.projeto
    tipo = PA.criar_tipo_camadas(pr.sessao, pr.historico, "Externa 19", M)
    a = camadas(t, (0.0, 0.0), (4.0, 0.0), tipo)
    c = camadas(t, (0.0, 3.0), (4.0, 3.0), tipo)
    assert t.w.aguardar_3d(15.0)
    lig = abrir(t)
    solta = threading.Event()
    lig._submeter(lambda: solta.wait(30) and None)  # os dois lotes leem o modelo já na última revisão
    mover(t, [a], 1.0)
    assert t.w.aguardar_3d(15.0)  # um lote por passo: sem isto o 3D junta os dois
    mover(t, [c], 2.0)
    assert t.w.aguardar_3d(15.0)
    solta.set()
    assert lig.aguardar(15.0)
    QApplication.processEvents()
    for g, x1 in ((a, 5.0), (c, 6.0)):
        assert round(float(lig.widget._camadas_de(g)[1][:, 0::2].max()) + DESL[0], 3) == x1
    assert erros == []
