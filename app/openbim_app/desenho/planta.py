# SPDX-License-Identifier: AGPL-3.0-or-later
"""Geração de planta 2D bruta em SVG: cliente do processo auxiliar (ADR-006 §2, §3 item 0 e §4)."""
from __future__ import annotations

import contextlib
import dataclasses
import functools
import gc
import math
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

import ifcopenshell
import ifcopenshell.util.element
import ifcopenshell.util.placement
import ifcopenshell.util.unit

from openbim_app import registro, vistas_ifc
from openbim_app.desenho import auxiliar, reduzido, selecao
from openbim_app.desenho.cache import (
    CacheCancelado,
    assinatura_arquivo,
    motor_visib_compativel,
    resolver_assinatura,
)
from openbim_app.desenho.selecao import Selecao, SelecaoInvalida

if TYPE_CHECKING:
    from openbim_app.desenho.cache import CacheDesenho

_SVG_VAZIO = '<svg xmlns="http://www.w3.org/2000/svg" version="1.1"></svg>'


def _registrar_telemetria(tipo: str, r: dict) -> None:
    """Registra localmente motor e threads resolvidos pelo filho na resposta."""
    motor = r.get("visib_motor")
    threads = r.get("visib_threads")
    if motor is not None or threads is not None:
        registro.log.info("%s: visib_motor=%s visib_threads=%s", tipo, motor, threads)


def _guardar_no_cache(cache: "CacheDesenho", chave: str, r: dict) -> None:
    """Grava no cache somente se `visib_motor` da resposta nao contrariar a chave."""
    motor_resp = r.get("visib_motor")
    ok_motor, motor_chave = motor_visib_compativel(motor_resp)
    if not ok_motor:
        registro.log.warning(
            "não grava no cache: visib_motor=%r difere do motor da chave (%r)",
            motor_resp,
            motor_chave,
        )
        return
    cache.guardar(chave, r)


@dataclasses.dataclass(frozen=True)
class Planta:
    svg: str
    n_paths: int
    selecao: Selecao
    tempos: dict[str, float]
    unidade_escala: float
    altura_corte: float
    caixas: tuple[int, ...]
    em_cache: tuple[int, ...] = ()
    pesados: tuple = ()
    pedido: dict | None = None
    faltantes: tuple[int, ...] = ()
    divergente: bool = False
    via_cache: bool = False
    queda: str | None = None
    n_faltantes: int = 0
    secoes_parciais: int = 0
    so_guids: tuple[str, ...] | None = None  # parcial: tudo o que foi refeito; None = desenho inteiro
    motor_pecas: tuple[int, ...] | None = None  # None = desconhecido
    pegadas: dict | None = None
    pegadas_atualizadas: dict | None = None
    pegadas_removidas: tuple[str, ...] = ()
    motor_removidos: tuple[str, ...] = ()

    @property
    def incompleta(self) -> bool:
        return bool(self.faltantes)


def _altura_corte(ifc: ifcopenshell.file, anotacao) -> float:
    pset = ifcopenshell.util.element.get_pset(anotacao, "OBIM_View") or {}
    valor = pset.get("CutHeight", 1.2)
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise SelecaoInvalida(f"CutHeight inválida: {valor!r}")
    valor = float(valor)
    if not math.isfinite(valor) or valor <= 0:
        raise SelecaoInvalida(f"CutHeight inválida: {valor!r}")
    return valor


def _origem_pavimento(ifc: ifcopenshell.file, pav) -> tuple[float, float, float]:
    if pav.ObjectPlacement is not None:
        m = ifcopenshell.util.placement.get_local_placement(pav.ObjectPlacement)
        return float(m[0, 3]), float(m[1, 3]), float(m[2, 3])
    return 0.0, 0.0, float(getattr(pav, "Elevation", 0.0) or 0.0)


_NS = "http://www.w3.org/2000/svg"
_NS_GUID = "{http://www.ifcopenshell.org/ns}guid"
ET.register_namespace("", _NS)
ET.register_namespace("ifc", "http://www.ifcopenshell.org/ns")
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")


