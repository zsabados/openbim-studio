# SPDX-License-Identifier: AGPL-3.0-or-later
"""Trava exclusiva não bloqueante por pasta de projeto (`trava.lock`)."""
from __future__ import annotations

import errno
import json
import os
import sys
from pathlib import Path

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


class ProjetoJaAberto(OSError):
    """Levantada quando o projeto já está travado por outra janela/processo."""

    def __init__(self, mensagem: str = "Projeto já aberto em outra janela."):
        super().__init__(mensagem)


def _erro_travado(exc: OSError) -> bool:
    return isinstance(exc, (BlockingIOError, PermissionError)) or exc.errno in (
        errno.EACCES,
        errno.EAGAIN,
        errno.EDEADLK,
    )


class TravaProjeto:
    """Trava exclusiva de processo em `<pasta_projeto>/trava.lock`."""

    def __init__(self, caminho: Path, arquivo):
        self._caminho = Path(caminho)
        self._arquivo = arquivo

    @property
    def caminho(self) -> Path:
        return self._caminho

    @classmethod
    def adquirir(cls, pasta_projeto, ifc_caminho=None) -> TravaProjeto:
        pasta = Path(pasta_projeto)
        pasta.mkdir(parents=True, exist_ok=True)
        alvo = pasta / "trava.lock"
        f = open(alvo, "a+", encoding="utf-8")
        try:
            fd = f.fileno()
            if sys.platform == "win32":
                f.seek(0)
                if os.path.getsize(alvo) == 0:
                    f.write(" ")
                    f.flush()
                    f.seek(0)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            f.close()
            if _erro_travado(exc):
                detalhe = f" ({ifc_caminho})" if ifc_caminho is not None else ""
                raise ProjetoJaAberto(f"Projeto já aberto em outra janela{detalhe}.") from exc
            raise

        info = {"pid": os.getpid()}
        if ifc_caminho is not None:
            info["ifc_caminho"] = str(ifc_caminho)
        f.seek(0)
        f.truncate(0)
        f.write(json.dumps(info, ensure_ascii=False) + "\n")
        f.flush()
        return cls(alvo, f)

    def soltar(self) -> None:
        if self._arquivo is None:
            return
        f = self._arquivo
        self._arquivo = None
        try:
            if not f.closed:
                fd = f.fileno()
                if sys.platform == "win32":
                    f.seek(0)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            if not f.closed:
                f.close()

    def __enter__(self) -> TravaProjeto:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.soltar()
