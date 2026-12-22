# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S04c-A: casos fora do oráculo (par antigo, ângulo fechado, parede curta, perfil retangular de fora)."""
import math

import pytest
from s05_conteudo_aux import _limpa  # noqa: F401
from test_f2_s03_c2_oraculo import novo  # noqa: F401
from test_f2_s07_m1_oraculo import _n0
from test_f2_s04c_oraculo import ESQ, A, B, H, L_15, _une, _abrir, _corpo, _igual, _rels, _ret, _sao, _w

from openbim_app import edicao as ED
from openbim_app import esquadrias as EQ
from openbim_app import juncoes as J
from openbim_app import niveis as N
from openbim_app import paredes as PA
from openbim_app import forros as FO
from openbim_app import pisos
from test_f2_s05_m2a_oraculo import LAJE
from openbim_app.estado_projeto import codificar_guid_id


def test_par_antigo_sem_relacao_nao_junta_pela_metade(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A, juntar=None), _w(x, B, juntar=None)
    c = _w(x, ((0.0, 0.0), (0.0, -3.0)))
    assert {frozenset((r[0], r[2])) for r in _rels(x)} == {frozenset((a, c))}
    _igual(_corpo(x, b), _ret(*B))
    assert _corpo(x, a).bounds[2] == pytest.approx(4.0)


@pytest.mark.parametrize("ang,e2", [(3, 0.15), (4, 0.25)])
def test_angulo_fechado_junta(novo, ang, e2):  # noqa: F811
    x = _abrir(novo)
    t = math.radians(ang)
    a = _w(x, ((0.0, 0.0), (4.0, 0.0)))
    b = _w(x, ((4.0, 0.0), (4 - 4 * math.cos(t), -4 * math.sin(t))), e2)
    assert len(_rels(x)) == 1
    assert _corpo(x, a).intersection(_corpo(x, b)).area < 2e-6
    _sao(x)


def test_parede_curta_cede_a_grossa(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, ((0.0, 0.0), (4.0, 0.0)), 0.25)
    b = _w(x, ((4.0, 0.0), (4.0, -0.2)))
    assert len(_rels(x)) == 1
    _igual(_corpo(x, b), [(4 - H, -0.125), (4 + H, -0.125), (4 + H, -0.2), (4 - H, -0.2)])


def test_perfil_retangular_de_fora_nao_e_trocado(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, ((0.0, 0.0), (6.0, 0.0)), juntar=None)
    with x.s.escrever() as esc:
        with x.h.transacao(esc, rotulo="t") as t:
            f = esc.arquivo
            pos = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((3000.0, 0.0)), None)
            PA._corpo(f, a).SweptArea = f.createIfcRectangleProfileDef("AREA", None, pos, 6000.0, 150.0)
            assert J.resolver(f, t.lado, [a]) == set()
    assert PA._corpo(x.f, a).SweptArea.is_a("IfcRectangleProfileDef")


@pytest.mark.parametrize("modulo", [ED, PA], ids=["edicao", "paredes"])
def test_mover_parede_de_fora_em_meia_esquadria_nao_perde_o_corte(novo, modulo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A, juntar=None)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        pts = PA._corpo(x.f, a).SweptArea.OuterCurve.Points
        for p in (pts[2],):  # canto recuado 75 mm
            p.Coordinates = (p.Coordinates[0] - 75.0, p.Coordinates[1])
    antes = _corpo(x, a)
    modulo.mover(x.s, x.h, [a], (0.0, 1.0, 0.0))
    assert _corpo(x, a).area == pytest.approx(antes.area, abs=1e-9)


def test_prender_o_topo_refaz_quem_passa(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A, 0.25, 1.0), _w(x, B, 0.15, 1.0)
    assert {r[0] for r in _rels(x)} == {a}
    PA.mudar(x.s, x.h, b, topo_preso=True)
    assert {r[0] for r in _rels(x)} == {b}


def _fora(x, fn):  # edição de outro programa
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="de fora"):
        fn(esc.arquivo)


def _sem_sobreposicao(x, gs):
    for r in _rels(x):
        assert _corpo(x, r[0]).intersection(_corpo(x, r[2])).area < 2e-6, r
    assert all(PA.reconhecer_editavel(x.f, g).estado == "editavel" for g in gs)


