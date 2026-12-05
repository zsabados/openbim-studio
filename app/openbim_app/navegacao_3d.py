# SPDX-License-Identifier: AGPL-3.0-or-later
"""Voo puro e controlador de navegacao 3D, desacoplado de widget."""
from __future__ import annotations

import dataclasses
import math
from typing import Literal, Protocol, Set

import numpy as np
from PySide6.QtCore import QEvent, QObject, Qt, Signal

from openbim_app.camera_3d import (
    ELEVACAO_MAX, EstadoCamera, _direcao, aproximar_no_ponteiro, deslocar,
    orbitar_em_pivo,
)

ModoMouse = Literal["A", "B"]
VELOCIDADE_PADRAO = 10.0
FATOR_RODA = 1.1
VELOCIDADE_MINIMA = 0.01
PX_POR_PASSO = 40.0
LIMITE_ARRASTO = 4.0
_MODS_NAVEGACAO = Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier
_SENTINELA = object()


class AlvoNavegacao3D(Protocol):
    """Alvo de navegacao com camera, pivo e selecao."""
    def estado_camera(self) -> EstadoCamera: ...
    def aplicar_camera(self, cam: EstadoCamera, *args, **kwargs) -> None: ...
    def pivo_atual(self): ...
    def selecionar_em(self, x: float, y: float, *, somar: bool = False) -> bool: ...
    def limpar_selecao(self) -> None: ...
    def enquadrar_tudo(self) -> None: ...
    def enquadrar_selecao(self) -> None: ...


def passo_voar(
    cam: EstadoCamera, frente_tras: float, dir_esq: float,
    cima_baixo_mundo: float, velocidade: float, dt_s: float,
) -> EstadoCamera:
    """Translada a camera nos eixos dela e no Z do mundo."""
    direita, _, frente = cam.eixos()
    delta = (
        frente_tras * frente + dir_esq * direita
        + cima_baixo_mundo * np.array([0.0, 0.0, 1.0])
    ) * (float(velocidade) * float(dt_s))
    alvo = np.asarray(cam.alvo, float) + delta
    return dataclasses.replace(cam, alvo=tuple(float(v) for v in alvo))


def girar_olhar_voar(
    cam: EstadoCamera, dx: float, dy: float, graus_por_px: float = 0.25
) -> EstadoCamera:
    """Gira o olhar mantendo a posicao da camera fixa."""
    posicao = cam.posicao
    az = (cam.azimute - float(dx) * graus_por_px) % 360.0
    el = float(np.clip(
        cam.elevacao + float(dy) * graus_por_px, -ELEVACAO_MAX, ELEVACAO_MAX
    ))
    alvo = posicao - cam.distancia * _direcao(az, el)
    return dataclasses.replace(
        cam, alvo=tuple(float(v) for v in alvo), azimute=az, elevacao=el
    )


