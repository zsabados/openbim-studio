# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ferramenta Rodapé na planta (F2-S07b C3a): por cômodo, parede por parede e dividir."""
from PySide6.QtCore import Qt

from openbim_app import pisos, regiao_piso as RP, rodapes
from openbim_app.planta2d.ferramentas import desl_xy
from openbim_app.planta2d.piso_ferramenta import FerramentaPiso2D
from openbim_app.sessao_modelo import ModeloOcupado

_ALCANCE_PX, _ALCANCE_MIN = 10.0, 0.15  # modo parede: só pega face perto do cursor (px de tela, mínimo em metros)


class FerramentaRodape2D(FerramentaPiso2D):
    """Reusa da do piso o ciclo de vida (Esc, parar, aviso); o modo "comodo" dela desliga snaps e digitação."""

    def _modo(self):
        return "comodo"

    def _face_perto(self, nivel):
        """Face da parede junto do cursor, em coordenada do modelo, ou None."""
        from shapely.geometry import Point, Polygon
        p = Point(self._mundo)
        pegadas = self._pegadas_cacheadas(nivel)
        dist, g = min(((Polygon(c).distance(p), g) for g, (c, _e) in pegadas.items()), default=(None, None))
        if g is None or dist > max(_ALCANCE_MIN, _ALCANCE_PX * self._lig.widget.metros_por_px()):
            return None
        dx, dy = desl_xy(self._lig)
        # shortcut: lê o modelo a cada movimento; guardar por face se pesar em projeto grande
        with self._sessao.ler(espera=0) as f:  # ocupado: sem prévia, não trava a tela
            return rodapes.face_da_parede(f, g, (self._mundo[0] + dx, self._mundo[1] + dy))

    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        self._mundo = self._cursor = (float(x), float(y))
        self._previa = None
        nivel = self._lig.camada.nivel
        if nivel is not None and self._dividir_guid is None:
            try:
                if self._barra.forma() == "comodo":
                    pts = RP.regiao_por_ponto(self._pegadas_cacheadas(nivel), self._mundo, "face_interna")[0]
                    self._previa = [(*a, *b) for a, b in zip(pts, (*pts[1:], pts[0]))]
                elif (face := self._face_perto(nivel)) is not None:
                    dx, dy = desl_xy(self._lig)
                    self._previa = [(face.p1[0] - dx, face.p1[1] - dy, face.p2[0] - dx, face.p2[1] - dy)]
            except (ValueError, RuntimeError):  # fora de cômodo, parede sem face livre, modelo ocupado
                pass
        self._lig.widget.update()

    def comandos(self):
        return [("fantasma", self._previa)] if self._previa else []

    def mouse_clicar(self, x, y, shift=False) -> None:
        nivel = self._lig.camada.nivel
        if not self._ativa or nivel is None:
            return
        self._mundo = (float(x), float(y))
        dx, dy = desl_xy(self._lig)
        ponto = (self._mundo[0] + dx, self._mundo[1] + dy)
        comodo = self._barra.forma() == "comodo"
        try:
            if self._dividir_guid is not None:
                criados = (rodapes.dividir(self._sessao, self._historico, self._dividir_guid, ponto),)
                self._dividir_guid = None
                self.dica()
            else:
                if comodo:
                    try:
                        with self._sessao.ler() as f:
                            faces = rodapes.faces_do_comodo(f, nivel, ponto)
                    except pisos.PisoInvalido:
                        self._aviso(self.tr("Clique dentro de um cômodo fechado."), 2500)
                        return
                else:
                    face = self._face_perto(nivel)
                    if face is None:
                        self._aviso(self.tr("Clique perto da face de uma parede."), 2500)
                        return
                    faces = (face,)
                tipo = self._barra.tipo()
                criados = rodapes.criar(self._sessao, self._historico, faces, tipo=tipo,
                                        fabrica=self._barra.fabrica() if tipo is None else None)
        except pisos.PisoInvalido as exc:
            self._aviso(str(exc), 3500)
            return
        except ModeloOcupado:
            self._aviso(self.tr("Modelo ocupado, tente novamente"), 2500)
            return
        self._cache_chave = self._previa = None
        if self._on_criado is not None:
            self._on_criado(criados)
        self._lig.widget.update()

    def iniciar_dividir(self, guid):
        self._dividir_guid = guid
        self.dica()
        self._lig.widget.update()

    def dica(self):
        self._previa = None  # a barra mudou ou o Esc: a prévia antiga não vale
        if self._dividir_guid is not None:
            self._aviso(self.tr("Clique o ponto onde dividir o rodapé."))
        elif self._barra.forma() == "comodo":
            self._aviso(self.tr("Clique dentro de um cômodo fechado para criar rodapé."))
        else:
            self._aviso(self.tr("Clique perto da face da parede para criar rodapé."))
