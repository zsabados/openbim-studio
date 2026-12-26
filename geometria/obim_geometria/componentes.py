# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agrupamento de elementos por componentes conexos da pegada 2D real (XY)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re

import ifcopenshell
import ifcopenshell.geom
import numpy as np
import shapely
from obim_geometria import nucleos, silhueta
from shapely import STRtree

FOLGA = 0.002
_FOLGA_MUDA = 0.01
_F_ESQUADRIA = 1
_F_ABERTURA = 2
_F_TEM_ABERT = 4
_F_MOVEL = 8
_F_LIGAM = 16
_F_NO_MOTOR = 32


def pegada_xy(verts, tris):
    """União 2D (Polygon | MultiPolygon | None) dos triângulos projetados em XY, sem folga."""
    return silhueta.uniao_triangulos_xy(verts, tris, threads=1)


def agrupar(pegadas, folga: float = FOLGA) -> list[list[int]]:
    """Componentes conexos de `pegadas` (distância <= `folga`); saída determinística por menor índice."""
    n = len(pegadas)
    if n == 0:
        return []
    pai = list(range(n))

    def achar(x: int) -> int:
        while pai[x] != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x

    def unir(a: int, b: int) -> None:
        ra, rb = achar(a), achar(b)
        if ra != rb:
            if ra < rb:
                pai[rb] = ra
            else:
                pai[ra] = rb

    validos = [(i, g) for i, g in enumerate(pegadas) if g is not None and not g.is_empty]
    if len(validos) >= 2:
        geoms = [g for _, g in validos]
        pares = STRtree(geoms).query(geoms, predicate="dwithin", distance=float(folga))
        for a, b in zip(pares[0].tolist(), pares[1].tolist()):
            if a < b:
                unir(validos[a][0], validos[b][0])

    grupos: dict[int, list[int]] = {}
    for i in range(n):
        grupos.setdefault(achar(i), []).append(i)
    return sorted(grupos.values(), key=lambda g: g[0])


def _pegada_da_forma(sh):
    """Calcula a pegada 2D de uma forma já triangulada."""
    try:
        geo = sh.geometry
        if geo.verts and geo.faces:
            return pegada_xy(
                np.asarray(geo.verts, dtype=float).reshape(-1, 3),
                np.asarray(geo.faces, dtype=int).reshape(-1, 3),
            )
    except Exception:
        pass
    return None


def _aberturas_step(arquivo, ids: list[int]) -> set[int]:
    """IDs de `IfcOpeningElement` no STEP sem chamar `ifcopenshell.open`."""
    alvo, achados = set(ids), set()
    pat = re.compile(r"^\s*#(\d+)\s*=\s*IFCOPENING(?:ELEMENT|STANDARDCASE)\s*\(", re.I)
    try:
        with open(arquivo, "r", encoding="utf-8", errors="ignore") as fp:
            for linha in fp:
                if (m := pat.match(linha)) and (eid := int(m.group(1))) in alvo:
                    achados.add(eid)
                    if len(achados) == len(alvo):
                        break
    except Exception:
        pass
    return achados


