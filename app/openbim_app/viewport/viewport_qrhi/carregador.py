# SPDX-License-Identifier: AGPL-3.0-or-later
"""Carregador de malhas do IFC. Python puro, sem Qt.

Quem abre o IFC e gera
os triângulos (o iterador do IfcOpenShell, um iterador por bloco) é um processo filho (`processo_malhas.py`,
em `obim_geometria`); a thread interna só lê as mensagens, vigia o filho e entrega `LoteMalha` (só numpy) por uma fila limitada.
Durante a carga o pai não abre o arquivo (`manter_arquivo=True` abre depois que o filho terminou).
"""
from __future__ import annotations

import inspect
import logging
import multiprocessing
import os
import queue
import re
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from . import cache_malhas, foto_arquivo
from .foto_arquivo import cancelar_com
from ..formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha

log = logging.getLogger("openbim.viewport")
MAX_BYTES_LOTE = 8 * 1024 * 1024
CINZA = (204, 204, 204, 255)
ORANGE = (255, 140, 0, 255)  # caixa substituta (D4)
FATIA_S = 0.05
TETO_FATOR = 6  # teto absoluto por peça = TETO_FATOR * limite(), sem mensagem real (o batimento não conta)
G_CRESCIMENTO_MB = 1000  # crescimento da memória do filho dentro de um bloco que pede o reinício (mesma unidade de pico_memoria_mb)
MOTIVO_SEM_GEOMETRIA = "o conversor não achou geometria nesta peça"
MOTIVO_CORTE = "esta carga já tinha peças lentas demais; a peça foi mostrada como caixa sem tentar de novo"
_MOTIVOS_CACHE_OK = frozenset({MOTIVO_SEM_GEOMETRIA, "o conversor não devolveu geometria para esta peça"})


@dataclass(frozen=True)
class ResumoCarga:
    estado: str  # "concluido" | "cancelado" | "erro"
    erro: str | None
    produtos_total: int = 0
    produtos_com_malha: int = 0
    triangulos: int = 0
    vertices: int = 0
    lotes: int = 0
    sem_malha: list = field(default_factory=list)  # (id_step, guid, classe, motivo)
    tempos: dict = field(default_factory=dict)  # abrir_s, listar_s, geometria_s, total_s
    threads: int = 1
    tamanho_bloco: int = 0
    mensagens: list = field(default_factory=list)
    pico_filho_mb: float = 0.0  # maior pico de memória entre os processos filhos (informado por eles)
    simplificadas: list = field(default_factory=list)  # (id_step, guid, classe, nome, motivo, segundos): viraram caixa
    filhos: int = 0  # filhos de conversão criados nesta abertura (o reinício planejado cria um a mais)
    reinicios: list = field(default_factory=list)  # bloco global (contando os `convertendo` de todos os filhos) de cada reinício feito
    blocos: list = field(default_factory=list)  # só modo normal: por bloco {bloco, filho, base_mb, max_mb, fim_mb, atraso_armar_s, armado, falhas_leitura, max_silencio_s, primeira_mb, tarde, pos_emitir_mb}
    registro_reinicio: list = field(default_factory=list)  # por reinício feito {bloco, fonte "vigia"|"gancho", base_mb, decisao_mb, atraso_armar_s, decisao_tarde, max_silencio_s}
    pico_filhos_mb: list = field(default_factory=list)  # pico de memória de cada filho, na ordem em que nasceram (o morto entra com o pico lido antes do kill; None = sem leitura)
    cache_hit: bool = False


class _Cancelado(Exception):
    pass


def _unitarias(n):
    c = np.linalg.norm(n, axis=1, keepdims=True)
    return np.where(c > 1e-12, n / np.where(c > 1e-12, c, 1.0), np.array([0.0, 0.0, 1.0]))


def produto_para_numpy(geo, paleta):
    """Geometria do iterador -> (pos float64 (n,3), normal float32 (n,3), cor uint8 (n,4), indices uint32 (3m,)) ou None."""
    # vetores prontos do IfcOpenShell (int32 e float64) em vez de tuplas; ~17x mais rápido.
    faces = np.frombuffer(geo.faces_buffer, dtype=np.int32).astype(np.int64).reshape(-1, 3)
    if len(faces) == 0:
        return None
    pos = np.frombuffer(geo.verts_buffer, dtype=np.float64).reshape(-1, 3).copy()  # cópia: não depende do buffer do iterador
    normais = np.frombuffer(geo.normals_buffer, dtype=np.float64).reshape(-1, 3)
    mids = np.frombuffer(geo.material_ids_buffer, dtype=np.int32).astype(np.int64)
    k = len(paleta) - 1  # última linha = cinza
    tm = np.where((mids < 0) | (mids >= k), k, mids) if len(mids) == len(faces) else np.full(len(faces), k)
    if len(normais) != len(pos):  # sem normais: normal de cada face, vértices separados
        tri = pos[faces]
        nf = _unitarias(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]))
        return (tri.reshape(-1, 3), np.repeat(nf, 3, axis=0).astype(np.float32),
                paleta[np.repeat(tm, 3)], np.arange(3 * len(faces), dtype=np.uint32))
    normais = _unitarias(normais).astype(np.float32)
    if np.all(tm == tm[0]):
        return pos, normais, np.tile(paleta[tm[0]], (len(pos), 1)), faces.ravel().astype(np.uint32)
    p = len(paleta)  # vértice usado por cores diferentes é duplicado
    chave = (faces * p + tm[:, None]).ravel()
    uniq, inv = np.unique(chave, return_inverse=True)
    orig = uniq // p
    return pos[orig], normais[orig], paleta[uniq % p], inv.astype(np.uint32)


def paleta_da_peca(geo):
    linhas = []
    for m in geo.materials:
        try:
            d = m.diffuse
            alfa = 1.0 - float(m.transparency) if m.has_transparency() else 1.0
            rgba = [d.r(), d.g(), d.b(), alfa]
        except Exception:
            linhas.append(CINZA)
            continue
        linhas.append(tuple(int(x) for x in np.clip(np.rint(np.array(rgba) * 255.0), 0, 255)))
    linhas.append(CINZA)
    return np.array(linhas, dtype=np.uint8).reshape(-1, 4)


