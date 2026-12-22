# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04c, cartão C (Opus; só o Opus edita): planta sem linha de encontro e caixa "Juntar paredes".
API e regras: docstring de test_f2_s04c_oraculo."""
import numpy as np
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import unary_union

from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo, plantas  # noqa: F401  (novo = fixture)
from test_f2_s04c_oraculo import A, B, H, L_15, X_SEG, _abrir, _corpo, _cruz, _igual, _rels, _ret, _une, _w
from test_f2_s07_m1_oraculo import _n0


def _ju():
    import openbim_app.juncoes as J  # hoje: ModuleNotFoundError
    return J


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _linhas(polis):
    return unary_union([LineString(p) for p in polis if len(p) >= 2])


def _mesmas(tem, quer, oque):
    assert tem.difference(quer.buffer(2e-4)).length < 2e-3, f"{oque}: linha a mais {tem.difference(quer.buffer(2e-4)).wkt}"
    assert quer.difference(tem.buffer(2e-4)).length < 2e-3, f"{oque}: falta linha {quer.difference(tem.buffer(2e-4)).wkt}"


def _planta(x, guids):  # (traços à vista, {guid: área preenchida}) do SVG, em metros do mundo
    """Traços = os de corte por peça (como a tela lê) mais os de projeção, que no SVG vêm num grupo sem dono."""
    import xml.etree.ElementTree as ET

    from openbim_app.desenho import planta as P
    from openbim_app.planta2d import completo
    vista = plantas(x.f, x.f.by_guid(_n0(x.f)))[0].GlobalId
    with x.s.ler() as f:
        svg = P.gerar_planta(f, vista, caminho_ifc=None).svg
    ns, gs, polis, cheio = "{http://www.w3.org/2000/svg}", completo.ler(svg).grupos, [], {}
    for g in guids:
        if g in gs:
            t = getattr(gs[g], "tracos", None)
            polis += [*(gs[g].corte if t is None else t), *gs[g].vista]
            cheio[g] = unary_union([Polygon(a) for a in gs[g].corte if len(a) >= 3])
    for grupo in ET.fromstring(svg).iter(ns + "g"):
        if "projection" in (grupo.get("class") or "").split():
            for el in grupo.iter(ns + "path"):
                polis += [[(px, -py) for px, py in sub] for sub in completo._subcaminhos(el.get("d"), [0])]
    assert polis, "planta sem linha nenhuma"
    return _linhas(polis), cheio


CONT = (0.0, 0.0), (6.0, 0.0)
T_15 = [(0, H), (6, H), (6, -H), (3 + H, -H), (3 + H, -3), (3 - H, -3), (3 - H, -H), (0, -H)]
PLANTAS = {
    "caso01_L": ((A, B), L_15), "caso09_T": ((CONT, ((3.0, -3.0), (3.0, 0.0))), T_15),
    "caso15_T_esticado": ((CONT, ((3.0, -0.155), (3.0, -3.0))), T_15), "caso19_X": (X_SEG, _cruz(H, H)),
    "caso20_tres": ((((0.0, 0.0), (3.0, 0.0)), ((3.0, 0.0), (6.0, 0.0)), ((3.0, 0.0), (3.0, -3.0))), T_15)}


@pytest.mark.parametrize("alt", [2.8, 1.0], ids=["cortada", "mureta_vista_de_cima"])
@pytest.mark.parametrize("nome", PLANTAS)
def test_planta_um_solido_so_sem_linha_de_encontro(novo, nome, alt):  # noqa: F811
    x = _abrir(novo)
    segs, contorno = PLANTAS[nome]
    gs = [_w(x, s, alt=alt) for s in segs]
    tracos, cheio = _planta(x, gs)
    _mesmas(tracos, Polygon(contorno).exterior, nome)
    if alt > 1.2:  # o preenchimento e a hachura continuam inteiros
        for g in gs:
            _igual(cheio[g], _corpo(x, g), "preenchimento")
    assert _ju().pares_unidos(x.f) == {frozenset((r[0], r[2])) for r in _rels(x)}


def test_planta_linha_volta_com_nao_juntar_e_com_material_diferente(novo):  # noqa: F811
    J, x = _ju(), _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    _mesmas(_planta(x, (a, b))[0], Polygon(L_15).exterior, "controle")
    J.nao_juntar(x.s, x.h, b, "inicio")
    _mesmas(_planta(x, (a, b))[0], unary_union([_ret(*A).exterior, _ret(*B).exterior]), "caso 17")
    y = _abrir(novo)
    t = PA.criar_tipo(y.s, y.h, "Concreto 15", 0.15, "Concreto")
    c, d = _w(y, A, tipo=PA.criar_tipo(y.s, y.h, "Bloco 15", 0.15, "Bloco")), _w(y, B, tipo=t)
    _une(y, (c, d), L_15)  # a forma junta
    assert J.pares_unidos(y.f) == set()  # mas o desenho mantém a linha entre os materiais
    _mesmas(_planta(y, (c, d))[0], unary_union([_corpo(y, c).exterior, _corpo(y, d).exterior]), "materiais")


def test_tracos_visiveis_borda_da_uniao():
    J = _ju()
    a, b, c = [(0, 0), (4, 0), (4, 1), (0, 1)], [(3, -2), (4, -2), (4, 0), (3, 0)], [(4, 0), (5, 0), (5, 1), (4, 1)]
    cont = {"a": [np.array(a, float)], "b": [np.array(b, float)], "c": [np.array(c, float)]}
    seg = lambda r, *g: unary_union([MultiLineString([((p[0], p[1]), (p[2], p[3])) for p in r[k]]) for k in g])  # noqa: E731
    r = J.tracos_visiveis(cont, {frozenset("ab")})
    _mesmas(seg(r, "a", "b"), Polygon([(0, 0), (3, 0), (3, -2), (4, -2), (4, 1), (0, 1)]).exterior, "a+b")
    _mesmas(seg(r, "c"), Polygon(c).exterior, "c encosta mas não está unida")
    _mesmas(seg(J.tracos_visiveis(cont, set()), "a"), Polygon(a).exterior, "sem pares")


@pytest.mark.parametrize("tipo", ["corte", "vista"])  # vista = mureta abaixo do plano de corte
def test_camada_leve_sem_linha_de_encontro(qapp, tipo):
    from openbim_app.planta2d import leve, vista
    cam = leve.CamadaLeve("N", 1.2, (-1.0, 3.0))
    pa, pb = [(0, -H), (4 + H, -H), (4 + H, H), (0, H)], [(4 - H, -3), (4 + H, -3), (4 + H, -H), (4 - H, -H)]
    for g, p in (("a", pa), ("b", pb)):
        segs = np.array([(*p[i], *p[(i + 1) % 4]) for i in range(4)], float)
        if tipo == "corte":
            cam.trocar_provisoria(g, segs)
        else:
            cx = (min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p))
            cam.aplicar({g: {"nivel": "N", "outro": False, "eixo": None, "z_topo": 1.0, "eh_viga": False, "segs": np.zeros((0, 4)),
                             "aneis": (), "ar": segs, "caixa": cx, "prov": False, "hachura": None, "aneis_vista": ()}})
    w = vista.VistaPlanta(cam)
    w.resize(800, 600)
    w.definir_vista((2.0, -1.5), 0.01)

    def tracos():
        return _linhas([[w.tela_para_mundo(*p) for p in c.pontos] for c in w.comandos_desenho() if c.tipo == tipo])
    duas = unary_union([Polygon(pa).exterior, Polygon(pb).exterior])
    _mesmas(tracos(), duas, "sem união")
    w.definir_unioes({frozenset("ab")})
    _mesmas(tracos(), Polygon(L_15).exterior, "unidas")
    w.definir_unioes(set())
    _mesmas(tracos(), duas, "união desfeita")


def test_caixa_juntar_paredes_na_barra(qapp):
    from openbim_app.viewport.parede_opcoes import BarraOpcoesParede
    b = BarraOpcoesParede()
    avisos = []
    b.mudou.connect(lambda: avisos.append(1))
    assert b.juntar() is True  # marcada por padrão
    b.definir_juntar(False)
    assert b.juntar() is False and avisos
