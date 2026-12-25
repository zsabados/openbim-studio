# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-B6a2 (Opus; só o Opus edita): lados e altura num passo só. Hoje falha: `propriedades_edicao.mover` não existe.
  mover(sessao, historico, guids, (dx, dy, dz), *, desconectar=False, continuar=False) -> transacao.Resumo | None      metros
Resultado = `edicao.mover` e depois `mover_altura`, mas com um passo só. dz = 0: igual ao primeiro. dx = dy = 0: igual ao segundo.
Recusa de qualquer das partes: nada gravado, nem passo, nem refazer perdido. `PrecisaContinuar` chega inteira.
`edicao.mover` segue recusando altura. As caixas vêm da geometria do ifcopenshell, no mundo, em metros."""
import numpy as np
import pytest

from openbim_app import edicao as ED, esquadrias as ES, estrutura as ET, forros as FO, paredes as PA, pisos as PI, rodapes as RO
from s05_conteudo_aux import diferencas
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04b_alcas import _travar
from test_f2_s04c_oraculo import A, B, _abrir, _eixo, _hist, _n0, _rels, _w
from test_f2_s07b_rodape_oraculo import _manchas
from test_f2_s10_porta_propria_oraculo import FORMAS, J120, _confere, _propria
from test_f2_s10_props_oraculo import (  # noqa: F401  (_limpa: fixture autouse)
    ESQ, _limpa, esquadria, geo, mudar, pe, pilar, piso, um_passo, viga)
from test_f2_s10_props_oraculo_d import _comodo
from test_f2_s10_props_oraculo_d2 import PA_presa, _comodo_cheio, rodape
from test_f2_v2d_b6a1_oraculo import LONGE, _movel, _regs, _sem_nivel, caixas, forro, mover as subir, nomear, vao

V = (0.5, 0.4, 0.3)
DIAG = pytest.mark.parametrize("v", [V, (-0.5, 0.4, -0.3)], ids=["sobe", "desce"])


def mover(x, gs, v, **kw):
    return pe().mover(x.s, x.h, [gs] if isinstance(gs, str) else list(gs), v, **kw)


def lados(x, gs, v, **kw):
    return ED.mover(x.s, x.h, [gs] if isinstance(gs, str) else list(gs), (v[0], v[1], 0.0), **kw)


def _intacto(x, agir, exc):  # nada muda: nem o arquivo, nem as pilhas, nem o passo que dava para refazer
    ED.renomear(x.s, x.h, x.f.by_type("IfcBuildingStorey")[0].GlobalId, "Outro")
    assert _hist(x)
    antes, pilhas = x.foto(), (len(x.h._lh), x.h.pode_refazer, x.h.rotulo_refazer, x.h.rotulo_desfazer)
    assert x.h.pode_refazer
    with pytest.raises(exc) as e:
        agir()
    assert diferencas(x.foto(), antes) == [], "recusa não muda nada"
    assert (len(x.h._lh), x.h.pode_refazer, x.h.rotulo_refazer, x.h.rotulo_desfazer) == pilhas and not x.h.quebrado
    return e.value


def nega(x, gs, v, nome=None, **kw):  # sem conserto: igual com e sem continuar
    recusas = (ED.MoverInvalido, pe().PropriedadeInvalida, *pe()._ERROS)
    for continuar in (False, True):
        e = _intacto(x, lambda: mover(x, gs, v, continuar=continuar, **kw), recusas)
        assert not isinstance(e, pe().PrecisaContinuar), "não oferecer Continuar se não há conserto"
        assert nome is None or nome in str(e), f"o aviso não diz qual peça: {e}"


def andou(x, antes, v, inteiras=(), bases=()):
    """inteiras andam `v`; bases: a face de baixo anda `v` e a de cima só para os lados. O resto não sai do lugar."""
    depois, (dx, dy, dz) = caixas(x), v
    assert depois.keys() == antes.keys()
    for g, c in antes.items():
        d = (dx, dy, dz, dx, dy, dz) if g in inteiras else (dx, dy, dz, dx, dy, 0.0) if g in bases else (0.0,) * 6
        assert depois[g] == pytest.approx(tuple(a + b for a, b in zip(c, d)), abs=2e-6), f"{x.f.by_guid(g).is_a()} {x.f.by_guid(g).Name}"


def _retrato(x):  # o que se lê e se vê, sem os GlobalId das relações, que podem renascer
    regs = [(g, r["solto"], tuple(r["paredes"]), np.array(r["sementes"], float).ravel().round(5).tolist()) for g, r in ((r[1], r[2]) for r in _regs(x))]
    lat = {(c, i): x.h._lat.obter(c, i) for c in ("paredes", "estrutura") for i in x.h._lat.ids(c)}
    return caixas(x), _rels(x), sorted(regs), lat, {g: _manchas(x.f, g) for _i, g, _r in PI.registros(x.h._lat, RO.COLECAO)}


def _mesmo(a, b):
    assert a[1:4] == b[1:4] and a[0].keys() == b[0].keys() and a[4].keys() == b[4].keys()
    for g in a[0]:
        assert a[0][g] == pytest.approx(b[0][g], abs=2e-6), g
    for g in a[4]:
        assert np.array(a[4][g]) == pytest.approx(np.array(b[4][g]), abs=2e-6)


def igual_a_dois_passos(x, gs, v, **kw):
    """Move em dois passos, guarda, desfaz, move na diagonal e compara. Deixa o modelo movido."""
    antes, n = x.foto(), len(x.h._lh)
    lados(x, gs, v, **kw)
    subir(x, gs, v[2])
    dois = _retrato(x)
    while len(x.h._lh) > n:
        _hist(x)
    assert diferencas(x.foto(), antes) == []
    assert mover(x, gs, v, **kw) is not None
    assert len(x.h._lh) == n + 1, "um passo só"
    _mesmo(_retrato(x), dois)
    um_passo(x, antes)


# --- cada classe, com o resultado escrito à mão ---
@ESQ
@DIAG
def test_parede_solta_com_porta_janela_e_rodape(novo, esq, un, k, v):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    p, j, r = esquadria(x, a, 1.0), esquadria(x, a, 3.0, J120, 1.0), rodape(x, a)
    mudar(x, a, deslocamento=0.5)  # o rodapé sobe junto; assim, ao descer, não para no piso
    cs, antes = caixas(x), x.foto()
    res = mover(x, (a, p, r), v)  # porta e rodapé dela na seleção não somam de novo
    assert a in res.alterados
    _eixo(x, a, (v[0], v[1]), (4 + v[0], v[1]))
    assert (geo(x, a).base, geo(x, a).altura) == pytest.approx((0.5 + v[2], 2.8), abs=1e-6)
    assert [ES.ler(x.f, g).peitoril for g in (p, j)] == pytest.approx([0.0, 1.0], abs=1e-6)
    andou(x, cs, v, inteiras=(a, p, j, r, vao(x, p), vao(x, j)))
    um_passo(x, antes)


@ESQ
@DIAG
def test_topo_preso_so_a_base_muda_de_altura(novo, esq, un, k, v):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, c = _w(x, A), pilar(x)
    p = esquadria(x, a, 2.0)
    PA_presa(x, a)
    ET.mudar_pilar(x.s, x.h, c, topo_preso=True)
    cs, antes = caixas(x), x.foto()
    mover(x, (a, c), v)
    andou(x, cs, v, inteiras=(p, vao(x, p)), bases=(a, c))
    um_passo(x, antes)


@ESQ
@DIAG
def test_pilar_viga_piso_e_forro(novo, esq, un, k, v):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    fo = forro(x)
    [s] = [e.GlobalId for e in x.f.by_type("IfcSlab")]
    gs = (pilar(x), viga(x), s, fo)
    cs, antes = caixas(x), x.foto()
    mover(x, gs, v)
    assert (ET.ler_pilar(x.f, gs[0]).base, ET.ler_viga(x.f, gs[1]).deslocamento, PI.ler(x.f, s).deslocamento,
            FO.ler(x.f, fo).altura) == pytest.approx((v[2], 2.8 + v[2], v[2], 2.5 + v[2]), abs=1e-6)
    andou(x, cs, v, inteiras=gs)
    um_passo(x, antes)


@ESQ
@DIAG
def test_janela_anda_ao_longo_da_parede_e_muda_o_peitoril(novo, esq, un, k, v):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, ((0.0, 5.0), (3.0, 9.0)))  # a segunda é inclinada: direção (0,6; 0,8)
    j, jb = esquadria(x, a, 2.0, J120, 1.0), esquadria(x, b, 2.5, J120, 0.6)
    cs, antes = caixas(x), x.foto()
    mover(x, j, v)
    andou(x, cs, (v[0], 0.0, v[2]), inteiras=(j, vao(x, j)))
    assert (ES.ler(x.f, j).pos_m, ES.ler(x.f, j).peitoril) == pytest.approx((2.0 + v[0], 1.0 + v[2]), abs=1e-6)
    um_passo(x, antes)
    cs = caixas(x)
    mover(x, jb, (0.5, 0.0, v[2]))
    andou(x, cs, (0.18, 0.24, v[2]), inteiras=(jb, vao(x, jb)))


def test_janela_de_parede_atravessada_so_muda_o_peitoril(novo):  # noqa: F811
    x = _abrir(novo)
    j = esquadria(x, _w(x, A), 2.0, J120, 1.0)
    cs, antes = caixas(x), x.foto()
    assert mover(x, j, (0.0, 0.4, 0.3)) is not None, "sem lado para andar, a altura ainda vale"
    andou(x, cs, (0.0, 0.0, 0.3), inteiras=(j, vao(x, j)))
    um_passo(x, antes)


@FORMAS
@pytest.mark.parametrize("quem", ["parede", "janela"])
def test_desenho_proprio_vai_junto(novo, esq, un, k, forma, quem):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A)
    j = _propria(x, a, 2.0, forma, J120, 1.0)
    _confere(x, j, lambda: mover(x, a if quem == "parede" else j, (0.5, 0.0, 0.3)), dx=0.5, dz=0.3)


# --- vizinhas ---
@ESQ
@DIAG
def test_vizinha_estica_para_os_lados_e_nao_muda_de_altura(novo, esq, un, k, v):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    pa, pb = esquadria(x, a, 2.0), esquadria(x, b, 1.5)
    rels, cs, antes = _rels(x), caixas(x), x.foto()
    assert rels
    mover(x, a, (0.0, v[1], v[2]))
    _eixo(x, a, (0, v[1]), (4, v[1]))
    _eixo(x, b, (4, v[1]), (4, -3))
    assert (geo(x, a).base, geo(x, b).base, geo(x, b).altura) == pytest.approx((v[2], 0.0, 2.8), abs=1e-6)
    assert _rels(x) == rels
    agora = caixas(x)
    assert agora[pb] == pytest.approx(cs[pb], abs=2e-6), "a porta da vizinha fica no lugar"
    assert agora[pa] == pytest.approx(np.array(cs[pa]) + (0, v[1], v[2]) * 2, abs=2e-6)
    um_passo(x, antes)


def test_vizinha_estica_mesmo_quando_a_juncao_se_desfaz_na_altura(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    mover(x, a, (0.0, 0.4, 3.5))
    _eixo(x, b, (4, 0.4), (4, -3))
    assert _rels(x) == set() and geo(x, b).base == pytest.approx(0.0, abs=1e-6)


def test_janela_da_vizinha_esticada_tambem_sobe(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    j = esquadria(x, b, 1.5, J120, 1.0)
    cs, antes = caixas(x), x.foto()
    mover(x, (a, j), (0.0, 0.4, 0.3))  # a parede da janela não está na seleção: é o peitoril que muda
    assert ES.ler(x.f, j).peitoril == pytest.approx(1.3, abs=1e-6)
    assert caixas(x)[j] == pytest.approx(np.array(cs[j]) + (0, 0.4, 0.3) * 2, abs=2e-6)
    um_passo(x, antes)


# --- piso, forro e desconectar ---
def test_piso_ligado_refaz_o_contorno_e_nao_sobe(novo):  # noqa: F811
    x, _n1, ws, s = _comodo(novo)
    mudar(x, ws, altura=3.0)  # aqui as paredes se juntam
    z, antes = caixas(x)[s][2::3], x.foto()
    mover(x, ws[0], (0.0, -0.5, 0.3))  # sul para fora
    assert not PI.solto(x.h, s) and PI.ler(x.f, s).deslocamento == pytest.approx(0.0, abs=1e-6)
    assert caixas(x)[s] == pytest.approx((0.075, -0.425, z[0], 2.925, 2.925, z[1]), abs=2e-6)
    um_passo(x, antes)


def test_comodo_cheio_anda_igual(novo):  # noqa: F811
    x, _n1, ws, s, fo, rs = _comodo_cheio(novo)
    mudar(x, ws, altura=3.0)
    rels, cs, antes = _rels(x), caixas(x), x.foto()
    mover(x, (*ws, s, fo, *rs), V)
    assert _rels(x) == rels and not PI.solto(x.h, s) and not PI.solto(x.h, fo)
    andou(x, cs, V, inteiras=(*ws, s, fo, *rs))
    um_passo(x, antes)


@pytest.mark.parametrize("desconectar", [False, True])
@pytest.mark.parametrize("quem", ["sul", "piso", "sul_e_piso", "tudo"])
def test_diagonal_igual_a_lados_e_depois_altura(novo, quem, desconectar):  # noqa: F811
    x, _n1, ws, s, fo, _rs = _comodo_cheio(novo)
    mudar(x, ws, altura=3.0)
    gs = {"sul": [ws[0]], "piso": [s], "sul_e_piso": [ws[0], s], "tudo": [*ws, s, fo]}[quem]
    igual_a_dois_passos(x, gs, (0.0, -0.5, 0.3), desconectar=desconectar)


def test_desconectar_nao_estica_a_vizinha(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    mover(x, a, (0.0, 0.4, 0.3), desconectar=True)
    _eixo(x, a, (0, 0.4), (4, 0.4))
    _eixo(x, b, *B)
    assert geo(x, a).base == pytest.approx(0.3, abs=1e-6)


def test_desconectar_so_na_altura_nao_solta_o_piso(novo):  # noqa: F811
    x, _n1, ws, s = _comodo(novo)
    regs = _regs(x)
    mover(x, (ws[0], s), (0.0, 0.0, 0.3), desconectar=True)
    assert _regs(x) == regs and not PI.solto(x.h, s)


# --- um eixo só: igual às funções de hoje ---
@pytest.mark.parametrize("v", [(0.0, -0.5, 0.0), (0.0, 0.0, 0.3)], ids=["so_lados", "so_altura"])
def test_um_eixo_so_igual_a_funcao_de_hoje(novo, v):  # noqa: F811
    x, _n1, ws, s, _fo, _rs = _comodo_cheio(novo)
    j = esquadria(x, ws[1], 1.5, J120, 1.0)
    antes, gs = x.foto(), [ws[0], s, j]
    lados(x, gs, v) if v[2] == 0 else subir(x, gs, v[2])
    hoje = _retrato(x)
    _hist(x)
    assert diferencas(x.foto(), antes) == []
    mover(x, gs, v)
    _mesmo(_retrato(x), hoje)
    um_passo(x, antes)


def test_peca_que_nao_se_mede_anda_para_os_lados_e_recusa_altura(novo):  # noqa: F811
    x = _abrir(novo)
    a, c = _w(x, A), pilar(x)
    _travar(x.s, x.h, a)
    nomear(x, Culpada=a)
    cs = caixas(x)
    nega(x, (c, a), V, "Culpada")
    mover(x, (c, a), (0.5, 0.4, 0.0))
    andou(x, cs, (0.5, 0.4, 0.0), inteiras=(a, c))


def test_edicao_mover_segue_sem_altura(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    assert callable(pe().mover)
    _intacto(x, lambda: ED.mover(x.s, x.h, [a], V), ED.MoverInvalido)


# --- recusas: a outra parte também não fica gravada ---
@pytest.mark.parametrize("culpada", [
    _sem_nivel, lambda x: esquadria(x, _w(x, LONGE), 2.0), lambda x: forro(x, 0.2)], ids=["parede_sem_nivel", "porta_no_chao", "forro_baixo"])
def test_altura_recusada_nao_deixa_os_lados(novo, culpada):  # noqa: F811
    x = _abrir(novo)
    a, _b, g = _w(x, A, base=0.5), _w(x, B, base=0.5), culpada(x)
    nomear(x, Culpada=g)
    nega(x, (a, g), (0.0, 0.4, -0.3), "Culpada")
    mover(x, a, (0.0, 0.4, -0.3))  # sem ela, anda
    assert geo(x, a).base == pytest.approx(0.2, abs=1e-6)


def test_lados_recusados_nao_deixam_a_altura(novo):  # noqa: F811
    x = _abrir(novo)
    a, b, c = _w(x, A), _w(x, B), pilar(x)
    j = esquadria(x, a, 2.0, J120, 1.0)
    nega(x, (c, j), (3.0, 0.0, 0.3))  # a janela sairia da parede
    nega(x, (c, a), (0.0, -2.95, 0.3))  # a vizinha ficaria curta demais
    nega(x, (c, _movel(x)), V)
    nega(x, rodape(x, b, (3.0, -1.5)), V)
    subir(x, (c, j), 0.3)


def test_nao_cabe_pergunta_sem_gravar_e_continua_num_passo(novo):  # noqa: F811
    x = _abrir(novo)
    a, b, c = _w(x, A), _w(x, LONGE), pilar(x)
    j = esquadria(x, a, 1.0, J120, 1.0)
    gs, v = (c, b, j), (0.5, 0.0, 0.65)
    e = _intacto(x, lambda: mover(x, gs, v), pe().PrecisaContinuar)
    assert [p.guid for p in e.problemas] == [j]
    cs, antes = caixas(x), x.foto()
    mover(x, gs, v, continuar=True)
    assert (ES.ler(x.f, j).pos_m, ES.ler(x.f, j).peitoril) == pytest.approx((1.5, 1.6), abs=1e-6)  # para no topo
    agora = caixas(x)
    for g in (b, c):
        assert agora[g] == pytest.approx(np.array(cs[g]) + v * 2, abs=2e-6)
    um_passo(x, antes)


def test_porta_da_parede_presa_que_nao_cabe_pergunta(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    p = esquadria(x, a, 2.0)
    PA_presa(x, a)
    e = _intacto(x, lambda: mover(x, a, (0.5, 0.4, 1.0)), pe().PrecisaContinuar)
    assert [q.guid for q in e.problemas] == [p]
    antes = x.foto()
    mover(x, a, (0.5, 0.4, 1.0), continuar=True)
    _eixo(x, a, (0.5, 0.4), (4.5, 0.4))
    assert (geo(x, a).altura, ES.ler(x.f, p).altura) == pytest.approx((2.0, 2.0), abs=1e-6)
    um_passo(x, antes)


# --- entrada ---
@pytest.mark.parametrize("v", [(0.5, 0.0), (0.5, 0.0, 0.3, 0.0), None, 0.3, (float("nan"), 0.0, 0.3), (0.5, 0.0, float("inf")), (0.5, True, 0.3),
                               (0.5, 0.0, "0.3"), (0.5, 0.0, None), (2e6, 0.0, 0.3), (0.5, 0.0, 1001.0)])
def test_vetor_ruim_recusa(novo, v):  # noqa: F811
    x = _abrir(novo)
    nega(x, _w(x, A), v)


def test_nada_a_fazer_nao_cria_passo(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    j = esquadria(x, a, 2.0, J120, 1.0)
    antes, n = x.foto(), len(x.h._lh)
    assert mover(x, [], V) is None and mover(x, a, (0.0, 0.0, 0.0)) is None
    assert mover(x, j, (0.0, 0.4, 0.0)) is None, "atravessada à parede, só para os lados: nada anda"
    assert len(x.h._lh) == n and diferencas(x.foto(), antes) == []


def test_ida_e_volta_na_diagonal(novo):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    esquadria(x, a, 2.0, J120, 1.0), rodape(x, a)
    antes = _retrato(x)
    for v in ((0.0, 0.1, 0.1), (0.0, 0.2, 0.2), (0.0, -0.3, -0.3)):
        mover(x, a, v)
    _mesmo(_retrato(x), antes)
    _eixo(x, b, *B)
