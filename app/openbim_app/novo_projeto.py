# SPDX-License-Identifier: AGPL-3.0-or-later
"""Modelo de projeto como dado: formato, leitura e validacao (JSON em `modelos_projeto/`).

Um texto do modelo e uma string ou um objeto {idioma: texto} com `en`; `texto` escolhe o idioma.
`elevation` e sempre em metros.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
import uuid
from dataclasses import dataclass, fields
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import numpy

from openbim_app import caminhos, diario, gravacao_atomica, gravacao_par, vistas_ifc
from openbim_app.estado_projeto import _UNIDADES_AREA, _UNIDADES_COMPRIMENTO, _UNIDADES_VOLUME
from openbim_app.lateral import Lateral
from openbim_app.registro import log
from openbim_app.sessao_modelo import SessaoModelo
from openbim_app.transacao import Historico
from openbim_app.trava import ProjetoJaAberto, TravaProjeto

PASTA_MODELOS = Path(__file__).parent / "modelos_projeto"
# lista recomendada de IfcMaterial.Category (buildingSMART)
_CATEGORIAS = ("concrete", "steel", "aluminium", "block", "brick", "stone", "wood", "glass",
               "gypsum", "plastic", "earth")


class ModeloInvalido(ValueError):
    """Arquivo de modelo de projeto ilegivel ou fora do formato."""


class ProjetoJaExiste(FileExistsError):
    """Ja ha `.ifc` ou `.obim` com o nome pedido."""


class DescarteFalhou(OSError):
    """Nao foi possivel renomear a pasta do projeto sem nome para descarte (permissao, antivirus)."""


@dataclass(frozen=True)
class Modelo:
    format: str
    version: int
    name: str | dict
    region: str | None
    schema: str
    length_unit: str
    display_unit: str
    site: str | dict
    building: str | dict
    storeys: tuple[dict, ...]
    materials: tuple[dict, ...]
    plan_views: dict


def texto(valor: str | dict, idioma: str) -> str:
    """Texto no idioma pedido; senao na lingua (`pt`), senao em `en`."""
    if isinstance(valor, str):
        return valor
    return valor.get(idioma) or valor.get(idioma.split("_")[0]) or valor["en"]


def ler_modelo(caminho: str | Path) -> Modelo:
    caminho = Path(caminho)

    def exigir(ok, campo):
        if not ok:
            raise ModeloInvalido(f"{caminho.name}: campo invalido: {campo}")

    def objeto(valor, chaves, campo):
        exigir(isinstance(valor, dict), campo)
        sobra_ou_falta = set(valor) ^ set(chaves)
        exigir(not sobra_ou_falta, f"{campo}: {', '.join(sorted(sobra_ou_falta))}")

    def textual(valor, campo, contem=""):
        exigir(not isinstance(valor, dict) or "en" in valor, campo)
        for t in valor.values() if isinstance(valor, dict) else [valor]:
            exigir(isinstance(t, str) and t.strip() and contem in t, campo)

    def lista(valor, chaves, campo):
        exigir(isinstance(valor, list), campo)
        for item in valor:
            objeto(item, chaves, campo)
            textual(item["name"], f"{campo}.name")
        nomes = [item["name"] for item in valor]
        # unicidade vale em cada idioma, ja com a queda para `en`
        for idioma in {"en"}.union(*(n for n in nomes if isinstance(n, dict))):
            exigir(len({texto(n, idioma) for n in nomes}) == len(nomes), f"{campo}.name repetido")

    try:
        dados = json.loads(caminho.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as err:
        raise ModeloInvalido(f"{caminho.name}: nao foi possivel ler: {err}") from err
    objeto(dados, [f.name for f in fields(Modelo)], "modelo")
    exigir(dados["format"] == "obim-project-template", "format")
    exigir(type(dados["version"]) is int and dados["version"] == 1, "version")
    exigir(dados["schema"] == "IFC4", "schema")
    exigir(dados["length_unit"] in ("MILLIMETRE", "METRE"), "length_unit")
    unidade = dados["display_unit"]
    exigir(isinstance(unidade, str) and unidade in _UNIDADES_COMPRIMENTO, "display_unit")
    regiao = dados["region"]
    exigir(regiao is None or (isinstance(regiao, str) and re.fullmatch("[A-Z]{2}", regiao)), "region")
    for campo in ("name", "site", "building"):
        textual(dados[campo], campo)

    lista(dados["storeys"], ("name", "elevation"), "storeys")
    exigir(1 <= len(dados["storeys"]) <= 50, "storeys")
    anterior = None
    for pavimento in dados["storeys"]:
        cota = pavimento["elevation"]
        # a faixa recusa tambem nan, inf e inteiro que nao cabe em float
        exigir(type(cota) in (int, float) and -sys.float_info.max <= cota <= sys.float_info.max,
               "storeys.elevation")
        exigir(anterior is None or cota > anterior, "storeys.elevation fora de ordem")
        anterior = cota

    lista(dados["materials"], ("name", "category"), "materials")
    for material in dados["materials"]:
        exigir(material["category"] in _CATEGORIAS, "materials.category")

    plantas = dados["plan_views"]
    objeto(plantas, ("name", "scale"), "plan_views")
    textual(plantas["name"], "plan_views.name", contem="{storey}")
    escala = plantas["scale"]
    exigir(isinstance(escala, str) and re.fullmatch("1:[1-9][0-9]*", escala), "plan_views.scale")

    dados["storeys"] = tuple(dados["storeys"])
    dados["materials"] = tuple(dados["materials"])
    return Modelo(**dados)


def listar_modelos(pasta: str | Path | None = None) -> list[Modelo]:
    """Modelos validos da pasta; arquivo ruim fica de fora e vai ao registro."""
    modelos = []
    for caminho in sorted(Path(pasta or PASTA_MODELOS).glob("*.json")):
        try:
            modelos.append(ler_modelo(caminho))
        except ModeloInvalido as err:
            log.warning("Modelo de projeto ignorado: %s", err)
    return modelos


def construir(modelo: Modelo, nome_projeto: str, idioma: str) -> ifcopenshell.file:
    """IFC do projeto novo, em memoria, com GlobalIds novos a cada chamada."""
    f = ifcopenshell.api.run("project.create_file", version=modelo.schema)

    def api(uso, **kw):
        return ifcopenshell.api.run(uso, f, **kw)

    def criar(classe, nome, pai=None):
        obj = api("root.create_entity", ifc_class=classe, name=nome)
        if pai is not None:
            api("aggregate.assign_object", products=[obj], relating_object=pai)
        return obj

    projeto = criar("IfcProject", nome_projeto)
    por_metro, unidade = {"MILLIMETRE": (1000, "MILLIMETERS"), "METRE": (1, "METERS")}[modelo.length_unit]
    api("unit.assign_unit", length={"is_metric": True, "raw": unidade})
    # contextos antes das vistas: `criar_vista` criaria um segundo `Model`
    raiz = api("context.add_context", context_type="Model")
    api("context.add_context", context_type="Model", context_identifier="Body",
        target_view="MODEL_VIEW", parent=raiz)
    terreno = criar("IfcSite", texto(modelo.site, idioma), projeto)
    edificio = criar("IfcBuilding", texto(modelo.building, idioma), terreno)

    for material in modelo.materials:
        api("material.add_material", name=texto(material["name"], idioma), category=material["category"])

    for dados in modelo.storeys:
        nome, cota = texto(dados["name"], idioma), dados["elevation"]
        pavimento = criar("IfcBuildingStorey", nome, edificio)
        pavimento.Elevation = float(cota * por_metro)
        matriz = numpy.eye(4)
        matriz[2, 3] = cota  # metros: `is_si` converte para a unidade do arquivo
        api("geometry.edit_object_placement", product=pavimento, matrix=matriz)
        gid = vistas_ifc.criar_vista(
            f, texto(modelo.plan_views["name"], idioma).replace("{storey}", nome), "PLANTA",
            modelo.plan_views["scale"], origem=(0, 0, pavimento.Elevation),
            # caixa de 10 x 10 x 3 m, dita na unidade do arquivo
            tamanho=(10 * por_metro, 10 * por_metro, 3 * por_metro))
        api("spatial.assign_container", products=[f.by_guid(gid)], relating_structure=pavimento)
    return f


def _nomes_do_par(destino: Path) -> dict:
    # `.tmp` e `.bak` tambem contam: podem ser a unica copia de um projeto
    return {p: [p.with_name(p.name + sufixo) for sufixo in ("", ".tmp", ".bak", ".bak.tmp")]
            for p in (destino, destino.with_suffix(".obim"))}


def destino_ocupado(destino: str | Path) -> bool:
    return any(os.path.lexists(n) for g in _nomes_do_par(Path(destino)).values() for n in g)


def criar_par(modelo: Modelo, destino_ifc: str | Path, idioma: str) -> Path:
    """Grava o `.ifc` e o `.obim` do projeto novo; se falhar, so apaga o que e dele."""
    destino = Path(destino_ifc)
    par = (destino, destino.with_suffix(".obim"))
    nomes = _nomes_do_par(destino)
    if destino_ocupado(destino):
        raise ProjetoJaExiste(f"ja existe um projeto em {destino}")
    lado = str(uuid.uuid4())
    reservados, pasta, historico = [], None, None
    try:
        # shortcut: se o processo morrer aqui, sobram arquivos vazios e o nome fica ocupado
        for p in par:
            try:
                os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))
            except FileExistsError as err:
                raise ProjetoJaExiste(f"ja existe um projeto em {destino}") from err
            reservados.append(p)
        arquivo = construir(modelo, destino.stem, idioma)
        if any(p.stat().st_size for p in par):
            raise ProjetoJaExiste(f"outro programa gravou em {destino}")
        # mesma regra do `autosave.abrir_projeto`
        gid = arquivo.by_type("IfcProject")[0].GlobalId
        pasta = diario.pasta_projeto(diario.chave_local(destino, gid), pasta_base=caminhos.pasta_recuperacao())
        pasta.mkdir(parents=True, exist_ok=True)
        un = modelo.display_unit
        casas = {"mm": 0, "cm": 1}.get(un, 2)
        lateral = Lateral({"preferencias_projeto": {"atual": {
            "versao": 2, "unidade_comprimento": un, "unidade_area": un + "²" if un + "²" in _UNIDADES_AREA else None,  # dm e km: padrao
            "unidade_volume": un + "³" if un + "³" in _UNIDADES_VOLUME else None,
            "casas": dict.fromkeys(("comprimento", "area", "volume"), casas), "atalhos": {}}}})
        sessao = SessaoModelo(arquivo)
        historico = Historico(sessao, lateral)
        gravacao_par.gravar_par(sessao, historico, lateral, destino, pasta, lado, 0)
    except BaseException:
        # o `gravar_par` sozinho pode deixar o IFC novo, temporarios e o `gravacao.json`
        for n in (n for p in reservados for n in nomes[p]):
            with contextlib.suppress(OSError):
                if _e_nosso(n, lado):
                    n.unlink()
        if pasta is not None:
            for nome in ("gravacao.json.tmp", "gravacao.json"):
                with contextlib.suppress(OSError):
                    (pasta / nome).unlink()
            with contextlib.suppress(OSError):
                pasta.rmdir()
        raise
    finally:
        if historico is not None:
            historico.encerrar()
    # a troca atomica guardou a reserva vazia como `.bak`
    for p in par:
        bak = nomes[p][2]
        with contextlib.suppress(OSError):
            if not bak.stat().st_size:
                bak.unlink()
    return destino


def _e_nosso(caminho: Path, lado: str) -> bool:
    """Reserva vazia, ou IFC ou `.obim` com o SideId deste projeto."""
    dados = caminho.read_bytes()
    return not dados or lado.encode() in dados or gravacao_par._manifesto_bruto(caminho).get("SideId") == lado


def e_sem_nome(caminho: str | Path) -> bool:
    """O `.ifc` esta dentro da pasta dos sem nome (caminho resolvido); unica marca de \"sem nome\"."""
    return Path(caminho).resolve().is_relative_to(caminhos.pasta_sem_nome().resolve())