def _unioes(ifc, ids, altura_corte):
    """(pares, contornos) das paredes unidas; sem junção nossa não importa `juncoes` (que carrega geometria, regra 9)."""
    try:
        if any(r.Description == "OBIM:JUNCAO" for r in ifc.by_type("IfcRelConnectsPathElements")):  # paredes.JUNCAO
            from openbim_app import juncoes
            return juncoes.dados_planta(ifc, (ifc.by_id(i).GlobalId for i in ids), altura_corte)
    except Exception:  # noqa: BLE001  junção estragada de fora: a planta sai com as linhas
        registro.log.warning("planta: junções não lidas", exc_info=True)
    return set(), {}


def _camadas(ifc, ids, altura_corte):
    """guid -> traços (m,4; mundo) das paredes cujo grupo tem camadas (spec F2-S04b §5)."""
    try:
        if any(len(s.MaterialLayers or ()) > 1 for s in ifc.by_type("IfcMaterialLayerSet")):  # sem carregar geometria à toa
            from openbim_app import camadas_parede
            return camadas_parede.planta(ifc, {ifc.by_id(i).GlobalId for i in ids}, altura_corte, so_camadas=True)[1]
    except Exception:  # noqa: BLE001  camada estragada de fora: a planta sai sem as linhas
        registro.log.warning("planta: camadas não lidas", exc_info=True)
    return {}


def _d(segs) -> str:  # segmentos (m,4) já em coordenadas do SVG
    return " ".join(f"M{a!r},{b!r} L{c!r},{e!r}" for a, b, c, e in segs.tolist())


def _unir_svg(svg: str, pares, contornos, camadas={}) -> str:
    """Paredes unidas sem linha de encontro (spec F2-S04c §8). Depois do cache: o SVG guardado fica cru.
    Corte: o caminho fica (preenchimento) sem traço e o traço vai num caminho aberto. Projeção: tira o trecho interno."""
    if not pares and not camadas:
        return svg
    import numpy as np  # tardios: importar a planta não pode carregar geometria (regra 9)
    from shapely.geometry import MultiLineString
    from shapely.ops import unary_union

    from openbim_app import juncoes
    from openbim_app.planta2d import completo

    raiz = ET.fromstring(svg)
    cortes, donos = {}, {}
    for g in raiz.iter(f"{{{_NS}}}g"):
        guid = g.get(_NS_GUID)
        if guid not in contornos and guid not in camadas:
            continue
        for el in g.findall(f"{{{_NS}}}path"):
            polis = [p for p in completo._subcaminhos(el.get("d"), [0]) if len(p) >= 4 and math.dist(p[0], p[-1]) < 1e-9]
            if polis:
                cortes.setdefault(guid, []).extend(p[:-1] for p in polis)
                donos.setdefault(guid, []).append((g, el))
    unidos = juncoes.tracos_visiveis({g: c for g, c in cortes.items() if g in contornos}, pares)
    unidos.update({g: camadas[g] * (1, -1, 1, -1) for g in cortes if g in camadas})  # já inclui a junção
    for guid, segs in unidos.items():
        for _g, el in donos[guid]:
            el.set("class", f"{el.get('class', '')} obim-sem-traco".strip())
            el.set("style", "stroke:none")
        if len(segs):
            ET.SubElement(donos[guid][0][0], f"{{{_NS}}}path", {"class": "obim-traco", "style": "fill:none;stroke-linecap:square", "d": _d(segs)})
    grupos = {g: {g} for g in contornos}
    for a, b in map(tuple, pares):
        novo = grupos[a] | grupos[b]
        grupos.update(dict.fromkeys(novo, novo))
    dentro = unary_union([juncoes.linhas_escondidas([contornos[g] * (1, -1) for g in grupo])
                          for grupo in {id(v): v for v in grupos.values()}.values()]).buffer(1e-4)
    for g in raiz.iter(f"{{{_NS}}}g"):
        # linhas soltas ("projection") ou, no motor de visibilidade, no grupo da própria peça vista de cima
        if "projection" not in (g.get("class") or "").split() and g.get(_NS_GUID) not in contornos:
            continue
        for el in list(g.findall(f"{{{_NS}}}path")):
            if "obim-" in (el.get("class") or ""):
                continue
            linha = MultiLineString([p for p in completo._subcaminhos(el.get("d"), [0]) if len(p) >= 2])
            if not linha.intersects(dentro):
                continue
            resto = linha.difference(dentro)
            segs = [(*a, *b) for t in getattr(resto, "geoms", [resto]) if t.length > 5e-4 for a, b in zip(t.coords, t.coords[1:])]
            if segs:
                el.set("d", _d(np.array(segs, float)))
            else:
                g.remove(el)
    return ET.tostring(raiz, encoding="unicode")