def montar_lote(indice, prods, desl, feitos, total):
    """prods: lista de (id_step, guid, pos64, normal, cor, indices) em ordem de id."""
    nv = sum(len(p[2]) for p in prods)
    verts = np.empty(nv, dtype=DTYPE_VERTICE)
    objs = np.empty(len(prods), dtype=DTYPE_OBJETO)
    partes_idx = []
    iv = ii = 0
    for j, (idp, guid, pos, nor, cor, idx) in enumerate(prods):
        n = len(pos)
        p32 = (pos - desl).astype(np.float32)  # subtrai em float64, depois converte
        verts["pos"][iv:iv + n] = p32
        verts["normal"][iv:iv + n] = nor
        verts["cor"][iv:iv + n] = cor
        partes_idx.append((idx + np.uint32(iv)).astype(np.uint32))
        objs[j] = (idp, guid.encode("ascii"), ii, len(idx), iv, n, p32.min(axis=0), p32.max(axis=0))
        iv, ii = iv + n, ii + len(idx)
    indices = np.concatenate(partes_idx).astype(np.uint32)
    for a in (verts, indices, objs):
        a.flags.writeable = False
    return LoteMalha(indice, verts, indices, objs, desl, feitos, total)


class VigiaProgresso:
    """Prazo por progresso: estoura se passar `limite_s` desde a criação ou do último `progresso()`. None desliga."""

    def __init__(self, limite_s, agora=time.perf_counter):
        self.limite_s, self._agora = limite_s, agora
        self._ultimo = agora()

    def progresso(self):
        self._ultimo = self._agora()

    def estourou(self) -> bool:
        return self.limite_s is not None and self._agora() - self._ultimo >= self.limite_s


_AUTO = object()


def _limites_adaptativos(caminho: str) -> tuple[int, int]:
    """(tamanho_bloco, teto_threads) conforme tamanho do IFC; erro de leitura cai no padrao."""
    try:
        mb = os.path.getsize(caminho) / (1024 * 1024)
    except OSError:
        mb = 0.0
    if mb >= 150.0:
        return 32, 2
    if mb >= 50.0:
        return 64, 4
    return 250, 8