def criar_sem_nome(modelo: Modelo, idioma: str, nome: str) -> Path:
    pasta = caminhos.pasta_sem_nome() / str(uuid.uuid4())
    pasta.mkdir(parents=True)
    try:
        return criar_par(modelo, pasta / f"{nome}.ifc", idioma)
    except BaseException:
        with contextlib.suppress(OSError):
            pasta.rmdir()
        raise


def _recuperacao_de(ifc: Path) -> Path | None:
    """Pasta de recuperacao do projeto; a chave vem do manifesto do `.obim`, senao do IFC."""
    try:
        gid = gravacao_par._manifesto_bruto(ifc.with_suffix(".obim")).get("ifc_project_globalid")
        gid = gid or ifcopenshell.open(str(ifc)).by_type("IfcProject")[0].GlobalId
    except Exception:
        return None
    return diario.pasta_projeto(diario.chave_local(ifc, gid), pasta_base=caminhos.pasta_recuperacao())


def descartar_sem_nome(caminho_ifc: str | Path) -> None:
    """Apaga um projeto sem nome e a recuperacao dele. Fora da pasta dos sem nome: `ValueError`;
    trava presa: `ProjetoJaAberto`. Falha ao apagar so vai ao log; a busca do inicio termina o servico."""
    ifc = Path(caminho_ifc)
    pasta = ifc.parent
    if (ifc.suffix.lower() != ".ifc" or not ifc.is_file() or ifc.is_symlink() or pasta.is_symlink() or not pasta.is_dir()
            or pasta.name.endswith(".descartado") or pasta.resolve().parent != caminhos.pasta_sem_nome().resolve()):
        raise ValueError(f"nao e um projeto sem nome: {ifc}")
    # o descarte apaga a pasta inteira: um 2o `.ifc` (posto a mao) pode ser projeto aberto
    if sum(q.name.lower().endswith(".ifc") for q in pasta.iterdir()) > 1:
        raise ValueError(f"a pasta tem mais de um .ifc: {pasta}")
    rec = _recuperacao_de(ifc)
    trava = TravaProjeto.adquirir(rec) if rec else None
    try:
        lixo = pasta.with_name(pasta.name + ".descartado")
        try:
            os.rename(pasta, lixo)  # atomico: dai em diante a busca ignora a pasta
        except OSError as err:
            raise DescarteFalhou(f"Nao foi possivel descartar o projeto sem nome: {err}") from err
    finally:
        if trava:
            trava.soltar()
    for alvo in (lixo, rec):
        try:
            if alvo:
                shutil.rmtree(alvo)
        except Exception as err:
            log.warning("Nao foi possivel apagar %s: %s", alvo, err)


def sem_nome_pendentes() -> list[Path]:
    """`.ifc` sem nome que sobraram (queda); pula os abertos em outra janela e apaga os `*.descartado`."""
    raiz, pendentes = caminhos.pasta_sem_nome(), []
    if not raiz.is_dir():
        return pendentes
    for pasta in sorted(raiz.iterdir()):
        if pasta.name.endswith(".descartado"):
            with contextlib.suppress(OSError):
                pasta.unlink() if pasta.is_symlink() else shutil.rmtree(pasta)
            continue
        if pasta.is_symlink() or not pasta.is_dir():
            continue
        for ifc in sorted(pasta.glob("*.ifc")):
            if ifc.is_symlink() or not ifc.is_file():
                continue
            rec = _recuperacao_de(ifc)
            try:
                if rec and (rec / "trava.lock").exists():  # sem o arquivo ninguem segura a trava: nao cria
                    TravaProjeto.adquirir(rec).soltar()
            except ProjetoJaAberto:
                continue
            pendentes.append(ifc)
    return pendentes
