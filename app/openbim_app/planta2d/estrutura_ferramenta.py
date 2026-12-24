# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ferramentas 2D de Pilar (PL) e Viga (VG) na planta (F2-S06b-UI1, D3/D4)."""
from __future__ import annotations

import math

from PySide6.QtCore import QObject, Qt

from openbim_app import estrutura as E
from openbim_app.planta2d import snaps2d
from openbim_app.planta2d.estrutura_opcoes import deslocamento_insercao
from openbim_app.planta2d.ferramentas import _TEXTO, e_texto_invalido, PecasDaCamada, desl_xy, formatar_cartao
from openbim_app.viewport.parede_desenho import DesenhoParede

_LETRAS = {Qt.Key_E: "E", Qt.Key_M: "M", Qt.Key_I: "I", Qt.Key_P: "P", Qt.Key_C: "C", Qt.Key_L: "L"}
_MODS_TEXTO = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier


class _BaseFerramentaEstrutura(QObject):
    def __init__(self, ligacao, sessao, historico, barra, on_criado=None, parent=None):
        super().__init__(parent)
        self._lig = ligacao
        self._sessao = sessao
        self._historico = historico
        self._barra = barra
        self._on_criado = on_criado
        ativos = getattr(ligacao.widget, "snaps_ativos", lambda: None)()
        self.snaps = snaps2d.SnapsPlanta(PecasDaCamada(ligacao.camada), ativos=ativos)
        self._ativa = True
        self._mundo = None
        self._cursor = None
        self._snap = None
        self._bloqueado = False

    def _notificar_snap(self) -> None:
        fn = getattr(self._lig.widget, "notificar_snap", None)
        if fn is not None:
            if self._snap is not None:
                fn(self._snap.tipo, bool(self.snaps.letra))
            elif self.snaps.letra:
                fn(snaps2d.LETRAS[self.snaps.letra], True)
            else:
                fn(None, False)

    def ativa(self) -> bool:
        return self._ativa

    def espera_ponto(self) -> bool:
        return self._ativa

    def tecla_snap(self, letra) -> bool:
        if not self._ativa:
            return False
        ok = self.snaps.definir_letra(letra)
        self._notificar_snap()
        return ok

    def ponto_cursor(self):
        return self._cursor or self._mundo

    def cartao_info(self):
        return ("", False)

    def indicador(self):
        if self._snap is not None:
            return (self._snap.tipo, tuple(float(v) for v in self._snap.ponto[:2]))
        return ("bloqueado", self._mundo) if self._bloqueado and self._mundo is not None else None

    def guias(self):
        if not self._ativa or self._mundo is None:
            return ()
        ini = getattr(self, "_inicio", None)
        return snaps2d.guias_alinhamento(
            self.snaps.pecas, self._mundo, self._lig.widget.metros_por_px(),
            inicio=ini, ocultos=self.snaps.ocultos, snap=self._snap,
        )

    def _resolver(self, x, y, shift, inicio=None):
        self._mundo = (float(x), float(y))
        self.snaps.ocultos = set(self._lig.widget.escondidos())
        r = self.snaps.resolver(self._mundo, self._lig.widget.metros_por_px(), inicio=inicio, shift=bool(shift))
        self._bloqueado = bool(r.bloqueado)
        return r

    def _aviso(self, texto="", ms=0) -> None:
        v = getattr(self._lig, "_v", None)
        if v is not None:
            v.aviso_estado.emit(texto, ms)

    def parar(self) -> None:
        if not self._ativa:
            return
        self._ativa, self._snap, self._bloqueado = False, None, False
        self.snaps.limpar_letra()
        self._notificar_snap()
        self._lig.definir_ferramenta(None)
        self._aviso()
        if (v := getattr(self._lig, "_v", None)) is not None:
            v.ferramenta_mudou.emit("selecionar")
        self._lig.widget.update()


