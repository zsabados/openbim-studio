# SPDX-License-Identifier: AGPL-3.0-or-later
"""Motor puro da ficha de propriedades e combinacao de selecao multipla.

Modulo puro: le um `ifcopenshell.file`, sem Qt e sem obimcore. Opera apenas
sobre o elemento consultado (sem varrer o modelo inteiro) e nunca altera o modelo.
"""
from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass

import ifcopenshell.util.element as ifc_elem
import ifcopenshell.util.unit as ifc_unit

from openbim_app.nomes_classes import nome_classe_pt
from openbim_app.unidades import converter, numero

_UNIDADES_QTO_METRO = {
    "IfcQuantityLength": "m",
    "IfcQuantityArea": "m²",
    "IfcQuantityVolume": "m³",
    "IfcQuantityWeight": "kg",
    "IfcQuantityCount": "",
    "IfcQuantityTime": "",
}

_TIPO_VALOR_PARA_UNIDADE = {
    "IfcLengthMeasure": "LENGTHUNIT",
    "IfcPositiveLengthMeasure": "LENGTHUNIT",
    "IfcAreaMeasure": "AREAUNIT",
    "IfcVolumeMeasure": "VOLUMEUNIT",
    "IfcPlaneAngleMeasure": "PLANEANGLEUNIT",
    "IfcPositivePlaneAngleMeasure": "PLANEANGLEUNIT",
    "IfcMassMeasure": "MASSUNIT",
    "IfcTimeMeasure": "TIMEUNIT",
}

# medida -> potencia do comprimento (o que a unidade escolhida converte)
_POTENCIA = {
    "IfcLengthMeasure": 1, "IfcPositiveLengthMeasure": 1, "IfcNonNegativeLengthMeasure": 1, "IfcQuantityLength": 1,
    "IfcAreaMeasure": 2, "IfcQuantityArea": 2,
    "IfcVolumeMeasure": 3, "IfcQuantityVolume": 3,
}

_ORDEM_PRIORITARIA = {
    "identificacao": 0,
    "posicao": 1,
    "dimensions": 2,
    "dimensoes": 2,
    "identity data": 3,
    "other": 4,
}
_VALORES_NAO_REPETIDOS = frozenset({"-", "Sim", "Não"})


