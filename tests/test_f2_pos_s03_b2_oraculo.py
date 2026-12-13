"""Oraculo F2-POS-S03-B2: batimento do filho de malhas (peca longa = chamada C++ bloqueante; thread manda sinal de vida).

CONTRATO NOVO (a criar em geometria/obim_geometria/processo.py):
    BATIMENTO_S = 2.0
    def iniciar_batimento(enviar, intervalo_s=BATIMENTO_S, evento=None) -> parar:
        Thread daemon de nome "obim-batimento" que chama enviar("batimento", None) a cada intervalo_s:
        `while not evento.wait(intervalo_s): enviar("batimento", None)`. `evento`: objeto com wait(t)->bool e set()
        (padrao threading.Event()). parar(): set + join; depois dele nada mais e enviado. Excecao em enviar encerra a thread.
    entrada_malhas(tx, params): liga o batimento (intervalo = BATIMENTO_S lido NA CHAMADA) com tx.send protegido por uma trava
        compartilhada com os envios normais (tx embrulhado antes de processo_malhas.entrada); para o batimento no finally.
PAI: `_tratar("batimento", None, est)` devolve False e nao muda estado; a regra de progresso e prazo absoluto do `_executar` estao no oraculo B3 (batimento NAO e progresso real).
"""
import contextlib
import copy
import threading
import time
from types import SimpleNamespace

import multiprocessing
import pytest

from openbim_app.viewport.viewport_qrhi import carregador as mc


def _est():
    return {"conv_global": 0, "blocos": [], "produtos_total": 0, "lotes": 0, "resolvidos": set(), "sem": [], "msgs": [],
            "t": {}, "desl": None, "filhos": 1, "reinicios": 0, "acusadas": 0, "espera": 0.0}


def _estado(c):
    return (c._fase, c._conv, set(c._feitos), c._atual, c._base_mb, c._reg, c._pedido, c._lotes_produzidos, c._fila.qsize())


# (1) e (4): pai aceita o batimento sem mudar nada; protocolo antigo intacto
def test_tratar_batimento_nao_muda_estado_e_protocolo_antigo_segue():
    c, est = mc.CarregadorMalhas("x.ifc"), _est()
    antes_c, antes_e = _estado(c), copy.deepcopy(est)
    assert c._tratar("batimento", None, est) is False
    assert _estado(c) == antes_c and est == antes_e
    c._tratar("feitos", 7, est)
    c._tratar("atual", 8, est)
    assert c._feitos == {7} and c._atual == 8
    with pytest.raises(RuntimeError):
        c._tratar("erro", "x", est)


class EventoFalso:
    """wait() bloqueia ate o teste dar um tique (devolve False = envia) ou ate set() (devolve True = sai)."""
    def __init__(self):
        self.sem, self.parado, self.esperas = threading.Semaphore(0), False, []

    def wait(self, t):
        self.esperas.append(t)
        self.sem.acquire()
        return self.parado

    def set(self):
        self.parado = True
        self.sem.release()


# (2) contrato da funcao do filho, deterministico (relogio = evento injetado)
def test_batimento_n_tiques_n_envios_e_para():
    from obim_geometria.processo import iniciar_batimento
    enviados, chegou, ev = [], threading.Semaphore(0), EventoFalso()
    parar = iniciar_batimento(lambda t, d: (enviados.append((t, d)), chegou.release()), 2.0, evento=ev)
    th = [t for t in threading.enumerate() if t.name == "obim-batimento"]
    assert len(th) == 1 and th[0].daemon
    for _ in range(3):
        ev.sem.release()
        assert chegou.acquire(timeout=5)
    assert enviados == [("batimento", None)] * 3 and set(ev.esperas) == {2.0}
    parar()
    assert not th[0].is_alive() and len(enviados) == 3


# (2) ligacao no ponto de entrada: batimento com trava, encerra com o filho (inclusive quando a conversao falha)
@pytest.mark.parametrize("falha", [False, True])
def test_entrada_malhas_liga_batimento_com_trava(monkeypatch, falha):
    from obim_geometria import processo, processo_malhas
    monkeypatch.setattr(processo, "BATIMENTO_S", 0.005)
    tx = SimpleNamespace(msgs=[], dentro=False, sobreposto=False)

    def send(m):
        tx.sobreposto |= tx.dentro
        tx.dentro = True
        time.sleep(0.002)
        tx.msgs.append(m)
        tx.dentro = False
    tx.send = send

    def entrada_falsa(t, params):  # peca longa: muitos envios normais concorrendo com o batimento
        for i in range(60):
            t.send(("feitos", i))
            time.sleep(0.003)
        if falha:
            raise RuntimeError("conversor")
    monkeypatch.setattr(processo_malhas, "entrada", entrada_falsa)
    with (pytest.raises(RuntimeError) if falha else contextlib.nullcontext()):
        processo.entrada_malhas(tx, {})
    n = len(tx.msgs)
    time.sleep(0.05)
    assert len(tx.msgs) == n and not [t for t in threading.enumerate() if t.name == "obim-batimento"]
    assert tx.msgs.count(("batimento", None)) >= 3 and not tx.sobreposto
    assert [m for m in tx.msgs if m[0] == "feitos"] == [("feitos", i) for i in range(60)]


# (3) integracao leve com o `_executar` real (filho = thread; canal real)
def _ctx_falso(monkeypatch, parar_mudo):
    class Tx:  # o pai fecha a ponta de escrita depois do start; na thread ela continua aberta
        def __init__(self, real): self.real = real
        def send(self, m): self.real.send(m)
        def close(self): pass

    class Proc:
        pid, exitcode = None, None
        def __init__(self, target, args, name, daemon):
            self.th = threading.Thread(target=target, args=args, daemon=True)
        def start(self): self.th.start()
        def is_alive(self): return self.th.is_alive()
        def join(self, t=None): pass
        def kill(self): parar_mudo.set()

    def pipe(duplex=False):
        rx, tx = multiprocessing.Pipe(duplex=False)
        return rx, Tx(tx)
    monkeypatch.setattr(mc, "multiprocessing", SimpleNamespace(get_context=lambda _m: SimpleNamespace(Pipe=pipe, Process=Proc)))


def test_executar_corta_mudo_e_poupa_peca_longa_com_batimento(monkeypatch):
    from obim_geometria.processo import iniciar_batimento
    parar_mudo = threading.Event()
    _ctx_falso(monkeypatch, parar_mudo)
    c, est = mc.CarregadorMalhas("x.ifc"), _est()
    receber = lambda t, d: t == "fim" or c._tratar(t, d, est)

    def mudo(tx, params):
        parar_mudo.wait(10)

    def longo(tx, params):  # time.sleep solta o GIL como a chamada C++ deve soltar
        parar = iniciar_batimento(lambda t, d: tx.send((t, d)), 0.05)
        time.sleep(1.2)
        parar()
        tx.send(("fim", None))

    t0 = time.perf_counter()
    r = c._executar(est, mudo, {}, receber, lambda: 0.4)
    assert r["motivo"] == "limite" and 0.35 <= time.perf_counter() - t0 < 3
    t0 = time.perf_counter()
    assert c._executar(est, longo, {}, receber, lambda: 0.4) is None
    assert time.perf_counter() - t0 >= 1.1
