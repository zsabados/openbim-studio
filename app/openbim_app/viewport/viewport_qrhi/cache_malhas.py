# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cache binário em disco das malhas 3D do IFC (`*.obim3d`). Python puro + numpy, sem Qt e sem ifcopenshell."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import struct
import tempfile
import time
from pathlib import Path

import numpy as np

from openbim_app.desenho.cache import pasta_malhas3d
from ..formato_malha import DTYPE_OBJETO, DTYPE_VERTICE, LoteMalha

VERSAO_FORMATO = 1
TETO_BYTES_PADRAO = 2 * 1024**3
EXTENSAO = ".obim3d"

_MAGICA = b"OBIM3D01"
_FIM = b"END1"
_CABECALHO = struct.Struct("<8sI")
_TRAILER = struct.Struct("<QI16s16s4s")
_MAX_META_BYTES = 256 * 1024 * 1024
_IDADE_TMP_S = 3600.0
_BLOCO_HASH = 1 << 20
_VARS_TESTE = (
    "OBIM_TESTE_PECA_LENTA",
    "OBIM_TESTE_MATAR_FILHO",
    "OBIM_TESTE_FALHAR_CAIXA",
    "OBIM_TESTE_MATAR_NO_FIM",
    "OBIM_TESTE_CRESCER_MB",
    "OBIM_TESTE_REINICIO_BLOCO",
)


def cache_ativo() -> bool:
    """Desligado se OBIM_CACHE_3D=0 ou se algum gancho OBIM_TESTE_* estiver ativo."""
    if os.environ.get("OBIM_CACHE_3D") == "0":
        return False
    return not any(os.environ.get(v) for v in _VARS_TESTE)


def chave_cache(foto, *, excluir, biblioteca, max_bytes_lote, versao_ifc) -> str:
    """Hash SHA-256 canônico da foto do IFC e dos parâmetros de conversão geométrica."""
    if not foto or not foto.get("soma"):
        raise ValueError("foto inválida ou sem soma para chave do cache 3D")
    payload = {
        "versao_formato": VERSAO_FORMATO,
        "tamanho": int(foto["tamanho"]),
        "data_ns": int(foto["data_ns"]),
        "soma": str(foto["soma"]),
        "excluir": sorted({str(x) for x in excluir}),
        "biblioteca": str(biblioteca),
        "ifcopenshell": str(versao_ifc),
        "max_bytes_lote": int(max_bytes_lote),
        "geom": {"use-world-coords": True, "weld-vertices": False},
        "dtype_vertice": DTYPE_VERTICE.descr,
        "dtype_objeto": DTYPE_OBJETO.descr,
    }
    bruto = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(bruto).hexdigest()


def _nomes_protegidos(proteger) -> set[str]:
    if not proteger:
        return set()
    if isinstance(proteger, (str, Path)):
        return {Path(proteger).name}
    return {Path(p).name for p in proteger}


def limpar_lru(pasta, teto_bytes: int = TETO_BYTES_PADRAO, proteger=None) -> int:
    """Remove `.tmp` com mais de 1 h e expurga `*.obim3d` menos recentes até `soma <= teto_bytes`."""
    pasta = Path(pasta)
    if not pasta.is_dir():
        return 0
    protegidos = _nomes_protegidos(proteger)
    agora = time.time()
    entradas = []
    soma = 0
    removidos = 0
    try:
        itens = list(pasta.iterdir())
    except OSError:
        return 0
    for arq in itens:
        try:
            st = arq.lstat()
            if not stat.S_ISREG(st.st_mode):
                continue
            if arq.name.startswith(".") and arq.suffix == ".tmp":
                if agora - st.st_mtime > _IDADE_TMP_S:
                    arq.unlink()
                continue
            if arq.suffix == EXTENSAO:
                uso = max(st.st_atime_ns, st.st_mtime_ns)
                entradas.append((uso, st.st_mtime_ns, arq.name, st.st_size, arq))
                soma += st.st_size
        except OSError:
            continue
    if soma <= teto_bytes:
        return 0
    entradas.sort(key=lambda item: (item[0], item[1], item[2]))
    for _uso, _mtime, nome, tam, arq in entradas:
        if soma <= teto_bytes:
            break
        if nome in protegidos:
            continue
        try:
            arq.unlink()
            soma -= tam
            removidos += 1
        except OSError:
            continue
    return removidos


