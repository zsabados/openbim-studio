# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8a, parte d (emenda OR-C8a, revisor Opus do LOTE_OPUS_V2D3; so o autor do oraculo edita).
API em docs/state/reports/F2-V2D/C8a-api-oraculo.md; montagem, sonda e filho falso na parte a (test_f2_v2d_c8a_oraculo).
  - d1: provedor que levanta ReentradaProibida nao e repetido: vira falhou logo (nada de laco ate o cancelamento).
  - d2: trava_total_s mede so o tempo DENTRO das janelas, nunca a espera para entrar (com escritor segurando a porta).
  - d3: retentativa Divergente (com caminho_ifc): chave e IFC reduzido da retentativa rodam numa janela propria; os dois
        filhos rodam fora da trava; trava_n == 2.
  - d4: acerto de cache no nivel do gerente (chave_estado injetado) com `leitura`: o pronto traz a revisao do pedido novo e
        tempos.trava_n == 0 (§3: com leitura, essas chaves sempre).
  - d5: vista apagada enquanto o filho calcula, com peca pesada: nenhum ifc.write em thread de fundo (o modelo inteiro
        nunca e gravado dentro da trava); o pedido termina (falhou, ou pronto com a peca em falhas_refino).
  - d6: Divergente com elemento do pedido apagado entre a janela 1 e a janela da retentativa: nenhum ifc.write em thread
        de fundo; o pedido termina (falhou ou pronto).
