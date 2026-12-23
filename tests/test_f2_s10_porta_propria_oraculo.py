# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10, porta e janela com desenho próprio (Opus; só o Opus edita). Defeito: regravar a parede ou o vão troca o desenho
importado (`esquadrias.desenho_proprio`) pelo bloco simples do programa, sem aviso. Regra:
A. Só muda de lugar (também com a parede, ou empurrada pela vizinha): a representação inteira fica igual e a peça anda junto com o
   vão, no mundo. A posição dela no vão importado é qualquer uma, e a origem do vão também: não supor as do programa.
B. Exigiria redesenhar (tipo, medida, lado de abrir, espelhar a parede): recusa, também com continuar=True, sem mudar nada, e a
   mensagem diz "desenho próprio". Em `propriedades_edicao` é PropriedadeInvalida e nunca PrecisaContinuar.
C. `esquadrias.editar_tipo` com medida nova: conta como travada (TipoComTravadas); continuando, fica com o desenho num tipo cópia.
D. É do programa só a peça igual à que `esquadrias._gravar_esquadria` grava: uma representação (Body, 1 extrusão de retângulo), sem cor,
   na posição, no centro e nas medidas dele. Corpo simples que difira em qualquer um desses pontos também é desenho próprio."""
import math

import numpy as np
import pytest

from openbim_app import edicao as ED, esquadrias as ES
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _sao, _w
from test_f2_s10_props_oraculo import _limpa, esquadria, ler, mudar, pe, recusa, tipo_esq, um_passo  # noqa: F401  (_limpa: autouse)
from s05_conteudo_aux import diferencas

FORMAS = pytest.mark.parametrize("esq,un,k,forma", [("IFC4", "MILLIMETRE", 1000.0, "itens"), ("IFC2X3", "METRE", 1.0, "mapeado")])
P80, P90, J120 = ES.FABRICA_PORTAS[1], ES.FABRICA_PORTAS[2], ES.FABRICA_JANELAS[1]


def _desenho(x, p):  # a representação inteira, sem os ids
    return repr(x.f.by_guid(p).Representation.get_info(include_identifier=False, recursive=True))


def _mundo(x, p):  # em metros
    m = np.array(ES.U.get_local_placement(x.f.by_guid(p).ObjectPlacement), float)
    return np.diag((1 / x.k, 1 / x.k, 1 / x.k, 1.0)) @ m @ np.diag((x.k, x.k, x.k, 1.0))


def _anda(dx=0.0, dy=0.0, dz=0.0, graus=0.0):
    m, a = np.eye(4), math.radians(graus)
    m[:2, :2] = (math.cos(a), -math.sin(a)), (math.sin(a), math.cos(a))
    m[:3, 3] = dx, dy, dz
    return m


def _propria(x, w, pos, forma="itens", fab=P80, peitoril=None):  # como a de outro programa: virada, e vão com outra origem
    p = esquadria(x, w, pos, fab, peitoril)
    lida = ES.ler(x.f, p)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="importada"):
        f, e = esc.arquivo, esc.arquivo.by_guid(p)
        r = e.Representation.Representations[0]
        r.Items = [r.Items[0], *(ES.UE.copy_deep(f, r.Items[0]) for _ in range(2))]
        r.Items[1].Depth, r.Items[2].Depth = 0.5 * x.k, 0.1 * x.k
        if forma == "mapeado":
            zero = f.createIfcCartesianPoint((0.0, 0.0, 0.0))
            mapa = f.createIfcRepresentationMap(f.createIfcAxis2Placement3D(zero), r)
            alvo = f.createIfcCartesianTransformationOperator3D(None, None, zero, 1.0, None)
            e.Representation.Representations = [f.createIfcShapeRepresentation(
                r.ContextOfItems, "Body", "MappedRepresentation", [f.createIfcMappedItem(mapa, alvo)])]
        pl, d = e.ObjectPlacement.RelativePlacement, 0.3 * x.k
        pl.Location.Coordinates = (1.1 * x.k, 0.12 * x.k, 0.02 * x.k)
        pl.RefDirection.DirectionRatios = (-1.0, 0.0, 0.0)
        op = e.FillsVoids[0].RelatingOpeningElement
        o, s = op.ObjectPlacement.RelativePlacement.Location, op.Representation.Representations[0].Items[0].Position.Location
        o.Coordinates = (o.Coordinates[0] - d, *o.Coordinates[1:])
        s.Coordinates = (s.Coordinates[0] + d, *s.Coordinates[1:])
    assert ES.desenho_proprio(x.f.by_guid(p)) and ES.ler(x.f, p)[2:] == pytest.approx(lida[2:], abs=1e-6)
    _sao(x)
    return p


LUGAR = {  # nome: (é janela, ação(x, parede, peça), quanto a peça anda)
    "altura_parede": (False, lambda x, a, p: mudar(x, a, altura=3.2), {}),
    "deslocamento_parede": (False, lambda x, a, p: mudar(x, a, deslocamento=0.4), {"dz": 0.4}),
    "posicao": (False, lambda x, a, p: ES.mudar(x.s, x.h, p, pos_m=2.5), {"dx": 0.5}),
    "peitoril_motor": (True, lambda x, a, p: mudar(x, p, peitoril=0.9), {"dz": -0.1}),
    "peitoril": (True, lambda x, a, p: ES.mudar(x.s, x.h, p, peitoril=0.9), {"dz": -0.1}),
    "comprimento": (False, lambda x, a, p: ED.redimensionar_parede(x.s, x.h, a, 5.0), {}),
    "vizinha_estica": (False, lambda x, a, p: ED.mover(x.s, x.h, [x.b], (0.5, 0.0, 0.0)), {}),
    "girar": (False, lambda x, a, p: ED.girar(x.s, x.h, [a], (0.0, 0.0), math.pi / 2), {"graus": 90.0}),
}


def _confere(x, p, agir, **anda):
    antes, desenho, mundo, d0 = x.foto(), _desenho(x, p), _mundo(x, p), ES.ler(x.f, p)
    assert agir() is not None
    assert _desenho(x, p) == desenho, "o desenho importado sumiu"
    np.testing.assert_allclose(_mundo(x, p), _anda(**anda) @ mundo, atol=1e-6, err_msg="a peça não acompanhou o vão")
    d1 = ES.ler(x.f, p)
    assert (d1.largura, d1.altura) == pytest.approx((d0.largura, d0.altura)) and d1.tipo == d0.tipo
    um_passo(x, antes)


@FORMAS
@pytest.mark.parametrize("caso", LUGAR)
def test_so_muda_de_lugar_leva_o_desenho(novo, esq, un, k, forma, caso):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    janela, agir, anda = LUGAR[caso]
    a, x.b = _w(x, A), _w(x, B) if caso == "vizinha_estica" else None
    p = _propria(x, a, 2.0, forma, *((J120, 1.0) if janela else ()))
    _confere(x, p, lambda: agir(x, a, p), **anda)


@FORMAS
def test_empurrada_pela_vizinha_leva_o_desenho(novo, esq, un, k, forma):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    p, q, t = esquadria(x, a := _w(x, A), 3.58), _propria(x, a, 2.70, forma), tipo_esq(x, P90)
    assert q in [y.guid for y in recusa(x, pe().PrecisaContinuar, p, tipo=t).problemas]
    _confere(x, q, lambda: mudar(x, p, tipo=t, continuar=True), dx=-0.02)


def test_janela_que_so_desce_pergunta_e_leva_o_desenho(novo):  # noqa: F811
    x = _abrir(novo)
    j = _propria(x, a := _w(x, A), 2.0, "itens", J120, 1.0)
    assert [y.guid for y in recusa(x, pe().PrecisaContinuar, a, altura=2.0).problemas] == [j]
    _confere(x, j, lambda: mudar(x, a, altura=2.0, continuar=True), dz=-0.2)


@pytest.mark.parametrize("continuar", [False, True])
@pytest.mark.parametrize("caso", ["tipo_da_porta", "parede_baixa"])
def test_motor_recusa_redesenhar(novo, caso, continuar):  # noqa: F811
    x = _abrir(novo)
    p, t = _propria(x, a := _w(x, A), 2.0), tipo_esq(x, P90)
    alvo, kw = (p, {"tipo": t}) if caso == "tipo_da_porta" else (a, {"altura": 2.0})
    e = recusa(x, pe().PropriedadeInvalida, alvo, continuar=continuar, **kw)
    assert not isinstance(e, pe().PrecisaContinuar) and "desenho próprio" in str(e)
    assert not (c := ler(x, p))["tipo"].editavel and c["tipo"].motivo and c["peitoril"].editavel


@pytest.mark.parametrize("caso", ["tipo", "fabrica", "lado", "dobradica", "espelhar"])
def test_funcao_direta_recusa_redesenhar(novo, caso):  # noqa: F811
    x = _abrir(novo)
    p, t = _propria(x, a := _w(x, A), 2.0), tipo_esq(x, P90)
    kw = {"tipo": {"tipo": t}, "fabrica": {"fabrica": ("Porta 100x210", 1.0, 2.1, "Madeira")}, "lado": {"abrir_esquerda": False},
          "dobradica": {"dobradica_inicio": True}}.get(caso)
    antes = x.foto()
    with pytest.raises(ValueError, match="desenho próprio"):
        ES.mudar(x.s, x.h, p, **kw) if kw else ED.espelhar(x.s, x.h, [a], (0.0, 1.0), (1.0, 1.0))
    assert diferencas(x.foto(), antes) == []


@FORMAS
@pytest.mark.parametrize("medida", [{"largura": 0.9}, {"altura": 2.2}], ids=["largura", "altura"])
def test_medida_do_tipo_trava_a_do_desenho_proprio(novo, esq, un, k, forma, medida):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    p, comum = _propria(x, a := _w(x, A), 1.0, forma), esquadria(x, a, 3.0)
    t, antes, desenho, mundo = ES.ler(x.f, p).tipo, x.foto(), _desenho(x, p), _mundo(x, p)
    with pytest.raises(ES.TipoComTravadas) as e:
        ES.editar_tipo(x.s, x.h, t, **medida)
    assert tuple(e.value.lista) == (p,) and diferencas(x.foto(), antes) == []
    ES.editar_tipo(x.s, x.h, t, continuar_travadas=True, **medida)
    d, c = ES.ler(x.f, p), ES.ler(x.f, comum)
    assert _desenho(x, p) == desenho and (d.largura, d.altura) == pytest.approx((0.8, 2.1)) and d.tipo != t
    np.testing.assert_allclose(_mundo(x, p), mundo, atol=1e-6)
    assert (c.largura, c.altura, c.tipo) == (pytest.approx(medida.get("largura", 0.8)), pytest.approx(medida.get("altura", 2.1)), t)
    um_passo(x, antes)


# --- corpo simples (1 extrusão de retângulo) que não é o que `_gravar_esquadria` grava ---
def _recuo(f, e, r, k):
    e.ObjectPlacement.RelativePlacement.Location.Coordinates = (0.0, 0.06 * k, 0.0)


def _virada(f, e, r, k):  # 180 graus em torno do centro do vão: ocupa o mesmo lugar
    pl, larg = e.ObjectPlacement.RelativePlacement, r.Items[0].SweptArea.XDim
    y = pl.Location.Coordinates[1] + 2 * r.Items[0].SweptArea.Position.Location.Coordinates[1]
    pl.Location.Coordinates, pl.RefDirection.DirectionRatios = (larg, y, 0.0), (-1.0, 0.0, 0.0)


def _folha(f, e, r, k):  # 70 x 3,5 cm, no mesmo centro
    r.Items[0].SweptArea.XDim, r.Items[0].SweptArea.YDim = 0.7 * k, 0.035 * k


def _planta(f, e, r, k):
    linha = f.createIfcPolyline([f.createIfcCartesianPoint((0.0, 0.0)), f.createIfcCartesianPoint((0.8 * k, 0.0))])
    e.Representation.Representations = [r, f.createIfcShapeRepresentation(r.ContextOfItems, "FootPrint", "Curve2D", [linha])]


def _cor(f, e, r, k):
    azul = f.createIfcSurfaceStyleRendering(f.createIfcColourRgb(None, 0.0, 0.0, 1.0), ReflectanceMethod="NOTDEFINED")
    estilo = f.createIfcSurfaceStyle("Azul", "BOTH", [azul])
    if f.schema == "IFC2X3":
        estilo = f.createIfcPresentationStyleAssignment([estilo])
    f.createIfcStyledItem(r.Items[0], [estilo], None)


SIMPLES = {"recuo": _recuo, "virada": _virada, "folha": _folha, "planta": _planta, "cor": _cor}
ESQUEMAS = pytest.mark.parametrize("esq,un,k", [("IFC4", "MILLIMETRE", 1000.0), ("IFC2X3", "METRE", 1.0)])
JANELA = pytest.mark.parametrize("janela", [False, True], ids=["porta", "janela"])


def _simples(x, w, pos, modo, janela):
    p = esquadria(x, w, pos, *((J120, 1.0) if janela else (P80,)))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="importada"):
        e = esc.arquivo.by_guid(p)
        SIMPLES[modo](esc.arquivo, e, e.Representation.Representations[0], x.k)
    _sao(x)
    return p


def _cores(x, p):
    return [repr([s.get_info(include_identifier=False, recursive=True) for s in i.StyledByItem])
            for r in x.f.by_guid(p).Representation.Representations for i in r.Items]


@ESQUEMAS
@JANELA
@pytest.mark.parametrize("modo", SIMPLES)
def test_corpo_simples_importado_leva_o_desenho(novo, esq, un, k, janela, modo):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    p = _simples(x, a := _w(x, A), 2.0, modo, janela)
    cores = _cores(x, p)
    _confere(x, p, lambda: mudar(x, a, altura=3.2))
    _confere(x, p, lambda: ES.mudar(x.s, x.h, p, pos_m=2.5), dx=0.5)
    assert _cores(x, p) == cores, "a cor importada sumiu"


@pytest.mark.parametrize("modo", SIMPLES)
def test_corpo_simples_importado_recusa_redesenhar(novo, modo):  # noqa: F811
    x = _abrir(novo)
    p, t = _simples(x, _w(x, A), 2.0, modo, False), tipo_esq(x, P90)
    antes = x.foto()
    with pytest.raises(ValueError, match="desenho próprio"):
        ES.mudar(x.s, x.h, p, tipo=t)
    assert diferencas(x.foto(), antes) == []


@ESQUEMAS
@JANELA
@pytest.mark.parametrize("esp", [0.15, 0.03], ids=["parede15", "parede3"])  # 3 cm: a folha afina com a parede
def test_peca_intacta_do_programa_continua_redesenhada(novo, esq, un, k, janela, esp):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    p = esquadria(x, a := _w(x, A, esp=esp), 2.0, *((J120, 1.0) if janela else (P80,)))
    assert ED.girar(x.s, x.h, [a], (0.0, 0.0), math.radians(37)) is not None
    assert ES.deslizar(x.s, x.h, p, 1.8) is not None
    larg, antes = ES.ler(x.f, p).largura + 0.1, x.foto()
    ES.editar_tipo(x.s, x.h, ES.ler(x.f, p).tipo, largura=larg)  # sem TipoComTravadas
    [r] = x.f.by_guid(p).Representation.Representations
    assert r.Items[0].SweptArea.XDim == pytest.approx(larg * k) and ES.ler(x.f, p).largura == pytest.approx(larg)
    um_passo(x, antes)
    assert ES.mudar(x.s, x.h, p, abrir_esquerda=False) is not None and ES.ler(x.f, p).abrir_esquerda is False