class FerramentaPilar2D(_BaseFerramentaEstrutura):
    """Pilar (PL): 1 clique com snap C/E/M/I/P, ancora (D3), X/Y digitavel e Espaco gira 90."""

    def comandos(self):
        if self._cursor is None:
            return []
        forma, l, p, d = self._barra.secao()
        rot = self._barra.rotacao() if forma == "retangular" else 0.0
        if forma == "circular":
            cx, cy = self._cursor
            r = d / 2.0
            pts = [(cx + r * math.cos(2 * math.pi * i / 24), cy + r * math.sin(2 * math.pi * i / 24)) for i in range(24)]
        else:
            dx, dy = deslocamento_insercao(l, p, rot, self._barra.ancora())
            cx, cy = self._cursor[0] + dx, self._cursor[1] + dy
            a = math.radians(rot)
            ca, sa = math.cos(a), math.sin(a)
            hw, hh = l / 2.0, p / 2.0
            pts = [(cx + x * ca - y * sa, cy + x * sa + y * ca) for x, y in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
        return [("fantasma", [(*pts[i], *pts[(i + 1) % len(pts)]) for i in range(len(pts))])]

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift)
        self._snap = r.snap
        self._cursor = (float(r.ponto[0]), float(r.ponto[1])) if r.ponto is not None else self._mundo
        self._notificar_snap()
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift)
        if r.bloqueado:
            self._snap = None
            self._aviso(self.tr("Sem {l} por perto.").format(l=self.snaps.letra or ""), 3000)
            self._notificar_snap()
            self._lig.widget.update()
            return
        self._snap = r.snap
        self.snaps.clique(r)
        self._notificar_snap()
        self.inserir_em(float(r.ponto[0]), float(r.ponto[1]))

    def mouse_duplo(self, x, y, shift=False) -> None:
        pass

    def inserir_em(self, x, y):
        nivel = self._barra.nivel()
        if nivel is None:
            return None
        forma, l, p, d = self._barra.secao()
        rot = self._barra.rotacao() if forma == "retangular" else 0.0
        dx, dy = deslocamento_insercao(l, p, rot, self._barra.ancora()) if forma == "retangular" else (0.0, 0.0)
        ox, oy = desl_xy(self._lig)
        geo = E.GeoPilar(
            nivel, (float(x) + dx + ox, float(y) + dy + oy), 0.0, self._barra.altura(),
            forma, l, p, d, math.radians(rot), self._barra.estrutural(), self._barra.tipo(),
        )
        fab = self._barra.fabrica() if geo.tipo is None else None
        try:
            guid = E.criar_pilar(self._sessao, self._historico, geo, topo_preso=self._barra.topo_preso(), fabrica=fab)
        except E.EstruturaInvalida as exc:
            self._aviso(str(exc), 3500)
            return None
        if self._on_criado is not None:
            self._on_criado(guid)
        self._lig.widget.update()
        return guid

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            if self.snaps.letra:
                self.snaps.limpar_letra()
                self._notificar_snap()
                self._lig.widget.update()
            else:
                self.parar()
            return True
        if tecla == Qt.Key_Space:
            self._barra.girar_90()
            self._lig.widget.update()
            return True
        if tecla in _LETRAS and not mods & _MODS_TEXTO:
            self.tecla_snap(_LETRAS[tecla])
            self._lig.widget.update()
            return True
        return False

    def dica(self) -> None:
        self._aviso(self.tr("Clique para inserir pilar (Espaço gira 90°, C snap centro)."))


