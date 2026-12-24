# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ferramenta de Piso na planta 2D (F2-S05-C10/C11, D1/D3/D5): modos Comodo, Contorno e Furo."""
from __future__ import annotations

import math

from PySide6.QtCore import QObject, Qt

from openbim_app import pisos, regiao_piso as RP
from openbim_app.planta2d import snaps2d
from openbim_app.planta2d.ferramentas import _TEXTO, e_texto_invalido, PecasDaCamada, formatar_cartao, desl_xy
from openbim_app.viewport.parede_desenho import DesenhoParede

_LETRAS = {Qt.Key_E: "E", Qt.Key_M: "M", Qt.Key_I: "I", Qt.Key_P: "P", Qt.Key_C: "C", Qt.Key_L: "L"}
_MODS_TEXTO = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
_FECHAR_PX = 8.0


class FerramentaPiso2D(QObject):
    """Desenha pisos por Comodo (previa + vinculo D3) ou Contorno (snaps 2D) e adiciona furos."""

    def __init__(self, ligacao, sessao, historico, barra, on_criado=None, parent=None):
        super().__init__(parent)
        self._lig = ligacao
        self._sessao = sessao
        self._historico = historico
        self._barra = barra
        self._on_criado = on_criado
        ativos = getattr(ligacao.widget, "snaps_ativos", lambda: None)()
        self.snaps = snaps2d.SnapsPlanta(PecasDaCamada(ligacao.camada), ativos=ativos)
        self._entrada = DesenhoParede(0.0, getattr(barra, "_simbolo", "m"), encadear=True)
        self._ativa = True
        self._mundo = None
        self._cursor = None
        self._snap = None
        self._bloqueado = False
        self._pausado = False
        self._pontos = []
        self._previa = None  # (contorno, ligadas) no modo comodo
        self._cache_chave = None  # (nivel_gid, revisao)
        self._cache_pegadas = None
        self._furo_guid = None
        self._dividir_guid = None
        self._sincronizar_confirmar()

    def _sincronizar_confirmar(self) -> None:
        if hasattr(self._barra, "definir_pode_confirmar"):
            self._barra.definir_furo(self._furo_guid is not None)
            self._barra.definir_pode_confirmar(self._modo() in ("contorno", "furo") and len(self._pontos) >= 3)

    def _notificar_snap(self) -> None:
        fn = getattr(self._lig.widget, "notificar_snap", None)
        if fn is not None:
            if self._snap is not None and self._modo() != "comodo":
                fn(self._snap.tipo, bool(self.snaps.letra))
            elif self.snaps.letra and self._modo() != "comodo":
                fn(snaps2d.LETRAS[self.snaps.letra], True)
            else:
                fn(None, False)

    def _sincronizar_entrada(self) -> None:
        self._entrada.simbolo = getattr(self._barra, "_simbolo", "m")
        self._entrada._inicio = (*self._pontos[-1], 0.0) if self._pontos else None

    def ativa(self) -> bool:
        return self._ativa

    def espera_ponto(self) -> bool:
        return self._ativa

    def tecla_snap(self, letra) -> bool:
        if not self._ativa or self._modo() == "comodo":
            return False
        ok = self.snaps.definir_letra(letra)
        self._notificar_snap()
        return ok

    def ponto_cursor(self):
        return self._cursor or self._mundo

    def cartao_info(self):
        if self._modo() == "comodo" or self._pausado or not self._pontos or self._cursor is None:
            return ("", False)
        self._sincronizar_entrada()
        return formatar_cartao(self._entrada, self._pontos[-1], self._cursor, self.tr)

    def guias(self):
        if not self._ativa or self._modo() == "comodo" or self._pausado or self._mundo is None:
            return ()
        ini = self._pontos[-1] if self._pontos else None
        return snaps2d.guias_alinhamento(
            self.snaps.pecas, self._mundo, self._lig.widget.metros_por_px(),
            inicio=ini, ocultos=self.snaps.ocultos, snap=self._snap,
        )

    def indicador(self):
        if self._modo() == "comodo":
            return None
        if self._snap is not None:
            return (self._snap.tipo, tuple(float(v) for v in self._snap.ponto[:2]))
        return ("bloqueado", self._mundo) if self._bloqueado and self._mundo is not None else None

    def _modo(self):
        if self._dividir_guid is not None:
            return "dividir"
        return "furo" if self._furo_guid is not None else self._barra.forma()

    def iniciar_furo(self, guid):
        self._dividir_guid = None
        self._furo_guid = guid
        self._pontos = []
        self._pausado = False
        self._previa = None
        self._sincronizar_confirmar()
        self.dica()
        self._lig.widget.update()

    def iniciar_dividir(self, guid):
        self._furo_guid = None
        self._dividir_guid = guid
        self._pontos = []
        self._pausado = False
        self._previa = None
        self._sincronizar_confirmar()
        self.dica()
        self._lig.widget.update()

    def _pegadas_cacheadas(self, nivel_gid):
        dx, dy = desl_xy(self._lig)
        chave = (nivel_gid, getattr(self._historico, "revisao", 0), dx, dy)
        if chave != self._cache_chave or self._cache_pegadas is None:
            with self._sessao.ler() as f:
                self._cache_pegadas = {g: (tuple((x - dx, y - dy) for x, y in cantos), esp)
                                       for g, (cantos, esp) in pisos._pegadas_nivel(f, nivel_gid).items()}
            self._cache_chave = chave
        return self._cache_pegadas

    def comandos(self):
        modo = self._modo()
        if modo == "comodo":
            if self._previa is None:
                return []
            pts = self._previa[0]
            if len(pts) < 3:
                return []
            segs = [(*pts[i], *pts[(i + 1) % len(pts)]) for i in range(len(pts))]
            return [("fantasma", segs)]
        if not self._pontos:
            return []
        segs = [(*self._pontos[i], *self._pontos[i + 1]) for i in range(len(self._pontos) - 1)]
        if not self._pausado and self._cursor is not None:
            segs.append((*self._pontos[-1], *self._cursor))
            if modo != "dividir" and len(self._pontos) >= 2:
                segs.append((*self._cursor, *self._pontos[0]))
        elif modo != "dividir" and len(self._pontos) >= 3:
            segs.append((*self._pontos[-1], *self._pontos[0]))
        return [("fantasma", segs)] if segs else []

    # --- entrada de mouse ---
    def _resolver(self, x, y, shift):
        self._mundo = (float(x), float(y))
        ini = self._pontos[-1] if self._pontos else None
        self.snaps.ocultos = set(self._lig.widget.escondidos())
        r = self.snaps.resolver(self._mundo, self._lig.widget.metros_por_px(), inicio=ini, shift=bool(shift))
        self._bloqueado = bool(r.bloqueado)
        return r

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        self._mundo = (float(x), float(y))
        if self._modo() == "comodo":
            self._snap = None
            self._bloqueado = False
            self._cursor = self._mundo
            nivel = self._barra.nivel()
            if nivel is None:
                self._previa = None
            else:
                try:
                    pegadas = self._pegadas_cacheadas(nivel)
                    self._previa = RP.regiao_por_ponto(pegadas, self._mundo, self._barra.borda())
                except (ValueError, RuntimeError):
                    self._previa = None
            self._lig.widget.update()
            return
        if self._modo() in ("contorno", "furo") and self._pausado:
            self._snap = None
            self._bloqueado = False
            self._notificar_snap()
            return
        r = self._resolver(x, y, shift)
        self._snap = r.snap
        self._cursor = (float(r.ponto[0]), float(r.ponto[1])) if r.ponto is not None else self._mundo
        self._entrada.ortogonal(bool(shift))
        self._entrada.mover((*self._cursor, 0.0))
        self._notificar_snap()
        self._lig.widget.update()

    def _adicionar_ponto(self, pt):
        if self._modo() == "dividir":
            if not self._pontos:
                self._pontos.append(pt)
                self._cursor = pt
                self._sincronizar_entrada()
                self._entrada.limpar_textos()
                self.dica()
                self._lig.widget.update()
                return
            p1, p2 = self._pontos[0], pt
            gid = self._dividir_guid
            self._pontos, self._dividir_guid, self._snap = [], None, None
            self._sincronizar_entrada()
            self._entrada.limpar_textos()
            self._sincronizar_confirmar()
            self._executar_dividir(gid, p1, p2)
            self.dica()
            self._lig.widget.update()
            return
        tol = max(1e-4, _FECHAR_PX * self._lig.widget.metros_por_px())
        if len(self._pontos) >= 3 and math.hypot(pt[0] - self._pontos[0][0], pt[1] - self._pontos[0][1]) <= tol:
            self._finalizar_poligono()
            return
        if not self._pontos or math.hypot(pt[0] - self._pontos[-1][0], pt[1] - self._pontos[-1][1]) > 1e-6:
            self._pontos.append(pt)
            self._cursor = pt
            self._sincronizar_entrada()
            self._entrada.limpar_textos()
            self._sincronizar_confirmar()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        if self._modo() in ("contorno", "furo") and self._pausado:
            return
        if self._modo() == "comodo":
            self.mouse_mover(x, y, shift)
            if self._previa is not None:
                cont, ligadas = self._previa
                vin = pisos.Vinculo(self._barra.borda(), ligadas, ()) if self._barra.vincular() else None
                self._criar_piso(cont, vin)
            else:
                self._aviso(self.tr("Clique dentro de um cômodo fechado."), 2500)
            self._lig.widget.update()
            return
        r = self._resolver(x, y, shift)
        if r.bloqueado:
            self._snap = None
            self._aviso(self.tr("Sem {l} por perto.").format(l=self.snaps.letra or ""), 3000)
            self._notificar_snap()
            self._lig.widget.update()
            return
        self._snap = r.snap
        pt = (float(r.ponto[0]), float(r.ponto[1]))
        self._adicionar_ponto(pt)
        self.snaps.clique(r)
        self._notificar_snap()
        self.dica()
        self._lig.widget.update()

    def mouse_duplo(self, x, y, shift=False) -> None:
        if self._ativa and self._modo() != "comodo" and not self._pausado and len(self._pontos) >= 3:
            self._finalizar_poligono()

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            self._esc()
            return True
        if self._modo() != "comodo":
            if self._pausado:
                if tecla in (Qt.Key_Return, Qt.Key_Enter) and len(self._pontos) >= 3:
                    self._finalizar_poligono()
                    return True
                return False
            if self._pontos and not mods & _MODS_TEXTO and e_texto_invalido(self._entrada, tecla, texto):
                self._sincronizar_entrada()
                self._entrada.digitar(texto)
                self._aviso(self.tr("Texto inválido (Esc apaga)"))
                self._lig.widget.update()
                return True
            if tecla in _LETRAS and not mods & _MODS_TEXTO:
                self.tecla_snap(_LETRAS[tecla])
                self._lig.widget.update()
                return True
            if self._pontos and not mods & _MODS_TEXTO:
                self._sincronizar_entrada()
                if tecla in (Qt.Key_Tab, Qt.Key_Backtab):
                    self._entrada.tab()
                    self._lig.widget.update()
                    return True
                if tecla in (Qt.Key_Return, Qt.Key_Enter):
                    if self._entrada.texto_digitado or self._entrada.texto_angulo:
                        if not self._entrada.texto_invalido:
                            if self._cursor is not None:
                                self._entrada.mover((*self._cursor, 0.0))
                            self._entrada.enter()
                            if self._entrada.paredes_pedidas:
                                _, fim = self._entrada.paredes_pedidas.pop()
                                self._adicionar_ponto((float(fim[0]), float(fim[1])))
                                self.dica()
                        self._lig.widget.update()
                        return True
                    if len(self._pontos) >= 3:
                        self._finalizar_poligono()
                        return True
                permitido = _TEXTO | {"-"} if self._entrada.campo == "angulo" else _TEXTO | {"+", "-"}
                if tecla == Qt.Key_Backspace or (texto and all(c in permitido for c in texto)):
                    antes = self._entrada.texto_invalido
                    self._entrada.digitar("\b" if tecla == Qt.Key_Backspace else texto)
                    if self._entrada.texto_invalido:
                        self._aviso(self.tr("Texto inválido (Esc apaga)"))
                    elif antes:
                        self.dica()
                    self._lig.widget.update()
                    return True
            if tecla in (Qt.Key_Return, Qt.Key_Enter) and len(self._pontos) >= 3:
                self._finalizar_poligono()
                return True
        return False

    def _esc(self) -> None:
        if self.snaps.letra:
            self.snaps.limpar_letra()
        elif self._modo() != "comodo" and (self._entrada.texto_digitado or self._entrada.texto_angulo):
            self._entrada.limpar_textos()
        elif self._modo() in ("contorno", "furo") and self._pontos:
            if not self._pausado:
                self._pausado = True
                self._entrada.limpar_textos()
            else:
                self.cancelar_contorno()
                return
        elif self._pontos:
            self._pontos.pop()
            self._sincronizar_entrada()
            self._entrada.limpar_textos()
            self._sincronizar_confirmar()
        elif self._dividir_guid is not None:
            self._dividir_guid = None
        elif self._furo_guid is not None:
            self._furo_guid = None
            self._sincronizar_confirmar()
        else:
            self.parar()
            return
        self._snap, self._bloqueado = None, False
        self._notificar_snap()
        self.dica()
        self._lig.widget.update()

    def limpar_rascunho(self) -> None:
        if self._pontos or self._pausado:
            self._pontos = []
            self._pausado = False
            self._snap = None
            self._bloqueado = False
            self._sincronizar_entrada()
            self._entrada.limpar_textos()
            self._notificar_snap()
        self._sincronizar_confirmar()

    def confirmar_contorno(self) -> None:
        if self._ativa and self._modo() in ("contorno", "furo") and len(self._pontos) >= 3:
            self._pausado = False
            self._finalizar_poligono()

    def cancelar_contorno(self) -> None:
        if not self._ativa or self._modo() not in ("contorno", "furo"):
            return
        self._furo_guid = None
        self.limpar_rascunho()
        self.dica()
        self._lig.widget.update()

    def _executar_dividir(self, guid, p1, p2):
        try:
            dx, dy = desl_xy(self._lig)
            partes = pisos.dividir(self._sessao, self._historico, guid, (p1[0] + dx, p1[1] + dy), (p2[0] + dx, p2[1] + dy))
        except pisos.PisoInvalido as exc:
            self._aviso(str(exc), 3500)
            return None
        if self._on_criado is not None:
            self._on_criado(partes[0])
        return partes

    def _finalizar_poligono(self):
        pts = tuple(self._pontos)
        self._pontos = []
        self._pausado = False
        self._snap = None
        self._sincronizar_entrada()
        self._entrada.limpar_textos()
        gid, self._furo_guid = self._furo_guid, None
        self._sincronizar_confirmar()
        if gid is not None:
            self._adicionar_furo(gid, pts)
        else:
            self._criar_piso(pts, None)
        self.dica()
        self._lig.widget.update()

    def _criar_piso(self, contorno, vinculo):
        nivel = self._barra.nivel()
        desl = self._barra.deslocamento()
        if nivel is None or desl is None:
            self._aviso(self.tr("Deslocamento de topo inválido."), 3000)
            return None
        dx, dy = desl_xy(self._lig)
        geo = pisos.GeoPiso(nivel, (pisos.Regiao(tuple((x + dx, y + dy) for x, y in contorno), ()),), desl, self._barra.tipo(), self._barra.solo())
        fab = self._barra.fabrica() if geo.tipo is None else None
        try:
            guid = pisos.criar(self._sessao, self._historico, geo, vinculo=vinculo, fabrica=fab)
        except pisos.PisoInvalido as exc:
            self._aviso(str(exc), 3500)
            return None
        self._previa = None
        self._cache_chave = None
        if self._on_criado is not None:
            self._on_criado(guid)
        return guid

    def _adicionar_furo(self, guid, furo_pts):
        from shapely.geometry import Polygon
        dx, dy = desl_xy(self._lig)
        furo_pts = tuple((x + dx, y + dy) for x, y in furo_pts)
        try:
            with self._sessao.ler() as f:
                geo = self._ler_peca(f, guid)
            pf = Polygon(furo_pts)
            novos_furos = []
            achou = False
            for rg in geo.regioes:
                fs = list(rg.furos)
                if not achou and Polygon(rg.contorno).covers(pf):
                    fs.append(furo_pts)
                    achou = True
                novos_furos.append(tuple(fs))
            if not achou:
                self._aviso(self._msg_fora(), 3500)
                return
            self._mudar_peca(guid, furos=tuple(novos_furos))
        except pisos.PisoInvalido as exc:
            self._aviso(str(exc), 3500)
            return
        if self._on_criado is not None:
            self._on_criado(guid)

    # o forro troca estes tres
    def _ler_peca(self, f, guid):
        return pisos.ler(f, guid)

    def _mudar_peca(self, guid, **kw):
        return pisos.mudar(self._sessao, self._historico, guid, **kw)

    def _msg_fora(self):
        return self.tr("Furo precisa ficar dentro do piso.")

    def parar(self) -> None:
        if not self._ativa:
            return
        self._ativa, self._snap, self._bloqueado, self._pausado = False, None, False, False
        self._pontos, self._previa, self._furo_guid, self._dividir_guid = [], None, None, None
        self._entrada._inicio = None
        self._entrada.limpar_textos()
        self.snaps.limpar_letra()
        self._sincronizar_confirmar()
        self._notificar_snap()
        self._lig.definir_ferramenta(None)
        self._aviso()
        if (v := getattr(self._lig, "_v", None)) is not None:
            v.ferramenta_mudou.emit("selecionar")
        self._lig.widget.update()

    def _aviso(self, texto="", ms=0) -> None:
        v = getattr(self._lig, "_v", None)
        if v is not None:
            v.aviso_estado.emit(texto, ms)

    def dica(self) -> None:
        modo = self._modo()
        if modo == "comodo":
            self._aviso(self.tr("Clique dentro de um cômodo fechado para criar piso."))
        elif modo == "dividir":
            self._aviso(self.tr("Clique o 2º ponto da linha de corte.") if self._pontos else self.tr("Clique o 1º ponto da linha de corte."))
        elif modo == "furo" and not self._pausado:
            self._aviso(self.tr("Clique os pontos do furo e clique ✓ Confirmar (ou Enter)."))
        elif self._pausado and len(self._pontos) >= 3:
            self._aviso(self.tr("Contorno pausado: clique ✓ Confirmar (ou Enter) para criar, ou Esc/✕ Cancelar."))
        elif self._pausado:
            self._aviso(self.tr("Contorno pausado: Esc ou ✕ Cancelar para limpar."))
        elif self._pontos:
            self._aviso(self.tr("Clique o próximo ponto (Enter ou clique no 1º ponto para fechar)."))
        else:
            self._aviso(self.tr("Clique o primeiro ponto do contorno do piso."))
