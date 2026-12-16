# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8a, parte b (Opus; so o autor do oraculo edita): revisao, telemetria, invalidar, limites da API e corridas.
API em docs/state/reports/F2-V2D/C8a-api-oraculo.md; montagem, sonda e filho falso na parte a (test_f2_v2d_c8a_oraculo).
  - Com `leitura`: o `pronto` traz dados["revisao"] = a revisao do pedir e, em dados["tempos"], trava_n (janelas), trava_max_s e
    trava_total_s (tempo DENTRO de cada janela); e uma linha INFO no logger "openbim" com "trava_max_s=" e "revisao=".
  - Sem `leitura`: tudo como hoje (sem essas chaves; o gerente nao toca a sessao).
  - `leitura` so com tipo "planta" (corte: ValueError) e so callable (TypeError); motor injetado recebe o kwarg `leitura`
    (o embrulho do gerente) se declarar `leitura` ou **kw; senao pedir levanta TypeError.
  - pedir e invalidar nunca tomam a trava na thread de quem chama (podem ser chamados dentro de escrever()).
  - Provedor que levanta (nao ModeloOcupado) -> falhou, sem pronto; falha no filho ou dentro da janela solta a trava.
  - Peca pesada apagada entre a janela 1 e o refino: vira falha so da peca (dados["falhas_refino"]), o pedido entrega.
