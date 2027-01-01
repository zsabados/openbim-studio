# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S11-C6b: barra de opções de Linha (tipo) e Área (preenchimento e contorno); guarda a escolha da sessão."""
from PySide6.QtCore import QT_TRANSLATE_NOOP, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from openbim_app import opcoes_v4

_C = "BarraOpcoesDesenho2D"
TIPOS = (("fina", QT_TRANSLATE_NOOP(_C, "Fina")), ("media", QT_TRANSLATE_NOOP(_C, "Média")),
         ("grossa", QT_TRANSLATE_NOOP(_C, "Grossa")), ("tracejada", QT_TRANSLATE_NOOP(_C, "Tracejada")))
CONTORNOS = (("sem", QT_TRANSLATE_NOOP(_C, "Sem")), *TIPOS)
PREENCHIMENTOS = (("solido", QT_TRANSLATE_NOOP(_C, "Sólido")), ("linhas_45", QT_TRANSLATE_NOOP(_C, "45 graus")),
                  ("alvenaria", QT_TRANSLATE_NOOP(_C, "Alvenaria")), ("concreto", QT_TRANSLATE_NOOP(_C, "Concreto")),
                  ("madeira", QT_TRANSLATE_NOOP(_C, "Madeira")), ("isolante", QT_TRANSLATE_NOOP(_C, "Isolante")),
                  ("solo", QT_TRANSLATE_NOOP(_C, "Solo")), ("mascara", QT_TRANSLATE_NOOP(_C, "Máscara branca")))


class BarraOpcoesDesenho2D(QWidget):
    """`tipo()` é o tipo da linha ou o preenchimento da área, como a ferramenta espera."""

    mudou = Signal(str)  # nome do combo escolhido

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName(_C)
        self._classe, self._simbolo = "linha", "m"
        self._contorno_mascara = "sem"  # a máscara tem a própria escolha: não deixa "sem" nas outras áreas
        self._contorno_area = "fina"
        lay = QHBoxLayout(self)
        self._pares = {}
        for nome, rotulo, itens in (("tipo", self.tr("Tipo de linha"), TIPOS),
                                    ("preenchimento", self.tr("Preenchimento"), PREENCHIMENTOS),
                                    ("contorno", self.tr("Contorno"), CONTORNOS)):
            etiqueta, combo = QLabel(rotulo), QComboBox()
            combo.setObjectName(nome)
            combo.setAccessibleName(rotulo)
            for chave, texto in itens:
                combo.addItem(self.tr(texto), chave)
            lay.addWidget(etiqueta)
            lay.addWidget(combo)
            combo.activated.connect(lambda _=0, n=nome: self._escolheu(n))
            self._pares[nome] = etiqueta, combo
        self._pilula = opcoes_v4.estilo_barra_opcoes(self, "ld", self.tr("Linha"))
        self.definir_classe("linha")

    def _combo(self, nome) -> QComboBox:
        return self._pares[nome][1]

    def definir_classe(self, classe: str) -> None:
        self._classe = classe
        eh_linha = classe == "linha"
        self._pilula.definir("ld" if eh_linha else "ha", self.tr("Linha") if eh_linha else self.tr("Área"))
        for nome, par in self._pares.items():
            for w in par:
                w.setVisible((nome == "tipo") == eh_linha)
        self._mostrar_contorno()

    def _mostrar_contorno(self) -> None:
        combo = self._combo("contorno")
        combo.setCurrentIndex(combo.findData(self.contorno()))

    def escolher(self, nome: str, chave: str) -> None:
        combo = self._combo(nome)
        combo.setCurrentIndex(combo.findData(chave))
        self._escolheu(nome)

    def _escolheu(self, nome: str) -> None:
        if nome == "contorno":
            mascara = self._combo("preenchimento").currentData() == "mascara"
            setattr(self, "_contorno_mascara" if mascara else "_contorno_area", self._combo(nome).currentData())
        elif nome == "preenchimento":
            self._mostrar_contorno()
        self.mudou.emit(nome)

    def mostrar(self, classe: str, desenhos) -> None:
        """Valores dos desenhos marcados (desenho2d_estilo.Desenho); combo vazio onde diferem."""
        self.definir_classe(classe)
        chaves = {"tipo": {d.tipo for d in desenhos}, "contorno": {d.tipo for d in desenhos},
                  "preenchimento": {"linhas_45" if d.preenchimento == "45" else d.preenchimento for d in desenhos}}
        for nome, valores in chaves.items():
            combo = self._combo(nome)
            combo.setCurrentIndex(combo.findData(valores.pop()) if len(valores) == 1 else -1)

    def valor(self, nome: str) -> str:
        return self._combo(nome).currentData()

    def tipo(self) -> str:
        return self._combo("tipo" if self._classe == "linha" else "preenchimento").currentData()

    def contorno(self) -> str:
        mascara = self._combo("preenchimento").currentData() == "mascara"
        return self._contorno_mascara if mascara else self._contorno_area