class ControladorNavegacao3D(QObject):
    """Maquina de estados de Modo A, Modo B, voo e duplo clique."""

    voo_mudou = Signal(bool)
    velocidade_voo_mudou = Signal(float)
    cursor_mudou = Signal(object)
    dica_mudou = Signal(str)
    menu_pedido = Signal(float, float)

    _TECLAS = {
        Qt.Key_W: (1, 0, 0), Qt.Key_S: (-1, 0, 0),
        Qt.Key_D: (0, 1, 0), Qt.Key_A: (0, -1, 0),
        Qt.Key_E: (0, 0, 1), Qt.Key_Q: (0, 0, -1),
    }

    def __init__(self, alvo: AlvoNavegacao3D, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._alvo = alvo
        self._modo: ModoMouse = "A"
        self._velocidade = VELOCIDADE_PADRAO
        self._voo = False
        self._voo_por_direito = False
        self._teclas: Set[int] = set()
        self._botao = None
        self._mods = Qt.NoModifier
        self._ultimo = self._inicio = None
        self._arrastou = self._clicavel = self._ignorar_soltar = False
        self._cursor = self._dica = _SENTINELA

    def definir_modo(self, modo: ModoMouse) -> None:
        if modo not in ("A", "B"):
            raise ValueError("modo invalido")
        self._modo = modo

    def modo(self) -> ModoMouse:
        return self._modo

    def definir_velocidade_voo(self, v: float) -> None:
        self._velocidade = float(v)
        self.velocidade_voo_mudou.emit(self._velocidade)

    def velocidade_voo(self) -> float:
        return self._velocidade

    def em_voo(self) -> bool:
        return self._voo

    def botao_direito_pressionado(self) -> bool:
        return self._botao == Qt.RightButton

    def teclas_voo_ativas(self) -> bool:
        return bool(self._teclas)

    def avancar_voo(self, dt_s: float) -> bool:
        if not self._voo or not self._teclas:
            return False
        frente_tras = sum(self._TECLAS[k][0] for k in self._teclas)
        dir_esq = sum(self._TECLAS[k][1] for k in self._teclas)
        cima_baixo = sum(self._TECLAS[k][2] for k in self._teclas)
        cam = self._alvo.estado_camera()
        nova = passo_voar(
            cam, frente_tras, dir_esq, cima_baixo, self._velocidade, dt_s
        )
        if np.allclose(nova.alvo, cam.alvo):
            return False
        self._alvo.aplicar_camera(nova)
        return True

    def iniciar_voo_teclado(self) -> None:
        if self._voo:
            return
        self._voo = True
        self._voo_por_direito = False
        self._ultimo = None
        self.voo_mudou.emit(True)
        self._atualizar_cursor()

    def sair_voo(self) -> None:
        if not self._voo:
            return
        self._voo = False
        self._voo_por_direito = False
        self._teclas.clear()
        self.voo_mudou.emit(False)
        self._atualizar_cursor()

    def processar_evento(self, ev: QEvent, larg_px: float, alt_px: float) -> bool:
        tipo = ev.type()
        if tipo in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            return self._pressionar(ev, tipo)
        if tipo == QEvent.MouseMove:
            return self._mover(ev, larg_px, alt_px)
        if tipo == QEvent.MouseButtonRelease:
            return self._soltar(ev)
        if tipo == QEvent.Wheel:
            return self._roda(ev, larg_px, alt_px)
        if tipo in (QEvent.KeyPress, QEvent.KeyRelease):
            return self._tecla(ev, tipo)
        if tipo == QEvent.FocusOut:
            self._teclas.clear()
            self._botao = None
            self._inicio = None
            self._ultimo = None
            self._clicavel = self._arrastou = self._ignorar_soltar = False
            if self._voo_por_direito:
                self.sair_voo()
            else:
                self._atualizar_cursor()
            return True
        return False

    def _pressionar(self, ev: QEvent, tipo) -> bool:
        x, y = ev.position().x(), ev.position().y()
        self._mods = ev.modifiers()
        botao = ev.button()
        self._ultimo = (x, y)
        self._inicio = (x, y)
        self._arrastou = False
        self._clicavel = False
        if (
            tipo == QEvent.MouseButtonDblClick
            and not (self._mods & _MODS_NAVEGACAO)
            and botao in (Qt.LeftButton, Qt.MiddleButton)
        ):
            self._duplo_clique(x, y, botao)
            return True
        if self._voo and botao == Qt.LeftButton:
            self._ignorar_soltar = True
            self._botao = None
            self.sair_voo()
            return True
        self._botao = botao
        if botao == Qt.LeftButton and tipo != QEvent.MouseButtonDblClick and not (self._mods & (Qt.ShiftModifier | Qt.AltModifier)):
            self._clicavel = True
        self._atualizar_cursor()
        return True

    def _duplo_clique(self, x: float, y: float, botao) -> None:
        self._ignorar_soltar = True
        self._botao = None
        if not self._voo:
            if botao == Qt.MiddleButton:
                self._alvo.enquadrar_tudo()
            elif botao == Qt.LeftButton and self._alvo.selecionar_em(x, y):
                self._alvo.enquadrar_selecao()
        self._atualizar_cursor()

    def _mover(self, ev: QEvent, larg_px: float, alt_px: float) -> bool:
        x, y = ev.position().x(), ev.position().y()
        self._mods = ev.modifiers()
        if self._ultimo is None:
            self._ultimo = (x, y)
            return True
        dx = x - self._ultimo[0]
        dy = y - self._ultimo[1]
        self._ultimo = (x, y)
        if self._inicio is not None and math.hypot(
            x - self._inicio[0], y - self._inicio[1]
        ) > LIMITE_ARRASTO:
            self._arrastou = True
        acao = self._acao()
        if acao is not None and (dx or dy):
            self._aplicar_acao(acao, dx, dy, x, y, larg_px, alt_px)
        self._atualizar_cursor()
        return True

    def _soltar(self, ev: QEvent) -> bool:
        self._mods = ev.modifiers()
        botao = ev.button()
        x, y = ev.position().x(), ev.position().y()
        if self._ignorar_soltar:
            self._ignorar_soltar = False
            self._botao = None
            self._inicio = None
            self._clicavel = self._arrastou = False
            self._atualizar_cursor()
            return True
        era = self._botao
        self._botao = None
        if botao == Qt.RightButton and self._voo and self._voo_por_direito:
            self.sair_voo()
        elif (botao == Qt.LeftButton and era == Qt.LeftButton
              and self._clicavel and not self._arrastou):
            if self._mods & Qt.ControlModifier:
                self._alvo.selecionar_em(x, y, somar=True)  # Ctrl+clique soma/tira; fundo nao limpa
            elif not self._alvo.selecionar_em(x, y):
                self._alvo.limpar_selecao()
        elif (botao == Qt.RightButton and era == Qt.RightButton
              and not self._arrastou and not self._voo and not self._voo_por_direito):
            self.menu_pedido.emit(x, y)
        self._inicio = None
        self._clicavel = self._arrastou = False
        self._atualizar_cursor()
        return True

    def _roda(self, ev: QEvent, larg_px: float, alt_px: float) -> bool:
        passos = ev.angleDelta().y() / 120.0
        if passos == 0.0:
            return False
        if self._voo:
            novo = max(VELOCIDADE_MINIMA, self._velocidade * (FATOR_RODA ** passos))
            self._velocidade = novo
            self.velocidade_voo_mudou.emit(novo)
            return True
        x, y = ev.position().x(), ev.position().y()
        cam = self._alvo.estado_camera()
        self._alvo.aplicar_camera(
            aproximar_no_ponteiro(cam, passos, x, y, larg_px, alt_px)
        )
        return True

    def _tecla(self, ev: QEvent, tipo) -> bool:
        k = ev.key()
        if tipo == QEvent.KeyRelease:
            if k in self._teclas:
                self._teclas.discard(k)
                self._atualizar_cursor()
                return True
            return False
        if k == Qt.Key_Escape:
            if self._voo:
                self.sair_voo()
                return True
            return False
        if k not in self._TECLAS:
            return False
        if self._voo:
            self._teclas.add(k)
            self._atualizar_cursor()
            return True
        if self._botao == Qt.RightButton:
            self._voo = True
            self._voo_por_direito = True
            self._teclas.add(k)
            self.voo_mudou.emit(True)
            self._atualizar_cursor()
            return True
        return False

    def _acao(self):
        if self._voo:
            return "voar"
        if self._botao == Qt.MiddleButton:
            return "orbitar" if (self._mods & Qt.ShiftModifier) else "deslocar"
        if self._botao == Qt.RightButton:
            return "deslocar" if self._modo == "B" else None
        if self._botao == Qt.LeftButton:
            if self._modo == "B" and (self._mods & Qt.ShiftModifier):
                return "orbitar"
            if self._modo == "B" and (self._mods & Qt.ControlModifier):
                return "zoom"
        return None

    def _aplicar_acao(
        self, acao, dx: float, dy: float, x: float, y: float,
        larg_px: float, alt_px: float,
    ) -> None:
        cam = self._alvo.estado_camera()
        if acao == "voar":
            nova = girar_olhar_voar(cam, dx, dy)
        elif acao == "orbitar":
            nova = orbitar_em_pivo(cam, dx, dy, self._alvo.pivo_atual())
        elif acao == "deslocar":
            nova = deslocar(cam, dx, dy, alt_px)
        elif acao == "zoom":
            nova = aproximar_no_ponteiro(
                cam, -dy / PX_POR_PASSO, x, y, larg_px, alt_px
            )
        else:
            return
        self._alvo.aplicar_camera(nova)

    def _atualizar_cursor(self) -> None:
        acao = self._acao()
        if acao == "voar":
            cursor = Qt.CursorShape.CrossCursor
            dica = "Voar: WASD, QE e roda"
        elif acao == "orbitar":
            cursor = Qt.CursorShape.OpenHandCursor
            dica = "Orbitar"
        elif acao == "deslocar":
            cursor = Qt.CursorShape.SizeAllCursor
            dica = "Deslocar"
        elif acao == "zoom":
            cursor = Qt.CursorShape.SizeVerCursor
            dica = "Zoom"
        else:
            cursor = None
            dica = "Pronto"
        if cursor is not self._cursor:
            self._cursor = cursor
            self.cursor_mudou.emit(cursor)
        if dica != self._dica:
            self._dica = dica
            self.dica_mudou.emit(dica)