def _normalizar_nome_grupo(texto: str) -> str:
    """Remove acentos e normaliza caixa para comparar nomes de grupo."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()


def grupo_prioritario(grupo: Grupo) -> bool:
    """Retorna True se o grupo pertence a lista fixa de grupos prioritarios."""
    return _normalizar_nome_grupo(grupo.nome) in _ORDEM_PRIORITARIA


def ordenar_grupos(grupos) -> tuple[Grupo, ...]:
    """Ordena grupos colocando os prioritarios na ordem fixa e mantendo o resto estavel."""
    return tuple(sorted(grupos, key=lambda g: _ORDEM_PRIORITARIA.get(_normalizar_nome_grupo(g.nome), 5)))


def remover_repetidas(grupos) -> tuple[Grupo, ...]:
    """Remove linhas com texto repetido ja exibido antes, descartando grupos vazios."""
    vistos: set[str] = set()
    resultado: list[Grupo] = []
    for grupo in grupos:
        linhas_mantidas: list[Linha] = []
        for linha in grupo.linhas:
            elegivel = (
                not linha.unidade
                and linha.valor not in _VALORES_NAO_REPETIDOS
                and any(c.isalpha() for c in linha.valor)
            )
            if elegivel:
                chave = "".join(linha.valor.split())  # espacos nao contam: "A: B" repete "A:B"
                if chave in vistos:
                    continue
                vistos.add(chave)
            linhas_mantidas.append(linha)
        if linhas_mantidas:
            resultado.append(Grupo(grupo.nome, tuple(linhas_mantidas), grupo.categoria))
    return tuple(resultado)


@dataclass(frozen=True)
class Linha:
    """Uma linha de propriedade ou quantidade na ficha."""

    nome: str
    valor: str
    unidade: str = ""
    origem: str = "elemento"  # "elemento" | "tipo"


@dataclass(frozen=True)
class Grupo:
    """Grupo de linhas na ficha (identificacao, tipo, pset, qto, material ou posicao)."""

    nome: str
    linhas: tuple[Linha, ...]
    categoria: str  # identificacao | tipo | pset | qto | material | posicao


@dataclass(frozen=True)
class Ficha:
    """Ficha completa de propriedades de um elemento ou combinacao de elementos."""

    guid: str
    nome: str
    classe: str
    classe_pt: str
    grupos: tuple[Grupo, ...]
    tipo_nome: str = ""
    tipo_contagem: int = 0


def _formatar_valor(valor) -> str:
    """Formata valor IFC para exibicao em portugues."""
    if valor is None or valor == "":
        return "-"
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        if math.isfinite(valor) and valor.is_integer():
            return str(int(valor))
        texto = f"{valor:.4f}".rstrip("0").rstrip(".")
        return texto.replace(".", ",")
    if isinstance(valor, (list, tuple)):
        return "; ".join(_formatar_valor(v) for v in valor) if valor else "-"
    return str(valor)


def _unidade_quantidade(classe_qto: str | None, unidade_proj) -> str:
    """Determina a unidade de exibicao para uma quantidade IFC."""
    if classe_qto in ("IfcQuantityCount", "IfcQuantityTime"):
        return ""
    if unidade_proj is None or getattr(unidade_proj, "Name", None) == "METRE":
        return _UNIDADES_QTO_METRO.get(classe_qto or "", "")
    return str(getattr(unidade_proj, "Name", "") or "")


def _unidade_por_tipo(value_type: str | None, modelo_ou_unidades) -> str:
    """Determina o simbolo da unidade do projeto para um tipo de valor IFC."""
    tipo_unidade = _TIPO_VALOR_PARA_UNIDADE.get(value_type or "")
    if not tipo_unidade or modelo_ou_unidades is None:
        return ""
    if isinstance(modelo_ou_unidades, dict):
        unidade_ou_simbolo = modelo_ou_unidades.get(tipo_unidade)
        if isinstance(unidade_ou_simbolo, str):
            return unidade_ou_simbolo
        unidade = unidade_ou_simbolo
    else:
        unidade = ifc_unit.get_project_unit(modelo_ou_unidades, tipo_unidade)
    if unidade is None:
        return ""
    simbolo = ifc_unit.get_unit_symbol(unidade)
    if not simbolo or "?" in simbolo:
        return ""
    return simbolo.replace("m2", "m²").replace("m3", "m³")


def _medida(modelo, info: dict, medida: str | None, unidade) -> tuple[str, str] | None:
    """(valor, simbolo) na unidade escolhida; None se nao ha unidade ou nao e comprimento, area ou volume."""
    potencia, valor = _POTENCIA.get(medida or ""), info.get("value")
    if unidade is None or potencia is None or not isinstance(valor, (int, float)):
        return None
    simbolo, fator, casas = unidade[("comprimento", "area", "volume")[potencia - 1]]
    propria = getattr(modelo.by_id(info["id"]), "Unit", None)  # Unit da propriedade vence a do projeto
    tipo_unidade = ("LENGTHUNIT", "AREAUNIT", "VOLUMEUNIT")[potencia - 1]
    origem = ifc_unit.get_unit_scale(propria) if propria else ifc_unit.calculate_unit_scale(modelo, tipo_unidade)
    return numero(converter(valor, origem, fator), simbolo, casas), simbolo


def _grupo_identificacao(elem, classe: str) -> Grupo:
    """Monta o grupo Identificação com atributos basicos do elemento."""
    linhas = [
        Linha("Nome", _formatar_valor(getattr(elem, "Name", None)), "", "elemento"),
        Linha("Descrição", _formatar_valor(getattr(elem, "Description", None)), "", "elemento"),
        Linha("GlobalId", _formatar_valor(getattr(elem, "GlobalId", None)), "", "elemento"),
        Linha("Classe IFC", classe, "", "elemento"),
    ]
    for attr in ("ObjectType", "Tag"):
        if hasattr(elem, attr):
            linhas.append(Linha(attr, _formatar_valor(getattr(elem, attr)), "", "elemento"))
    return Grupo("Identificação", tuple(linhas), "identificacao")


def _grupos_psets(elem, tipo, modelo=None, unidade=None) -> list[Grupo]:
    """Monta grupos de Psets mesclando tipo (base) e elemento (prioritario)."""
    psets_tipo = ifc_elem.get_psets(tipo, psets_only=True, should_inherit=False, verbose=True) if tipo else {}
    psets_elem = ifc_elem.get_psets(elem, psets_only=True, should_inherit=False, verbose=True)
    nomes = list(dict.fromkeys([*psets_tipo.keys(), *psets_elem.keys()]))
    cache_unidades: dict[str | None, str] = {}
    grupos: list[Grupo] = []
    for nome_pset in nomes:
        props: dict[str, Linha] = {}
        for origem, fonte in (("tipo", psets_tipo), ("elemento", psets_elem)):
            for chave, info in fonte.get(nome_pset, {}).items():
                if chave == "id":
                    continue
                if isinstance(info, dict):
                    val = _formatar_valor(info.get("value"))
                    vtype = info.get("value_type")
                    if vtype not in cache_unidades:
                        cache_unidades[vtype] = _unidade_por_tipo(vtype, modelo)
                    simbolo = cache_unidades[vtype]
                    val, simbolo = _medida(modelo, info, vtype, unidade) or (val, simbolo)
                else:
                    val, simbolo = _formatar_valor(info), ""
                props[chave] = Linha(chave, val, simbolo, origem)
        if props:
            grupos.append(Grupo(nome_pset, tuple(props.values()), "pset"))
    return grupos


def _ler_qtos(elem) -> dict:
    """Le as quantidades; a biblioteca quebra (KeyError 'class') em quantidade complexa com verbose=True."""
    try:
        return ifc_elem.get_psets(elem, qtos_only=True, should_inherit=False, verbose=True)
    except KeyError:
        try:
            return ifc_elem.get_psets(elem, qtos_only=True, should_inherit=False)
        except KeyError:
            return {}


def _grupos_qtos(elem, tipo, unidade_proj, modelo=None, unidade=None) -> list[Grupo]:
    """Monta grupos de quantidades (Qto) com suas respectivas unidades."""
    qtos_tipo = _ler_qtos(tipo) if tipo else {}
    qtos_elem = _ler_qtos(elem)
    nomes = list(dict.fromkeys([*qtos_tipo.keys(), *qtos_elem.keys()]))
    grupos: list[Grupo] = []
    for nome_qto in nomes:
        props: dict[str, Linha] = {}
        for origem, fonte in (("tipo", qtos_tipo), ("elemento", qtos_elem)):
            for chave, info in fonte.get(nome_qto, {}).items():
                if chave == "id":
                    continue
                if isinstance(info, dict):
                    val = _formatar_valor(info.get("value"))
                    simbolo = _unidade_quantidade(info.get("class"), unidade_proj)
                    val, simbolo = _medida(modelo, info, info.get("class"), unidade) or (val, simbolo)
                else:
                    val, simbolo = _formatar_valor(info), ""
                props[chave] = Linha(chave, val, simbolo, origem)
        if props:
            grupos.append(Grupo(nome_qto, tuple(props.values()), "qto"))
    return grupos


def _grupo_material(elem, modelo=None, unidade=None) -> Grupo | None:
    """Monta o grupo Material a partir do elemento ou herdado do tipo."""
    mat_elem = ifc_elem.get_material(elem, should_skip_usage=True, should_inherit=False)
    mat = mat_elem if mat_elem is not None else ifc_elem.get_material(elem, should_skip_usage=True, should_inherit=True)
    if mat is None:
        return None
    origem = "elemento" if mat_elem is not None else "tipo"
    linhas: list[Linha] = []

    if mat.is_a("IfcMaterial"):
        linhas.append(Linha("Nome", _formatar_valor(getattr(mat, "Name", None)), "", origem))
    elif mat.is_a("IfcMaterialLayerSet"):
        if getattr(mat, "LayerSetName", None):
            linhas.append(Linha("Nome", _formatar_valor(mat.LayerSetName), "", origem))
        for idx, camada in enumerate(getattr(mat, "MaterialLayers", None) or (), 1):
            mat_cam = getattr(camada, "Material", None)
            nome_cam = _formatar_valor(getattr(mat_cam, "Name", None) if mat_cam else None)
            bruta = getattr(camada, "LayerThickness", None)
            esp, simbolo = _formatar_valor(bruta), ""
            if unidade is not None and bruta is not None:
                simbolo, metros, casas = unidade["comprimento"]
                esp = numero(converter(bruta, ifc_unit.calculate_unit_scale(modelo), metros), simbolo, casas)
            # simbolo no campo da unidade: remover_repetidas nao some com camadas que arredondam igual
            linhas.append(Linha(f"Camada {idx}", f"{nome_cam}, {esp}", simbolo, origem))
    elif mat.is_a("IfcMaterialConstituentSet"):
        if getattr(mat, "Name", None):
            linhas.append(Linha("Nome", _formatar_valor(mat.Name), "", origem))
        for const in getattr(mat, "MaterialConstituents", None) or ():
            mat_c = getattr(const, "Material", None)
            nome_c = getattr(const, "Name", None) or "Constituinte"
            linhas.append(Linha(nome_c, _formatar_valor(getattr(mat_c, "Name", None) if mat_c else None), "", origem))
    elif mat.is_a("IfcMaterialProfileSet"):
        if getattr(mat, "Name", None):
            linhas.append(Linha("Nome", _formatar_valor(mat.Name), "", origem))
        for idx, prof in enumerate(getattr(mat, "MaterialProfiles", None) or (), 1):
            mat_p = getattr(prof, "Material", None)
            nome_p = getattr(prof, "Name", None) or f"Perfil {idx}"
            linhas.append(Linha(nome_p, _formatar_valor(getattr(mat_p, "Name", None) if mat_p else None), "", origem))
    elif mat.is_a("IfcMaterialList"):
        nomes = [getattr(m, "Name", None) for m in (getattr(mat, "Materials", None) or ()) if getattr(m, "Name", None)]
        if nomes:
            linhas.append(Linha("Nome", _formatar_valor(nomes), "", origem))

    return Grupo("Material", tuple(linhas), "material") if linhas else None


def _grupo_posicao(elem, modelo=None, unidade=None) -> Grupo | None:
    """Monta o grupo Posição com pavimento e conteiner espacial."""
    cont = ifc_elem.get_container(elem)
    pav = ifc_elem.get_container(elem, ifc_class="IfcBuildingStorey")
    linhas: list[Linha] = []
    if pav is not None:
        linhas.append(Linha("Pavimento", _formatar_valor(getattr(pav, "Name", None)), "", "elemento"))
    if cont is not None and not cont.is_a("IfcBuildingStorey"):
        linhas.append(Linha("Contêiner", _formatar_valor(getattr(cont, "Name", None)), "", "elemento"))
    if unidade is not None and elem.is_a("IfcBuildingStorey") and elem.Elevation is not None:
        simbolo, metros, casas = unidade["comprimento"]
        cota = numero(converter(elem.Elevation, ifc_unit.calculate_unit_scale(modelo), metros), simbolo, casas)
        if not cota.startswith("-") and cota.strip("0,"):
            cota = "+" + cota
        linhas.append(Linha("Cota", cota, simbolo, "elemento"))
    return Grupo("Posição", tuple(linhas), "posicao") if linhas else None


def ficha_propriedades(modelo, guid: str, unidade: tuple[str, float] | dict | None = None) -> Ficha | None:
    """Constroi a ficha de propriedades para o elemento identificado por `guid`.

    `unidade`: retorno de `unidades.escolhas` (comprimento, area e volume com unidade e casas) ou de
    `unidades.unidade_mostrada` (so comprimento; area e volume na mesma unidade, casas padrao); None = como no arquivo.
    """
    if isinstance(unidade, tuple):
        s, m = unidade
        unidade = {"comprimento": (s, m, None), "area": (s + "²", m**2, None), "volume": (s + "³", m**3, None)}
    try:
        elem = modelo.by_guid(guid)
    except Exception:
        return None
    if elem is None:
        return None

    classe = elem.is_a()
    nome = getattr(elem, "Name", None) or classe
    grupos: list[Grupo] = [_grupo_identificacao(elem, classe)]

    tipo = ifc_elem.get_type(elem)
    if tipo == elem:
        tipo = None
    tipo_nome = ""
    tipo_contagem = 0
    if tipo is not None:
        tipo_nome = getattr(tipo, "Name", None) or ""
        tipo_contagem = len(ifc_elem.get_types(tipo))
        grupos.append(Grupo("Tipo", (
            Linha("Nome", _formatar_valor(getattr(tipo, "Name", None)), "", "tipo"),
            Linha("Classe IFC", tipo.is_a(), "", "tipo"),
        ), "tipo"))

    grupos.extend(_grupos_psets(elem, tipo, modelo, unidade))
    unidade_proj = ifc_unit.get_project_unit(modelo, "LENGTHUNIT")
    grupos.extend(_grupos_qtos(elem, tipo, unidade_proj, modelo, unidade))

    if (g_mat := _grupo_material(elem, modelo, unidade)) is not None:
        grupos.append(g_mat)
    if (g_pos := _grupo_posicao(elem, modelo, unidade)) is not None:
        grupos.append(g_pos)

    return Ficha(
        guid=getattr(elem, "GlobalId", None) or guid,
        nome=nome,
        classe=classe,
        classe_pt=nome_classe_pt(classe),
        grupos=remover_repetidas(ordenar_grupos(grupos)),
        tipo_nome=tipo_nome,
        tipo_contagem=tipo_contagem,
    )


def combinar_fichas(fichas: list[Ficha] | tuple[Ficha, ...]) -> Ficha:
    """Combina varias fichas mantendo apenas grupos e linhas presentes em todas."""
    if not fichas:
        return Ficha("", "0 selecionados", "", "", ())

    primeira = fichas[0]
    classes = {f.classe for f in fichas}
    classes_pt = {f.classe_pt for f in fichas}
    mapas_grupos = [{(g.nome, g.categoria): {l.nome: l for l in g.linhas} for g in f.grupos} for f in fichas]

    grupos_comb: list[Grupo] = []
    for g0 in primeira.grupos:
        chave = (g0.nome, g0.categoria)
        if not all(chave in mg for mg in mapas_grupos[1:]):
            continue
        linhas_comb: list[Linha] = []
        for l0 in g0.linhas:
            correspondentes = [mg[chave].get(l0.nome) for mg in mapas_grupos]
            if any(c is None for c in correspondentes):
                continue
            valores = {c.valor for c in correspondentes}
            unidades = {c.unidade for c in correspondentes}
            origens = {c.origem for c in correspondentes}
            linhas_comb.append(Linha(
                nome=l0.nome,
                valor=l0.valor if len(valores) == 1 else "Vários valores",
                unidade=l0.unidade if len(unidades) == 1 else "",
                origem=l0.origem if len(origens) == 1 else "elemento",
            ))
        if linhas_comb:
            grupos_comb.append(Grupo(g0.nome, tuple(linhas_comb), g0.categoria))

    tipos_nome = {f.tipo_nome for f in fichas}
    tipos_contagem = {f.tipo_contagem for f in fichas}
    tipo_nome = primeira.tipo_nome if len(tipos_nome) == 1 else ""
    tipo_contagem = primeira.tipo_contagem if tipo_nome and len(tipos_contagem) == 1 else 0

    return Ficha(
        guid="",
        nome=f"{len(fichas)} selecionados",
        classe=primeira.classe if len(classes) == 1 else "",
        classe_pt=primeira.classe_pt if len(classes_pt) == 1 else "Vários tipos",
        grupos=tuple(grupos_comb),
        tipo_nome=tipo_nome,
        tipo_contagem=tipo_contagem,
    )
