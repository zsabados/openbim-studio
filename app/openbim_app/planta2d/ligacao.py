# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ligacao da aba de planta com o 3D (F2-V2D-A-C7a): camada leve alimentada pelas malhas do 3D ou por parcial proprio.
Calcula no fundo (1 thread por ligacao, fila FIFO) e aplica na CamadaLeve so na thread da tela. Nunca copia a sessao.
Contrato: docs/state/reports/F2-V2D/C7-api-oraculo.md. Nao importa a janela (a janela importa este modulo, tardio)."""
from __future__ import annotations

import contextlib
import logging
import math
import os
import queue
import threading
from collections import OrderedDict, namedtuple

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication

from openbim_app import esquadrias as ES, juncoes, paredes as P, pisos, rodapes, vistas_ifc
from openbim_app.planta2d import corte_linha, desenho2d_camada, leve, materiais
from openbim_app.planta2d.aviso_geracao import AvisoGeracao
from openbim_app.planta2d.vista import VistaPlanta, calcular_hachuras
from openbim_app.viewport.captura_geometria import MAX_TRIANGULOS_CAPTURA

log = logging.getLogger(__name__)
LETRAS_SNAP = frozenset("EMIPCL")
ESPERA_LER = 5.0
ATRASO_COMPLETO_MS = 800  # espera depois do ultimo passo antes de pedir o desenho completo (C8c)
LIMITE_CACHE_COMPLETO = 4
_EPS = 1e-6
_CLASSES_ESQUADRIA = ("IfcDoor", "IfcDoorStandardCase", "IfcWindow", "IfcWindowStandardCase")
CLASSES_HIBRIDO_MOVEIS = frozenset({
    "IfcFurnishingElement",
    "IfcFurniture",
    "IfcSystemFurnitureElement",
    "IfcSanitaryTerminal",
    "IfcFlowTerminal",
    "IfcBuildingElementProxy",
    "IfcLightFixture",
})
CLASSES_HIBRIDO_ABAIXO_CORTE = frozenset({
    "IfcSlab",
    "IfcSlabStandardCase",
    "IfcGeographicElement",
})
CATEGORIAS_PLANTA_UI_OCULTAS = (
    "IfcMember",
    "IfcPlate",
    "IfcMechanicalFastener",
)


def _hibrido_moveis_ativo() -> bool:
    return os.environ.get("OBIM_HIBRIDO_MOVEIS") != "0"


def _eps_plano(z_val: float) -> float:
    return max(1e-9, 1e-12 * max(1.0, abs(z_val)))


def _abaixo_do_corte(zmax_local, z_c_local) -> bool:
    if zmax_local is None or z_c_local is None or isinstance(zmax_local, bool) or isinstance(z_c_local, bool):
        return False
    try:
        zm, zc = float(zmax_local), float(z_c_local)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(zm) and math.isfinite(zc)):
        return False
    return zm <= zc + _eps_plano(zc)


def _hibrido_estruturalmente_elegivel(ent) -> bool:
    if ent is None or getattr(ent, "HasOpenings", None):
        return False
    for rel in getattr(ent, "IsDecomposedBy", None) or ():
        if any(getattr(o, "is_a", None) and o.is_a("IfcElement") for o in (getattr(rel, "RelatedObjects", None) or ())):
            return False
    return True


def eh_hibrido_movel(ent, *, zmax_local=None, z_c_local=None) -> bool:
    if not _hibrido_estruturalmente_elegivel(ent):
        return False
    cls = ent.is_a()
    if cls in CLASSES_HIBRIDO_MOVEIS:
        return True
    if cls in CLASSES_HIBRIDO_ABAIXO_CORTE:
        return _abaixo_do_corte(zmax_local, z_c_local)
    return False
FOLGA_FUNDO = 1e-3  # o topo a menos de 1 mm abaixo do fundo ainda aparece


# gl: geracao da limpeza; gp: do parcial (None com cena); refs: niveis em subjacencia; guarda: (malhas a guardar, guids a tirar)
FOLGA_PISO = 1e-3  # sem fundo gravado, o topo que so encosta no piso nao aparece (malha em float32)


def visivel_de_fora(z0, z1, z_c, piso, zf) -> bool:
    """Peca de OUTRO pavimento na planta (F2-AJ-MOV): a base ate o corte; o topo ate o fundo gravado ou acima do piso."""
    return z0 <= z_c + leve.FOLGA_PLANO and (z1 > piso + FOLGA_PISO if zf is None else z1 >= zf - FOLGA_FUNDO)


Calculo = namedtuple("Calculo", "gl gp params preparado remover refs guarda materiais unioes camadas eixos mesmas ocultas",
                     defaults=((), ({}, ()), None, None, None, None, False, ()))  # mesmas: so a subjacencia mudou, as pecas nao


def esquadria_da_entidade(a, ent, desl=(0.0, 0.0, 0.0), verts=None, caixa=None):
    """(cat, cx, cy, ux, uy, larg, esp, ab_esq, dob_ini, peitoril_abs) em coords locais, ou None."""
    mot, d = ES._analisar(a, ent.GlobalId)
    if mot is None:
        cat, _e, _op, _w, base, s0, s1, peit, _alt, ab_esq, dob_ini, _tp = d
        k, _, _, _, _, Mw, Ms_w, x0, y0, _, y1, t = base
        ux, uy = ES._eixo_mundo_parede(base)
        orig = (Mw @ (x0, (y0 + y1) / 2.0, 0.0, 1.0))[:2] / k
        pos_m, larg, esp = (s0 + s1) / 2.0, s1 - s0, t / k
        cx = float(orig[0]) + ux * pos_m - float(desl[0])
        cy = float(orig[1]) + uy * pos_m - float(desl[1])
        peitoril_abs = float((Mw @ Ms_w)[2, 3]) / k + peit - float(desl[2])
        return (cat, cx, cy, ux, uy, larg, esp, ab_esq, dob_ini, peitoril_abs)
    cat = ES._cat_de_ent(ent)
    if cat is None or ent.ObjectPlacement is None:
        return None
    try:
        import ifcopenshell.util.placement as U
        k = P._k(a)
        M = U.get_local_placement(ent.ObjectPlacement)
        vx, vy = float(M[0, 0]), float(M[1, 0])
        vn = math.hypot(vx, vy)
        ux, uy = (vx / vn, vy / vn) if vn > 1e-9 else (1.0, 0.0)
        larg = float(getattr(ent, "OverallWidth", 0.0) or 0.0) / k
        if verts is not None and len(verts):
            cx, cy = float(verts[:, 0].mean()), float(verts[:, 1].mean())
            peit_abs = float(verts[:, 2].min())
            if larg <= 1e-6:
                larg = float(max(verts[:, 0].max() - verts[:, 0].min(), verts[:, 1].max() - verts[:, 1].min()))
        elif caixa is not None:
            cx, cy = (float(caixa[0]) + float(caixa[3])) / 2.0, (float(caixa[1]) + float(caixa[4])) / 2.0
            peit_abs = float(caixa[2])
            if larg <= 1e-6:
                larg = float(max(float(caixa[3]) - float(caixa[0]), float(caixa[4]) - float(caixa[1])))
        else:
            cx = float(M[0, 3]) / k - float(desl[0])
            cy = float(M[1, 3]) / k - float(desl[1])
            peit_abs = float(M[2, 3]) / k - float(desl[2])
        if larg <= 1e-6:
            return None
    except Exception:
        return None
    pr = ES._ler_props(ES._pset_de(ent))
    ab_esq = pr.get("AbrirEsquerda") if isinstance(pr.get("AbrirEsquerda"), bool) else None
    dob_ini = pr.get("DobradicaInicio") if isinstance(pr.get("DobradicaInicio"), bool) else None
    return (cat, cx, cy, ux, uy, larg, 0.15, ab_esq, dob_ini, peit_abs)


def _ligados(e):
    """Candidatos a nivel, na ordem: contencao propria, hospedeiro (vao/janela), o todo."""
    for r in getattr(e, "ContainedInStructure", ()) or ():
        yield r.RelatingStructure
    for r in getattr(e, "FillsVoids", ()) or ():
        yield r.RelatingOpeningElement
    for r in getattr(e, "VoidsElements", ()) or ():
        yield r.RelatingBuildingElement
    for r in getattr(e, "Decomposes", ()) or ():
        yield r.RelatingObject


def _nivel(e, vistos):
    if e is None or e.id() in vistos:
        return None
    vistos.add(e.id())
    if e.is_a("IfcBuildingStorey"):
        return e.GlobalId
    return next((n for c in _ligados(e) if (n := _nivel(c, vistos))), None)


def niveis_das_pecas(arquivo, guids=None) -> dict:
    if guids is None:
        pecas = arquivo.by_type("IfcProduct")
    else:
        pecas = []
        for g in guids:
            try:
                pecas.append(arquivo.by_guid(g))
            except Exception:
                pass
    saida = {}
    for p in pecas:
        if (n := _nivel(p, set())) is not None:
            saida[p.GlobalId] = n
    return saida


def malhas_do_lote(lote) -> dict:
    saida = {}
    for o in lote.objetos:
        pv, nv, pi, ni = (int(o[k]) for k in ("primeiro_vertice", "n_vertices", "primeiro_indice", "n_indices"))
        g = bytes(o["guid"]).rstrip(b"\0").decode("ascii")
        saida[g] = (np.asarray(lote.vertices["pos"][pv:pv + nv], np.float64),
                    (np.asarray(lote.indices[pi:pi + ni], np.int64) - pv).reshape(-1, 3))
    return saida


def _z_nivel(arquivo, pav, desl_z) -> float:
    import ifcopenshell.util.unit
    from openbim_app.desenho.planta import _origem_pavimento
    return _origem_pavimento(arquivo, pav)[2] * float(ifcopenshell.util.unit.calculate_unit_scale(arquivo)) - float(desl_z)


def faixa_do_nivel(arquivo, nivel_gid, desl_z) -> tuple:
    z0 = _z_nivel(arquivo, arquivo.by_guid(nivel_gid), desl_z)
    acima = [z for n in arquivo.by_type("IfcBuildingStorey") if (z := _z_nivel(arquivo, n, desl_z)) > z0 + 1e-9]
    return z0, min(acima, default=float("inf"))


def faixa_referencia(arquivo, nivel_gid, desl_z):
    """(gid, faixa) do nivel de cota imediatamente abaixo, ou None no mais baixo."""
    z0 = _z_nivel(arquivo, arquivo.by_guid(nivel_gid), desl_z)
    baixo = [(z, n.GlobalId) for n in arquivo.by_type("IfcBuildingStorey") if (z := _z_nivel(arquivo, n, desl_z)) < z0 - 1e-9]
    if not baixo:
        return None
    g = max(baixo)[1]
    return g, faixa_do_nivel(arquivo, g, desl_z)


def na_faixa(zmin, zmax, faixa) -> bool:
    return zmax >= faixa[0] - _EPS and zmin < faixa[1]


def _mesmas_cotas(a, b) -> bool:
    """Altura do corte e fundo (absolutos) iguais entre dois `params` de _ler_params."""
    return all(x == y if x is None or y is None else math.isclose(x, y, abs_tol=1e-9)
               for x, y in ((a[1], b[1]), (a[6], b[6])))


def _eixos_das_paredes(a, guids, desl) -> dict:
    """guid -> linha de localizacao em coords locais, ou None para parede travada; o que nao e parede fica de fora."""
    saida, (dx, dy) = {}, desl[:2]
    for g in guids:
        try:
            if not a.by_guid(g).is_a("IfcWall"):
                continue
            mot, geo = P._analisar(a, g, permitir_abertura=True)  # parede com porta ou janela tambem
            saida[g] = None if mot else ((geo.p1[0] - dx, geo.p1[1] - dy), (geo.p2[0] - dx, geo.p2[1] - dy))
        except Exception:  # noqa: BLE001  parede estragada de fora: so fica sem eixo
            log.warning("erro ao ler eixo da parede %s", g, exc_info=True)
            saida[g] = None
    return saida


class LigacaoPlanta(QObject):
    planta_atualizada = Signal()
    simplificada_mudou = Signal(bool)
    ferramenta_trocada = Signal()
    _volta = Signal(object)  # fundo -> tela (enfileirado)

    def __init__(self, janela, vista: dict, parent=None):
        super().__init__(parent)
        self._j, self._v, self._pr = janela, janela.viewport_3d, janela.projeto
        self.gid = vista["gid"]
        self._tipo = vista.get("tipo") or "PLANTA"
        self._escala = leve.escala_denominador(vista.get("escala"))
        self.camada = leve.CamadaLeve(None, 0.0, (-float("inf"), float("inf")), escala_denominador=self._escala)
        self.widget = VistaPlanta(self.camada)
        self._aberta, self._gl, self._gp, self._pend = True, 0, 0, []
        self._params = None  # (nivel, z_c, faixa, desl, ref, abaixo); ref/abaixo = (gid, faixa) dos niveis de baixo; so a tela grava
        self._refazer_pendente = False  # menu mudou antes do 1o aplicar: refaz no fim dele
        self._cam, self._cam_grupos, self._cam_params = {}, {}, None  # linhas de camada (so o fundo e _ao_limpar, sob _tr)
        self._guarda, self._mats_guarda = {}, {}  # malhas/materiais dos niveis de baixo (so o fundo e _ao_limpar mexem, sob _tr)
        salvo = self._pr.lateral.obter("subjacencia", "atual") or {}  # {gid da planta: gid do nivel}
        self._ate = salvo.get(self.gid)  # nivel mais fundo da subjacencia
        self._ligado, self._lidos = self._ate is not None, set()  # _lidos: niveis de baixo cujas malhas ja foram pedidas
        self.materiais, self._eixos = {}, {}  # _eixos: parede -> linha de localizacao local (ima)
        self._fila, self._tr, self._fundo, self._postados = queue.Queue(), threading.Lock(), 0, 0
        self._ger = janela.gerente_planta()  # antes de ligar sinais e thread: se falhar, nada fica vivo
        self._volta.connect(self._na_tela)
        self._ligacoes = [(self._v.pecas_mudaram, self._ao_lote), (self._v.cena_limpa, self._ao_limpar),
                          (self._v.selecao_mudou, self._espelhar_selecao),
                          (self._v.escondidos_mudaram, self._espelhar_escondidos)]
        for sinal, slot in self._ligacoes:
            sinal.connect(slot)
        self.widget.selecao_pedida.connect(self._ao_pedir_selecao)  # morre com o widget; fora da lista de desligar
        self._carregada = False
        self.planta_atualizada.connect(self._repintar)  # metodo, nao widget.update: o slot nao fica preso na conexao
        self.widget.destroyed.connect(lambda *_: self.fechar())
        self.widget.definir_selecao(self._v.guids_selecionados())
        self.widget.definir_escondidos(self._v.escondidos())
        self.widget._prover_cotas = self.cotas_temporarias
        self.widget._prover_alcas = self.alcas_parede
        self.ferramenta = None
        self._simpl, self._chave, self._completo, self._rev_leve = self._tipo != "FORRO", None, None, {}  # completo: (revisao, grupos)
        self._hach, self._hach_pedida = {}, None  # hachura do completo (fundo); completo com pedido em voo
        self._parcial_em_voo, self._base_em_voo = False, None
        self._corte = None  # (pavimento, altura do corte) relidos a cada passo
        self._devendo, self._base = {}, None  # guid -> revisao do passo ainda sem desenho; base do completo (None = pedir inteiro)
        self._vistas, self._faixa = set(), None  # vistas e grupos delas (acumula: apagado some do arquivo); faixa da propria
        self._ocultas = set()  # fora da faixa da vista: nem o completo nem o motor rapido as mostram
        self._extras = set()  # pecas visiveis ja mandadas ao completo alem das do pavimento
        self._pegadas, self._motor_pecas = None, None  # cache de pegadas por guid e ids do motor rapido
        self._hibrido, self._hibrido_cls, self._hibrido_guids, self._hibrido_base = {}, {}, set(), None
        self._hibrido_pendentes: dict[str, str] = {}
        self._hibrido_rev, self._hibrido_fallback, self._hibrido_recusados, self._excluir_em_voo = {}, set(), set(), set()
        self._hibrido_em_voo, self._hibrido_gen = 0, 0
        self._hibrido_tocados = set()  # mexidos em passo so de movel: o grupo deles no completo e velho
        self._ger.pronto.connect(self._ao_pronto)
        self._ger.falhou.connect(self._ao_falhou)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(ATRASO_COMPLETO_MS)
        self._timer.timeout.connect(self.pedir_completo)
        # desenho 2D (S11-C5): lido (mundo), entregue a tela, guids que ja foram desenho (os apagados nao estao no arquivo)
        self._des_lidos, self._des_na_tela, self._des_guids = (), (), set()
        self._cortes_lidos = ()  # linhas de corte (mundo), lidas junto com o desenho 2D (B7)
        self._des_passos = []  # passos ainda sem classificar (so a tela mexe)
        self._timer_des = QTimer(self)  # modelo ocupado: tenta de novo
        self._timer_des.setSingleShot(True)
        self._timer_des.setInterval(150)
        self._timer_des.timeout.connect(self._pedir_desenhos)
        self.falha = None  # None, "erro", "cancelada" ou "incompleta": o ultimo desenho completo
        self._iniciar()
        self.aviso = None if self._tipo == "FORRO" else AvisoGeracao(self)

    def _iniciar(self) -> None:
        """Thread de fundo e primeira carga (ponto de troca da ligacao do corte)."""
        threading.Thread(target=self._laco, args=(self._fila,), daemon=True).start()
        self._pedir_desenhos()
        desl = self._desl_3d()
        self._submeter(lambda: self._trabalho(lambda a: ({}, ()), self._gl, None, desl))
        self._completo_apos_leve()

    def _hibrido_ativo(self) -> bool:
        return (
            getattr(self._v, "_cena", None) is not None
            and self._params is not None
            and self._tipo not in ("FORRO", "CORTE")
            and _hibrido_moveis_ativo()
        )

    def _snapshot_caixas_zmax(self) -> dict[str, float]:
        lock = getattr(self._v, "_caixas_lock", None)
        with (lock if lock is not None else contextlib.nullcontext()):
            itens = list(self._v._caixas.items())
        saida = {}
        for g, caixa in itens:
            try:
                if caixa is None or len(caixa) != 2 or len(caixa[1]) < 3:
                    continue
                zmax = float(caixa[1][2])
            except (TypeError, ValueError, IndexError):
                continue
            if math.isfinite(zmax):
                saida[g] = zmax
        return saida

    def _limpar_hibrido(self) -> None:
        self._hibrido.clear()
        self._hibrido_cls.clear()
        self._hibrido_guids.clear()
        self._hibrido_pendentes.clear()
        self._hibrido_rev.clear()
        self._hibrido_fallback.clear()
        self._hibrido_recusados.clear()
        self._hibrido_base = None
        self._hibrido_tocados.clear()
        self._hibrido_em_voo = 0
        self._hibrido_gen += 1

    def _remover_guids_hibrido(self, guids, *, recusar: bool = False) -> None:
        for g in guids:
            self._hibrido.pop(g, None)
            self._hibrido_cls.pop(g, None)
            self._hibrido_guids.discard(g)
            self._hibrido_pendentes.pop(g, None)
            self._hibrido_rev.pop(g, None)
            self._hach.pop(g, None)
            if recusar:
                self._hibrido_recusados.add(g)
                self._hibrido_tocados.discard(g)
            else:
                self._hibrido_recusados.discard(g)

    def _nivel_vale(self, ent, pav_gid) -> bool:
        n = _nivel(ent, set())
        return n == pav_gid or (self._tipo == "PLANTA" and n is not None)

    # --- desenho 2D (S11-C5) ---
    def _pedir_desenhos(self, resumo=None) -> None:
        """Le no fundo. Com `resumo`, pede o completo depois, a menos que o passo so tenha mexido em desenho 2D."""
        gl = self._gl
        if resumo is not None:
            self._des_passos.append(resumo)
        passos, self._des_passos = self._des_passos, []
        hibrido_ativo = self._hibrido_ativo() and (self._completo is not None or self._chave is not None)
        hib_guids = set(self._hibrido_guids)
        hib_pend = set(self._hibrido_pendentes)
        hib_recusados = set(self._hibrido_recusados)
        hib_base = self._hibrido_base
        pav_gid = self._params[0] if self._params is not None else None
        z_c_snap = self._params[1] if self._params is not None else None
        caixas_map = self._snapshot_caixas_zmax() if hibrido_ativo else {}

        def de_peca(r):
            guids = {*r.criados, *r.alterados, *r.apagados} - set(r.so_vista)
            lateral = {c for lado in r[3:6] for c, _ in lado}
            if guids <= self._vistas | self._des_guids and (guids or r.so_vista or lateral == {"subjacencia"}):
                return False  # passo so de vista: nao muda o desenho das pecas
            return not guids or any(r[3:6]) or not guids <= self._des_guids

        def so_tipo(a, r):  # edicao so de tipo: as pecas dele nao vem no resumo (por passo, nao no acumulado)
            es = {g: a.by_guid(g) for g in {*r.criados, *r.alterados} - {*r.so_vista, *r.apagados}}
            return (not r.apagados and all(e.is_a("IfcTypeObject") or e.is_a("IfcSpatialStructureElement") for e in es.values())
                    and any(es[g].is_a("IfcTypeObject") for g in set(es) - set(r.criados)))  # tipo novo nao tem peca

        def fn():
            from openbim_app.sessao_modelo import ModeloOcupado
            inteiro = faixa_mudou = False
            hib_acao = escala = None
            try:
                with self._pr.sessao.ler(espera=ESPERA_LER) as a:
                    self._des_guids.update(desenho2d_camada.guids(a))  # acumula: o apagado nao esta no arquivo
                    lidos = self._ler_desenhos(a), self._ler_cortes(a)
                    self._des_guids.update(c.gid for c in lidos[1])  # mexer só no corte não pede o completo
                    try:
                        vistas = [v for v in a.by_type("IfcAnnotation") if v.ObjectType == "DRAWING"]
                        grupos = [g for g in a.by_type("IfcGroup") if g.ObjectType == "DRAWING"]
                        self._vistas.update(x.GlobalId for x in (*vistas, *grupos))
                        escala = leve.escala_denominador(vistas_ifc.ler_vista(a, self.gid)["escala"])
                        if self._tipo == "PLANTA":
                            faixa = leve.ler_faixa(a, self.gid)
                            faixa_mudou, self._faixa = self._faixa is not None and faixa != self._faixa, faixa
                    except Exception:  # noqa: BLE001  vista apagada ou estragada: fica como esta
                        log.warning("planta %s: vista nao relida", self.gid, exc_info=True)
                    try:
                        inteiro = any([so_tipo(a, r) for r in passos if de_peca(r)])
                    except Exception:  # noqa: BLE001  na duvida, pedido inteiro
                        log.warning("planta %s: passo nao classificado", self.gid, exc_info=True)
                        inteiro = True
                    if self._params is not None:  # sem passo tambem: a limpeza do 3D esvazia os passos
                        try:
                            novos = self._ler_params(a, self._params[3])  # storey movido: nenhuma peca avisa
                            self._corte = novos[:2]
                            # a leve e as ocultas sairam do corte e do fundo absolutos de _params
                            faixa_mudou |= self._tipo == "PLANTA" and not _mesmas_cotas(self._params, novos)
                        except Exception:  # noqa: BLE001  sem saber o corte: o proximo pedido e inteiro
                            log.warning("planta %s: altura do corte nao relida", self.gid, exc_info=True)
                            self._corte = (None, None)
                    completo = any(map(de_peca, passos))
                    if (
                        completo and not inteiro and hibrido_ativo and passos and pav_gid is not None
                        and (hib_base is None or (self._corte is not None and self._corte == hib_base[:2]))
                        and not any(any(r[3:6]) for r in passos)
                    ):
                        z_c_atual = self._corte[1] if (self._corte and self._corte[1] is not None) else z_c_snap
                        tocadas = set().union(*(({*r.criados, *r.alterados, *r.apagados} - set(r.so_vista)) for r in passos))
                        criados = set().union(*(r.criados for r in passos))
                        apagados = set().union(*(r.apagados for r in passos))
                        alvos_hib = tocadas - ({pav_gid} if len(tocadas) > 1 and pav_gid not in criados and pav_gid not in apagados else set())
                        if alvos_hib:
                            apagar_hib, despromover_hib, atualizar_hib, so_hib = [], [], {}, True
                            for g in alvos_hib:
                                try:
                                    ent = a.by_guid(g)
                                except (RuntimeError, TypeError):
                                    ent = None
                                if ent is None:
                                    if g in hib_guids:
                                        apagar_hib.append(g)
                                    elif g in hib_pend:
                                        apagar_hib.append(g)
                                        so_hib = False
                                    else:
                                        so_hib = False
                                elif g in hib_guids:
                                    cls_e = ent.is_a()
                                    if (
                                        not _hibrido_estruturalmente_elegivel(ent)
                                        or (cls_e not in CLASSES_HIBRIDO_MOVEIS and cls_e not in CLASSES_HIBRIDO_ABAIXO_CORTE)
                                        or (
                                            cls_e in CLASSES_HIBRIDO_ABAIXO_CORTE
                                            and g in caixas_map
                                            and not _abaixo_do_corte(caixas_map[g], z_c_atual)
                                        )
                                    ):
                                        despromover_hib.append(g)
                                        so_hib = False
                                    elif self._nivel_vale(ent, pav_gid):
                                        atualizar_hib[g] = cls_e
                                    else:
                                        apagar_hib.append(g)
                                elif g in hib_pend:
                                    cls_e = ent.is_a()
                                    if not _hibrido_estruturalmente_elegivel(ent) or (
                                        cls_e not in CLASSES_HIBRIDO_MOVEIS and cls_e not in CLASSES_HIBRIDO_ABAIXO_CORTE
                                    ):
                                        despromover_hib.append(g)
                                    so_hib = False
                                else:
                                    cls_e = ent.is_a()
                                    elegivel = (
                                        g not in hib_recusados
                                        and _hibrido_estruturalmente_elegivel(ent)
                                        and (
                                            (
                                                cls_e in CLASSES_HIBRIDO_MOVEIS
                                                and (g in caixas_map or (g in criados and getattr(ent, "Representation", None)))
                                            )
                                            or (
                                                cls_e in CLASSES_HIBRIDO_ABAIXO_CORTE
                                                and g not in criados
                                                and g in caixas_map
                                                and _abaixo_do_corte(caixas_map[g], z_c_atual)
                                            )
                                        )
                                    )
                                    if elegivel:
                                        if self._nivel_vale(ent, pav_gid):
                                            atualizar_hib[g] = cls_e
                                        else:
                                            apagar_hib.append(g)
                                    else:
                                        so_hib = False
                            if despromover_hib or (not so_hib and apagar_hib):
                                hib_acao = ((), tuple(apagar_hib), {}, tuple(despromover_hib))
                            elif so_hib:
                                completo = False
                                hib_acao = (tuple(sorted(tocadas)), tuple(apagar_hib), atualizar_hib, ())
                    completo = completo or faixa_mudou
            except ModeloOcupado:
                return gl, passos, False, None, False, None, None, False
            except Exception:  # vista estragada: fica o que esta na tela; o passo segue como passo de peca
                log.warning("planta %s: leitura do desenho 2D falhou", self.gid, exc_info=True)
                return gl, passos, bool(passos), (), bool(passos), None, escala, faixa_mudou
            return gl, passos, completo, (lidos,), inteiro, hib_acao, escala, faixa_mudou
        if self._aberta:
            self._submeter(fn, self._desenhos_lidos, sempre=True)  # nao depende da cena: a limpeza nao descarta

    def _desenhos_lidos(self, r) -> None:
        gl, passos, completo, lidos, inteiro, hib_acao, escala, faixa_mudou = r
        if faixa_mudou and self._aberta:  # mesmo apos limpeza: _params pode ser o velho
            self._recarregar()
            completo, hib_acao = False, None  # a recarga ja pede tudo
        if escala is not None and escala != self._escala:
            self._mudar_escala(escala)
        if inteiro:  # invalida tambem o que esta em voo
            self._base = self._base_em_voo = None
            self._limpar_hibrido()
        if completo and gl == self._gl:  # limpeza nao pede desenho sozinha
            self._timer.start()  # 1 pedido do completo, ATRASO_COMPLETO_MS depois do ultimo passo
        if lidos and not completo:  # nenhum pedido vai limpar a vista da divida, e a divida impede guardar o cache
            self._devendo = {g: v for g, v in self._devendo.items() if g not in self._vistas}
        if lidos is None:
            if gl == self._gl:
                self._des_passos[:0] = passos  # classifica quando conseguir ler
            self._timer_des.start()
        else:
            if lidos:
                self._des_lidos, self._cortes_lidos = lidos[0]
                self._entregar_desenhos()
            if hib_acao is not None and gl == self._gl and self._aberta:
                self._tratar_acao_hibrida(*hib_acao)

    def _recarregar(self) -> None:
        """Faixa nova: descarta o que foi calculado ou pedido e refaz como na abertura (o que volta a aparecer
        so existe no 3D). shortcut: a planta pisca; recalcular so o que mudou quando isso incomodar."""
        from openbim_app.sessao_modelo import ModeloOcupado
        if not self._aberta:
            return
        self._ao_limpar()
        self._params, self._carregada, self._lidos = None, False, set()
        gl, desl = self._gl, self._desl_3d()

        def fn():
            try:
                return self._trabalho(lambda a: ({}, ()), gl, None, desl)
            except ModeloOcupado:
                return False

        def depois(calc):
            if calc is not False:
                self._depois_calculo(calc)
            elif gl == self._gl:  # a camada ja foi limpa: sem nova tentativa a planta ficaria em branco
                QTimer.singleShot(150, self._recarregar)
        self._submeter(fn, depois)
        self._completo_apos_leve()

    def _ler_desenhos(self, a) -> tuple:
        return desenho2d_camada.ler(a, self.gid)

    def _ler_cortes(self, a) -> tuple:
        return corte_linha.ler(a)

    def _desl_desenhos(self) -> tuple:
        return self._params[3] if self._params is not None else self._desl_3d()

    def _entregar_desenhos(self) -> None:
        self.widget.definir_cortes(corte_linha.na_cena(self._cortes_lidos, self._desl_desenhos()))
        novos = desenho2d_camada.na_cena(self._des_lidos, self._desl_desenhos())
        if novos != self._des_na_tela:  # aba sem mudanca nao e refeita
            self._des_na_tela = novos
            self.widget.definir_desenhos(novos)

    # --- desenho completo (C8c) ---
    def simplificada(self) -> bool:
        return self._simpl

    def _definir_simplificada(self, v) -> None:
        v = v and self._tipo != "FORRO"  # forro nao tem desenho completo: a leve e a unica
        if v != self._simpl:
            self._simpl = v
            self.simplificada_mudou.emit(v)

    def _completo_apos_leve(self, voltas=1) -> None:
        """Ao abrir, o completo disputa o Python com a leve: so e pedido depois dela. Marco na fila FIFO, que anda mesmo
        se o calculo falhar. 2 voltas: a 1a so passa depois que os parametros enfileiraram a carga das malhas."""
        def chegou(gl):
            if gl != self._gl:  # limpeza nao pede desenho sozinha
                return
            if voltas:
                self._completo_apos_leve(voltas - 1)
            elif self._completo is None and self._chave is None and not self._timer.isActive():  # um passo ja cuidou
                self.pedir_completo()
        gl = self._gl
        self._submeter(lambda: gl, chegou)

    def _cache_completo(self):
        c = getattr(self._j, "_cache_completo", None)
        return c if isinstance(c, OrderedDict) else None

    def _chave_cache_completo(self, rev):
        if self._params is None or self._tipo == "FORRO":
            return None
        base = self._base_de_agora()
        if base is None or any(x is None for x in base):
            return None
        return (self.gid, self._tipo, base, self._params[2], self._escala, rev)

    def _guardar_cache_completo(self, rev, grupos, hach, incompleta, motor, pegadas=None) -> None:
        cache = self._cache_completo()
        chave = self._chave_cache_completo(rev)
        if cache is None or chave is None or incompleta:
            return
        hib = (
            dict(self._hibrido),
            dict(self._hibrido_cls),
            set(self._hibrido_guids),
            self._hibrido_base,
            dict(self._hibrido_pendentes),
        )
        cache[chave] = (
            dict(grupos), dict(hach), bool(incompleta),
            list(motor) if motor is not None else None,
            dict(pegadas) if pegadas is not None else None,
            hib,
            self._extras | self._hibrido_guids | set(self._hibrido_pendentes),  # o que este desenho ja viu
        )
        cache.move_to_end(chave)
        while len(cache) > LIMITE_CACHE_COMPLETO:
            cache.popitem(last=False)

    def _atualizar_cache_completo_lru(self) -> None:
        if (
            self._completo is not None
            and self._base is not None
            and self._base == self._base_de_agora()
            and not self._simpl
            and not self._devendo
            and self._chave is None
            and not self._hibrido_fallback
            and self._hibrido_em_voo == 0
        ):
            self._guardar_cache_completo(
                self._pr.historico.revisao,
                self._completo[1],
                self._hach,
                self._simpl,
                self._motor_pecas,
                self._pegadas,
            )

    def _restaurar_cache_completo(self, rev, base) -> bool:
        cache = self._cache_completo()
        chave = self._chave_cache_completo(rev)
        if cache is None or chave is None or chave not in cache:
            return False
        entrada = cache[chave]
        if len(entrada) > 6 and self._visiveis_3d() - entrada[6]:  # o 3D entregou peca depois de guardado
            return False
        cache.move_to_end(chave)
        self._extras = set(entrada[6]) if len(entrada) > 6 else set()
        grupos, hach, incompleta, motor = entrada[:4]
        pegadas = entrada[4] if len(entrada) > 4 else None
        hib = entrada[5] if len(entrada) > 5 else None
        self._completo, self._hach = (rev, dict(grupos)), dict(hach)
        self._pegadas = dict(pegadas) if pegadas is not None else None
        self._motor_pecas = list(motor) if motor is not None else None
        if hib is not None:
            self._hibrido = dict(hib[0])
            self._hibrido_cls = dict(hib[1])
            self._hibrido_guids = set(hib[2])
            self._hibrido_base = hib[3]
            self._hibrido_rev = dict.fromkeys(self._hibrido, rev)
            self._hibrido_pendentes = dict(hib[4]) if len(hib) > 4 else {}
            self._hibrido_tocados.clear()
        else:
            self._limpar_hibrido()
        self._devendo = {g: v for g, v in self._devendo.items() if v > rev}
        pode_parcial = motor is not None and (motor == [] or self._pegadas is not None)
        self._base = base if pode_parcial and not incompleta else None
        self._hach_pedida = None
        self._definir_simplificada(bool(incompleta))
        self._trocar()
        if self._hibrido_pendentes and self._hibrido_ativo():
            caixas = self._snapshot_caixas_zmax()
            z_c = base[1]
            prontos_rest = {}
            descartou_algum = False
            for g, cls in list(self._hibrido_pendentes.items()):
                if g not in caixas:
                    continue
                self._hibrido_pendentes.pop(g, None)
                if cls in CLASSES_HIBRIDO_ABAIXO_CORTE and not _abaixo_do_corte(caixas[g], z_c):
                    descartou_algum = True
                    continue
                self._hibrido_guids.add(g)
                self._hibrido_cls[g] = cls
                prontos_rest[g] = cls
            if prontos_rest:
                self._atualizar_hibrido(prontos_rest, pendentes_orig=set(prontos_rest))
            elif descartou_algum:
                self._atualizar_cache_completo_lru()
        self.planta_atualizada.emit()
        return True

    def _visiveis_3d(self) -> set:
        """Guids de qualquer pavimento cuja caixa no 3D esta na faixa de vista; vazio no forro e no corte."""
        if self._tipo != "PLANTA" or self._params is None:
            return set()
        base = self._base_de_agora()
        z_c = self._params[1] if base is None else base[1]
        piso, zf = self._params[2][0], self._params[6] if len(self._params) > 6 else None
        with getattr(self._v, "_caixas_lock", None) or contextlib.nullcontext():
            caixas = list(self._v._caixas.items())
        return {g for g, (mn, mx) in caixas if visivel_de_fora(mn[2], mx[2], z_c, piso, zf)}

    def _coletar_hibrido_candidatos(self) -> tuple[dict[str, str], dict[str, str]]:
        from openbim_app.desenho.selecao import _candidatos_planta
        from openbim_app.sessao_modelo import ModeloOcupado
        if self._params is None:
            return {}, {}
        caixas = self._snapshot_caixas_zmax()
        base_agora = self._base_de_agora()
        z_c = base_agora[1] if base_agora is not None else self._params[1]
        cats = tuple(getattr(self, "_categorias_ocultas", ()) or ()) + CATEGORIAS_PLANTA_UI_OCULTAS
        prontos, pendentes = {}, {}
        visiveis = self._visiveis_3d()
        try:
            with self._pr.sessao.ler(espera=ESPERA_LER) as a:
                pav = a.by_guid(self._params[0])
                for e in _candidatos_planta(pav, visiveis):
                    if not getattr(e, "Representation", None) or any(e.is_a(c) for c in cats):
                        continue
                    if not _hibrido_estruturalmente_elegivel(e):
                        continue
                    cls = e.is_a()
                    if cls not in CLASSES_HIBRIDO_MOVEIS and cls not in CLASSES_HIBRIDO_ABAIXO_CORTE:
                        continue
                    g = e.GlobalId
                    if g in caixas:
                        if cls in CLASSES_HIBRIDO_MOVEIS or _abaixo_do_corte(caixas[g], z_c):
                            prontos[g] = cls
                    else:
                        pendentes[g] = cls
                return prontos, pendentes
        except (ModeloOcupado, RuntimeError):
            return {}, {}

    def _processar_hibrido(self, malhas_raw: dict, cls_map: dict, z_c: float, mats: dict, esc: float):
        from obim_geometria.pecas import desenhar_peca_malha
        from openbim_app.planta2d import completo
        grupos, fallbacks = {}, []
        for g, malha in malhas_raw.items():
            if malha is None:
                fallbacks.append(g)
                continue
            verts, tris = malha
            if (
                verts is None or tris is None
                or getattr(verts, "ndim", 0) != 2 or verts.shape[0] == 0 or verts.shape[1] < 3
                or len(tris) > leve.MAX_TRIANGULOS_PLANTA
            ):
                fallbacks.append(g)
                continue
            cls_g = cls_map.get(g)
            if cls_g in CLASSES_HIBRIDO_ABAIXO_CORTE and not _abaixo_do_corte(float(verts[:, 2].max()), z_c):
                fallbacks.append(g)
                continue
            try:
                res = desenhar_peca_malha(verts, tris, z_c)
            except Exception:  # noqa: BLE001
                log.warning("planta %s: desenhar_peca_malha falhou em %s", self.gid, g, exc_info=True)
                res = None
            if res is None:
                fallbacks.append(g)
                continue
            if cls_g in CLASSES_HIBRIDO_ABAIXO_CORTE and res[0]:
                fallbacks.append(g)
                continue
            corte, vista = res
            todos = corte + vista
            caixa = None
            if todos:
                pts = np.vstack(todos)
                caixa = (float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max()))
            grupos[g] = completo.Grupo(g, cls_g or "IfcFurnishingElement", corte, vista, (), caixa, None)
        hach = calcular_hachuras(grupos, mats, esc) if grupos else {}
        return grupos, hach, fallbacks

    def _atualizar_hibrido(self, alvos_cls: dict[str, str], apagar=(), *, limpar: bool = False, pendentes_orig=()) -> None:
        gl = self._gl
        base_esp = self._base_de_agora()
        if base_esp is None or self._params is None or self._v._cena is None:
            return
        z_c = base_esp[1]
        rev = self._pr.historico.revisao
        cena = self._v._cena
        mats_base = dict(self.materiais)
        esc = self.camada.escala_denominador
        alvos = dict(alvos_cls)
        apagar_t = tuple(apagar)
        pend_orig_t = tuple(pendentes_orig)
        gen = self._hibrido_gen
        self._hibrido_em_voo += 1

        def fn():
            from openbim_app.sessao_modelo import ModeloOcupado
            try:
                if not self._aberta or gl != self._gl:
                    return gl, gen, None
                mats = dict(mats_base)
                faltam_mat = [g for g in alvos if g not in mats]
                if faltam_mat:
                    try:
                        with self._pr.sessao.ler(espera=ESPERA_LER) as a:
                            mats.update(materiais.materiais_das_pecas(a, faltam_mat))
                    except (ModeloOcupado, RuntimeError):
                        pass
                    except Exception:
                        log.warning("planta %s: materiais hibridos nao lidos", self.gid, exc_info=True)
                malhas_raw = {}
                for g in alvos:
                    if not self._aberta or gl != self._gl:
                        return gl, gen, None
                    try:
                        malhas_raw[g] = cena.geometria(g, leve.MAX_TRIANGULOS_PLANTA)
                    except (ValueError, RuntimeError):
                        malhas_raw[g] = None
                grupos, hach, fallbacks = self._processar_hibrido(malhas_raw, alvos, z_c, mats, esc)
                if pend_orig_t:
                    return gl, gen, (base_esp, rev, grupos, hach, apagar_t, fallbacks, alvos, limpar, mats, {}, (), pend_orig_t)
                return gl, gen, (base_esp, rev, grupos, hach, apagar_t, fallbacks, alvos, limpar, mats)
            except Exception:  # noqa: BLE001
                log.warning("planta %s: calculo hibrido no fundo falhou", self.gid, exc_info=True)
                return gl, gen, None

        self._submeter(fn, self._aplicar_hibrido)

    def _aplicar_hibrido(self, r, *, contado: bool = True) -> None:
        if r is None or not self._aberta:
            return
        gl, gen, payload = r
        if contado and gl == self._gl and gen == self._hibrido_gen:
            self._hibrido_em_voo = max(0, self._hibrido_em_voo - 1)
        if payload is None or gl != self._gl or gen != self._hibrido_gen:
            return
        if len(payload) >= 11:
            base_esp, rev, grupos, hach, apagar_t, fallbacks, alvos, limpar, mats, promovidos, desc_pend = payload[:11]
            pend_orig = payload[11] if len(payload) > 11 else ()
        else:
            base_esp, rev, grupos, hach, apagar_t, fallbacks, alvos, limpar, mats = payload
            promovidos, desc_pend, pend_orig = {}, (), ()
        if self._base_de_agora() != base_esp:
            return
        if limpar:
            self._hibrido.clear()
            self._hibrido_rev.clear()
        apagar_set = set(apagar_t)
        self._remover_guids_hibrido(apagar_t)
        for g in desc_pend:
            self._hibrido_pendentes.pop(g, None)
        era_pend = {g for g in pend_orig if g not in apagar_set and g not in self._hibrido_recusados}
        for g, cls in promovidos.items():
            if g not in apagar_set and g not in self._hibrido_recusados and g in self._hibrido_pendentes:
                self._hibrido_pendentes.pop(g, None)
                self._hibrido_guids.add(g)
                self._hibrido_cls[g] = cls
                era_pend.add(g)
        for g, grupo in grupos.items():
            if g not in self._hibrido_guids:
                continue
            self._hibrido[g] = grupo
            self._hibrido_cls[g] = alvos.get(g, grupo.classe)
            self._hibrido_rev[g] = rev
            self._hibrido_recusados.discard(g)
            if g in hach:
                self._hach[g] = hach[g]
            else:
                self._hach.pop(g, None)
            if g in mats and g not in self.materiais:
                self.materiais[g] = mats[g]
        for g in fallbacks:
            if not limpar and g not in self._hibrido_guids:
                continue
            self._remover_guids_hibrido((g,), recusar=True)
            ja_no_completo = self._completo is not None and g in self._completo[1]
            if g in self._excluir_em_voo or (self._chave is None and not (g in era_pend and ja_no_completo)):
                self._hibrido_fallback.add(g)
        self._hibrido_base = base_esp
        self._trocar()
        self.planta_atualizada.emit()
        if self._hibrido_fallback and self._chave is None and self._completo is not None and self._base == base_esp:
            fb = set(self._hibrido_fallback)
            self._hibrido_fallback.clear()
            self._devendo.update(dict.fromkeys(fb, self._pr.historico.revisao))
            self.pedir_completo()
        else:
            self._atualizar_cache_completo_lru()

    def _tratar_acao_hibrida(
        self,
        tocadas: tuple[str, ...],
        apagar_hib: tuple[str, ...],
        atualizar_hib: dict[str, str],
        despromover_hib: tuple[str, ...] = (),
    ) -> None:
        caixas = self._snapshot_caixas_zmax()
        base_agora = self._base_de_agora()
        z_c = base_agora[1] if base_agora is not None else None
        desp_list = list(despromover_hib)
        revalidar_occt = []
        atualizar_ok = {}
        for g, cls in atualizar_hib.items():
            if g in self._hibrido_recusados:
                continue
            if cls in CLASSES_HIBRIDO_ABAIXO_CORTE and g in caixas and not _abaixo_do_corte(caixas[g], z_c):
                if g in self._hibrido_guids or g in self._hibrido_pendentes:
                    desp_list.append(g)
                else:
                    revalidar_occt.append(g)
                continue
            atualizar_ok[g] = cls
        desp_set = set(desp_list)
        revalidar_set = set(revalidar_occt)
        if desp_list:
            self._remover_guids_hibrido(desp_list, recusar=True)
            rev = self._pr.historico.revisao
            self._devendo.update(dict.fromkeys(desp_list, rev))
            if not despromover_hib and not self._timer.isActive():
                self._timer.start()
        if revalidar_occt:
            self._devendo.update(dict.fromkeys(revalidar_occt, self._pr.historico.revisao))
            if not self._timer.isActive():
                self._timer.start()
        for g in tocadas:
            if g not in desp_set and g not in revalidar_set and g not in self._hibrido_recusados:
                self._devendo.pop(g, None)
        self._remover_guids_hibrido(apagar_hib)
        for g, cls in atualizar_ok.items():
            self._hibrido_pendentes.pop(g, None)
            self._hibrido_guids.add(g)
            self._hibrido_cls[g] = cls
        self._hibrido_tocados -= revalidar_set  # voltam ao completo: nao podem ser tirados dele
        self._hibrido_tocados |= set(tocadas) - desp_set - revalidar_set - self._hibrido_recusados
        self._avancar_completo()
        prontos_3d = {g: cls for g, cls in atualizar_ok.items() if g in caixas}
        if prontos_3d:
            self._atualizar_hibrido(prontos_3d)
        elif apagar_hib or desp_list:
            self._trocar()
            self.planta_atualizada.emit()
            if not desp_list:
                self._atualizar_cache_completo_lru()

    def _mudar_escala(self, escala) -> None:
        """So a hachura muda: a da leve e refeita aqui; a do completo, pelo _trocar."""
        self._escala = self.camada.escala_denominador = escala
        self.widget.update()  # símbolos de corte e de nível são em mm de papel

        def recolher(_):  # na tela, depois de toda conta pedida antes da troca (pode ter saido na escala velha)
            pecas = {g: dict(d) for g, d in self.camada._p.items() if d["aneis"]}
            mats = dict(self.materiais)

            def hachurar():
                for g, d in pecas.items():
                    d["hachura"] = leve.hachura_com_teto(d["aneis"], mats.get(g), escala)
                return pecas
            self._submeter(hachurar, aplicar)

        def aplicar(pecas):
            atuais = self.camada._p
            self.camada.aplicar({g: d for g, d in pecas.items() if g in atuais and atuais[g]["aneis"] is d["aneis"]})
            self._trocar()
            self.planta_atualizada.emit()
        self._submeter(lambda: True, recolher)

    def _avancar_completo(self) -> None:
        """Passo so de movel nao pede o completo: tira dele os moveis mexidos e, sem peca devendo, ele vale na revisao de
        agora (o 3D pode reenviar paredes que nao mudaram, e elas ficariam na leve sem aviso)."""
        if self._completo is None or not self._hibrido_tocados:
            return
        rev, grupos = self._completo
        if self._base is not None and not self._devendo and self._chave is None and not self._timer.isActive():
            rev = self._pr.historico.revisao
        self._completo = (rev, {g: x for g, x in grupos.items() if g not in self._hibrido_tocados})

    def pedir_completo(self) -> None:
        if not self._aberta or self._tipo == "FORRO":  # o gerador do completo recusa FORRO
            return
        self.falha = None  # antes do cache: planta restaurada nao fica com erro velho
        pr = self._pr
        agora = self._base_de_agora()
        if self._hibrido_base is not None and self._hibrido_base != agora:
            self._limpar_hibrido()
        parcial = self._completo is not None and self._base is not None and self._base == agora
        if not parcial and self._restaurar_cache_completo(pr.historico.revisao, agora):
            return
        cand = {}
        hibrido_ativo = self._hibrido_ativo()
        if not parcial:
            self._limpar_hibrido()
            if hibrido_ativo:
                cand, pend = self._coletar_hibrido_candidatos()
                self._hibrido_cls = dict(cand)
                self._hibrido_guids = set(cand)
                self._hibrido_pendentes = dict(pend)
                self._hibrido_base = agora
        so = {"so_guids": sorted(self._devendo)} if parcial else {}
        if parcial and self._pegadas is not None:
            so["pegadas_cache"] = self._pegadas
            if self._motor_pecas is not None:
                so["motor_pecas_anterior"] = list(self._motor_pecas)
        if hibrido_ativo and self._hibrido_guids:
            so["excluir_guids"] = sorted(self._hibrido_guids)
        extras = self._visiveis_3d()
        if extras:
            so["guids_extra"] = sorted(extras)
        self._extras = extras
        try:
            self._chave = self._ger.pedir("planta", pr.sessao._arquivo, self.gid, caminho_ifc=None,
                                          revisao=pr.historico.revisao, leitura=pr.sessao.ler,
                                          sem_projecao=True, por_peca=True,
                                          ocultar_secundarias=False,
                                          categorias_ocultas=CATEGORIAS_PLANTA_UI_OCULTAS, **so)
            self._parcial_em_voo, self._base_em_voo = parcial, agora
            self._excluir_em_voo = set(so.get("excluir_guids") or ())
        except Exception:  # tambem e slot do QTimer: nao pode levantar
            log.warning("planta %s: pedido do completo falhou", self.gid, exc_info=True)
            self._excluir_em_voo = set()
            self.falha = "erro"
            self._definir_simplificada(True)
            return
        if not parcial and cand:
            self._atualizar_hibrido(cand, limpar=True)

    def _base_de_agora(self):
        """Pavimento, altura do corte e deslocamento: se mudam, o completo anterior nao serve de base. Os dois primeiros
        vem da ultima leitura de um passo (_pedir_desenhos, no fundo); antes dela, dos parametros."""
        if self._params is None:
            return None
        return (*(self._corte or self._params[:2]), *self._params[3])

    def _anotar_passo(self, resumo) -> None:
        """Antes de a leve e o completo mudarem: guarda as pecas do passo e quem, ao lado delas, pode mudar junto."""
        rev = self._pr.historico.revisao
        tocadas = {*resumo.criados, *resumo.alterados, *resumo.apagados} - set(resumo.so_vista)
        antes = {} if self._completo is None else self._completo[1]
        juntas = set()
        for g in tocadas:
            if g in self._hibrido_guids:
                continue
            velhas = [x.caixa for x in (antes.get(g), self.camada.peca(g)) if x is not None and x.caixa is not None]
            for x0, y0, x1, y1 in velhas:
                caixa = (x0 - 0.002, y0 - 0.002, x1 + 0.002, y1 + 0.002)
                perto = set(self.camada.consultar_caixa(*caixa))
                perto |= {h for h, x in antes.items() if (c := x.caixa) is not None
                          and c[0] <= caixa[2] and c[2] >= caixa[0] and c[1] <= caixa[3] and c[3] >= caixa[1]}
                # sem linha no completo (barrada pelo motor) ou unida: a mudanca da vizinha mexe nela
                juntas |= {h for h in perto if h not in self._hibrido_guids and (h not in antes or antes[h].tracos is not None)}
        novos = {g for g in tocadas if g not in self._hibrido_guids} | juntas
        if novos:
            self._devendo.update(dict.fromkeys(novos, rev))
            self._hibrido_tocados -= novos  # o motor vai refazer: o grupo que ele devolver e novo

    @Slot(str, object)
    def _ao_pronto(self, chave, dados) -> None:
        if not self._aberta or chave != self._chave:
            return
        self._chave, gl, parcial = None, self._gl, self._parcial_em_voo
        desl = (self._params[3] if self._params is not None else self._desl_3d())[:2]
        mats, esc = dict(self.materiais), self.camada.escala_denominador  # copias: o fundo nao le o que a tela muda

        def ler():
            from openbim_app.planta2d import completo  # pelo modulo: o teste troca
            try:
                rev, refeitas, motor = dados.get("revisao"), dados.get("so_guids"), dados.get("motor_pecas")
                motor_rem = dados.get("motor_removidos") or ()
                peg, peg_at, peg_rem = dados.get("pegadas"), dados.get("pegadas_atualizadas"), dados.get("pegadas_removidas") or ()
                if rev is None:
                    raise ValueError("completo sem revisao")
                p = completo.ler(dados["svg"], desl)
                hach = calcular_hachuras(p.grupos, mats, esc)
            except Exception:
                log.warning("planta %s: SVG do completo invalido", self.gid, exc_info=True)
                return gl, None, parcial
            return gl, (rev, p.grupos, bool(dados.get("incompleta") or p.incompleta), hach, refeitas, motor, motor_rem, peg, peg_at, peg_rem), parcial
        self._submeter(ler, self._completo_lido)

    @Slot(str, str)
    def _ao_falhou(self, chave, _msg) -> None:
        if self._aberta and chave == self._chave:
            self._chave = None
            self._excluir_em_voo = set()
            self._completo_lido((self._gl, None, self._parcial_em_voo))

    def _completo_lido(self, r) -> None:
        gl, c, parcial = r
        if not self._aberta or gl != self._gl:
            return
        refeitas = c[4] if c else None
        # parcial que falhou, veio incompleto ou perdeu a base: fica o leve com aviso e sai um inteiro na hora
        if (c is None and parcial) or (refeitas is not None and (c[2] or self._base is None)):
            self._base = None
            self._excluir_em_voo = set()
            self._definir_simplificada(True)
            self._timer.stop()
            self.pedir_completo()
            return
        if c is None:
            self._completo, self._hach, self._base, self._pegadas, self._motor_pecas = None, {}, None, None, None
            self._excluir_em_voo = set()
            self._hibrido_fallback.clear()
        else:
            rev, grupos, incompleta, hach, refeitas, motor, motor_rem, peg, peg_at, peg_rem = c
            hach_hib = {g: v for g, v in self._hach.items() if g in self._hibrido}
            if refeitas is not None:
                fora = set(refeitas) | set(motor_rem) | set(peg_rem) | set(grupos)
                grupos = {**{g: x for g, x in self._completo[1].items() if g not in fora}, **grupos}
                hach = {**{g: x for g, x in self._hach.items() if g not in fora}, **hach, **hach_hib}
                if self._pegadas is not None:
                    novas_peg = dict(self._pegadas)
                    for g in peg_rem:
                        novas_peg.pop(g, None)
                    if peg_at:
                        novas_peg.update(peg_at)
                    self._pegadas = novas_peg
            else:
                self._pegadas = dict(peg) if peg is not None else None
                hach = {**hach, **hach_hib}
            self._completo, self._hach = (rev, grupos), hach
            self._motor_pecas = list(motor) if motor is not None else None
            self._devendo = {g: v for g, v in self._devendo.items() if v > rev}
            pode_parcial = motor is not None and (motor == [] or self._pegadas is not None)
            self._base = self._base_em_voo if pode_parcial and not incompleta else None
            self._excluir_em_voo = set()
            if self._base is None:
                self._hibrido_fallback.clear()
            if self._hibrido_fallback and not incompleta and self._base is not None:
                fb = set(self._hibrido_fallback)
                self._hibrido_fallback.clear()
                self._devendo.update(dict.fromkeys(fb, self._pr.historico.revisao))
                self._hach_pedida = None
                self._definir_simplificada(False)
                self._trocar()
                self.pedir_completo()
                return
            if not self._hibrido_fallback and self._hibrido_em_voo == 0:
                self._guardar_cache_completo(rev, grupos, hach, incompleta, motor, self._pegadas)
        self._avancar_completo()
        self._hach_pedida = None
        if c is None:
            self.falha = "erro"
        elif c[2]:
            self.falha = "incompleta"
        self._definir_simplificada(c is None or c[2])
        self._trocar()

    def _trocar(self) -> None:
        """Mostra o grupo do completo so se a peca nao mudou na camada leve depois da revisao dele."""
        c, r, cam = self._completo, self._rev_leve, getattr(self, "camada", None)
        mostrar = {} if c is None else {
            g: x for g, x in c[1].items()
            if r.get(g, -1) <= c[0] and not (cam is not None and cam.eh_referencia(g)) and x.classe not in _CLASSES_ESQUADRIA
        }
        for g, x in getattr(self, "_hibrido", {}).items():
            if not (x.corte or x.vista):  # sem traco: nao esconde a leve (acima do corte, _ocultas ja tira)
                continue
            rev_h = self._hibrido_rev.get(g, -1)
            if r.get(g, -1) <= rev_h and not (cam is not None and cam.eh_referencia(g)) and x.classe not in _CLASSES_ESQUADRIA:
                mostrar[g] = x
        mostrar = {g: x for g, x in mostrar.items() if g not in getattr(self, "_ocultas", ())}
        mats = getattr(self, "materiais", None)
        self.widget.definir_completo(mostrar, materiais=mats, pronto=getattr(self, "_hach", None), calcular=False)
        if mats:
            self._pedir_hachuras(mostrar, mats)

    def _pedir_hachuras(self, grupos, mats) -> None:
        """Manda ao fundo o que falta (ex.: material que chegou depois do completo); a tela nunca calcula."""
        faltam = {g: x for g, x in grupos.items() if g not in self.widget._hach_comp}
        if not faltam or self._hach_pedida is self._completo:  # 1 pedido por vez; o resto vai na volta
            return
        self._hach_pedida = self._completo
        completo, mats, esc = self._completo, dict(mats), self.camada.escala_denominador

        def chegou(hach):
            if self._completo is completo:  # outro completo ou limpeza: descarta
                self._hach_pedida = None
                self._hach.update(hach)
                cache, chave = self._cache_completo(), self._chave_cache_completo(completo[0])
                if cache is not None and chave in cache:
                    cache[chave][1].update(hach)
                self._trocar()
        self._submeter(lambda: calcular_hachuras(faltam, mats, esc), chegou)

    # --- selecao, escondidos e teclas (C7b) ---
    @Slot(tuple)
    def _ao_pedir_selecao(self, gs) -> None:
        if not self._aberta:
            return
        self._v.definir_selecao(gs)  # o 3D e o dono; ele recusa guid sem desenho
        self.widget.definir_selecao(self._v.guids_selecionados())

    def _espelhar_selecao(self, gs) -> None:
        if gs:  # peca marcada solta o desenho; o eco vazio do 3D nao
            self.widget.definir_desenhos_selecionados(())
        self.widget.definir_selecao(gs)

    def _repintar(self) -> None:
        self.widget.update()

    @Slot()
    def _espelhar_escondidos(self) -> None:
        self.widget.definir_escondidos(self._v.escondidos())

    def definir_ferramenta(self, f) -> None:
        self.ferramenta = f
        self.ferramenta_trocada.emit()

    def tecla_para_ferramenta(self, tecla, mods) -> bool:
        """True (consumida) so se a ferramenta espera ponto e a tecla e E/M/I/P sem Ctrl/Alt/Meta."""
        f = self.ferramenta
        sem = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
        if f is None or mods & sem or not f.espera_ponto():
            return False
        try:
            letra = chr(int(tecla)).upper()
        except (ValueError, OverflowError):
            return False
        d = getattr(f, "desenho", None) or getattr(f, "_entrada", None)  # desenhando: a letra que e texto vai ao comprimento, nao a atalho
        if getattr(d, "_inicio", None) is not None and "A" <= letra <= "Z":
            from openbim_app.planta2d.ferramentas import e_texto_invalido
            if e_texto_invalido(d, tecla, letra.lower()):
                return f.tecla(tecla, letra.lower(), mods)
        if letra not in LETRAS_SNAP:
            return False
        f.tecla_snap(letra)
        return True

    # --- estado ---
    def pronta(self) -> bool:
        return self._params is not None

    def aberta(self) -> bool:
        return self._aberta

    def ocupada(self) -> bool:
        return self._fundo > 0

    def gerando(self) -> bool:
        """Falta alguma coisa no desenho: conta no fundo, completo pedido ou agendado, peca ainda vindo do 3D."""
        ativos = getattr(self._ger, "_ativos", None)  # o gerente larga pedido cancelado sem emitir sinal
        if self._chave is not None and ativos is not None and self._chave not in ativos:
            self._chave, self.falha = None, "cancelada"
        return bool(self._fundo or self._postados or self._chave is not None or self._timer.isActive()
                    or self._hibrido_em_voo or self._v.carga_em_curso())

    def so_agendado(self) -> bool:
        """So a espera antes do pedido do completo: nada sendo feito ainda."""
        return self._timer.isActive() and not (self._fundo or self._postados or self._chave is not None
                                               or self._hibrido_em_voo or self._v.carga_em_curso())

    def aguardar(self, limite_s) -> bool:
        import time
        fim = time.monotonic() + limite_s
        while (self._fundo or self._postados) and time.monotonic() < fim:
            QApplication.processEvents()
            time.sleep(0.005)
        return not (self._fundo or self._postados)

    def fechar(self) -> None:
        if not self._aberta:
            return
        self._aberta, self._gl = False, self._gl + 1
        self._timer.stop()
        self._timer_des.stop()
        self._cancelar_pedido()
        for sinal, slot in ((self._ger.pronto, self._ao_pronto), (self._ger.falhou, self._ao_falhou)):
            try:
                sinal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.simplificada_mudou.emit(self._simpl)
        for sinal, slot in self._ligacoes:
            try:
                sinal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._fila.put(None)
        self.deleteLater()

    def _cancelar_pedido(self) -> None:
        if self._chave is not None:
            self._ger.cancelar(self._chave)
            self._chave = None
        self._excluir_em_voo = set()

    def _desl_3d(self) -> tuple:
        return tuple(float(x) for x in self._v._adaptador.deslocamento)

    # --- fundo ---
    def _submeter(self, fn, depois=None, sempre=False, fila=None) -> None:
        with self._tr:
            self._fundo += 1
        (fila or self._fila).put((None if sempre else self._gl, fn, depois or self._depois_calculo))

    def _laco(self, fila) -> None:
        while (item := fila.get()) is not None:
            gl, fn, depois = item
            r = None
            try:
                r = fn() if gl is None or gl == self._gl else None
            except Exception:  # ModeloOcupado, vista sem nivel...: sem resultado, a camada fica como esta
                log.warning("planta %s: calculo no fundo falhou", self.gid, exc_info=True)
            if r is not None:
                with self._tr:
                    self._postados += 1
                try:
                    self._volta.emit((depois, r))
                except RuntimeError:  # objeto destruido
                    with self._tr:
                        self._postados -= 1
            with self._tr:
                self._fundo -= 1

    # --- subjacencia (opcao de vista: grava no .obim, nao entra no desfazer) ---
    def _escolhidos(self, abaixo) -> tuple:
        """(gid, faixa) do nivel imediatamente abaixo ate o escolhido; () em Nenhum, no forro ou se o escolhido sumiu."""
        if not getattr(self, "_ligado", False) or getattr(self, "_tipo", "PLANTA") == "FORRO":
            return ()
        ate = getattr(self, "_ate", None)
        n = 1 if ate is None else next((i + 1 for i, (g, _) in enumerate(abaixo) if g == ate), 0)
        return tuple(abaixo[:n])

    def niveis_abaixo(self) -> list:
        """[(gid, nome)] dos niveis de baixo, do mais proximo ao mais fundo."""
        from openbim_app.sessao_modelo import ModeloOcupado
        if self._params is None or self._tipo in ("FORRO", "CORTE"):
            return []
        try:
            with self._pr.sessao.ler(espera=0.5) as a:
                return [(g, a.by_guid(g).Name or g) for g, _ in self._params[5]]
        except (ModeloOcupado, RuntimeError):
            return []

    def subjacencia(self):
        e = () if self._params is None else self._escolhidos(self._params[5])
        return e[-1][0] if e else None

    def definir_subjacencia(self, gid) -> None:
        from openbim_app.sessao_modelo import ModeloOcupado
        atual = self.subjacencia() if self._params is not None else self._ate if self._ligado else None  # recarga
        if gid == atual:
            return
        pr = self._pr
        try:
            with pr.sessao.escrever(espera=0.2) as esc:
                atual = pr.lateral.obter("subjacencia", "atual")
                novo = {**(atual or {}), self.gid: gid}
                if gid is None:
                    del novo[self.gid]
                with pr.historico.transacao(esc, desfazivel=False) as t:
                    (t.lado.criar if atual is None else t.lado.alterar)("subjacencia", "atual", novo)
        except ModeloOcupado:
            log.warning("planta %s: modelo ocupado, subjacencia nao mudou", self.gid)
            return
        self._mudar_subjacencia(gid)

    def _mudar_subjacencia(self, gid) -> None:
        self._ate, self._ligado = gid, gid is not None
        if not self._aberta:
            return
        if self._params is None:
            self._refazer_pendente = True  # calculo em voo pode ter lido o estado velho
            return
        self._refazer_referencia()
        novos = [x for x in self._escolhidos(self._params[5]) if x[0] not in self._lidos]
        if novos and self._carregada:
            self._carga_inicial(novos)

    def nivel_baixo_ligado(self) -> bool:
        return self.subjacencia() is not None

    def definir_nivel_baixo(self, v) -> None:
        """So na memoria (contrato C14): o nivel imediatamente abaixo, ou Nenhum."""
        abaixo = () if self._params is None else self._params[5]
        self._mudar_subjacencia(abaixo[0][0] if v and abaixo else None)

    def _refazer_referencia(self) -> None:
        gl = self._gl

        def fn():
            with self._tr:
                malhas = dict(self._guarda)
                mats = dict(self._mats_guarda)
            p = self._params
            return None if p is None else self._calcular(malhas, (), p, gl, None, mats)._replace(mesmas=True)
        self._submeter(fn)

    def _ler_params(self, a, desl) -> tuple:
        from openbim_app.desenho.selecao import _resolver_pavimento
        z_c = leve.z_corte(a, self.gid, desl[2])
        niv = _resolver_pavimento(a, a.by_guid(self.gid), None).GlobalId
        abaixo, ref = [], faixa_referencia(a, niv, desl[2])
        while ref is not None:
            abaixo.append(ref)
            ref = faixa_referencia(a, ref[0], desl[2])
        fundo = None if self._tipo != "PLANTA" else leve.ler_faixa(a, self.gid)[1]
        zf = None if fundo is None else _z_nivel(a, a.by_guid(niv), desl[2]) + fundo
        return niv, z_c, faixa_do_nivel(a, niv, desl[2]), tuple(desl), abaixo[0] if abaixo else None, tuple(abaixo), zf

    def _trabalho(self, obter, gl, gp, desl):
        """Fundo: sob ler() pega itens/remover, niveis e parametros; fora da trava corta. itens: guid -> (verts, tris[, caixa])."""
        with self._pr.sessao.ler(espera=ESPERA_LER) as a:
            if gl != self._gl or (gp is not None and gp != self._gp):
                return None  # velho: outro pedido chegou enquanto esperava o ler()
            itens, remover = obter(a)
            try:
                unioes = juncoes.pares_unidos(a)
            except Exception:  # relação estragada de fora: a planta fica com as linhas
                log.warning("erro ao ler junções", exc_info=True)
                unioes = frozenset()
            niveis = niveis_das_pecas(a, list(itens))
            mats = {}
            guids_mat = [g for g in itens if g in niveis]
            if guids_mat:
                try:
                    mats = materiais.materiais_das_pecas(a, guids_mat)
                except Exception:
                    log.warning("erro ao ler materiais", exc_info=True)
            pisos_g, vigas_g, esq_g, forros_g, rodapes_g = set(), set(), set(), set(), set()
            params = self._params
            if params is None or not np.allclose(desl, params[3]):
                params = self._ler_params(a, desl)  # 1a vez ou deslocamento novo
            esq_info, alturas = {}, {}
            for g in itens:
                try:
                    ent = a.by_guid(g)
                except (RuntimeError, TypeError):
                    ent = None
                if ent is not None:
                    cls = ent.is_a()
                    if cls in ("IfcSlab", "IfcSlabStandardCase"):
                        pisos_g.add(g)
                    elif pisos._eh(ent, pisos.FORRO):
                        forros_g.add(g)
                    elif rodapes._eh(ent):
                        rodapes_g.add(g)
                    elif cls in ("IfcBeam", "IfcBeamStandardCase"):
                        vigas_g.add(g)
                    elif cls in _CLASSES_ESQUADRIA:
                        esq_g.add(g)
                        meu = niveis.get(g) == params[0]
                        if meu or (self._tipo == "PLANTA" and g in niveis):
                            it = itens[g]
                            v_it = it[0] if it[0] is not None and len(it[0]) else None
                            cx_it = it[2] if len(it) > 2 else None
                            z = ((v_it[:, 2].min(), v_it[:, 2].max()) if v_it is not None
                                 else (cx_it[2], cx_it[5]) if cx_it is not None else None)
                            if not meu and (z is None or not visivel_de_fora(
                                    *z, params[1], params[2][0], params[6] if len(params) > 6 else None)):
                                esq_info[g] = None
                                continue
                            esq_info[g] = esquadria_da_entidade(a, ent, desl, v_it, cx_it)
                            if z is not None:
                                alturas[g] = z
                        else:
                            esq_info[g] = None
            camadas = self._camadas_leves(a, {*itens, *remover}, params, gl)
        eixos, guids = {}, list(itens)
        for i in range(0, len(guids), 50):  # ~1 ms por parede: trava curta, a edicao nao espera a planta inteira
            with self._pr.sessao.ler(espera=ESPERA_LER) as a:
                if gl != self._gl:
                    return None
                eixos.update(_eixos_das_paredes(a, guids[i:i + 50], desl))
        malhas = {}
        for g, it in itens.items():
            if g in esq_g:
                continue
            v, t, cx = it[0], it[1], (it[2] if len(it) > 2 else None)
            if v is None or not len(v):
                v = t = None
            if g in niveis and (v is not None or cx is not None):  # Malha sem verts e sem caixa nunca chega a leve
                malhas[g] = leve.Malha(v, t, niveis[g], cx, g in pisos_g, g in vigas_g, g in forros_g, g in rodapes_g)
        mats_malhas = {g: mats.get(g) for g in malhas}
        rem = (*remover, *(g for g in itens if g not in malhas and g not in esq_g))
        calc = self._calcular(malhas, rem, params, gl, gp, mats_malhas, esq_info=esq_info, alturas=alturas)._replace(
            materiais=mats_malhas, unioes=unioes, camadas=camadas, eixos=eixos)  # sem malha a peca sai: sem material orfao
        with self._tr:
            if gl == self._gl:
                for g in calc.guarda[1]:
                    self._guarda.pop(g, None)
                    self._mats_guarda.pop(g, None)
                self._guarda.update(calc.guarda[0])
                for g in calc.guarda[0]:
                    self._mats_guarda[g] = mats_malhas.get(g)
        return calc

    def _camadas_leves(self, a, mexidas, params, gl) -> dict:
        """guid -> linhas de camada (locais). Refaz so os grupos das pecas mexidas e das antigas vizinhas delas."""
        z_c, desl = params[1], params[3]
        chave = (params[0], z_c, *desl)
        with self._tr:
            cam, grupos = (dict(self._cam), dict(self._cam_grupos)) if chave == self._cam_params else ({}, {})
            tudo = chave != self._cam_params
        refazer = set(mexidas).union(*(grupos.get(g, ()) for g in mexidas))
        for g in refazer:
            cam.pop(g, None)
            grupos.pop(g, None)
        try:
            from openbim_app import camadas_parede  # tardio: puxa a geometria (regra 9)
            if camadas_parede.tem_camadas(a):
                novos = {}
                _, tracos = camadas_parede.planta(a, {w.GlobalId for w in a.by_type("IfcWall")}, z_c + desl[2],
                                                  so_camadas=True, mexidas=None if tudo else refazer, grupos=novos)
                grupos.update(novos)
                cam.update({g: s - (desl[0], desl[1], desl[0], desl[1]) for g, s in tracos.items()})
            else:
                cam, grupos = {}, {}
        except Exception:  # noqa: BLE001  camada estragada de fora: a planta fica sem as linhas
            log.warning("erro ao ler camadas", exc_info=True)
            cam, grupos, chave = {}, {}, None
        with self._tr:
            if gl == self._gl:
                self._cam, self._cam_grupos, self._cam_params = cam, grupos, chave
        return cam

    def _calcular(self, malhas, remover, params, gl, gp, materiais=None, esq_info=None, alturas=None) -> Calculo:
        nivel, z_c, faixa, _ = params[:4]
        ref = params[4] if len(params) > 4 else None
        forro = getattr(self, "_tipo", "PLANTA") == "FORRO"  # planta de forro: olha para cima, sem nivel de baixo
        abaixo = params[5] if len(params) > 5 else (ref,) if ref is not None else ()
        escolhidos, de_baixo = LigacaoPlanta._escolhidos(self, abaixo), {g for g, _ in abaixo}
        refs = tuple(g for g, _ in escolhidos)
        escala = getattr(self, "_escala", leve.ESCALA_PADRAO)
        dentro, fora, guarda, ocultas = {}, [], {}, set()
        zf = params[6] if len(params) > 6 else None

        def fora_da_vista(z0, z1, niv):  # so a planta: acima do corte, ou abaixo do fundo fora da subjacencia
            return not forro and (z0 > z_c + leve.FOLGA_PLANO
                                  or (zf is not None and niv not in refs and z1 < zf - FOLGA_FUNDO))
        planta = getattr(self, "_tipo", "PLANTA") == "PLANTA"

        def de_fora(z0, z1):
            return visivel_de_fora(z0, z1, z_c, faixa[0], zf)
        for g, m in malhas.items():
            z0, z1 = (m.verts[:, 2].min(), m.verts[:, 2].max()) if m.verts is not None else (m.caixa[2], m.caixa[5])
            eh_viga = bool(getattr(m, "eh_viga", False))
            meu = (na_faixa(z0, z1, faixa)
                   or (m.nivel == nivel and z0 < max(faixa[1], z_c))  # nivel seguinte pode ficar abaixo do corte
                   or (eh_viga and z1 > z_c and z0 <= faixa[1] + 0.5))
            baixo = any(na_faixa(z0, z1, f) for _, f in escolhidos)
            if planta and m.nivel != nivel:  # outro pavimento: vale o que se ve; o resto so pela subjacencia
                meu, baixo = de_fora(z0, z1), baixo and m.nivel in refs
            guardar = m.nivel in de_baixo and (meu or any(na_faixa(z0, z1, f) for _, f in abaixo))
            if bool(getattr(m, "eh_forro", False)):
                meu, baixo = forro and m.nivel == nivel, False  # forro: so na planta de forro, a qualquer altura
            elif forro and z1 <= z_c:
                meu = False
            if guardar and not getattr(m, "eh_forro", False):
                guarda[g] = m  # o religar refaz daqui, sem pedir ao 3D
            if fora_da_vista(z0, z1, m.nivel) or (planta and m.nivel != nivel and not (meu or baixo)):
                ocultas.add(g)
                fora.append(g)
            elif meu or baixo:
                dentro[g] = m
            else:
                fora.append(g)
        prep = leve.CamadaLeve(
            nivel, z_c, faixa, niveis_referencia=refs, escala_denominador=escala, max_triangulos=leve.MAX_TRIANGULOS_PLANTA,
            z_min_outro=None if zf is None else zf - FOLGA_FUNDO
        ).preparar(dentro, materiais)  # rascunho: o corte nao toca a real
        for g, info in (esq_info or {}).items():
            if info is not None and g in (alturas or {}) and fora_da_vista(*alturas[g], nivel):
                ocultas.add(g)
                info = None
            d_esq = None if info is None else leve.preparar_esquadria(nivel, *info, z_c)
            if d_esq is None:
                fora.append(g)
            else:
                prep[g] = d_esq
        if type(self) is LigacaoPlanta:
            for g, d in prep.items():
                if d is not None:
                    try:
                        leve._hachura_vista_de(d)
                    except Exception:
                        log.warning("planta %s: hachura_vista falhou em %s", self.gid, g, exc_info=True)
        return Calculo(gl, gp, params, prep, (*remover, *fora), refs, (guarda, (*remover, *(g for g in malhas if g not in guarda))),
                       ocultas=ocultas)

    def calcular(self, malhas, remover=(), materiais=None) -> Calculo:
        if self._params is None:
            raise RuntimeError("ligacao nao pronta")
        c = self._calcular(malhas, tuple(remover), self._params, self._gl, None, materiais)
        return c._replace(materiais={g: (materiais or {}).get(g) for g in malhas})

    # --- tela ---
    def cotas_temporarias(self, guid: str) -> list:
        """Cotas temporarias da peca selecionada (D3); devolve [] se o modelo estiver ocupado."""
        from openbim_app.planta2d import cotas_temp
        from openbim_app.sessao_modelo import ModeloOcupado
        desl = self._params[3] if self._params is not None else self._desl_3d()
        try:
            with self._pr.sessao.ler(espera=0.1) as a:
                return cotas_temp.calcular_cotas(a, guid, desl, self.widget.escondidos())
        except (ModeloOcupado, RuntimeError):
            return []

    def alcas_parede(self, guid: str):
        """[p1, p2, meio] em coords locais da parede que as alças conseguem editar neste nível; [] para o resto;
        None com o modelo ocupado (a vista tenta de novo)."""
        from openbim_app import edicao
        from openbim_app.sessao_modelo import ModeloOcupado
        if self._params is None:
            return None
        try:
            with self._pr.sessao.ler(espera=0.1) as a:
                g = edicao._ler_parede(a, guid, ES)[0]  # mesmo critério do gravar: sem alça que sempre recusa
        except ModeloOcupado:
            return None
        except (RuntimeError, P.ParedeInvalida, ES.EsquadriaInvalida):
            return []
        if g.nivel != self._params[0]:
            return []
        dx, dy = self._params[3][:2]
        a, b = (g.p1[0] - dx, g.p1[1] - dy), (g.p2[0] - dx, g.p2[1] - dy)
        return [a, b, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)]

    def material_de(self, guid):
        return self.materiais.get(guid)

    def aplicar(self, calculo) -> bool:
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError("aplicar so na thread da tela")
        if not self._aberta or calculo.gl != self._gl or (calculo.gp is not None and calculo.gp != self._gp):
            return False
        if calculo.params != self._params:
            self._params = calculo.params
            self.camada.nivel, self.camada.z_c, self.camada.faixa = calculo.params[:3]
            self._entregar_desenhos()  # deslocamento novo reposiciona
        self.camada.niveis_referencia = frozenset(calculo.refs)
        if calculo.gp is not None:
            self._pend = []
        self._ocultas.difference_update(calculo.remover, calculo.preparado)
        self._ocultas.update(calculo.ocultas)
        self.camada.remover(calculo.remover)
        self.camada.aplicar(calculo.preparado)
        self._eixos.update(calculo.eixos or {})
        for g, d in calculo.preparado.items():  # tambem no religar do nivel de baixo, que nao rele o ifc
            if d is not None and g in self._eixos:
                self.camada.eixos(g, self._eixos[g])
        self.widget.invalidar_cotas()
        if calculo.unioes is not None:
            self.widget.definir_unioes(calculo.unioes)
        mudaram = set() if calculo.camadas is None else self.widget.definir_camadas(
            {g: s for g, s in calculo.camadas.items() if g not in self._ocultas})
        for g in calculo.remover:
            if g not in calculo.guarda[0]:  # referencia so desligada fica: ao religar nada le o material de novo
                self.materiais.pop(g, None)
                self._eixos.pop(g, None)
        self.materiais.update(calculo.materiais or {})
        rev = self._pr.historico.revisao
        if not calculo.mesmas:  # trocar a subjacencia sobe a revisao sem mexer em peca: o completo continua valendo
            self._rev_leve.update(dict.fromkeys((*calculo.remover, *calculo.preparado, *mudaram), rev))  # vizinha: completo velho
        self._trocar()
        if self._refazer_pendente:
            self._refazer_pendente = False
            self._refazer_referencia()
        return True

    @Slot(object)
    def _na_tela(self, par) -> None:
        depois, r = par
        try:
            if self._aberta:
                depois(r)
        finally:
            with self._tr:
                self._postados -= 1

    def _depois_calculo(self, calc) -> None:
        if self.aplicar(calc):
            if not self._carregada and self._v._cena is not None:  # 1a vez com parametros gravados, de qualquer resultado
                self._carregada = True
                self._carga_inicial()
            self.planta_atualizada.emit()

    def _fora_da_faixa(self, bases) -> set:
        """Fora das faixas (guid -> z da base), mas que a planta desenha (ver _calcular): peca do nivel da vista
        abaixo do topo ou do corte e viga ate 0,5 m acima dele. Modelo ocupado: pede todas, sobra e filtrada no corte."""
        if not bases:
            return set()
        from openbim_app.sessao_modelo import ModeloOcupado
        (nivel, z_c, faixa), topo = self._params[:3], self._params[2][1]
        try:
            with self._pr.sessao.ler(espera=0.5) as a:
                niveis = niveis_das_pecas(a, list(bases))
                return {g for g, z0 in bases.items()
                        if (niveis.get(g) == nivel and z0 < max(topo, z_c)) or (z0 >= topo and g in niveis and a.by_guid(g).is_a("IfcBeam"))}
        except ModeloOcupado:
            return set(bases)

    def _carga_inicial(self, novos=None) -> None:
        """Com cena: so quem cruza a faixa pede malha (§6.2); geometria da cena so aqui, na tela.
        novos: (gid, faixa) de niveis de baixo que entraram na subjacencia depois; so as faixas deles."""
        v, itens = self._v, {}
        faixa, ref = self._params[2], self._params[4]
        abaixo = self._params[5] if len(self._params) > 5 else (ref,) if ref is not None else ()
        baixo = LigacaoPlanta._escolhidos(self, abaixo) if novos is None else novos
        getattr(self, "_lidos", set()).update(g for g, _ in baixo)
        faixas = [f for _, f in baixo]
        if novos is None:  # o piso deste nivel vem pelo _fora_da_faixa; no nivel mais baixo, ate 5 m abaixo
            faixas += [faixa] + ([(faixa[0] - 5.0, faixa[0])] if ref is None else [])
            if getattr(self, "_tipo", "PLANTA") == "PLANTA":  # outro pavimento: tambem abaixo do piso (fundo gravado) ou acima do nivel seguinte
                zf = self._params[6] if len(self._params) > 6 else None
                faixas.append((faixa[0] + FOLGA_PISO if zf is None else zf - FOLGA_FUNDO,
                               self._params[1] + 2 * leve.FOLGA_PLANO))
        caixas = dict(v._caixas)
        pedir = {g for g, (mn, mx) in caixas.items()
                 if any(na_faixa(mn[2], mx[2], f) for f in faixas)}
        if novos is not None:  # o que ja esta na camada fica como esta (e nao perde o desenho completo)
            pedir = {g for g in pedir if self.camada.peca(g) is None}
        else:
            pedir |= self._fora_da_faixa({g: mn[2] for g, (mn, _) in caixas.items()
                                      if g not in pedir and mn[2] < max(faixa[1] + 0.5, self._params[1])})
        pesadas = {}  # acima do teto da captura: calculo a parte, para nao segurar o primeiro desenho
        for g, (mn, mx) in caixas.items():
            if g in pedir:
                geo = v.geometria_peca(g, MAX_TRIANGULOS_CAPTURA)
                itens[g] = (*(geo if geo is not None else (None, None)), (*mn, *mx))
                if geo is None and (grande := v.geometria_peca(g, leve.MAX_TRIANGULOS_PLANTA)) is not None:
                    pesadas[g] = (*grande, (*mn, *mx))
        gl, desl = self._gl, self._params[3]
        self._submeter(lambda: self._trabalho(lambda a: (itens, ()), gl, None, desl))
        if pesadas:
            self._submeter(lambda: self._trabalho(lambda a: (pesadas, ()), gl, None, desl))

    def _depois_lote(self, r) -> None:
        if r is None or not self._aberta:
            return
        gl, gen, calc, hib_res = r
        contado = gl == self._gl and gen == self._hibrido_gen
        if gen is not None and contado:
            self._hibrido_em_voo = max(0, self._hibrido_em_voo - 1)
        if calc is not None:
            self._depois_calculo(calc)
            self._pedir_atrasadas(calc)
        if hib_res is not None:
            self._aplicar_hibrido((gl, gen, hib_res), contado=False)
        elif gen is not None and contado and self._hibrido_em_voo == 0:
            self._atualizar_cache_completo_lru()

    def _pedir_atrasadas(self, calc) -> None:
        """Peca de outro pavimento que chegou ao 3D depois do pedido do completo: pede tudo de novo, uma vez por peca.
        Inteiro: o parcial mandaria o movel cortado ao motor errado, e o que esta em voo apagaria a divida."""
        if self._completo is None and self._chave is None or self._timer.isActive() and self._chave is None:
            return  # o pedido que ainda vai sair le as caixas de agora
        novas = {g for g, d in calc.preparado.items() if d is not None and d["outro"] and d["nivel"] not in calc.refs}
        novas -= self._extras | self._hibrido_guids
        if not novas:
            return
        self._cancelar_pedido()
        self._base = self._base_em_voo = None
        rev = self._pr.historico.revisao
        cache, chave = self._cache_completo(), self._chave_cache_completo(rev)
        if cache is not None:
            cache.pop(chave, None)
        self._devendo.update(dict.fromkeys(novas, rev))
        self._timer.start()

    @Slot(object, tuple)
    def _ao_lote(self, lote, remover) -> None:
        if not self._aberta:
            return
        gl, desl = self._gl, getattr(lote, "deslocamento", None)
        desl = tuple(float(x) for x in (self._desl_3d() if desl is None else desl))
        hib_guids = set(self._hibrido_guids)
        hib_pend = dict(self._hibrido_pendentes)
        hib_cls = {**hib_pend, **self._hibrido_cls}
        hib_ativo = self._tipo not in ("FORRO", "CORTE") and _hibrido_moveis_ativo()
        mats_base = dict(self.materiais)
        esc = self.camada.escala_denominador
        rev_lote = self._pr.historico.revisao
        base_agora = self._base_de_agora()
        gen = self._hibrido_gen if (hib_ativo and (hib_guids or hib_pend)) else None
        if gen is not None:
            self._hibrido_em_voo += 1

        def fn():
            try:
                itens = malhas_do_lote(lote) if lote is not None else {}
                calc = self._trabalho(lambda a: (itens, tuple(remover)), gl, None, desl)
                if calc is None or gen is None:
                    return gl, gen, calc, None
                if base_agora is not None and np.allclose(desl, base_agora[2:]):
                    base_esp, z_c = base_agora, base_agora[1]
                else:
                    base_esp, z_c = (*calc.params[:2], *calc.params[3]), calc.params[1]
                rem_hib = [g for g in remover if (g in hib_guids or g in hib_pend) and g not in itens]
                malhas_hib, promovidos, descartados_pend = {}, {}, []
                for g in itens:
                    em_hib = g in hib_guids
                    em_pend = g in hib_pend and not em_hib
                    if not em_hib and not em_pend:
                        continue
                    prep_g = calc.preparado.get(g)
                    if prep_g is None:  # fora da faixa da vista
                        (rem_hib if em_hib else descartados_pend).append(g)
                        continue
                    if em_pend:
                        v_g = itens[g][0]
                        if hib_pend[g] in CLASSES_HIBRIDO_ABAIXO_CORTE and (
                            v_g is None or getattr(v_g, "ndim", 0) != 2 or v_g.shape[0] == 0 or v_g.shape[1] < 3
                            or not _abaixo_do_corte(float(v_g[:, 2].max()), z_c)
                        ):
                            descartados_pend.append(g)
                            continue
                        promovidos[g] = hib_pend[g]
                    malhas_hib[g] = itens[g]
                if not malhas_hib and not rem_hib and not descartados_pend:
                    return gl, gen, calc, None
                cls_proc = {**hib_cls, **promovidos}
                mats = {**mats_base, **(calc.materiais or {})}
                grupos_h, hach_h, fb_h = (
                    self._processar_hibrido(malhas_hib, cls_proc, z_c, mats, esc)
                    if malhas_hib else ({}, {}, [])
                )
                payload = (
                    base_esp, rev_lote, grupos_h, hach_h,
                    tuple(dict.fromkeys(rem_hib)), fb_h, cls_proc, False, mats,
                    promovidos, tuple(dict.fromkeys(descartados_pend)),
                )
                return gl, gen, calc, payload
            except Exception:  # noqa: BLE001
                log.warning("planta %s: lote no fundo falhou", self.gid, exc_info=True)
                return gl, gen, None, None
        self._submeter(fn, self._depois_lote)

    @Slot()
    def _ao_limpar(self) -> None:
        self._gl, self._pend, self._des_passos = self._gl + 1, [], []
        self._timer.stop()  # limpeza nao pede desenho sozinha
        self._cancelar_pedido()
        self._completo, self._rev_leve, self._hach = None, {}, {}
        self._ocultas.clear()
        self._extras = set()
        self._devendo, self._base = {}, None
        self._pegadas, self._motor_pecas = None, None
        self._limpar_hibrido()
        self.falha = None
        self.materiais.clear()
        self._eixos.clear()
        with self._tr:
            self._guarda.clear()
            self._mats_guarda.clear()
            self._cam, self._cam_grupos, self._cam_params = {}, {}, None
        self._definir_simplificada(True)
        self.camada.remover(self.camada.guids())
        self.widget.definir_unioes(())
        self.widget.definir_camadas({})
        self._trocar()
        self.planta_atualizada.emit()

    def passo(self, resumo) -> None:
        """Sem cena (reserva): parcial proprio. Com cena o lote vem pelo pecas_mudaram e aqui nao se faz nada."""
        if not self._aberta or resumo is None:
            return
        self._anotar_passo(resumo)
        self._pedir_desenhos(resumo)  # 1 pedido do completo, ATRASO_COMPLETO_MS depois do ultimo passo
        if self._v._cena is not None:
            return
        self._pend.append(resumo)
        self._gp += 1
        gl, gp, pend, desl = self._gl, self._gp, list(self._pend), self._desl_3d()

        def obter(a):
            from openbim_app.viewport import atualizacao_3d as A3  # tardio: puxa obim_geometria
            afs = [A3.afetados(a, r) for r in pend]
            af = A3.Afetados(frozenset().union(*(x.refazer for x in afs)), frozenset().union(*(x.remover for x in afs)))
            if A3.passa_do_teto(af):  # so o remover; o completo (C8) refaz
                log.warning("planta %s: passo acima do teto de pecas, so remocoes", self.gid)
                return {}, sorted(af.remover)
            lote = A3.lote_parcial(a, sorted(af.refazer), desl)
            return (malhas_do_lote(lote) if lote is not None else {}), sorted(af.remover)
        self._submeter(lambda: self._trabalho(obter, gl, gp, desl))
