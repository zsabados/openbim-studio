# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pastas livres do usuário no navegador, guardadas no lateral `.obim` (ADR-002 §4.3 e §4.8).
Módulo puro (só stdlib): referência ao modelo apenas por GlobalId, escrita única via `gravar_pastas`."""
from dataclasses import dataclass
import re
import unicodedata
from uuid import uuid4

COLECAO = "pastas"
NOME_MAX = 120
_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_GUID_RE = re.compile(r"[0-9A-Za-z_$]{22}")


class PastaInvalida(ValueError):
    """Nome, GlobalId, lista ou objeto de pasta fora do formato."""


class NomeRepetido(PastaInvalida):
    """Já existe outra pasta com o mesmo nome (sem acento e sem maiúscula)."""


class PastaInexistente(PastaInvalida):
    """Operação sobre id de pasta que não existe."""


@dataclass(frozen=True)
class Pasta:
    id: str
    nome: str
    ordem: int
    ifc_guids: tuple[str, ...]


def _lateral(lateral_ou_lado):
    return getattr(lateral_ou_lado, "_lat", lateral_ou_lado)


def _chave_nome(nome: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", nome) if not unicodedata.combining(c)
    ).casefold()


def _validar_nome(nome) -> str:
    if not isinstance(nome, str):
        raise PastaInvalida("nome da pasta deve ser texto")
    if any(unicodedata.category(c).startswith("C") for c in nome):
        raise PastaInvalida("nome da pasta não pode conter caractere de controle")
    limpo = nome.strip(" ")
    if not limpo or len(limpo) > NOME_MAX:
        raise PastaInvalida(f"nome da pasta deve ter entre 1 e {NOME_MAX} caracteres")
    return limpo


def _validar_guid(guid) -> str:
    if not isinstance(guid, str) or not _GUID_RE.fullmatch(guid):
        raise PastaInvalida(f"GlobalId inválido: {guid!r}")
    return guid


def _validar_ordem(ordem) -> int:
    if not isinstance(ordem, int) or isinstance(ordem, bool):
        raise PastaInvalida(f"ordem inválida: {ordem!r}")
    return ordem


def _validar_seq_guids(guids) -> list[str]:
    if not isinstance(guids, (list, tuple)):
        raise PastaInvalida("guids deve ser lista ou tupla")
    return [_validar_guid(g) for g in guids]


def _validar_guids(guids) -> tuple[str, ...]:
    resultado = tuple(_validar_seq_guids(guids))
    if len(set(resultado)) != len(resultado):
        raise PastaInvalida("ifc_guids não pode conter repetição")
    return resultado


def carregar_pastas(lateral_ou_lado) -> list[Pasta]:
    lat = _lateral(lateral_ou_lado)
    pastas = []
    for ident in lat.ids(COLECAO):
        obj = lat.obter(COLECAO, ident)
        try:
            if not isinstance(obj, dict):
                raise PastaInvalida("objeto da pasta deve ser um dicionário")
            for chave in ("nome", "ordem", "ifc_guids"):
                if chave not in obj:
                    raise PastaInvalida(f"campo obrigatório ausente: {chave}")
            if not isinstance(obj["ifc_guids"], list):
                raise PastaInvalida("ifc_guids deve ser lista")
            pastas.append(
                Pasta(
                    id=ident,
                    nome=_validar_nome(obj["nome"]),
                    ordem=_validar_ordem(obj["ordem"]),
                    ifc_guids=_validar_guids(obj["ifc_guids"]),
                )
            )
        except PastaInvalida as e:
            raise PastaInvalida(f"pasta {ident!r} inválida: {e}") from e
    nomes_vistos: dict[str, str] = {}
    for p in pastas:
        chave = _chave_nome(p.nome)
        if chave in nomes_vistos:
            raise NomeRepetido(f"nome de pasta repetido entre {nomes_vistos[chave]!r} e {p.id!r}: {p.nome!r}")
        nomes_vistos[chave] = p.id
    return sorted(pastas, key=lambda p: (p.ordem, p.id))


def gravar_pastas(lado, pastas: list[Pasta]) -> None:
    if not isinstance(pastas, (list, tuple)):
        raise PastaInvalida("pastas deve ser lista ou tupla")
    novos_por_id = {}
    nomes_vistos = set()
    for p in pastas:
        if not isinstance(p, Pasta):
            raise PastaInvalida("item deve ser Pasta")
        if not isinstance(p.id, str) or not _ID_RE.fullmatch(p.id):
            raise PastaInvalida(f"id de pasta inválido: {p.id!r}")
        if p.id in novos_por_id:
            raise PastaInvalida(f"id de pasta repetido: {p.id!r}")
        nome = _validar_nome(p.nome)
        chave = _chave_nome(nome)
        if chave in nomes_vistos:
            raise NomeRepetido(f"nome de pasta repetido: {nome!r}")
        nomes_vistos.add(chave)
        novos_por_id[p.id] = {
            "nome": nome,
            "ordem": _validar_ordem(p.ordem),
            "ifc_guids": list(_validar_guids(p.ifc_guids)),
        }

    lat = _lateral(lado)
    atuais_ordem = list(lat.ids(COLECAO))
    atuais_ids = set(atuais_ordem)
    for ident in atuais_ordem:
        if ident not in novos_por_id:
            lado.apagar(COLECAO, ident)
    for ident, novo in novos_por_id.items():
        if ident not in atuais_ids:
            lado.criar(COLECAO, ident, novo)
        else:
            antigo = lat.obter(COLECAO, ident)
            atualizado = {**antigo, **novo}
            if atualizado != antigo:
                lado.alterar(COLECAO, ident, atualizado)


def _exigir_pasta(pastas: list[Pasta], ident: str) -> Pasta:
    for p in pastas:
        if p.id == ident:
            return p
    raise PastaInexistente(f"pasta inexistente: {ident!r}")


def criar_pasta(lado, nome) -> str:
    pastas = carregar_pastas(lado)
    nome_limpo = _validar_nome(nome)
    ident = uuid4().hex
    ordem = max((p.ordem for p in pastas), default=-1) + 1
    gravar_pastas(lado, [*pastas, Pasta(id=ident, nome=nome_limpo, ordem=ordem, ifc_guids=())])
    return ident


def renomear_pasta(lado, id, nome) -> None:
    pastas = carregar_pastas(lado)
    _exigir_pasta(pastas, id)
    nome_limpo = _validar_nome(nome)
    novas = [Pasta(p.id, nome_limpo, p.ordem, p.ifc_guids) if p.id == id else p for p in pastas]
    gravar_pastas(lado, novas)


def apagar_pasta(lado, id) -> None:
    pastas = carregar_pastas(lado)
    _exigir_pasta(pastas, id)
    gravar_pastas(lado, [p for p in pastas if p.id != id])


def adicionar_itens(lado, id, guids) -> None:
    pastas = carregar_pastas(lado)
    alvo = _exigir_pasta(pastas, id)
    entrada = _validar_seq_guids(guids)
    vistos = set(alvo.ifc_guids)
    extras = []
    for g in entrada:
        if g not in vistos:
            vistos.add(g)
            extras.append(g)
    novas = [
        Pasta(p.id, p.nome, p.ordem, p.ifc_guids + tuple(extras)) if p.id == id else p
        for p in pastas
    ]
    gravar_pastas(lado, novas)


def remover_itens(lado, id, guids) -> None:
    pastas = carregar_pastas(lado)
    _exigir_pasta(pastas, id)
    remover = set(_validar_seq_guids(guids))
    novas = [
        Pasta(p.id, p.nome, p.ordem, tuple(g for g in p.ifc_guids if g not in remover))
        if p.id == id
        else p
        for p in pastas
    ]
    gravar_pastas(lado, novas)


def reordenar_pastas(lado, ids) -> None:
    if not isinstance(ids, (list, tuple)) or not all(isinstance(i, str) for i in ids):
        raise PastaInvalida("ids deve ser lista ou tupla de textos")
    pastas = carregar_pastas(lado)
    ids_list = list(ids)
    por_id = {p.id: p for p in pastas}
    if len(ids_list) != len(pastas) or set(ids_list) != set(por_id):
        raise PastaInvalida("ids deve ser permutação exata das pastas existentes")
    novas = [
        Pasta(p.id, p.nome, idx, p.ifc_guids)
        for idx, ident in enumerate(ids_list)
        for p in (por_id[ident],)
    ]
    gravar_pastas(lado, novas)


def sem_modelo(pastas, guids_ifc) -> dict[str, list[str]]:
    presentes = set(guids_ifc)
    resultado = {}
    for p in pastas:
        ausentes = [g for g in p.ifc_guids if g not in presentes]
        if ausentes:
            resultado[p.id] = ausentes
    return resultado
