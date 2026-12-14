# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-POS-S04-B1b: dois furos do B1 achados na revisão Opus (lote REV1, itens 1 e 2). API sem mudança.
Regras B1 e B2 do oráculo b1 (test_f2_pos_s04_b1_oraculo), agora em dois caminhos que ele não sorteava:
  B1b-1. Apagar(nivel, ("novo", i)) com destino inserido NO MESMO plano: a peça presa à posição do apagado com posição
      ruim (RelativePlacement "$", Location 2D, Axis/RefDirection 2D ou vetor zero, singular) faz previa E aplicar
      levantarem NivelInvalido; nada muda, sem passo, histórico vivo. Vale para peça contida no apagado e para peça
      contida em outro nível com posição relativa ao apagado; destino inserido acima, abaixo ou inserido sobre outro
      inserido. Guarda: posição legal (Location "$", Axis "$", RefDirection "$", 2D inteira) continua aplicando, peça
      no lugar, 1 passo. Apagar(nivel, None) e destino existente: como no b1 (o oráculo b1 segue valendo).
  B1b-2. Transbordo de coordenada com dz pequeno perto do máximo do float (peça em 1.7976931348623157e308, dz 1e299)
      e com dz que só transborda somado em dois MudarCota do mesmo plano: previa e aplicar levantam NivelInvalido.
      Guarda (não afrouxar): o mesmo dz sozinho que cabe, e peça em 1e308 com dz 1e299, continuam aplicando.
Não fixado aqui (fica a critério do implementador): Inserir ao lado de peça no máximo (Inserir não move peça) e dz de
sinais opostos no mesmo plano (recusa conservadora é aceitável). Item 4 do REV1 (posição de antes do plano) fora.
Hoje falha: destino inserido pula a conferência (AttributeError, ValueError cru, HistoricoQuebrado com arquivo mudado,
ou aplica regravando a posição singular); _transborda só olha dz > 1e300 e não soma passos (RuntimeError cru)."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_pos_s04_b1_oraculo import ACEITA, RECUSA, aceita, estragar, mundo, peca, recusa
from test_f2_s03_c2_oraculo import nivel
from test_f2_s04_c4a_oraculo import ESQ, _nv, aplicar, novo, um_passo  # noqa: F401

MAX = 1.7976931348623157e308
MODOS = ["destino", "junto"]  # destino: peça contida no Térreo; junto: contida na Cobertura, posição relativa ao Térreo


def _plano(m, forma):  # Térreo apagado, peças mandadas a um nível inserido no mesmo plano
    N, t, k = _nv(), nivel(m.f, "Térreo").GlobalId, m.k
    return {"acima": [N.Inserir(t, True, "Mez", 1.5 * k), N.Apagar(t, ("novo", 0))],
            "abaixo": [N.Inserir(t, False, "Sub", -1.5 * k), N.Apagar(t, ("novo", 0))],
            "encadeado": [N.Inserir(t, True, "Mez", 1.0 * k), N.Inserir(("novo", 0), True, "Mez2", 2.0 * k),
                          N.Apagar(t, ("novo", 1))]}[forma]


def _cenario(m, modo, caso):
    g = peca(m, "Térreo" if modo == "destino" else "Cobertura", 0.5 * m.k)
    estragar(m, g, caso)
    return g


@pytest.mark.parametrize("modo", MODOS)
@pytest.mark.parametrize("caso", RECUSA)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_destino_inserido_recusa_posicao_ruim(novo, esquema, unidade, caso, modo):
    m = novo(esquema, unidade)
    _cenario(m, modo, caso)
    recusa(m, *_plano(m, "acima"))


@pytest.mark.parametrize("forma", ["abaixo", "encadeado"])
@pytest.mark.parametrize("caso", ["rel_nulo", "eixo_zero", "singular"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_destino_inserido_outras_formas_recusa(novo, esquema, unidade, caso, forma):
    m = novo(esquema, unidade)
    _cenario(m, "destino", caso)
    recusa(m, *_plano(m, forma))


@pytest.mark.parametrize("modo", MODOS)
@pytest.mark.parametrize("caso", ACEITA)
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_destino_inserido_aceita_posicao_legal(novo, esquema, unidade, caso, modo):  # guarda: recusar todo destino inserido é erro
    m = novo(esquema, unidade)
    g = _cenario(m, modo, caso)
    aceita(m, [g], *_plano(m, "acima"))
    if modo == "destino":
        assert m.f.by_guid(g).ContainedInStructure[0].RelatingStructure.Name == "Mez"


@pytest.mark.parametrize("forma", ["abaixo", "encadeado"])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_destino_inserido_outras_formas_aceita(novo, esquema, unidade, forma):
    m = novo(esquema, unidade)
    g = _cenario(m, "destino", "intacta")
    aceita(m, [g], *_plano(m, forma))


@pytest.mark.parametrize("dz", [1e299, 1e295])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_transbordo_dz_pequeno_recusa(novo, esquema, unidade, dz):  # MAX + 1e295 já é inf
    N, m = _nv(), novo(esquema, unidade)
    peca(m, "Térreo", MAX, rel=None)
    recusa(m, N.MudarCota(nivel(m.f, "Térreo").GlobalId, dz, True))


@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_transbordo_somado_recusa(novo, esquema, unidade):  # cada passo cabe sozinho; os dois juntos não
    N, m = _nv(), novo(esquema, unidade)
    peca(m, "Térreo", 1.79e308, rel=None)
    t = nivel(m.f, "Térreo").GlobalId
    recusa(m, N.MudarCota(t, 5e305, True), N.MudarCota(t, 1e306, True))


@pytest.mark.parametrize("z,dz", [(1e308, 1e299), (1.79e308, 5e305)])
@pytest.mark.parametrize("esquema,unidade", ESQ)
def test_grande_que_cabe_aplica(novo, esquema, unidade, z, dz):  # guarda: não recusar só porque a peça está longe
    N, m = _nv(), novo(esquema, unidade)
    g = peca(m, "Térreo", z, rel=None)
    t = nivel(m.f, "Térreo").GlobalId
    antes, w0 = m.foto(), mundo(m, g)
    assert aplicar(m, N.MudarCota(t, dz, True)) is not None
    assert mundo(m, g)[2, 3] == pytest.approx(w0[2, 3] + dz, rel=1e-12)
    assert m.f.by_guid(t).Elevation == pytest.approx(dz, rel=1e-12)
    um_passo(m, antes, "Editar níveis")
