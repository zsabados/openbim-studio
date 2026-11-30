# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de Configurações (não modal): tudo vale na hora, sem OK nem Aplicar."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QListWidget, QRadioButton, QVBoxLayout, QWidget,
)

SECAO_MOUSE = "Mouse e 3D"
_ESTILO = """
JanelaConfiguracoes, #lateral { background: #f7f7f5; color: #222; }
QListWidget { background: #efeeea; border: none; color: #222; }
QListWidget::item { padding: 8px 12px; }
QListWidget::item:selected { background: #dcdad2; color: #111; }
#selo { background: #e3efe3; color: #245c2a; border-radius: 9px; padding: 2px 10px; }
QLabel, QRadioButton { color: #222; }
"""


class JanelaConfiguracoes(QDialog):
    modo_mouse_escolhido = Signal(str)
    velocidade_voo_escolhida = Signal(float)

    def __init__(self, preferencias, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Configurações"))
        self.setStyleSheet(_ESTILO)
        self.resize(720, 420)

        raiz = QVBoxLayout(self)
        topo = QHBoxLayout()
        titulo = QLabel(self.tr("Configurações"))
        titulo.setStyleSheet("font-size: 18px; font-weight: 600;")
        selo = QLabel(self.tr("Vale na hora"))
        selo.setObjectName("selo")
        topo.addWidget(titulo)
        topo.addStretch(1)
        topo.addWidget(selo)
        raiz.addLayout(topo)

        corpo = QHBoxLayout()
        raiz.addLayout(corpo, 1)
        self._categorias = QListWidget()
        self._categorias.addItem(SECAO_MOUSE)
        self._categorias.setCurrentRow(0)
        lateral = QWidget()
        lateral.setObjectName("lateral")
        lateral.setFixedWidth(228)
        QVBoxLayout(lateral).addWidget(self._categorias)
        corpo.addWidget(lateral)

        mouse = QWidget()
        lay = QVBoxLayout(mouse)
        lay.addWidget(QLabel(SECAO_MOUSE))
        self._a, self._b = QRadioButton(self.tr("Modo A")), QRadioButton(self.tr("Modo B"))
        grupo = QButtonGroup(self)
        for b in (self._a, self._b):
            grupo.addButton(b)
            lay.addWidget(b)
            b.toggled.connect(self._modo_alterado)
        lay.addWidget(QLabel(self.tr("Velocidade de voo")))
        self._velocidade = QDoubleSpinBox()
        self._velocidade.setDecimals(1)
        self._velocidade.setRange(0.1, 50.0)
        self._velocidade.setSingleStep(0.5)
        self._velocidade.valueChanged.connect(self.velocidade_voo_escolhida)
        lay.addWidget(self._velocidade)
        lay.addStretch(1)
        corpo.addWidget(mouse, 1)

        self.sincronizar_preferencias(preferencias)

    def selecionar_secao(self, nome):
        for i in range(self._categorias.count()):
            if self._categorias.item(i).text() == nome:
                self._categorias.setCurrentRow(i)

    def sincronizar_preferencias(self, pref):
        """Reflete as preferências nos campos sem emitir sinais."""
        for w, f in ((self._a, lambda: self._a.setChecked((pref.modo_mouse or "A") == "A")),
                     (self._b, lambda: self._b.setChecked(pref.modo_mouse == "B")),
                     (self._velocidade, lambda: self._velocidade.setValue(pref.velocidade_voo))):
            w.blockSignals(True)
            f()
            w.blockSignals(False)

    def _modo_alterado(self, marcado):
        if marcado:
            self.modo_mouse_escolhido.emit("A" if self.sender() is self._a else "B")
