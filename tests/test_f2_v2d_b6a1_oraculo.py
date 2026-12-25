# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-B6a1 (Opus; só o Opus edita): mover na altura. Hoje falha: `propriedades_edicao.mover_altura` não existe.
  mover_altura(sessao, historico, guids, dz, *, continuar=False) -> transacao.Resumo | None      dz em metros, para cima > 0.
Cada peça soma `dz` ao valor DELA (base, deslocamento ou peitoril), tudo num passo só, sem trocar de nível. dz = 0 ou lista vazia: None.
Topo preso: só a base anda. Porta, janela e rodapé da parede selecionada vão com ela, sem somar de novo.
PropriedadeInvalida: sem conserto. PrecisaContinuar: porta ou janela que não cabe. Recusa não grava nada e diz o nome da peça.
As caixas vêm da geometria gerada pelo ifcopenshell, no mundo, em metros: nada além do esperado pode andar, nem em X e Y."""
import ifcopenshell.geom
import numpy as np
import pytest

from openbim_app import edicao as ED, esquadrias as ES, estrutura as ET, forros as FO, paredes as PA, pisos as PI
from openbim_app.estado_projeto import codificar_guid_id as cod
from s05_conteudo_aux import diferencas
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _n0, _rels, _w
from test_f2_s07b_rodape_oraculo import _manchas
from test_f2_s10_porta_propria_oraculo import FORMAS, J120, _confere, _propria
from test_f2_s10_props_oraculo import (  # noqa: F401  (_limpa: fixture autouse)
    ESQ, _limpa, esquadria, geo, mudar, pe, pilar, piso, um_passo, viga)
from test_f2_s10_props_oraculo_d import _comodo, _em
from test_f2_s10_props_oraculo_d2 import PA_presa, _comodo_cheio, n1_de, no_z, rodape

LONGE = (0.0, 5.0), (4.0, 5.0)
DZ = pytest.mark.parametrize("dz", [0.3, -0.3], ids=["sobe", "desce"])


def mover(x, gs, dz, **kw):
    return pe().mover_altura(x.s, x.h, [gs] if isinstance(gs, str) else list(gs), dz, **kw)


def nega(x, gs, dz, nome=None, **kw):  # sem conserto: igual com e sem continuar
    antes = x.foto()
    for continuar in (False, True):
        with pytest.raises(pe().PropriedadeInvalida) as e:
            mover(x, gs, dz, continuar=continuar, **kw)
        assert not isinstance(e.value, pe().PrecisaContinuar), "não oferecer Continuar se não há conserto"
        assert diferencas(x.foto(), antes) == [], "recusa não muda nada"
        assert nome is None or nome in str(e.value), f"o aviso não diz qual peça: {e.value}"
    return str(e.value)


def pergunta(x, gs, dz, *esperadas):
    antes = x.foto()
    with pytest.raises(pe().PrecisaContinuar) as e:
        mover(x, gs, dz)
    assert diferencas(x.foto(), antes) == []
    assert sorted(p.guid for p in e.value.problemas) == sorted(esperadas) and all(p.texto.strip() for p in e.value.problemas)


def caixas(x):  # {guid: (x0, y0, z0, x1, y1, z1)} de tudo que tem forma, vãos inclusive
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    out = {}
    for e in x.f.by_type("IfcElement"):
        if e.Representation:
            v = np.array(ifcopenshell.geom.create_shape(st, e).geometry.verts).reshape(-1, 3)
            out[e.GlobalId] = (*v.min(0), *v.max(0))
    return out


def vao(x, p):
    return x.f.by_guid(p).FillsVoids[0].RelatingOpeningElement.GlobalId


def andou(x, antes, **quem):
    """quem: inteiras=[...] andam `dz`; bases=[...] só a face de baixo. O resto fica exatamente onde estava."""
    dz, inteiras, bases = quem["dz"], quem.get("inteiras", ()), quem.get("bases", ())
    depois = caixas(x)
    assert depois.keys() == antes.keys()
    for g, c in antes.items():
        d0, d1 = (dz, dz) if g in inteiras else (dz, 0.0) if g in bases else (0.0, 0.0)
        esperada = (c[0], c[1], c[2] + d0, c[3], c[4], c[5] + d1)
        assert depois[g] == pytest.approx(esperada, abs=2e-6), f"{x.f.by_guid(g).is_a()} {x.f.by_guid(g).Name}"


def nomear(x, **nomes):
    for nome, g in nomes.items():
        ED.renomear(x.s, x.h, g, nome)


def editar(x, fn):
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="prepara") as t:
        fn(t)


def forro(x, desl=2.5):
    t = FO.criar_tipo(x.s, x.h, "Gesso", (("Gesso", 0.0125, "acabamento"),))
    return FO.criar(x.s, x.h, FO.GeoForro(_n0(x.f), PI.ler(x.f, piso(x)).regioes, desl, t))


# --- parede solta ---
@ESQ
@DZ
def test_parede_solta_anda_inteira_com_porta_e_janela(novo, esq, un, k, dz):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A, base=0.5)
    p, j = esquadria(x, a, 1.0), esquadria(x, a, 3.0, J120, 1.0)
    cs, antes = caixas(x), x.foto()
    assert mover(x, a, dz) is not None
    assert (geo(x, a).base, geo(x, a).altura, geo(x, a).nivel) == (pytest.approx(0.5 + dz, abs=1e-6), pytest.approx(2.8, abs=1e-6), _n0(x.f))
    assert [ES.ler(x.f, g).peitoril for g in (p, j)] == pytest.approx([0.0, 1.0], abs=1e-6)
    andou(x, cs, dz=dz, inteiras=(a, p, j, vao(x, p), vao(x, j)))
    um_passo(x, antes)


def test_cada_parede_soma_a_partir_da_sua_base(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A, base=0.2), _w(x, LONGE, base=1.0, alt=2.5)
    cs = caixas(x)
    mover(x, (a, b, a), 0.3)
    assert [geo(x, g).base for g in (a, b)] == pytest.approx([0.5, 1.3], abs=1e-6)
    andou(x, cs, dz=0.3, inteiras=(a, b))


@ESQ
def test_canto_em_L_a_outra_nao_muda(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    rels, cs, gb, antes = _rels(x), caixas(x), geo(x, b), x.foto()
    assert rels
    mover(x, a, 0.3)
    andou(x, cs, dz=0.3, inteiras=(a,))
    assert geo(x, b) == gb and _rels(x) == rels
    um_passo(x, antes)


def test_parede_acima_da_vizinha_solta_a_juncao_e_refaz_ao_descer(novo):  # noqa: F811
    x = _abrir(novo)
    a, _b = _w(x, A), _w(x, B)
    rels, cs = _rels(x), caixas(x)
    mover(x, a, 3.5)
    assert _rels(x) == set()
    mover(x, a, -3.5)
    assert _rels(x) == rels
    andou(x, cs, dz=0.0)


# --- parede com o topo preso ---
@ESQ
@DZ
def test_parede_presa_so_a_base_anda(novo, esq, un, k, dz):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    p = esquadria(x, a, 2.0)
    PA_presa(x, a)  # 3,00 de altura
    reg, cs, antes = x.h._lat.obter("paredes", cod(a)), caixas(x), x.foto()
    mover(x, a, dz)
    assert (geo(x, a).base, geo(x, a).altura) == pytest.approx((dz, 3.0 - dz), abs=1e-6)
    assert ES.ler(x.f, p).peitoril == pytest.approx(0.0, abs=1e-6) and x.h._lat.obter("paredes", cod(a)) == reg
    andou(x, cs, dz=dz, inteiras=(p, vao(x, p)), bases=(a,))
    um_passo(x, antes)


def test_parede_presa_porta_nao_cabe_mais(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    p = esquadria(x, a, 2.0)
    PA_presa(x, a)
    pergunta(x, a, 1.0, p)
    antes = x.foto()
    mover(x, a, 1.0, continuar=True)
    d = ES.ler(x.f, p)
    assert geo(x, a).altura == pytest.approx(2.0, abs=1e-6)
    assert (d.altura, d.peitoril, d.largura, d.pos_m) == pytest.approx((2.0, 0.0, 0.8, 2.0), abs=1e-6)
    um_passo(x, antes)


@pytest.mark.parametrize("classe", ["parede", "pilar"])
def test_presa_com_menos_de_1_cm_recusa(novo, classe):  # noqa: F811
    x = _abrir(novo)
    if classe == "parede":
        g = _w(x, A)
        PA.mudar(x.s, x.h, g, topo_preso=True)
    else:
        g = pilar(x)
        ET.mudar_pilar(x.s, x.h, g, topo_preso=True)
    nomear(x, Teimosa=g)
    for dz in (2.995, 3.0, 4.0):
        nega(x, g, dz, "Teimosa")
    mover(x, g, 2.98)
    assert (geo(x, g) if classe == "parede" else ET.ler_pilar(x.f, g)).altura == pytest.approx(0.02, abs=1e-6)


# --- porta e janela ---
@ESQ
@DZ
def test_janelas_mudam_o_peitoril_cada_uma_do_seu(novo, esq, un, k, dz):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    j1, j2, fora = esquadria(x, a, 0.7, J120, 1.0), esquadria(x, a, 2.0, J120, 0.6), esquadria(x, a, 3.3, J120, 1.0)
    cs, antes = caixas(x), x.foto()
    mover(x, (j1, j2), dz)
    assert [ES.ler(x.f, g).peitoril for g in (j1, j2, fora)] == pytest.approx([1.0 + dz, 0.6 + dz, 1.0], abs=1e-6)
    andou(x, cs, dz=dz, inteiras=(j1, j2, vao(x, j1), vao(x, j2)))
    um_passo(x, antes)


def test_porta_junto_com_a_parede_nao_sobe_duas_vezes(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, LONGE)
    p, r, j = esquadria(x, a, 2.0), rodape(x, a), esquadria(x, b, 2.0, J120, 1.0)
    cs, antes = caixas(x), x.foto()
    mover(x, (p, r, a, j), 0.3)  # a janela é de outra parede: sobe pelo peitoril
    assert [ES.ler(x.f, g).peitoril for g in (p, j)] == pytest.approx([0.0, 1.3], abs=1e-6)
    andou(x, cs, dz=0.3, inteiras=(a, p, r, vao(x, p), j, vao(x, j)))
    um_passo(x, antes)


def test_abaixo_da_base_da_parede_recusa(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A, base=0.5)  # conta da base da parede, não do nível
    p, j = esquadria(x, a, 1.0), esquadria(x, a, 3.0, J120, 1.0)
    nomear(x, Entrada=p, Vista=j)
    nega(x, p, -0.1, "Entrada")
    nega(x, j, -1.01, "Vista")
    mover(x, j, -1.0)
    assert ES.ler(x.f, j).peitoril == pytest.approx(0.0, abs=1e-6)


def test_passa_do_topo_pergunta_e_para_no_topo(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    j, p = esquadria(x, a, 1.0, J120, 1.0), esquadria(x, a, 3.0)
    pergunta(x, (j, p), 0.65, j)  # 1,65 + 1,20 > 2,80; a porta vai a 2,75
    antes, tipo = x.foto(), ES.ler(x.f, j).tipo
    mover(x, (j, p), 0.65, continuar=True)
    assert [ES.ler(x.f, g).peitoril for g in (j, p)] == pytest.approx([1.6, 0.65], abs=1e-6)
    assert ES.ler(x.f, j).tipo == tipo and ES.ler(x.f, j).altura == pytest.approx(1.2, abs=1e-6)
    um_passo(x, antes)


@FORMAS
@pytest.mark.parametrize("quem", ["parede", "janela"])
def test_desenho_proprio_vai_junto(novo, esq, un, k, forma, quem):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    j = _propria(x, a, 2.0, forma, J120, 1.0)
    _confere(x, j, lambda: mover(x, a if quem == "parede" else j, 0.3), dz=0.3)


# --- pilar e viga ---
@ESQ
@DZ
def test_pilar_solto_e_preso_com_recuo(novo, esq, un, k, dz):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    solto, preso = pilar(x), pilar(x, (12.0, 8.0))
    ET.mudar_pilar(x.s, x.h, preso, topo_preso=True)
    reg = {**x.h._lat.obter("estrutura", cod(preso)), "deslocamento_topo": -0.2}
    editar(x, lambda t: t.lado.alterar("estrutura", cod(preso), reg))
    mudar(x, preso, deslocamento=0.1)
    cs, antes = caixas(x), x.foto()
    mover(x, (solto, preso), dz)
    gs, gp = ET.ler_pilar(x.f, solto), ET.ler_pilar(x.f, preso)
    assert (gs.base, gs.altura, gp.base, gp.altura) == pytest.approx((dz, 2.8, 0.1 + dz, 2.7 - dz), abs=1e-6)
    assert x.h._lat.obter("estrutura", cod(preso)) == reg
    andou(x, cs, dz=dz, inteiras=(solto,), bases=(preso,))
    um_passo(x, antes)


@ESQ
def test_viga_anda_e_segue_presa_ao_nivel(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    v = viga(x)
    if x.h._lat.obter("estrutura", cod(v)) is None:
        ET.mudar_viga(x.s, x.h, v, acompanhar=True)
    reg, cs, antes = x.h._lat.obter("estrutura", cod(v)), caixas(x), x.foto()
    mover(x, v, -0.3)
    assert ET.ler_viga(x.f, v).deslocamento == pytest.approx(2.5, abs=1e-6)
    assert x.h._lat.obter("estrutura", cod(v)) == {**reg, "deslocamento_topo": pytest.approx(reg["deslocamento_topo"] - 0.3, abs=1e-6)}
    andou(x, cs, dz=-0.3, inteiras=(v,))
    um_passo(x, antes)


# --- piso e forro ---
def _regs(x):
    return [r for fam in (PI.PISO, PI.FORRO) for r in PI.registros(x.h._lat, fam.colecao)]


@pytest.mark.parametrize("quem", ["piso", "paredes", "tudo"])
def test_piso_ligado_segue_ligado_e_com_o_mesmo_contorno(novo, quem):  # noqa: F811
    x, _n1, ws, s = _comodo(novo)
    mudar(x, ws, altura=3.0)  # aqui as paredes se juntam
    regs, contorno, rels, cs, antes = _regs(x), PI.ler(x.f, s).regioes[0].contorno, _rels(x), caixas(x), x.foto()
    assert regs and not PI.solto(x.h, s)
    gs = {"piso": [s], "paredes": ws, "tudo": [*ws, s]}[quem]
    mover(x, gs, 0.3)  # sem pergunta
    [reg] = PI.ler(x.f, s).regioes
    assert _regs(x) == regs and _rels(x) == rels and not reg.furos
    assert np.array(reg.contorno) == pytest.approx(np.array(contorno), abs=1e-6)
    andou(x, cs, dz=0.3, inteiras=gs)
    um_passo(x, antes)


def test_comodo_cheio_anda_igual(novo):  # noqa: F811
    x, _n1, ws, s, fo, rs = _comodo_cheio(novo)
    mudar(x, ws, altura=3.0)
    regs, cs, antes = _regs(x), caixas(x), x.foto()
    mover(x, (*ws, s, fo), 0.3)
    assert _regs(x) == regs and FO.ler(x.f, fo).altura == pytest.approx(2.8, abs=1e-6)
    andou(x, cs, dz=0.3, inteiras=(*ws, s, fo, *rs))
    um_passo(x, antes)


@ESQ
def test_forro_no_limite(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    fo = forro(x)
    nomear(x, Gessinho=fo)
    for dz in (-2.5, -2.6):
        nega(x, fo, dz, "Gessinho")
    cs, antes = caixas(x), x.foto()
    mover(x, fo, -2.49)
    assert FO.ler(x.f, fo).altura == pytest.approx(0.01, abs=1e-6)
    andou(x, cs, dz=-2.49, inteiras=(fo,))
    um_passo(x, antes)


# --- rodapé ---
def test_rodape_sobe_com_a_parede_para_no_piso_e_volta(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, LONGE)
    ra, rb = rodape(x, a), rodape(x, b, (2.0, 4.0))
    mover(x, a, 0.3)
    no_z(x, ra, 0.3)
    no_z(x, rb, 0.0)
    mover(x, a, -0.6)  # parede 0,30 abaixo do nível: o rodapé fica no piso (PO, 23/12)
    no_z(x, ra, 0.0)
    mover(x, a, 0.3)
    no_z(x, ra, 0.0)


def test_rodape_sem_a_parede_dele_recusa(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, LONGE)
    r = rodape(x, a)
    for gs in ((r,), (r, b)):
        assert "o rodapé acompanha a parede" in nega(x, gs, 0.3)


@pytest.mark.parametrize("com_outra", [False, True])
def test_janela_que_chega_ao_chao_corta_o_rodape(novo, com_outra):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, LONGE)
    j, r = esquadria(x, a, 2.0, J120, 0.3), rodape(x, a)
    n0, antes = len(_manchas(x.f, r)), x.foto()
    mover(x, (j, b) if com_outra else (j,), -0.3)
    assert (n0, len(_manchas(x.f, r))) == (1, 2)
    um_passo(x, antes)
    mover(x, (j, b) if com_outra else (j,), 0.3)
    assert len(_manchas(x.f, r)) == 1


# --- várias peças ---
@ESQ
def test_uma_de_cada_classe_soma_a_mesma_diferenca(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A, base=0.1), _w(x, LONGE)
    j, c, v, fo = esquadria(x, b, 2.0, J120, 0.9), pilar(x, base=0.2), viga(x), forro(x)
    [s] = [e.GlobalId for e in x.f.by_type("IfcSlab")]
    gs, cs, antes = (a, j, c, v, fo, s), caixas(x), x.foto()
    mover(x, gs, 0.3)
    assert {_em(x, g) for g in (a, c, v, fo, s)} == {_n0(x.f)}
    andou(x, cs, dz=0.3, inteiras=(*gs, vao(x, j)))
    um_passo(x, antes)


def test_sobe_e_desce_volta_ao_inicio(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    p, j, r = esquadria(x, a, 1.0), esquadria(x, b, 1.5, J120, 1.0), rodape(x, a)
    c, s = pilar(x), piso(x)
    cs, rels, gs = caixas(x), _rels(x), (a, j, c, s)
    lidas = [geo(x, a), geo(x, b), ET.ler_pilar(x.f, c), PI.ler(x.f, s), *(ES.ler(x.f, g) for g in (p, j))]
    for dz in (0.1, 0.2, -0.3):  # 0,1 + 0,2 - 0,3 não dá zero em ponto flutuante
        mover(x, gs, dz)
    andou(x, cs, dz=0.0)
    assert _rels(x) == rels and r
    for lida, agora in zip(lidas, [geo(x, a), geo(x, b), ET.ler_pilar(x.f, c), PI.ler(x.f, s), *(ES.ler(x.f, g) for g in (p, j))]):
        assert [v for v in agora if not isinstance(v, float)] == [v for v in lida if not isinstance(v, float)]
        assert [v for v in agora if isinstance(v, float)] == pytest.approx([v for v in lida if isinstance(v, float)], abs=1e-6)


def test_porta_no_chao_sobe_e_desce_sem_recusa_por_arredondamento(novo):  # noqa: F811
    x = _abrir(novo, "IFC2X3", "METRE", 1.0)
    p = esquadria(x, _w(x, A), 2.0)
    for dz in (0.1, 0.2, -0.3, 0.3, -0.1, -0.2):
        mover(x, p, dz)
    assert ES.ler(x.f, p).peitoril == pytest.approx(0.0, abs=1e-6)


# --- recusas: nada grava, nem as outras ---
def _movel(x):
    editar(x, lambda t: PA._rel(x.f, "IfcFurniture", Name="Culpada"))
    return x.f.by_type("IfcFurniture")[0].GlobalId


def _vao_vazio(x):
    g = _w(x, LONGE)

    def fn(t):
        op = PA._rel(x.f, "IfcOpeningElement", Name="v")
        PA._rel(x.f, "IfcRelVoidsElement", RelatingBuildingElement=x.f.by_guid(g), RelatedOpeningElement=op)
    editar(x, fn)
    return g


def _sem_nivel(x, com_porta=False):
    w = _w(x, LONGE)
    g = esquadria(x, w, 2.0, J120, 1.0) if com_porta else w

    def fn(t):
        for r in list(x.f.by_guid(w).ContainedInStructure):
            r.RelatedElements = [e for e in r.RelatedElements if e.GlobalId != w]
    editar(x, fn)
    return g


@pytest.mark.parametrize("culpada", [
    _movel, _vao_vazio, _sem_nivel, lambda x: _sem_nivel(x, True), lambda x: esquadria(x, _w(x, LONGE), 2.0), lambda x: forro(x, 0.2)],
    ids=["movel", "parede_que_nao_se_mede", "parede_sem_nivel", "janela_em_parede_sem_nivel", "porta_no_chao", "forro_baixo"])
def test_uma_recusada_nao_grava_nenhuma_e_diz_qual(novo, culpada):  # noqa: F811
    x = _abrir(novo)
    a, c, g = _w(x, A, base=0.5), pilar(x), culpada(x)
    if x.f.by_guid(g).Name != "Culpada":
        nomear(x, Culpada=g)
    nega(x, (a, c, g), -0.3, "Culpada")
    mover(x, (a, c), -0.3)  # sem ela, anda
    assert geo(x, a).base == pytest.approx(0.2, abs=1e-6)


@pytest.mark.parametrize("dz", [float("nan"), float("inf"), True, "0.3", None, 1001.0, -1001.0])
def test_diferenca_ruim_recusa(novo, dz):  # noqa: F811
    x = _abrir(novo)
    nega(x, _w(x, A), dz)


def test_passa_do_limite_de_1000_m_somando_recusa(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    nomear(x, Alta=a)
    mover(x, a, 600.0)
    nega(x, a, 600.0, "Alta")


def test_nada_a_fazer_nao_cria_passo(novo):  # noqa: F811
    x = _abrir(novo)
    a, movel = _w(x, A), _movel(x)
    antes = x.foto()
    assert mover(x, [], 0.3) is None and mover(x, a, 0.0) is None
    assert mover(x, movel, 0) is None, "sem altura no movimento, a peça nem é lida"
    assert diferencas(x.foto(), antes) == []
    nega(x, ["nada"], 0.3)
