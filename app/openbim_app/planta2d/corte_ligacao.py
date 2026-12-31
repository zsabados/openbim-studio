# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-B3: ligacao da aba de corte com o 3D. Contrato: docs/state/reports/F2-V2D/spec-b3.md.
Fase 1 (fila da mae): so as pecas mexidas. Fase 2 (2a fila, ATRASO_VISTA_MS depois e com a fase 1 pronta): todas as visiveis do bloco.
Malhas, quadro e revisoes pertencem a thread da tela; o fundo recebe copias dos dicionarios e devolve o resultado."""
from __future__ import annotations

import contextlib
import itertools
import logging
import math
import queue
import threading

import ifcopenshell.util.unit
import numpy as np
from PySide6.QtCore import QEvent, QTimer

from openbim_app import desenho2d, juncoes, niveis, propriedades_edicao, rodapes, unidades, vistas_ifc
from openbim_app.painel_nivel import PainelNivel
from openbim_app.planta2d import corte2d, leve, materiais
from openbim_app.planta2d.edicao_ferramentas import alvos_previa
from openbim_app.planta2d.ligacao import _CLASSES_ESQUADRIA, ESPERA_LER, LigacaoPlanta
from openbim_app.planta2d.vista import lados_peca
from openbim_app.sessao_modelo import ModeloOcupado

log = logging.getLogger(__name__)
ATRASO_VISTA_MS = 300


def calcular(malhas, quadro, materiais=None, **k) -> dict:
    """Unico ponto que chama o motor (trocar thread por processo filho muda so aqui)."""
    return corte2d.preparar_corte(malhas, quadro, materiais, **k)


def _uvw(q, caixa) -> np.ndarray:
    """Os 8 cantos da caixa (mn, mx) em (u, v, w)."""
    cantos = np.array(list(itertools.product(*zip(*caixa))), float)
    return (cantos - q.origem) @ np.array((q.u, q.v, q.w), float).T


def _toca(q, caixa) -> bool:
    c = _uvw(q, caixa)
    mn, mx = c.min(axis=0), c.max(axis=0)
    u0, u1, v0, v1 = q.janela
    return all(mx[i] >= a - 1e-6 and mn[i] <= b + 1e-6 for i, (a, b) in enumerate(((u0, u1), (v0, v1), (-q.profundidade, 0))))


def _provisoria(q, caixa, rodape) -> dict:
    """Sem malha: retangulo da caixa em (u, v), para a peca nao sumir calada."""
    c = _uvw(q, caixa)
    r = leve._retangulo(*c[:, :2].min(axis=0), *c[:, :2].max(axis=0))
    return {"nivel": None, "outro": False, "eixo": None, "segs": np.zeros((0, 4)), "aneis": (), "ar": r,
            "caixa": leve._caixa_de(r), "prov": True, "hachura": None, "z_topo": 0.0, "aneis_vista": (),
            "eh_viga": False, "eh_rodape": rodape}


class LigacaoCorte(LigacaoPlanta):
    def _iniciar(self) -> None:
        self.widget.corte = True
        self.widget.fantasma_fn, self.widget.cartao_fn, self._ajuste = self.fantasma, self.cartao, None
        self._q, self._desl, self._lendo = None, None, False
        self._niveis_z = ()  # (texto, z do mundo em m) de cada nível
        self._enquadrada = False  # a origem do (u, v) e o canto do bloco: sem enquadrar, o desenho abre fora da tela
        self._pecas = {}  # guid -> (verts, tris, caixa): so quem toca o bloco
        self._ocultos = self._v.escondidos()
        # _rev: toda mudanca; _rev_peca: a ultima de cada peca; _rev_f2: a da ultima fase 2 aplicada
        self._rev, self._rev_peca, self._rev_f2, self._rev_pedida = 0, {}, 0, None
        self._memo = {}  # conta anterior da fase 2 (so a 2a fila mexe)
        self._fila2 = queue.Queue()
        self._f1 = threading.Event()  # ultima fase 1 pedida ja terminou
        self._f1.set()
        self._t2, self._t_quadro = QTimer(self), QTimer(self)
        for t, ms, fn in ((self._t2, ATRASO_VISTA_MS, self._fase_2), (self._t_quadro, 150, self._pedir_quadro)):
            t.setSingleShot(True)
            t.setInterval(ms)
            t.timeout.connect(fn)
        self.widget.installEventFilter(self)
        for fila in (self._fila, self._fila2):
            threading.Thread(target=self._laco, args=(fila,), daemon=True).start()
        self._pedir_desenhos()
        self._pedir_quadro()

    # --- estado ---
    def pronta(self) -> bool:
        return self._q is not None

    def quadro(self):
        return self._q

    def fechar(self) -> None:
        if not self._aberta:
            return
        self._t2.stop()
        self._t_quadro.stop()
        self._fila2.put(None)
        super().fechar()

    # --- mover (B6b) ---
    def mundo(self, du, dv):
        """(du, dv) da aba -> vetor do modelo, sem ruido de conta (0 e 0 exato). None se o corte nao move."""
        q = self._q
        if q is None or not q.vertical:
            return None
        z = lambda c: 0.0 if abs(c) < 1e-6 else float(c)
        du = z(du)
        return (z(du * q.u[0]), z(du * q.u[1]), z(dv))

    def cartao(self, du, dv) -> str:
        """Os dois valores do movimento, para nao subir a peca sem querer (spec §4, risco 6)."""
        s = unidades.escolhas(self._j._prefs_unidades(), self._pr.arquivo)["comprimento"][0]
        return self.tr("Lados {a} · Altura {b}").format(a=unidades.formatar(du, s), b=unidades.formatar(dv, s))

    def ajuste(self, guids) -> dict:
        """{guid: (fator em u, so a base anda)} do que se move; porta solta corre so no eixo da parede."""
        chave = (tuple(guids), self._rev)
        if self._ajuste is not None and self._ajuste[0] == chave:
            return self._ajuste[1]
        ws = self._j._paredes_de(guids)
        if ws is None or self._q is None:
            return {}
        out, u = {}, self._q.u
        try:
            with self._pr.sessao.ler(espera=0.2) as f:
                for g, eixo in alvos_previa(f, ws).items():
                    fator = 1.0 if eixo is None else (eixo[0] * u[0] + eixo[1] * u[1]) ** 2
                    try:
                        campo = propriedades_edicao._ler_medidas(f, self._pr.historico._lat, g)[2].get("altura")
                    except Exception:  # peca travada: fantasma inteiro, o motor recusa ao gravar
                        campo = None
                    out[g] = (fator, campo is not None and "topo preso" in (campo.motivo or ""))
        except (ModeloOcupado, RuntimeError):
            return dict.fromkeys(ws, (1.0, False))
        self._ajuste = (chave, out)
        return out

    def fantasma(self, guids, du, dv) -> list:
        """Linhas (u, v) de como a selecao vai ficar; na peca presa o topo nao sai do lugar."""
        presentes, linhas = self.camada.guids(), []
        for g, (fator, presa) in self.ajuste(guids).items():
            if g not in presentes or g in self._ocultos:
                continue
            lados = lados_peca(self.camada.peca(g))
            # o topo e o da peca, nao o da linha visivel mais alta (tapada ou aparada)
            peca_topo = self._pecas.get(g) if presa else None
            topo = _uvw(self._q, peca_topo[2])[:, 1].max() if peca_topo is not None else float("inf")
            sobe = lambda y: y if y >= topo - 1e-3 else y + dv
            linhas += [(x0 + du * fator, sobe(y0), x1 + du * fator, sobe(y1)) for x0, y0, x1, y1 in lados]
        return linhas

    def _mudar_escala(self, escala) -> None:
        self._escala = self.camada.escala_denominador = escala
        self.widget.update()  # sem peças não há fase 2 que repinte
        self._rev += 1  # conta em andamento na escala velha fica velha; a fase 2 refaz (o memo so troca a hachura)
        if None not in self._pecas.values() and (self._pecas or self._rev_pedida is not None):  # peca na coleta ou na fase 1: o fim dela arma o _t2
            self._fase_2()  # ja, sem esperar o _t2; escondida, o Show rearma

    # --- o que o corte nao tem ---
    def pedir_completo(self) -> None:
        pass

    def gerando(self) -> bool:
        return bool(self._fundo or self._postados or self._lendo or self._t_quadro.isActive() or self._t2.isActive()
                    or self._v.carga_em_curso())

    def so_agendado(self) -> bool:
        return not (self._fundo or self._postados or self._lendo or self._v.carga_em_curso())

    def cotas_temporarias(self, guid: str) -> list:
        return []

    def alcas_parede(self, guid: str):
        return []

    def nivel_baixo_ligado(self) -> bool:
        return False

    def definir_nivel_baixo(self, v) -> None:
        pass

    # --- desenho 2D: o do corte ja esta em (u, v) ---
    def _ler_desenhos(self, a) -> tuple:
        saida = []
        for d in desenho2d.ler_desenhos(a, self.gid):
            tipo, preenchimento = d.tipo, None
            if d.classe == "area":
                tipo, preenchimento = d.contorno, {"linhas_45": "45"}.get(d.tipo, d.tipo)
            saida.append((d.guid, d.classe, np.asarray(d.pontos, float), tipo, preenchimento))
        return tuple(saida)

    def _desl_desenhos(self) -> tuple:
        return (0.0, 0.0)

    def _ler_cortes(self, a) -> tuple:  # a aba está em (u, v): linha de corte em (x, y) cairia no lugar errado
        try:  # aproveita a leitura para os níveis, que o corte desenha
            k = float(ifcopenshell.util.unit.calculate_unit_scale(a))
            s = unidades.escolhas(self._j._prefs_unidades(), a)["comprimento"][0]
            z0 = niveis._z0(a)
            self._niveis_z = tuple(
                (f"{n.nome or ''}  {PainelNivel._cota(n.cota * k / unidades.metros_por(s), s)}", (z0 + n.cota) * k)
                for n in niveis.ler_niveis(a))
        except Exception:  # noqa: BLE001  níveis que o programa não mede: corte sem as linhas
            log.warning("corte %s: sem níveis", self.gid, exc_info=True)
            self._niveis_z = ()
        return ()

    def _entregar_desenhos(self) -> None:
        super()._entregar_desenhos()
        self._publicar_niveis()

    def _publicar_niveis(self) -> None:
        q = self._q
        if q is None or not q.vertical:  # inclinado ou girado: o nível não é uma reta horizontal
            self.widget.definir_niveis((), (0.0, 0.0))
            return
        base = self._desl[2] + q.origem[2]
        self.widget.definir_niveis([(t, z - base) for t, z in self._niveis_z], q.janela[:2])

    # --- quadro e carga ---
    def _pedir_quadro(self) -> None:
        if not self._aberta:
            return
        gl, desl, self._lendo = self._gl, self._desl_3d(), True

        def fn():
            try:
                with self._pr.sessao.ler(espera=ESPERA_LER) as a:
                    return gl, desl, vistas_ifc.ler_quadro(a, self.gid, desl), False
            except ModeloOcupado:
                return gl, desl, None, True
            except Exception:  # vista que nao e corte, ou estragada: aba vazia
                log.warning("corte %s: sem quadro", self.gid, exc_info=True)
                return gl, desl, None, False
        self._submeter(fn, self._quadro_lido)

    def _quadro_lido(self, r) -> None:
        gl, desl, q, ocupado = r
        if gl != self._gl:
            return
        self._lendo = False
        if ocupado:
            self._t_quadro.start()
            return
        if desl != self._desl_3d():
            self._pedir_quadro()
            return
        if (q, desl) == (self._q, self._desl):
            return
        if q is None and self._desl is None:  # primeira leitura: não é corte que o programa saiba medir
            self._j._avisar_edicao(self.tr("Não dá para abrir este corte: o volume dele veio de outro programa."))
        self._q, self._desl, self._pecas, self._rev_peca, self._rev_pedida = q, desl, {}, {}, None
        self._rev += 1
        self._definir_simplificada(True)
        self._publicar_niveis()
        if q is None:
            self.camada.remover(list(self.camada.guids()))
            self.planta_atualizada.emit()
            return
        if not q.vertical:  # v em pé = o que impede é o giro do volume
            self._j._avisar_edicao(
                self.tr("O volume deste corte está girado; o desenho pode não bater.") if math.dist(q.v, (0, 0, 1)) < 1e-6
                else self.tr("Corte inclinado de outro programa: só dá para ver."))
        self._iniciar_coleta_tudo(q)
        self.planta_atualizada.emit()

    def _iniciar_coleta_tudo(self, q) -> None:
        gl, rev = self._gl, self._rev
        cena = getattr(self._v, "_cena", None)
        caixas_ref = self._v._caixas
        lock = getattr(self._v, "_caixas_lock", None)

        def _coletar_tudo():
            if gl != self._gl or rev != self._rev:
                return gl, rev, None
            with (lock if lock is not None else contextlib.nullcontext()):
                itens = list(caixas_ref.items())
            coletadas = {}
            for g, caixa in itens:
                if gl != self._gl or rev != self._rev:
                    return gl, rev, None
                if caixa is None or not _toca(q, caixa):
                    continue
                geo = None
                if cena is not None:
                    try:
                        geo = cena.geometria(g, leve.MAX_TRIANGULOS_PLANTA)
                    except (ValueError, RuntimeError):
                        geo = None
                coletadas[g] = (*(geo if geo is not None else (None, None)), caixa)
            if gl != self._gl or rev != self._rev:
                return gl, rev, None
            return gl, rev, coletadas

        self._submeter(_coletar_tudo, self._pecas_coletadas)

    def _pecas_coletadas(self, r) -> None:
        gl, rev, coletadas = r
        if gl != self._gl or self._q is None:
            return
        if coletadas is None:
            self._iniciar_coleta_tudo(self._q)
            return
        if rev == self._rev:
            self._pecas = {g: val for g, val in coletadas.items() if self._v._caixas.get(g) is val[2]}
        else:
            for g, val in coletadas.items():
                if self._rev_peca.get(g, 0) <= rev and self._v._caixas.get(g) is val[2]:
                    self._pecas[g] = val
        self.camada.remover([g for g in self.camada.guids() if g not in self._pecas])
        self._rev_pedida = None  # fase 2 pedida no meio da coleta saiu parcial
        self._definir_simplificada(True)
        self._t2.start()
        self.planta_atualizada.emit()

    # --- mudancas ---
    def passo(self, resumo) -> None:
        if not self._aberta or resumo is None:
            return
        self._ajuste = None  # "topo preso" muda sem peca nova no 3D
        self._pedir_desenhos(resumo)
        self._pedir_quadro()  # profundidade nao traz lote do 3D

    def _ao_lote(self, lote, remover) -> None:
        if not self._aberta:
            return
        d = getattr(lote, "deslocamento", None)
        if self._q is None or (d is not None and not np.allclose(d, self._desl)):
            self._definir_simplificada(True)
            if not self._lendo:  # a carga le a cena inteira, que ja tem este lote
                self._pedir_quadro()
            return
        novos = () if lote is None else dict.fromkeys(bytes(o["guid"]).rstrip(b"\0").decode("ascii") for o in lote.objetos)
        caixas_novas, sairam = {}, []
        for g in {*remover, *novos}:
            tinha = g in self._pecas
            antes = self._pecas.pop(g, None)
            caixa = self._v._caixas.get(g) if g in novos else None
            if caixa is not None and _toca(self._q, caixa):
                self._pecas[g] = None  # placeholder ate o worker coletar cena.geometria
                caixas_novas[g] = caixa
            elif tinha or antes is not None or g in self.camada.guids():
                sairam.append(g)
        if not (caixas_novas or sairam):
            return
        self._rev += 1
        self._rev_peca.update(dict.fromkeys((*caixas_novas, *sairam), self._rev))
        self._definir_simplificada(True)
        self.camada.remover(sairam)
        if sairam:
            self.planta_atualizada.emit()
        if caixas_novas:
            self._calculo(1, caixas_novas, calcular_corte=self.widget.isVisible())
        self._t2.start()

    def _espelhar_escondidos(self) -> None:
        super()._espelhar_escondidos()
        novos = self._v.escondidos()
        mudou, self._ocultos = novos ^ self._ocultos, novos
        if mudou & self._pecas.keys():
            self._rev += 1
            self._definir_simplificada(True)
            self._t2.start()

    def _ao_limpar(self) -> None:
        super()._ao_limpar()
        self._t2.stop()
        self._t_quadro.stop()
        self._q, self._lendo, self._pecas, self._rev_peca, self._rev_pedida = None, False, {}, {}, None
        self._rev += 1
        self._memo = {}  # novo, nao .clear(): conta em andamento escreve no velho
        self._f1.set()  # fase 1 de antes da limpeza nem roda

    def eventFilter(self, obj, ev) -> bool:
        if (ev.type() == QEvent.Type.Show and self._aberta and self._q is not None
                and self._rev_pedida != self._rev):
            self._t2.start()
        return False

    # --- calculo ---
    def _fase_2(self) -> None:
        if not self._aberta or self._q is None or not self.widget.isVisible():
            return  # o Show rearma
        self._rev_pedida, self.falha = self._rev, None
        self._calculo(2, {g: p for g, p in self._pecas.items() if p is not None and g not in self._ocultos})

    def _calculo(self, fase, pecas, *, calcular_corte=True) -> None:
        gl, rev, q, escala = self._gl, self._rev, self._q, self._escala

        def velho():
            if fase == 2:
                return rev != self._rev
            return all(self._rev_peca.get(g) != rev for g in pecas)

        if fase == 1:
            self._f1 = threading.Event()
        f1 = self._f1
        memo = self._memo if fase == 2 else None

        def calcula(pecas_calc):
            if velho():
                return None
            mats, rod, esq, unioes = {}, set(), set(), None
            try:
                with self._pr.sessao.ler(espera=ESPERA_LER) as a:
                    for g in pecas_calc:
                        try:
                            e = a.by_guid(g)
                            if rodapes._eh(e):
                                rod.add(g)
                            elif e.is_a() in _CLASSES_ESQUADRIA:
                                esq.add(g)
                        except RuntimeError:  # guid so no 3D
                            pass
                    mats = materiais.materiais_das_pecas(a, list(pecas_calc))
                    unioes = juncoes.pares_unidos(a)
            except ModeloOcupado:
                if fase == 2:  # nao da por pronta sem material: tenta de novo. A fase 1 segue sem ele
                    return gl, rev, fase, None, {}, None, None
            except Exception:  # relacao estragada: desenha sem material
                log.warning("corte %s: erro ao ler o modelo", self.gid, exc_info=True)
            com = {g: leve.Malha(v, t, None, c, eh_rodape=g in rod, eh_esquadria=g in esq) for g, (v, t, c) in pecas_calc.items() if v is not None}
            try:
                prep = calcular(com, q, mats, escala_denominador=escala, max_triangulos=leve.MAX_TRIANGULOS_PLANTA,
                                memo=memo) if com else {}
            except RuntimeError as e:
                if "interpreter shutdown" not in str(e):
                    raise
                return None  # programa fechando: sem resultado e sem aviso
            prep.update({g: _provisoria(q, c, g in rod) for g, (v, _, c) in pecas_calc.items() if v is None})
            return gl, rev, fase, prep, {g: mats.get(g) for g in pecas_calc}, unioes, pecas_calc if fase == 1 else None

        def fn():
            if fase == 2:  # junto com a fase 1 so atrasaria a peca mexida
                f1.wait(5.0)
                try:
                    return calcula(pecas)
                except Exception:
                    if rev == self._rev:
                        self.falha = "erro"
                    raise
            try:
                if velho():
                    return None
                if not hasattr(self, "_v"):  # chamada direta com pecas prontas (ex.: testes)
                    return calcula(pecas)
                cena = getattr(self._v, "_cena", None)
                pecas_f1 = {}
                for g, caixa in pecas.items():
                    if gl != self._gl or self._rev_peca.get(g) != rev:
                        continue
                    geo = None
                    if cena is not None:
                        try:
                            geo = cena.geometria(g, leve.MAX_TRIANGULOS_PLANTA)
                        except (ValueError, RuntimeError):
                            geo = None
                    pecas_f1[g] = (*(geo if geo is not None else (None, None)), caixa)
                if not pecas_f1:
                    return None
                if not calcular_corte:
                    return gl, rev, 0, None, None, None, pecas_f1
                try:
                    return calcula(pecas_f1)
                except Exception:  # a malha ja veio: a fase 2 tenta com ela
                    log.warning("corte %s: fase 1 falhou", self.gid, exc_info=True)
                    return gl, rev, 0, None, None, None, pecas_f1
            finally:
                f1.set()
        self._submeter(fn, self._calculado, fila=self._fila2 if fase == 2 else None)

    def _calculado(self, r) -> None:
        gl, rev, fase, prep, mats, unioes, pecas_f1 = r
        if gl != self._gl:
            return
        if fase in (0, 1) and pecas_f1:
            atualizou = False
            for g, val in pecas_f1.items():
                if self._rev_peca.get(g) == rev:
                    self._pecas[g] = val
                    atualizou = True
            if atualizou and ((self._rev_pedida or 0) >= rev or rev <= self._rev_f2):
                self._rev_pedida = None
                self._definir_simplificada(True)
                if self.widget.isVisible():
                    self._t2.start()
            if fase == 0:
                return
        if fase == 2:
            if rev != self._rev or self._rev_pedida != rev:
                return
            if prep is None:
                self._rev_pedida = None
                self._t2.start()
                return
            self._rev_f2 = rev
            self.camada.remover([g for g in self.camada.guids() if g not in prep and g not in self._ocultos])
        elif rev <= self._rev_f2:
            return
        else:
            prep = {g: d for g, d in prep.items() if self._rev_peca.get(g) == rev}
        self.camada.aplicar(prep)
        self.materiais.update({g: mats[g] for g in prep})
        if unioes is not None:
            self.widget.definir_unioes(unioes)
        if fase == 2:
            if not self._enquadrada and self.camada.guids():
                self._enquadrada = True
                self.widget.enquadrar()
            self.falha = None
            self._definir_simplificada(False)
        elif self._simpl and not self._t2.isActive() and self.widget.isVisible():
            self._t2.start()
        self.planta_atualizada.emit()
