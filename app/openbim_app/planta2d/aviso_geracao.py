# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-AJ-AVISO: faixa no topo da planta/corte enquanto o desenho ainda esta sendo gerado (design v4, tela 09)."""
import re
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar

from openbim_app.tema import TOKENS

ATRASO_S = 0.5  # geracao mais curta que isto nao mostra nada
FOLGA_S = 0.25  # intervalo entre uma etapa e a proxima: nao esconde nem zera o tempo
_PASSO = re.compile(r"peça (\d+)/(\d+)")  # andamento real das pecas pesadas (desenho/refino.py)


class AvisoGeracao(QFrame):
    """Le o estado da ligacao (gerando(), falha) num relogio; nao pega clique."""

    def __init__(self, lig):
        super().__init__()  # so vira filho do desenho na primeira vez que aparece: a aba recem-aberta fica vazia
        self._lig, self._inicio, self._ocioso, self._passo, self._andando = lig, None, None, None, False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setObjectName("aviso_geracao")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 7, 14, 7)
        layout.setSpacing(12)
        self.rotulo = QLabel()
        self.barra = QProgressBar()
        self.barra.setTextVisible(False)
        self.barra.setFixedSize(136, 4)
        layout.addWidget(self.rotulo)
        layout.addWidget(self.barra)
        progresso = getattr(lig._ger, "progresso", None)
        if progresso is not None:
            progresso.connect(self._ao_progresso)
        self._relogio = QTimer(self)
        self._relogio.timeout.connect(lambda: self.atualizar(time.monotonic()))
        self._relogio.start(100)

    def texto(self) -> str:
        return self.rotulo.text()

    def _ao_progresso(self, chave, msg) -> None:
        if chave == self._lig._chave and (m := _PASSO.search(msg)):
            self._passo = (chave, int(m[1]), int(m[2]))

    def atualizar(self, agora: float) -> None:
        lig = self._lig
        if not lig.aberta():
            self._relogio.stop()
            self.deleteLater()  # sem dono se nunca apareceu: seguraria a ligacao inteira
            return
        if lig.gerando():
            self._ocioso = None
            if not self._andando and lig.so_agendado():  # a espera antes do pedido nao conta como geracao
                self._inicio = None
                return
            if self._inicio is None:
                self._inicio, self._passo = agora, None
            if agora - self._inicio >= ATRASO_S:
                self._mostrar_andamento(int(agora - self._inicio))
            return
        if self._ocioso is None:
            self._ocioso = agora
        if agora - self._ocioso >= FOLGA_S:
            self._inicio = None
        if self._inicio is not None and lig.falha is None:
            return
        self._andando = False
        if lig.falha is None:
            self.hide()
            return
        planta = not lig.widget.corte
        textos = {
            "erro": self.tr("Não foi possível gerar a planta completa. Podem faltar peças neste desenho.") if planta
            else self.tr("Não foi possível gerar o corte. O desenho pode estar incompleto."),
            "cancelada": self.tr("Geração cancelada. O desenho pode estar incompleto."),
            "incompleta": self.tr("A planta ficou incompleta. Algumas peças podem faltar."),
        }
        self._mostrar(textos[lig.falha], falhou=True)

    def _mostrar_andamento(self, segundos: int) -> None:
        texto = self.tr("Gerando o corte…") if self._lig.widget.corte else self.tr("Gerando a planta completa…")
        self._andando = True
        if self._passo is None or self._passo[0] != self._lig._chave:  # pedido trocado: nao herda o andamento
            self.barra.setRange(0, 0)
        else:
            _, n, total = self._passo
            self.barra.setRange(0, total)
            self.barra.setValue(n)
            texto += " " + self.tr("peças pesadas: {n} de {t}").format(n=n, t=total)
        self._mostrar(texto + " " + self.tr("({s} s)").format(s=segundos), falhou=False)

    def _mostrar(self, texto: str, *, falhou: bool) -> None:
        if falhou:
            folha = (
                f"QFrame#aviso_geracao {{ background: {TOKENS['danger-bg']}; border: 1px solid {TOKENS['danger']}; border-radius: 8px; }}"
                f" QLabel {{ color: {TOKENS['danger']}; font-size: 12px; font-weight: 500; background: transparent; border: none; }}"
            )
        else:
            folha = (
                f"QFrame#aviso_geracao {{ background: {TOKENS['bg-canvas']}; border: 1px solid {TOKENS['border-control']}; border-radius: 8px; }}"
                f" QLabel {{ color: #1A1A1A; font-size: 12px; background: transparent; border: none; }}"
                f" QProgressBar {{ background: {TOKENS['border-divider']}; border: none; border-radius: 2px; }}"
                f" QProgressBar::chunk {{ background: {TOKENS['accent-solid']}; border-radius: 2px; }}"
            )
        if folha != self.styleSheet():
            self.setStyleSheet(folha)
        if self.parentWidget() is None:
            self.setParent(self._lig.widget)
        self.rotulo.setText(texto)
        self.barra.setVisible(not falhou)
        self.adjustSize()
        self.move(max(0, (self.parentWidget().width() - self.width()) // 2), 8)
        self.show()
        self.raise_()
