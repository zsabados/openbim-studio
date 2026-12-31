# SPDX-License-Identifier: AGPL-3.0-or-later
"""Processo filho que converte o IFC em malhas Python puro, sem Qt.

O filho abre o arquivo, lista os produtos, converte com `ifcopenshell.geom.iterator` e manda mensagens
`(tipo, dados)` por um `Pipe` de mão única: `fase`, `bloco` e `bloco_fim` (memória do filho no início e no fim da conversão de cada bloco; `bloco` e `fim` trazem também `pos_emitir_mb`, a memória depois de `emitir` do bloco anterior), `inicio`, `lote`, `feitos`, `atual`, `sem_malha`, `erro`, `fim`.
Quem lê e vigia é a thread do `CarregadorMalhas`. O filho nunca importa Qt.
Ganchos de teste (só valem se a variável existir): OBIM_TESTE_PECA_LENTA="<guid>=<s>[,<guid>=<s>]" e
OBIM_TESTE_MATAR_FILHO="<guid>" (o filho sai com código 3 nessa peça) e OBIM_TESTE_FALHAR_CAIXA="<guid>" (o filho da
caixa falha só nessa peça) e OBIM_TESTE_MATAR_NO_FIM=1 (o filho em modo isolado sai com código 3 depois do último
`lote` e antes do `fim`) e OBIM_TESTE_CRESCER_MB="<guid>=<mb>[,<guid>=<mb>]" (a peça aloca e escreve essa memória até o fim do bloco).
Modos: normal (blocos, várias threads), isolado (`isolado`: 1 thread, UM iterador para os ids pedidos) e uma peça por vez
(`isolado` e `por_peca`: um iterador por peça; antes de cada peça o filho manda `atual` com o id dela, e a peça em conversão
quando o filho para ou cai é a acusada).
"""
from __future__ import annotations

from dataclasses import replace
import os
import sys
import time

import numpy as np

from openbim_app.viewport.viewport_qrhi.carregador import (
    DTYPE_VERTICE, MOTIVO_SEM_GEOMETRIA, _unitarias, montar_lote, paleta_da_peca, produto_para_numpy)