def _ent(ifc, guid):
    try:
        return ifc.by_guid(guid)
    except RuntimeError:
        return None


def _expandir(ifc, so_guids, gid_vista) -> set | None:
    """Guids a refazer num pedido parcial; None quando o passo pede o desenho inteiro (vista, ou edicao so de tipo)."""
    alvo = set(so_guids)
    ents = [e for g in alvo if (e := _ent(ifc, g)) is not None]
    if gid_vista in alvo or (any(e.is_a("IfcTypeObject") for e in ents)
                             and len(alvo) == sum(e.is_a("IfcTypeObject") or e.is_a("IfcSpatialStructureElement") for e in ents)):
        return None  # tipo junto de pecas e so a relacao que mudou (apagar, criar): as pecas bastam
    paredes = []
    for e in ents:  # porta, janela ou vao mexido: a parede hospedeira
        vaos = [e] if e.is_a("IfcOpeningElement") else [r.RelatingOpeningElement for r in getattr(e, "FillsVoids", None) or ()]
        ents_vao = [r.RelatingBuildingElement for v in vaos for r in v.VoidsElements or ()]
        paredes += [w for w in (e, *ents_vao) if w.is_a("IfcWall")]
        alvo.update(w.GlobalId for w in ents_vao)
    vistas = set()
    while paredes:  # grupo de juncao e camadas inteiro: os tracos sao calculados por grupo
        w = paredes.pop()
        if w.id() in vistas:
            continue
        vistas.add(w.id())
        alvo.add(w.GlobalId)
        for r in (*(getattr(w, "ConnectedTo", None) or ()), *(getattr(w, "ConnectedFrom", None) or ())):
            paredes += [x for x in (r.RelatingElement, r.RelatedElement) if x.is_a("IfcWall")]
        alvo.update(x.RelatedBuildingElement.GlobalId for v in getattr(w, "HasOpenings", None) or ()
                    for x in v.RelatedOpeningElement.HasFillings or ())
    from openbim_app.transacao import Resumo
    from openbim_app.viewport.atualizacao_3d import afetados  # tardio: puxa obim_geometria
    presentes = tuple(g for g in alvo if _ent(ifc, g) is not None)
    return alvo | afetados(ifc, Resumo((), presentes, (), (), (), ())).refazer


def _liberar_memoria() -> None:
    """Libera ciclos e devolve arenas livres ao SO ao encerrar planta/corte (Linux)."""
    gc.collect()
    if sys.platform.startswith("linux"):
        try:
            import ctypes
            libc = ctypes.CDLL("libc.so.6")
            libc.malloc_trim.argtypes = [ctypes.c_size_t]
            libc.malloc_trim(0)
        except Exception:
            pass


def _com_pilha(fn):
    """Entrega `_pilha` (ExitStack) a fn: janela de leitura e IFC reduzido fecham aqui, mesmo com erro."""
    @functools.wraps(fn)
    def f(*a, **k):
        try:
            with contextlib.ExitStack() as pilha:
                return fn(*a, _pilha=pilha, **k)
        finally:
            _liberar_memoria()
    return f


def _cabe_na_janela(pedido, so, pegadas_cache) -> bool:
    """ADR-004 emenda 4: a janela só triangula até o teto; acima, a cópia leva o pavimento e o auxiliar faz a conta."""
    from openbim_app.viewport.atualizacao_3d import TETO_PECAS  # tardio: o módulo puxa o carregador 3D

    return sum(g in so or g not in pegadas_cache or pegadas_cache[g][4] != i for i, g in pedido["elementos"]) <= TETO_PECAS


