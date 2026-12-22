# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2 mover vizinhas (Opus; só o Opus edita). Decisão do PO (22/12): mover parede estica as paredes ligadas, como a alça
do meio; "Desconectar" desliga. API igual à de hoje: paredes.mover(s, h, guids, v) e edicao.mover(s, h, guids, v, desconectar=False).
A movida anda inteira. Na vizinha do mesmo nível: canto (ponta com ponta) soma v; T (a ponta dela no meio da movida) corre na própria
linha até a movida, sem inclinar. "Não juntar" na ponta, travada e outro nível não acompanham. Curta, invertida ou com porta que não
cabe: recusa tudo. Continua em test_f2_mover_vizinhas_oraculo_b.py. Testes marcados GUARDA já passam hoje e têm de continuar passando."""
import pytest
import s05_conteudo_aux as R
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import edicao as ED
from openbim_app import esquadrias as ES
from openbim_app import juncoes as J
from openbim_app import paredes as PA
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, ESQ, H, _abrir, _corpo, _eixo, _hist, _igual, _rels, _ret, _sao, _une, _w
from test_f2_s05_m2a_oraculo import _niveis

C = (0.0, -3.0), (0.0, 0.0)  # canto com A pela ponta final
S = (2.0, -3.0), (2.0, 0.0)  # chega em T no meio de A


def _pa(x, gs, v):
    return PA.mover(x.s, x.h, list(gs), (*v, 0.0))


def _ed(x, gs, v):
    return ED.mover(x.s, x.h, list(gs), (*v, 0.0))


AMBOS = pytest.mark.parametrize("mover", [_pa, _ed])
RECUSA = (PA.ParedeInvalida, ES.EsquadriaInvalida)


def _recusa(x, mover, gs, v, texto):
    antes = x.foto()
    with pytest.raises(RECUSA, match=texto):
        mover(x, gs, v)
    assert R.diferencas(x.foto(), antes) == []


# --- L, T e três paredes ---
@pytest.mark.parametrize("esq,un,k", ESQ)
@AMBOS
def test_L_nas_duas_pontas_um_passo(novo, mover, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b, c = _w(x, A), _w(x, B), _w(x, C)
    rels, antes = _rels(x), x.foto()
    assert len(rels) == 2
    assert mover(x, [a], (0.0, 1.0)) is not None
    _eixo(x, a, (0, 1), (4, 1))
    _eixo(x, b, (4, 1), (4, -3))
    _eixo(x, c, (0, -3), (0, 1))
    _une(x, (a, b, c), [(-H, -3), (-H, 1 + H), (4 + H, 1 + H), (4 + H, -3), (4 - H, -3), (4 - H, 1 - H), (H, 1 - H), (H, -3)])
    assert _rels(x) == rels
    _sao(x)
    depois = x.foto()
    assert _hist(x) and R.diferencas(x.foto(), antes) == []  # um passo só
    assert _hist(x, refazer=True) and R.diferencas(x.foto(), depois) == []
    mover(x, [a], (0.0, -2.0))  # encurta
    _eixo(x, b, (4, -1), (4, -3))
    _eixo(x, c, (0, -3), (0, -1))
    _sao(x)


@pytest.mark.parametrize("esq,un,k", ESQ)
@AMBOS
def test_T_a_que_chega_segue_a_continua(novo, mover, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, s = _w(x, A), _w(x, S)
    rels, antes = _rels(x), x.foto()
    assert rels == {(a, "ATPATH", s, "ATEND")}
    mover(x, [a], (0.0, 1.0))
    _eixo(x, s, (2, -3), (2, 1))
    _igual(_corpo(x, s), _ret((2, -3), (2, 1 - H)))
    assert _rels(x) == rels
    _sao(x)
    assert _hist(x) and R.diferencas(x.foto(), antes) == []


@pytest.mark.parametrize("v,fim", [((0.0, -1.0), (2, -1)), ((0.5, 1.0), (2, 1)), ((0.5, 0.0), (2, 0))])
def test_T_corre_na_propria_linha_sem_inclinar(novo, v, fim):  # noqa: F811
    x = _abrir(novo)
    a, s = _w(x, A), _w(x, S)
    _ed(x, [a], v)
    _eixo(x, s, (2, -3), fim)
    assert _rels(x) == {(a, "ATPATH", s, "ATEND")}


def test_T_obliquo_segue_a_propria_direcao(novo):  # noqa: F811
    x = _abrir(novo)
    a, s = _w(x, A), _w(x, ((2.0, 0.0), (1.0, -3.0)))
    _ed(x, [a], (0.0, 1.0))
    _eixo(x, s, (2 + 1 / 3, 1), (1, -3))
    assert _rels(x) == {(a, "ATPATH", s, "ATSTART")}


@AMBOS
def test_T_movendo_a_que_chega_a_continua_nao_muda(novo, mover):  # noqa: F811  GUARDA
    x = _abrir(novo)
    a, s = _w(x, A), _w(x, S)
    mover(x, [s], (0.7, 0.0))
    _eixo(x, a, *A)
    _eixo(x, s, (2.7, -3), (2.7, 0))
    assert _rels(x) == {(a, "ATPATH", s, "ATEND")}


@AMBOS
def test_tres_paredes_no_mesmo_canto(novo, mover):  # noqa: F811
    x = _abrir(novo)
    a, b, e = _w(x, A), _w(x, B), _w(x, ((6.0, 2.0), (4.0, 0.0)))
    n = len(_rels(x))
    mover(x, [a], (0.0, 1.0))
    _eixo(x, b, (4, 1), (4, -3))
    _eixo(x, e, (6, 2), (4, 1))
    assert len(_rels(x)) == n
    _sao(x)


# --- ao longo do próprio eixo: o canto vai junto (como a alça da ponta) ---
@AMBOS
def test_ao_longo_do_proprio_eixo_o_canto_vai_junto(novo, mover):  # noqa: F811
    x = _abrir(novo)
    a, b, c = _w(x, A), _w(x, B), _w(x, C)
    mover(x, [a], (1.0, 0.0))
    _eixo(x, a, (1, 0), (5, 0))
    _eixo(x, b, (5, 0), (4, -3))
    _eixo(x, c, (0, -3), (1, 0))
    assert len(_rels(x)) == 2
    _sao(x)


def test_vizinha_na_mesma_linha_encurta(novo):  # noqa: F811
    x = _abrir(novo)
    a, d = _w(x, A), _w(x, ((4.0, 0.0), (7.0, 0.0)), 0.25)  # espessura diferente: encosta, sem relação
    assert _rels(x) == set()
    _ed(x, [a], (1.0, 0.0))
    _eixo(x, a, (1, 0), (5, 0))
    _eixo(x, d, (5, 0), (7, 0))


# --- ligada ou desligada ---
@pytest.mark.parametrize("qual,ponta", [("b", "inicio"), ("a", "fim")])
@AMBOS
def test_nao_juntar_na_ponta_nao_acompanha(novo, mover, qual, ponta):  # noqa: F811
    x = _abrir(novo)
    a, b, c = _w(x, A), _w(x, B), _w(x, C)
    J.nao_juntar(x.s, x.h, {"a": a, "b": b}[qual], ponta)
    mover(x, [a], (0.0, 1.0))
    _eixo(x, b, *B)
    _eixo(x, c, (0, -3), (0, 1))  # controle: a outra ponta segue


def test_nao_juntar_no_T_nao_acompanha(novo):  # noqa: F811
    x = _abrir(novo)
    a, s, c = _w(x, A), _w(x, S), _w(x, C)
    J.nao_juntar(x.s, x.h, s, "fim")
    _ed(x, [a], (0.0, 1.0))
    _eixo(x, s, *S)
    _eixo(x, c, (0, -3), (0, 1))


@AMBOS
def test_projeto_antigo_sem_relacao_gravada_tambem_acompanha(novo, mover):  # noqa: F811
    x = _abrir(novo)
    a, b, s = (_w(x, seg, juntar=None) for seg in (A, B, S))
    assert _rels(x) == set()
    mover(x, [a], (0.0, 1.0))
    _eixo(x, b, (4, 1), (4, -3))
    _eixo(x, s, (2, -3), (2, 1))


def test_desconectar_move_so_a_escolhida(novo):  # noqa: F811  GUARDA
    x = _abrir(novo)
    a, b, s = _w(x, A), _w(x, B), _w(x, S)
    ED.mover(x.s, x.h, [a], (0.0, 1.0, 0.0), desconectar=True)
    _eixo(x, b, *B)
    _eixo(x, s, *S)
    _igual(_corpo(x, b), _ret(*B))
    assert _rels(x) == set()
    _sao(x)


@AMBOS
def test_outro_nivel_nao_segue(novo, mover):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, B)
    cima = _w(x, B, nivel=_niveis(x.f)[1].GlobalId)
    mover(x, [a], (0.0, 1.0))
    _eixo(x, b, (4, 1), (4, -3))
    _eixo(x, cima, *B)


# --- comprimento ---
@pytest.mark.parametrize("dy", [-2.9, -3.0, -5.0])  # menor que a espessura, zero, invertida
@pytest.mark.parametrize("viz", [B, S])
@AMBOS
def test_vizinha_curta_ou_invertida_recusa_tudo(novo, mover, viz, dy):  # noqa: F811
    x = _abrir(novo)
    a, b = _w(x, A), _w(x, viz)
    _recusa(x, mover, [a], (0.0, dy), "vizinha")
    ED.mover(x.s, x.h, [a], (0.0, dy, 0.0), desconectar=True)  # saída oferecida
    _eixo(x, b, *viz)
