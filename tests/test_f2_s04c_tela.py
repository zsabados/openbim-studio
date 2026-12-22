# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04c-C: ligação da janela (caixa "Juntar paredes" no 3D, prancha com planta unida)."""
import xml.etree.ElementTree as ET

import pytest
from shapely.geometry import Polygon

from openbim_app import prancha
from openbim_app.desenho import estilo, planta as P
from openbim_app.planta2d import completo
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo, plantas  # noqa: F401  (novo = fixture)
from test_f2_s04_c7c2_oraculo import m, tela  # noqa: F401  (fixtures)
from test_f2_s04_c7c_oraculo import qapp  # noqa: F401
from test_f2_s04c_oraculo import A, B, _abrir, _w
from test_f2_s04c_oraculo_c import PLANTAS, _linhas, _mesmas
from test_f2_s07_m1_oraculo import _n0


def test_caixa_juntar_chega_ao_3d(tela):
    w = tela.w
    w._acionar_comando("parede")
    assert tela.iniciar[-1][3]["criar"].keywords == {"juntar": True}
    w.barra_parede.definir_juntar(False)  # barra muda com a parede armada: rearma já com o novo ajuste
    assert tela.iniciar[-1][3]["criar"].keywords == {"juntar": False}


def test_planta_unida_entra_na_prancha(novo):  # noqa: F811
    x = _abrir(novo)
    _w(x, A), _w(x, B)
    vista = plantas(x.f, x.f.by_guid(_n0(x.f)))[0].GlobalId
    with x.s.ler() as f:
        svg = P.gerar_planta(f, vista, caminho_ifc=None).svg
    assert svg.count("obim-sem-traco") == 2 and svg.count("obim-traco") == 2
    assert "viewBox" in prancha.normalizar_planta(svg)


@pytest.mark.parametrize("nome", ["caso01_L", "caso09_T", "caso19_X"])
def test_mureta_unida_no_motor_da_tela(novo, nome):  # noqa: F811
    """O gerente usa o motor de visibilidade: a peça vista de cima vem no grupo dela, não no de projeção."""
    x = _abrir(novo)
    segs, contorno = PLANTAS[nome]
    gs = [_w(x, s, alt=1.0) for s in segs]
    vista = plantas(x.f, x.f.by_guid(_n0(x.f)))[0].GlobalId
    with x.s.ler() as f:
        svg = P.gerar_planta(f, vista, caminho_ifc=None, pesados="silhueta", componentes=True, motor_visivel=True).svg
    lidos = completo.ler(svg).grupos
    polis = [p for g in gs if g in lidos for p in (*(lidos[g].tracos or lidos[g].corte), *lidos[g].vista)]
    for grupo in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}g"):
        if "projection" in (grupo.get("class") or "").split():
            for el in grupo:
                polis += [[(a, -b) for a, b in s] for s in completo._subcaminhos(el.get("d"), [0])]
    _mesmas(_linhas(polis), Polygon(contorno).exterior, nome)
    assert "viewBox" in estilo.aplicar_estilo(svg)


def test_svg_unido_monta_prancha_e_estilo(novo):  # noqa: F811
    x = _abrir(novo)
    _w(x, A), _w(x, B)
    vista = plantas(x.f, x.f.by_guid(_n0(x.f)))[0].GlobalId
    with x.s.ler() as f:
        svg = P.gerar_planta(f, vista, caminho_ifc=None).svg
    lat = x.h._lat
    with x.s.escrever() as esc:
        with x.h.transacao(esc, rotulo="Prancha") as t:
            prancha.criar_prancha(t.lado, "01", "A1", "P", "T", "2026-12-22", "01")
            prancha.colocar_viewport(t.lado, "01", vista, 100.0, 100.0, 100.0)
    assert "obim-traco" in prancha.montar_svg(lat, "01", vista, estilo.aplicar_estilo(svg))