def dividir_elementos(
    arquivo, elementos, folga: float = FOLGA, threads: int | None = None, formas: dict | None = None, f=None,
    peg_out: dict | None = None,
) -> list[list]:
    """Agrupa `elementos` (`[id_step, guid]`) pela pegada XY no mundo, mantendo a ordem original."""
    elems = [list(e) for e in elementos]
    if not elems:
        return []
    if len(elems) == 1:
        return [elems]
    formas_uso = dict(formas) if isinstance(formas, dict) else {}
    faltam_ids = list(dict.fromkeys(
        id_step for id_step, _guid in elems if formas_uso.get(id_step) is None
    ))
    if faltam_ids and f is None:
        aberturas = _aberturas_step(arquivo, faltam_ids)
        if aberturas:
            faltam_ids = [i for i in faltam_ids if i not in aberturas]
    if faltam_ids:
        if f is None:
            f = ifcopenshell.open(arquivo)
        cfg = ifcopenshell.geom.settings()
        cfg.set(cfg.USE_WORLD_COORDS, True)
        incl = []
        for id_step in faltam_ids:
            try:
                el = f.by_id(id_step)
                if el is not None and not el.is_a("IfcOpeningElement"):
                    incl.append(el)
            except Exception:
                pass
        try:
            if incl:
                it = ifcopenshell.geom.iterator(cfg, f, nucleos.limitar_threads(threads), include=incl)
                if it.initialize():
                    while True:
                        try:
                            sh = it.get()
                            geo = sh.geometry
                            if geo.verts and geo.faces:
                                formas_uso[sh.id] = sh
                        except Exception:
                            pass
                        if not it.next():
                            break
        except Exception:
            pass
    pares = [
        (id_step, formas_uso[id_step])
        for id_step in dict.fromkeys(i for i, _guid in elems)
        if formas_uso.get(id_step) is not None
    ]
    peg_por_id = {}
    if pares:
        with ThreadPoolExecutor(max_workers=nucleos.limitar_threads(threads)) as ex:
            for (id_step, _sh), peg in zip(pares, ex.map(_pegada_da_forma, (sh for _, sh in pares))):
                if peg is not None:
                    peg_por_id[id_step] = peg
    if peg_out is not None:
        peg_out.update(peg_por_id)
    pegadas = [peg_por_id.get(id_step) for id_step, _guid in elems]
    return [[elems[i] for i in g] for g in agrupar(pegadas, folga=folga)]


_LIGAM = ("IfcWall", "IfcColumn", "IfcSlab", "IfcBeam")  # quem barra o motor ou liga a quem barra


