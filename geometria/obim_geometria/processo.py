# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ponto de entrada do processo auxiliar de geometria."""
import json
import multiprocessing
import os
import threading
import time
import traceback

PROTOCOLO = 1


BATIMENTO_S = 2.0  # sinal de vida do filho durante chamada C++ bloqueante (peca longa)


def iniciar_batimento(enviar, intervalo_s=BATIMENTO_S, evento=None):
    """Thread daemon que chama `enviar("batimento", None)` a cada `intervalo_s`. Devolve `parar()` (set + join)."""
    ev = evento or threading.Event()

    def laco():
        try:
            while not ev.wait(intervalo_s):
                enviar("batimento", None)
        except Exception:  # canal quebrado: o pai ja cuida da queda
            pass

    th = threading.Thread(target=laco, name="obim-batimento", daemon=True)
    th.start()

    def parar():
        ev.set()
        th.join(2.0)  # não trava se `enviar` está bloqueado (pipe cheio)
    return parar


def entrada_malhas(tx, params):
    """Ponto de entrada do filho de malhas (spawn): delega para `processo_malhas.entrada`, com batimento.

    O import e lazy para o processo pai nao carregar nada pesado antes do spawn. Envios normais e batimento
    dividem uma trava (o canal nao aceita dois `send` ao mesmo tempo)."""
    from . import processo_malhas
    trava = threading.Lock()

    class _Tx:
        def send(self, m):
            with trava:
                tx.send(m)

        def __getattr__(self, n):
            return getattr(tx, n)

    t = _Tx()
    parar = iniciar_batimento(lambda a, b: t.send((a, b)), BATIMENTO_S)
    try:
        return processo_malhas.entrada(t, params)
    finally:
        parar()


def entrada_caixa(tx, params):
    """Ponto de entrada do filho da caixa substituta: delega para `processo_malhas._entrada_caixa`."""
    from . import processo_malhas
    return processo_malhas._entrada_caixa(tx, params)


def pico_memoria_mb(ident=None, atual=False):
    """Reexporta `processo_malhas.pico_memoria_mb` sem carregar o modulo antes da hora."""
    from . import processo_malhas
    return processo_malhas.pico_memoria_mb(ident, atual)


def __getattr__(nome):
    """Só `LIMITE_CAIXA_S` vem de `processo_malhas` (lazy); o resto continua AttributeError."""
    if nome == "LIMITE_CAIXA_S":
        from . import processo_malhas
        return processo_malhas.LIMITE_CAIXA_S
    raise AttributeError(nome)


def anotar_telemetria_visib(pedido: dict, resp: dict) -> dict:
    """Acrescenta `visib_motor` e `visib_threads` resolvidos no filho a respostas `ok=True`."""
    if not isinstance(resp, dict) or resp.get("ok") is not True:
        return resp
    from obim_geometria import nucleos, visib_nativo, visibilidade

    motor = "nativo" if visib_nativo.visib_nativo_ligado() else "python"
    threads_ped = pedido.get("threads") if isinstance(pedido, dict) else None
    if threads_ped is not None:
        n_trab = int(nucleos.limitar_threads(threads_ped))
    else:
        n_trab = int(visibilidade._resolver_trabalhadores_auto(0, 0))
    resp["visib_motor"] = motor
    resp["visib_threads"] = max(1, n_trab)
    return resp


def _morrer_com_o_pai():
    """Pai morto por `kill` (desenho cancelado): o ajudante nao segue calculando."""
    pai = multiprocessing.parent_process()
    if pai is not None:
        threading.Thread(target=lambda: (pai.join(), os._exit(1)), name="obim-pai", daemon=True).start()


def entrada(tx, pedido_json):
    """Executado no processo filho (spawn)."""
    _morrer_com_o_pai()
    tx.send_bytes(json.dumps({"tipo": "pronto", "pid": os.getpid(), "protocolo": PROTOCOLO}).encode("utf-8"))
    if os.environ.get("OBIM_TESTE_AUX_SEGV") == "1":
        import faulthandler
        faulthandler._sigsegv()

    try:
        pedido = json.loads(pedido_json) if isinstance(pedido_json, str) else pedido_json
        dormir = os.environ.get("OBIM_TESTE_AUX_DORMIR_S")
        if dormir:
            time.sleep(float(dormir))
        sair = os.environ.get("OBIM_TESTE_AUX_SAIR")
        if sair:
            os._exit(int(sair))
        levantar = os.environ.get("OBIM_TESTE_AUX_LEVANTAR")
        if levantar:
            raise RuntimeError(levantar)

        if pedido.get("protocolo", 1) != PROTOCOLO:
            resp = {"ok": False, "erro": {"tipo": "ProtocoloInvalido", "mensagem": f"Protocolo inválido: {pedido.get('protocolo')}", "rastro": ""}}
            tx.send_bytes(json.dumps({"tipo": "resposta", "dados": resp}).encode("utf-8"))
            return

        tx.send_bytes(json.dumps({"tipo": "fase", "fase": "aberto", "tempo": 0.0}).encode("utf-8"))
        op = pedido.get("op")
        if op == "caixas":
            from obim_geometria import caixas
            tx.send_bytes(json.dumps({"tipo": "fase", "fase": "geometria", "tempo": 0.0}).encode("utf-8"))
            resp = caixas.processar(pedido)
        elif op == "caixas_cache":
            from obim_geometria import caixas
            tx.send_bytes(json.dumps({"tipo": "fase", "fase": "geometria", "tempo": 0.0}).encode("utf-8"))
            resp = caixas.processar_cache(pedido)
        elif op in ("desenho", "desenho_lote"):
            from obim_geometria import desenho

            def fase(nome):
                tx.send_bytes(json.dumps({"tipo": "fase", "fase": nome, "tempo": 0.0}).encode("utf-8"))

            if op == "desenho_lote":
                resp = desenho.processar_lote(pedido, fase)
                if isinstance(resp, dict) and resp.get("ok") is True:
                    for ped_item, res_item in zip(pedido.get("pedidos") or (), resp.get("resultados") or ()):
                        anotar_telemetria_visib(ped_item, res_item)
            else:
                resp = anotar_telemetria_visib(pedido, desenho.processar(pedido, fase))
        elif op == "peca_visivel":
            from obim_geometria import peca_visivel

            def fase(nome):
                tx.send_bytes(json.dumps({"tipo": "fase", "fase": nome, "tempo": 0.0}).encode("utf-8"))

            resp = peca_visivel.processar(pedido, fase)
        else:
            resp = {"ok": False, "erro": {"tipo": "OperacaoDesconhecida", "mensagem": f"Operação desconhecida: {op}", "rastro": ""}}
        tx.send_bytes(json.dumps({"tipo": "resposta", "dados": resp}).encode("utf-8"))
    except Exception as e:
        resp = {"ok": False, "erro": {"tipo": type(e).__name__, "mensagem": str(e), "rastro": traceback.format_exc()}}
        try:
            tx.send_bytes(json.dumps({"tipo": "resposta", "dados": resp}).encode("utf-8"))
        except Exception:
            pass
    finally:
        try:
            tx.close()
        except Exception:
            pass