class FerramentaViga2D(_BaseFerramentaEstrutura):
    """Viga (VG): 2 cliques com snap C/E/M/I/P/L, Shift ortogonal, cartao distancia/angulo e acompanhar nivel (D4)."""

    def __init__(self, ligacao, sessao, historico, barra, on_criado=None, parent=None):
        super().__init__(ligacao, sessao, historico, barra, on_criado, parent)
        self._inicio = None
        self._entrada = DesenhoParede(0.0, getattr(barra, "_simbolo", "m"), encadear=False)

    def _sincronizar_entrada(self) -> None:
        self._entrada.simbolo = getattr(self._barra, "_simbolo", "m")
        self._entrada._inicio = (*self._inicio, 0.0) if self._inicio is not None else None

    def cartao_info(self):
        if self._inicio is None or self._cursor is None:
            return ("", False)
        self._sincronizar_entrada()
        return formatar_cartao(self._entrada, self._inicio, self._cursor, self.tr)

    def comandos(self):
        if self._inicio is None or self._cursor is None:
            return []
        a, b = self._inicio, self._cursor
        comp = math.hypot(b[0] - a[0], b[1] - a[1])
        if comp < 1e-6:
            return []
        larg, _ = self._barra.secao()
        nx, ny = -(b[1] - a[1]) / comp * (larg / 2.0), (b[0] - a[0]) / comp * (larg / 2.0)
        pts = [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]
        return [("fantasma", [(*pts[i], *pts[(i + 1) % 4]) for i in range(4)])]

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift, inicio=self._inicio)
        self._snap = r.snap
        self._cursor = (float(r.ponto[0]), float(r.ponto[1])) if r.ponto is not None else self._mundo
        self._entrada.ortogonal(bool(shift))
        self._entrada.mover((*self._cursor, 0.0))
        self._notificar_snap()
        self._lig.widget.update()

    def _criar_viga(self, p1, p2) -> None:
        nivel, desl = self._barra.nivel(), self._barra.deslocamento()
        if nivel is None or desl is None:
            self._aviso(self.tr("Deslocamento de topo inválido."), 3000)
            return
        larg, alt = self._barra.secao()
        ox, oy = desl_xy(self._lig)
        geo = E.GeoViga(nivel, (p1[0] + ox, p1[1] + oy), (p2[0] + ox, p2[1] + oy), desl, larg, alt, self._barra.tipo())
        fab = self._barra.fabrica() if geo.tipo is None else None
        try:
            guid = E.criar_viga(self._sessao, self._historico, geo, vincular_nivel=self._barra.acompanhar(), fabrica=fab)
        except E.EstruturaInvalida as exc:
            self._aviso(str(exc), 3500)
            self.dica()
            self._lig.widget.update()
            return
        if self._on_criado is not None:
            self._on_criado(guid)
        self.dica()
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift, inicio=self._inicio)
        if r.bloqueado:
            self._snap = None
            self._aviso(self.tr("Sem {l} por perto.").format(l=self.snaps.letra or ""), 3000)
            self._notificar_snap()
            self._lig.widget.update()
            return
        self._snap = r.snap
        pt = (float(r.ponto[0]), float(r.ponto[1]))
        self.snaps.clique(r)
        if self._inicio is None:
            self._inicio = pt
            self._cursor = pt
            self._sincronizar_entrada()
            self._entrada.limpar_textos()
            self._notificar_snap()
            self.dica()
            self._lig.widget.update()
            return
        p1, p2 = self._inicio, pt
        self._inicio = None
        self._sincronizar_entrada()
        self._entrada.limpar_textos()
        self._notificar_snap()
        self._criar_viga(p1, p2)

    def mouse_duplo(self, x, y, shift=False) -> None:
        pass

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            if self.snaps.letra:
                self.snaps.limpar_letra()
            elif self._entrada.texto_digitado or self._entrada.texto_angulo:
                self._entrada.limpar_textos()
            elif self._inicio is not None:
                self._inicio = None
                self._sincronizar_entrada()
                self._entrada.limpar_textos()
            else:
                self.parar()
                return True
            self._snap = None
            self._notificar_snap()
            self.dica()
            self._lig.widget.update()
            return True
        if self._inicio is not None and not mods & _MODS_TEXTO and e_texto_invalido(self._entrada, tecla, texto):
            self._sincronizar_entrada()
            self._entrada.digitar(texto)
            self._aviso(self.tr("Texto inválido (Esc apaga)"))
            self._lig.widget.update()
            return True
        if tecla in _LETRAS and not mods & _MODS_TEXTO:
            self.tecla_snap(_LETRAS[tecla])
            self._lig.widget.update()
            return True
        if self._inicio is not None and not mods & _MODS_TEXTO:
            self._sincronizar_entrada()
            if tecla in (Qt.Key_Tab, Qt.Key_Backtab):
                self._entrada.tab()
                self._lig.widget.update()
                return True
            if tecla in (Qt.Key_Return, Qt.Key_Enter):
                if not self._entrada.texto_invalido:
                    if self._cursor is not None:
                        self._entrada.mover((*self._cursor, 0.0))
                    self._entrada.enter()
                    if self._entrada.paredes_pedidas:
                        _, fim = self._entrada.paredes_pedidas.pop()
                        p1 = self._inicio
                        self._inicio = None
                        self._sincronizar_entrada()
                        self._entrada.limpar_textos()
                        self._criar_viga(p1, (float(fim[0]), float(fim[1])))
                self._lig.widget.update()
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
        return False

    def dica(self) -> None:
        self._aviso(self.tr("Clique o fim da viga (Shift ortogonal).") if self._inicio is not None
                    else self.tr("Clique o início da viga (C snap centro de pilar)."))