def pecas_sem_linha(ifc, ids_vista, altura_corte) -> set | None:
    """Do pavimento inteiro (mexer numa parede solta peca longe, ligada por corrente), as baixas e barradas pelo motor (nao tem linha nenhuma: nem precisam ser desenhadas). Toda baixa precisa de prova, mas a de topo a 1 cm ou menos do corte sai do conjunto: pode ter linha. None quando
    alguma peca baixa pode nao estar barrada (junto de parede, pilar, piso ou viga cortados)."""
    baixas = [el for el in map(ifc.by_id, ids_vista)
              if not (el.is_a("IfcDoor") or el.is_a("IfcWindow") or el.is_a("IfcOpeningElement")
                      or getattr(el, "HasOpenings", None))]
    if not baixas:
        return set()
    def caixas(els, formas_exist=None):
        formas = dict(formas_exist) if formas_exist else {}
        faltam = [el for el in els if el.id() not in formas]
        if faltam:
            formas.update(silhueta.formas_do_mundo(ifc, faltam))
        saida = {}
        for el in els:
            if (f := formas.get(el.id())) is not None and len(f.geometry.verts):
                xs, ys, zs = (f.geometry.verts[i::3] for i in range(3))
                saida[el.id()] = (min(xs), min(ys), max(xs), max(ys), min(zs), max(zs))
        return formas, saida

    formas, cx = caixas(baixas)
    baixas = [el for el in baixas if (c := cx.get(el.id())) is not None and c[5] <= altura_corte  # pesada: silhueta,
              and not silhueta.eh_pesada(len(formas[el.id()].geometry.faces) // 3)]  # vai ao desenho e nao entra no motor
    if not baixas:
        return set()
    # o piso junta o pavimento num grupo so; pecas de forma barata
    muros = [el for el in map(ifc.by_id, ids_vista) if any(el.is_a(c) for c in _LIGAM)]
    formas, cm = caixas(muros, formas)
    pesadas = {i for i in cm if silhueta.eh_pesada(len(formas[i].geometry.faces) // 3)
               and not getattr(ifc.by_id(i), "HasOpenings", None)}  # saem antes de o motor agrupar: nao ligam nada
    muros = [el for el in muros if el.id() not in pesadas]
    cm = {i: c for i, c in cm.items() if i not in pesadas}
    barram = {i: c for i, c in cm.items()  # o mesmo "nao candidata" do motor, so entre essas
              if c[4] <= altura_corte and (c[5] > altura_corte or getattr(ifc.by_id(i), "HasOpenings", None))}
    elems_unicos = list(dict.fromkeys(el.id() for el in (*baixas, *muros)))
    grupos = dividir_elementos(None, [[i, ""] for i in elems_unicos], formas=formas, f=ifc)
    mudas = set()
    for el in baixas:
        c = cx[el.id()]
        perto = {i for i, b in barram.items()
                 if b[2] + 0.001 >= c[0] and b[0] - 0.001 <= c[2] and b[3] + 0.001 >= c[1] and b[1] - 0.001 <= c[3]}
        if not any(el.id() in (ids := {i for i, _ in g}) and ids & perto for g in grupos):
            return None  # num subconjunto nao toca quem barra: nao da para provar
        if c[5] < altura_corte - 0.01:  # topo junto do corte pode ter contorno: vai ao desenho
            mudas.add(el.id())
    return mudas


def _flags_elemento(el, no_motor: bool = False) -> int:
    if el is None:
        return _F_NO_MOTOR if no_motor else 0
    fl = 0
    if el.is_a("IfcDoor") or el.is_a("IfcWindow"):
        fl |= _F_ESQUADRIA
    if el.is_a("IfcOpeningElement"):
        fl |= _F_ABERTURA
    if getattr(el, "HasOpenings", None):
        fl |= _F_TEM_ABERT
    if el.is_a("IfcFurnishingElement") or el.is_a("IfcSystemFurnitureElement"):
        fl |= _F_MOVEL
    if any(el.is_a(c) for c in _LIGAM):
        fl |= _F_LIGAM
    if no_motor:
        fl |= _F_NO_MOTOR
    return fl


def _caixa6_e_faces(sh):
    geo = getattr(sh, "geometry", None) if sh is not None else None
    vs, fs = (getattr(geo, "verts", None), getattr(geo, "faces", None)) if geo is not None else (None, None)
    if vs is None or fs is None or len(vs) < 9 or len(fs) < 3:
        return None, 0
    verts = np.asarray(vs, dtype=np.float64).reshape(-1, 3)
    if not len(verts) or not np.isfinite(verts).all():
        return None, 0
    mn, mx = verts.min(axis=0), verts.max(axis=0)
    return [float(mn[0]), float(mn[1]), float(mx[0]), float(mx[1]), float(mn[2]), float(mx[2])], len(fs) // 3


def serializar_pegadas(f, elementos, formas: dict, motor_ids=(), peg_out: dict | None = None) -> dict:
    """Dicionario leve por guid `[caixa6, n_faces, wkb_hex, flags, step_id]` para cache de parciais."""
    motor_set = set(motor_ids or ())
    peg_map = dict(peg_out) if peg_out else {}
    saida = {}
    for id_step, guid in elementos:
        id_step = int(id_step)
        try:
            el = f.by_id(id_step)
        except Exception:
            el = None
        sh = formas.get(id_step)
        cx, n_faces = _caixa6_e_faces(sh)
        if id_step in peg_map:
            peg = peg_map[id_step]
        elif sh is not None and el is not None and not el.is_a("IfcOpeningElement"):
            peg = _pegada_da_forma(sh)
        else:
            peg = None
        wkb = shapely.to_wkb(peg).hex() if peg is not None else None
        saida[guid] = [cx, int(n_faces), wkb, _flags_elemento(el, id_step in motor_set), id_step]
    return saida


def _entra_no_grafo(flags: int, n_faces: int, usar_silhueta: bool, moveis_como_caixa: bool, limiar_pesado: int) -> bool:
    if flags & _F_ABERTURA:
        return False
    if usar_silhueta:
        cand = not (flags & (_F_ESQUADRIA | _F_ABERTURA | _F_TEM_ABERT)) and not (moveis_como_caixa and (flags & _F_MOVEL))
        if cand and silhueta.eh_pesada(n_faces, limiar_pesado):
            return False
    return True


def planejar_parcial(
    f, elementos, so_ids, pegadas_cache: dict, altura_corte_m: float, *,
    moveis_como_caixa: bool = False, usar_silhueta: bool = True, limiar_pesado: int = silhueta.LIMIAR_PADRAO,
    motor_visivel: bool = True, motor_janelas: bool = False, threads: int | None = None,
    formas_toc: dict | None = None,
) -> dict:
    """Calcula grupos afetados, elegiveis do motor rapido, HLR e IDs minimos para copia reduzida."""
    elems_por_guid = {guid: int(id_step) for id_step, guid in elementos}
    guid_por_id = {int(id_step): guid for id_step, guid in elementos}
    so_set = {int(i) for i in so_ids}
    removidos_guids = set(pegadas_cache) - set(elems_por_guid)
    criados_guids = set(elems_por_guid) - set(pegadas_cache)
    id_mudou = {g for g, i in elems_por_guid.items() if g in pegadas_cache and pegadas_cache[g][4] != i}
    tocadas_guids = removidos_guids | criados_guids | id_mudou | {guid_por_id[i] for i in so_set if i in guid_por_id}
    if not tocadas_guids:
        return {"vazio": True, "removidos_guids": (), "ids_reduzido": ()}

    tocadas_presentes = [guid for _i, guid in elementos if guid in tocadas_guids]
    if formas_toc is None:
        els_toc = []
        for g in tocadas_presentes:
            try:
                el = f.by_id(elems_por_guid[g])
            except Exception:
                el = None
            if el is not None and not el.is_a("IfcOpeningElement"):
                els_toc.append(el)
        formas_toc = silhueta.formas_do_mundo(f, els_toc, threads=threads) if els_toc else {}

    pegadas_novas, geoms_novas = {}, {}
    for g in tocadas_presentes:
        id_step = elems_por_guid[g]
        try:
            el = f.by_id(id_step)
        except Exception:
            el = None
        sh = formas_toc.get(id_step)
        cx, n_faces = _caixa6_e_faces(sh)
        peg = _pegada_da_forma(sh) if (sh is not None and el is not None and not el.is_a("IfcOpeningElement")) else None
        geoms_novas[g] = peg
        pegadas_novas[g] = [cx, int(n_faces), shapely.to_wkb(peg).hex() if peg is not None else None,
                            _flags_elemento(el) if el is not None else 0, id_step]

    guids_antes = [g for g, ent in pegadas_cache.items()
                   if _entra_no_grafo(ent[3], ent[1], usar_silhueta, moveis_como_caixa, limiar_pesado)]
    geoms_cache = {
        g: shapely.from_wkb(bytes.fromhex(pegadas_cache[g][2])) if pegadas_cache[g][2] else None
        for g in guids_antes
    }
    afetados_guids = set(tocadas_guids)
    for grp in agrupar([geoms_cache[g] for g in guids_antes]):
        gs = {guids_antes[idx] for idx in grp}
        if gs & tocadas_guids:
            afetados_guids |= gs

    estado_depois = {g: pegadas_novas[g] if g in pegadas_novas else pegadas_cache[g] for g in elems_por_guid}
    guids_depois = [g for _i, g in elementos
                    if _entra_no_grafo(estado_depois[g][3], estado_depois[g][1], usar_silhueta, moveis_como_caixa, limiar_pesado)]
    geoms_depois = [geoms_novas[g] if g in geoms_novas else geoms_cache.get(g) for g in guids_depois]
    grupos_afetados = []
    for grp in agrupar(geoms_depois):
        gs = {guids_depois[idx] for idx in grp}
        if gs & afetados_guids:
            afetados_guids |= gs
            grupos_afetados.append([[elems_por_guid[guids_depois[idx]], guids_depois[idx]] for idx in grp])

    elegiveis_grupos, precisam_forma_motor, motor_elegiveis_ids, motor_excluidas_ids = [], set(), set(), set()
    for grupo in grupos_afetados:
        cands_g, inel_boxes_g, jan_g = [], [], False
        for id_step, g in grupo:
            cx, _nf, _wkb, fl, _sid = estado_depois[g]
            if cx is None:
                continue
            box_xy, z0, z1 = tuple(cx[:4]), cx[4], cx[5]
            if z0 > altura_corte_m:
                motor_excluidas_ids.add(id_step)
                continue
            eh_esq = bool(fl & _F_ESQUADRIA)
            tem_ab = bool(fl & _F_TEM_ABERT)
            if moveis_como_caixa and (fl & _F_MOVEL):
                inel_boxes_g.append(box_xy)
            elif not eh_esq and not tem_ab and z1 <= altura_corte_m:
                cands_g.append((id_step, g, box_xy))
            else:
                inel_boxes_g.append(box_xy)
                if motor_janelas and eh_esq and z0 <= altura_corte_m < z1:
                    jan_g = True
        if inel_boxes_g:
            ib = np.asarray(inel_boxes_g, dtype=np.float64)
            eleg_g = [
                [i, g] for i, g, b in cands_g
                if not np.any((ib[:, 2] + 0.001 >= b[0]) & (ib[:, 0] - 0.001 <= b[2])
                              & (ib[:, 3] + 0.001 >= b[1]) & (ib[:, 1] - 0.001 <= b[3]))
            ]
        else:
            eleg_g = [[i, g] for i, g, _b in cands_g]
        if motor_visivel and (eleg_g or (motor_janelas and jan_g)):
            if motor_janelas and jan_g:
                elegiveis_grupos.append(grupo)
                precisam_forma_motor.update(i for i, _g in grupo)
            else:
                elegiveis_grupos.append(eleg_g)
                precisam_forma_motor.update(i for i, _g in eleg_g)
            motor_elegiveis_ids.update(i for i, _g in eleg_g)

    ids_hlr, limite_extras_guids = [], []
    for g in tocadas_presentes:
        i = elems_por_guid[g]
        cx, nf, _wkb, fl, _sid = estado_depois[g]
        if fl & (_F_ESQUADRIA | _F_ABERTURA):
            continue
        if usar_silhueta and not (fl & (_F_ESQUADRIA | _F_ABERTURA | _F_TEM_ABERT)) and not (
            moveis_como_caixa and (fl & _F_MOVEL)
        ) and silhueta.eh_pesada(nf, limiar_pesado):
            continue
        if i in motor_elegiveis_ids or i in motor_excluidas_ids:
            continue
        if cx is None or (cx[5] > altura_corte_m and cx[4] <= altura_corte_m) or (
            cx[5] >= altura_corte_m - _FOLGA_MUDA and cx[4] <= altura_corte_m + _FOLGA_MUDA
        ):
            ids_hlr.append([i, g])

    for grupo in grupos_afetados:
        for i, g in grupo:
            if g in pegadas_novas:
                continue
            cx, _nf, _wkb, fl, _sid = estado_depois[g]
            if cx is None or (fl & (_F_ESQUADRIA | _F_ABERTURA)) or i in motor_elegiveis_ids or i in motor_excluidas_ids:
                continue
            if (fl & _F_NO_MOTOR) and (cx[5] >= altura_corte_m - _FOLGA_MUDA and cx[4] <= altura_corte_m + _FOLGA_MUDA):
                ids_hlr.append([i, g])
                limite_extras_guids.append(g)

    ids_reduzido = sorted(
        {elems_por_guid[g] for g in tocadas_presentes}
        | precisam_forma_motor
        | {i for i, _g in ids_hlr}
    )
    return {
        "vazio": False,
        "removidos_guids": sorted(removidos_guids),
        "tocadas_presentes": tocadas_presentes,
        "tocadas_elementos": [[elems_por_guid[g], g] for g in tocadas_presentes],
        "formas_toc": formas_toc,
        "pegadas_novas": pegadas_novas,
        "afetados_guids": afetados_guids,
        "estado_depois": estado_depois,
        "grupos_afetados": grupos_afetados,
        "elegiveis_grupos": elegiveis_grupos,
        "precisam_forma_motor": sorted(precisam_forma_motor),
        "motor_elegiveis_ids": motor_elegiveis_ids,
        "ids_hlr": ids_hlr,
        "limite_extras_guids": limite_extras_guids,
        "ids_reduzido": ids_reduzido,
    }