class CarregadorMalhas:
    # a híbrida tenta a biblioteca rápida e cai na "opencascade" nos recortes de abertura.
    # Curiosidade: has_geometry_library() responde falso para esse nome, mas o iterador o aceita.
    def __init__(self, caminho, threads=None, tamanho_bloco=_AUTO, fila_max=4,
                 excluir=("IfcFeatureElementSubtraction", "IfcSpace", "IfcAnnotation", "IfcGrid"),
                 biblioteca="hybrid-cgal-simple-opencascade", max_bytes_lote=MAX_BYTES_LOTE, manter_arquivo=False,
                 limite_peca_s=20.0, limite_abrir_s=600.0, max_pecas_condenadas=20, max_espera_s=120.0, usar_cache=True):
        self.caminho = str(caminho)
        self.biblioteca = str(biblioteca)
        self.max_bytes_lote = int(max_bytes_lote)
        self.manter_arquivo = bool(manter_arquivo)
        self.usar_cache = bool(usar_cache)  # False: cópia temporária, que não vai ao cache 3D
        self.limite_peca_s = None if limite_peca_s is None else float(limite_peca_s)  # None desliga
        self.limite_abrir_s = None if limite_abrir_s is None else float(limite_abrir_s)
        # orçamento da carga (peças mostradas como caixa por lentidão ou queda; segundos gastos em esperas)
        self.max_pecas_condenadas = int(max_pecas_condenadas)
        self.max_espera_s = float(max_espera_s)
        bloco_auto, teto_threads = _limites_adaptativos(self.caminho)
        # teto adaptativo de fios por padrão (cada fio a mais custa ~70 MB no filho e quase não ganha tempo)
        self.threads = int(threads) if threads else max(1, min(teto_threads, (os.cpu_count() or 2) - 1))
        self.tamanho_bloco = bloco_auto if (tamanho_bloco is _AUTO or tamanho_bloco is None) else int(tamanho_bloco)
        self.excluir = tuple(excluir)
        self._fila = queue.Queue(maxsize=max(1, int(fila_max)))
        self._cancelar = threading.Event()
        self._pronto = threading.Event()  # resumo montado
        self._resumo = None
        self._entregue = False
        self._lock = threading.Lock()
        self._thread = None
        self._arquivo = None
        self._lotes_produzidos = 0
        self._descartados = 0
        self._fase = None  # última fase informada pelo filho
        self._produtos = {}  # id_step -> (guid, classe, nome, família), de `inicio`
        self._conv = 0  # mensagens "convertendo" do filho atual (qual bloco está em curso)
        self._feitos = set()  # ids avisados em `feitos` pelo filho atual
        self._atual = None  # peça em conversão no modo uma peça por vez
        self._pedido = None  # bloco global em que o filho atual deve ser reiniciado (None = nenhum pedido)
        self._filho = None  # processo filho atual (o vigia de memória lê a memória dele)
        self._reg = None  # registro do bloco em curso
        self._decisao = None  # registro do reinício pedido pelo vigia ou pelo gancho
        self._maior_gap = 0.0  # maior silêncio entre duas mensagens do filho atual
        self._falhas = 0  # leituras de memória que falharam neste filho
        self._base_mb = None  # memória do filho no início do bloco em curso (None = vigia desarmado)
        self._prox_vigia = 0.0
        self._isolado = False  # o filho atual está em modo isolado (o reinício planejado só vale no modo normal)
        self._bloco_ids = None

    _sig = inspect.signature(__init__)
    __init__.__signature__ = _sig.replace(parameters=[
        p.replace(default=250) if p.name == "tamanho_bloco" else p
        for p in _sig.parameters.values()
    ])
    del _sig

    # ---- interface pública ----
    @property
    def arquivo(self):
        return self._arquivo

    @property
    def lotes_produzidos(self):
        return self._lotes_produzidos

    @property
    def fase(self) -> str | None:
        """Última fase informada pelo processo filho; "dificeis" enquanto um filho insiste nas peças adiadas."""
        return "dificeis" if self._isolado else self._fase

    def produtos(self) -> dict[str, tuple[str, str]]:
        """Cópia `guid -> (classe, nome)` das peças descobertas em `inicio` (vazio antes)."""
        return {g: (c, n) for g, c, n, _f in self._produtos.values()}

    def iniciar(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._trabalhar, name="carregador-malhas", daemon=True)
        self._thread.start()

    def cancelar(self):
        self._cancelar.set()

    def aguardar(self, timeout=None):
        if self._thread is None:
            return True
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def obter(self, timeout=0.0):
        fim = time.perf_counter() + (timeout or 0.0)
        while True:
            if self._cancelar.is_set():  # depois de cancelar() só o resumo sai
                self._esvaziar()
                if self._pronto.wait(max(0.0, fim - time.perf_counter())):
                    return self._entregar_resumo()
                return None
            restante = fim - time.perf_counter()
            try:  # nunca `timeout=None` (esperaria para sempre): sem tempo sobrando, só olha a fila
                return self._fila.get(timeout=min(FATIA_S, restante)) if restante > 0 else self._fila.get_nowait()
            except queue.Empty:
                pass
            if self._pronto.is_set() and self._fila.empty():
                return self._entregar_resumo()
            if time.perf_counter() >= fim:
                return None

    # ---- internos ----
    def _esvaziar(self):
        try:
            while True:
                self._fila.get_nowait()
                self._descartados += 1
        except queue.Empty:
            pass

    def _entregar_resumo(self):
        with self._lock:
            if self._entregue:
                return None
            self._entregue = True
            r = self._resumo
            if self._descartados and r.estado == "concluido":  # cancelar() jogou lotes fora: não é "concluido"
                r = replace(r, estado="cancelado",
                            mensagens=r.mensagens + [f"{self._descartados} lote(s) descartado(s) pelo cancelamento"])
            return r

    def _checar(self):
        if self._cancelar.is_set():
            raise _Cancelado()

    def _colocar(self, lote):
        while True:
            self._checar()
            try:
                self._fila.put(lote, timeout=FATIA_S)
                return
            except queue.Full:
                pass

    def _resetar_para_miss(self, est):
        self._produtos = {}
        self._fase = None
        self._lotes_produzidos = 0
        est["produtos_total"] = 0
        est["sem"] = []
        est["resolvidos"] = set()
        est["desl"] = None
        est["lotes"] = 0
        est["ids"] = set()
        est["tri"] = 0
        est["vert"] = 0

    def _tentar_ler_cache(self, est, pasta_cache, chave) -> bool:
        t_geo = time.perf_counter()
        emitidos = 0

        def ao_meta(meta, desl):
            self._produtos = {
                int(i): (g, c, n, None) for i, g, c, n in meta["produtos"]
            }
            est["produtos_total"] = meta["produtos_total"]
            est["sem"] = [tuple(s) for s in meta["sem_malha"]]
            est["resolvidos"].update(d[0] for d in est["sem"])
            est["desl"] = desl
            self._fase = "convertendo"

        def ao_lote(lote):
            nonlocal emitidos
            self._contar_lote(est, lote)
            self._colocar(lote)
            emitidos += 1

        try:
            ok = cache_malhas.ler_cache_streaming(
                pasta_cache,
                chave,
                ao_metadados=ao_meta,
                ao_lote=ao_lote,
                cancelar=self._checar,
            )
        except _Cancelado:
            raise
        except Exception as exc:
            log.warning("Cache 3D inválido ou ilegível (%s): caindo para conversão", exc)
            if emitidos == 0:
                self._resetar_para_miss(est)
                return False
            raise
        if not ok:
            self._resetar_para_miss(est)
            return False
        est["t"]["geometria_s"] = time.perf_counter() - t_geo
        return True

    def _finalizar_cache(self, est, trocou, verificou_foto):
        escritor = est.get("escritor")
        if escritor is None:
            return
        try:
            pode = (
                est["estado"] == "concluido"
                and not self._cancelar.is_set()
                and self._descartados == 0
                and est["erro"] is None
                and not est["simp"]
                and len(est["resolvidos"]) == est["produtos_total"]
                and len(self._produtos) == est["produtos_total"]
                and all(m in _MOTIVOS_CACHE_OK for _i, _g, _c, m in est["sem"])
                and escritor.lotes_gravados == est["lotes"]
            )
            if pode:
                mudou = trocou if verificou_foto else foto_arquivo.mudou(self.caminho, est["foto"], com_soma=True)
                if mudou is None and not self._cancelar.is_set() and self._descartados == 0:
                    escritor.finalizar(
                        deslocamento=est["desl"],
                        produtos_total=est["produtos_total"],
                        produtos=self._produtos,
                        sem_malha=est["sem"],
                        triangulos=est["tri"],
                        vertices=est["vert"],
                        produtos_com_malha=len(est["ids"]),
                        cancelado=lambda: self._cancelar.is_set() or self._descartados > 0,
                    )
                    return
        except _Cancelado:
            est["estado"] = "cancelado"
        except Exception as exc:
            log.warning("Falha ao finalizar cache 3D em disco: %s", exc)
        escritor.abortar()

    def _trabalhar(self):
        """Thread leitora e vigia: cria o filho (processo_malhas), lê as mensagens e alimenta a fila."""
        t0 = time.perf_counter()
        est = {"estado": "erro", "erro": None, "produtos_total": 0, "ids": set(), "tri": 0, "vert": 0,
               "lotes": 0, "sem": [], "t": {"abrir_s": 0.0, "listar_s": 0.0, "geometria_s": 0.0}, "msgs": [],
               "pico_filho": 0.0, "foto": None, "resolvidos": set(), "simp": [], "desl": None, "acusadas": 0, "espera": 0.0,
               "filhos": 0, "reinicios": [], "conv_global": 0, "alvos": _alvos_reinicio_teste(),
               "blocos": [], "reg_reinicio": [], "picos": [], "escritor": None}
        cache_hit = False
        try:
            cancelar_com(self._checar)
            usar_cache = self.usar_cache and cache_malhas.cache_ativo()
            est["foto"] = foto_arquivo.tirar(self.caminho, com_soma=usar_cache or self.manter_arquivo)
            pasta_cache = chave = None
            if usar_cache and est["foto"] and est["foto"].get("soma"):
                pasta_cache = cache_malhas.pasta_malhas3d()
                chave = cache_malhas.chave_cache(
                    est["foto"],
                    excluir=self.excluir,
                    biblioteca=self.biblioteca,
                    max_bytes_lote=self.max_bytes_lote,
                    versao_ifc=_versao_ifcopenshell(),
                )
                cache_hit = self._tentar_ler_cache(est, pasta_cache, chave)
            if not cache_hit:
                if pasta_cache is not None and chave is not None:
                    try:
                        est["escritor"] = cache_malhas.EscritorCacheMalhas(pasta_cache, chave)
                    except Exception as exc:
                        log.warning("Não foi possível iniciar o cache 3D em disco: %s", exc)
                        est["escritor"] = None
                self._ler(est)
            est["estado"] = "concluido"
        except _Cancelado:
            est["estado"] = "cancelado"
        except BaseException as e:  # nenhuma exceção escapa da thread
            est["estado"], est["erro"] = "erro", f"{type(e).__name__}: {str(e) or 'erro desconhecido'}"
        try:
            est["t"]["total_s"] = time.perf_counter() - t0
            trocou = None
            verificou_foto = False
            if est["estado"] == "concluido" and self.manter_arquivo:  # só depois que o filho terminou (picos não se somam)
                try:
                    import ifcopenshell
                    trocou = foto_arquivo.mudou(self.caminho, est["foto"], com_soma=True)
                    verificou_foto = True
                    if trocou:
                        raise RuntimeError(trocou)
                    self._arquivo = ifcopenshell.open(self.caminho)
                except _Cancelado:
                    est["estado"] = "cancelado"
                except Exception as e:
                    est["msgs"].append(f"não foi possível manter o arquivo aberto: {e}")
            self._finalizar_cache(est, trocou if verificou_foto else None, verificou_foto)
            self._resumo = ResumoCarga(
                est["estado"], est["erro"], est["produtos_total"], len(est["ids"]), est["tri"], est["vert"],
                est["lotes"], est["sem"], est["t"], self.threads, self.tamanho_bloco, est["msgs"] + self._linhas_resumo(est["simp"]),
                est["pico_filho"], est["simp"], est["filhos"], est["reinicios"], est["blocos"], est["reg_reinicio"], est["picos"],
                cache_hit=cache_hit)
        finally:  # o resumo existe ou não, quem espera nunca fica preso
            if est["escritor"] is not None:
                est["escritor"].abortar()
                est["escritor"] = None
            self._pronto.set()

    def _linhas_resumo(self, simp):
        cortadas = sum(1 for s in simp if s[4] == MOTIVO_CORTE)
        por_limite = sum(1 for s in simp if "limite" in s[4])
        linhas = []
        if por_limite:
            lim = f"{self.limite_peca_s:g}" if self.limite_peca_s is not None else "o limite"
            linhas.append(f"{por_limite} peça(s) foram mostradas como caixa porque passaram de {lim} s")
        if len(simp) - por_limite - cortadas:
            linhas.append(f"{len(simp) - por_limite - cortadas} peça(s) foram mostradas como caixa porque o conversor caiu nelas")
        if cortadas:
            linhas.append(f"{cortadas} peça(s) foram mostradas como caixa de uma vez porque esta carga já tinha peças lentas demais")
        return linhas

    # ---- leitura e vigia dos filhos (D3 e D4) ----
    def _ler(self, est):
        """Fase rápida (blocos, várias threads). Peça lenta ou queda do filho no bloco: se o orçamento da carga estourou, as
        pendentes viram caixa de uma vez; senão elas viram um grupo adiado (as irmãs de peça-base ficam em espera) e o resto
        segue no modo normal. Depois, um grupo por vez: modo isolado (1 thread, UM iterador para as pendentes) e, se ele também
        parar, o modo uma peça por vez (um iterador por peça; o filho avisa qual está em conversão). A peça em conversão quando
        esse filho para ou cai é a acusada: ela já estava sozinha no iterador, é a confirmação. Nada supõe a ordem de entrega
        do iterador. A acusada e toda peça ainda pendente do arquivo com o mesmo item mapeado viram caixa. Orçamento (acusadas
        confirmadas ou segundos de espera): conferido em toda falha do modo normal e, nos outros modos, só depois da 1ª acusada.
        Acabados os grupos, o que sobrou em espera volta ao modo normal, com a mesma regra.
        Mais de 20 falhas seguidas sem peça nova resolvida (adiar conta como progresso): as pendentes viram caixa."""
        iso, modo, primeiro, seguidos, antes = set(), "normal", True, 0, 0
        grupos, espera = [], set()
        while True:
            if primeiro:
                ids, isolado = None, False
            else:
                iso -= est["resolvidos"]
                if iso:
                    ids, isolado = sorted(iso), True
                else:
                    fora = espera.union(*grupos)
                    ids, isolado = [i for i in sorted(self._produtos) if i not in est["resolvidos"] and i not in fora], False
                    if ids:
                        modo = "normal"
                    elif grupos:
                        iso, modo = grupos.pop(0), "iso"
                        continue
                    elif espera:
                        espera = set()
                        continue
                    else:
                        return
            falha = self._rodar(est, ids, isolado, isolado and modo == "peca")
            primeiro = False
            if falha is not None and falha["motivo"] == "reinicio":
                # morte planejada: não é limite nem queda; não mexe em espera, seguidos, acusadas nem iso. O próximo
                # filho nasce (estritamente depois da saída deste) com os ids não resolvidos e o mesmo `desl`.
                est["reinicios"].append(falha["bloco_global"])
                for k in ("decisao_s", "morte_s", "perdido_s"):
                    est["t"][k] = est["t"].get(k, 0.0) + falha[k]
                est["reg_reinicio"].append({"bloco": falha["bloco_global"], **self._decisao, "decisao_tarde": falha["decisao_tarde"],
                                            "max_silencio_s": falha["max_silencio_s"]})
                est["msgs"].append(f"reinício planejado do filho no bloco {falha['bloco_global']}: "
                                   f"{falha['perdido_s']:.1f} s do filho antigo perdidos")
                antes = len(est["resolvidos"])
                continue
            progresso, antes = len(est["resolvidos"]) > antes, len(est["resolvidos"])
            if falha is None:
                for i in (ids or []):  # rede de segurança da regra de ouro: o filho terminou e não entregou
                    if i not in est["resolvidos"]:
                        g, c, _n, _f = self._produtos[i]
                        est["sem"].append((i, g, c, "o conversor não devolveu a peça"))
                        est["resolvidos"].add(i)
                seguidos, antes = 0, len(est["resolvidos"])
                continue
            seguidos = 0 if progresso or not isolado else seguidos + 1
            est["espera"] += falha["seg"]
            pend = [i for i in falha["bloco"] if i not in est["resolvidos"]]
            if not pend:  # o filho caiu depois de entregar tudo: nada a isolar
                continue
            if seguidos > 20:  # sem progresso: corta o bloco em vez de terminar em erro
                self._caixas(est, [(i, MOTIVO_CORTE, 0.0) for i in pend])
                seguidos, antes = 0, len(est["resolvidos"])
                continue
            if (not isolado or est["acusadas"] >= 1) and self._estourou(est):  # antes de acusar esta peça
                self._caixas(est, [(i, MOTIVO_CORTE, 0.0) for i in pend])
                seguidos, antes = 0, len(est["resolvidos"])
                continue
            if not isolado:
                # várias threads: não dá para saber qual peça travou; o bloco fica para o fim
                fams = {self._produtos[i][3] for i in pend} - {None}
                fora = set(pend).union(*grupos)
                espera.update(i for i, p in self._produtos.items()
                              if p[3] in fams and i not in fora and i not in est["resolvidos"])
                grupos.append(set(pend))
                log.warning("Grupo de %d peça(s) adiado para o fim; %d irmã(s) em espera", len(pend), len(espera))
                continue
            if modo != "peca":
                modo = "peca"  # um iterador para várias peças: também não dá para saber; agora uma peça por iterador
                continue
            culpada = falha["atual"]
            if culpada not in pend:  # não dá para dizer qual peça travou (ou ela já foi resolvida): nova rodada
                continue
            est["acusadas"] += 1
            fam = self._produtos[culpada][3]
            irmas = [i for i in sorted(self._produtos) if i != culpada and i not in est["resolvidos"]
                     and fam is not None and self._produtos[i][3] == fam]  # o arquivo inteiro, não só o bloco
            lim = (f"passou do limite de {self.limite_peca_s:g} s" if falha["motivo"] == "limite"
                   else "o conversor caiu nesta peça" + _texto_saida(falha.get("codigo")))
            lote = [(culpada, lim, falha["seg"])] + [
                (i, "mesma peça-base de uma que passou do limite" if falha["motivo"] == "limite"
                 else "mesma peça-base de uma em que o conversor caiu", 0.0) for i in irmas]
            self._caixas(est, lote)
            seguidos, antes = 0, len(est["resolvidos"])

    def _estourou(self, est):
        """Orçamento da carga: peças acusadas e confirmadas (cópias não contam) ou segundos de espera acima do máximo."""
        return est["acusadas"] > self.max_pecas_condenadas or est["espera"] > self.max_espera_s

    def _rodar(self, est, ids, isolado, por_peca=False):
        """Um filho de conversão. Devolve None se terminou (`fim`); senão dict com motivo ("limite" ou "queda"),
        segundos de espera, produtos do bloco em curso e, no modo uma peça por vez, a peça em conversão ("atual")."""
        from obim_geometria.processo import entrada_malhas
        params = {"caminho": self.caminho, "threads": 1 if isolado else self.threads, "tamanho_bloco": self.tamanho_bloco,
                  "excluir": self.excluir, "biblioteca": self.biblioteca, "max_bytes_lote": self.max_bytes_lote,
                  "ids": ids, "isolado": isolado, "desl": est["desl"], "por_peca": por_peca, "foto": est["foto"]}
        self._conv, self._feitos, self._fase, self._atual, self._bloco_ids = 0, set(), None, None, None
        self._pedido, self._isolado, self._base_mb, self._reg, self._decisao, self._falhas = None, isolado, None, None, None, 0
        self._maior_gap = 0.0
        est["picos"].append(None)  # None = sem leitura (filho que caiu sozinho)
        est["filhos"] += 1

        def limite():
            return self.limite_peca_s if self._fase == "convertendo" else self.limite_abrir_s

        r = self._executar(est, entrada_malhas, params, lambda t, d: self._tratar(t, d, est), limite)
        if r is None:
            return None
        if self._fase != "convertendo":  # falha ao abrir/listar: não há como isolar peça
            raise RuntimeError(f"o conversor falhou ao abrir o arquivo ({r['motivo']}, {r['seg']:.0f} s"
                               f"{_texto_saida(r.get('codigo'))})")
        todos = ids if ids is not None else sorted(self._produtos)
        tb = self.tamanho_bloco if self.tamanho_bloco > 0 and not isolado else max(len(todos), 1)
        r["bloco"] = list(self._bloco_ids) if self._bloco_ids is not None else todos[max(self._conv - 1, 0) * tb:self._conv * tb]
        r["atual"] = self._atual
        return r

    def _executar(self, est, alvo, params, ao_receber, limite):
        """Cria o filho, lê as mensagens e vigia o tempo desde a última. `ao_receber` devolve True na última.
        Devolve None se terminou, ou {"motivo", "seg"} se estourou o limite ("limite") ou caiu ("queda"). Se `ao_receber`
        deixou um reinício planejado em `self._pedido`, para de ler, mata, espera a saída e devolve {"motivo": "reinicio", ...}."""
        ctx = multiprocessing.get_context("spawn")  # também no Linux: igual nos dois sistemas, sem cópia com Qt ativo
        rx, tx = ctx.Pipe(duplex=False)  # um canal por filho; Queue seria corrompida ao matar o filho
        filho = ctx.Process(target=alvo, args=(tx, params), name="obim-malhas", daemon=True)
        try:
            self._checar()
            filho.start()
            self._filho = filho
            tx.close()  # só o filho guarda a ponta de escrita: se ele morrer, o pai vê o fim do canal
            ultimo = inicio = time.perf_counter()
            lim = limite()
            vigia, teto = VigiaProgresso(lim), None if lim is None else TETO_FATOR * lim
            while True:
                self._checar()
                if not rx.poll(FATIA_S):
                    self._vigiar(est)
                    if self._pedido is not None:
                        return self._reiniciar(est, filho, inicio, rx, ultimo)
                    seg = time.perf_counter() - ultimo
                    if vigia.estourou() or (teto is not None and seg >= teto):
                        log.warning("Processo de geometria passou do limite (%.1f s sem resposta) e será encerrado", seg)
                        return {"motivo": "limite", "seg": seg}
                    continue
                try:
                    tipo, dados = rx.recv()
                except (EOFError, OSError):
                    filho.join(2)
                    codigo = filho.exitcode
                    log.warning("O processo de geometria caiu (código de saída %s) %.1f s depois da última mensagem",
                                codigo, time.perf_counter() - ultimo)
                    return {"motivo": "queda", "seg": time.perf_counter() - ultimo, "codigo": codigo}
                if tipo == "batimento":  # renova só o prazo curto; o teto segue contando desde a última mensagem real
                    vigia = VigiaProgresso(limite())
                    seg = time.perf_counter() - ultimo
                    if teto is not None and seg >= teto:
                        log.warning("Processo de geometria passou do teto (%.1f s sem progresso real) e será encerrado", seg)
                        return {"motivo": "limite", "seg": seg}
                    continue
                gap = time.perf_counter() - ultimo  # silêncio do filho: o tempo do pai na fila cheia não entra (`ultimo` é refeito depois)
                self._maior_gap = max(self._maior_gap, gap)
                if ao_receber(tipo, dados):
                    return None
                if self._reg is not None:
                    self._reg["max_silencio_s"] = max(self._reg["max_silencio_s"], gap)
                self._vigiar(est)
                if self._pedido is not None:  # o que ainda estiver no canal é descartado: nada disso foi contado
                    return self._reiniciar(est, filho, inicio, rx, time.perf_counter())
                lim = limite()
                vigia, teto = VigiaProgresso(lim), None if lim is None else TETO_FATOR * lim
                # mensagem do filho = progresso; relê o limite (a fase pode ter mudado)
                ultimo = time.perf_counter()  # o tempo gasto na fila cheia (contrapressão) não conta contra o filho
        finally:
            self._ler_pico(est, filho)
            if filho.pid is not None:
                if filho.is_alive():
                    filho.kill()
                filho.join(2)
            for c in (rx, tx):
                try:
                    c.close()
                except OSError:
                    pass

    def _vigiar(self, est):
        """Verifica o crescimento: a cada `FATIA_S`, lê a memória atual do filho; se cresceu `G_CRESCIMENTO_MB` ou mais desde o começo
        do bloco (armado em `bloco`, com `_conv` ≥ 2 e modo normal), decide (`_decidir`). É o único gatilho: a medida do fim do bloco
        (`bloco_fim`) só registra, porque o pico já passou. Falha de leitura: aviso no log na 1ª de cada filho e contagem no registro."""
        agora = time.perf_counter()
        if self._base_mb is None or self._pedido is not None or agora < self._prox_vigia:
            return
        self._prox_vigia = agora + FATIA_S
        f = self._filho
        if f is None or f.pid is None or not f.is_alive():
            return
        try:
            from obim_geometria.processo import pico_memoria_mb
            atual = pico_memoria_mb(f.pid if sys.platform != "win32" else f.sentinel, atual=True)
        except Exception as e:  # sem leitura a regra não decide: não pode ser em silêncio
            self._falhas += 1
            if self._reg is not None:
                self._reg["falhas_leitura"] = self._falhas
            if self._falhas == 1:
                log.warning("Vigia de memória do filho: leitura falhou (%s: %s); a regra de crescimento pode não agir", type(e).__name__, e)
            return
        if self._reg is not None:
            if self._reg["primeira_mb"] is None:
                self._reg["primeira_mb"] = atual  # 1ª leitura do pai depois de armar: confere a base dada pelo filho
            self._reg["max_mb"] = max(self._reg["max_mb"] or 0.0, atual)
        self._decidir(est, atual)

    def _decidir(self, est, atual):
        """Pede o reinício se a memória `atual` do filho passou `G_CRESCIMENTO_MB` da partida do bloco; com o teto cheio só registra."""
        if self._base_mb is None or atual - self._base_mb < G_CRESCIMENTO_MB:
            return
        base, self._base_mb = self._base_mb, None
        if est["reinicios"]:
            est["msgs"].append(f"reinício pedido e não feito (bloco {est['conv_global']}): já houve 1 reinício")
        else:
            self._pedido = est["conv_global"]
            self._decisao = {"fonte": "vigia", "base_mb": base, "decisao_mb": atual,
                             "atraso_armar_s": self._reg["atraso_armar_s"] if self._reg else None}

    @staticmethod
    def _pico(est, valor):
        est["pico_filho"] = max(est["pico_filho"], valor)
        est["picos"][-1] = valor if est["picos"][-1] is None else max(est["picos"][-1], valor)

    def _ler_pico(self, est, filho):
        """Pico de memória do filho vivo entra em `pico_filho` (o filho morto não manda `fim`)."""
        if filho.is_alive() and filho.pid is not None:
            try:
                from obim_geometria.processo import pico_memoria_mb
                self._pico(est, pico_memoria_mb(filho.pid if sys.platform != "win32" else filho.sentinel))
            except Exception:
                pass

    def _reiniciar(self, est, filho, inicio, rx, ultimo):
        """Reinício planejado: lê o pico, mata e só devolve com `exitcode` definido (o filho novo nunca convive com o velho).
        Cancelar durante a espera levanta _Cancelado; o `finally` de `_executar` garante que o filho velho morra."""
        t_decisao = time.perf_counter()
        self._ler_pico(est, filho)
        if filho.pid is not None and filho.is_alive():
            filho.kill()
        avisou = False
        while filho.exitcode is None:
            self._checar()
            filho.join(FATIA_S)
            if not avisou and time.perf_counter() - t_decisao > 5.0:  # a espera não tem teto (só o cancelamento a interrompe)
                avisou = True
                log.warning("O filho morto ainda não saiu 5 s depois do kill; o filho novo espera")
        t_fim = time.perf_counter()
        tarde = False  # o filho já tinha mandado `bloco_fim` quando o vigia decidiu? (esvazia o canal sem aplicar nada; nada disso é contado)
        try:
            while rx.poll(0):
                if rx.recv()[0] == "bloco_fim":
                    tarde = True
        except Exception:  # filho morto: canal cortado no meio de uma mensagem ou fechado
            pass
        return {"motivo": "reinicio", "decisao_tarde": tarde, "max_silencio_s": max(self._maior_gap, t_decisao - ultimo), "seg": t_decisao - inicio, "bloco_global": self._pedido, "decisao_s": t_decisao - inicio,
                "morte_s": t_fim - t_decisao, "perdido_s": t_fim - inicio}  # perdido_s começa depois do start() e já inclui decisao_s e morte_s: não somar os três

    def _caixas(self, est, itens):
        """Peças [(id, motivo, segundos)] viram caixa laranja de 12 triângulos. Os pontos vêm de um filho sem a
        biblioteca de geometria (limite de 5 s); a peça que ele não entregar vai para `sem_malha` com o motivo."""
        from obim_geometria.processo import LIMITE_CAIXA_S, entrada_caixa
        achados, falhas = {}, {}

        def receber(tipo, dados):
            if tipo == "fase":
                self._fase = dados
            elif tipo == "caixa":
                self._fase = "caixa"
                achados[dados[0]] = (np.asarray(dados[1], dtype=np.float64), np.asarray(dados[2], dtype=np.float64))
            elif tipo == "caixa_erro":
                falhas[dados[0]] = dados[1]
            elif tipo == "erro":
                raise RuntimeError(dados)
            return tipo == "fim"

        self._fase, self._isolado = None, False
        params = {"caminho": self.caminho, "ids": [i for i, _, _ in itens], "foto": est["foto"]}
        try:
            r = self._executar(est, entrada_caixa, params, receber,
                               lambda: LIMITE_CAIXA_S + 1.0 if self._fase == "caixa" else self.limite_abrir_s)
            if r is not None:
                log.warning("O processo da caixa substituta não terminou: %s%s", r["motivo"], _texto_saida(r.get("codigo")))
        except RuntimeError as exc:  # o que faltar vai para sem_malha; o motivo fica no registro
            log.warning("O processo da caixa substituta falhou: %s", exc)
        for i, motivo, seg in itens:
            g, c, n, _f = self._produtos[i]
            if i not in achados:  # regra de ouro: nada some; sem a posição certa não se desenha cubo na origem
                est["sem"].append((i, g, c, "não foi possível calcular a caixa da peça (" + falhas.get(
                    i, "o processo da caixa falhou ou passou do tempo") + ")"))
                est["resolvidos"].add(i)
                continue
            mn, mx = achados[i]
            if est["desl"] is None:
                est["desl"] = np.rint((mn + mx) / 2.0).astype(np.float64)
                est["desl"].flags.writeable = False
            lote = montar_lote(est["lotes"], [(i, g, *_malha_caixa(mn, mx))], est["desl"], len(est["resolvidos"]) + 1,
                                est["produtos_total"])
            est["simp"].append((i, g, c, n, motivo, float(seg)))
            if motivo.startswith("passou do limite"):  # só a culpada; as irmãs entram na contagem
                log.warning("Peça %s (%s) mostrada como caixa: %s (mais %d irmã(s) da mesma peça-base)",
                            i, g, motivo, len(itens) - 1)
            self._contar_lote(est, lote)
            self._colocar(lote)

    def _contar_lote(self, est, lote):
        est["lotes"] += 1
        est["ids"].update(int(i) for i in lote.objetos["id_step"])
        est["resolvidos"].update(int(i) for i in lote.objetos["id_step"])
        est["tri"] += len(lote.indices) // 3
        est["vert"] += len(lote.vertices)
        self._lotes_produzidos += 1

    def _gancho_reinicio(self, est):
        """Gancho OBIM_TESTE_REINICIO_BLOCO: pede o reinício no bloco global k (só no modo normal e fora do 1º bloco do filho).
        Com o teto de reinícios cheio (1; 2 só se o gancho trouxe 2 valores), registra o pedido e não faz."""
        k = est["conv_global"]
        if self._isolado or k not in est["alvos"]:
            return
        if self._conv < 2:
            est["msgs"].append(f"reinício pedido no bloco {k} ignorado: é o 1º bloco do filho")
        elif len(est["reinicios"]) >= (2 if len(est["alvos"]) >= 2 else 1):
            est["msgs"].append(f"reinício pedido e não feito (bloco {k})")
        else:
            self._pedido, self._decisao = k, {"fonte": "gancho", "base_mb": None, "decisao_mb": None, "atraso_armar_s": None}

    def _tratar(self, tipo, dados, est):
        """Aplica uma mensagem do filho de conversão. Devolve True na última (`fim`)."""
        if tipo == "fase":
            self._fase = dados
            if dados == "convertendo":
                self._bloco_ids = None
                self._conv += 1
                est["conv_global"] += 1
                self._gancho_reinicio(est)
        elif tipo == "bloco":  # memória do filho no início do bloco: arma o vigia (1º bloco de cada filho é isento)
            self._bloco_ids = dados.get("ids")
            self._gravar_pos_emitir(dados)
            # macOS (experimental): a base é o pico (ru_maxrss) e o pai lê a atual por `ps`: o crescimento sai subestimado, nunca falso
            if not self._isolado:
                atraso = time.time() - dados["t"]
                self._reg = {"bloco": est["conv_global"], "filho": est["filhos"], "base_mb": float(dados["rss_mb"]), "max_mb": None,
                             "fim_mb": None, "atraso_armar_s": atraso, "armado": self._conv >= 2, "falhas_leitura": 0,
                             "max_silencio_s": 0.0, "primeira_mb": None, "tarde": False, "pos_emitir_mb": None}
                est["blocos"].append(self._reg)
                if self._conv >= 2:
                    self._base_mb, self._prox_vigia = self._reg["base_mb"], 0.0
        elif tipo == "bloco_fim":  # só registro: o pico do bloco já passou, matar agora não ajuda
            if self._reg is not None:
                self._reg["fim_mb"] = float(dados["rss_mb"])
                if self._base_mb is not None and self._reg["fim_mb"] - self._base_mb >= G_CRESCIMENTO_MB:
                    cresc = self._reg["fim_mb"] - self._base_mb
                    self._reg["tarde"] = True  # o ensaio conta por este campo, não pelo texto; "pedido e não feito" é só do vigia e do gancho
                    est["msgs"].append(f"crescimento de {cresc:.0f} MB visto só no fim do bloco {est['conv_global']}: reinício não feito (tarde)"
                                       + ("; já houve 1 reinício" if est["reinicios"] else ""))
                self._base_mb = None
        elif tipo == "inicio":
            if not self._produtos:  # só o primeiro filho manda a tabela completa
                est["produtos_total"] = dados["total"]
                self._produtos = {i: (g, c, n, f) for i, g, c, n, f in dados["produtos"]}
        elif tipo == "lote":
            # cópia própria (o teste exige OWNDATA; o recebido aponta para o buffer do canal); a proteção do filho
            # se perde no canal, então o deslocamento também é copiado e protegido
            dados = replace(dados, vertices=dados.vertices.copy(), indices=dados.indices.copy(),
                            objetos=dados.objetos.copy(), deslocamento=np.array(dados.deslocamento, dtype=np.float64))
            for a in (dados.vertices, dados.indices, dados.objetos, dados.deslocamento):
                a.flags.writeable = False
            desl = dados.deslocamento
            if est["desl"] is None:
                est["desl"] = desl  # as reinicializações recebem o mesmo deslocamento
            self._base_mb = None  # desarma no 1º lote
            self._contar_lote(est, dados)
            dados = replace(dados, indice_lote=est["lotes"] - 1, produtos_feitos=len(est["resolvidos"]),
                            produtos_total=est["produtos_total"])
            if est.get("escritor") is not None:
                try:
                    est["escritor"].gravar_lote(dados)
                except Exception as exc:
                    log.warning("Falha ao gravar cache 3D em disco: %s", exc)
                    est["escritor"].abortar()
                    est["escritor"] = None
            self._colocar(dados)
        elif tipo == "feitos":
            self._feitos.add(dados)
        elif tipo == "atual":  # modo uma peça por vez: a peça que o filho vai converter agora
            self._atual = dados
        elif tipo == "sem_malha":
            self._base_mb = None
            est["sem"].extend(dados)
            est["resolvidos"].update(d[0] for d in dados)
        elif tipo == "nota":  # o filho explica por que vai cair (ele não tem registro próprio)
            log.warning("Processo de geometria: %s", dados)
        elif tipo == "erro":
            raise RuntimeError(dados)
        elif tipo == "fim":
            self._base_mb = None
            self._bloco_ids = None
            self._gravar_pos_emitir(dados)
            for k, v in dados["tempos"].items():
                est["t"][k] = est["t"].get(k, 0.0) + v
            est["msgs"].extend(m for m in dados["mensagens"] if m not in est["msgs"])  # cada filho repete o fim do registro do conversor
            self._pico(est, dados["pico_memoria_mb"])
            return True
        return False

    def _gravar_pos_emitir(self, dados):
        """Só registro. A memória depois de `emitir` do bloco anterior chega no `bloco` seguinte (ou no `fim`)."""
        if self._reg is not None and dados.get("pos_emitir_mb") is not None:
            self._reg["pos_emitir_mb"] = float(dados["pos_emitir_mb"])


