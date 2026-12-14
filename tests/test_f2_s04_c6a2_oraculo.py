# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C6a2 (Opus; só o Opus edita): o lote parcial dá na tela o mesmo que a carga inteira do mesmo IFC.
Regras: spec F2-S04 §6 e §9 risco 4 (settings ou deslocamento diferentes deixam a parede deslocada ou de outra cor);
cartão F2-S04-C6a. API fixada no docstring de test_f2_s04_c6a_oraculo. Hoje falha com ModuleNotFoundError.
Como: a "tela" começa com a carga inteira (CarregadorMalhas, processo filho) do arquivo gravado; a cada ação da S04 (criar,
mover, mover nível, mudar camada do tipo, apagar, desfazer apagar, renomear tipo, desfazer criar) a tela tira `remover`,
põe `lote_parcial(sessão, refazer, deslocamento da tela)` por cima e é comparada com uma carga inteira nova do arquivo
gravado depois da ação. Mesmas peças; por peça: índices (relativos ao 1º vértice) e cores exatos; posição no mundo
(pos float32 + deslocamento do lote) e normal com tolerância TOL (o IFC é gravado e lido de novo). O deslocamento do lote
é exatamente o da tela (nunca recalculado). IFC4 em mm e IFC2X3 em m; parede vermelha com vão e porta.
O lote roda no processo da janela: os ganchos de teste do filho (OBIM_TESTE_MATAR_FILHO, OBIM_TESTE_PECA_LENTA) e as
saídas `os._exit` do modo `entregar` de processo_malhas._bloco nunca valem aqui. Usa cena/passos de test_f2_s04_c6a_oraculo."""
import time

import numpy
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s04_c6a_oraculo import ESQ, _a3, cena, passos

TOL = 1e-5  # m: float32 de coordenadas de poucos metros erra ~1e-6; mm em vez de m ou deslocamento errado erram >= 1e-3


def pecas(lote):
    """guid -> (id_step, pos no mundo float64, normal, cor, índices relativos) de um LoteMalha."""
    saida = {}
    for o in lote.objetos:
        v = lote.vertices[o["primeiro_vertice"]:o["primeiro_vertice"] + o["n_vertices"]]
        i = lote.indices[o["primeiro_indice"]:o["primeiro_indice"] + o["n_indices"]].astype(numpy.int64) - int(o["primeiro_vertice"])
        saida[o["guid"].decode()] = (int(o["id_step"]), v["pos"].astype(numpy.float64) + lote.deslocamento, v["normal"], v["cor"], i)
    return saida


def carga(caminho):
    """(deslocamento, peças) da carga inteira, como a janela faz ao abrir."""
    from openbim_app.viewport.viewport_qrhi.carregador import CarregadorMalhas, ResumoCarga
    c = CarregadorMalhas(str(caminho), threads=1)
    c.iniciar()
    desl, tudo = None, {}
    while True:
        x = c.obter(timeout=120.0)
        assert x is not None, "carga inteira sem resposta em 120 s"
        if isinstance(x, ResumoCarga):
            assert x.estado == "concluido" and not x.sem_malha, (x.estado, x.erro, x.sem_malha)
            break
        desl = x.deslocamento if desl is None else desl
        assert x.deslocamento.tolist() == desl.tolist()
        tudo.update(pecas(x))
    c.aguardar(30)
    return numpy.array(desl, dtype=numpy.float64), tudo


def igual(nome, tela, cheia):
    assert tela.keys() == cheia.keys(), (nome, tela.keys() ^ cheia.keys())
    for g, (i1, p1, n1, c1, x1) in cheia.items():
        i2, p2, n2, c2, x2 = tela[g]
        assert i1 == i2 and len(p1) == len(p2) and numpy.array_equal(x1, x2), (nome, g, "malha")
        assert numpy.array_equal(c1, c2), (nome, g, "cor")
        assert numpy.allclose(p1, p2, rtol=0, atol=TOL), (nome, g, "posição", numpy.abs(p1 - p2).max())
        assert numpy.allclose(n1, n2, rtol=0, atol=TOL), (nome, g, "normal")


@pytest.mark.parametrize("esq,un", ESQ, ids=["ifc4_mm", "ifc2x3_m"])
def test_lote_parcial_igual_a_carga_inteira(novo, tmp_path, esq, un):
    from openbim_app.viewport.viewport_qrhi.carregador import CINZA
    A = _a3()
    m = cena(novo, esq, un)
    caminho = tmp_path / "casa.ifc"

    def gravar_e_carregar():
        m.f.write(str(caminho))
        return carga(caminho)
    desl, tela = gravar_e_carregar()
    assert {m.a, m.a2, m.b, m.porta} <= tela.keys() and m.vao not in tela
    assert not (tela[m.a][3] == CINZA).all(axis=1).any() and not numpy.array_equal(tela[m.a][3][0], tela[m.b][3][0])  # A é vermelha
    assert len(tela[m.a][1]) > 24  # vão recortado: mais vértices que uma caixa (24)
    vistos = []
    for nome, res, *_ in passos(m):
        af = A.afetados(m.f, res)
        lote = A.lote_parcial(m.f, af.refazer, desl, indice=3)
        if lote is not None:
            assert lote.deslocamento.dtype == numpy.float64 and lote.deslocamento.tolist() == desl.tolist(), nome
            assert lote.indice_lote == 3 and set(pecas(lote)) == af.refazer, nome
        tela = {g: v for g, v in tela.items() if g not in af.remover}
        tela.update(pecas(lote) if lote is not None else {})
        igual(nome, tela, gravar_e_carregar()[1])
        vistos.append((nome, lote is not None))
    assert [n for n, _ in vistos] == ["criar", "mover", "nivel", "camada", "apagar", "desfazer_apagar", "nome_tipo",
                                      "desfazer_criar"]
    assert dict(vistos)["mover"] and dict(vistos)["nivel"] and not dict(vistos)["nome_tipo"]


def test_mesmo_deslocamento_mesmo_float32(novo, tmp_path):  # sem ação: o lote de tudo é a carga inteira bit a bit (float32)
    A = _a3()
    m = cena(novo, "IFC4", "MILLIMETRE")
    m.f.write(str(tmp_path / "c.ifc"))
    desl, cheia = carga(tmp_path / "c.ifc")
    lote = A.lote_parcial(m.f, list(cheia), desl)
    parc = pecas(lote)
    assert parc.keys() == cheia.keys()
    for g in cheia:
        assert numpy.array_equal(parc[g][4], cheia[g][4]) and numpy.array_equal(parc[g][3], cheia[g][3]), g
        assert numpy.abs(parc[g][1] - cheia[g][1]).max() <= TOL, g


class _Saiu(BaseException):
    pass


def test_nunca_derruba_o_processo(novo, monkeypatch):  # roda na janela: ganchos e saídas do filho não valem aqui
    import os
    A = _a3()
    m = cena(novo, "IFC4", "MILLIMETRE")

    def sair(c):
        raise _Saiu(c)
    monkeypatch.setattr(os, "_exit", sair)
    monkeypatch.setenv("OBIM_TESTE_MATAR_FILHO", m.a)
    monkeypatch.setenv("OBIM_TESTE_PECA_LENTA", f"{m.a}=30")
    t0 = time.perf_counter()
    lote = A.lote_parcial(m.f, [m.a, m.b], numpy.zeros(3))
    assert {o.decode() for o in lote.objetos["guid"]} == {m.a, m.b} and time.perf_counter() - t0 < 20  # sem o sono de 30 s
