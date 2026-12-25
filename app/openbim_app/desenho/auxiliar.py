# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cliente do processo auxiliar de geometria e desenho."""
from __future__ import annotations

import json
import logging
import multiprocessing
import os
import shutil
import stat
import tempfile
import threading
import time
from pathlib import Path

from obim_geometria.processo import PROTOCOLO, entrada

from openbim_app.desenho.reduzido import escrever_reduzido

LIMITE_PADRAO_S = 180
_TRAVA_FILHO = threading.Lock()
_logger = logging.getLogger(__name__)


def threads_padrao() -> int:
    """Padrão de threads da geometria (núcleos físicos, teto 8), sem carregar geometria no app."""
    from importlib import import_module
    pacote = import_module("obim_geometria.processo").__package__
    return import_module(".nucleos", pacote).limitar_threads(None)


class ErroAuxiliar(RuntimeError): pass
class DesenhoCancelado(ErroAuxiliar): pass
class ArquivoDivergente(ErroAuxiliar): pass
class Divergente(ArquivoDivergente): pass
class ProtocoloInvalido(ErroAuxiliar): pass


class AuxiliarCaiu(ErroAuxiliar):
    def __init__(self, codigo_saida: int, fase: str = ""):
        super().__init__(f"Processo auxiliar caiu (código {codigo_saida}, fase '{fase}')")
        self.codigo_saida, self.fase = codigo_saida, fase


class AuxiliarEstourouTempo(ErroAuxiliar):
    def __init__(self, limite_s: float, fase: str = ""):
        super().__init__(f"Processo auxiliar estourou o tempo de {limite_s} s (fase '{fase}')")
        self.limite_s, self.fase = limite_s, fase


class FalhaNoAuxiliar(ErroAuxiliar):
    def __init__(self, tipo: str, mensagem: str, rastro: str):
        super().__init__(f"{tipo}: {mensagem}")
        self.tipo, self.mensagem, self.rastro = tipo, mensagem, rastro


class Preparado:
    def __init__(self, pedido: dict, pasta: Path, copia_s: float = 0.0):
        self.pedido, self.pasta = pedido, Path(pasta)
        self.copia_s = float(copia_s)

    def fechar(self):
        if not self.pasta.exists():
            return
        for tentativa in range(3):
            try:
                shutil.rmtree(self.pasta)
                return
            except OSError as e:
                if tentativa < 2:
                    time.sleep(0.2)
                else:
                    _logger.warning("Falha ao apagar pasta temporária %s: %s", self.pasta, e)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.fechar()


def _limpar_pastas_antigas():
    try:
        limite = time.time() - 86400
        temp_dir = Path(tempfile.gettempdir())
        for p in temp_dir.glob("obim-desenho-*"):
            try:
                if p.is_dir() and p.stat().st_mtime < limite:
                    shutil.rmtree(p, ignore_errors=True)
            except OSError:
                pass
    except Exception:
        pass


def preparar(
    ifc,
    pedido: dict,
    *,
    caminho_ifc: str | Path | None = None,
    assinatura: tuple[int, int] | list[int] | None = None,
) -> Preparado:
    if caminho_ifc is not None and assinatura is not None:
        try:
            c = Path(caminho_ifc).resolve() if caminho_ifc else None
        except (OSError, RuntimeError, ValueError, TypeError):
            c = None
        if c is not None:
            _limpar_pastas_antigas()
            p = dict(pedido)
            p.setdefault("protocolo", PROTOCOLO)
            p.setdefault("threads", threads_padrao())
            p["arquivo"] = str(c)
            p["assinatura"] = [int(assinatura[0]), int(assinatura[1])]
            pasta = Path(tempfile.mkdtemp(prefix="obim-desenho-", dir=tempfile.gettempdir())).resolve()
            return Preparado(p, pasta, copia_s=0.0)

    if caminho_ifc is not None:
        try:
            c = Path(caminho_ifc).resolve()
            st = os.stat(c)
        except (OSError, RuntimeError, ValueError, TypeError):
            c = None
            st = None
        if c is not None and st is not None and stat.S_ISREG(st.st_mode):
            _limpar_pastas_antigas()
            p = dict(pedido)
            p.setdefault("protocolo", PROTOCOLO)
            p.setdefault("threads", threads_padrao())
            p["arquivo"] = str(c)
            p["assinatura"] = [int(st.st_size), int(st.st_mtime_ns)]
            pasta = Path(tempfile.mkdtemp(prefix="obim-desenho-", dir=tempfile.gettempdir())).resolve()
            return Preparado(p, pasta, copia_s=0.0)

    _limpar_pastas_antigas()
    p = dict(pedido)
    p.pop("assinatura", None)
    p.setdefault("protocolo", PROTOCOLO)
    p.setdefault("threads", threads_padrao())
    pasta = Path(tempfile.mkdtemp(prefix="obim-desenho-", dir=tempfile.gettempdir())).resolve()
    arquivo = (pasta / "modelo.ifc").resolve()
    t0 = time.perf_counter()
    try:
        vista = p["vista"]
        anotacao_id = ifc.by_guid(vista["guid"]).id()
        ids = [int(e[0]) for e in p.get("elementos", p.get("pecas_vista"))]
        if not ids:
            raise ValueError("pedido sem elementos para o IFC reduzido")
        escrever_reduzido(ifc, ids, anotacao_id, str(arquivo))
    except Exception:
        try:
            arquivo.unlink()
        except OSError:
            pass
        try:
            ifc.write(str(arquivo))
        except BaseException:
            shutil.rmtree(pasta, ignore_errors=True)
            raise
    copia_s = time.perf_counter() - t0
    p["arquivo"] = str(arquivo)
    return Preparado(p, pasta, copia_s)


