# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra de estado do estudio: unidade, dica/aviso, eco de atalho, modo voo e FPS (medidor puro em `calcular_fps`)."""
from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QLabel, QStatusBar


def calcular_fps(timestamps_ms, agora_ms: float, janela_ms: float = 1000.0) -> int | None:
    """Quadros por segundo nas marcas dos ultimos `janela_ms`; None sem 2 marcas ou com intervalo <= 0."""
    recentes = [t for t in timestamps_ms if agora_ms - t <= janela_ms]
    if len(recentes) < 2:
        return None
    span = recentes[-1] - recentes[0]
    return None if span <= 0 else round((len(recentes) - 1) * 1000.0 / span)


def formatar_fps(fps: int | None) -> str:
    return "FPS -" if fps is None else f"FPS {fps}"


class BarraEstadoStudio(QObject):
    def __init__(self, barra: QStatusBar, parent=None):
        super().__init__(parent)
        mono = QFont("JetBrains Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)  # fallback monoespacado
        self._dica_lbl = QLabel()
        self._medida = QLabel()
        self._unidade = QLabel("Unidade: m")
        self._fps = QLabel(formatar_fps(None))
        self._voo = QLabel()
        self._eco = QLabel()
        for rot in (self._medida, self._fps, self._eco):
            rot.setFont(mono)
        for rot in (self._dica_lbl, self._medida, self._eco, self._voo, self._fps, self._unidade):
            barra.addPermanentWidget(rot)
        self._medida.hide()
        self._voo.hide()
        self._eco.hide()
        self._dica_lbl.hide()
        self._barra = barra
        # aviso = mensagem temporaria da propria barra (expira sozinha); peso 600, cor escura, sem fundo
        barra.setStyleSheet("QStatusBar { font-weight: 600; color: #1E1E1E; background: transparent; }"
                            " QStatusBar QLabel { font-weight: 400; }")

    def definir_dica(self, texto: str) -> None:
        self._dica_lbl.setText(texto)
        self._dica_lbl.setVisible(bool(texto))

    def mostrar_aviso(self, texto: str, duracao_ms: int = 4000) -> None:
        self._barra.showMessage(texto, duracao_ms)

    def definir_eco(self, texto: str) -> None:
        self._eco.setText(texto)
        self._eco.setVisible(bool(texto))

    def definir_voo(self, ativo: bool, velocidade_m_s: float | None = None) -> None:
        v = "" if velocidade_m_s is None else f" {velocidade_m_s:.1f}".replace(".", ",") + " m/s"
        self._voo.setText(f"Voar{v}" if ativo else "")
        self._voo.setVisible(ativo)

    def atualizar_fps(self, marcas_ms, agora_ms: float) -> None:
        self._fps.setText(formatar_fps(calcular_fps(marcas_ms, agora_ms)))

    def definir_unidade(self, unidade: str) -> None:
        self._unidade.setText(f"Unidade: {unidade}")

    def definir_medida(self, texto: str) -> None:
        self._medida.setText(texto)
        self._medida.setVisible(bool(texto))