def _versao_ifcopenshell() -> str:
    mod = sys.modules.get("ifcopenshell")
    if mod is not None:
        return str(getattr(mod, "__version__", ""))
    try:
        import importlib.util
        spec = importlib.util.find_spec("ifcopenshell")
        if spec and spec.origin:
            txt = Path(spec.origin).read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'^__version__\s*=\s*(?:version\s*=\s*)?["\']([^"\']+)["\']', txt, re.M)
            if m:
                return m.group(1)
    except Exception:
        pass
    return ""


def _alvos_reinicio_teste():
    """OBIM_TESTE_REINICIO_BLOCO="k1[,k2]": blocos globais onde o pai força o reinício (vazio sem a variável ou se inválida)."""
    try:
        return [int(x) for x in os.environ.get("OBIM_TESTE_REINICIO_BLOCO", "").split(",") if x.strip()]
    except ValueError:
        log.warning("OBIM_TESTE_REINICIO_BLOCO inválida: ignorada")
        return []


def _texto_saida(codigo):
    """Sufixo com o código de saída do filho, para as mensagens de queda (vazio se não houver)."""
    return "" if codigo is None else f", código de saída {codigo}"


def _malha_caixa(mn, mx):
    """Caixa (mínimo, máximo) em metros -> (pos float64, normal, cor laranja, índices): 24 vértices, 12 triângulos."""
    lim = (mn, mx)
    pos, nor = [], []
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3
        for s in (0, 1):
            quad = []
            for ub, uc in ((0, 0), (1, 0), (1, 1), (0, 1)):
                v = [0, 0, 0]
                v[a], v[b], v[c] = s, ub, uc
                quad.append(v)
            if s == 0:
                quad.reverse()  # normal para fora
            n = [0.0, 0.0, 0.0]
            n[a] = 1.0 if s else -1.0
            pos += [[lim[v[k]][k] for k in range(3)] for v in quad]
            nor += [n] * 4
    idx = np.array([[4 * q, 4 * q + 1, 4 * q + 2, 4 * q, 4 * q + 2, 4 * q + 3] for q in range(6)], dtype=np.uint32).ravel()
    return (np.array(pos, dtype=np.float64), np.array(nor, dtype=np.float32),
            np.tile(np.array(ORANGE, dtype=np.uint8), (24, 1)), idx)
