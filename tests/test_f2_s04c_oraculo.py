# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04c (Opus; só o Opus edita): junções de parede L, T e X. Fonte: caderno de junções aprovado pelo PO em 21/12
(test_casoNN = caso NN) e spec F2-S04c. Casos 7 (inverter) e 8 (meia-esquadria) ADIADOS pelo PO: sem teste aqui.
Hoje tudo falha: `openbim_app.juncoes`, `paredes.criar(juntar=)` e `BarraOpcoesParede.juntar` não existem.
API fixada:
  paredes.criar(..., juntar=None): True junta; False bloqueia início, fim e meio; None = como antes (não junta, sem registro).
  juncoes.nao_juntar(sessao, historico, guid, "inicio"|"fim", bloquear=True)  um passo; None se nada muda.
  juncoes.bloqueios(lado, guid) -> {"inicio","fim","meio"}: bool.   juncoes.pares_unidos(f) -> {frozenset({g1, g2})} de mesmo material.
  juncoes.tracos_visiveis({guid: [polígonos (n,2)]}, pares) -> {guid: (m,4)}.   VistaPlanta.definir_unioes(pares).
  completo.Grupo.tracos: linhas de corte a desenhar (None = desenhar `corte`); `corte` segue com o anel inteiro.
IFC: IfcRelConnectsPathElements, Relating = quem passa, Related = quem cede, ATSTART = p1, ATEND = p2, ATPATH = meio.
Os polígonos esperados são vértices escritos à mão (metros, mundo); o corpo é lido direto do IFC (perfil + posição), sem a API.
Um arquivo por cartão: este (A: forma e relação), `_b` (gatilhos e "não juntar"), `_c` (planta e tela)."""
import math

import ifcopenshell
import ifcopenshell.util.placement as U
import numpy as np
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from openbim_app import edicao as ED
from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (novo = fixture)
from test_f2_s07_m1_oraculo import _n0, _orfaos, _sem_orfaos, _validar

H = 0.075  # meia espessura da parede de 15 cm
ESQ = [("IFC4", "MILLIMETRE", 1000.0), ("IFC4", "METRE", 1.0), ("IFC2X3", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)]
A = (0.0, 0.0), (4.0, 0.0)  # 1ª parede do L padrão
B = (4.0, 0.0), (4.0, -3.0)  # 2ª
L_15 = [(0, H), (4 + H, H), (4 + H, -3), (4 - H, -3), (4 - H, -H), (0, -H)]


def _abrir(novo, esq="IFC4", un="MILLIMETRE", k=1000.0):  # noqa: F811
    x = novo(casa(esq, un), k)
    x.orf = _orfaos(x.f)
    return x


def _w(x, seg, esp=0.15, alt=2.8, base=0.0, juntar=True, tipo=None, linha="eixo", nivel=None):
    return PA.criar(x.s, x.h, PA.Geo(nivel or _n0(x.f), *seg, base, alt, esp, linha, tipo),
                    fabrica=None if tipo else (f"Parede {round(esp * 100)} cm", "Alvenaria"), juntar=juntar)


def _ret(p1, p2, esp=0.15):  # corpo como desenhado, linha no eixo
    a, b = np.array(p1, float), np.array(p2, float)
    u = (b - a) / np.linalg.norm(b - a)
    n = np.array((-u[1], u[0])) * esp / 2
    return Polygon([a + n, b + n, b - n, a - n])


def _corpo(x, g):  # contorno do Body no mundo, em metros; sempre uma extrusão vertical
    w = x.f.by_guid(g)
    [rep] = [r for r in w.Representation.Representations if r.RepresentationIdentifier == "Body"]
    assert rep.RepresentationType == "SweptSolid" and len(rep.Items) == 1, "uma extrusão por parede"
    s = rep.Items[0]
    c = s.SweptArea.OuterCurve
    pts = [q.Coordinates for q in c.Points] if c.is_a("IfcPolyline") else c.Points.CoordList
    m = U.get_local_placement(w.ObjectPlacement) @ (U.get_axis2placement(s.Position) if s.Position else np.eye(4))
    p = Polygon([(m @ (*q[:2], 0.0, 1.0))[:2] / x.k for q in pts])
    assert p.is_valid and p.area > 0
    return p


def _igual(p, q, oque=""):
    q = q if hasattr(q, "area") else Polygon(q)
    assert p.symmetric_difference(q).area < 2e-6, f"{oque}: {p.wkt} != {q.wkt}"


def _rels(x):  # {(quem passa, ponta, quem cede, ponta)}
    out = set()
    for r in x.f.by_type("IfcRelConnectsPathElements"):
        assert not ED._quebrada(x.f, r), r
        out.add((r.RelatingElement.GlobalId, r.RelatingConnectionType, r.RelatedElement.GlobalId, r.RelatedConnectionType))
    assert len(out) == len(x.f.by_type("IfcRelConnectsPathElements")), "relação repetida"
    return out


def _une(x, guids, contorno, sobrepoe=False):
    """Os corpos formam exatamente o contorno esperado, sem fresta e (salvo no X) sem sobreposição."""
    ps = [_corpo(x, g) for g in guids]
    if not sobrepoe:
        for i, p in enumerate(ps):
            for q in ps[i + 1:]:
                assert p.intersection(q).area < 2e-6, "corpos sobrepostos"
    u = unary_union([p.buffer(1e-5, join_style="mitre") for p in ps])
    assert u.geom_type == "Polygon" and not u.interiors, "não é um sólido só"
    _igual(unary_union(ps), contorno, "união")


def _dono(x, ponto, sim, *nao):  # quem ocupa o canto por dentro
    assert _corpo(x, sim).contains(Point(ponto)), "o canto é de quem passa"
    assert not any(_corpo(x, g).intersects(Point(ponto)) for g in nao), "quem cede entrou no canto"


def _eixo(x, g, p1, p2):  # a junção não muda o que foi desenhado
    mot, geo = PA._analisar(x.f, g, permitir_abertura=True)
    assert mot is None, f"parede junta virou travada: {mot}"
    assert (*geo.p1, *geo.p2) == pytest.approx((*p1, *p2), abs=1e-6)


def _sao(x):
    _sem_orfaos(x.f, x.orf)
    _validar(x.f)


def _hist(x, refazer=False):
    with x.s.escrever() as esc:
        return (x.h.refazer if refazer else x.h.desfazer)(esc)


@pytest.mark.parametrize("esq,un,k", ESQ)
def test_caso01_L_mesma_espessura_passa_a_primeira(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    _une(x, (a, b), L_15)
    _dono(x, (4.05, 0.05), a, b)
    assert _rels(x) == {(a, "ATEND", b, "ATSTART")}
    _eixo(x, a, *A)
    _eixo(x, b, *B)
    _sao(x)


def test_caso02_L_ordem_trocada_passa_a_vertical(novo):  # noqa: F811
    x = _abrir(novo)
    b, a = _w(x, B), _w(x, A)
    _une(x, (a, b), L_15)
    _dono(x, (4.05, 0.05), b, a)
    assert _rels(x) == {(b, "ATSTART", a, "ATEND")}


def test_caso03_L_grossa_desenhada_depois_passa(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B, 0.25)
    _une(x, (a, b), [(0, H), (4.125, H), (4.125, -3), (3.875, -3), (3.875, -H), (0, -H)])
    _dono(x, (4.1, 0.05), b, a)
    assert _rels(x) == {(b, "ATSTART", a, "ATEND")}


def test_caso04_L_grossa_desenhada_antes_passa(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A, 0.25), _w(x, B)
    _une(x, (a, b), [(0, 0.125), (4 + H, 0.125), (4 + H, -3), (4 - H, -3), (4 - H, -0.125), (0, -0.125)])
    _dono(x, (4.05, 0.1), a, b)
    assert _rels(x) == {(a, "ATEND", b, "ATSTART")}


@pytest.mark.parametrize("esq,un,k", [ESQ[0], ESQ[3]])
def test_caso05_L_aberto_135_fecha_nas_faces_de_fora(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    s = math.sqrt(0.5)
    fim = (2 + 2 * s, -2 * s)  # 2 m a 45° para baixo
    a, b = _w(x, ((0.0, 0.0), (2.0, 0.0))), _w(x, ((2.0, 0.0), fim))
    d = H * math.tan(math.radians(22.5))
    _une(x, (a, b), [(0, H), (2 + d, H), (fim[0] + H * s, fim[1] + H * s), (fim[0] - H * s, fim[1] - H * s), (2 - d, -H), (0, -H)])
    _dono(x, (2 + d * 0.8, H * 0.95), a, b)
    _eixo(x, b, (2.0, 0.0), fim)
    _sao(x)


def test_caso06_L_fechado_60_grossa_depois_com_bico(novo):  # noqa: F811
    x = _abrir(novo)
    c, s = 0.5, math.sqrt(0.75)
    fim = (2 - 2 * c, -2 * s)
    a, b = _w(x, ((0.0, 0.0), (2.0, 0.0))), _w(x, ((2.0, 0.0), fim), 0.25)
    d = (0.125 + H * c) / s  # encontro das faces: (d, H) . (s, -c) = 0,125
    _une(x, (a, b), [(0, H), (2 + d, H), (fim[0] + 0.125 * s, fim[1] - 0.125 * c), (fim[0] - 0.125 * s, fim[1] + 0.125 * c), (2 - d, -H), (0, -H)])
    _dono(x, (2 + d * 0.9, H * 0.95), b, a)
    assert _rels(x) == {(b, "ATSTART", a, "ATEND")}


T_CASOS = {  # caso: (espessura da contínua, da que chega, a que chega foi desenhada antes)
    "caso09_mesma_espessura": (0.15, 0.15, False), "caso10_fina_na_grossa": (0.25, 0.15, False),
    "caso11_grossa_na_fina": (0.15, 0.25, False), "caso13_a_que_chega_foi_antes": (0.15, 0.15, True)}


@pytest.mark.parametrize("nome", T_CASOS)
def test_T_a_continua_sempre_passa(novo, nome):  # noqa: F811
    ec, ea, antes = T_CASOS[nome]
    x = _abrir(novo)
    cont, chega = ((0.0, 0.0), (6.0, 0.0)), ((3.0, -3.0), (3.0, 0.0))
    if antes:
        a, c = _w(x, chega, ea), _w(x, cont, ec)
    else:
        c, a = _w(x, cont, ec), _w(x, chega, ea)
    hc, ha = ec / 2, ea / 2
    _une(x, (c, a), [(0, hc), (6, hc), (6, -hc), (3 + ha, -hc), (3 + ha, -3), (3 - ha, -3), (3 - ha, -hc), (0, -hc)])
    _igual(_corpo(x, c), _ret(*cont, ec), "a contínua não muda")
    assert _rels(x) == {(c, "ATPATH", a, "ATEND")}
    _eixo(x, a, *chega)
    _sao(x)


def test_caso12_T_em_angulo_60(novo):  # noqa: F811
    x = _abrir(novo)
    s = math.sqrt(0.75)
    fim = (3 - 1.5, -3 * s)
    c, a = _w(x, ((0.0, 0.0), (6.0, 0.0))), _w(x, ((3.0, 0.0), fim))
    e, d = 3 - H * 0.5 / s, H / s  # onde o meio da inclinada cruza y = -H, e meia largura dela nessa reta
    _une(x, (c, a), [(0, H), (6, H), (6, -H), (e + d, -H), (fim[0] + H * s, fim[1] - H * 0.5), (fim[0] - H * s, fim[1] + H * 0.5),
                     (e - d, -H), (0, -H)])
    _igual(_corpo(x, c), _ret((0, 0), (6, 0)), "a contínua não muda")
    assert _rels(x) == {(c, "ATPATH", a, "ATSTART")}


@pytest.mark.parametrize("sobra,junta", [(0.075, "L"), (0.095, "L"), (0.105, "T")])
def test_caso14_ponta_passando_apara_ate_10cm(novo, sobra, junta):  # noqa: F811
    x = _abrir(novo)
    xb = 4 - H - sobra
    a, b = _w(x, A), _w(x, ((xb, 0.0), (xb, -3.0)))
    if junta == "L":
        _une(x, (a, b), [(0, H), (xb + H, H), (xb + H, -3), (xb - H, -3), (xb - H, -H), (0, -H)])
        assert _rels(x) == {(a, "ATEND", b, "ATSTART")}
    else:
        _igual(_corpo(x, a), _ret(*A), "T: a contínua fica inteira")
        assert _rels(x) == {(a, "ATPATH", b, "ATSTART")}
    _eixo(x, a, *A)  # aparar é só no corpo


@pytest.mark.parametrize("falta,junta", [(0.08, True), (0.095, True), (0.105, False), (0.40, False)])
def test_caso15_e_16_ponta_quase_encostando_ou_longe(novo, falta, junta):  # noqa: F811
    x = _abrir(novo)
    cont, chega = ((0.0, 0.0), (6.0, 0.0)), ((3.0, -H - falta), (3.0, -3.0))
    c, a = _w(x, cont), _w(x, chega)
    if junta:
        _une(x, (c, a), [(0, H), (6, H), (6, -H), (3 + H, -H), (3 + H, -3), (3 - H, -3), (3 - H, -H), (0, -H)])
        assert _rels(x) == {(c, "ATPATH", a, "ATSTART")}
    else:
        assert _rels(x) == set()
        _igual(_corpo(x, a), _ret(*chega), "fica como desenhada")
    _igual(_corpo(x, c), _ret(*cont))
    _eixo(x, a, *chega)


X_SEG = ((0.0, 0.0), (6.0, 0.0)), ((3.0, 2.0), (3.0, -2.0))


def _cruz(h1, h2):
    return [(0, h1), (3 - h2, h1), (3 - h2, 2), (3 + h2, 2), (3 + h2, h1), (6, h1), (6, -h1), (3 + h2, -h1), (3 + h2, -2),
            (3 - h2, -2), (3 - h2, -h1), (0, -h1)]


@pytest.mark.parametrize("e1,e2,passa", [(0.15, 0.15, 0), (0.15, 0.25, 1), (0.25, 0.15, 0)])
def test_caso19_X_uniao_duas_paredes_passa_grossa_depois_antiga(novo, e1, e2, passa):  # noqa: F811
    x = _abrir(novo)
    g = _w(x, X_SEG[0], e1), _w(x, X_SEG[1], e2)
    _une(x, g, _cruz(e1 / 2, e2 / 2), sobrepoe=True)
    assert len(x.f.by_type("IfcWall")) == 2
    assert _rels(x) == {(g[passa], "ATPATH", g[1 - passa], "ATPATH")}
    _sao(x)


@pytest.mark.parametrize("esq,un,k", [ESQ[0], ESQ[3]])
def test_caso20_tres_paredes_alinhadas_contam_como_continua(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, ((0.0, 0.0), (3.0, 0.0))), _w(x, ((3.0, 0.0), (6.0, 0.0)))
    c = _w(x, ((3.0, 0.0), (3.0, -3.0)))
    _une(x, (a, b, c), [(0, H), (6, H), (6, -H), (3 + H, -H), (3 + H, -3), (3 - H, -3), (3 - H, -H), (0, -H)])
    _igual(_corpo(x, c), [(3 - H, -H), (3 + H, -H), (3 + H, -3), (3 - H, -3)], "a 3ª para na face")
    assert {frozenset((r[0], r[2])) for r in _rels(x)} == {frozenset(p) for p in ((a, b), (a, c), (b, c))}
    assert (a, "ATEND", c, "ATSTART") in _rels(x) and (b, "ATSTART", c, "ATSTART") in _rels(x)
    _sao(x)


def test_extra_tres_paredes_a_120_graus(novo):  # noqa: F811  nó sem contínua: cantos entre vizinhas em ângulo
    x = _abrir(novo)
    dirs = [np.array((math.cos(t), math.sin(t))) for t in (0, 2 * math.pi / 3, 4 * math.pi / 3)]
    gs = [_w(x, ((0.0, 0.0), tuple(float(v) for v in 3 * d))) for d in dirs]
    pts, r = [], H / math.sin(math.pi / 3)
    for i, d in enumerate(dirs):
        n = np.array((-d[1], d[0])) * H
        t = math.pi / 3 + i * 2 * math.pi / 3
        pts += [3 * d - n, 3 * d + n, (r * math.cos(t), r * math.sin(t))]
    _une(x, gs, pts)
    assert len(_rels(x)) == 3


def test_extra_duas_pontas_opostas_na_mesma_continua(novo):  # noqa: F811
    x = _abrir(novo)
    c = _w(x, X_SEG[0])
    a, b = _w(x, ((3.0, 0.0), (3.0, 2.0))), _w(x, ((3.0, 0.0), (3.0, -2.0)))
    _une(x, (c, a, b), _cruz(H, H))
    assert _rels(x) == {(c, "ATPATH", a, "ATSTART"), (c, "ATPATH", b, "ATSTART")}


def test_extra_so_junta_no_mesmo_nivel_e_altura(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A, alt=1.0)
    alto = _w(x, B, alt=1.0, base=1.5)  # por cima, sem se tocar
    outro = _w(x, B, nivel=next(s.GlobalId for s in x.f.by_type("IfcBuildingStorey") if s.GlobalId != _n0(x.f)))
    assert _rels(x) == set()
    for g, seg in ((a, A), (alto, B), (outro, B)):
        _igual(_corpo(x, g), _ret(*seg))
    b = _w(x, B, alt=1.0)  # controle: no mesmo nível e altura, junta
    assert _rels(x) == {(a, "ATEND", b, "ATSTART")}


@pytest.mark.parametrize("linha,y0,y1", [("direita", 0.0, 0.15), ("esquerda", -0.15, 0.0)])
def test_extra_linha_na_face_junta_pelo_corpo(novo, linha, y0, y1):  # noqa: F811
    """Corpo à esquerda (linha direita) ou à direita (linha esquerda) de quem anda de p1 a p2."""
    x = _abrir(novo)
    a, b = _w(x, A, linha=linha), _w(x, B, linha=linha)
    xa, xb = 4 + y0, 4 + y1  # descendo, a esquerda de quem anda é +x
    _une(x, (a, b), [(0, y1), (xb, y1), (xb, -3), (xa, -3), (xa, y0), (0, y0)])
    _eixo(x, a, *A)
    assert PA.ler(x.f, a).linha == linha


def test_extra_um_passo_desfaz_e_refaz_tudo(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    f0 = x.foto()
    b = _w(x, B)
    f1, r1 = x.foto(), _rels(x)
    assert _hist(x)
    assert R.diferencas(x.foto(), f0) == []
    _igual(_corpo(x, a), _ret(*A))
    assert _hist(x, refazer=True)
    assert R.diferencas(x.foto(), f1) == [] and _rels(x) == r1
    c = _w(x, ((0.0, 0.0), (0.0, -3.0)))  # a ordem de desenho sobrevive ao refazer
    assert (a, "ATSTART", c, "ATSTART") in _rels(x) and (a, "ATEND", b, "ATSTART") in _rels(x)


def test_extra_reabrir_o_arquivo_mantem_editavel_e_pegada(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    g = ifcopenshell.file.from_string(x.f.to_string())
    for w, seg in ((a, A), (b, B)):
        assert PA.reconhecer_editavel(g, w).estado == "editavel"
        geo = PA.ler(g, w)
        assert (*geo.p1, *geo.p2) == pytest.approx((*seg[0], *seg[1]), abs=1e-6)
        cantos, esp = PA.pegada(g, w)  # o piso vinculado usa isto: segue o desenhado
        _igual(Polygon(cantos), _ret(*seg), "pegada")
        assert esp == pytest.approx(0.15)


def test_extra_porta_nao_anda_quando_a_parede_junta(novo):  # noqa: F811
    from openbim_app import esquadrias as ES
    x = _abrir(novo)
    a = _w(x, A)
    tp = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    p = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", a, 1.5, 0.80, 2.10, None, True, False, tp))
    op = x.f.by_guid(p).FillsVoids[0].RelatingOpeningElement
    m0 = U.get_local_placement(op.ObjectPlacement).copy()
    b = _w(x, B)
    c = _w(x, ((0.0, 0.0), (0.0, -3.0)))
    assert len(_rels(x)) == 2
    assert np.allclose(U.get_local_placement(x.f.by_guid(p).FillsVoids[0].RelatingOpeningElement.ObjectPlacement), m0, atol=1e-6)
    assert ES.ler(x.f, p).pos_m == pytest.approx(1.5, abs=1e-6)
    _une(x, (c, a, b), [(-H, H), (4 + H, H), (4 + H, -3), (4 - H, -3), (4 - H, -H), (H, -H), (H, -3), (-H, -3)])
    _sao(x)
