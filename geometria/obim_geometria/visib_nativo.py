# SPDX-License-Identifier: AGPL-3.0-or-later
"""Carregamento e diagnostico do modulo nativo de visibilidade (`obimvisib`)."""
from __future__ import annotations

import importlib
import os
import threading
from types import ModuleType

ENV_LIGADO = "OBIM_VISIB_NATIVO"
VERSAO_ESPERADA = "1"
_CONTADOR_LOCK = threading.Lock()
_CHAMADAS_PY = {
    "unir_intervalos": 0,
    "filtrar_e_recortar": 0,
    "expandir_celulas": 0,
    "subseg_cels": 0,
    "filtrar_arestas_mapa_z": 0,
    "pares_celulas": 0,
    "subgrade_celulas_densas": 0,
    "dedup_triangulos": 0,
    "agrupar_arestas": 0,
    "preparar_triangulos": 0,
    "mapa_z_conservador": 0,
    "varrer_cels_triangulos": 0,
    "cull_tris": 0,
    "recortar_semi_espaco": 0,
    "passagem_faixas_orientadas": 0,
}


def registrar_chamada_py(nome: str) -> None:
    """Incrementa contador de chamadas a versao Python de uma etapa."""
    with _CONTADOR_LOCK:
        _CHAMADAS_PY[nome] += 1


def obter_chamadas_py() -> dict[str, int]:
    """Retorna contagem de chamadas as versoes Python."""
    with _CONTADOR_LOCK:
        return dict(_CHAMADAS_PY)


def zerar_chamadas_py() -> None:
    """Zera contadores de chamadas as versoes Python."""
    with _CONTADOR_LOCK:
        for chave in _CHAMADAS_PY:
            _CHAMADAS_PY[chave] = 0


def visib_nativo_ligado() -> bool:
    """Retorna True somente quando OBIM_VISIB_NATIVO == '1'."""
    return os.environ.get(ENV_LIGADO) == "1"


def _carregar_com_motivo() -> tuple[ModuleType | None, str | None]:
    """Importa `obimvisib`, valida a versao e retorna `(modulo, motivo_falha)`."""
    try:
        mod = importlib.import_module("obimvisib")
    except (ImportError, OSError) as exc:
        msg = str(exc).strip()
        return None, f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__
    versao_fn = getattr(mod, "versao", None)
    if not callable(versao_fn):
        return None, "modulo obimvisib sem funcao versao()"
    try:
        versao = versao_fn()
    except Exception as exc:
        msg = str(exc).strip()
        det = f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__
        return None, f"erro ao ler versao() de obimvisib: {det}"
    if versao != VERSAO_ESPERADA:
        return None, f"versao {versao!r} != esperada {VERSAO_ESPERADA!r}"
    return mod, None


def carregar() -> ModuleType | None:
    """Importa `obimvisib` sob demanda, valida a versao ou retorna None."""
    mod, _ = _carregar_com_motivo()
    return mod


def exigir(nome: str):
    """Carrega `obimvisib` e retorna o simbolo `nome`, levantando ImportError se ausente."""
    mod = carregar()
    fn = getattr(mod, nome, None) if mod is not None else None
    if not callable(fn):
        raise ImportError(
            "Modulo nativo obimvisib indisponivel; compile com native/obim_visib/build.sh"
        )
    return fn


def info(com_motivo: bool = False) -> dict[str, object]:
    """Retorna estado do seletor de ambiente e metadados do modulo nativo."""
    ligado = visib_nativo_ligado()
    mod = carregar()
    if mod is None:
        res: dict[str, object] = {"ligado": ligado, "disponivel": False, "versao": None, "flags_fp": None}
        if com_motivo:
            _, motivo = _carregar_com_motivo()
            res["motivo"] = motivo or "modulo obimvisib indisponivel"
        return res
    res = {
        "ligado": ligado,
        "disponivel": True,
        "versao": mod.versao(),
        "flags_fp": mod.flags_fp(),
    }
    if com_motivo:
        res["motivo"] = None
    return res
