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
        "mapped_dedup": 1,
        "escolha_malha": "Body",
        "abertura_conjunto": 1,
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


def _eh_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _eh_int_nao_neg(v) -> bool:
    return _eh_int(v) and v >= 0


_INVALIDO = object()


def _validar_meta(meta, chave: str, meta_offset: int):
    if not isinstance(meta, dict):
        return _INVALIDO
    if meta.get("chave") != chave or meta.get("versao") != VERSAO_FORMATO:
        return _INVALIDO
    if meta.get("erros") != []:
        return _INVALIDO
    for campo in ("produtos_total", "triangulos", "vertices", "produtos_com_malha"):
        if not _eh_int_nao_neg(meta.get(campo)):
            return _INVALIDO
    produtos = meta.get("produtos")
    sem_malha = meta.get("sem_malha")
    lotes = meta.get("lotes")
    if not isinstance(produtos, list) or not isinstance(sem_malha, list) or not isinstance(lotes, list):
        return _INVALIDO
    if len(produtos) != meta["produtos_total"]:
        return _INVALIDO
    for p in produtos:
        if (not isinstance(p, (list, tuple)) or len(p) != 4 or not _eh_int(p[0])
                or not isinstance(p[1], str) or not isinstance(p[2], str)
                or not (p[3] is None or isinstance(p[3], str))):
            return _INVALIDO
    for s in sem_malha:
        if (not isinstance(s, (list, tuple)) or len(s) != 4 or not _eh_int(s[0])
                or not isinstance(s[1], str) or not isinstance(s[2], str) or not isinstance(s[3], str)):
            return _INVALIDO
    desl_raw = meta.get("deslocamento")
    if lotes or desl_raw is not None:
        if (not isinstance(desl_raw, list) or len(desl_raw) != 3
                or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in desl_raw)):
            return _INVALIDO
        desl = np.array(desl_raw, dtype=np.float64)
        if not np.all(np.isfinite(desl)):
            return _INVALIDO
        desl.flags.writeable = False
    else:
        desl = None

    payload_esperado = 0
    soma_verts = 0
    soma_tris = 0
    for lt in lotes:
        if not isinstance(lt, dict):
            return _INVALIDO
        nv, ni, no, feitos = lt.get("n_verts"), lt.get("n_idx"), lt.get("n_objs"), lt.get("feitos")
        if not (_eh_int_nao_neg(nv) and _eh_int_nao_neg(ni) and _eh_int_nao_neg(no) and _eh_int_nao_neg(feitos)):
            return _INVALIDO
        if ni % 3 != 0 or feitos > meta["produtos_total"]:
            return _INVALIDO
        payload_esperado += nv * DTYPE_VERTICE.itemsize + ni * 4 + no * DTYPE_OBJETO.itemsize
        soma_verts += nv
        soma_tris += ni // 3
    if payload_esperado != meta_offset - _CABECALHO.size:
        return _INVALIDO
    if soma_verts != meta["vertices"] or soma_tris != meta["triangulos"]:
        return _INVALIDO
    return desl


def _ler_array(arq, dtype, count: int) -> np.ndarray:
    if count == 0:
        return np.empty(0, dtype=dtype)
    arr = np.fromfile(arq, dtype=dtype, count=count)
    if len(arr) != count:
        raise ValueError(f"leitura curta no cache 3D ({len(arr)} != {count})")
    return arr


def _ler_exato(arq, mv: memoryview, cancelar) -> bool:
    pos = 0
    total = len(mv)
    while pos < total:
        if cancelar is not None:
            cancelar()
        lidos = arq.readinto(mv[pos:])
        if not lidos:
            return False
        pos += lidos
    return True


def _indices_validos(indices: np.ndarray, n_verts: int) -> bool:
    return len(indices) == 0 or (n_verts > 0 and int(indices.max()) < n_verts)


def _objetos_validos(objs: np.ndarray, n_verts: int, n_idx: int) -> bool:
    if len(objs) == 0:
        return True
    pv = objs["primeiro_vertice"].astype(np.int64)
    nv = objs["n_vertices"].astype(np.int64)
    pi = objs["primeiro_indice"].astype(np.int64)
    ni = objs["n_indices"].astype(np.int64)
    return not (np.any(pv + nv > n_verts) or np.any(pi + ni > n_idx) or np.any(ni % 3 != 0))


