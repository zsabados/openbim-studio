# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04c-C: ligação da janela (caixa "Juntar paredes" no 3D, prancha com planta unida)."""
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from shapely.geometry import Polygon
from shapely.ops import unary_union

from openbim_app import juncoes, prancha
from openbim_app.desenho import estilo, planta as P
from openbim_app.planta2d import completo, leve, vista as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s01_c6_oraculo import _pastas_isoladas  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo, plantas  # noqa: F401  (novo = fixture)
from test_f2_s04_c7c2_oraculo import m, tela  # noqa: F401  (fixtures)
from test_f2_s04_c7c_oraculo import qapp  # noqa: F401
from test_f2_s04c_oraculo import A, B, _abrir, _corpo, _w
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
    assert svg.count("stroke-linecap:square") == 2  # sem isso o canto sai com dente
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


@pytest.mark.parametrize("alt", [2.8, 1.0], ids=["cortada", "mureta"])
@pytest.mark.parametrize("nome", ["caso09_T", "caso20_tres", "no4"])
def test_parede_escondida_nao_abre_o_contorno_da_vizinha(novo, qapp, nome, alt):  # noqa: F811
    x = _abrir(novo)
    no4 = [(((0, 0), (3, 0)), .15), (((3, 0), (6, 0)), .25), (((3, -3), (3, 0)), .10), (((3, 0), (3, 3)), .20)]
    gs = [_w(x, s, e, alt=alt) for s, e in no4] if nome == "no4" else [_w(x, s, alt=alt) for s in PLANTAS[nome][0]]
    vista = plantas(x.f, x.f.by_guid(_n0(x.f)))[0].GlobalId
    with x.s.ler() as f:
        svg = P.gerar_planta(f, vista, caminho_ifc=None, pesados="silhueta", componentes=True, motor_visivel=True, sem_projecao=True).svg  # como a tela pede
        pares = juncoes.pares_unidos(f)
    cam = leve.CamadaLeve("N", 1.2, (-1.0, 3.0))
    for g in gs:
        p = np.array(_corpo(x, g).exterior.coords)
        segs = np.hstack([p[:-1], p[1:]])
        if alt > 1.2:
            cam.trocar_provisoria(g, segs)
        else:
            cx = (*p.min(0), *p.max(0))
            cam.aplicar({g: {"nivel": "N", "outro": False, "eixo": None, "z_topo": alt, "eh_viga": False, "segs": np.zeros((0, 4)),
                             "aneis": (), "ar": segs, "caixa": cx, "prov": False, "hachura": None, "aneis_vista": ()}})
    w = V.VistaPlanta(cam)
    w.resize(800, 600)
    w.definir_vista((3.0, -1.5), 0.01)
    grupos_completo = completo.ler(svg).grupos
    w.definir_completo(grupos_completo)
    w.definir_unioes(pares)

    def conferir(escondidas, oque):
        w.definir_escondidos(escondidas)
        vivos = [g for g in gs if g not in escondidas]
        grupos = {g: {g} for g in vivos}
        for a, b in (tuple(q) for q in pares if q <= set(vivos)):
            junto = grupos[a] | grupos[b]
            grupos.update(dict.fromkeys(junto, junto))
        q = dict(join_style=2, mitre_limit=1000)
        quer = unary_union([unary_union([_corpo(x, g).buffer(5e-5, **q) for g in gr]).buffer(-5e-5, **q).boundary
                            for gr in {id(v): v for v in grupos.values()}.values()])
        tem = _linhas([[w.tela_para_mundo(*p) for p in c.pontos] for c in w.comandos_desenho() if c.tipo in ("corte", "vista")])
        _mesmas(tem, quer, oque)

    conferir((), "tudo à vista")
    for i, g in enumerate(gs):
        conferir((g,), f"escondida {i}")
    conferir((), "reexibidas")
    for leve_ in gs:  # parede recém-editada: está na camada leve, as vizinhas ainda no completo
        w.definir_completo({g: v for g, v in grupos_completo.items() if g != leve_})
        for i, g in enumerate(gs):
            conferir((g,), f"leve {gs.index(leve_)}, escondida {i}")
