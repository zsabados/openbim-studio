# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de Configurações (não modal): tudo vale na hora, sem OK nem Aplicar."""

from pathlib import Path

from PySide6.QtCore import QRectF, Signal
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QPushButton, QRadioButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from openbim_app.atalhos import atribuir_atalho
from openbim_app.preferencias import ATALHOS_FABRICA

SECAO_MOUSE = "Mouse e 3D"
SECAO_ATALHOS = "Atalhos"
SECAO_UNIDADES = "Unidades"
_ESTILO = """
JanelaConfiguracoes, #lateral { background: #FFFFFF; color: #1E1E1E; }
QListWidget { background: #FAFAFA; border: none; color: #1E1E1E; }
QListWidget::item { padding: 8px 12px; }
QListWidget::item:selected { background: #E6EFF8; color: #1E1E1E; }
#selo { background: #E8F5FF; color: #0975C7; border-radius: 9px; padding: 2px 10px; }
QLabel, QRadioButton, QCheckBox { color: #1E1E1E; }
"""
_ASCII = Path(__file__).parent / "recursos" / "ascii-art-01.svg"


class _FaixaAscii(QWidget):
    """Faixa recortada do topo da arte ASCII do v4 (largura total, 56 px)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(56)
        self._svg = QSvgRenderer(str(_ASCII))

    def paintEvent(self, _e):
        if not self._svg.isValid():
            return
        p = QPainter(self)
        t = self._svg.defaultSize()
        esc = self.width() / t.width()
        p.setClipRect(self.rect())
        self._svg.render(p, QRectF(0, 0, self.width(), t.height() * esc))


class JanelaConfiguracoes(QDialog):
    modo_mouse_escolhido = Signal(str)
    velocidade_voo_escolhida = Signal(float)
    atalhos_alterados = Signal(dict)
    tampa_corte_alterada = Signal(bool)
    unidades_alteradas = Signal(dict)

    def __init__(self, preferencias, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Configurações"))
        self.setStyleSheet(_ESTILO)
        self.resize(720, 420)

        raiz = QVBoxLayout(self)
        raiz.addWidget(_FaixaAscii())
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
        self._categorias.addItem(SECAO_ATALHOS)
        self._categorias.addItem(SECAO_UNIDADES)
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
        self._tampa_corte = QCheckBox(self.tr("Preencher seção de corte (tampa)"))
        self._tampa_corte.toggled.connect(self.tampa_corte_alterada)
        lay.addWidget(self._tampa_corte)
        lay.addStretch(1)
        pilha = QStackedWidget()
        pilha.addWidget(mouse)
        pilha.addWidget(self._pagina_atalhos())
        self._categorias.currentRowChanged.connect(pilha.setCurrentIndex)
        pilha.setCurrentIndex(self._categorias.currentRow())
        pilha.addWidget(self._pagina_unidades())
        corpo.addWidget(pilha, 1)

        self.sincronizar_preferencias(preferencias)

    def _pagina_atalhos(self):
        pagina = QWidget()
        lay = QVBoxLayout(pagina)
        lay.addWidget(QLabel(self.tr("Atalhos de duas letras (digite o código e tecle Enter)")))
        self._atalhos, self._conflito, self._gravadores = dict(ATALHOS_FABRICA), None, {}
        form = QFormLayout()
        for comando in ATALHOS_FABRICA:
            ed = QLineEdit()
            ed.setObjectName(f"gravador_{comando}")
            ed.returnPressed.connect(self._confirmar_gravador)
            self._gravadores[comando] = ed
            form.addRow(comando.replace("_", " ").capitalize(), ed)
        miolo = QWidget()
        miolo.setLayout(form)
        rolagem = QScrollArea()
        rolagem.setWidgetResizable(True)
        rolagem.setWidget(miolo)
        lay.addWidget(rolagem, 1)
        self._aviso = QLabel()
        self._aviso.setObjectName("aviso_conflito")
        self._aviso.setVisible(False)
        lay.addWidget(self._aviso)
        linha = QHBoxLayout()
        self._trocar = QPushButton(self.tr("Trocar os dois"))
        self._trocar.clicked.connect(self._trocar_os_dois)
        restaurar = QPushButton(self.tr("Restaurar padrão"))
        restaurar.clicked.connect(self._restaurar_padrao)
        for b in (self._trocar, restaurar):
            b.setAutoDefault(False)  # senao Return no gravador aciona o botao
            linha.addWidget(b)
        linha.addStretch(1)
        lay.addLayout(linha)
        return pagina

    def _pagina_unidades(self):
        pagina = QWidget()
        form = QFormLayout(pagina)
        self._un_prefs = {"unidade_comprimento": None, "unidade_area": None, "unidade_volume": None}  # area e volume seguem a de comprimento por ora
        self._un_comp = QComboBox()
        self._un_comp.setObjectName("unidade_comprimento")
        self._un_comp.addItems(["mm", "cm", "m"])  # dm e km entram so quando em uso (oraculo c8b2 fixa estes tres)
        self._un_comp.currentTextChanged.connect(self._emitir_unidades)
        self._un_comp.textActivated.connect(self._emitir_unidades)  # clique no mesmo texto (IFC mm, pref vazia)
        form.addRow(self.tr("Unidade de comprimento"), self._un_comp)
        self._un_casas, self._un_tocadas = {}, set()
        for g, rotulo in (("comprimento", self.tr("Casas de comprimento")), ("area", self.tr("Casas de área")),
                          ("volume", self.tr("Casas de volume"))):
            sp = self._un_casas[g] = QSpinBox()
            sp.setObjectName(f"casas_{g}")
            sp.setRange(0, 6)
            sp.valueChanged.connect(self._emitir_unidades)
            form.addRow(rotulo, sp)
        return pagina

    def _emitir_unidades(self, _=None):
        self._un_tocadas |= {g for g, sp in self._un_casas.items() if sp is self.sender()}
        if self.sender() is self._un_comp:
            self._un_prefs["unidade_comprimento"] = self._un_comp.currentText()
        self.unidades_alteradas.emit({
            **self._un_prefs,
            "casas": {g: sp.value() if g in self._un_tocadas else None for g, sp in self._un_casas.items()}})

    def sincronizar_unidades(self, prefs, editavel=True, escolhas=None):
        """Reflete as unidades do projeto nos campos sem emitir sinais; sem projeto ou so leitura, desligados."""
        prefs = prefs or {}
        self._un_prefs = {k: prefs.get(k) for k in ("unidade_comprimento", "unidade_area", "unidade_volume")}
        casas = prefs.get("casas") or {}
        esc = escolhas or {}
        self._un_tocadas = {g for g in self._un_casas if casas.get(g) is not None}
        for w in (self._un_comp, *self._un_casas.values()):
            w.blockSignals(True)
        atual = esc["comprimento"][0] if esc else prefs.get("unidade_comprimento") or "m"
        self._un_comp.clear()
        self._un_comp.addItems(["mm", "cm", "m"] + ([atual] if atual not in ("mm", "cm", "m") else []))
        self._un_comp.setCurrentText(atual)
        for g, sp in self._un_casas.items():
            sp.setValue(casas.get(g) if casas.get(g) is not None else esc[g][2] if esc and esc[g][2] is not None else 2)
        for w in (self._un_comp, *self._un_casas.values()):
            w.blockSignals(False)
            w.setEnabled(bool(editavel))

    def _mostrar_aviso(self, texto=""):
        self._aviso.setText(texto)
        self._aviso.setVisible(bool(texto))
        self._trocar.setEnabled(self._conflito is not None)

    def _preencher_gravadores(self):
        for c, ed in self._gravadores.items():
            ed.setText(self._atalhos.get(c, ""))

    def _confirmar_gravador(self):
        ed = self.sender()
        comando = ed.objectName().removeprefix("gravador_")
        codigo = ed.text().upper()
        try:
            novo, conflito = atribuir_atalho(self._atalhos, comando, codigo)
        except ValueError:
            ed.setText(self._atalhos[comando])
            self._conflito = None
            self._mostrar_aviso(self.tr("Use exatamente duas letras, de A a Z."))
            return
        self._conflito = (comando, codigo) if conflito else None
        if conflito:
            self._mostrar_aviso(self.tr("%1 já é usado por: %2").replace("%1", codigo).replace(
                "%2", conflito.comando_existente.replace("_", " ")))
            return
        self._mostrar_aviso()
        if novo != self._atalhos:
            self._aplicar_atalhos(novo)

    def _trocar_os_dois(self):
        if self._conflito is None:
            return
        comando, codigo = self._conflito
        self._conflito = None
        self._mostrar_aviso()
        self._aplicar_atalhos(atribuir_atalho(self._atalhos, comando, codigo, trocar_em_conflito=True)[0])

    def _restaurar_padrao(self):
        self._conflito = None
        self._mostrar_aviso()
        self._aplicar_atalhos(dict(ATALHOS_FABRICA))

    def _aplicar_atalhos(self, novo):
        self._atalhos = novo
        self._preencher_gravadores()
        self.atalhos_alterados.emit(dict(novo))

    def selecionar_secao(self, nome):
        for i in range(self._categorias.count()):
            if self._categorias.item(i).text() == nome:
                self._categorias.setCurrentRow(i)

    def sincronizar_velocidade(self, valor):
        """Atualiza o campo de velocidade sem reemitir nem atrapalhar a digitacao."""
        v = float(valor)
        if abs(self._velocidade.value() - v) > 1e-9:
            self._velocidade.blockSignals(True)
            self._velocidade.setValue(v)
            self._velocidade.blockSignals(False)

    def sincronizar_preferencias(self, pref):
        """Reflete as preferências nos campos sem emitir sinais."""
        self._atalhos, self._conflito = dict(pref.atalhos), None
        self._preencher_gravadores()
        self._mostrar_aviso()
        for w, f in ((self._a, lambda: self._a.setChecked((pref.modo_mouse or "A") == "A")),
                     (self._b, lambda: self._b.setChecked(pref.modo_mouse == "B"))):
            w.blockSignals(True)
            f()
            w.blockSignals(False)
        self.sincronizar_velocidade(pref.velocidade_voo)
        self._tampa_corte.blockSignals(True)
        self._tampa_corte.setChecked(bool(pref.tampa_corte))
        self._tampa_corte.blockSignals(False)

    def _modo_alterado(self, marcado):
        if marcado:
            self.modo_mouse_escolhido.emit("A" if self.sender() is self._a else "B")