def pico_memoria_mb(ident=None, atual=False) -> float:
    """Pico de memória de um processo, sem psutil. Sem argumento: o próprio processo.
    Com `ident`: pid no Linux; no Windows, o identificador (handle) do processo, p.ex. `Process.sentinel`.
    Com `atual=True` : a memória residente de agora, não o pico (Linux VmRSS; Windows WorkingSetSize)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                 "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

        pmc = PMC()
        pmc.cb = ctypes.sizeof(pmc)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetCurrentProcess.argtypes = []
        f = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo  # B-2: tipos declarados (pseudo-handle -1)
        f.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        f.restype = wintypes.BOOL
        if not f(k.GetCurrentProcess() if ident is None else wintypes.HANDLE(ident), ctypes.byref(pmc), pmc.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return (pmc.WorkingSetSize if atual else pmc.PeakWorkingSetSize) / 2**20
    if sys.platform.startswith("linux") and (ident is not None or atual):  # VmHWM (pico) ou VmRSS (atual), em kB
        with open(f"/proc/{'self' if ident is None else int(ident)}/status") as a:
            for linha in a:
                if linha.startswith("VmRSS:" if atual else "VmHWM:"):
                    return int(linha.split()[1]) / 1024.0
        return 0.0
    if ident is not None:  # macOS e outros: `ps` existe no sistema; dá o conjunto residente atual (não o pico), em kB
        import subprocess
        saida = subprocess.run(["ps", "-o", "rss=", "-p", str(int(ident))], capture_output=True, text=True, timeout=5).stdout
        return int(saida.split()[0]) / 1024.0 if saida.split() else 0.0
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if sys.platform == "darwin" else 1024.0)  # bytes no macOS, KB no Linux


def _dividir(p, max_bytes):
    """Peça cujos vértices passam de `max_bytes`: vários pedaços (mesmo id), cada um com no máximo `max_bytes`."""
    idp, guid, pos, nor, cor, idx = p
    if len(pos) * DTYPE_VERTICE.itemsize <= max_bytes:
        return [p]
    por_pedaco = max(1, max_bytes // DTYPE_VERTICE.itemsize // 3)  # triângulos; pior caso: 3 vértices cada
    tri = idx.reshape(-1, 3)
    saida = []
    for a in range(0, len(tri), por_pedaco):
        uniq, inv = np.unique(tri[a:a + por_pedaco], return_inverse=True)
        saida.append((idp, guid, pos[uniq], nor[uniq], cor[uniq], inv.astype(np.uint32).ravel()))
    return saida


def _agrupar(prods, max_bytes):
    """Parte a lista em grupos de no máximo `max_bytes` de vértices (peça maior que isso é dividida antes)."""
    grupos, atual, bytes_ = [], [], 0
    for q in prods:
        for p in _dividir(q, max_bytes):
            b = len(p[2]) * DTYPE_VERTICE.itemsize
            if atual and bytes_ + b > max_bytes:
                grupos.append(atual)
                atual, bytes_ = [], 0
            atual.append(p)
            bytes_ += b
    if atual:
        grupos.append(atual)
    return grupos


def _familia(p):
    """Id do item mapeado (representação-fonte) usado pelo produto, ou None."""
    try:
        for rep in p.Representation.Representations:
            for item in rep.Items:
                if item.is_a("IfcMappedItem"):
                    return item.MappingSource.id()
    except Exception:
        pass
    return None


def _lentas():
    saida = {}
    for par in os.environ.get("OBIM_TESTE_PECA_LENTA", "").split(","):
        if "=" in par:
            g, s = par.rsplit("=", 1)
            saida[g.strip()] = float(s)
    return saida


_RETIDO = []  # memória do gancho OBIM_TESTE_CRESCER_MB: guardada até o fim do bloco


def _crescer():
    """OBIM_TESTE_CRESCER_MB="<guid>=<mb>[,<guid>=<mb>...]": ao converter a peça, o filho aloca e escreve essa memória."""
    saida = {}
    for par in os.environ.get("OBIM_TESTE_CRESCER_MB", "").split(","):
        if "=" in par:
            g, mb = par.rsplit("=", 1)
            saida[g.strip()] = int(float(mb))
    return saida


class _Enviador:
    def __init__(self, tx):
        self.tx = tx

    def __call__(self, tipo, dados=None):
        try:
            self.tx.send((tipo, dados))
        except (OSError, EOFError, ValueError):  # canal quebrado: o pai se foi, o filho sai
            os._exit(4)


def entrada(tx, params):
    """Ponto de entrada do filho (nível do módulo, exigido pelo "spawn")."""
    enviar = _Enviador(tx)
    try:
        import locale
        if locale.localeconv()["decimal_point"] != ".":
            locale.setlocale(locale.LC_NUMERIC, "C")
        if locale.localeconv()["decimal_point"] != ".":
            raise RuntimeError("o separador decimal do processo de conversão não é o ponto")
        _converter(enviar, params)
    except BaseException as e:  # nada escapa sem aviso
        enviar("erro", f"{type(e).__name__}: {str(e) or 'erro desconhecido'}")


def _conferir_foto(params):
    """Para a carga se o arquivo não é mais o da foto tirada pelo pai Confere só tamanho e data (barato)."""
    from openbim_app.viewport.viewport_qrhi import foto_arquivo
    motivo = foto_arquivo.mudou(params["caminho"], params.get("foto"))
    if motivo:
        raise RuntimeError(motivo)


def config_geometria():
    """Configuração da geometria: a mesma na carga inteira e na edição pequena (peça no mundo, sem soldar vértices)."""
    import ifcopenshell.geom
    cfg = ifcopenshell.geom.settings()
    cfg.set("use-world-coords", True)
    cfg.set("weld-vertices", False)
    return cfg


def malhas_de_pecas(arq, produtos, biblioteca):
    """Edição pequena, no processo de quem chama: [(id, guid, pos, normal, cor, indices)] em ordem de id, só as peças
    com malha. Um iterador, 1 thread, sem os ganchos de teste nem saída do processo."""
    import ifcopenshell.geom
    porid = {p.id(): p for p in produtos}
    achados, pesos = {}, {}
    it = ifcopenshell.geom.iterator(config_geometria(), arq, 1, include=list(produtos), geometry_library=biblioteca)
    try:
        if it.initialize():
            while True:
                s = it.get()
                r = produto_para_numpy(s.geometry, paleta_da_peca(s.geometry))
                if r is not None and s.id in porid and _peso(s) >= pesos.get(s.id, (False, 0)):
                    achados[s.id], pesos[s.id] = r, _peso(s)
                if not it.next():
                    break
    finally:
        del it
    return [(i, porid[i].GlobalId, *achados[i]) for i in sorted(achados)]


def _converter(enviar, params):
    import ifcopenshell
    import ifcopenshell.geom

    lentas, matar = _lentas(), os.environ.get("OBIM_TESTE_MATAR_FILHO")
    crescer = _crescer()
    tempos = {"abrir_s": 0.0, "listar_s": 0.0, "geometria_s": 0.0}
    enviar("fase", "abrindo")
    _conferir_foto(params)
    t = time.perf_counter()
    arq = ifcopenshell.open(params["caminho"])
    tempos["abrir_s"] = time.perf_counter() - t
    _conferir_foto(params)  # mudou enquanto lia? então o que foi lido pode misturar duas versões
    enviar("fase", "listando")
    t = time.perf_counter()
    excluir = tuple(params["excluir"])
    produtos = [p for p in arq.by_type("IfcProduct")
                if p.Representation is not None and not any(p.is_a(c) for c in excluir)]
    produtos.sort(key=lambda p: p.id())
    if params.get("ids") is not None:  # reinício: só os produtos pedidos (o pai já tem a tabela completa)
        pedidos = set(params["ids"])
        produtos = [p for p in produtos if p.id() in pedidos]
    total = len(produtos)
    tabela = [(p.id(), p.GlobalId, p.is_a(), p.Name, _familia(p)) for p in produtos] if params.get("ids") is None else []
    enviar("inicio", {"total": total, "produtos": tabela})
    tempos["listar_s"] = time.perf_counter() - t
    cfg = config_geometria()
    isolado = bool(params.get("isolado"))  # modo isolado: um único iterador (1 thread), cada peça entregue na hora
    tb = params["tamanho_bloco"] if params["tamanho_bloco"] > 0 and not isolado else max(total, 1)
    estado = {"desl": params.get("desl"), "indice": 0}  # o pai passa o deslocamento do primeiro lote às reinicializações

    def _garantir_desl(grupo):
        if estado["desl"] is None:  # centro da caixa do primeiro lote, em float64, arredondado ao metro
            mn = np.min([p[2].min(axis=0) for p in grupo], axis=0)
            mx = np.max([p[2].max(axis=0) for p in grupo], axis=0)
            estado["desl"] = np.rint((mn + mx) / 2.0).astype(np.float64)
            estado["desl"].flags.writeable = False

    def emitir(prods, feitos):
        for grupo in _agrupar(prods, params["max_bytes_lote"]):
            _garantir_desl(grupo)
            enviar("lote", montar_lote(estado["indice"], grupo, estado["desl"], feitos, total))
            estado["indice"] += 1

    feitos = 0
    pos_emitir = None  # memória logo depois de `emitir` do bloco anterior; vai dentro do próximo `bloco` (ou do `fim`)
    t = time.perf_counter()
    if isolado:  # UM iterador para todas as peças pedidas, ou um por peça (`por_peca`); cada peça sai assim que fica pronta
        enviar("fase", "convertendo")
        buffer, t_buf = [], 0.0

        def soltar():
            nonlocal buffer
            if buffer:
                emitir(buffer, 0)
                buffer = []

        def juntar(q):  # agrupa por tempo (0,2 s) para não criar um lote por peça
            nonlocal t_buf
            if not buffer:
                t_buf = time.perf_counter()
            buffer.append(q)
            if time.perf_counter() - t_buf >= 0.2:
                soltar()

        if params.get("por_peca"):
            sem = []
            for p in produtos:
                enviar("atual", p.id())  # antes de criar o iterador: a conversão da peça começa em initialize()
                sem.extend(_bloco(ifcopenshell, cfg, arq, [p], params, enviar, lentas, matar, juntar, crescer)[1])
        else:
            _, sem = _bloco(ifcopenshell, cfg, arq, produtos, params, enviar, lentas, matar, juntar, crescer)
        soltar()
        if sem:
            enviar("sem_malha", sem)
        if os.environ.get("OBIM_TESTE_MATAR_NO_FIM"):  # gancho de teste: cai depois do último lote
            os._exit(3)
    else:
        import ifcopenshell.util.unit as util_u

        max_bytes = params["max_bytes_lote"]
        escala = float(util_u.calculate_unit_scale(arq))
        dedup_groups, fallback = _agrupar_mapeados(ifcopenshell, arq, produtos, escala)
        cfg_local = None
        if dedup_groups:
            cfg_local = config_geometria()
            cfg_local.set("use-world-coords", False)

        def _executar_bloco_normal(ids_bloco, converter_fn):
            nonlocal feitos, pos_emitir
            _RETIDO.clear()  # fim do bloco anterior: a memória do gancho de crescimento volta ao sistema
            enviar("fase", "convertendo")  # antes de criar o iterador: a primeira peça é convertida em initialize()
            enviar("bloco", {"rss_mb": pico_memoria_mb(atual=True), "t": time.time(), "pos_emitir_mb": pos_emitir, "ids": ids_bloco})
            lotes_bloco, atual, bytes_ = [], [], 0

            def empacotar(grupo):
                _garantir_desl(grupo)
                lotes_bloco.append(montar_lote(estado["indice"], grupo, estado["desl"], 0, total))
                estado["indice"] += 1

            def juntar_normal(q):  # empacota float64 -> LoteMalha (float32) em blocos menores sem segurar todo o bloco
                nonlocal atual, bytes_
                try:
                    for p in _dividir(q, max_bytes):
                        b = len(p[2]) * DTYPE_VERTICE.itemsize
                        if atual and bytes_ + b > max_bytes:
                            empacotar(atual)
                            atual, bytes_ = [], 0
                        atual.append(p)
                        bytes_ += b
                except BaseException:
                    atual.clear()
                    bytes_ = 0
                    raise

            try:
                sem = converter_fn(juntar_normal)
                if atual:
                    empacotar(atual)
                    atual.clear()
            except BaseException:
                atual.clear()
                lotes_bloco.clear()
                raise
            enviar("bloco_fim", {"rss_mb": pico_memoria_mb(atual=True)})  # o pai pode estar atrasado na fila: a medida vem do filho
            feitos += len(ids_bloco)
            if sem:
                enviar("sem_malha", sem)
            for lt in lotes_bloco:
                enviar("lote", replace(lt, produtos_feitos=feitos))
            lotes_bloco.clear()
            _liberar_memoria()
            pos_emitir = pico_memoria_mb(atual=True)

        for grupo_bloco in _fatiar_blocos(
            dedup_groups,
            tb,
            lambda g: (len(g["insts"]), _peso_faces(g["rep"]) * len(g["insts"])),
            max_itens=max(tb, 512),
        ):
            ids_bloco = sorted(p.id() for g in grupo_bloco for p, _, _ in g["insts"])
            _executar_bloco_normal(
                ids_bloco,
                lambda juntar_normal, gb=grupo_bloco: _bloco_dedup(
                    ifcopenshell, cfg_local, arq, gb, params, enviar, lentas, matar, juntar_normal, crescer,
                ),
            )
        for bloco in _fatiar_blocos(fallback, tb, lambda p: (1, _peso_faces(p))):
            ids_bloco = [p.id() for p in bloco]
            _executar_bloco_normal(
                ids_bloco,
                lambda juntar_normal, bl=bloco: _bloco(
                    ifcopenshell, cfg, arq, bl, {**params, "isolado": False, "threads": 1 if len(bl) == 1 else params["threads"]},
                    enviar, lentas, matar, juntar_normal, crescer,
                )[1],
            )
    tempos["geometria_s"] = time.perf_counter() - t
    try:
        mensagens = str(ifcopenshell.get_log()).splitlines()[-50:]
    except Exception:
        mensagens = []
    enviar("fim", {"tempos": tempos, "pico_memoria_mb": pico_memoria_mb(), "mensagens": mensagens, "pos_emitir_mb": pos_emitir})


class _ErroEntregar(Exception):
    pass


class _CacheMapped:
    """Cache refcounted de malha base por chave (MappingSource, material, tipo); pico = 1 entrada viva."""

    def __init__(self):
        self._itens = {}
        self.pico = 0

    def __len__(self):
        return len(self._itens)

    def __contains__(self, chave):
        return chave in self._itens

    def inserir(self, chave, bpos, bnor, bcor, bidx, restantes):
        self._itens[chave] = [bpos, bnor, bcor, bidx, int(restantes)]
        if len(self._itens) > self.pico:
            self.pico = len(self._itens)

    def consumir(self, chave):
        bpos, bnor, bcor, bidx, rest = ent = self._itens[chave]
        if rest <= 1:
            self._itens.pop(chave, None)
        else:
            ent[4] = rest - 1
        return bpos, bnor, bcor, bidx

    def remover(self, chave):
        self._itens.pop(chave, None)

    def clear(self):
        self._itens.clear()


def _aplicar_ganchos(pid, guid, enviar, lentas, matar, crescer):
    if guid == matar:
        os._exit(3)
    if guid in lentas:
        time.sleep(lentas[guid])
    if crescer and guid in crescer:  # gancho de teste: escreve de verdade, senão a memória não é residente
        _RETIDO.append(np.ones(crescer[guid] * 2**20, dtype=np.uint8))
    enviar("feitos", pid)


def _liberar_memoria():
    if sys.platform.startswith("linux"):
        try:
            import ctypes
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            pass


def _peso_faces(p):
    tot = 0
    try:
        for r in p.Representation.Representations:
            if r.RepresentationIdentifier != "Body":
                continue
            for it in r.Items:
                subs = (it.MappingSource.MappedRepresentation.Items
                        if it.is_a("IfcMappedItem") and it.MappingSource and it.MappingSource.MappedRepresentation
                        else (it,))
                for sub in subs:
                    if sub.is_a("IfcPolygonalFaceSet"):
                        tot += len(sub.Faces or ())
                    elif sub.is_a("IfcTriangulatedFaceSet"):
                        tot += len(sub.CoordIndex or ())
                    elif sub.is_a("IfcFacetedBrep") and sub.Outer:
                        tot += len(sub.Outer.CfsFaces or ())
    except Exception:
        pass
    return tot


def _fatiar_blocos(itens, tb, peso_fn, max_itens=None, max_faces=500_000):
    blocos, atual, tot_i, tot_f = [], [], 0, 0
    for item in itens:
        ni, nf = peso_fn(item)
        if atual and (len(atual) >= tb or (max_itens is not None and tot_i + ni > max_itens) or tot_f + nf > max_faces):
            blocos.append(atual)
            atual, tot_i, tot_f = [], 0, 0
        atual.append(item)
        tot_i += ni
        tot_f += nf
    if atual:
        blocos.append(atual)
    return blocos


def _mat_assinatura(m):
    if m.is_a("IfcMaterialConstituentSet") and not getattr(m, "HasRepresentation", ()):
        return ("MCS", tuple(
            (c.Name, c.Material.id() if c.Material else 0, c.Category)
            for c in (m.MaterialConstituents or ())
        ))
    if m.is_a("IfcMaterialLayerSetUsage"):
        return ("MLSU", m.ForLayerSet.id() if m.ForLayerSet else 0, m.LayerSetDirection, m.DirectionSense, m.OffsetFromReferenceLine)
    if m.is_a("IfcMaterialProfileSetUsage"):
        return ("MPSU", m.ForProfileSet.id() if m.ForProfileSet else 0, m.CardinalPoint)
    return ("E", m.id())


def _tem_abertura(p) -> bool:
    """Abertura na peça ou no conjunto de que ela faz parte: o conversor fura as partes também."""
    vistos = set()
    while p is not None and p.id() not in vistos:
        vistos.add(p.id())
        if getattr(p, "HasOpenings", ()):
            return True
        p = next((r.RelatingObject for r in getattr(p, "Decomposes", ()) or ()), None)
    return False


def _agrupar_mapeados(ifcopenshell, arq, produtos, escala):
    """Separa `produtos` em (dedup_groups, fallback) para instâncias elegíveis de IfcMappedItem."""
    import ifcopenshell.util.element as util_e
    import ifcopenshell.util.placement as util_p

    grupos, fallback = {}, []
    for p in produtos:
        try:
            if _tem_abertura(p) or _varias_malhas(p):  # várias malhas: só `_bloco` escolhe a certa
                fallback.append(p)
                continue
            body = [r for r in p.Representation.Representations if r.RepresentationIdentifier == "Body"]
            if len(body) != 1 or len(body[0].Items) != 1:
                fallback.append(p)
                continue
            item = body[0].Items[0]
            if (not item.is_a("IfcMappedItem") or getattr(item, "StyledByItem", ())
                    or item.MappingSource is None or item.MappingSource.MappedRepresentation is None):
                fallback.append(p)
                continue
            m_mt = util_p.get_mappeditem_transformation(item)
            if m_mt is None:
                fallback.append(p)
                continue
            m_mt = np.array(m_mt, dtype=np.float64, copy=True)
            m_mt[:3, 3] *= escala
            if not np.all(np.isfinite(m_mt)) or abs(np.linalg.det(m_mt[:3, :3])) < 1e-12:
                fallback.append(p)
                continue
            m_place = (np.array(util_p.get_local_placement(p.ObjectPlacement), dtype=np.float64, copy=True)
                       if p.ObjectPlacement is not None else np.eye(4, dtype=np.float64))
            m_place[:3, 3] *= escala
            if not np.all(np.isfinite(m_place)) or abs(np.linalg.det(m_place[:3, :3])) < 1e-12:
                fallback.append(p)
                continue
            mats = tuple(sorted(
                (_mat_assinatura(r.RelatingMaterial)
                 for r in (getattr(p, "HasAssociations", ()) or ())
                 if r.is_a("IfcRelAssociatesMaterial") and getattr(r, "RelatingMaterial", None) is not None),
                key=repr,
            ))
            tp = util_e.get_type(p)
            chave = (item.MappingSource.id(), mats, tp.id() if tp is not None else 0)
            grupos.setdefault(chave, []).append((p, m_place, m_mt))
        except Exception:
            fallback.append(p)

    dedup = []
    for chave, insts in grupos.items():
        if len(insts) < 2:
            fallback.extend(p for p, _, _ in insts)
            continue
        rep_info = next(
            ((p, m_mt) for p, _mp, m_mt in insts
             if np.allclose(m_mt[:3, :3].T @ m_mt[:3, :3], np.eye(3), atol=1e-6)
             and np.linalg.det(m_mt[:3, :3]) > 0.0),
            None,
        )
        if rep_info is None:
            fallback.extend(p for p, _, _ in insts)
            continue
        dedup.append({"chave": chave, "rep": rep_info[0], "m_mt_rep": rep_info[1], "insts": insts})
    dedup.sort(key=lambda g: g["rep"].id())
    fallback.sort(key=lambda p: p.id())
    return dedup, fallback


def _bloco_dedup(ifcopenshell, cfg_local, arq, grupos_bloco, params, enviar, lentas, matar, entregar, crescer=None, cache=None):
    """Converte 1 representante por grupo com `use-world-coords=False` e instancia o grupo via `_CacheMapped`."""
    cache = _CacheMapped() if cache is None else cache
    reps = [g["rep"] for g in grupos_bloco]
    por_rep = {g["rep"].id(): g for g in grupos_bloco}
    todos_insts = {p.id(): p for g in grupos_bloco for p, _, _ in g["insts"]}
    tratados, vistos, sem = set(), set(), []

    def falhou(ids, motivo):
        sem.extend((i, todos_insts[i].GlobalId, todos_insts[i].is_a(), motivo) for i in ids)

    def _entregar(pid, item):
        try:
            entregar(item)
        except BaseException as exc:
            raise _ErroEntregar() from exc
        tratados.add(pid)

    try:
        it = ifcopenshell.geom.iterator(cfg_local, arq, params["threads"], include=reps, geometry_library=params["biblioteca"])
        try:
            if not it.initialize():
                log = " | ".join(str(ifcopenshell.get_log()).splitlines()[-3:])
                falhou(sorted(todos_insts), "initialize() falhou" + (f": {log}" if log else ""))
                return sem
            while True:
                s = it.get()
                if s.id in vistos or s.id not in por_rep:
                    if not it.next():
                        break
                    continue
                vistos.add(s.id)
                g = por_rep[s.id]
                try:
                    base = produto_para_numpy(s.geometry, paleta_da_peca(s.geometry))
                    if base is None:
                        for p, _, _ in g["insts"]:
                            _aplicar_ganchos(p.id(), p.GlobalId, enviar, lentas, matar, crescer)
                            tratados.add(p.id())
                            sem.append((p.id(), p.GlobalId, p.is_a(), "o conversor não devolveu geometria para esta peça"))
                    else:
                        bpos, bnor, bcor, bidx = base
                        cache.inserir(g["chave"], bpos, bnor, bcor, bidx, len(g["insts"]))
                        inv_mt_rep = np.linalg.inv(g["m_mt_rep"])
                        rep_id = g["rep"].id()
                        for p, m_place, m_mt in g["insts"]:
                            bp, bn, bc, bi = cache.consumir(g["chave"])
                            m_i = m_place if p.id() == rep_id else m_place @ m_mt @ inv_mt_rep
                            r_mat, t_vec = m_i[:3, :3], m_i[:3, 3]
                            pos_w = bp @ r_mat.T + t_vec
                            nor_w = _unitarias(bn.astype(np.float64) @ np.linalg.inv(r_mat)).astype(np.float32)
                            idx_w = bi.reshape(-1, 3)[:, [0, 2, 1]].ravel().astype(np.uint32) if np.linalg.det(r_mat) < 0 else bi
                            _aplicar_ganchos(p.id(), p.GlobalId, enviar, lentas, matar, crescer)
                            _entregar(p.id(), (p.id(), p.GlobalId, pos_w, nor_w, bc, idx_w))
                except _ErroEntregar:
                    raise
                except Exception as e:
                    cache.remover(g["chave"])
                    pendentes = [p.id() for p, _, _ in g["insts"] if p.id() not in tratados]
                    tratados.update(pendentes)
                    falhou(pendentes, f"o conversor falhou nesta peça: {type(e).__name__}: {e}")
                if not it.next():
                    break
        finally:
            del it
            cache.clear()
    except _ErroEntregar as e:
        raise e.__cause__
    except Exception as e:
        falhou([i for i in sorted(todos_insts) if i not in tratados], f"o conversor falhou nesta peça: {type(e).__name__}: {e}")
    else:
        falhou([i for i in sorted(todos_insts) if i not in tratados], "o conversor não devolveu geometria para esta peça")
    return sem


_SO_LINHAS = ("Curve", "Curve2D", "Curve3D", "GeometricCurveSet", "BoundingBox", "Point", "PointCloud")


def _varias_malhas(prod) -> bool:
    """A peça tem mais de uma representação que pode virar malha: o iterador a devolve mais de uma vez."""
    reps = getattr(getattr(prod, "Representation", None), "Representations", None) or ()
    return sum(r.RepresentationType not in _SO_LINHAS for r in reps) > 1


def _peso(s):
    """Entre várias malhas da mesma peça vale a do corpo ("Body"); empate: a última representação do arquivo."""
    return s.context == "Body", int(str(s.geometry.id).split("-")[0])




def _bloco(ifcopenshell, cfg, arq, bloco, params, enviar, lentas, matar, entregar=None, crescer=None):
    """Converte os produtos de um bloco com UM iterador. Devolve (lista ordenada por id, lista de sem malha).
    Com `entregar`, cada peça sai logo depois do aviso `feitos` (no modo normal em ordem de id) e a lista devolvida fica vazia."""
    porid = {p.id(): p for p in bloco}
    isolado = bool(params["isolado"]) if "isolado" in params else bool(entregar)
    ordem = sorted(porid) if entregar and not isolado else None
    prox = 0
    # a ordem de chegada muda com as threads: estas só saem no fim do iterador, com a malha de maior `_peso`
    varias = {i for i, p in porid.items() if _varias_malhas(p)} if ordem is not None else set()
    pesos, achados, vistos, com_malha, sem = {}, {}, set(), set(), []

    def falhou(ids, motivo):
        sem.extend((i, porid[i].GlobalId, porid[i].is_a(), motivo) for i in ids)

    def _entregar(pid, item):
        try:
            entregar(item)
        except BaseException as exc:
            raise _ErroEntregar() from exc
        com_malha.add(pid)

    def escoar(tudo=False):
        nonlocal prox
        if ordem is None:
            return
        while prox < len(ordem) and ordem[prox] in achados and (tudo or ordem[prox] not in varias):
            pid = ordem[prox]
            item = achados.pop(pid)
            prox += 1
            if item is not None:
                _entregar(pid, item)
        if tudo and achados:
            for pid in sorted(achados):
                item = achados.pop(pid)
                if item is not None:
                    _entregar(pid, item)

    try:
        it = ifcopenshell.geom.iterator(cfg, arq, params["threads"], include=bloco, geometry_library=params["biblioteca"])
        try:
            if not it.initialize():
                log = " | ".join(str(ifcopenshell.get_log()).splitlines()[-3:])
                falhou(list(porid), MOTIVO_SEM_GEOMETRIA if isolado else
                       "initialize() falhou" + (f": {log}" if log else ""))
                return [], sem
            while True:
                s = it.get()
                if s.id in vistos and (s.id not in varias or _peso(s) < pesos.get(s.id, (False, 0))):
                    if not it.next():
                        break
                    continue
                r = produto_para_numpy(s.geometry, paleta_da_peca(s.geometry))
                if s.id in porid:
                    vistos.add(s.id)
                    if r is not None:
                        if ordem is not None:
                            if s.id in varias:
                                pesos[s.id] = _peso(s)
                            achados[s.id] = (s.id, porid[s.id].GlobalId, *r)
                        elif not entregar:
                            achados[s.id] = r
                            com_malha.add(s.id)
                    elif ordem is not None:
                        achados.setdefault(s.id, None)
                guid = porid[s.id].GlobalId if s.id in porid else None
                if guid is not None:
                    _aplicar_ganchos(s.id, guid, enviar, lentas, matar, crescer)
                    if entregar:
                        if ordem is not None:
                            escoar()
                        elif r is not None and s.id in porid:
                            _entregar(s.id, (s.id, guid, *r))
                if not it.next():
                    break
            escoar(tudo=True)
        finally:
            del it
    except _ErroEntregar as e:
        raise e.__cause__
    except Exception as e:
        escoar(tudo=True)
        if isolado and len(porid) > 1:  # não dá para dizer qual peça deu erro: cai, e o pai confirma uma a uma
            enviar("nota", f"erro em um bloco de {len(porid)} peças ({type(e).__name__}: {e}); o filho cai para o pai testar uma a uma")
            os._exit(3)
        falhou([i for i in porid if i not in com_malha], f"o conversor falhou nesta peça: {type(e).__name__}: {e}")
    else:
        falhou([i for i in porid if i not in com_malha], "o conversor não devolveu geometria para esta peça")
    return [] if entregar else [(i, porid[i].GlobalId, *achados[i]) for i in sorted(achados)], sem


# ---- caixa substituta (D4): filho sem a biblioteca de geometria, só leitura de pontos do IFC ----
LIMITE_CAIXA_S = 5.0
CUBO_M = 0.5


def _pontos_item(util_p, item, m, saida, t_fim):
    """Pontos (arquivo) de um item levados pela matriz `m`. Só malhas, itens mapeados e extrusões simples."""
    if time.perf_counter() > t_fim:
        raise TimeoutError("limite da caixa")
    if item.is_a("IfcMappedItem"):
        mm = m @ util_p.get_mappeditem_transformation(item)
        for sub in item.MappingSource.MappedRepresentation.Items:
            _pontos_item(util_p, sub, mm, saida, t_fim)
    elif item.is_a("IfcPolygonalFaceSet") or item.is_a("IfcTriangulatedFaceSet"):
        p = np.array(item.Coordinates.CoordList, dtype=np.float64).reshape(-1, 3)
        saida.append(p @ m[:3, :3].T + m[:3, 3])
    elif item.is_a("IfcExtrudedAreaSolid"):
        perfil = item.SweptArea
        if perfil.is_a("IfcRectangleProfileDef"):
            x, y = perfil.XDim / 2.0, perfil.YDim / 2.0
            p2 = [(-x, -y), (x, -y), (x, y), (-x, y)]
        elif perfil.is_a("IfcArbitraryClosedProfileDef") and perfil.OuterCurve.is_a("IfcPolyline"):
            p2 = [tuple(q.Coordinates)[:2] for q in perfil.OuterCurve.Points]
        elif perfil.is_a("IfcArbitraryClosedProfileDef") and perfil.OuterCurve.is_a("IfcIndexedPolyCurve"):
            curva = perfil.OuterCurve  # só trechos retos: com arco, os pontos da lista não limitam a curva
            if any(not sg.is_a("IfcLineIndex") for sg in (curva.Segments or ())):
                raise ValueError("curva com arco")
            p2 = [tuple(q)[:2] for q in curva.Points.CoordList]
        else:
            raise ValueError("perfil não suportado")
        if perfil.is_a("IfcParameterizedProfileDef") and perfil.Position is not None:  # posição própria do perfil (2D)
            q = util_p.get_axis2placement(perfil.Position)
            p2 = [tuple((q @ np.array([a, b, 0.0, 1.0]))[:2]) for a, b in p2]
        d = np.array(item.ExtrudedDirection.DirectionRatios, dtype=np.float64)
        d = d / np.linalg.norm(d) * item.Depth
        base = np.array([(a, b, 0.0) for a, b in p2], dtype=np.float64)
        mm = m @ (util_p.get_axis2placement(item.Position) if item.Position is not None else np.eye(4))
        for p in (base, base + d):
            saida.append(p @ mm[:3, :3].T + mm[:3, 3])
    else:
        raise ValueError(f"item {item.is_a()} sem pontos")


def _caixa_produto(util_p, prod, escala):
    """(mínimo, máximo) em metros, no mundo. Pontos da representação; falha ou estouro ao ler os pontos: cubo de 0,5 m na posição da peça; posição ilegível: a peça falha (vai para `sem_malha`)."""
    # posição ilegível = a peça falha (vai para `sem_malha`); nunca uma caixa em posição zero
    m = util_p.get_local_placement(prod.ObjectPlacement) if prod.ObjectPlacement is not None else np.eye(4)
    try:
        t_fim = time.perf_counter() + LIMITE_CAIXA_S
        pts = []
        reps = prod.Representation.Representations
        for rep in [r for r in reps if r.RepresentationIdentifier == "Body"] or list(reps):
            for item in rep.Items:
                _pontos_item(util_p, item, m, pts, t_fim)
        p = np.vstack(pts) * escala
        if not len(p) or not np.all(np.isfinite(p)):
            raise ValueError("sem pontos")
        return p.min(axis=0), p.max(axis=0), "pontos"
    except Exception:
        c = np.asarray(m[:3, 3], dtype=np.float64) * escala
        return c - CUBO_M / 2.0, c + CUBO_M / 2.0, "cubo"


def _entrada_caixa(tx, params):
    """Filho da caixa substituta: manda `("caixa", (id, mínimo, máximo, método))` para cada id pedido."""
    enviar = _Enviador(tx)
    try:
        import ifcopenshell
        import ifcopenshell.util.placement as util_p
        import ifcopenshell.util.unit as util_u
        enviar("fase", "abrindo")
        _conferir_foto(params)
        arq = ifcopenshell.open(params["caminho"])
        _conferir_foto(params)
        escala = util_u.calculate_unit_scale(arq)  # unidade do arquivo -> metros
        falhar = os.environ.get("OBIM_TESTE_FALHAR_CAIXA")
        for i in params["ids"]:
            try:
                prod = arq.by_id(i)
                if falhar and prod.GlobalId == falhar:
                    raise RuntimeError("falha provocada pelo teste")
                mn, mx, metodo = _caixa_produto(util_p, prod, escala)
            except Exception as e:  # só esta peça falha; as outras seguem
                enviar("caixa_erro", (i, f"{type(e).__name__}: {e}"))
                continue
            enviar("caixa", (i, mn, mx, metodo))
        enviar("fim", None)
    except BaseException as e:
        enviar("erro", f"{type(e).__name__}: {str(e) or 'erro desconhecido'}")


# O alvo do spawn mora em `processo` (e o app so referencia `processo`); aqui fica o mesmo objeto.
from .processo import entrada_caixa  # noqa: E402,F401