@pytest.mark.parametrize("un,k", [("METRE", 1.0), ("MILLIMETRE", 1000.0)])
@pytest.mark.parametrize("segs,esps", [
    ([((0, 4), (0, 2)), ((0, 2), (4, 4)), ((0, 2), (4, 2))], [0.25, 0.25, 0.15]),  # contorno inválido em metros
    ([((4, 2), (0, 4)), ((0, 4), (4, 0)), ((0, 4), (2, 4))], [0.15, 0.25, 0.15]),  # leque fechado sobrepunha
], ids=["lasca", "leque"])
def test_no_de_tres_nao_trava_nem_sobrepoe(novo, un, k, segs, esps):  # noqa: F811
    x = _abrir(novo, "IFC4", un, k)
    gs = [_w(x, tuple(tuple(map(float, p)) for p in s), e) for s, e in zip(segs, esps)]
    _sem_sobreposicao(x, gs)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="t") as t:
        assert J.resolver(esc.arquivo, t.lado, gs) == set()


def test_cor_e_camada_de_parede_de_fora_ficam(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A, juntar=None)

    def pintar(f):
        cor = f.createIfcSurfaceStyle("cor", "BOTH", [f.createIfcSurfaceStyleShading(f.createIfcColourRgb(None, 1.0, 0.0, 0.0), 0.0)])
        f.createIfcStyledItem(PA._corpo(f, a), [cor], None)
        f.createIfcPresentationLayerAssignment("L", None, [PA._corpo(f, a)], None)

    _fora(x, pintar)
    _w(x, B)
    assert len(_rels(x)) == 1 and len(x.f.by_type("IfcExtrudedAreaSolid")) == 2
    assert PA._corpo(x.f, a).StyledByItem
    assert x.f.by_type("IfcPresentationLayerAssignment")[0].AssignedItems[0] == PA._corpo(x.f, a)


@pytest.mark.parametrize("nivel", ["forma", "representacao", "solido"])
def test_forma_compartilhada_nao_muda_a_outra_parede(novo, nivel):  # noqa: F811
    x = _abrir(novo)
    a, c = _w(x, A, juntar=None), _w(x, ((0.0, 10.0), (4.0, 10.0)), juntar=None)

    def dividir(f):
        wa, wc = f.by_guid(a), f.by_guid(c)
        if nivel == "forma":
            wc.Representation = wa.Representation
        elif nivel == "representacao":
            wc.Representation.Representations = wa.Representation.Representations
        else:
            next(r for r in wc.Representation.Representations if r.RepresentationIdentifier == "Body").Items = [PA._corpo(f, a)]

    _fora(x, dividir)
    _w(x, B)
    _igual(_corpo(x, c), _ret((0.0, 10.0), (4.0, 10.0)))


def test_parede_inclinada_em_metros_nao_e_regravada_a_toa(novo):  # noqa: F811
    x = _abrir(novo, "IFC4", "METRE", 1.0)
    gs = [_w(x, ((0.0, 0.0), (3.1, 1.7))), _w(x, ((3.1, 1.7), (7.3, 1.1)))]
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="t") as t:
        assert J.resolver(esc.arquivo, t.lado, gs) == set()


def test_resolver_so_le_quem_esta_perto(novo, monkeypatch):  # noqa: F811
    x = _abrir(novo)
    for i in range(8):
        _w(x, ((20.0 * i, 50.0), (20.0 * i + 4, 50.0)), juntar=None)
    lidas, ler = [], J._ler
    monkeypatch.setattr(J, "_ler", lambda f, w, d: lidas.append(w.GlobalId) or ler(f, w, d))
    a = _w(x, A)
    assert lidas == [a]


