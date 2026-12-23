# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S10-D, 2ª parte (Opus; só o Opus edita): rodapé, camadas, desenho próprio, topo preso e recusas. Complementa `_d`.
Rodapé (PO, 23/12): sobe e desce junto com a base da parede, pelo tanto que ela andou no mundo; na troca de nível vai junto, no
mesmo lugar da parede. O das vizinhas que ficam não sai do lugar. `edicao.mover` ainda não aceita altura.
As medidas do rodapé são da geometria gerada, no mundo, em metros. Os testes `guarda` já passam antes do cartão."""
import pytest

from openbim_app import esquadrias as ES, estrutura as ET, forros as FO, juncoes, niveis as N, paredes as PA, pisos as PI
from openbim_app import rodapes as RO
from openbim_app.estado_projeto import codificar_guid_id as cod
from s05_conteudo_aux import diferencas
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_camadas_oraculo import _tipo, _uso, _wc
from test_f2_s04c_oraculo import A, B, L_15, _abrir, _corpo, _n0, _rels, _une, _w
from test_f2_s05_m2a_oraculo import _niveis
from test_f2_s07b_rodape_oraculo import H, RETO, _manchas, _volume, _z as _zr
from test_f2_s10_porta_propria_oraculo import FORMAS, J120, P80, _confere, _propria
from test_f2_s10_props_oraculo import (  # noqa: F401  (_limpa: fixture autouse)
    ESQ, _limpa, esquadria, geo, ler, mudar, pe, pilar, piso, recusa, um_passo, viga)
from test_f2_s10_props_oraculo_d import _comodo, _em, _z


def n1_de(x):  # Cobertura, 3 m
    return _niveis(x.f)[1].GlobalId


def acima(x, cota):  # nível novo acima da Cobertura
    N.aplicar(x.s, x.h, [N.Inserir(n1_de(x), True, "Ático", cota * x.k)])
    return _niveis(x.f)[2].GlobalId


def rodape(x, w, ponto=(2.0, -1.0)):
    [r] = RO.criar(x.s, x.h, [RO.face_da_parede(x.f, w, ponto)], fabrica=RETO)
    return r


def no_z(x, r, z):
    assert _zr(x.f, r) == pytest.approx((z, z + H), abs=1e-6)


def caixas(x, r):
    return [pytest.approx(c, abs=1e-6) for c in _manchas(x.f, r)]


def editavel(x, *gs):  # âncora das recusas: o campo existe e edita
    assert ler(x, *gs)["nivel"].editavel


# --- rodapé e base da parede ---
@ESQ
def test_base_sobe_e_desce_com_o_rodape(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    esquadria(x, a, 2.0)
    r = rodape(x, a)
    plantas, antes = caixas(x, r), x.foto()
    assert len(plantas) == 2
    no_z(x, r, 0.0)
    mudar(x, a, deslocamento=0.4)
    no_z(x, r, 0.4)
    assert _manchas(x.f, r) == plantas, "a porta sobe junto e continua cortando"
    um_passo(x, antes)
    mudar(x, a, deslocamento=0.0)
    no_z(x, r, 0.0)
    assert _manchas(x.f, r) == plantas


def test_base_sobe_so_o_rodape_dela(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    ra, rb = rodape(x, a), rodape(x, b, (3.0, -1.5))
    mudar(x, a, deslocamento=0.4)
    no_z(x, ra, 0.4)
    no_z(x, rb, 0.0)
    mudar(x, a, altura=3.0)  # outra edição não soma de novo
    no_z(x, ra, 0.4)
    mudar(x, (a, b), deslocamento=0.5)  # valores diferentes: cada um anda o seu tanto
    no_z(x, ra, 0.5)
    no_z(x, rb, 0.5)


# --- rodapé e nível ---
@ESQ
def test_nivel_leva_o_rodape_da_parede(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    n0, n1 = _n0(x.f), n1_de(x)
    a = _w(x, A)
    p, r = esquadria(x, a, 2.0), rodape(x, a)
    plantas, antes = caixas(x, r), x.foto()
    mudar(x, a, nivel=n1)
    assert [_em(x, g) for g in (a, p, r)] == [n1] * 3 and RO.ler(x.f, r).nivel == n1
    no_z(x, r, 3.0)
    assert _manchas(x.f, r) == plantas
    um_passo(x, antes)
    mudar(x, a, nivel=n0)
    assert _em(x, r) == n0
    no_z(x, r, 0.0)


def test_nivel_e_deslocamento_no_mesmo_passo(novo):  # noqa: F811
    x = _abrir(novo)
    n1, a = n1_de(x), _w(x, A)
    p, r = esquadria(x, a, 2.0), rodape(x, a)
    antes = x.foto()
    mudar(x, a, nivel=n1, deslocamento=0.4)
    assert _z(x, a) == pytest.approx(3.4, abs=1e-6) and ES.ler(x.f, p).peitoril == pytest.approx(0.0, abs=1e-6)
    no_z(x, r, 3.4)
    um_passo(x, antes)


def test_uma_parede_sobe_e_o_rodape_da_vizinha_fica(novo):  # noqa: F811
    x = _abrir(novo)
    n1, a, b = n1_de(x), _w(x, A), _w(x, B)
    ra, rb = rodape(x, a), rodape(x, b, (3.0, -1.5))
    antes = x.foto()
    mudar(x, a, nivel=n1)
    assert (_em(x, ra), _em(x, rb)) == (n1, _n0(x.f))
    no_z(x, ra, 3.0)
    no_z(x, rb, 0.0)
    um_passo(x, antes)


# --- piso e forro ---
def _comodo_cheio(novo):  # cômodo com piso, forro e 4 rodapés
    x, n1, ws, s = _comodo(novo)
    n0 = _n0(x.f)
    reg, lig = PI.regiao_por_paredes(x.f, n0, (1.5, 1.5), "face_interna", PI.FORRO)
    t = FO.criar_tipo(x.s, x.h, "Gesso", (("Gesso", 0.0125, "acabamento"),))
    fo = FO.criar(x.s, x.h, FO.GeoForro(n0, (reg,), 2.5, t), vinculo=PI.Vinculo("face_interna", tuple(lig), ((1.5, 1.5),)))
    rs = RO.criar(x.s, x.h, RO.faces_do_comodo(x.f, n0, (1.5, 1.5)), fabrica=RETO)
    assert len(rs) == 4 and not PI.solto(x.h, s) and not PI.solto(x.h, fo)
    return x, n1, ws, s, fo, rs


def test_comodo_cheio_sobe_igual(novo):  # noqa: F811
    x, n1, ws, s, fo, rs = _comodo_cheio(novo)
    mudar(x, ws, altura=3.0)  # aqui as paredes se juntam
    plantas, vol, rels, antes = [caixas(x, r) for r in rs], _volume(x.f, rs), _rels(x), x.foto()
    assert rels
    mudar(x, (*ws, s, fo), nivel=n1)
    assert {_em(x, g) for g in (*ws, s, fo, *rs)} == {n1} and _rels(x) == rels
    for r, planta in zip(rs, plantas):
        no_z(x, r, 3.0)
        assert _manchas(x.f, r) == planta
    assert _volume(x.f, rs) == pytest.approx(vol, abs=1e-9), "as quinas em meia-esquadria ficam"
    assert not PI.solto(x.h, s) and not PI.solto(x.h, fo) and FO.ler(x.f, fo).altura == pytest.approx(2.5, abs=1e-6)
    um_passo(x, antes)


def test_piso_e_forro_que_ficam_perguntam_e_soltam(novo):  # noqa: F811
    x, n1, ws, s, fo, _rs = _comodo_cheio(novo)
    regs = PI.ler(x.f, s).regioes, FO.ler(x.f, fo).regioes
    probs = recusa(x, pe().PrecisaContinuar, ws, nivel=n1).problemas
    assert sorted(p.guid for p in probs) == sorted((s, fo)) and all(p.texto.strip() for p in probs)
    antes = x.foto()
    mudar(x, ws, nivel=n1, continuar=True)
    assert PI.solto(x.h, s) and PI.solto(x.h, fo) and {_em(x, s), _em(x, fo)} == {_n0(x.f)}
    assert (PI.ler(x.f, s).regioes, FO.ler(x.f, fo).regioes) == regs
    um_passo(x, antes)


def test_forro_sozinho_sobe_e_solta(novo):  # noqa: F811
    x, n1, _ws, s, fo, _rs = _comodo_cheio(novo)
    antes = x.foto()
    mudar(x, fo, nivel=n1)
    assert PI.solto(x.h, fo) and not PI.solto(x.h, s)
    assert (_em(x, fo), _em(x, s)) == (n1, _n0(x.f)) and FO.ler(x.f, fo).altura == pytest.approx(2.5, abs=1e-6)
    um_passo(x, antes)


# --- camadas e junções ---
@ESQ
def test_parede_de_camadas_sobe_igual(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    n1, t = n1_de(x), _tipo(x)
    a, b = (_wc(x, seg, t, "nucleo_eixo", True) for seg in (A, B))
    p, r = esquadria(x, a, 2.0), rodape(x, a)
    g0, corpos, rels, antes = geo(x, a), [_corpo(x, g) for g in (a, b)], _rels(x), x.foto()
    assert rels
    mudar(x, (a, b), nivel=n1)
    g1 = geo(x, a)
    assert g1.nivel == n1 and (g1.tipo, g1.linha, g1.invertida) == (t, "nucleo_eixo", True)
    assert (*g1.p1, *g1.p2, g1.base, g1.altura, g1.espessura) == pytest.approx(
        (*g0.p1, *g0.p2, g0.base, g0.altura, g0.espessura), abs=1e-6)
    assert all(_corpo(x, g).equals_exact(c, 1e-6) for g, c in zip((a, b), corpos)) and _rels(x) == rels
    assert _uso(x, a).is_a("IfcMaterialLayerSetUsage") and {_em(x, p), _em(x, r)} == {n1}
    no_z(x, r, 3.0)
    um_passo(x, antes)


def test_chega_ao_canto_do_outro_nivel_e_junta(novo):  # noqa: F811
    x = _abrir(novo)
    n1 = n1_de(x)
    a, b = _w(x, A), _w(x, B, nivel=n1)
    assert _rels(x) == set()
    antes = x.foto()
    mudar(x, a, nivel=n1)
    assert len(_rels(x)) == 1
    _une(x, (a, b), L_15)
    um_passo(x, antes)


def test_nao_juntar_continua_valendo_no_outro_nivel(novo):  # noqa: F811
    x = _abrir(novo)
    n1 = n1_de(x)
    a = _w(x, A)
    _w(x, B, nivel=n1)
    juncoes.nao_juntar(x.s, x.h, a, "fim")
    mudar(x, a, nivel=n1)
    assert _em(x, a) == n1 and _rels(x) == set() and juncoes.bloqueios(x.h._lat, a)["fim"]


# --- topo preso ---
def test_topo_preso_com_nivel_baixo_pergunta_pela_porta(novo):  # noqa: F811
    x = _abrir(novo)
    n1, n2 = n1_de(x), acima(x, 4.5)  # só 1,50 m entre os dois
    a = _w(x, A)
    p, r = esquadria(x, a, 2.0), rodape(x, a)
    PA_presa(x, a)
    t0 = ES.ler(x.f, p).tipo
    assert [q.guid for q in recusa(x, pe().PrecisaContinuar, a, nivel=n1).problemas] == [p]
    antes = x.foto()
    mudar(x, a, nivel=n1, continuar=True)
    d = ES.ler(x.f, p)
    assert geo(x, a).altura == pytest.approx(1.5, abs=1e-6) and x.h._lat.obter("paredes", cod(a))["topo_nivel"] == n2
    assert (d.altura, d.largura, d.peitoril, d.pos_m) == pytest.approx((1.5, 0.8, 0.0, 2.0), abs=1e-6) and d.tipo != t0
    assert {_em(x, p), _em(x, r)} == {n1}
    um_passo(x, antes)


def PA_presa(x, a):  # com porta, `paredes.mudar` recusa: grava o registro e deixa o motor acertar a altura
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="prende") as t:
        t.lado.criar("paredes", cod(a), PA._registro(n1_de(x)))
    mudar(x, a, deslocamento=0.1)
    mudar(x, a, deslocamento=0.0)
    assert not ler(x, a)["altura"].editavel and geo(x, a).altura == pytest.approx(3.0, abs=1e-6)


@pytest.mark.parametrize("caso", ["desenho_proprio", "topo_abaixo_da_base"])
def test_topo_preso_sem_conserto_recusa(novo, caso):  # noqa: F811
    x = _abrir(novo)
    n1 = n1_de(x)
    acima(x, 4.5)
    a = _w(x, A)
    if caso == "desenho_proprio":
        _propria(x, a, 2.0)
        PA_presa(x, a)
    else:
        PA.mudar(x.s, x.h, a, topo_preso=True)
        mudar(x, a, deslocamento=1.6)
    editavel(x, a)
    for continuar in (False, True):
        e = recusa(x, pe().PropriedadeInvalida, a, nivel=n1, continuar=continuar)
        assert not isinstance(e, pe().PrecisaContinuar)
        assert "desenho próprio" in str(e) if caso == "desenho_proprio" else "parede" in str(e).lower()


@ESQ
def test_pilar_preso_vai_ao_proximo_com_o_mesmo_recuo_ou_solta(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    n1, n2 = n1_de(x), acima(x, 7.0)
    c = pilar(x)
    ET.mudar_pilar(x.s, x.h, c, topo_preso=True)
    reg = x.h._lat.obter("estrutura", cod(c))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="recuo") as t:
        t.lado.alterar("estrutura", cod(c), {**reg, "deslocamento_topo": -0.3})
    mudar(x, c, deslocamento=0.1)
    assert ET.ler_pilar(x.f, c).altura == pytest.approx(2.6, abs=1e-6)
    antes = x.foto()
    mudar(x, c, nivel=n1)
    g = ET.ler_pilar(x.f, c)
    assert (g.base, g.altura) == pytest.approx((0.1, 3.6), abs=1e-6) and g.nivel == n1
    assert x.h._lat.obter("estrutura", cod(c)) == {**reg, "topo_nivel": n2, "deslocamento_topo": -0.3}
    um_passo(x, antes)
    mudar(x, c, nivel=n2)
    g = ET.ler_pilar(x.f, c)
    assert (g.base, g.altura) == pytest.approx((0.1, 3.6), abs=1e-6) and x.h._lat.obter("estrutura", cod(c)) is None


def test_viga_que_acompanha_passa_a_seguir_o_nivel_novo(novo):  # noqa: F811
    x = _abrir(novo)
    n1, v = n1_de(x), viga(x)
    if x.h._lat.obter("estrutura", cod(v)) is None:
        ET.mudar_viga(x.s, x.h, v, acompanhar=True)
    reg, antes = x.h._lat.obter("estrutura", cod(v)), x.foto()
    mudar(x, v, nivel=n1)
    assert _em(x, v) == n1 and x.h._lat.obter("estrutura", cod(v)) == {**reg, "ref_nivel": n1}
    um_passo(x, antes)


# --- desenho próprio ---
@FORMAS
@pytest.mark.parametrize("fab,peitoril", [(P80, None), (J120, 1.0)], ids=["porta", "janela"])
def test_nivel_leva_o_desenho_proprio(novo, esq, un, k, forma, fab, peitoril):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    n1, a = n1_de(x), _w(x, A)
    p = _propria(x, a, 2.0, forma, fab, peitoril)
    _confere(x, p, lambda: mudar(x, a, nivel=n1), dz=3.0)
    assert _em(x, p) == n1


# --- leitura e recusas ---
def test_porta_janela_e_rodape_dizem_que_o_nivel_e_da_parede(novo):  # noqa: F811
    x = _abrir(novo)
    n1, a = n1_de(x), _w(x, A)
    for g in (esquadria(x, a, 1.0), esquadria(x, a, 3.0, J120, 1.0), rodape(x, a)):
        c = ler(x, g)["nivel"]
        assert c.valor == _n0(x.f) and not c.editavel and "parede" in c.motivo
        recusa(x, pe().PropriedadeInvalida, g, nivel=n1)
    editavel(x, a)


def test_valor_que_nao_e_nivel_recusa(novo):  # noqa: F811
    x = _abrir(novo)
    n1, a = n1_de(x), _w(x, A)
    editavel(x, a)
    predio = x.f.by_type("IfcBuilding")[0].GlobalId
    for v in ("", "nada", "0" * 22, 3, True, [n1], a, predio, geo(x, a).tipo):
        for continuar in (False, True):
            recusa(x, pe().PropriedadeInvalida, a, nivel=v, continuar=continuar)
    mudar(x, a, nivel=n1)
    assert _em(x, a) == n1


def test_lote_com_travada_nao_muda_nenhuma(novo):  # noqa: F811
    x = _abrir(novo)
    n1, a, b = n1_de(x), _w(x, A), _w(x, ((0.0, 5.0), (4.0, 5.0)))
    editavel(x, a, b)
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="estraga"):  # vão vazio: a parede trava
        op = PA._rel(x.f, "IfcOpeningElement", Name="v")
        PA._rel(x.f, "IfcRelVoidsElement", RelatingBuildingElement=x.f.by_guid(b), RelatedOpeningElement=op)
    assert not ler(x, a, b)["nivel"].editavel and ler(x, b)["nivel"].motivo
    recusa(x, pe().PropriedadeInvalida, (a, b), nivel=n1)


def test_lote_so_muda_quem_esta_em_outro_nivel(novo):  # noqa: F811
    x = _abrir(novo)
    n1 = n1_de(x)
    c, s, v = pilar(x), piso(x), viga(x)
    mudar(x, c, nivel=n1)
    zc, antes = _z(x, c), x.foto()
    assert ler(x, c, s, v)["nivel"] == pe().Campo(pe().VARIOS, True, "")
    mudar(x, (c, s, v), nivel=n1)
    assert {_em(x, g) for g in (c, s, v)} == {n1} and _z(x, c) == pytest.approx(zc, abs=1e-6)
    um_passo(x, antes)
    foto = x.foto()
    assert mudar(x, (c, s, v), nivel=n1) is None and diferencas(x.foto(), foto) == []


def test_guarda_altura_nao_mexe_no_rodape(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    r = rodape(x, a)
    mudar(x, a, altura=3.2)
    no_z(x, r, 0.0)