@_com_pilha
def gerar_planta(
    ifc: ifcopenshell.file,
    gid_vista: str,
    *,
    categorias_ocultas: Iterable[str] = (),
    ocultar_secundarias: bool = True,
    moveis_como_caixa: bool = False,
    cache_tipo: bool = True,
    threads: int | None = None,
    limite_triangulos: int | None = None,
    limite_s: float = auxiliar.LIMITE_PADRAO_S,
    cancelar=None,
    executor=None,
    caminho_ifc: str | Path | None = None,
    assinatura_ifc: tuple[int, int] | None = None,
    cache: "CacheDesenho | None" = None,
    faixas: int | None = None,
    pesados: str | None = None,
    limiar_pesado: int | None = None,
    componentes: bool | None = None,
    motor_visivel: bool | None = None,
    previa=None,
    sessao_selecao: selecao.SessaoSelecao | None = None,
    filho=None,
    pasta_cache_geometria: str | Path | None = None,
    sem_projecao: bool = False,
    so_guids: Iterable[str] | None = None,
    por_peca: bool = False,
    leitura=None,
    pegadas_cache: dict | None = None,
    motor_pecas_anterior: Iterable[int] | None = None,
    excluir_guids: Iterable[str] | None = None,
    guids_extra: Iterable[str] = (),
    _pilha: contextlib.ExitStack | None = None,
) -> Planta:
    # Com `leitura` (sessao.ler embrulhado): a janela abre aqui, cobre selecao, chave do cache e IFC reduzido,
    # e fecha antes do filho calcular (C8a). Sem `leitura`, nada muda.
    janela = _pilha.enter_context(contextlib.ExitStack())
    if leitura is not None:
        janela.enter_context(leitura())
    selecao._validar_filho(filho)
    if pasta_cache_geometria is not None and not isinstance(pasta_cache_geometria, (str, Path)):
        raise TypeError(
            f"pasta_cache_geometria inválido: {pasta_cache_geometria!r} (esperado str, Path ou None)"
        )
    pasta_geo_str = str(pasta_cache_geometria) if pasta_cache_geometria is not None else ""
    if sessao_selecao is not None and not isinstance(sessao_selecao, selecao.SessaoSelecao):
        raise TypeError(f"sessao_selecao inválido: {sessao_selecao!r} (esperado SessaoSelecao ou None)")
    if pesados not in (None, "silhueta"):
        raise ValueError(f"pesados inválido: {pesados!r} (esperado None ou 'silhueta')")
    if limiar_pesado is not None and (
        isinstance(limiar_pesado, bool) or not isinstance(limiar_pesado, int) or limiar_pesado < 1
    ):
        raise ValueError(f"limiar_pesado inválido: {limiar_pesado!r} (esperado inteiro >= 1 ou None)")
    if faixas is not None and (isinstance(faixas, bool) or not isinstance(faixas, int) or faixas < 1):
        raise ValueError(f"faixas inválidas: {faixas!r} (esperado inteiro >= 1 ou None)")
    if componentes is not None and not isinstance(componentes, bool):
        raise ValueError(f"componentes inválido: {componentes!r} (esperado bool ou None)")
    if motor_visivel is not None and not isinstance(motor_visivel, bool):
        raise ValueError(f"motor_visivel inválido: {motor_visivel!r} (esperado bool ou None)")
    if ocultar_secundarias:
        cats = tuple(dict.fromkeys((*categorias_ocultas, *selecao.CATEGORIAS_PADRAO_PLANTA_OCULTAS)))
    else:
        cats = tuple(categorias_ocultas)
    selecao._validar_categorias(ifc, cats)

    info = vistas_ifc.ler_vista(ifc, gid_vista)
    if info.get("tipo") != "PLANTA":
        raise SelecaoInvalida(f"Vista {gid_vista} não é do tipo PLANTA (tipo={info.get('tipo')})")
    anotacao = ifc.by_guid(gid_vista)
    h = _altura_corte(ifc, anotacao)

    scale = float(ifcopenshell.util.unit.calculate_unit_scale(ifc))
    sel = selecao.selecionar(ifc, gid_vista, categorias_ocultas=cats, sessao=sessao_selecao, filho=filho,
                             guids_extra=guids_extra)
    excluir_set: set[str] = set()
    if excluir_guids is not None:
        excluir_set = set(excluir_guids)
        if excluir_set:
            sel = dataclasses.replace(
                sel,
                ids=tuple(i for i in sel.ids if getattr(ifc.by_id(i), "GlobalId", None) not in excluir_set),
            )
    pav = ifc.by_id(sel.pavimento)
    if getattr(pav, "Elevation", None) is None:
        raise SelecaoInvalida(f"Pavimento {pav.Name or pav.GlobalId} sem cota (Elevation); não é possível gerar a planta")
    ox, oy, oz = _origem_pavimento(ifc, pav)
    altura_corte = float(oz * scale + h)

    so = None
    if so_guids is not None:
        so = _expandir(ifc, so_guids, gid_vista)
        if excluir_set and so is not None:
            so = so - excluir_set
    refeitas = None if so is None else tuple(sorted(so))

    if not sel.ids:
        if so is not None and pegadas_cache is not None:
            rem_peg = tuple(sorted(pegadas_cache))
            rem_mot = tuple(sorted(g for g, ent in pegadas_cache.items() if ent[3] & 32))
            return Planta(
                svg=_SVG_VAZIO,
                n_paths=0,
                selecao=sel,
                tempos={"geo_s": 0.0, "write_s": 0.0, "finalize_s": 0.0},
                unidade_escala=scale,
                altura_corte=altura_corte,
                caixas=(),
                em_cache=(),
                so_guids=tuple(sorted(set(refeitas or ()) | set(rem_peg))),
                motor_pecas=(),
                pegadas_atualizadas={},
                pegadas_removidas=rem_peg,
                motor_removidos=rem_mot,
            )
        return Planta(
            svg=_SVG_VAZIO,
            n_paths=0,
            selecao=sel,
            tempos={"geo_s": 0.0, "write_s": 0.0, "finalize_s": 0.0},
            unidade_escala=scale,
            altura_corte=altura_corte,
            caixas=(),
            em_cache=(),
            so_guids=refeitas,
            motor_pecas=(),
            pegadas={} if (so is None and por_peca) else None,
        )

    # lido já, com a janela aberta: depois do filho o modelo não está travado
    unioes = _unioes(ifc, sel.ids, altura_corte)
    camadas = _camadas(ifc, sel.ids, altura_corte)

    cx_env = getattr(sel, "caixas_envolventes", None) or {}
    caixas_coords = {
        int(i): list(cx_env[i] if i in cx_env else cx_env[str(i)])
        for i in sel.ids
        if (i in cx_env or str(i) in cx_env)
    }
    pedido = {
        "protocolo": 1,
        "op": "desenho",
        "elementos": [[i, ifc.by_id(i).GlobalId] for i in sel.ids],
        "vista": {
            "tipo": "PLANTA",
            "guid": gid_vista,
            "altura_corte_m": altura_corte,
            "origem_pav": [ox, oy, oz],
            "escala": scale,
            "pavimento": pav.GlobalId,
        },
        "moveis_como_caixa": bool(moveis_como_caixa),
        "cache_tipo": bool(cache_tipo),
        "limite_triangulos": limite_triangulos,
        "caixas_coords": caixas_coords,
    }
    if threads is not None:
        pedido["threads"] = threads
    if faixas not in (None, 1):
        pedido["faixas"] = faixas
    if pesados:
        pedido["pesados"] = pesados
        if limiar_pesado is not None:
            pedido["limiar_pesado"] = limiar_pesado
    if componentes:
        pedido["componentes"] = True
    if motor_visivel:
        pedido["motor_visivel"] = True
    if sem_projecao:  # so para quem descarta linha sem guid (tela); entra na chave do cache
        pedido["sem_projecao"] = True
    if por_peca:  # tela: so as pecas com linha, uma por vez
        pedido["por_peca"] = True
    usar_peg_cache = (pegadas_cache is not None and sem_projecao and not moveis_como_caixa)
    if so is not None:  # o filho prova e desenha num pedido so; a chave do cache leria o pavimento todo com o modelo preso
        pedido["so_ids"] = [i for i, g in pedido["elementos"] if g in so]
        if usar_peg_cache:
            pedido["pegadas_cache"] = pegadas_cache
        cache = None

    if caminho_ifc is None:
        arq_cache, sig_chave = None, None
    elif assinatura_ifc is not None:
        arq_cache, sig_chave = Path(caminho_ifc), tuple(int(x) for x in assinatura_ifc)
    else:
        arq_cache, sig_chave = resolver_assinatura(caminho_ifc)

    # tela, modelo em memória: o IFC é lido uma vez só; o texto da cópia também é a chave do cache
    texto, texto_s = None, 0.0
    if por_peca and caminho_ifc is None:
        t0 = time.perf_counter()
        try:
            ids_para_texto = None
            if so is not None and usar_peg_cache and _cabe_na_janela(pedido, so, pegadas_cache):
                try:
                    from obim_geometria.pecas import ids_reduzido_parcial
                    ids_para_texto = ids_reduzido_parcial(
                        ifc, pedido["elementos"], pedido["so_ids"], pegadas_cache, altura_corte,
                        moveis_como_caixa=bool(moveis_como_caixa),
                        usar_silhueta=(pesados == "silhueta"),
                        limiar_pesado=limiar_pesado,
                        motor_visivel=bool(motor_visivel),
                        motor_janelas=bool(pedido.get("motor_janelas")),
                        threads=threads,
                    )
                    pedido["reduzido_ids"] = ids_para_texto
                except Exception:  # noqa: BLE001
                    ids_para_texto = None
            if ids_para_texto is None:
                ids_para_texto = [i for i, _g in pedido["elementos"]]
            texto = reduzido.texto_reduzido(ifc, ids_para_texto, anotacao.id(), cancelar)
        except CacheCancelado as exc:
            raise auxiliar.DesenhoCancelado("Operação cancelada na cópia do modelo") from exc
        except Exception:  # noqa: BLE001  caminho antigo: chave pelo modelo e, se preciso, IFC inteiro
            pedido.pop("reduzido_ids", None)
            registro.log.warning("planta: cópia reduzida não montada", exc_info=True)
        texto_s = time.perf_counter() - t0

    def _preparar_planta(caminho_atual, sig_atual):
        ped_exec = dict(pedido)
        if caminho_atual is not None and sig_atual is not None and pasta_geo_str:
            ped_exec["pasta_cache_geometria"] = pasta_geo_str
        else:
            ped_exec.pop("pasta_cache_geometria", None)
        kw_prep = (
            {"caminho_ifc": caminho_atual, "assinatura": sig_atual}
            if (caminho_atual is not None and sig_atual is not None)
            else {}
        )
        if texto is not None:
            kw_prep["texto"] = texto
        p = _pilha.enter_context(auxiliar.preparar(ifc, ped_exec, **kw_prep))
        if texto is not None:
            p.copia_s += texto_s
        return p, (getattr(p, "pedido", None) or {}).get("assinatura")

    def _chave(**kw):
        try:
            return cache.chave(ifc, pedido, cancelar=cancelar, **kw)
        except CacheCancelado as exc:
            raise auxiliar.DesenhoCancelado("Operação cancelada no cálculo da chave do cache") from exc

    def _executar_planta(prep, caminho_atual):
        p, sig_prep = prep
        janela.close()  # a trava de leitura solta antes do filho
        return (
            auxiliar.executar(
                p,
                limite_s=limite_s,
                cancelar=cancelar,
                executor=executor,
                previa=previa,
                filho=filho if caminho_atual is not None else None,
            ),
            sig_prep,
        )

    def _executar_com_retry(prep):
        try:
            r_exec, sig_prep = _executar_planta(prep, arq_cache)
            return r_exec, sig_prep, False, None
        except auxiliar.Divergente:
            if arq_cache is None:
                raise
            if leitura is not None:  # janela da retentativa: IFC reduzido sem arquivo + chave em grafo
                janela.enter_context(leitura())
                try:  # o filho calculou sem trava: o estado pode ter mudado; nunca gravar o modelo inteiro na janela
                    ifc.by_guid(gid_vista)
                    ok = all(getattr(ifc.by_id(i), "GlobalId", None) == g for i, g in pedido["elementos"])
                except (RuntimeError, TypeError):
                    ok = False
                if not ok:
                    raise SelecaoInvalida("estado mudou durante o desenho")
            ch_grafo = _chave() if cache is not None else None
            r_exec, _ = _executar_planta(_preparar_planta(None, None), None)
            return r_exec, None, True, ch_grafo

    divergente = False
    if cache is not None:
        kw_chave = (
            {"arquivo": arq_cache, "assinatura": sig_chave}
            if (arq_cache is not None and sig_chave is not None)
            else {}
        )
        if texto is None:
            ch = _chave(**kw_chave)
        else:
            try:
                ch = cache.chave_texto(pedido, texto, cancelar=cancelar)
            except CacheCancelado as exc:
                raise auxiliar.DesenhoCancelado("Operação cancelada no cálculo da chave do cache") from exc
        r = cache.obter(ch)
        if r is None:
            r, sig_prep, divergente, ch_grafo = _executar_com_retry(_preparar_planta(arq_cache, sig_chave))
            if cancelar is not None and cancelar.is_set():
                raise auxiliar.DesenhoCancelado("Operação cancelada antes de gravar no cache")
            if divergente:
                _guardar_no_cache(cache, ch_grafo, r)
            elif arq_cache is None or (
                sig_prep == list(sig_chave) and assinatura_arquivo(arq_cache) == sig_chave
            ):
                _guardar_no_cache(cache, ch, r)
    else:
        r, _, divergente, _ = _executar_com_retry(_preparar_planta(arq_cache, sig_chave))
    janela.close()  # acerto de cache: nao ha filho, a janela fecha aqui

    pedido.pop("reduzido_ids", None)
    peg_cache_usada = pedido.pop("pegadas_cache", None)
    if pedido.pop("so_ids", None) is not None:  # nao segue para o refino das pesadas (repetiria a prova)
        parcial = r.get("parcial")
        if parcial is None:  # sem prova: veio o inteiro
            refeitas = None
            motor_pecas_res = () if not motor_visivel else None if r.get("motor_pecas") is None else tuple(r["motor_pecas"])
        else:
            sel = dataclasses.replace(sel, ids=tuple(parcial))
            pedido["elementos"] = [e for e in pedido["elementos"] if e[0] in set(parcial)]
            pedido.pop("motor_visivel", None)
            if r.get("parcial_guids"):
                refeitas = tuple(sorted(set(refeitas or ()) | set(r["parcial_guids"])))
            if peg_cache_usada is not None and motor_visivel:
                novos_m = set(r.get("motor_pecas") or ())
                rems_m = set(r.get("motor_removidos_ids") or ())
                if motor_pecas_anterior is not None:
                    motor_pecas_res = tuple(sorted((set(motor_pecas_anterior) - rems_m) | novos_m))
                else:
                    motor_pecas_res = tuple(sorted(novos_m))
            else:
                motor_pecas_res = ()
    else:
        motor_pecas_res = () if not motor_visivel else None if r.get("motor_pecas") is None else tuple(r["motor_pecas"])

    _registrar_telemetria("planta", r)
    return Planta(
        svg=_unir_svg(r["svg"], *unioes, camadas),
        n_paths=r["n_paths"],
        selecao=sel,
        tempos=dict(r["tempos"]),
        unidade_escala=scale,
        altura_corte=altura_corte,
        caixas=tuple(int(x) for x in r.get("caixas") or ()),
        em_cache=tuple(int(x) for x in r.get("em_cache") or ()),
        pesados=tuple(dict(d) for d in (r.get("pesados") or ())),
        pedido=pedido,
        faltantes=tuple(int(x) for x in (r.get("faltantes") or ())),
        divergente=divergente,
        via_cache=bool(r.get("via_cache", False)),
        queda=r.get("queda"),
        n_faltantes=int(r.get("n_faltantes") or 0),
        secoes_parciais=int(r.get("secoes_parciais") or 0),
        so_guids=refeitas,
        motor_pecas=motor_pecas_res,
        pegadas=r.get("pegadas"),
        pegadas_atualizadas=r.get("pegadas_atualizadas"),
        pegadas_removidas=tuple(r.get("pegadas_removidas") or ()),
        motor_removidos=tuple(r.get("motor_removidos") or ()),
    )
