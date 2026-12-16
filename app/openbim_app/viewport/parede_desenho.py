# SPDX-License-Identifier: AGPL-3.0-or-later
"""Estado puro do desenho de parede (F2-S04 §4.2): cliques, fantasma, comprimento digitado. Sem Qt."""
from __future__ import annotations

import math

from openbim_app import unidades

_EPS = 1e-6
_MAX_M = 1e6  # comprimento digitado maximo: 1000 km


class DesenhoParede:
    def __init__(self, cota: float = 0.0, simbolo: str = "m", encadear: bool = True):
        unidades.metros_por(simbolo)  # falha cedo se simbolo desconhecido
        self.cota, self.simbolo, self._encadear = cota, simbolo, encadear
        self._ortogonal = False
        self._inicio = None
        self._cursor = None
        self.texto_digitado = ""
        self.texto_angulo = ""
        self.campo = "distancia"  # campo que recebe o texto: "distancia" | "angulo"
        self.paredes_pedidas: list = []

    def _plano(self, p):
        return (float(p[0]), float(p[1]), self.cota)

    def _fim(self, alvo=None):
        """Cursor (ou `alvo`), preso ao eixo mais proximo se ortogonal; None sem inicio ou ponto."""
        alvo = alvo or self._cursor
        if self._inicio is None or alvo is None:
            return None
        (x0, y0, z), (x, y, _) = self._inicio, alvo
        if self._ortogonal:
            return (x, y0, z) if abs(x - x0) >= abs(y - y0) else (x0, y, z)
        return alvo

    def _distancia(self, fim):
        return math.dist(self._inicio, fim)

    def ortogonal(self, ligado: bool):
        self._ortogonal = ligado

    def encadear(self, ligado: bool):
        self._encadear = ligado

    def mover(self, p):
        if not all(map(math.isfinite, p[:2])):
            return
        self._cursor = self._plano(p)

    def clicar(self, p):
        if not all(map(math.isfinite, p[:2])):
            return
        p = self._plano(p)
        if self._inicio is None:
            self._inicio = p
        else:
            self._fechar(self._fim(p))

    def _fechar(self, fim):
        if self._distancia(fim) < _EPS:
            return
        self.paredes_pedidas.append((self._inicio, fim))
        self._inicio = fim if self._encadear else None
        self.limpar_textos()

    def limpar_textos(self):
        self.texto_digitado = self.texto_angulo = ""
        self.campo = "distancia"

    def tab(self):
        if self._inicio is not None:
            self.campo = "angulo" if self.campo == "distancia" else "distancia"

    def fantasma(self):
        fim = self._fim()
        return None if fim is None else (self._inicio, fim, self._distancia(fim))

    @property
    def comprimento_texto(self) -> str:
        f = self.fantasma()
        return "" if f is None else unidades.formatar(f[2], self.simbolo)

    def _valor_m(self):
        """Comprimento digitado em metros; None se vazio, invalido ou <= 0."""
        try:
            v = unidades.ler_comprimento(self.texto_digitado, self.simbolo)
        except ValueError:
            return None
        m = v * unidades.metros_por(self.simbolo)
        return m if 0 < m <= _MAX_M else None  # NaN/inf/enorme falham a comparacao

    def _angulo(self):
        """Angulo digitado em graus; None se vazio ou invalido (virgula vale ponto)."""
        try:
            a = float(self.texto_angulo.replace(",", "."))
        except ValueError:
            return None
        return a if math.isfinite(a) else None

    @property
    def texto_invalido(self) -> bool:
        return (bool(self.texto_digitado) and self._valor_m() is None) or (bool(self.texto_angulo) and self._angulo() is None)

    def digitar(self, texto: str):
        if self._inicio is None:
            return
        for c in texto:
            if self.campo == "angulo":
                self.texto_angulo = self.texto_angulo[:-1] if c == "\b" else self.texto_angulo + c
            else:
                self.texto_digitado = self.texto_digitado[:-1] if c == "\b" else self.texto_digitado + c

    def _enter_angulo(self, valor, ang):
        """Enter com angulo: direcao travada; sem distancia digitada usa |projecao do cursor|."""
        u = (math.cos(math.radians(ang)), math.sin(math.radians(ang)))
        if valor is None:
            if self.texto_digitado or (fim := self._fim()) is None:
                return
            valor = abs((fim[0] - self._inicio[0]) * u[0] + (fim[1] - self._inicio[1]) * u[1])
        x0, y0, z = self._inicio
        self._fechar((x0 + valor * u[0], y0 + valor * u[1], z))

    def enter(self):
        if self.texto_invalido:
            return
        fim, valor = self._fim(), self._valor_m()
        if self.texto_angulo:
            return self._enter_angulo(valor, self._angulo())
        if fim is None or valor is None:
            return
        d = self._distancia(fim)
        if d < _EPS:
            return
        k = valor / d
        self._fechar(tuple(a + (b - a) * k for a, b in zip(self._inicio, fim)))

    def esc(self) -> str:
        if self.texto_digitado or self.texto_angulo:
            self.limpar_textos()
            return "texto"
        if self._inicio is not None:
            self._inicio = None
            self.campo = "distancia"
            return "ponto"
        return "sair"