Hoje: falha porque pedir nao aceita `leitura` (TypeError no motor -> falhou) e nao recusa corte."""
import logging
import threading
import time

import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_c8a_oraculo import ESPERA_EDICAO, aguardar, app, chegou, mover, mundo, x_de, x_na_copia  # noqa: F401


def test_b1_pedido_carrega_a_revisao_e_o_tempo_de_trava(mundo, caplog):  # criterio 7
    w = mundo
    w.filho.pesados = [(w.pecas[0].GlobalId, w.pecas[0].id())]
    caplog.set_level(logging.INFO, logger="openbim")
    w.pedir(rev=7)
    assert chegou(w), w.falhas
    d = w.prontos[0][1]
    t, jan = d["tempos"], [dt for _, dt in w.sonda.janelas]
    assert d["revisao"] == 7
    assert t["trava_n"] == len(jan) == 2, (t, jan)
    assert 0.0 < t["trava_max_s"] <= max(jan) + 1e-6 and t["trava_max_s"] == pytest.approx(max(jan), abs=0.01), (t, jan)
    assert t["trava_total_s"] <= sum(jan) + 1e-6 and t["trava_total_s"] == pytest.approx(sum(jan), abs=0.02), (t, jan)
    linhas = [r.getMessage() for r in caplog.records if r.name == "openbim"]
    assert any("trava_max_s=" in m and "revisao=7" in m for m in linhas), linhas


def test_b2_sem_provedor_funciona_como_hoje(mundo):  # criterio 6
    w, tem, sair = mundo, threading.Event(), threading.Event()

    def segurar():  # escritor parado segurando a porta: o pedido sem provedor nao a pede
        with w.sonda.escrever():
            tem.set()
            sair.wait(10)
    tw = threading.Thread(target=segurar)
    tw.start()
    assert tem.wait(5)
    try:
        w.g.pedir("planta", w.f, w.vista, revisao=3)
        assert chegou(w), w.falhas
    finally:
        sair.set()
        tw.join(5)
    d = w.prontos[0][1]
    assert w.sonda.n == 0 and "revisao" not in d and not [k for k in d["tempos"] if k.startswith("trava")], d


def test_b3_limites_da_api(mundo):
    from openbim_app.desenho.gerente import GerenteDesenho
    w = mundo
    with pytest.raises(ValueError):
        w.g.pedir("corte", w.f, w.vista, leitura=w.sonda.leitura)
    with pytest.raises(TypeError):
        w.g.pedir("planta", w.f, w.vista, leitura="sessao.ler")
    sem = GerenteDesenho(motor=lambda tipo, ifc, guid, opcoes, *, cancelar, progresso: {"svg": ""},
                         chave_estado=lambda *a: "k-sem", filho_persistente=False)
    try:
        with pytest.raises(TypeError):
            sem.pedir("planta", w.f, w.vista, leitura=w.sonda.leitura)
    finally:
        sem.fechar()
    vistos = []

    def motor(tipo, ifc, guid, opcoes, *, cancelar, progresso, leitura):
        assert "leitura" not in opcoes
        with leitura() as arq:
            vistos.append(arq is ifc)
        return {"svg": "", "tempos": {}}
    com = GerenteDesenho(motor=motor, chave_estado=lambda *a: "k-com", filho_persistente=False)
    prontos = []
    com.pronto.connect(lambda c, d: prontos.append(d))
    try:
        com.pedir("planta", w.f, w.vista, leitura=w.sonda.leitura, revisao=4)
        assert aguardar(lambda: prontos)
    finally:
        com.fechar()
    assert vistos == [True] and w.sonda.n == 1, (vistos, w.sonda.n)
    assert prontos[0]["revisao"] == 4 and prontos[0]["tempos"]["trava_n"] == 1


def test_b4_invalidar_e_pedir_dentro_da_escrita_nao_travam(mundo):  # criterio 5: invalidar com os ids do passo
    w = mundo
    alvo = w.pecas[0]
    g, x0 = alvo.GlobalId, x_de(alvo)
    with w.sonda.escrever(espera=0):
        loc = alvo.ObjectPlacement.RelativePlacement.Location
        loc.Coordinates = (x0 + 500.0,) + tuple(loc.Coordinates[1:])
        t0 = time.perf_counter()
        w.g.invalidar(w.f, [alvo.id()])
        w.pedir(rev=2)
        dt = time.perf_counter() - t0
        aguardar(lambda: False, 0.1)  # o pedido espera a porta, sem erro
        assert not w.falhas and not w.prontos, w.falhas
    assert dt < 0.05, f"invalidar + pedir dentro da escrita levaram {dt:.3f} s (tomaram a trava na thread de quem chama?)"
    assert chegou(w), w.falhas
    assert w.prontos[0][1]["revisao"] == 2
    assert x_na_copia(w.filho.principais()[0]["copia"], g) == pytest.approx(x0 + 500.0)


def test_b5_invalidar_com_pedido_no_filho_nao_trava_e_a_revisao_diz_o_estado(mundo):
    w, ev = mundo, threading.Event()
    w.filho.portoes.append(ev)
    w.pedir(rev=1)
    assert aguardar(lambda: w.filho.entrou.is_set() or w.falhas) and w.filho.entrou.is_set(), w.falhas
    with w.sonda.escrever(espera=ESPERA_EDICAO):
        t0 = time.perf_counter()
        w.g.invalidar(w.f, [w.pecas[0].id()])
        dt = time.perf_counter() - t0
    assert dt < 0.05, dt
    ev.set()
    assert chegou(w), w.falhas
    assert w.prontos[0][1]["revisao"] == 1  # chega marcado com a revisao velha: a tela (C8c) decide peca a peca


def test_b6_dois_pedidos_seguidos_so_o_ultimo_entrega(mundo):
    w, ev1 = mundo, threading.Event()
    alvo = w.pecas[1]
    g, x0 = alvo.GlobalId, x_de(alvo)
    w.filho.portoes.append(ev1)
    w.pedir(rev=1)
    assert aguardar(lambda: w.filho.entrou.is_set() or w.falhas) and w.filho.entrou.is_set(), w.falhas
    mover(w, alvo, 500.0)
    c2 = w.pedir(rev=2)
    assert chegou(w), w.falhas
    ev1.set()
    aguardar(lambda: False, 0.3)
    assert [c for c, _ in w.prontos] == [c2] and w.prontos[0][1]["revisao"] == 2 and not w.falhas, (w.prontos, w.falhas)
    assert x_na_copia(w.filho.principais()[1]["copia"], g) == pytest.approx(x0 + 500.0)


def test_b7_peca_pesada_apagada_antes_do_refino_vira_falha_da_peca(mundo):
    w = mundo
    a, b = w.pecas[0], w.pecas[1]
    ga, gb = a.GlobalId, b.GlobalId
    w.filho.pesados = [(ga, a.id()), (gb, b.id())]

    def apagar():  # outra thread apaga A enquanto o filho calcula (o gerente esta fora da trava)
        def ed():
            with w.sonda.escrever(espera=ESPERA_EDICAO):
                w.f.remove(a)
        t = threading.Thread(target=ed)
        t.start()
        t.join(5)
    w.filho.acao = apagar
    w.pedir(rev=1)
    assert chegou(w, limite=20), f"peca apagada entre a janela 1 e o refino derrubou o pedido: {w.falhas}"
    d = w.prontos[0][1]
    assert [x["guid"] for x in d.get("falhas_refino", ())] == [ga] and d.get("refinadas") == [gb], d


def test_b8_provedor_que_levanta_vira_falhou_sem_pronto(mundo):
    w = mundo
    w.sonda.erro = RuntimeError("sessao fechada")
    w.pedir(rev=1)
    assert aguardar(lambda: w.prontos or w.falhas)
    assert not w.prontos and "sessao fechada" in w.falhas[0][1] and w.filho.chamadas == [], w.falhas
    w.sonda.erro = None
    w.falhas.clear()
    w.pedir(rev=2)
    assert chegou(w), w.falhas
    assert w.prontos[0][1]["revisao"] == 2


@pytest.mark.parametrize("caso", ["filho_morto", "erro_na_janela"])
def test_b9_falha_solta_a_trava(mundo, caso):
    from openbim_app.desenho.auxiliar import AuxiliarCaiu
    w = mundo
    if caso == "filho_morto":
        w.filho.erro = AuxiliarCaiu(9, "geometria")
        w.pedir(rev=1)
    else:  # guid de parede no lugar da vista: a selecao levanta dentro da janela 1
        w.g.pedir("planta", w.f, w.pecas[0].GlobalId, leitura=w.sonda.leitura, revisao=1)
    assert aguardar(lambda: w.prontos or w.falhas) and not w.prontos and w.falhas
    if caso == "filho_morto":
        assert "9" in w.falhas[0][1] and w.filho.principais(), w.falhas
    else:
        assert w.sonda.n == 1 and w.filho.chamadas == [], (w.sonda.n, w.falhas)
    assert w.s.estado()["leitores"] == 0, "a trava de leitura ficou presa depois da falha"
    with w.sonda.escrever(espera=0):
        pass
