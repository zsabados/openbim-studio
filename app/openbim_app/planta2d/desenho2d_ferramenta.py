# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C6a: ferramenta de linha de detalhe e área preenchida na planta. Pontos, snaps, texto e Esc vêm do piso."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt

from openbim_app import desenho2d
from openbim_app.planta2d import desenho2d_camada, snaps2d
from openbim_app.planta2d.ferramentas import PecasDaCamada, desl_xy
from openbim_app.planta2d.piso_ferramenta import FerramentaPiso2D


class PecasComDesenhos(PecasDaCamada):
    """As peças da camada mais os segmentos dos desenhos 2D da vista (só as ferramentas de desenho usam)."""

    def __init__(self, camada, widget):
        super().__init__(camada)
        self._widget, self._cache = widget, (None, None)

    def segmentos(self, ocultos=()):
        desenhos = self._widget._desenhos
        if self._cache[0] is not desenhos:  # roda a cada movimento do mouse
            partes = [np.empty((0, 4))]
            for d in desenhos:
                a = np.asarray(d.pontos, float)
                b = np.roll(a, -1, axis=0)
                partes.append(np.hstack([a, b])[:None if d.classe == "area" else -1])
            self._cache = desenhos, np.vstack(partes)
        return np.vstack([super().segmentos(ocultos), self._cache[1]])


class FerramentaDesenho2D(FerramentaPiso2D):
    """`classe`: "linha" ou "area". `opcoes`: `tipo()` (tipo de linha, ou preenchimento na área), `contorno()` (só área)
    e `_simbolo` (unidade do comprimento digitado). `on_criado(guid)` avisa a janela do passo gravado."""

    desenho2d = True  # a janela desarma esta ferramenta ao trocar de ferramenta na coluna

    def __init__(self, ligacao, sessao, historico, opcoes, classe, on_criado=None, parent=None):
        if classe not in ("linha", "area"):
            raise ValueError(f"classe de desenho desconhecida: {classe!r}")
        self._classe, self._minimo, self._erro = classe, 2 if classe == "linha" else 3, ""
        super().__init__(ligacao, sessao, historico, opcoes, on_criado, parent)
        self.snaps = snaps2d.SnapsPlanta(PecasComDesenhos(ligacao.camada, ligacao.widget), ativos=self.snaps.ativos)

    def _modo(self):
        return self._classe  # fora de "contorno": o Esc herdado volta um ponto por vez em vez de pausar

    def comandos(self):
        pts = list(self._pontos)
        if pts and self._cursor is not None:
            pts.append(self._cursor)
        if self._classe == "area" and len(pts) >= 3:
            pts.append(pts[0])
        segs = [(*a, *b) for a, b in zip(pts, pts[1:])]
        return [("fantasma", segs)] if segs else []

    def _adicionar_ponto(self, pt):
        self._erro = ""
        super()._adicionar_ponto(pt)  # clique no 1º ponto (3+) chama _finalizar_poligono(fechar=True)

    def mouse_duplo(self, x, y, shift=False) -> None:
        if self._ativa and len(self._pontos) >= self._minimo:
            self._finalizar_poligono(fechar=False)

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        digitado = self._entrada.texto_digitado or self._entrada.texto_angulo
        if self._ativa and self._pontos and not digitado and tecla in (Qt.Key_Return, Qt.Key_Enter):
            self.mouse_duplo(0.0, 0.0)  # com pontos de menos só consome a tecla
            return True
        return super().tecla(tecla, texto, mods)

    def _esc(self) -> None:
        self._erro = ""
        super()._esc()

    def _finalizar_poligono(self, fechar=True):
        pts = list(self._pontos)
        if fechar and self._classe == "linha":
            pts.append(pts[0])
        dx, dy = desl_xy(self._lig)
        vista = self._lig.gid
        try:
            with self._sessao.ler() as a:
                uv = desenho2d_camada.para_vista(a, vista, [(x + dx, y + dy) for x, y in pts])
            if self._classe == "linha":
                guid = desenho2d.criar_linha(self._sessao, self._historico, vista, uv, self._barra.tipo())
            else:
                guid = desenho2d.criar_area(self._sessao, self._historico, vista, uv, self._barra.tipo(), self._barra.contorno())
        except (ValueError, RuntimeError, KeyError) as exc:  # recusa, modelo ocupado ou vista sumida: os pontos ficam
            self._erro = str(exc)
            self.dica()
            return
        self._pontos, self._snap, self._erro = [], None, ""
        self._sincronizar_entrada()
        self._entrada.limpar_textos()
        if self._on_criado is not None:
            self._on_criado(guid)
        self.dica()
        self._lig.widget.update()

    def dica(self) -> None:
        if self._erro:  # o clique chama dica() depois: sem isto o motivo da recusa some
            self._aviso(self._erro, 3500)
        elif not self._pontos:
            self._aviso(self.tr("Clique o primeiro ponto."))
        elif self._classe == "linha":
            self._aviso(self.tr("Clique o próximo ponto (Enter ou duplo clique termina)."))
        else:
            self._aviso(self.tr("Clique o próximo ponto (Enter ou clique no 1º ponto para fechar)."))