Hoje (commit 34602ff): d4, d5 e d6 falham (achados 1 e 3 do LOTE_OPUS_V2D3); d1, d2 e d3 passam."""
import threading
import time

import ifcopenshell
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_c8a_oraculo import aguardar, app, chegou, mundo  # noqa: F401


def _gravacoes_de_fundo(w):
    """Registra todo ifc.write feito fora da thread principal (o teste grava o arquivo salvo na principal)."""
    principal, log = threading.main_thread(), []
    orig = ifcopenshell.file.write

    def f(obj, *a, **k):
        if threading.current_thread() is not principal:
            log.append(("ifc.write", w.sonda.janela()))
        return orig(obj, *a, **k)
    w.mp.setattr(ifcopenshell.file, "write", f)
    return log


def _divergente_na_primeira(w, antes=None):
    """Troca auxiliar.executar: a 1a chamada (pedido com arquivo salvo) roda `antes` e levanta Divergente; as outras vao
    ao filho falso da parte a."""
    from openbim_app.desenho import auxiliar
    estado = {"n": 0, "arquivos": []}

    def f(prep, **kw):
        estado["n"] += 1
        if estado["n"] == 1:
            estado["arquivos"].append(prep.pedido.get("arquivo"))
            estado["dentro"] = w.sonda.janela() is not None
            if antes is not None:
                antes()
            raise auxiliar.Divergente("arquivo no disco mudou")
        return w.filho(prep, **kw)
    w.mp.setattr(auxiliar, "executar", f)
    return estado


def _pedir_salvo(w, tmp_path, rev=1):
    arq = tmp_path / "casa_salva.ifc"
    w.f.write(str(arq))
    w.g.pedir("planta", w.f, w.vista, leitura=w.sonda.leitura, revisao=rev, revisao_salva=rev, caminho_ifc=str(arq))
    return arq


def test_d1_reentrada_proibida_nao_e_repetida(mundo):
    from openbim_app.sessao_modelo import ReentradaProibida
    w = mundo
    w.sonda.erro = ReentradaProibida("esta thread ja segura o modelo")
    t0 = time.monotonic()
    w.pedir(rev=1)
    assert aguardar(lambda: w.prontos or w.falhas, 2.0), "ReentradaProibida repetida: o pedido ficou preso na espera"
    assert time.monotonic() - t0 < 1.0
    assert not w.prontos and w.falhas and "segura o modelo" in w.falhas[0][1], (w.prontos, w.falhas)
    assert w.filho.chamadas == []


def test_d2_tempo_de_trava_nao_conta_a_espera(mundo):
    w, entrou, segurar_s = mundo, threading.Event(), 0.4

    def escritor():
        with w.sonda.escrever(espera=2):
            entrou.set()
            time.sleep(segurar_s)
    t = threading.Thread(target=escritor, daemon=True)
    t.start()
    assert entrou.wait(2)
    w.pedir(rev=3)
    assert chegou(w), w.falhas
    t.join(2)
    tempos, jan = w.prontos[0][1]["tempos"], [dt for _, dt in w.sonda.janelas]
    assert tempos["trava_n"] == len(jan) == 1, (tempos, jan)
    assert tempos["trava_total_s"] <= sum(jan) + 0.005, f"trava_total_s conta a espera: {tempos} janelas {jan}"
    assert tempos["trava_max_s"] < segurar_s / 2, tempos


def test_d3_divergente_tem_janela_propria_e_filho_fora(mundo, tmp_path):
    w = mundo
    w.sonda.instalar(w.mp)
    estado = _divergente_na_primeira(w)
    arq = _pedir_salvo(w, tmp_path)
    assert chegou(w), w.falhas
    d = w.prontos[0][1]
    assert estado["n"] == 2 and estado["arquivos"] == [str(arq.resolve())], estado  # 1o filho leu o arquivo salvo
    assert estado["dentro"] is False, "o 1o filho (arquivo salvo) rodou com a trava de leitura presa"
    assert [c["dentro"] for c in w.filho.chamadas] == [False], w.filho.chamadas
    assert d["tempos"]["trava_n"] == 2 == len(w.sonda.janelas), (d["tempos"], w.sonda.janelas)
    depois = [f for f in w.sonda.fases if f[1] != 1]  # fases da retentativa
    assert [n for n, _ in depois] == ["chave", "preparar"], w.sonda.fases
    assert all(j == 2 for _, j in depois), f"retentativa fora da janela 2: {w.sonda.fases}"
    assert w.sonda.fora == [], w.sonda.fora[:10]
    assert w.s.estado()["leitores"] == 0


def test_d4_acerto_de_cache_do_gerente_traz_revisao_e_trava_n(mundo, tmp_path):
    from openbim_app.desenho.cache import CacheDesenho
    from openbim_app.desenho.gerente import GerenteDesenho
    w = mundo
    g = GerenteDesenho(cache=CacheDesenho(tmp_path / "cache_gerente"), filho_persistente=False,
                       chave_estado=lambda tipo, ifc, guid, opcoes: "c8a" + "0" * 61)
    prontos, falhas = [], []
    g.pronto.connect(lambda c, d: prontos.append(d))
    g.falhou.connect(lambda c, e: falhas.append(e))
    try:
        g.pedir("planta", w.f, w.vista, leitura=w.sonda.leitura, revisao=1)
        assert aguardar(lambda: prontos or falhas) and not falhas, falhas
        n_filho = len(w.filho.chamadas)
        g.pedir("planta", w.f, w.vista, leitura=w.sonda.leitura, revisao=2)
        assert aguardar(lambda: len(prontos) >= 2 or falhas) and not falhas, falhas
        assert len(w.filho.chamadas) == n_filho, "o 2o pedido devia vir do cache do gerente"
        d = prontos[1]
        assert d.get("revisao") == 2, d.get("revisao")
        assert (d.get("tempos") or {}).get("trava_n") == 0, d.get("tempos")
        assert prontos[0]["revisao"] == 1
    finally:
        g.fechar()


def test_d5_vista_apagada_antes_do_refino_nao_grava_o_modelo_na_trava(mundo):
    w = mundo
    log = _gravacoes_de_fundo(w)
    pesada = w.pecas[0]
    gp = pesada.GlobalId
    w.filho.pesados = [(gp, pesada.id())]

    def apagar_vista():  # roda no filho do pedido principal, fora da trava
        with w.sonda.escrever(espera=2):
            w.f.remove(w.f.by_guid(w.vista))
    w.filho.acao = apagar_vista
    w.pedir(rev=1)
    assert aguardar(lambda: w.prontos or w.falhas), "o pedido nao terminou"
    assert log == [], f"ifc.write do modelo inteiro em thread de fundo (janela {log})"
    if w.prontos:
        d = w.prontos[0][1]
        assert gp in [x["guid"] for x in d.get("falhas_refino", ())] and gp not in (d.get("refinadas") or []), d
    assert w.s.estado()["leitores"] == 0


def test_d6_divergente_com_elemento_apagado_nao_grava_o_modelo_na_trava(mundo, tmp_path):
    w = mundo
    log = _gravacoes_de_fundo(w)
    alvo = w.pecas[1]

    def apagar():  # no 1o filho, fora da trava: some um elemento do pedido da janela 1
        with w.sonda.escrever(espera=2):
            w.f.remove(alvo)
    estado = _divergente_na_primeira(w, antes=apagar)
    _pedir_salvo(w, tmp_path)
    assert aguardar(lambda: w.prontos or w.falhas), "o pedido nao terminou"
    assert estado["n"] >= 1
    assert log == [], f"ifc.write do modelo inteiro em thread de fundo (janela {log})"
    assert w.s.estado()["leitores"] == 0
