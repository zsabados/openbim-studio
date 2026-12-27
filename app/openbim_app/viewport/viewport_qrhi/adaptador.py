# SPDX-License-Identifier: AGPL-3.0-or-later
"""Liga o `CarregadorMalhas` (thread de trabalho) ao `Viewport` (thread da interface).

Um temporizador da interface (16 ms) drena lotes em lote dentro do orçamento de 8 ms por disparo.
"""
from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

from .carregador import CarregadorMalhas, LoteMalha, ResumoCarga

INTERVALO_MS = 16
ORCAMENTO_LOTE_S = 0.008


class AdaptadorCarga(QObject):
    progresso = Signal(int, int)  # produtos feitos, total
    terminou = Signal(object)  # ResumoCarga
    erro = Signal(str)  # não foi possível iniciar a carga
    etapa = Signal(str)  # fase atual do carregador, sem repetir nem emitir None
    produtos = Signal(object)  # dict guid -> (classe, nome), uma vez antes do 1º lote
    primeiro_lote = Signal()  # emitido após entregar o 1º lote ao viewport

    def __init__(self, viewport, parent=None):
        super().__init__(parent)
        self.viewport = viewport
        self.carregador: CarregadorMalhas | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(INTERVALO_MS)
        self._timer.timeout.connect(self._passo)
        self._ultimo = None  # (caminho, opções) da última carga: o viewport perdeu o modelo, reabre sozinho
        self._ultima_etapa: str | None = None
        self._produtos_emitidos = False
        self._em_curso = False
        self.deslocamento = np.zeros(3)  # da carga em curso (1º lote); a janela corrige câmera e corte quando muda
        sinal = getattr(viewport, "contexto_perdido", None)
        if sinal is not None:  # a troca de contexto ocorre dentro do desenho: recarrega depois, fora dele
            sinal.connect(lambda: QTimer.singleShot(0, self._reabrir))
        app = QCoreApplication.instance()
        if app is not None:  # B-5: fechar o programa cancela a carga
            app.aboutToQuit.connect(self.cancelar)

    def abrir(self, caminho, **opcoes) -> None:
        """Nova carga. Se houver outra em andamento: cancela, espera terminar e limpa o viewport."""
        if not self.cancelar():  # B-4: a carga velha não terminou; não começa outra por cima
            self.erro.emit("a carga anterior ainda não terminou; tente de novo em instantes")
            return
        self._ultimo = (str(caminho), dict(opcoes))
        self.deslocamento = np.zeros(3)
        self.viewport.limpar()
        self.carregador = CarregadorMalhas(str(caminho), **opcoes)
        self._primeiro = True
        self._ultima_etapa = None
        self._produtos_emitidos = False
        self._em_curso = True
        self.carregador.iniciar()
        self._timer.start()

    def _reabrir(self) -> None:
        if self._ultimo is not None:
            self.abrir(self._ultimo[0], **self._ultimo[1])

    def em_curso(self) -> bool:
        """True enquanto há carregador ativo e o ResumoCarga ainda não saiu."""
        return self.carregador is not None and self._em_curso

    def cancelar(self) -> bool:
        """Devolve False se a thread não terminou em 5 s (o carregador velho é mantido)."""
        if self.carregador is not None:
            self._timer.stop()
            self.carregador.cancelar()
            if not self.carregador.aguardar(timeout=5.0):  # nunca mata a thread: espera o `next()` em curso
                return False
            self.carregador = None
            self._em_curso = False
        return True

    def cancelar_carga(self) -> bool:
        """Cancela a carga, limpa o viewport e zera `_ultimo` mesmo se a espera de 5 s falhar."""
        self._ultimo = None
        ok = self.cancelar()
        self.viewport.limpar()
        return ok

    def _emitir_produtos(self) -> bool:
        if self._produtos_emitidos:
            return True
        c = self.carregador
        self._produtos_emitidos = True
        fn = getattr(c, "produtos", None)
        self.produtos.emit(fn() if callable(fn) else {})
        return c is not None and self.carregador is c

    def _passo(self) -> None:
        c = self.carregador
        if c is None:
            return
        inicio = time.perf_counter()
        while self.carregador is c and self._em_curso:
            x = c.obter(timeout=0.0)
            fase = getattr(c, "fase", None)
            if fase is not None and fase != self._ultima_etapa:
                self._ultima_etapa = fase
                self.etapa.emit(fase)
                if self.carregador is not c or not self._em_curso:
                    return
            if isinstance(x, LoteMalha):
                if not self._emitir_produtos() or self.carregador is not c or not self._em_curso:
                    return
                self.viewport.adicionar_lote(x)
                if self.carregador is not c or not self._em_curso:
                    return
                if self._primeiro:
                    self._primeiro = False
                    self.deslocamento = np.array(x.deslocamento, float)
                    self.primeiro_lote.emit()
                    if self.carregador is not c or not self._em_curso:
                        return
                    self.viewport.enquadrar()
                    if self.carregador is not c or not self._em_curso:
                        return
                self.progresso.emit(x.produtos_feitos, x.produtos_total)
                if self.carregador is not c or not self._em_curso:
                    return
                if time.perf_counter() - inicio >= ORCAMENTO_LOTE_S:
                    break
            elif isinstance(x, ResumoCarga):
                self._timer.stop()
                if x.estado == "concluido" and (not self._emitir_produtos() or self.carregador is not c or not self._em_curso):
                    return
                self._em_curso = False
                self.terminou.emit(x)
                if x.estado == "concluido" and self.carregador is c:
                    self.viewport.enquadrar()
                return
            else:
                break
