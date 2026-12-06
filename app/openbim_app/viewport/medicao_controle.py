# SPDX-License-Identifier: AGPL-3.0-or-later
"""Controle Qt da ferramenta de medicao 3D (eventos, timers, estado e integracao)."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QMouseEvent

from openbim_app.navegacao_3d import LIMITE_ARRASTO
from openbim_app.viewport import medicao, medicao_captura

if TYPE_CHECKING:
    import numpy as np
    from openbim_app.viewport.painel_3d import PainelViewport3D

_INSTRUCOES = {
    medicao.OCIOSO: "Medir: clique o primeiro ponto",
    medicao.UM_PONTO: "Clique o segundo ponto (Shift trava eixo, Tab troca a captura)",
    medicao.CAMINHO: "Clique o próximo ponto (Enter conclui)",
}


class ControladorMedicao(QObject):
    """Gerencia a interacao Qt da ferramenta Medir na viewport 3D."""

    def __init__(self, painel: PainelViewport3D, parent: QObject | None = None) -> None:
        super().__init__(parent or painel)
        self._painel = painel
        self._med = medicao.Medicao()
        self._cap = medicao_captura.MotorCaptura()
        self._ferramenta = "selecionar"
        self._unidade_simbolo: str | None = "m"
        self._metros_por_unidade: float | None = 1.0
        self._ultimo_mods = Qt.KeyboardModifier.NoModifier
        self._press_guardado: QMouseEvent | None = None
        self._pos_press: tuple[float, float] | None = None
        self._arrastando_nav = self._duplo_clique_ativo = False
        self._timer_hover = self._novo_timer(0)
        self._timer_cam = self._novo_timer(16)

    def _novo_timer(self, intervalo_ms: int) -> QTimer:
        t = QTimer(self)
        t.setSingleShot(True)
        t.setInterval(intervalo_ms)
        t.timeout.connect(self._reprocessar_ultimo)
        return t

    def ativo(self) -> bool:
        """Retorna True quando Medir esta ligada e a cena suporta captura."""
        return self._ferramenta == "medir" and medicao_captura.cena_suportada(self._painel._cena)

    def precisa_rastreio_mouse(self) -> bool:
        return self.ativo()

    def _limpar_interacao(self, parar_timers: bool = False) -> None:
        if parar_timers:
            self._timer_hover.stop()
            self._timer_cam.stop()
        self._cap.limpar_interacao()
        self._press_guardado = self._pos_press = None
        self._arrastando_nav = self._duplo_clique_ativo = False

    def definir_ferramenta(self, nome: str) -> None:
        """Alterna entre 'selecionar' e 'medir' sem emitir ferramenta_mudou."""
        if nome not in ("selecionar", "medir"):
            raise ValueError(f"Ferramenta invalida: {nome!r}")
        if nome == "medir":
            self._painel.navegacao.sair_voo()
            if not medicao_captura.cena_suportada(self._painel._cena):
                return
            if self._ferramenta != "medir":
                self._limpar_interacao()
                self._med = medicao.Medicao(self._med.modo)
                self._painel.medida_mudou.emit("")
            self._ferramenta = "medir"
            if (txt := _INSTRUCOES.get(self._med.estado)) is not None:
                self._painel.aviso_estado.emit(txt, 0)
        else:
            estava = self._ferramenta == "medir"
            self._ferramenta = "selecionar"
            self._limpar_interacao(parar_timers=True)
            self._med = medicao.Medicao(self._med.modo)
            if not estava:
                return
            self._painel.aviso_estado.emit("", 0)
            self._painel.medida_mudou.emit("")
        self._painel._sincronizar_mouse_tracking()
        self._painel._atualizar_linhas()

    def definir_modo(self, modo: str) -> None:
        """Define o modo ('dois_pontos' ou 'soma'), limpando a medida se mudar."""
        antes = self._med.modo
        self._med.definir_modo(modo)
        if self._med.modo != antes and self.ativo():
            self._limpar_interacao()
            self._sincronizar_ui(instrucao=True, limpar_barra=True)

    def definir_unidade(self, simbolo: str | None, metros_por_unidade: float | None) -> None:
        self._unidade_simbolo, self._metros_por_unidade = simbolo, metros_por_unidade
        if self.ativo():
            self._sincronizar_ui(atualizar_linhas=False)

    def limpar(self) -> None:
        """Limpa cache geometrico e medida em curso."""
        self._cap.limpar_cache()
        self._limpar_interacao(parar_timers=True)
        self._med = medicao.Medicao(self._med.modo)
        if self._ferramenta == "medir":
            self._painel.medida_mudou.emit("")
            self._painel._atualizar_linhas()

    def invalidar_lote(self, lote) -> None:
        self._cap.invalidar_lote(lote)

    def notificar_camera_mudou(self) -> None:
        """Agenda reprocessamento da ultima posicao apos mudanca de camera."""
        if self.ativo() and self._cap.marcar_camera_suja():
            self._timer_cam.start()

    def fechar(self) -> None:
        self._limpar_interacao(parar_timers=True)

    def _p0_atual(self) -> tuple[float, float, float] | None:
        return self._med.pontos[-1] if self._med.estado in (medicao.UM_PONTO, medicao.CAMINHO) else None

    def _sincronizar_ui(
        self, limpar_trava: bool = False, instrucao: bool = False, limpar_barra: bool = False, atualizar_linhas: bool = True
    ) -> None:
        if limpar_trava:
            self._cap.limpar_trava()
        if instrucao and (txt := _INSTRUCOES.get(self._med.estado)) is not None:
            self._painel.aviso_estado.emit(txt, 0)
        if limpar_barra:
            self._painel.medida_mudou.emit("")
        else:
            previa = self._cap.ponto_em_curso if self._p0_atual() is not None else None
            res = medicao.resultado(self._med.pontos, previa, self._med.modo)
            self._painel.medida_mudou.emit(medicao.texto_barra(res, self._unidade_simbolo, self._metros_por_unidade))
        if atualizar_linhas:
            self._painel._atualizar_linhas()

    def _reprocessar_ultimo(self) -> None:
        if self.ativo() and not self._painel.navegacao.em_voo() and self._cap.ultima_pos_px is not None:
            shift = bool(self._ultimo_mods & Qt.KeyboardModifier.ShiftModifier)
            self._cap.processar_posicao(self._painel._cena, self._cap.ultima_pos_px, self._p0_atual(), shift)
            self._sincronizar_ui()

    def _executar_acao(self, pos_px: tuple[float, float], mods, duplo: bool) -> None:
        ponto = (0.0, 0.0, 0.0)
        if not duplo or self._med.estado == medicao.OCIOSO:
            self._timer_hover.stop()
            self._ultimo_mods = mods
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            if (ponto := self._cap.ponto_para_clique(self._painel._cena, pos_px, self._p0_atual(), shift)) is None:
                return self._painel.aviso_estado.emit("Sem ponto do modelo aqui.", 3000)
        if not duplo and self._med.estado == medicao.CAMINHO and len(self._med.pontos) >= medicao.MAX_SEGMENTOS:
            return self._painel.aviso_estado.emit("Limite de trechos atingido.", 3000)
        if self._med.duplo_clique(ponto) if duplo else self._med.clicar(ponto):
            self._sincronizar_ui(limpar_trava=True, instrucao=True)

    def linhas(self) -> tuple[np.ndarray, np.ndarray]:
        """Retorna segmentos (N, 2, 3) e cores (N, 3) da medida e do marcador."""
        if not self.ativo():
            return medicao_captura.linhas_vazias()
        return self._cap.linhas(self._painel._cena, self._med.pontos, self._p0_atual() is not None)

    def processar_evento(self, ev: QEvent) -> bool:
        """Processa eventos da superficie quando Medir esta ativa; retorna True se consumido."""
        if not self.ativo() or self._painel.navegacao.em_voo():
            return False
        tipo = ev.type()
        if tipo == QEvent.KeyPress:
            return self._processar_tecla(ev.key())
        if tipo == QEvent.Leave:
            self._timer_hover.stop()
            return False
        if tipo == QEvent.MouseMove:
            return self._processar_movimento(ev)
        if tipo == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self._press_guardado = QMouseEvent(
                tipo, ev.position(), ev.globalPosition(), ev.button(), ev.buttons(), ev.modifiers()
            )
            self._pos_press, self._arrastando_nav = (ev.position().x(), ev.position().y()), False
            return True
        if tipo == QEvent.MouseButtonDblClick and ev.button() == Qt.LeftButton:
            self._duplo_clique_ativo, self._press_guardado, self._arrastando_nav = True, None, False
            self._executar_acao((ev.position().x(), ev.position().y()), ev.modifiers(), duplo=True)
            return True
        if tipo == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
            era_duplo, era_arrasto, press = self._duplo_clique_ativo, self._arrastando_nav, self._press_guardado
            self._duplo_clique_ativo = self._arrastando_nav = False
            self._press_guardado = None
            if era_duplo:
                return True
            if era_arrasto or press is None:
                return False
            self._executar_acao((ev.position().x(), ev.position().y()), ev.modifiers(), duplo=False)
            return True
        return False

    def _processar_tecla(self, tecla: int) -> bool:
        if tecla == Qt.Key_Tab:
            shift = bool(self._ultimo_mods & Qt.KeyboardModifier.ShiftModifier)
            if self._cap.avancar_e_atualizar(self._painel._cena, self._p0_atual(), shift):
                self._sincronizar_ui()
            return True
        if tecla in (Qt.Key_Return, Qt.Key_Enter):
            if self._med.enter():
                self._sincronizar_ui(limpar_trava=True)
            return True
        if tecla == Qt.Key_Escape:
            if self._med.esc():
                self.definir_ferramenta("selecionar")
                self._painel.ferramenta_mudou.emit("selecionar")
            else:
                self._sincronizar_ui(limpar_trava=True, instrucao=True, limpar_barra=True)
            return True
        return False

    def _processar_movimento(self, ev: QMouseEvent) -> bool:
        x, y = ev.position().x(), ev.position().y()
        if self._press_guardado is not None:
            if not self._arrastando_nav and math.hypot(x - self._pos_press[0], y - self._pos_press[1]) > LIMITE_ARRASTO:
                self._arrastando_nav = True
                self._timer_hover.stop()
                self._painel.navegacao.processar_evento(
                    self._press_guardado, self._painel.width(), self._painel.height()
                )
                self._press_guardado = None
                return False
            return not self._arrastando_nav
        if not self._arrastando_nav and ev.buttons() == Qt.NoButton:
            self._cap.ultima_pos_px, self._ultimo_mods = (x, y), ev.modifiers()
            if not self._timer_hover.isActive():
                self._timer_hover.start()
            return True
        return False
