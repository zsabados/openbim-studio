# SPDX-License-Identifier: AGPL-3.0-or-later
"""Revisão F2-V2D-B6a1 (Opus; quem revisou, não quem fez): o que o oráculo de mover na altura não cobre."""
import pytest

from openbim_app import esquadrias as ES, estrutura as ET, paredes as PA
from s05_conteudo_aux import diferencas
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _n0, _w
from test_f2_s10_porta_propria_oraculo import J120
from test_f2_s10_props_oraculo import ESQ, _limpa, esquadria, geo, pilar, piso, um_passo, viga  # noqa: F401
from test_f2_v2d_b6a1_oraculo import LONGE, andou, caixas, editar, mover, nega, nomear, pergunta, vao


# --- porta ou janela que já está no topo ---
@ESQ
@pytest.mark.parametrize("classe", ["porta", "janela"])
def test_ja_no_topo_pergunta_e_sozinha_nao_cria_passo(novo, esq, un, k, classe):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a = _w(x, A, base=0.5)
    g = esquadria(x, a, 2.0) if classe == "porta" else esquadria(x, a, 2.0, J120, 1.0)
    topo = 2.8 - ES.ler(x.f, g).altura
    mover(x, g, topo - ES.ler(x.f, g).peitoril)
    assert ES.ler(x.f, g).peitoril == pytest.approx(topo, abs=1e-6)
    pergunta(x, g, 0.3, g)
    antes, d = x.foto(), ES.ler(x.f, g)
    assert mover(x, g, 0.3, continuar=True) is None, "nada muda: sem passo de desfazer"
    assert diferencas(x.foto(), antes) == [] and ES.ler(x.f, g) == d
    mover(x, g, -0.3)  # e ainda desce
    assert ES.ler(x.f, g).peitoril == pytest.approx(topo - 0.3, abs=1e-6)


def test_ja_no_topo_com_outras_so_ela_fica(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    j, j2, c = esquadria(x, a, 1.0, J120, 1.6), esquadria(x, a, 3.0, J120, 1.0), pilar(x)
    pergunta(x, (j, j2, c), 0.3, j)
    cs, antes = caixas(x), x.foto()
    mover(x, (j, j2, c), 0.3, continuar=True)
    andou(x, cs, dz=0.3, inteiras=(j2, vao(x, j2), c))
    um_passo(x, antes)


def test_ja_no_topo_e_a_parede_dela_junto_vai_sem_pergunta(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    j = esquadria(x, a, 1.0, J120, 1.6)
    cs = caixas(x)
    mover(x, (j, a), 0.3)
    andou(x, cs, dz=0.3, inteiras=(a, j, vao(x, j)))


# --- peça dentro de um conjunto: o nível é o do conjunto, não o dela ---
@ESQ
@pytest.mark.parametrize("classe", ["parede", "janela", "pilar", "viga", "piso"])
def test_sem_nivel_direto_recusa(novo, esq, un, k, classe):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    outra = pilar(x, (12.0, 8.0))
    dono = g = {"pilar": pilar, "viga": viga, "piso": piso}.get(classe, lambda x: _w(x, LONGE))(x)
    if classe == "janela":
        g = esquadria(x, dono, 2.0, J120, 1.0)
    nomear(x, Culpada=g)

    def agrupar(t):
        f, e = x.f, x.f.by_guid(dono)
        for r in list(e.ContainedInStructure):
            resto = [p for p in r.RelatedElements if p != e]
            if resto:
                r.RelatedElements = resto
            else:
                f.remove(r)
        conj = PA._rel(f, "IfcElementAssembly", Name="Conjunto", ObjectPlacement=f.by_guid(_n0(f)).ObjectPlacement)
        PA._rel(f, "IfcRelAggregates", RelatingObject=conj, RelatedObjects=[e])
        PA._rel(f, "IfcRelContainedInSpatialStructure", RelatingStructure=f.by_guid(_n0(f)), RelatedElements=[conj])
    editar(x, agrupar)
    nega(x, (outra, g), 0.3, "Culpada")
    mover(x, outra, 0.3)
    assert ET.ler_pilar(x.f, outra).base == pytest.approx(0.3, abs=1e-6)


# --- mistura que `mudar` nunca fez: parede e janela da vizinha ligada a ela ---
@ESQ
@pytest.mark.parametrize("dz", [0.3, -0.3])
def test_canto_em_L_parede_e_janela_da_vizinha(novo, esq, un, k, dz):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    a, b = _w(x, A), _w(x, B)
    p, j = esquadria(x, a, 2.0), esquadria(x, b, 1.5, J120, 1.0)
    cs, gb, antes = caixas(x), geo(x, b), x.foto()
    mover(x, (j, a), dz)
    andou(x, cs, dz=dz, inteiras=(a, p, vao(x, p), j, vao(x, j)))
    assert geo(x, b) == gb
    um_passo(x, antes)


# --- o nome da peça aparece mesmo quando já faz parte de outra palavra do aviso ---
@pytest.mark.parametrize("nome", ["base", "a", "parede"])
def test_nome_curto_aparece_no_aviso(novo, nome):  # noqa: F811
    x = _abrir(novo)
    p = esquadria(x, _w(x, A), 2.0)
    nomear(x, **{nome: p})
    assert nega(x, p, -0.1).startswith(f"{nome}:")


# --- sobra de até 1e-6 abaixo da base vale 0; mais que isso recusa ---
@ESQ
def test_sobra_minima_abaixo_da_base_vale_zero(novo, esq, un, k):  # noqa: F811
    x = _abrir(novo, esq, un, k)
    j = esquadria(x, _w(x, A), 2.0, J120, 0.3)
    nega(x, j, -0.30001)
    mover(x, j, -0.3000005)
    assert ES.ler(x.f, j).peitoril == 0.0


def test_distancia_acima_de_1000_m_recusa_mesmo_se_o_resultado_cabe(novo):  # noqa: F811
    x = _abrir(novo)
    a = _w(x, A)
    mover(x, a, -500.0)
    nega(x, a, 1001.0)
