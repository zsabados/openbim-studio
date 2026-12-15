# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S04-C6b, parte 2 (Opus; só o Opus edita): thread, descarte, teto, exceção crua, projeto fechado, carga em
curso. API e fixture `c6` em test_f2_s04_c6b_oraculo. Fixado aqui:
  A geometria (obim_geometria.processo_malhas.malhas_de_pecas, via A.lote_parcial) roda fora da thread da tela, com a
      sessão em ler(); _aplicar_resumo volta sem esperar por ela.
  Novo passo antes do resultado chegar à tela: o resultado velho é descartado (nunca vai à cena) e o pedido é refeito com
      TODOS os passos pendentes (uma só chamada à cena com as peças dos dois passos).
  len(afetados.refazer) > A.TETO_PECAS (lido na hora): nenhum parcial; recarga de hoje (_recarregar_3d -> abrir_ifc da cópia).
      Igual ao teto: parcial.
  Qualquer exceção na thread (o C6a repassa a crua do iterador): nada na cena, recarga de hoje, a janela segue; o passo
      seguinte volta ao parcial.
  Projeto fechado (_fechar_projeto_atual) com o parcial em curso: o resultado não vai à cena.
  Carga do 3D em curso (viewport_3d.carga_em_curso()): sem parcial; recarga de hoje (a carga em curso não tem o passo)."""
import threading

import pytest

import obim_geometria.processo_malhas as PM
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s01_c6_oraculo import _pastas_isoladas, tela  # noqa: F401  (fixtures)
from test_f2_s04_c6b_oraculo import _a3, af_de, c6, gl, guid, laje, mover, ok, passo  # noqa: F401  (c6 = fixture)


@pytest.fixture
def espiao(monkeypatch):
    orig, x = PM.malhas_de_pecas, type("E", (), {})()
    x.chamadas, x.solta, x.erro = [], threading.Event(), None
    x.solta.set()

    def falso(arquivo, produtos, *a, **k):
        x.chamadas.append((threading.get_ident(), x.sessao.estado()["leitores"]))
        x.solta.wait(8.0)
        if x.erro is not None:
            raise x.erro
        return orig(arquivo, produtos, *a, **k)
    monkeypatch.setattr(PM, "malhas_de_pecas", falso)
    return x


def test_1_geometria_em_thread_sob_ler_e_tela_livre(c6, espiao):
    espiao.sessao, espiao.solta = c6.w.projeto.sessao, threading.Event()
    passo(c6, laje)  # volta com a geometria ainda presa no espião
    assert _aguardar(lambda: bool(espiao.chamadas), 10), "lote_parcial não foi chamado"
    tid, leitores = espiao.chamadas[0]
    assert tid != threading.main_thread().ident, "geometria na thread da tela"
    assert leitores >= 1, "geometria sem sessao.ler"
    assert c6.cena.at == []
    espiao.solta.set()
    ok(c6)
    assert len(c6.cena.at) == 1 and guid(c6, "Laje") in gl(c6.cena.at[0][0])


def test_2_novo_passo_descarta_o_velho_e_refaz_com_os_dois(c6, espiao):
    w = c6.w
    espiao.sessao, espiao.solta = w.projeto.sessao, threading.Event()
    passo(c6, laje)
    assert _aguardar(lambda: bool(espiao.chamadas), 10)
    pr, res = w.projeto, {}

    def escrever():  # o usuário edita de novo; a escrita espera o ler() da thread do 3D
        with pr.sessao.escrever() as esc, pr.historico.transacao(esc) as tx:
            mover("A")(tx.ifc)
        res["r"] = tx.resumo
    th = threading.Thread(target=escrever)
    th.start()
    espiao.solta.set()
    th.join(15.0)
    assert not th.is_alive()
    w._aplicar_resumo(res["r"])  # sem processar eventos: o resultado velho ainda não chegou à tela
    ok(c6)
    assert len(c6.cena.at) == 1, "resultado velho foi à cena (ou o novo não foi)"
    assert {guid(c6, "Laje"), guid(c6, "A")} <= gl(c6.cena.at[0][0]), "refeito sem um dos passos pendentes"
    assert c6.lotes == []


def test_3_teto_lido_na_hora_igual_e_parcial_acima_recarrega(c6, monkeypatch):
    A = _a3()
    r = passo(c6, mover("A", "B"))
    ok(c6)
    n = len(af_de(c6, r).refazer)
    assert n >= 2 and len(c6.cena.at) == 1
    monkeypatch.setattr(A, "TETO_PECAS", n)
    passo(c6, mover("A", "B"))
    ok(c6)
    assert len(c6.cena.at) == 2 and c6.lotes == [], "igual ao teto: parcial"
    monkeypatch.setattr(A, "TETO_PECAS", n - 1)
    passo(c6, mover("A", "B"))
    ok(c6)
    assert _aguardar(lambda: bool(c6.lotes), 10), "acima do teto: recarga de hoje"
    assert len(c6.cena.at) == 2, "acima do teto não manda parcial"


@pytest.mark.parametrize("erro", [RuntimeError("iterador"), ValueError("peça"), MemoryError()])
def test_4_excecao_crua_cai_na_recarga_e_o_proximo_volta_ao_parcial(c6, espiao, erro):
    espiao.sessao, espiao.erro = c6.w.projeto.sessao, erro
    passo(c6, laje)
    ok(c6)
    assert c6.cena.at == [], "nada na cena com a geometria quebrada"
    assert _aguardar(lambda: bool(c6.lotes), 10), "exceção: recarga de hoje"
    _aguardar(lambda: c6.w._grav_cancel is None, 10)
    n, espiao.erro = len(c6.lotes), None
    passo(c6, mover("A"))
    ok(c6)
    assert len(c6.cena.at) == 1 and guid(c6, "A") in gl(c6.cena.at[0][0])
    assert len(c6.lotes) == n


def test_5_projeto_fechado_com_parcial_em_curso(c6, espiao):
    w = c6.w
    espiao.sessao, espiao.solta = w.projeto.sessao, threading.Event()
    passo(c6, laje)
    assert _aguardar(lambda: bool(espiao.chamadas), 10)
    threading.Timer(1.0, espiao.solta.set).start()  # se fechar esperar a thread, ela solta sozinha
    w._fechar_projeto_atual()
    espiao.solta.set()
    assert w.aguardar_3d(15.0)
    _aguardar(lambda: False, 0.5)
    assert c6.cena.at == [], "resultado de projeto fechado foi à cena"


def test_6_carga_em_curso_cai_na_recarga(c6, monkeypatch):
    monkeypatch.setattr(c6.w.viewport_3d, "carga_em_curso", lambda: True)
    passo(c6, laje)
    ok(c6)
    assert c6.cena.at == [] and _aguardar(lambda: bool(c6.lotes), 10)
