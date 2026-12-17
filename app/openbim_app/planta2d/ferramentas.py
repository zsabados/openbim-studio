# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ferramenta de pontos 2D da planta (F2-V2D-A-C9, spec §7.1 e §7.3): snaps, letras E/M/I/P, Shift, texto e Esc em camadas.
Reutilizavel por parede, mover, medir, pilar, viga e piso: recebe o `desenho` (DesenhoParede/DesenhoMover) e um `despachar()`
sem argumento, que roda depois de cada clique, duplo clique e Enter. Nao conhece parede nem a janela."""
from __future__ import annotations

import math
from collections.abc import Mapping

from PySide6.QtCore import QObject, Qt

from openbim_app import unidades
from openbim_app.planta2d import leve, snaps2d

_TEXTO = frozenset("0123456789,.")
_LETRAS = {Qt.Key_E: "E", Qt.Key_M: "M", Qt.Key_I: "I", Qt.Key_P: "P"}
_MODS_TEXTO = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
_EPS = 1e-9


class _PecasDaCamada(Mapping):
    """Vista viva da camada leve (guid -> Peca): o snap le o estado atual sem copiar as pecas a cada pixel."""

    def __init__(self, camada):
        self._camada = camada

    def __getitem__(self, guid):
        p = self._camada.peca(guid)
        if p is None:
            raise KeyError(guid)
        return p

    def __iter__(self):
        return iter(self._camada.guids())

    def __len__(self):
        return len(self._camada.guids())


class FerramentaPontos2D(QObject):
    def __init__(self, ligacao, desenho, despachar, molde=None, parent=None):
        super().__init__(parent)
        self._lig = ligacao
        self.desenho = desenho
        self._despachar = despachar
        self._molde = molde  # callable -> Geo do molde (contorno do fantasma), ou None
        self.snaps = snaps2d.SnapsPlanta(_PecasDaCamada(ligacao.camada))
        self._ativa = True
        self._mundo = None
        self._snap = None
        self._bloqueado = False

    def ativa(self) -> bool:
        return self._ativa

    def espera_ponto(self) -> bool:
        return self._ativa

    def tecla_snap(self, letra) -> bool:
        if not self._ativa:
            return False
        return self.snaps.definir_letra(letra)

    def ponto_cursor(self):
        return self._mundo

    def cartao_info(self):
        if (f := self.desenho.fantasma()) is None:
            return ("", False)
        if self.desenho.texto_invalido:
            return (self.desenho.texto_digitado or self.desenho.texto_angulo, True)
        ang = math.degrees(math.atan2(f[1][1] - f[0][1], f[1][0] - f[0][0])) % 360.0
        return (self.tr("{d} · {a}°").format(d=unidades.formatar(f[2], self.desenho.simbolo), a=format(round(ang, 1), "g")), False)

    def indicador(self):
        if self._snap is not None:
            return (self._snap.tipo, tuple(float(v) for v in self._snap.ponto[:2]))
        return ("bloqueado", self._mundo) if self._bloqueado and self._mundo is not None else None

    def comandos(self):
        """Linhas do fantasma em metros locais, para a vista desenhar: [(tipo, [(x0, y0, x1, y1), ...])]."""
        if (f := self.desenho.fantasma()) is None:
            return []
        a, b = (float(f[0][0]), float(f[0][1])), (float(f[1][0]), float(f[1][1]))
        return [("fantasma", [*self._contorno(a, b), (*a, *b), *self._seta(a, b)])]

    def _contorno(self, a, b):
        m = self._molde() if self._molde is not None else None
        if m is None or math.hypot(b[0] - a[0], b[1] - a[1]) < _EPS:
            return []
        return [tuple(float(v) for v in lado) for lado in leve.retangulo_parede(a, b, m.espessura, m.linha)]

    @staticmethod
    def _seta(a, b):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L < _EPS:
            return []
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        n = (-u[1], u[0])
        c, k = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), min(0.3, L / 4)
        ponta = (c[0] - u[0] * k, c[1] - u[1] * k)
        return [(*c, ponta[0] + n[0] * k / 2, ponta[1] + n[1] * k / 2),
                (*c, ponta[0] - n[0] * k / 2, ponta[1] - n[1] * k / 2)]

    # --- entrada de mouse (a vista repassa em metros locais) ---
    def mouse_mover(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift)
        self._snap = r.snap
        self.desenho.ortogonal(bool(shift))
        self.desenho.mover(self._plano(r.ponto if r.ponto is not None else self._mundo))
        self._lig.widget.update()

    def mouse_clicar(self, x, y, shift=False) -> None:
        if not self._ativa:
            return
        r = self._resolver(x, y, shift)
        if r.bloqueado:
            self._snap = None
            self._avisar()
            self._lig.widget.update()
            return
        self._snap = r.snap
        self.desenho.ortogonal(bool(shift))
        self.desenho.mover(self._plano(r.ponto))
        self.desenho.clicar(self._plano(r.ponto))
        self.snaps.clique(r)
        self._despachar()
        self._lig.widget.update()

    def mouse_duplo(self, x, y, shift=False) -> None:
        if self._ativa:
            self.encerrar_cadeia()

    def encerrar_cadeia(self) -> None:
        self.desenho._inicio = None
        self.desenho.limpar_textos()
        self._snap = None
        self._lig.widget.update()

    def tecla(self, tecla, texto="", mods=Qt.KeyboardModifier.NoModifier) -> bool:
        if not self._ativa:
            return False
        if tecla == Qt.Key_Escape:
            self._esc()
            return True
        if tecla in _LETRAS and not mods & _MODS_TEXTO:
            self.tecla_snap(_LETRAS[tecla])
            self._lig.widget.update()
            return True
        if tecla in (Qt.Key_Return, Qt.Key_Enter):
            if not getattr(self.desenho, "texto_invalido", False):  # texto invalido: Enter nao fecha nem estoura
                self.desenho.enter()
                self._despachar()
            self._lig.widget.update()
            return True
        if tecla in (Qt.Key_Tab, Qt.Key_Backtab):
            self.desenho.tab()
            self._lig.widget.update()
            return True
        if self.desenho._inicio is None or mods & _MODS_TEXTO:
            return False
        permitido = _TEXTO | {"-"} if self.desenho.campo == "angulo" else _TEXTO
        if tecla == Qt.Key_Backspace or (texto and all(c in permitido for c in texto)):
            self.desenho.digitar("\b" if tecla == Qt.Key_Backspace else texto)
            self._lig.widget.update()
            return True
        return False

    def _esc(self) -> None:
        if self.snaps.letra:
            self.snaps.limpar_letra()
        elif self.desenho.esc() == "sair":
            self.parar()
            return
        self._snap, self._bloqueado = None, False
        self._lig.widget.update()

    def parar(self) -> None:
        if not self._ativa:
            return
        self._ativa, self._snap, self._bloqueado = False, None, False
        self.snaps.limpar_letra()
        self._lig.definir_ferramenta(None)
        self._aviso()
        if (v := getattr(self._lig, "_v", None)) is not None:
            v.ferramenta_mudou.emit("selecionar")
        self._lig.widget.update()

    # --- ponto e avisos ---
    def _plano(self, p):
        return (float(p[0]), float(p[1]), float(self.desenho.cota))

    def _resolver(self, x, y, shift):
        self._mundo = (float(x), float(y))
        ini = self.desenho._inicio
        self.snaps.ocultos = set(self._lig.widget.escondidos())
        r = self.snaps.resolver(self._mundo, self._lig.widget.metros_por_px(),
                                inicio=None if ini is None else (float(ini[0]), float(ini[1])), shift=bool(shift))
        self._bloqueado = bool(r.bloqueado)
        return r

    def _aviso(self, texto="", ms=0) -> None:
        v = getattr(self._lig, "_v", None)
        if v is not None:
            v.aviso_estado.emit(texto, ms)

    def _avisar(self) -> None:
        self._aviso(self.tr("Sem {l} por perto.").format(l=self.snaps.letra or ""), 3000)

    def dica(self) -> None:
        self._aviso(self.tr("Clique o fim") if self.desenho._inicio is not None else self.tr("Clique o início"))
