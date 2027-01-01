# SPDX-License-Identifier: AGPL-3.0-or-later
"""Controle Qt da ferramenta de medicao 3D (eventos, timers, estado e integracao)."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QTimer, Qt
from PySide6.QtGui import QFont, QMouseEvent
from PySide6.QtWidgets import QLabel

from openbim_app.navegacao_3d import LIMITE_ARRASTO
from openbim_app.viewport import medicao, medicao_captura

if TYPE_CHECKING:
    from openbim_app.viewport.painel_3d import PainelViewport3D

_INSTRUCOES = {
    medicao.OCIOSO: "Medir: clique o primeiro ponto",
    medicao.UM_PONTO: "Clique o segundo ponto (Shift trava eixo, Tab troca a captura)",
    medicao.CAMINHO: "Clique o próximo ponto (Enter conclui)",
}
_NOMES_CAPTURA = {
    "vertice": "Vértice",
    "intersecao": "Interseção",
    "meio": "Meio",
    "centro": "Centro",
    "aresta": "Aresta",
    "face": "Face",
}
_FLAGS_FLUTUANTE = (
    Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput
)
_ESTILO_FLUTUANTE = (
    "QLabel { background-color: #FFFFFF; color: #1E1E1E; border: 1px solid #DCDCDC;"
    " border-radius: 4px; padding: %s; }"
)


def _criar_flutuante(painel: PainelViewport3D, fonte: QFont, padding: str) -> QLabel:
    lbl = QLabel(painel)
    lbl.setWindowFlags(_FLAGS_FLUTUANTE)
    lbl.setAttribute(Qt.WA_ShowWithoutActivating)
    lbl.setFocusPolicy(Qt.NoFocus)
    lbl.setFont(fonte)
    lbl.setStyleSheet(_ESTILO_FLUTUANTE % padding)
    lbl.hide()
    return lbl


class ControladorMedicao(QObject):
    """Gerencia a interacao Qt da ferramenta Medir na viewport 3D."""

    def __init__(self, painel: PainelViewport3D, parent: QObject | None = None) -> None:
        super().__init__(parent or painel)
        self._painel = painel
        self._med = medicao.Medicao()
        self._cap = medicao_captura.MotorCaptura()
        self._ferramenta = "selecionar"
        self._unidade_simbolo: str | None = "m"
        self._casas: int | None = None
        self._metros_por_unidade: float | None = 1.0
        self._ultimo_mods = Qt.KeyboardModifier.NoModifier
        self._press_guardado: QMouseEvent | None = None
        self._pos_press: tuple[float, float] | None = None
        self._arrastando_nav = self._duplo_clique_ativo = False
        self._timer_hover = self._novo_timer(0)
        self._timer_cam = self._novo_timer(16)
        self._texto_cartao = ""
        fonte_mono = QFont("JetBrains Mono")
        fonte_mono.setStyleHint(QFont.StyleHint.Monospace)
        fonte_mono.setPixelSize(11)
        fonte_mono.setWeight(QFont.Weight.Medium)
        fonte_sans = QFont("Inter")
        fonte_sans.setPixelSize(11)
        self.cartao = _criar_flutuante(painel, fonte_mono, "3px 6px")
        self.nome_captura = _criar_flutuante(painel, fonte_sans, "2px 5px")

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
                self._emitir_medida("")
                self.esconder_flutuantes()
            self._ferramenta = "medir"
            if (txt := _INSTRUCOES.get(self._med.estado)) is not None:
                self._painel.aviso_estado.emit(txt, 0)
        else:
            estava = self._ferramenta == "medir"
            self._ferramenta = "selecionar"
            self._limpar_interacao(parar_timers=True)
            self._med = medicao.Medicao(self._med.modo)
            self.esconder_flutuantes()
            if not estava:
                return
            self._painel.aviso_estado.emit("", 0)
            self._emitir_medida("")
        self._painel._sincronizar_mouse_tracking()
        self._painel._atualizar_linhas()

    def definir_modo(self, modo: str) -> None:
        """Define o modo ('dois_pontos' ou 'soma'), limpando a medida se mudar."""
        antes = self._med.modo
        self._med.definir_modo(modo)
        if self._med.modo != antes and self.ativo():
            self._limpar_interacao()
            self._sincronizar_ui(instrucao=True, limpar_barra=True)

    def definir_unidade(self, simbolo: str | None, metros_por_unidade: float | None, casas: int | None = None) -> None:
        casas = casas if type(casas) is int and 0 <= casas <= 6 else None
        self._unidade_simbolo, self._metros_por_unidade, self._casas = simbolo, metros_por_unidade, casas
        if self.ativo():
            self._sincronizar_ui(atualizar_linhas=False)

    def limpar(self) -> None:
        """Limpa cache geometrico e medida em curso."""
        self._cap.limpar_cache()
        self._limpar_interacao(parar_timers=True)
        self._med = medicao.Medicao(self._med.modo)
        self.esconder_flutuantes()
        if self._ferramenta == "medir":
            self._emitir_medida("")
            self._painel._atualizar_linhas()

    def invalidar_lote(self, lote) -> None:
        self._cap.invalidar_lote(lote)

    def notificar_camera_mudou(self) -> None:
        """Agenda reprocessamento da ultima posicao apos mudanca de camera."""
        if self.ativo() and (self._cap.marcar_camera_suja() or len(self._med.pontos) >= 2):
            self._timer_cam.start()

    def fechar(self) -> None:
        self._limpar_interacao(parar_timers=True)
        self.esconder_flutuantes()

    def esconder_flutuantes(self) -> None:
        """Esconde os rotulos flutuantes de medida e nome da captura."""
        for w in (self.cartao, self.nome_captura):
            if shiboken6.isValid(w):
                w.hide()

    def reposicionar_flutuantes(self) -> None:
        """Atualiza texto e posicao global do cartao de medida e do nome da captura."""
        if not self.ativo() or not self._painel.isVisible() or not getattr(self._painel, "_aberto", True) or getattr(self._painel, "_oculto_por_sobreposicao", False):
            return self.esconder_flutuantes()
        if not self._painel._superficies:
            return self.esconder_flutuantes()
        self._atualizar_cartao()
        self._atualizar_nome_captura()

    def _mostrar_flutuante(self, w: QLabel, pos: QPoint) -> None:
        w.move(pos)
        w.show()
        topo = self._painel.window()
        if w.windowHandle() is not None and topo is not None and topo.windowHandle() is not None:
            w.windowHandle().setTransientParent(topo.windowHandle())

    def _trecho_atual(self) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        if (p0 := self._p0_atual()) is not None and self._cap.ponto_em_curso is not None:
            return p0, self._cap.ponto_em_curso
        if len(self._med.pontos) >= 2:
            return self._med.pontos[-2], self._med.pontos[-1]
        return None

    def _atualizar_cartao(self) -> None:
        if not self._texto_cartao or (trecho := self._trecho_atual()) is None:
            return self.cartao.hide()
        a, b = trecho
        meio = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5, (a[2] + b[2]) * 0.5)
        proj = np.asarray(self._painel._cena.projetar(np.asarray([meio], dtype=float)), dtype=float)
        if proj.shape[0] < 1 or not (math.isfinite(proj[0, 0]) and math.isfinite(proj[0, 1])):
            return self.cartao.hide()
        self.cartao.setText(self._texto_cartao)
        self.cartao.adjustSize()
        g = self._painel._superficies[0].mapToGlobal(QPoint(round(float(proj[0, 0])), round(float(proj[0, 1]))))
        area = QRect(self._painel.mapToGlobal(QPoint(0, 0)), self._painel.size())
        x = max(area.left(), min(g.x() + 12, area.left() + area.width() - self.cartao.width()))
        y = max(area.top(), min(g.y() + 12, area.top() + area.height() - self.cartao.height()))
        self._mostrar_flutuante(self.cartao, QPoint(x, y))

    def _atualizar_nome_captura(self) -> None:
        cap = self._cap.captura_atual()
        pos = self._cap.ultima_pos_px
        if cap is None or pos is None:
            return self.nome_captura.hide()
        nome = _NOMES_CAPTURA.get(cap.tipo, cap.tipo)
        eixo = self._cap._eixo_travado
        self.nome_captura.setText(f"Eixo {'XYZ'[eixo]} · {nome}" if eixo is not None else nome)
        self.nome_captura.adjustSize()
        g = self._painel._superficies[0].mapToGlobal(QPoint(round(pos[0]), round(pos[1])))
        self._mostrar_flutuante(self.nome_captura, QPoint(g.x() + 14, g.y() + 14))

    def _emitir_medida(self, texto: str) -> None:
        self._texto_cartao = texto
        self._painel.medida_mudou.emit(texto)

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
            self._emitir_medida("")
        else:
            previa = self._cap.ponto_em_curso if self._p0_atual() is not None else None
            res = medicao.resultado(self._med.pontos, previa, self._med.modo)
            self._emitir_medida(medicao.texto_barra(res, self._unidade_simbolo, self._metros_por_unidade, self._casas))
        self.reposicionar_flutuantes()
        if atualizar_linhas:
            self._painel._atualizar_linhas()

    def _reprocessar_ultimo(self) -> None:
        if not self.ativo() or self._painel.navegacao.em_voo():
            return
        if self._cap.ultima_pos_px is not None:
            shift = bool(self._ultimo_mods & Qt.KeyboardModifier.ShiftModifier)
            self._cap.processar_posicao(self._painel._cena, self._cap.ultima_pos_px, self._p0_atual(), shift, self._painel.escondidos())
            self._sincronizar_ui()
        elif len(self._med.pontos) >= 2:
            self.reposicionar_flutuantes()

    def _executar_acao(self, pos_px: tuple[float, float], mods, duplo: bool) -> None:
        ponto = (0.0, 0.0, 0.0)
        if not duplo or self._med.estado == medicao.OCIOSO:
            self._timer_hover.stop()
            self._ultimo_mods = mods
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            if (ponto := self._cap.ponto_para_clique(self._painel._cena, pos_px, self._p0_atual(), shift, self._painel.escondidos())) is None:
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
