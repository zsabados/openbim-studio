# SPDX-License-Identifier: AGPL-3.0-or-later
"""Barra de estado do estudio: unidade, dica/aviso, eco de atalho, modo voo e FPS (medidor puro em `calcular_fps`)."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QCoreApplication, QElapsedTimer, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QStatusBar, QToolButton, QWidget

from openbim_app.icones import PASTA as _PASTA_ICONES
from openbim_app.tema import FONTE_MONO, TOKENS

ALTURA_BARRA = 26
# ordem da barra; sem icone de intersecao no pacote, "x" (cruz) e o mais proximo
_SNAPS = (("final", "snapEnd"), ("meio", "snapMid"), ("intersecao", "x"), ("perpendicular", "snapPerp"))
_TR_CONTEXTO = "BarraEstadoStudio"
_ORDEM_MODO = {"oculto": 0, "barra": 1, "etapa": 2}
_TEXTOS_FASE = {
    "abrindo": "Lendo o arquivo",
    "listando": "Listando as peças",
    "caixa": "Simplificando peças lentas",
}


@lru_cache(maxsize=None)
def _imagem_cor(codigo: str, cor: str, tamanho: int = 14) -> QImage:
    svg = (_PASTA_ICONES / f"{codigo}.svg").read_text(encoding="utf-8").replace("currentColor", cor)
    img = QImage(tamanho, tamanho, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    return img


def _icone_cor(codigo: str, cor: str, tamanho: int = 14) -> QPixmap:
    return QPixmap.fromImage(_imagem_cor(codigo, cor, tamanho))


def formatar_xy(x: float | None, y: float | None, z: float | None = None) -> str:
    if x is None or y is None:
        return "X —  Y —"
    return (f"X {x:.2f}  Y {y:.2f}" + ("" if z is None else f"  Z {z:.2f}")).replace(".", ",")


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


class _RotuloElide(QLabel):
    """QLabel que preserva `text()` completo e elide apenas na pintura quando a barra estreita."""

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().windowText().color())
        r = self.contentsRect()
        txt = QFontMetrics(self.font()).elidedText(self.text(), Qt.TextElideMode.ElideRight, max(0, r.width()))
        p.drawText(r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
        p.end()


def _separador_vertical() -> QFrame:
    sep = QFrame()
    sep.setFixedSize(1, 12)
    sep.setStyleSheet("background: #E0E0E0; border: none;")
    return sep


class BarraEstadoStudio(QObject):
    cancelar_pedido = Signal()
    sem_desenho_pedido = Signal()
    unidade_pedida = Signal()
    snap_alternado = Signal(str, bool)

    def __init__(self, barra: QStatusBar, parent=None):
        super().__init__(parent)
        mono = QFont(FONTE_MONO)
        mono.setPixelSize(11)
        mono.setStyleHint(QFont.StyleHint.Monospace)  # fallback monoespacado
        self._dica_lbl = _RotuloElide()
        self._dica_lbl.setContentsMargins(6, 0, 6, 0)
        self._dica_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # encolhe, nao empurra o resto
        self._medida = QLabel()
        self._unidade = QLabel("Unidade: m")
        self._unidade.setCursor(Qt.CursorShape.PointingHandCursor)
        self._unidade.mousePressEvent = lambda _e: self.unidade_pedida.emit()
        self._fps = QLabel(formatar_fps(None))
        self._voo = QLabel()
        self._eco = QLabel()
        self._xy = QLabel(formatar_xy(None, None))
        self._escala = QLabel("1:50")  # shortcut: escala fixa do design; sem fonte de escala da vista ainda
        self._snaps = {}
        self._snap_ativo = None
        self._projeto_aberto = True
        for tipo, cod in _SNAPS:
            btn = QToolButton()
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setAutoRaise(True)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedSize(20, 20)
            btn.setIconSize(QSize(14, 14))
            btn.setToolTip(tipo.capitalize())
            btn.setIcon(QIcon(_icone_cor(cod, TOKENS["accent-solid"])))
            btn.toggled.connect(lambda ligado, t=tipo: self._ao_alternar_snap(t, ligado))
            self._snaps[tipo] = btn

        self._progresso_box = QWidget()
        layout_prog = QHBoxLayout(self._progresso_box)
        layout_prog.setContentsMargins(0, 0, 0, 0)
        layout_prog.setSpacing(4)
        self._etapa_lbl = QLabel()
        self._etapa_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._progresso_barra = QProgressBar()
        self._progresso_barra.setTextVisible(False)
        self._progresso_barra.setFixedWidth(120)
        self._progresso_barra.setFixedHeight(6)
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

        for rot in (self._medida, self._fps, self._eco, self._xy, self._escala):
            rot.setFont(mono)
        self._grupo_dir = QWidget()
        lay_dir = QHBoxLayout(self._grupo_dir)
        lay_dir.setContentsMargins(0, 0, 8, 0)
        lay_dir.setSpacing(8)
        snaps_box = QWidget()
        lay_snaps = QHBoxLayout(snaps_box)
        lay_snaps.setContentsMargins(0, 0, 0, 0)
        lay_snaps.setSpacing(3)
        for btn in self._snaps.values():
            lay_snaps.addWidget(btn)
        lay_dir.addWidget(snaps_box)
        for rot in (self._xy, self._fps, self._escala, self._unidade):
            lay_dir.addWidget(_separador_vertical())
            lay_dir.addWidget(rot)

        barra.setSizeGripEnabled(False)
        barra.addWidget(self._dica_lbl, 1)  # instrucao a esquerda; o aviso temporario a esconde
        for rot in (
            self._progresso_box,
            self._btn_sem_desenho,
            self._eco,
            self._voo,
            self._medida,
            self._grupo_dir,
        ):
            barra.addPermanentWidget(rot)
        self._medida.hide()
        self._voo.hide()
        self._eco.hide()
        self._dica_lbl.hide()
        self._btn_sem_desenho.hide()
        self.botao_desfazer.hide()
        self._barra = barra
        self._aviso_temp = False
        barra.messageChanged.connect(lambda t: setattr(self, "_aviso_temp", self._aviso_temp and bool(t)))
        barra.messageChanged.connect(lambda t: t != self._msg_desfazer and self.botao_desfazer.hide())
        self._relogio = QElapsedTimer()
        self._timer_progresso = QTimer(self)
        self._timer_progresso.setInterval(250)
        self._timer_progresso.timeout.connect(self._reavaliar_modo)
        self._modo = "oculto"
        self._cancelavel = True
        self._aplicar_modo("oculto")
        barra.setFixedHeight(ALTURA_BARRA)
        barra.setStyleSheet(
            f"QStatusBar {{ font-size: 12px; font-weight: 400; color: {TOKENS['text-primary']};"
            f" background: {TOKENS['bg-subtle']}; border-top: 1px solid {TOKENS['border-frame']}; padding-left: 4px; }}"
            f" QStatusBar QLabel {{ font-weight: 400; color: {TOKENS['text-primary']}; background: transparent; }}"
            " QStatusBar::item { border: none; }"
            " QStatusBar QPushButton { padding: 0px 8px; min-height: 18px; max-height: 20px; }"
            " QStatusBar QToolButton { border: none; border-radius: 4px; background: transparent; padding: 0px; }"
            f" QStatusBar QToolButton:checked {{ background: {TOKENS['accent-tint']}; }}"
            " QStatusBar QToolButton:disabled { background: transparent; }"
        )

    def definir_xy(self, x: float | None, y: float | None, z: float | None = None) -> None:
        self._xy.setText(formatar_xy(x, y, z))

    def definir_escala(self, texto: str) -> None:
        self._escala.setText(texto)

    def definir_projeto_aberto(self, aberto: bool) -> None:
        self._projeto_aberto = bool(aberto)
        for tipo, btn in self._snaps.items():
            btn.setEnabled(self._projeto_aberto)
            self._atualizar_snap_btn(tipo)

    def _atualizar_snap_btn(self, tipo: str) -> None:
        btn = self._snaps[tipo]
        cod = dict(_SNAPS)[tipo]
        if not btn.isEnabled():
            btn.setStyleSheet("")
            btn.setIcon(QIcon(_icone_cor(cod, TOKENS["text-disabled"])))
            return
        cap = self._snap_ativo is not None and self._snap_ativo[0] == tipo
        forcado = bool(self._snap_ativo[1]) if cap else False
        ligado = btn.isChecked()
        if cap:
            borda = f"1px solid {TOKENS['accent-solid']}" if forcado else f"1px solid {TOKENS['border-hover']}"
            btn.setStyleSheet(f"background: {TOKENS['accent-tint']}; border: {borda}; border-radius: 4px;")
        else:
            btn.setStyleSheet("")
        btn.setIcon(QIcon(_icone_cor(cod, TOKENS["accent-solid" if (ligado or cap) else "text-muted"])))

    def _ao_alternar_snap(self, tipo: str, ligado: bool) -> None:
        self._atualizar_snap_btn(tipo)
        self.snap_alternado.emit(tipo, bool(ligado))

    def definir_snap_habilitado(self, tipo: str, ligado: bool) -> None:
        if tipo in self._snaps:
            btn = self._snaps[tipo]
            bloq = btn.blockSignals(True)
            btn.setChecked(bool(ligado))
            btn.blockSignals(bloq)
            self._atualizar_snap_btn(tipo)

    def snaps_habilitados(self) -> set[str]:
        return {t for t, btn in self._snaps.items() if btn.isChecked()}

    def definir_snap_ativo(self, tipo: str | None, forcado: bool = False) -> None:
        """Acende a captura momentanea do tipo (nao altera o estado habilitado pelo usuario). `None` apaga."""
        if tipo is not None and tipo not in self._snaps:
            tipo = None
        novo = (tipo, bool(forcado)) if tipo else None
        if novo == self._snap_ativo:
            return
        self._snap_ativo = novo
        for t, _cod in _SNAPS:
            self._atualizar_snap_btn(t)

    def definir_dica(self, texto: str) -> None:
        if texto and self._barra.currentMessage() and not self._aviso_temp:
            self._barra.clearMessage()  # mensagem fixa ("Pronto") cede lugar a instrucao; aviso temporario nao
        self._dica_lbl.setText(texto)
        self._dica_lbl.setVisible(bool(texto) and not self._barra.currentMessage())

    def mostrar_aviso(self, texto: str, duracao_ms: int = 4000) -> None:
        self._aviso_temp = True
        self._barra.showMessage(texto, duracao_ms)

    def mostrar_apagado(self, texto: str, duracao_ms: int = 8000) -> None:
        self._msg_desfazer = texto
        self._aviso_temp = True
        self._barra.showMessage(texto, duracao_ms)
        fonte = QFont(self._barra.font())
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
