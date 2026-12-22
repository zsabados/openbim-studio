# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ferramenta de Forro na planta de forro (F2-S07b C2): a do piso, trocando criar, furo, contorno e textos."""
from PySide6.QtCore import Qt

from openbim_app import forros, pisos
from openbim_app.planta2d.ferramentas import desl_xy
from openbim_app.planta2d.piso_ferramenta import FerramentaPiso2D


class FerramentaForro2D(FerramentaPiso2D):
    _contorno_guid = None

    def _ler_peca(self, f, guid):
        return forros.ler(f, guid)

    def _mudar_peca(self, guid, **kw):
        return forros.mudar(self._sessao, self._historico, guid, **kw)

    def _msg_fora(self):
        return self.tr("Furo precisa ficar dentro do forro.")

    def iniciar_furo(self, guid):
        self._contorno_guid = None
        super().iniciar_furo(guid)

    def iniciar_contorno(self, guid):
        self.limpar_rascunho()
        self._furo_guid = None
        self._barra.definir_forma("contorno")
        self._contorno_guid = guid
        self.dica()
        self._lig.widget.update()

    def cancelar_contorno(self):
        self._contorno_guid = None
        super().cancelar_contorno()

    def _esc(self):
        if self._contorno_guid and not self._pontos and not self.snaps.letra:
            self._contorno_guid = None
            self.dica()
            self._lig.widget.update()
            return
        super()._esc()

    def parar(self):
        self._contorno_guid = None
        super().parar()

    def _criar_piso(self, contorno, vinculo):
        nivel, altura = self._barra.nivel(), self._barra.altura()
        dx, dy = desl_xy(self._lig)
        contorno = tuple((x + dx, y + dy) for x, y in contorno)
        redesenho = self._contorno_guid if self._barra.forma() == "contorno" else None
        self._contorno_guid = None
        if redesenho:
            return self._trocar_contorno(redesenho, contorno)
        if nivel is None or altura is None:
            self._aviso(self.tr("Altura do forro inválida."), 3000)
            return None
        tipo = self._barra.tipo()
        geo = forros.GeoForro(nivel, (pisos.Regiao(contorno, ()),), altura, tipo)
        try:
            guid = forros.criar(self._sessao, self._historico, geo, vinculo=vinculo,
                                fabrica=self._barra.fabrica() if tipo is None else None)
        except pisos.PisoInvalido as exc:
            self._aviso(str(exc), 3500)
            return None
        self._previa = None
        self._cache_chave = None
        if self._on_criado is not None:
            self._on_criado(guid)
        return guid

    def _trocar_contorno(self, guid, contorno):
        from shapely.geometry import Polygon
        try:
            with self._sessao.ler() as f:
                geo = forros.ler(f, guid)
            novo = Polygon(contorno)
            antigos = [h for r in geo.regioes for h in r.furos]
            cabem = tuple(h for h in antigos if novo.covers(Polygon(h)))
            forros.mudar(self._sessao, self._historico, guid, regioes=(pisos.Regiao(contorno, cabem),))
        except pisos.PisoInvalido as exc:
            self._aviso(str(exc), 3500)
            return None
        if self._on_criado is not None:
            self._on_criado(guid)
        if len(cabem) < len(antigos):
            self._aviso(self.tr("{n} furo(s) fora do novo contorno foram removidos.").format(n=len(antigos) - len(cabem)), 5000)
        return guid

    def mouse_clicar(self, x, y, shift=False):
        if self._ativa and self._modo() == "comodo":
            self.mouse_mover(x, y, shift)
            if self._previa is None:
                self._aviso(self.tr("Clique dentro de um cômodo fechado."), 2500)
                return
        super().mouse_clicar(x, y, shift)

    def dica(self):
        if self._modo() == "comodo":
            self._aviso(self.tr("Clique dentro de um cômodo fechado para criar forro."))
        elif self._modo() == "contorno" and not self._pontos and not self._pausado:
            self._aviso(self.tr("Clique o primeiro ponto do contorno do forro."))
        else:
            super().dica()
