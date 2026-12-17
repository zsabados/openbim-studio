# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra de estado do estudio: unidade, dica/aviso, eco de atalho, modo voo e FPS (medidor puro em `calcular_fps`)."""
from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QElapsedTimer, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QStatusBar, QWidget

_TR_CONTEXTO = "BarraEstadoStudio"
_ORDEM_MODO = {"oculto": 0, "barra": 1, "etapa": 2}
_TEXTOS_FASE = {
    "abrindo": "Lendo o arquivo",
    "listando": "Listando as peças",
    "caixa": "Simplificando peças lentas",
}


def _tr_etapa(texto: str) -> str:
    return QCoreApplication.translate(_TR_CONTEXTO, texto)


def modo_progresso(decorrido_ms: int) -> str:
    """Modo visual da barra de progresso conforme o tempo decorrido em ms."""
    if decorrido_ms < 1000:
        return "oculto"
    if decorrido_ms <= 10000:
        return "barra"
    return "etapa"


def texto_etapa(
    fase: str | None,
    feitos: int,
    total: int,
    *,
    projeto_pronto: bool,
    desenho_pronto: bool,
) -> str:
    """Texto legivel da etapa atual do carregamento para a barra de estado."""
    if desenho_pronto:
        return _tr_etapa("Montando a árvore" if projeto_pronto else "Abrindo o projeto")
    if fase == "convertendo":
        return (
            _tr_etapa("Gerando o desenho: %1 de %2 peças")
            .replace("%1", str(feitos))
            .replace("%2", str(total))
        )
    if fase == "dificeis":
        return (
            _tr_etapa("Insistindo em peças difíceis: %1 de %2 peças")
            .replace("%1", str(feitos))
            .replace("%2", str(total))
        )
    if fase in _TEXTOS_FASE:
        return _tr_etapa(_TEXTOS_FASE[fase])
    return _tr_etapa("Abrindo o projeto")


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
    cancelar_pedido = Signal()
    sem_desenho_pedido = Signal()
    unidade_pedida = Signal()

    def __init__(self, barra: QStatusBar, parent=None):
        super().__init__(parent)
        mono = QFont("JetBrains Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)  # fallback monoespacado
        self._dica_lbl = QLabel()
        self._medida = QLabel()
        self._unidade = QLabel("Unidade: m")
        self._unidade.setCursor(Qt.CursorShape.PointingHandCursor)
        self._unidade.mousePressEvent = lambda _e: self.unidade_pedida.emit()
        self._fps = QLabel(formatar_fps(None))
        self._voo = QLabel()
        self._eco = QLabel()

        self._progresso_box = QWidget()
        layout_prog = QHBoxLayout(self._progresso_box)
        layout_prog.setContentsMargins(0, 0, 0, 0)
        layout_prog.setSpacing(6)
        self._etapa_lbl = QLabel()
        self._etapa_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._progresso_barra = QProgressBar()
        self._progresso_barra.setTextVisible(False)
        self._progresso_barra.setFixedWidth(120)
        self._progresso_barra.setFixedHeight(10)
        self._progresso_barra.setRange(0, 0)
        self._btn_cancelar = QPushButton(self.tr("Cancelar"))
        self._btn_cancelar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_cancelar.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._btn_cancelar.setAccessibleName(self.tr("Cancelar carregamento"))
        self._btn_cancelar.setAutoDefault(True)
        self._btn_cancelar.clicked.connect(self.cancelar_pedido.emit)
        layout_prog.addWidget(self._etapa_lbl)
        layout_prog.addWidget(self._progresso_barra)
        layout_prog.addWidget(self._btn_cancelar)

        self._btn_sem_desenho = QPushButton()
        self._btn_sem_desenho.setFlat(True)
        self._btn_sem_desenho.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sem_desenho.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._btn_sem_desenho.setAutoDefault(True)  # Enter aciona fora de diálogo
        self._btn_sem_desenho.setStyleSheet("text-decoration: underline;")
        self._btn_sem_desenho.clicked.connect(self.sem_desenho_pedido.emit)

        self.botao_desfazer = QPushButton(self.tr("Desfazer"), barra)  # filho da barra: fica logo depois do texto de Apagado
        self.botao_desfazer.setFlat(True)
        self.botao_desfazer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.botao_desfazer.clicked.connect(self.botao_desfazer.hide)
        self._msg_desfazer = ""

        for rot in (self._medida, self._fps, self._eco):
            rot.setFont(mono)
        for rot in (
            self._dica_lbl,
            self._medida,
            self._progresso_box,
            self._btn_sem_desenho,
            self._eco,
            self._voo,
            self._fps,
            self._unidade,
        ):
            barra.addPermanentWidget(rot)
        self._medida.hide()
        self._voo.hide()
        self._eco.hide()
        self._dica_lbl.hide()
        self._btn_sem_desenho.hide()
        self.botao_desfazer.hide()
        self._barra = barra
        barra.messageChanged.connect(lambda t: t != self._msg_desfazer and self.botao_desfazer.hide())
        self._relogio = QElapsedTimer()
        self._timer_progresso = QTimer(self)
        self._timer_progresso.setInterval(250)
        self._timer_progresso.timeout.connect(self._reavaliar_modo)
        self._modo = "oculto"
        self._cancelavel = True
        self._aplicar_modo("oculto")
        # aviso = mensagem temporaria da propria barra (expira sozinha); peso 600, cor escura, sem fundo
        barra.setStyleSheet("QStatusBar { font-weight: 600; color: #1E1E1E; background: transparent; }"
                            " QStatusBar QLabel { font-weight: 400; }"
                            " QStatusBar QPushButton { padding: 1px 8px; }")

    def definir_dica(self, texto: str) -> None:
        self._dica_lbl.setText(texto)
        self._dica_lbl.setVisible(bool(texto))

    def mostrar_aviso(self, texto: str, duracao_ms: int = 4000) -> None:
        self._barra.showMessage(texto, duracao_ms)

    def mostrar_apagado(self, texto: str, duracao_ms: int = 8000) -> None:
        self._msg_desfazer = texto
        self._barra.showMessage(texto, duracao_ms)
        fonte = QFont(self._barra.font())
        fonte.setWeight(QFont.Weight.DemiBold)  # a barra desenha o aviso em peso 600
        x = QFontMetrics(fonte).horizontalAdvance(texto) + 16
        self.botao_desfazer.adjustSize()
        self.botao_desfazer.move(min(x, max(0, self._barra.width() - self.botao_desfazer.width() - 4)),
                                 max(0, (self._barra.height() - self.botao_desfazer.height()) // 2))
        self.botao_desfazer.show()
        self.botao_desfazer.raise_()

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

    def definir_sem_desenho(self, n: int) -> None:
        texto = self.tr("1 peça sem desenho") if n == 1 else self.tr("%1 peças sem desenho").replace("%1", str(n))
        self._btn_sem_desenho.setText(texto)
        self._btn_sem_desenho.setAccessibleName(texto)
        self._btn_sem_desenho.setVisible(n > 0)

    def iniciar_progresso(self, cancelavel: bool = True) -> None:
        self._cancelavel = bool(cancelavel)
        self._etapa_lbl.setText("")
        self._progresso_barra.setRange(0, 0)
        self._aplicar_modo("oculto")
        self._relogio.restart()
        self._timer_progresso.start(250)

    def atualizar_progresso(self, feitos: int, total: int) -> None:
        if total <= 0:
            self._progresso_barra.setRange(0, 0)
            return
        self._progresso_barra.setRange(0, total)
        self._progresso_barra.setValue(max(0, min(feitos, total)))

    def definir_etapa(self, texto: str) -> None:
        self._etapa_lbl.setText(texto)

    def encerrar_progresso(self) -> None:
        self._timer_progresso.stop()
        self._etapa_lbl.setText("")
        self._aplicar_modo("oculto")

    def _reavaliar_modo(self) -> None:
        novo = modo_progresso(self._relogio.elapsed())
        if _ORDEM_MODO[novo] > _ORDEM_MODO[self._modo]:
            self._aplicar_modo(novo)

    def _aplicar_modo(self, modo: str) -> None:
        self._modo = modo
        vis_box = modo != "oculto"
        vis_etapa = modo == "etapa"
        self._etapa_lbl.setVisible(vis_etapa)
        self._progresso_barra.setVisible(vis_box)
        self._btn_cancelar.setVisible(vis_etapa and self._cancelavel)
        self._progresso_box.setVisible(vis_box)
