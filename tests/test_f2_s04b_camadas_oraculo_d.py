# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04b, cartão D (planta) (Opus; só o Opus edita). O aceite na tela real pede prints.
  SVG/`completo`: em parede com 2+ camadas, `Grupo.tracos` = linhas de camadas_parede.planta; `corte` segue com o corpo inteiro.
  VistaPlanta.definir_camadas({guid: (m,4)}): linhas de corte dessas peças na camada leve; {} volta ao contorno."""
import numpy as np
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from shapely.geometry import Polygon, box

from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import T, _tipo, _wc
from test_f2_s04b_camadas_oraculo_c import CASOS, REB, _bordas
from test_f2_s04c_oraculo import A, _abrir, _corpo, _igual, _w
from test_f2_s04c_oraculo_c import _linhas, _mesmas, _planta, qapp  # noqa: F401  (qapp = fixture)


@pytest.mark.parametrize("nome", CASOS)
def test_planta_mostra_as_camadas_unidas(novo, nome):  # noqa: F811
    x = _abrir(novo)
    segs, _fora, nucleo, acab = CASOS[nome]
    tp = _tipo(x, REB)
    gs = [_wc(x, s, tp) for s in segs]
    tracos, cheio = _planta(x, gs)
    _mesmas(tracos, _bordas(nucleo, *acab), nome)
    for g in gs:
        _igual(cheio[g], _corpo(x, g), "clique e seleção seguem no corpo inteiro")


def test_planta_parede_sozinha_e_tipo_editado(novo):  # noqa: F811  também sem junção; tipo editado não deixa planta velha
    x = _abrir(novo)
    tp = _tipo(x)
    g, s = _wc(x, A, tp), _w(x, ((0.0, 5.0), (4.0, 5.0)))
    simples = box(0, 4.925, 4, 5.075)
    _mesmas(_planta(x, [g, s])[0], _bordas(box(0, -.095, 4, -.075), box(0, -.075, 4, .065), box(0, .065, 4, .095), simples), "sozinha")
    PA.editar_tipo_camadas(x.s, x.h, tp, camadas=(("Gesso", 0.04, "acabamento"), ("Bloco", 0.15, "estrutura")))
    _mesmas(_planta(x, [g, s])[0], _bordas(box(0, -.095, 4, -.055), box(0, -.055, 4, .095), simples), "mesmo total, outras camadas")


def test_camada_leve_mostra_as_linhas_das_camadas(qapp):  # noqa: F811
    from openbim_app.planta2d import leve, vista
    cam = leve.CamadaLeve("N", 1.2, (-1.0, 3.0))
    cam.trocar_provisoria("a", leve.retangulo_parede(*A, T, "eixo"))
    w = vista.VistaPlanta(cam)
    w.resize(800, 600)
    w.definir_vista((2.0, 0.0), 0.01)
    fora = Polygon(box(0, -.095, 4, .095))

    def tracos():
        return _linhas([[w.tela_para_mundo(*p) for p in c.pontos] for c in w.comandos_desenho() if c.tipo == "corte"])
    quer = _bordas(fora, box(0, -.075, 4, .065))
    _mesmas(tracos(), fora.exterior, "sem camadas")
    w.definir_camadas({"a": np.array([(*p, *q) for ln in getattr(quer, "geoms", [quer]) for p, q in zip(ln.coords, ln.coords[1:])])})
    _mesmas(tracos(), quer, "com camadas")
    w.definir_camadas({})
    _mesmas(tracos(), fora.exterior, "de volta")
