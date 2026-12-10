# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ponte assíncrona para abrir projeto em thread fora da UI com controle de geração."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal


class PonteAberturaProjeto(QObject):
    """Executa a abertura de um projeto em thread separada e sinaliza o resultado à UI."""

    concluida = Signal(int, object)
    falhou = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pendentes: dict[Path, set[int]] = {}
        self._caminho_por_geracao: dict[int, Path] = {}

    def tem_pendente(self, ifc_caminho: Path) -> bool:
        """True se ainda existe thread de abertura não entregue à UI para este caminho."""
        chave = Path(ifc_caminho).resolve()
        return bool(self._pendentes.get(chave))

    def marcar_encerrada(self, geracao: int) -> Path | None:
        """Remove a geração das pendentes após o slot da UI concluir o tratamento."""
        chave = self._caminho_por_geracao.pop(geracao, None)
        if chave is not None:
            conjunto = self._pendentes.get(chave)
            if conjunto is not None:
                conjunto.discard(geracao)
                if not conjunto:
                    self._pendentes.pop(chave, None)
        return chave

    def iniciar(
        self,
        geracao: int,
        ifc_caminho: Path,
        *,
        fn_abrir: Callable[..., object],
        obim_caminho: Path | None = None,
        perguntar: Callable[[str], bool] | None = None,
        escolher_divergencia: Callable[[object], str] | None = None,
        somente_leitura: bool = False,
        divergencia: bool = False,
    ) -> threading.Thread:
        """Dispara thread daemon para abrir o projeto sem travar a interface."""
        chave = Path(ifc_caminho).resolve()
        self._pendentes.setdefault(chave, set()).add(geracao)
        self._caminho_por_geracao[geracao] = chave
        fn_perguntar = perguntar if perguntar is not None else (lambda _msg: False)

        def _executar() -> None:
            try:
                kwargs: dict[str, object] = {}
                if obim_caminho is not None:
                    kwargs["obim_caminho"] = obim_caminho
                if escolher_divergencia is not None:
                    kwargs["escolher_divergencia"] = escolher_divergencia
                if somente_leitura:
                    kwargs["somente_leitura"] = True
                if divergencia:
                    kwargs["divergencia"] = True
                projeto = fn_abrir(ifc_caminho, fn_perguntar, **kwargs)
            except BaseException as exc:
                self.falhou.emit(geracao, exc)
                return
            self.concluida.emit(geracao, projeto)

        t = threading.Thread(
            target=_executar,
            name=f"abrir-projeto-{geracao}",
            daemon=True,
        )
        t.start()
        return t