def _tratar_resposta(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ProtocoloInvalido(f"Resposta inválida do processo auxiliar: esperava dict, obteve {type(raw).__name__}")
    if raw.get("ok") or raw.get("elegivel") is False:
        return raw
    erro = raw.get("erro", {})
    tipo, msg, rastro = erro.get("tipo", "RuntimeError"), erro.get("mensagem", ""), erro.get("rastro", "")
    if tipo == "Divergente":
        raise Divergente(msg)
    if tipo == "ArquivoDivergente":
        raise ArquivoDivergente(msg)
    if tipo == "ProtocoloInvalido":
        raise ProtocoloInvalido(msg)
    raise FalhaNoAuxiliar(tipo, msg, rastro)


def _matar_filho(proc):
    if proc.is_alive():
        try:
            proc.kill()
        except OSError:
            pass
        proc.join(timeout=5.0)
        if proc.is_alive():
            _logger.warning("Processo auxiliar (PID %s) não encerrou após kill e join(5)", getattr(proc, "pid", None))
    else:
        proc.join(timeout=5.0)


def _acrescentar_tempos(resposta: dict, preparado: Preparado, auxiliar_s: float) -> dict:
    tempos = resposta.get("tempos")
    if isinstance(tempos, dict):
        tempos["copia_s"] = preparado.copia_s
        tempos["auxiliar_s"] = float(auxiliar_s)
    return resposta


def executar(preparado: Preparado, *, limite_s: float = LIMITE_PADRAO_S, cancelar: threading.Event | None = None, executor=None, previa=None, filho=None, fila=True) -> dict:
    """Executa pedido no processo auxiliar; com `filho` persistente, entrega a `previa` por arquivo enquanto ele trabalha."""
    if preparado.pedido.get("protocolo") != PROTOCOLO:
        raise ProtocoloInvalido(f"Protocolo inválido: {preparado.pedido.get('protocolo')}")
    if executor is not None:
        if cancelar is not None and cancelar.is_set():
            raise DesenhoCancelado("Operação cancelada antes de iniciar")
        t0 = time.perf_counter()
        resposta = _tratar_resposta(executor(preparado.pedido))
        return _acrescentar_tempos(resposta, preparado, time.perf_counter() - t0)

    if filho is not None:
        from openbim_app.desenho.filho import FilhoIndisponivel

        parar, vigia = threading.Event(), None
        if callable(previa) and preparado.pedido.get("componentes"):
            previa_caminho = preparado.pasta / "previa.svg"
            preparado.pedido["previa_arquivo"] = str(previa_caminho)
            vigia = threading.Thread(
                target=_vigiar_previa, args=(previa_caminho, previa, parar), daemon=True
            )
            vigia.start()
        t0 = time.perf_counter()
        try:
            resposta = filho.executar(preparado.pedido, cancelar=cancelar, limite_s=limite_s)
            return _acrescentar_tempos(resposta, preparado, time.perf_counter() - t0)
        except FilhoIndisponivel:
            parar.set()
            if vigia is not None:
                vigia.join(timeout=5.0)
                vigia = None
            try:
                (preparado.pasta / "previa.svg").unlink()
            except OSError:
                pass
            preparado.pedido.pop("previa_arquivo", None)
            previa = None
        finally:
            parar.set()
            if vigia is not None:
                vigia.join(timeout=5.0)

    if not fila:  # pedido curto feito com o modelo em leitura: nao espera o desenho de ninguem
        t0 = time.perf_counter()
        return _acrescentar_tempos(_executar_filho(preparado, limite_s, cancelar), preparado, time.perf_counter() - t0)

    while not _TRAVA_FILHO.acquire(timeout=0.05):
        if cancelar is not None and cancelar.is_set():
            raise DesenhoCancelado("Operação cancelada na fila de espera")
    try:
        if cancelar is not None and cancelar.is_set():
            raise DesenhoCancelado("Operação cancelada antes de iniciar")
        previa_caminho = None
        if callable(previa) and preparado.pedido.get("componentes"):
            previa_caminho = preparado.pasta / "previa.svg"
            preparado.pedido["previa_arquivo"] = str(previa_caminho)
        t0 = time.perf_counter()
        resposta = _executar_filho(preparado, limite_s, cancelar, previa, previa_caminho)
        return _acrescentar_tempos(resposta, preparado, time.perf_counter() - t0)
    finally:
        _TRAVA_FILHO.release()


def _vigiar_previa(caminho: Path, previa, parar: threading.Event) -> None:
    """Le o arquivo de previa enquanto o filho trabalha e entrega o texto UMA vez."""
    while not parar.is_set():
        try:
            texto = caminho.read_text(encoding="utf-8")
        except OSError:
            texto = None
        if texto is not None:
            if parar.is_set():
                return
            try:
                previa(texto)
            except Exception:
                pass
            return
        parar.wait(0.05)


def _executar_filho(
    preparado: Preparado,
    limite_s: float,
    cancelar: threading.Event | None,
    previa=None,
    previa_caminho: Path | None = None,
) -> dict:
    ctx = multiprocessing.get_context("spawn")
    rx, tx = ctx.Pipe(duplex=False)
    proc = None
    t_inicio, fase_atual, resposta_raw = time.monotonic(), "", None
    saiu_sem_resposta = False
    previa_entregue = False
    prox_previa = 0.0

    try:
        proc = ctx.Process(target=entrada, args=(tx, json.dumps(preparado.pedido)), daemon=True)
        proc.start()
        tx.close()

        while True:
            if cancelar is not None and cancelar.is_set():
                raise DesenhoCancelado("Operação cancelada")
            decorrido = time.monotonic() - t_inicio
            if decorrido > limite_s:
                raise AuxiliarEstourouTempo(limite_s, fase_atual)
            if previa_caminho is not None and not previa_entregue:
                agora = time.monotonic()
                if agora >= prox_previa:
                    prox_previa = agora + 0.1
                    try:
                        texto = previa_caminho.read_text(encoding="utf-8")
                    except OSError:
                        texto = None
                    if texto is not None:
                        previa_entregue = True
                        try:
                            previa(texto)
                        except Exception:
                            pass
            espera = min(0.05, max(0.001, limite_s - decorrido))
            if rx.poll(espera):
                try:
                    raw_bytes = rx.recv_bytes()
                except (EOFError, OSError):
                    saiu_sem_resposta = True
                    break
                try:
                    msg = json.loads(raw_bytes.decode("utf-8"))
                except Exception as e:
                    raise ProtocoloInvalido(f"Mensagem do processo auxiliar não é JSON: {e}")
                if not isinstance(msg, dict):
                    raise ProtocoloInvalido(f"Mensagem do processo auxiliar não é um dicionário: {type(msg).__name__}")
                tipo = msg.get("tipo")
                if tipo == "fase":
                    fase_atual = msg.get("fase", fase_atual)
                elif tipo == "resposta":
                    resposta_raw = msg.get("dados")
                    break
            elif not proc.is_alive():
                saiu_sem_resposta = True
                while rx.poll(0.01):
                    try:
                        raw_bytes = rx.recv_bytes()
                    except (EOFError, OSError):
                        break
                    try:
                        msg = json.loads(raw_bytes.decode("utf-8"))
                    except Exception as e:
                        raise ProtocoloInvalido(f"Mensagem do processo auxiliar não é JSON: {e}")
                    if not isinstance(msg, dict):
                        raise ProtocoloInvalido(f"Mensagem do processo auxiliar não é um dicionário: {type(msg).__name__}")
                    if msg.get("tipo") == "resposta":
                        resposta_raw = msg.get("dados")
                        saiu_sem_resposta = False
                        break
                    elif msg.get("tipo") == "fase":
                        fase_atual = msg.get("fase", fase_atual)
                break

        if saiu_sem_resposta:
            proc.join(timeout=5.0)
    finally:
        for c in (rx, tx):
            try:
                c.close()
            except Exception:
                pass
        if proc is not None:
            _matar_filho(proc)

    if resposta_raw is not None:
        return _tratar_resposta(resposta_raw)
    codigo = proc.exitcode
    raise AuxiliarCaiu(0 if codigo == 0 else (codigo or 1), fase_atual)