class EscritorCacheMalhas:
    """Grava lotes em `.<chave>.*.tmp` em streaming e promove atomicamente para `<chave>.obim3d`."""

    def __init__(self, pasta: Path | str, chave: str):
        self.pasta = Path(pasta)
        self.chave = str(chave)
        self.pasta.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{self.chave}.", suffix=".tmp", dir=self.pasta)
        self._tmp = Path(tmp)
        try:
            self._arq = os.fdopen(fd, "wb")
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                self._tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        self._hasher = hashlib.blake2b(digest_size=16)
        self._lotes_meta: list[dict[str, int]] = []
        self._payload_bytes = 0
        self._finalizado = False
        try:
            self._arq.write(_CABECALHO.pack(_MAGICA, VERSAO_FORMATO))
        except BaseException:
            self.abortar()
            raise

    @property
    def caminho_tmp(self) -> Path:
        return self._tmp

    @property
    def lotes_gravados(self) -> int:
        return len(self._lotes_meta)

    def gravar_lote(self, lote: LoteMalha) -> None:
        if self._arq is None or self._finalizado:
            raise RuntimeError("escritor de cache já encerrado")
        verts = np.ascontiguousarray(lote.vertices, DTYPE_VERTICE)
        idx = np.ascontiguousarray(lote.indices, "<u4")
        objs = np.ascontiguousarray(lote.objetos, DTYPE_OBJETO)
        for arr in (verts, idx, objs):
            mv = memoryview(arr).cast("B")
            if len(mv):
                self._arq.write(mv)
                self._hasher.update(mv)
                self._payload_bytes += len(mv)
        self._arq.flush()
        self._lotes_meta.append({
            "n_verts": int(len(verts)),
            "n_idx": int(len(idx)),
            "n_objs": int(len(objs)),
            "feitos": int(lote.produtos_feitos),
        })

    def finalizar(
        self,
        *,
        deslocamento,
        produtos_total: int,
        produtos: dict[int, tuple],
        sem_malha: list,
        triangulos: int,
        vertices: int,
        produtos_com_malha: int,
        teto_bytes: int = TETO_BYTES_PADRAO,
        cancelado=None,
    ) -> Path | None:
        if self._arq is None or self._finalizado:
            return None
        destino = self.pasta / f"{self.chave}{EXTENSAO}"
        desl_json = (
            [float(x) for x in deslocamento]
            if deslocamento is not None and self._lotes_meta
            else None
        )
        meta = {
            "chave": self.chave,
            "versao": VERSAO_FORMATO,
            "deslocamento": desl_json,
            "produtos_total": int(produtos_total),
            "produtos": [
                [int(i), str(g), str(c), None if n is None else str(n)]
                for i, (g, c, n, *_resto) in sorted(produtos.items())
            ],
            "sem_malha": [
                [int(i), str(g), str(c), str(m)]
                for i, g, c, m in sem_malha
            ],
            "erros": [],
            "triangulos": int(triangulos),
            "vertices": int(vertices),
            "produtos_com_malha": int(produtos_com_malha),
            "lotes": self._lotes_meta,
        }
        meta_bytes = json.dumps(meta, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        meta_offset = _CABECALHO.size + self._payload_bytes
        tamanho_final = meta_offset + len(meta_bytes) + _TRAILER.size
        if tamanho_final > teto_bytes:
            self.abortar()
            return None
        hash_meta = hashlib.blake2b(meta_bytes, digest_size=16).digest()
        hash_payload = self._hasher.digest()
        trailer = _TRAILER.pack(meta_offset, len(meta_bytes), hash_meta, hash_payload, _FIM)
        self._arq.write(meta_bytes)
        self._arq.write(trailer)
        self._arq.flush()
        os.fsync(self._arq.fileno())
        self._arq.close()
        self._arq = None
        if cancelado is not None and cancelado():
            self.abortar()
            return None
        os.replace(self._tmp, destino)
        self._finalizado = True
        limpar_lru(self.pasta, teto_bytes=teto_bytes, proteger=destino)
        return destino

    def abortar(self) -> None:
        if self._arq is not None:
            try:
                self._arq.close()
            except OSError:
                pass
            self._arq = None
        if not self._finalizado and self._tmp is not None:
            try:
                self._tmp.unlink(missing_ok=True)
            except OSError:
                pass
