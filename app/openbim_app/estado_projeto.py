# SPDX-License-Identifier: AGPL-3.0-or-later
"""Serializacao pura do estado do projeto (sem Qt, sem I/O de disco)."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import math
import re
from typing import Any

from openbim_app.camera_3d import EstadoCamera
from openbim_app.lateral import Lateral
from openbim_app.visibilidade import Visibilidade

_RE_GUID = re.compile(r"[0-9A-Za-z_$]{22}")
_RE_ID = re.compile(r"[0-9A-Za-z_-]{22}")
_RE_CLASSE = re.compile(r"[A-Za-z0-9_-]{1,60}")
_RE_ATALHO = re.compile(r"[A-Z]{2}")
_COLECOES_ESTADO = frozenset({"visibilidade", "camera", "corte", "preferencias_projeto"})
_CHAVES_VISIBILIDADE = frozenset(
    {"versao", "ocultos", "categorias_ocultas", "isolados", "transparentes"}
)
_CHAVES_CAMERA = frozenset(
    {"versao", "alvo", "distancia", "azimute", "elevacao", "fov"}
)
_CHAVES_CORTE = frozenset({"versao", "ativo", "modo", "caixa", "plano"})
_CHAVES_CAIXA = frozenset({"min", "max"})
_MODOS_CORTE = frozenset({"caixa", "plano"})
_CHAVES_PREFERENCIAS = frozenset({"versao", "unidade_comprimento", "atalhos"})
_UNIDADES_COMPRIMENTO = frozenset({"mm", "cm", "dm", "m", "km"})
_UNIDADES_AREA = frozenset({"m²", "cm²", "mm²"})
_UNIDADES_VOLUME = frozenset({"m³", "cm³", "mm³"})
_GRANDEZAS = ("comprimento", "area", "volume")
_CHAVES_PREFERENCIAS_V2 = frozenset(
    {"versao", "unidade_comprimento", "unidade_area", "unidade_volume", "casas", "atalhos"}
)


class EstadoProjetoInvalido(ValueError):
    """Dado de estado do projeto malformado ou fora do formato esperado."""


def _numero_finito(valor: Any, nome: str) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise EstadoProjetoInvalido(f"{nome} deve ser numero finito")
    try:
        num = float(valor)
    except OverflowError as exc:
        raise EstadoProjetoInvalido(f"{nome} deve ser finito") from exc
    if not math.isfinite(num):
        raise EstadoProjetoInvalido(f"{nome} deve ser finito")
    return num


def _lista_textos(valor: Any, nome: str) -> list[str]:
    if not isinstance(valor, list) or not all(isinstance(x, str) for x in valor):
        raise EstadoProjetoInvalido(f"{nome} deve ser lista de textos")
    return list(valor)


def codificar_guid_id(guid: str) -> str:
    """Codifica um GlobalId IFC (22 chars) em id seguro para o Lateral."""
    if not isinstance(guid, str) or _RE_GUID.fullmatch(guid) is None:
        raise EstadoProjetoInvalido(f"GlobalId invalido: {guid!r}")
    return guid.replace("$", "-")


def decodificar_guid_id(ident: str) -> str:
    """Decodifica um id do Lateral (22 chars, sem '$') de volta para GlobalId IFC."""
    if not isinstance(ident, str) or _RE_ID.fullmatch(ident) is None:
        raise EstadoProjetoInvalido(f"Id de GUID invalido: {ident!r}")
    return ident.replace("-", "$")


def _obter_preservado(vis: Visibilidade) -> dict[str, Any]:
    preservado = getattr(vis, "_estado_preservado", None)
    if preservado is None:
        return {
            "ocultos": set(),
            "categorias_ocultas": set(),
            "isolados": None,
            "transparentes": {},
        }
    return preservado


def capturar_visibilidade(vis: Visibilidade) -> dict[str, Any]:
    """Captura o estado de visibilidade (incluindo itens ausentes preservados) como JSON puro."""
    preservado = _obter_preservado(vis)
    ocultos = sorted(set(vis._elementos_ocultos) | preservado["ocultos"])
    categorias_ocultas = sorted(
        set(vis._categorias_ocultas) | preservado["categorias_ocultas"]
    )

    if vis._isolados is not None or preservado["isolados"] is not None:
        isolados: list[str] | None = sorted(
            set(vis._isolados or ()) | set(preservado["isolados"] or ())
        )
    else:
        isolados = None

    transp_combinado = {**preservado["transparentes"], **vis._transparentes}
    transparentes = {
        guid: float(transp_combinado[guid]) for guid in sorted(transp_combinado)
    }

    return {
        "versao": 1,
        "ocultos": ocultos,
        "categorias_ocultas": categorias_ocultas,
        "isolados": isolados,
        "transparentes": transparentes,
    }


def _validar_dados_visibilidade(
    dados: Any,
) -> tuple[list[str], list[str], list[str] | None, dict[str, float]]:
    if not isinstance(dados, dict):
        raise EstadoProjetoInvalido("dados de visibilidade devem ser dict")

    chaves = set(dados.keys())
    if chaves != _CHAVES_VISIBILIDADE:
        faltantes = sorted(_CHAVES_VISIBILIDADE - chaves)
        extras = sorted(chaves - _CHAVES_VISIBILIDADE, key=repr)
        raise EstadoProjetoInvalido(
            f"chaves de visibilidade invalidas (faltantes={faltantes}, extras={extras})"
        )

    versao = dados["versao"]
    if isinstance(versao, bool) or not isinstance(versao, int) or versao != 1:
        raise EstadoProjetoInvalido(f"versao de visibilidade invalida: {versao!r}")

    ocultos = _lista_textos(dados.get("ocultos"), "ocultos")
    categorias = _lista_textos(dados.get("categorias_ocultas"), "categorias_ocultas")

    iso_bruto = dados.get("isolados")
    isolados = None if iso_bruto is None else _lista_textos(iso_bruto, "isolados")

    transp_bruto = dados.get("transparentes")
    if not isinstance(transp_bruto, dict):
        raise EstadoProjetoInvalido("transparentes deve ser dict")
    transparentes: dict[str, float] = {}
    for guid, alfa in transp_bruto.items():
        if not isinstance(guid, str):
            raise EstadoProjetoInvalido("chave de transparentes deve ser str")
        valor = _numero_finito(alfa, f"transparencia[{guid}]")
        if not (0.0 < valor <= 1.0):
            raise EstadoProjetoInvalido(f"alfa fora de (0, 1]: {alfa!r}")
        transparentes[guid] = valor

    return ocultos, categorias, isolados, transparentes


def aplicar_visibilidade(vis: Visibilidade, dados: dict[str, Any]) -> list[str]:
    """Substitui o estado de `vis` a partir de `dados`, preservando itens ausentes e retornando avisos."""
    ocultos, categorias, isolados, transparentes = _validar_dados_visibilidade(dados)

    vis.redefinir()
    avisos: list[str] = []

    presentes_ocultos = [g for g in ocultos if g in vis._elementos]
    ausentes_ocultos = sorted({g for g in ocultos if g not in vis._elementos})
    if presentes_ocultos:
        vis.ocultar_elementos(presentes_ocultos)
    for guid in ausentes_ocultos:
        avisos.append(f"Elemento ausente no modelo (oculto): {guid}")

    ausentes_categorias: set[str] = set()
    for classe in sorted(set(categorias)):
        if classe in vis._classes:
            vis.ocultar_categoria(classe)
        else:
            ausentes_categorias.add(classe)
            avisos.append(f"Categoria ausente no modelo (oculta): {classe}")

    ausentes_isolados: set[str] | None = None
    if isolados is not None:
        presentes_isolados = [g for g in isolados if g in vis._elementos]
        ausentes_iso_set = {g for g in isolados if g not in vis._elementos}
        if not isolados or presentes_isolados:
            vis.isolar(presentes_isolados)
        if ausentes_iso_set:
            ausentes_isolados = ausentes_iso_set
            for guid in sorted(ausentes_iso_set):
                avisos.append(f"Elemento ausente no modelo (isolado): {guid}")

    ausentes_transparentes: dict[str, float] = {}
    for guid in sorted(transparentes):
        alfa = transparentes[guid]
        if guid in vis._elementos:
            vis.definir_transparencia([guid], alfa)
        elif alfa < 1.0:
            ausentes_transparentes[guid] = alfa
            avisos.append(f"Elemento ausente no modelo (transparente): {guid}")

    vis._estado_preservado = {  # type: ignore[attr-defined]
        "ocultos": set(ausentes_ocultos),
        "categorias_ocultas": ausentes_categorias,
        "isolados": ausentes_isolados,
        "transparentes": ausentes_transparentes,
    }
    return avisos


def _arredondar_camera(valor: Any, nome: str) -> float:
    return round(_numero_finito(valor, nome), 6) + 0.0


def capturar_camera(estado: EstadoCamera) -> dict[str, Any]:
    """Captura `EstadoCamera` como dict JSON puro (6 casas decimais, sem `proporcao`)."""
    if not isinstance(estado, EstadoCamera):
        raise EstadoProjetoInvalido("estado deve ser EstadoCamera")
    if len(estado.alvo) != 3:
        raise EstadoProjetoInvalido("alvo deve ter 3 coordenadas")

    alvo = [_arredondar_camera(c, "alvo") for c in estado.alvo]
    return {
        "versao": 1,
        "alvo": alvo,
        "distancia": _arredondar_camera(estado.distancia, "distancia"),
        "azimute": _arredondar_camera(estado.azimute, "azimute"),
        "elevacao": _arredondar_camera(estado.elevacao, "elevacao"),
        "fov": _arredondar_camera(estado.fov, "fov"),
    }


def restaurar_camera(dados: dict[str, Any]) -> EstadoCamera:
    """Restaura `EstadoCamera` a partir de dict JSON puro."""
    if not isinstance(dados, dict):
        raise EstadoProjetoInvalido("dados de camera devem ser dict")

    chaves = set(dados.keys())
    if chaves != _CHAVES_CAMERA:
        faltantes = sorted(_CHAVES_CAMERA - chaves)
        extras = sorted(chaves - _CHAVES_CAMERA, key=repr)
        raise EstadoProjetoInvalido(
            f"chaves de camera invalidas (faltantes={faltantes}, extras={extras})"
        )

    versao = dados["versao"]
    if isinstance(versao, bool) or not isinstance(versao, int) or versao != 1:
        raise EstadoProjetoInvalido(f"versao de camera invalida: {versao!r}")

    alvo_bruto = dados["alvo"]
    if not isinstance(alvo_bruto, list) or len(alvo_bruto) != 3:
        raise EstadoProjetoInvalido("alvo deve ser lista de 3 numeros")
    alvo = (
        _numero_finito(alvo_bruto[0], "alvo[0]"),
        _numero_finito(alvo_bruto[1], "alvo[1]"),
        _numero_finito(alvo_bruto[2], "alvo[2]"),
    )

    distancia = _numero_finito(dados["distancia"], "distancia")
    if distancia <= 0.0:
        raise EstadoProjetoInvalido(f"distancia deve ser > 0: {distancia!r}")

    azimute = _numero_finito(dados["azimute"], "azimute")

    elevacao = _numero_finito(dados["elevacao"], "elevacao")
    if abs(elevacao) >= 90.0:
        raise EstadoProjetoInvalido(f"abs(elevacao) deve ser < 90: {elevacao!r}")

    fov = _numero_finito(dados["fov"], "fov")
    if not (0.0 < fov < 180.0):
        raise EstadoProjetoInvalido(f"fov deve estar em (0, 180): {fov!r}")

    return EstadoCamera(
        alvo=alvo,
        distancia=distancia,
        azimute=azimute,
        elevacao=elevacao,
        fov=fov,
    )


def _validar_versao_e_chaves(
    dados: Any, chaves_esperadas: frozenset[str], contexto: str
) -> None:
    if not isinstance(dados, dict):
        raise EstadoProjetoInvalido(f"dados de {contexto} devem ser dict")
    chaves = set(dados.keys())
    if chaves != chaves_esperadas:
        faltantes = sorted(chaves_esperadas - chaves)
        extras = sorted(chaves - chaves_esperadas, key=repr)
        raise EstadoProjetoInvalido(
            f"chaves de {contexto} invalidas (faltantes={faltantes}, extras={extras})"
        )
    versao = dados["versao"]
    if isinstance(versao, bool) or not isinstance(versao, int) or versao != 1:
        raise EstadoProjetoInvalido(f"versao de {contexto} invalida: {versao!r}")


def _validar_caixa_corte(caixa: Any) -> dict[str, list[float]] | None:
    if caixa is None:
        return None
    if not isinstance(caixa, dict) or set(caixa.keys()) != _CHAVES_CAIXA:
        raise EstadoProjetoInvalido("caixa de corte deve ser dict com chaves min e max")
    resultado: dict[str, list[float]] = {}
    for chave in ("min", "max"):
        vetor = caixa[chave]
        if not isinstance(vetor, list) or len(vetor) != 3:
            raise EstadoProjetoInvalido(f"caixa[{chave}] deve ser lista de 3 numeros")
        resultado[chave] = [
            _arredondar_camera(v, f"caixa[{chave}][{i}]") for i, v in enumerate(vetor)
        ]
    for i, (vmin, vmax) in enumerate(zip(resultado["min"], resultado["max"])):
        if not (vmin < vmax):
            raise EstadoProjetoInvalido(
                f"caixa min[{i}]={vmin} deve ser menor que max[{i}]={vmax}"
            )
    return resultado


def _validar_plano_corte(plano: Any) -> list[float] | None:
    if plano is None:
        return None
    if not isinstance(plano, (list, tuple)) or len(plano) != 4:
        raise EstadoProjetoInvalido("plano de corte deve ser lista de 4 numeros")
    valores = [_arredondar_camera(v, f"plano[{i}]") for i, v in enumerate(plano)]
    if valores[0] == 0.0 and valores[1] == 0.0 and valores[2] == 0.0:
        raise EstadoProjetoInvalido("normal do plano de corte nao pode ser nula")
    return valores


def _normalizar_corte(
    ativo: Any, modo: Any, caixa: Any, plano: Any
) -> dict[str, Any]:
    if not isinstance(ativo, bool):
        raise EstadoProjetoInvalido(f"ativo deve ser bool: {ativo!r}")
    if not isinstance(modo, str) or modo not in _MODOS_CORTE:
        raise EstadoProjetoInvalido(f"modo de corte invalido: {modo!r}")
    caixa_norm = _validar_caixa_corte(caixa)
    plano_norm = _validar_plano_corte(plano)
    if modo == "caixa" and caixa_norm is None:
        raise EstadoProjetoInvalido("modo 'caixa' exige bloco caixa nao nulo")
    if modo == "plano" and plano_norm is None:
        raise EstadoProjetoInvalido("modo 'plano' exige bloco plano nao nulo")
    return {
        "versao": 1,
        "ativo": ativo,
        "modo": modo,
        "caixa": caixa_norm,
        "plano": plano_norm,
    }


def capturar_corte(
    ativo: bool,
    modo: str,
    caixa: dict[str, list[float]] | None = None,
    plano: list[float] | None = None,
) -> dict[str, Any]:
    """Captura o estado de corte como dict JSON puro."""
    return _normalizar_corte(ativo, modo, caixa, plano)


def validar_corte(dados: dict[str, Any]) -> dict[str, Any]:
    """Valida e normaliza um dict de estado de corte."""
    _validar_versao_e_chaves(dados, _CHAVES_CORTE, "corte")
    return _normalizar_corte(
        dados["ativo"], dados["modo"], dados["caixa"], dados["plano"]
    )


def _normalizar_preferencias_projeto(
    unidade_comprimento: Any, atalhos: Any
) -> dict[str, Any]:
    if unidade_comprimento is not None and (
        not isinstance(unidade_comprimento, str)
        or unidade_comprimento not in _UNIDADES_COMPRIMENTO
    ):
        raise EstadoProjetoInvalido(
            f"unidade_comprimento invalida: {unidade_comprimento!r}"
        )
    if not isinstance(atalhos, dict):
        raise EstadoProjetoInvalido("atalhos deve ser dict")
    for cmd, cod in atalhos.items():
        if not isinstance(cmd, str):
            raise EstadoProjetoInvalido(f"comando de atalho deve ser str: {cmd!r}")
        if not isinstance(cod, str) or _RE_ATALHO.fullmatch(cod) is None:
            raise EstadoProjetoInvalido(f"codigo de atalho invalido: {cod!r}")
    atalhos_norm = {cmd: atalhos[cmd] for cmd in sorted(atalhos)}
    return {
        "versao": 1,
        "unidade_comprimento": unidade_comprimento,
        "atalhos": atalhos_norm,
    }


def _normalizar_preferencias(dados: Any) -> dict[str, Any]:
    """Aceita v1 e v2 e devolve cada uma no formato em que veio."""
    versao = dados.get("versao") if isinstance(dados, dict) else None
    if type(versao) is not int or versao != 2:
        _validar_versao_e_chaves(dados, _CHAVES_PREFERENCIAS, "preferencias")
        return _normalizar_preferencias_projeto(dados["unidade_comprimento"], dados["atalhos"])
    if set(dados) != _CHAVES_PREFERENCIAS_V2:
        raise EstadoProjetoInvalido("chaves de preferencias v2 invalidas")
    for chave, validas in (("unidade_area", _UNIDADES_AREA), ("unidade_volume", _UNIDADES_VOLUME)):
        if dados[chave] is not None and (not isinstance(dados[chave], str) or dados[chave] not in validas):
            raise EstadoProjetoInvalido(f"{chave} invalida: {dados[chave]!r}")
    casas = dados["casas"]
    if not isinstance(casas, dict) or set(casas) != set(_GRANDEZAS):
        raise EstadoProjetoInvalido("casas deve ter comprimento, area e volume")
    for g, n in casas.items():
        if n is not None and (type(n) is not int or not 0 <= n <= 6):
            raise EstadoProjetoInvalido(f"casas[{g}] deve ser int 0..6 ou None: {n!r}")
    v1 = _normalizar_preferencias_projeto(dados["unidade_comprimento"], dados["atalhos"])
    return {"versao": 2, "unidade_comprimento": v1["unidade_comprimento"], "unidade_area": dados["unidade_area"],
            "unidade_volume": dados["unidade_volume"], "casas": {g: casas[g] for g in _GRANDEZAS},
            "atalhos": v1["atalhos"]}


def capturar_preferencias_projeto(
    unidade_comprimento: str | None, atalhos: dict[str, str]
) -> dict[str, Any]:
    """Captura as preferencias do projeto como dict JSON puro."""
    return _normalizar_preferencias_projeto(unidade_comprimento, atalhos)


def validar_preferencias_projeto(
    dados: dict[str, Any], *, globais: dict[str, str]
) -> dict[str, Any]:
    """Valida preferencias do projeto contra o mapa de atalhos globais."""
    norm = _normalizar_preferencias(dados)
    if not isinstance(globais, dict):
        raise EstadoProjetoInvalido("globais deve ser dict")
    for cmd in norm["atalhos"]:
        if cmd not in globais:
            raise EstadoProjetoInvalido(
                f"comando inexistente nos atalhos globais: {cmd!r}"
            )
    efetivos = {**globais, **norm["atalhos"]}
    vistos: set[str] = set()
    for cod in efetivos.values():
        if cod in vistos:
            raise EstadoProjetoInvalido(
                f"conflito de codigo de atalho nos efetivos: {cod!r}"
            )
        vistos.add(cod)
    return norm


@dataclass(frozen=True)
class EstadoProjeto:
    """Snapshot serializavel e imutavel do estado do projeto."""

    visibilidade: dict[str, Any]
    camera: dict[str, Any] | None
    corte: dict[str, Any] | None
    preferencias: dict[str, Any] | None
    guids_fora_modelo: tuple[str, ...] = ()
    avisos: tuple[str, ...] = ()


def _validar_preferencias_estrutural(dados: Any) -> dict[str, Any]:
    norm = _normalizar_preferencias(dados)
    vistos: set[str] = set()
    for cod in norm["atalhos"].values():
        if cod in vistos:
            raise EstadoProjetoInvalido(f"conflito de codigo de atalho: {cod!r}")
        vistos.add(cod)
    return norm


def _validar_classe_lateral(classe: Any) -> str:
    if not isinstance(classe, str) or _RE_CLASSE.fullmatch(classe) is None:
        raise EstadoProjetoInvalido(f"Classe IFC invalida para id do Lateral: {classe!r}")
    return classe


def _montar_colecao_visibilidade(vis: dict[str, Any]) -> dict[str, Any]:
    ocultos, categorias, isolados, transparentes = _validar_dados_visibilidade(vis)
    colecao: dict[str, Any] = {}
    for guid in sorted(set(ocultos)):
        colecao[f"elem_{codificar_guid_id(guid)}"] = {"guid": guid}
    for classe in sorted(set(categorias)):
        _validar_classe_lateral(classe)
        colecao[f"cat_{classe}"] = {"classe": classe}
    for guid in sorted(transparentes):
        colecao[f"transp_{codificar_guid_id(guid)}"] = {
            "guid": guid,
            "alfa": transparentes[guid],
        }
    if isolados is not None:
        guids_iso = sorted(set(isolados))
        for guid in guids_iso:
            codificar_guid_id(guid)
        colecao["isolamento"] = {"guids": guids_iso}
    return colecao


def gravar_estado_no_lateral(lateral: Lateral, estado: EstadoProjeto) -> Lateral:
    """Valida `estado` e devolve um novo `Lateral` com as colecoes de estado substituidas."""
    if not isinstance(lateral, Lateral):
        raise EstadoProjetoInvalido("lateral deve ser instancia de Lateral")
    if not isinstance(estado, EstadoProjeto):
        raise EstadoProjetoInvalido("estado deve ser instancia de EstadoProjeto")

    vis_col = _montar_colecao_visibilidade(estado.visibilidade)
    if estado.camera is None:
        camera_norm = None
    else:
        camera_norm = capturar_camera(restaurar_camera(estado.camera))
        restaurar_camera(camera_norm)
    corte_norm = None if estado.corte is None else validar_corte(estado.corte)
    prefs_norm = (
        None
        if estado.preferencias is None
        else _validar_preferencias_estrutural(estado.preferencias)
    )

    objetos: dict[str, dict[str, Any]] = {}
    for col in lateral.colecoes():
        if col in _COLECOES_ESTADO:
            continue
        objetos[col] = {
            ident: lateral.obter(col, ident) for ident in lateral.ids(col)
        }

    if vis_col:
        objetos["visibilidade"] = vis_col
    if camera_norm is not None:
        objetos["camera"] = {"atual": camera_norm}
    if corte_norm is not None:
        objetos["corte"] = {"atual": corte_norm}
    if prefs_norm is not None:
        objetos["preferencias_projeto"] = {"atual": prefs_norm}

    return Lateral(objetos)


def _exigir_chaves_exatas(
    corpo: Any, esperadas: frozenset[str], contexto: str
) -> dict[str, Any]:
    if not isinstance(corpo, dict) or set(corpo.keys()) != esperadas:
        raise EstadoProjetoInvalido(f"entrada malformada em {contexto}")
    return corpo


def _ler_visibilidade_do_lateral(
    lateral: Lateral,
) -> tuple[dict[str, Any], set[str]]:
    ocultos: list[str] = []
    categorias: list[str] = []
    isolados: list[str] | None = None
    transparentes: dict[str, float] = {}
    guids_vis: set[str] = set()

    for ident in lateral.ids("visibilidade"):
        corpo = lateral.obter("visibilidade", ident)
        if ident.startswith("elem_"):
            obj = _exigir_chaves_exatas(corpo, frozenset({"guid"}), ident)
            guid = obj["guid"]
            if ident != f"elem_{codificar_guid_id(guid)}":
                raise EstadoProjetoInvalido(f"id {ident!r} nao bate com guid {guid!r}")
            ocultos.append(guid)
            guids_vis.add(guid)
        elif ident.startswith("cat_"):
            obj = _exigir_chaves_exatas(corpo, frozenset({"classe"}), ident)
            classe = _validar_classe_lateral(obj["classe"])
            if ident != f"cat_{classe}":
                raise EstadoProjetoInvalido(f"id {ident!r} nao bate com classe {classe!r}")
            categorias.append(classe)
        elif ident.startswith("transp_"):
            obj = _exigir_chaves_exatas(corpo, frozenset({"guid", "alfa"}), ident)
            guid = obj["guid"]
            if ident != f"transp_{codificar_guid_id(guid)}":
                raise EstadoProjetoInvalido(f"id {ident!r} nao bate com guid {guid!r}")
            alfa = _numero_finito(obj["alfa"], f"{ident}.alfa")
            if not (0.0 < alfa <= 1.0):
                raise EstadoProjetoInvalido(f"alfa fora de (0, 1]: {alfa!r}")
            transparentes[guid] = alfa
            guids_vis.add(guid)
        elif ident == "isolamento":
            obj = _exigir_chaves_exatas(corpo, frozenset({"guids"}), ident)
            guids_iso = _lista_textos(obj["guids"], "isolamento.guids")
            for guid in guids_iso:
                codificar_guid_id(guid)
            isolados = sorted(set(guids_iso))
            guids_vis.update(isolados)
        else:
            raise EstadoProjetoInvalido(f"entrada desconhecida em visibilidade: {ident!r}")

    visibilidade = {
        "versao": 1,
        "ocultos": sorted(ocultos),
        "categorias_ocultas": sorted(categorias),
        "isolados": isolados,
        "transparentes": {g: transparentes[g] for g in sorted(transparentes)},
    }
    return visibilidade, guids_vis


def _ler_bloco_atual(lateral: Lateral, colecao: str) -> dict[str, Any] | None:
    ids = lateral.ids(colecao)
    if not ids:
        return None
    if ids != ["atual"]:
        raise EstadoProjetoInvalido(f"colecao {colecao!r} deve conter apenas id 'atual'")
    return lateral.obter(colecao, "atual")


def ler_estado_do_lateral(
    lateral: Lateral, guids_modelo: Iterable[str] | None = None
) -> EstadoProjeto:
    """Le e valida o estado do projeto a partir de `lateral`, sinalizando GUIDs ausentes."""
    if not isinstance(lateral, Lateral):
        raise EstadoProjetoInvalido("lateral deve ser instancia de Lateral")

    visibilidade, guids_vis = _ler_visibilidade_do_lateral(lateral)

    cam_bruto = _ler_bloco_atual(lateral, "camera")
    camera = (
        None
        if cam_bruto is None
        else capturar_camera(restaurar_camera(cam_bruto))
    )

    corte_bruto = _ler_bloco_atual(lateral, "corte")
    corte = None if corte_bruto is None else validar_corte(corte_bruto)

    prefs_bruto = _ler_bloco_atual(lateral, "preferencias_projeto")
    preferencias = (
        None if prefs_bruto is None else _validar_preferencias_estrutural(prefs_bruto)
    )

    if guids_modelo is None:
        guids_fora: tuple[str, ...] = ()
        avisos: tuple[str, ...] = ()
    else:
        modelo_set = set(guids_modelo)
        guids_fora = tuple(sorted(g for g in guids_vis if g not in modelo_set))
        avisos = tuple(f"Elemento ausente no modelo: {g}" for g in guids_fora)

    return EstadoProjeto(
        visibilidade=visibilidade,
        camera=camera,
        corte=corte,
        preferencias=preferencias,
        guids_fora_modelo=guids_fora,
        avisos=avisos,
    )


def ler_unidades(lateral: Lateral) -> dict[str, Any]:
    """Unidades e casas do projeto (v1 migra com area, volume e casas None; sem bloco, tudo None)."""
    bruto = _ler_bloco_atual(lateral, "preferencias_projeto")
    p = {} if bruto is None else _normalizar_preferencias(bruto)
    return {"unidade_comprimento": p.get("unidade_comprimento"), "unidade_area": p.get("unidade_area"),
            "unidade_volume": p.get("unidade_volume"), "casas": p.get("casas", dict.fromkeys(_GRANDEZAS))}


def definir_unidades(historico: Any, esc: Any, lateral: Lateral, unidades: dict[str, Any]) -> dict[str, Any]:
    """Grava o bloco v2 (atalhos preservados) num passo fora do Ctrl+Z; invalido nao muda nada."""
    if not isinstance(unidades, dict) or set(unidades) != {"unidade_comprimento", "unidade_area", "unidade_volume", "casas"}:
        raise EstadoProjetoInvalido("unidades deve ter unidade_comprimento, unidade_area, unidade_volume e casas")
    atual = lateral.obter("preferencias_projeto", "atual")
    novo = _normalizar_preferencias({**unidades, "versao": 2, "atalhos": (atual or {}).get("atalhos", {})})
    with historico.transacao(esc, desfazivel=False) as t:
        (t.lado.criar if atual is None else t.lado.alterar)("preferencias_projeto", "atual", novo)
    return unidades