@pytest.mark.parametrize("esq,un,k", ESQ)
def test_gatilhos_sem_orfaos(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b, c = _w(x, A), _w(x, B), _w(x, ((2.0, -3.0), (2.0, 0.0)))
    J.nao_juntar(x.s, x.h, b, "inicio")
    _sao(x)
    J.nao_juntar(x.s, x.h, b, "inicio", bloquear=False)
    _sao(x)
    ED.copiar(x.s, x.h, [a, b, c], (0.0, 10.0, 0.0))
    _sao(x)
    ED.espelhar(x.s, x.h, [a, b, c], (-5.0, 0.0), (-5.0, 1.0))
    _sao(x)
    ED.mover(x.s, x.h, [c], (0.02, 0.0, 0.0))
    _sao(x)
    PA.mover(x.s, x.h, [c], (0.5, 1.0, 0.0))
    _sao(x)
    ED.apagar(x.s, x.h, [b])
    _sao(x)
    ED.apagar(x.s, x.h, [a, c])
    _sao(x)


@pytest.mark.parametrize("esq,un,k", ESQ)
def test_porta_em_parede_junta_se_edita(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    geo = {"parede": a, "categoria": "porta", "pos_m": 2.0, "largura": 0.8, "altura": 2.1}
    EQ.criar(x.s, x.h, EQ.GeoEsquadria(*[geo.get(n) for n in EQ.GeoEsquadria._fields]), fabrica=("Porta", "Madeira"))
    ED.girar(x.s, x.h, [a, b], (0.0, 0.0), 1.0)
    ED.girar(x.s, x.h, [a, b], (0.0, 0.0), -1.0)
    _une(x, (a, b), L_15)
    ED.mover_pontas(x.s, x.h, a, (0.0, 0.0), (5.0, 0.0))
    ED.redimensionar_parede(x.s, x.h, a, 4.0)
    assert PA._analisar(x.f, a, permitir_abertura=True)[0] is None
    _sao(x)


def test_desenhar_parede_nao_trava_outra(novo):  # noqa: F811
    x = _abrir(novo)
    gs = [_w(x, ((1.5, 3.0), (0.0776470300848432, 4.5))),
          _w(x, ((3.0, 1.5), (0.0433812921988965, 4.5)), 0.10),
          _w(x, ((4.5, 3.0), (1.5817467643279792, 3.0)), 0.25, 1.0),
          _w(x, ((0.0, 1.5), (0.0, 4.5)), 0.25, 1.0)]
    assert [PA._analisar(x.f, g, permitir_abertura=True)[0] for g in gs] == [None] * 4
    _sao(x)


@pytest.mark.parametrize("esq,un,k", ESQ)
def test_apagar_nivel_limpa_o_nao_juntar(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    nivel = _n0(x.f)
    a = _w(x, A)
    J.nao_juntar(x.s, x.h, a, "inicio")
    N.aplicar(x.s, x.h, [N.Apagar(nivel, None)])
    assert x.h._lat.obter("juncoes", codificar_guid_id(a)) is None


@pytest.mark.parametrize("esq,un,k", ESQ)
def test_comodo_de_forro_e_piso_com_paredes_juntas(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    cantos = [(0.0, 0.0), (4.0, 0.0), (5.0, 3.0), (0.0, 3.0)]  # um lado inclinado: bico fora do retangulo
    ws = [_w(x, (cantos[i], cantos[(i + 1) % 4])) for i in range(4)]
    assert len(_rels(x)) == 4
    n0 = _n0(x.f)
    pecas = []
    for M, geo in ((FO, lambda r: FO.GeoForro(n0, (r,), 2.6, None)),
                   (pisos, lambda r: pisos.GeoPiso(n0, (r,), 0.0, tl, False))):
        tl = pisos.criar_tipo(x.s, x.h, f"Laje {len(pecas)}", [LAJE])
        reg, lig = M.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna")
        assert set(lig) == set(ws)
        g = M.criar(x.s, x.h, geo(reg), vinculo=pisos.Vinculo("face_interna", lig, ()),
                    fabrica=("Gesso", [("Gesso", 0.0125, "acabamento")]) if M is FO else None)
        pecas.append((M, g, reg))
    for _, _, reg in pecas:
        assert min(p[0] for p in reg.contorno) == pytest.approx(H, abs=1e-6)
    PA.mover(x.s, x.h, [ws[3]], (0.5, 0.0, 0.0))  # para dentro do comodo; forro e piso seguem
    for M, g, _ in pecas:
        assert not M.solto(x.h, g)
        assert min(p[0] for p in M.ler(x.f, g).regioes[0].contorno) == pytest.approx(H + 0.5, abs=1e-6)
    _sao(x)


def test_relacao_da_parede_com_ela_mesma_nao_vira_par(novo):  # noqa: F811
    x = _abrir(novo)
    a = x.f.by_guid(_w(x, A))
    _fora(x, lambda f: PA._rel(f, "IfcRelConnectsPathElements", Description=PA.JUNCAO, RelatingElement=a, RelatedElement=a,
                               RelatingPriorities=[], RelatedPriorities=[], RelatingConnectionType="ATEND",
                               RelatedConnectionType="ATSTART"))
    assert J.pares_unidos(x.f) == set()