def _validar_payload(arq, lotes: list[dict], meta_offset: int, hash_payload_esp: bytes, cancelar) -> bool:
    arq.seek(_CABECALHO.size)
    payload_bytes = meta_offset - _CABECALHO.size
    buf = bytearray(min(_BLOCO_HASH, max(payload_bytes, DTYPE_OBJETO.itemsize)))
    mv = memoryview(buf)
    hasher = hashlib.blake2b(digest_size=16)

    def _passar(n_itens: int, item_bytes: int, validar=None) -> bool:
        cap = max(1, len(buf) // item_bytes)
        rest = n_itens
        while rest > 0:
            q = min(cap, rest)
            sub = mv[: q * item_bytes]
            if not _ler_exato(arq, sub, cancelar):
                return False
            hasher.update(sub)
            if validar is not None and not validar(sub):
                return False
            rest -= q
        return True

    for lt in lotes:
        nv, ni, no = lt["n_verts"], lt["n_idx"], lt["n_objs"]
        if not _passar(nv, DTYPE_VERTICE.itemsize):
            return False
        if not _passar(ni, 4, lambda sub, n=nv: _indices_validos(np.frombuffer(sub, dtype="<u4"), n)):
            return False
        if not _passar(
            no,
            DTYPE_OBJETO.itemsize,
            lambda sub, n=nv, m=ni: _objetos_validos(np.frombuffer(sub, dtype=DTYPE_OBJETO), n, m),
        ):
            return False
    return hasher.digest() == hash_payload_esp


def ler_cache_streaming(pasta: Path | str, chave: str, *, ao_metadados, ao_lote, cancelar=None) -> bool:
    """Valida cabeçalho, trailer, JSON, BLAKE2b e limites de todos os lotes antes do lote 0; no hit emite em streaming."""
    destino = Path(pasta) / f"{chave}{EXTENSAO}"
    try:
        arq = open(destino, "rb")
    except OSError:
        return False
    with arq:
        try:
            st_size = os.fstat(arq.fileno()).st_size
            if st_size < 60:
                return False
            cab = arq.read(_CABECALHO.size)
            if len(cab) != _CABECALHO.size:
                return False
            magica, versao = _CABECALHO.unpack(cab)
            if magica != _MAGICA or versao != VERSAO_FORMATO:
                return False
            arq.seek(st_size - _TRAILER.size)
            trl = arq.read(_TRAILER.size)
            if len(trl) != _TRAILER.size:
                return False
            meta_offset, meta_len, hash_meta_esp, hash_payload_esp, fim = _TRAILER.unpack(trl)
            if fim != _FIM or meta_offset < _CABECALHO.size or not (2 <= meta_len <= _MAX_META_BYTES):
                return False
            if meta_offset + meta_len + _TRAILER.size != st_size:
                return False
            arq.seek(meta_offset)
            meta_bytes = arq.read(meta_len)
            if len(meta_bytes) != meta_len:
                return False
            if hashlib.blake2b(meta_bytes, digest_size=16).digest() != hash_meta_esp:
                return False
            meta = json.loads(meta_bytes.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return False

        desl = _validar_meta(meta, chave, meta_offset)
        if desl is _INVALIDO:
            return False

        if not _validar_payload(arq, meta["lotes"], meta_offset, hash_payload_esp, cancelar):
            return False

        try:
            os.utime(destino, None)
        except OSError:
            pass

        ao_metadados(meta, desl)
        arq.seek(_CABECALHO.size)
        produtos_total = meta["produtos_total"]
        for indice_lote, lt in enumerate(meta["lotes"]):
            if cancelar is not None:
                cancelar()
            verts = _ler_array(arq, DTYPE_VERTICE, lt["n_verts"])
            indices = _ler_array(arq, "<u4", lt["n_idx"])
            objs = _ler_array(arq, DTYPE_OBJETO, lt["n_objs"])
            if not _indices_validos(indices, lt["n_verts"]):
                raise ValueError("índice fora dos limites do lote no cache 3D")
            if not _objetos_validos(objs, lt["n_verts"], lt["n_idx"]):
                raise ValueError("objeto com faixa fora dos limites do lote no cache 3D")
            for a in (verts, indices, objs):
                a.flags.writeable = False
            ao_lote(LoteMalha(indice_lote, verts, indices, objs, desl, lt["feitos"], produtos_total))
        return True
