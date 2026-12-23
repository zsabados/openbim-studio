# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10-B, 2ª parte (Opus; só o Opus edita): os 2 bloqueios da revisão. Complementa test_f2_s10_props_oraculo_b.py.
1. `paredes.editar_tipo` e `editar_tipo_camadas`: parede com porta ou janela de desenho próprio (corpo que não é 1 extrusão de
   retângulo) conta como travada; o desenho nunca some. Porta com o corpo do programa continua sem travar (oráculo _b).
2. Piso e forro: o nome só acompanha o tipo se ainda era o nome do tipo antigo, também quando a peça só segue as paredes."""
import pytest

from openbim_app import edicao as ED, esquadrias as ES, forros as FO, paredes as PA, pisos as PI, regiao_piso as RP
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, _abrir, _corpo, _igual, _n0, _w
from test_f2_s10_props_oraculo import ESQ, _limpa, esquadria, geo, mudar, um_passo  # noqa: F401  (_limpa: fixture autouse)

QUADRO = (((0.0, 0.0), (4.0, 0.0)), ((4.0, 0.0), (4.0, -3.0)), ((4.0, -3.0), (0.0, -3.0)), ((0.0, -3.0), (0.0, 0.0)))


# --- 1. desenho próprio da porta ou janela ---
def _corpo_esq(x, p):
    [r] = [r for r in x.f.by_guid(p).Representation.Representations if r.RepresentationIdentifier == "Body"]
    return r


def _desenho(x, p):  # conteúdo do corpo, sem os ids
    return repr([i.get_info(include_identifier=False, recursive=True) for i in _corpo_esq(x, p).Items])


def _desenhar(x, p, forma):
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="desenho próprio"):
        f, r = esc.arquivo, _corpo_esq(x, p)
        [sol] = r.Items
        if forma == "varios_itens":
            r.Items = [sol, *(ES.UE.copy_deep(f, sol) for _ in range(2))]
        else:
            velho = sol.SweptArea
            sol.SweptArea = f.createIfcCircleProfileDef("AREA", None, ES.UE.copy_deep(f, velho.Position), 0.3 * x.k)
            ES._limpar_velhos(f, [velho])


@ESQ
@pytest.mark.parametrize("forma", ["varios_itens", "redondo"])
@pytest.mark.parametrize("camadas", [False, True], ids=["editar_tipo", "camadas"])
@pytest.mark.parametrize("fab,peit", [(ES.FABRICA_PORTAS[1], None), (ES.FABRICA_JANELAS[1], 1.0)], ids=["porta", "janela"])
def test_espessura_do_tipo_nao_apaga_o_desenho(novo, esq, un, k, forma, camadas, fab, peit):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, ((0.0, 5.0), (4.0, 5.0)))
    p, comum, t = esquadria(x, a, 2.0, fab, peit), esquadria(x, b, 2.0, fab, peit), geo(x, a).tipo
    _desenhar(x, p, forma)

    def editar(**kw):
        if camadas:
            return PA.editar_tipo_camadas(x.s, x.h, t, camadas=(("Alvenaria", 0.20, "estrutura"),), **kw)
        return PA.editar_tipo(x.s, x.h, t, "Parede 20 cm", 0.20, "Alvenaria", **kw)

    antes, desenho, corpo = x.foto(), _desenho(x, p), _corpo(x, a)
    with pytest.raises(PA.TipoComTravadas) as e:
        editar()
    assert e.value.lista == (a,) and x.foto() == antes, "só a parede do desenho próprio trava; nada muda"
    editar(continuar_travadas=True)
    assert _desenho(x, p) == desenho and geo(x, a).tipo != t
    _igual(_corpo(x, a), corpo, "travada fica")
    assert geo(x, b).tipo == t and geo(x, b).espessura == pytest.approx(0.20, abs=1e-6)
    assert ES.ler(x.f, comum).pos_m == pytest.approx(2.0, abs=1e-6)
    um_passo(x, antes)


# --- 2. nome de piso e forro ---
def _laje(x, classe):  # (paredes, peça ligada a elas)
    ws = [_w(x, s) for s in QUADRO]
    contorno, _ = RP.regiao_por_ponto({w: PA.pegada(x.f, w) for w in ws}, (2.0, -1.5), "face_interna")
    regs, vinc = (PI.Regiao(tuple(contorno), ()),), PI.Vinculo("face_interna", tuple(ws), ())
    if classe == "piso":
        t = PI.criar_tipo(x.s, x.h, "Laje 10", (("Concreto", 0.10, "estrutura"),))
        return ws, PI.criar(x.s, x.h, PI.GeoPiso(_n0(x.f), regs, 0.0, t, False), vinculo=vinc)
    t = FO.criar_tipo(x.s, x.h, "Gesso", (("Gesso", 0.0125, "acabamento"),))
    return ws, FO.criar(x.s, x.h, FO.GeoForro(_n0(x.f), regs, 2.5, t), vinculo=vinc)


@ESQ
@pytest.mark.parametrize("classe", ["piso", "forro"])
@pytest.mark.parametrize("via", ["painel", "editar_tipo"])
def test_laje_que_segue_as_paredes_fica_com_o_nome(novo, esq, un, k, classe, via):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    ws, g = _laje(x, classe)
    ED.renomear(x.s, x.h, g, "Sala")
    t = PA.criar_tipo(x.s, x.h, "Parede 25 cm", 0.25, "Tijolo") if via == "painel" else geo(x, ws[0]).tipo
    corpo, antes = _corpo(x, g), x.foto()
    if via == "painel":
        mudar(x, ws, tipo=t)
    else:
        PA.editar_tipo(x.s, x.h, t, "Parede 25 cm", 0.25, "Alvenaria")
    assert _corpo(x, g).area < corpo.area - 0.1, "a peça acompanhou as paredes"
    assert x.f.by_guid(g).Name == "Sala"
    um_passo(x, antes)


@pytest.mark.parametrize("classe", ["piso", "forro"])
def test_nome_pela_funcao_da_classe(novo, classe):  # noqa: F811
    x = _abrir(novo)
    _ws, g = _laje(x, classe)
    m, medida = (PI, "deslocamento") if classe == "piso" else (FO, "altura")
    novo_t = m.criar_tipo(x.s, x.h, "Outro", (("Madeira", 0.03, "acabamento"),))
    t0 = ES.UE.get_type(x.f.by_guid(g)).GlobalId
    m.mudar(x.s, x.h, g, tipo=novo_t)
    assert x.f.by_guid(g).Name == "Outro", "nome automático acompanha"
    ED.renomear(x.s, x.h, g, "Sala")
    m.mudar(x.s, x.h, g, **{medida: 2.3})
    assert x.f.by_guid(g).Name == "Sala"
    m.mudar(x.s, x.h, g, tipo=t0)
    assert x.f.by_guid(g).Name == "Sala"
