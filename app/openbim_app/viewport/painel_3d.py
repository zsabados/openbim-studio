# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel da viewport 3D: motor `obimcore.Cena` com tela gráfica, ou reserva `CuboViewport` (Qt RHI)."""
from __future__ import annotations

import importlib
import sys

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QVBoxLayout, QWidget

from openbim_app import registro

from .viewport_qrhi.adaptador import AdaptadorCarga
from .viewport_qrhi.cubo_rhi import CuboViewport


def _carregar_obimcore():
    """Módulo nativo, ou None se não estiver instalado."""
    try:
        return importlib.import_module("obimcore")
    except ImportError:
        return None


def _nome_plataforma() -> str:
    return QGuiApplication.platformName()


class _Alvo(QObject):
    """Alvo do AdaptadorCarga: repassa ao painel (que sabe qual motor usar) e repete `contexto_perdido`."""

    contexto_perdido = Signal()

    def __init__(self, painel):
        super().__init__(painel)
        self._p = painel

    def limpar(self): self._p.limpar()  # noqa: E704
    def adicionar_lote(self, lote): self._p.adicionar_lote(lote)  # noqa: E704
    def enquadrar(self): self._p.enquadrar()  # noqa: E704


class PainelViewport3D(QWidget):
    carga_progresso = Signal(int, int)
    carga_terminou = Signal(object)
    carga_erro = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(32, 32)  # sem isso o QRhiWidget dá minimumSizeHint 0x0
        self._aberto = True
        self._resumo = ""
        self._cena = None
        self._cubo = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # Cena cria QOffscreenSurface no construtor: em offscreen/minimal nem olhar o obimcore.
        if _nome_plataforma() not in ("offscreen", "minimal"):
            conteiner = None
            try:
                import shiboken6
                mod = _carregar_obimcore()
                cena = mod.Cena(gl=(sys.platform != "win32"))
                conteiner = shiboken6.wrapInstance(cena.viewport_ptr(), QWidget)
                layout.addWidget(conteiner)
                cena.iniciar()
                self._cena = cena
            except Exception as exc:  # sem módulo ou sem placa: reserva silenciosa, sem diálogo
                self._cena = None
                if conteiner is not None:
                    layout.removeWidget(conteiner)
                    conteiner.hide()
                    conteiner.deleteLater()
                    registro.log.warning("obimcore indisponível, usando a reserva: %s", exc)
        if self._cena is None:
            self._cubo = CuboViewport(self, girar=False)
            layout.addWidget(self._cubo)
        self._alvo = _Alvo(self)
        if self._cubo is not None:
            self._cubo.contexto_perdido.connect(self._contexto_perdido)
        self._adaptador = AdaptadorCarga(self._alvo, parent=self)
        self._adaptador.progresso.connect(self.carga_progresso)
        self._adaptador.terminou.connect(self.carga_terminou)
        self._adaptador.erro.connect(self.carga_erro)

    def _contexto_perdido(self):
        if self._aberto:
            self._alvo.contexto_perdido.emit()

    def motor_ativo(self) -> str:
        return "obimcore" if self._cena is not None else "qrhi"

    def abrir_ifc(self, caminho, resumo: str = "") -> None:
        if not self._aberto:
            return
        self._resumo = resumo
        self._adaptador.abrir(caminho)

    def resumo_texto(self) -> str:
        return self._resumo

    def _motor(self):
        return self._cena if self._cena is not None else self._cubo

    def adicionar_lote(self, lote) -> None:
        self._motor().adicionar_lote(lote)

    def limpar(self) -> None:
        self._motor().limpar()

    def enquadrar(self) -> None:
        self._motor().enquadrar()

    def estatisticas(self) -> dict:
        s = dict(self._motor().estatisticas())
        s["bytes_memoria"] = int(s.get("bytes_copia" if self._cena is not None else "bytes_gpu", 0))
        return s

    def fechar(self) -> None:
        if not self._aberto:
            return
        self._aberto = False
        app = QGuiApplication.instance()
        if app is not None:
            try:
                app.aboutToQuit.disconnect(self._adaptador.cancelar)
            except (RuntimeError, TypeError):
                pass
        self._adaptador._ultimo = None  # anula _reabrir já enfileirado
        self._adaptador.cancelar()
        if self._cena is not None:
            self._cena.parar()
