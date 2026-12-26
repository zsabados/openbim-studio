# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de Configurações (não modal): tudo vale na hora, sem OK nem Aplicar."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QRadioButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout,
    QWidget,
)

from openbim_app.atalhos import atribuir_atalho
from openbim_app.icones import icone
from openbim_app.preferencias import ATALHOS_FABRICA
from openbim_app.tema import CabecalhoAscii, FONTE_MONO, TOKENS

SECAO_MOUSE = "Mouse e 3D"
SECAO_ATALHOS = "Atalhos"
SECAO_UNIDADES = "Unidades"
_ICONES_SECAO = ("cube", "cmd", "me")


def _estilo_v4(t: dict[str, str] = TOKENS) -> str:
    return (
        f"JanelaConfiguracoes {{ background: {t['bg-canvas']}; color: {t['text-primary']}; }}\n"
        f"#pilula_titulo {{ background: rgba(255,255,255,0.95); border: 1px solid {t['border-divider']}; border-radius: 6px; }}\n"
        f"#titulo_janela {{ font-size: 13px; font-weight: 600; color: {t['text-primary']}; background: transparent; }}\n"
        f"#selo {{ background: rgba(255,255,255,0.95); color: {t['text-secondary']}; border: 1px solid {t['border-control']};"
        f" border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 500; }}\n"
        f"#lateral {{ background: {t['bg-subtle']}; border-right: 1px solid {t['border-frame']}; }}\n"
        f"QListWidget {{ background: transparent; border: none; outline: 0; color: {t['text-primary']}; }}\n"
        f"QListWidget::item {{ padding: 7px 10px; border-radius: 5px; margin-bottom: 2px; color: {t['text-primary']}; }}\n"
        f"QListWidget::item:hover {{ background: {t['bg-hover']}; }}\n"
        f"QListWidget::item:selected {{ background: {t['accent-solid']}; color: {t['text-on-accent']}; }}\n"
        f"#titulo_secao {{ font-size: 15px; font-weight: 600; color: {t['text-primary']};"
        f" padding-bottom: 8px; border-bottom: 1px solid {t['border-divider']}; }}\n"
        f"#dica_atalhos {{ color: {t['text-secondary']}; }}\n"
        f"QScrollArea {{ background: {t['bg-canvas']}; border: 1px solid {t['border-divider']}; border-radius: 6px; padding: 1px; }}\n"
        f"#miolo_atalhos {{ background: {t['bg-canvas']}; }}\n"
        f"QLineEdit {{ background: {t['bg-canvas']}; color: {t['text-primary']}; border: 1px solid {t['border-control']};"
        f" border-radius: 5px; padding: 4px 6px; font-family: '{FONTE_MONO}'; font-weight: 600; }}\n"
        f"QLineEdit:focus {{ background: {t['accent-tint']}; border: 1px solid {t['accent-solid']}; }}\n"
        f"#aviso_conflito {{ background: {t['bg-subtle']}; border: 1px dashed {t['text-muted']};"
        f" border-radius: 5px; padding: 6px 10px; color: {t['text-primary']}; }}\n"
        f"QPushButton {{ background: {t['bg-canvas']}; color: {t['text-primary']}; border: 1px solid {t['border-control']};"
        f" border-radius: 5px; padding: 4px 12px; }}\n"
        f"QPushButton:hover {{ background: {t['bg-hover']}; border-color: {t['border-hover']}; }}\n"
        f"QPushButton:disabled {{ color: {t['text-disabled']}; background: {t['bg-subtle']}; border-color: {t['border-divider']}; }}\n"
        f"QComboBox, QSpinBox, QDoubleSpinBox {{ background: {t['bg-canvas']}; color: {t['text-primary']}; }}\n"
        f"QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {t['text-disabled']}; background: {t['bg-subtle']}; }}\n"
        f"QLabel, QRadioButton, QCheckBox {{ color: {t['text-primary']}; }}\n"
    )


class JanelaConfiguracoes(QDialog):
    modo_mouse_escolhido = Signal(str)
    velocidade_voo_escolhida = Signal(float)
    atalhos_alterados = Signal(dict)
    tampa_corte_alterada = Signal(bool)
    unidades_alteradas = Signal(dict)

    def __init__(self, preferencias, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Configurações"))
        self.setStyleSheet(_estilo_v4())
        self.resize(740, 460)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)

        cabecalho = CabecalhoAscii(self, altura=48)
        topo = QHBoxLayout(cabecalho)
        topo.setContentsMargins(14, 0, 14, 0)
        pilula = QFrame(cabecalho)
        pilula.setObjectName("pilula_titulo")
        lay_p = QHBoxLayout(pilula)
        lay_p.setContentsMargins(10, 3, 10, 3)
        lay_p.setSpacing(6)
        ico_gear = QLabel(pilula)
        ico_gear.setPixmap(icone("gear", 16, "repouso").pixmap(16, 16))
        titulo = QLabel(self.tr("Configurações"), pilula)
        titulo.setObjectName("titulo_janela")
        lay_p.addWidget(ico_gear)
        lay_p.addWidget(titulo)
        selo = QLabel(self.tr("Vale na hora"), cabecalho)
        selo.setObjectName("selo")
        topo.addWidget(pilula, 0, Qt.AlignmentFlag.AlignVCenter)
        topo.addStretch(1)
        topo.addWidget(selo, 0, Qt.AlignmentFlag.AlignVCenter)
        raiz.addWidget(cabecalho)

        corpo = QHBoxLayout()
        corpo.setContentsMargins(0, 0, 0, 0)
        corpo.setSpacing(0)
        raiz.addLayout(corpo, 1)

        lateral = QFrame(self)
        lateral.setObjectName("lateral")
        lateral.setFixedWidth(228)
        lay_lat = QVBoxLayout(lateral)
        lay_lat.setContentsMargins(10, 10, 10, 10)
        self._categorias = QListWidget(lateral)
        self._categorias.setIconSize(QSize(16, 16))
        for rotulo, cod in zip((SECAO_MOUSE, SECAO_ATALHOS, SECAO_UNIDADES), _ICONES_SECAO):
            self._categorias.addItem(QListWidgetItem(icone(cod, 16, "repouso"), rotulo))
        lay_lat.addWidget(self._categorias)
        corpo.addWidget(lateral)

        pilha = QStackedWidget(self)
        pilha.addWidget(self._pagina_mouse())
        pilha.addWidget(self._pagina_atalhos())
        pilha.addWidget(self._pagina_unidades())
        self._categorias.currentRowChanged.connect(pilha.setCurrentIndex)
        self._categorias.currentRowChanged.connect(self._atualizar_icones_secao)
        self._categorias.setCurrentRow(0)
        pilha.setCurrentIndex(0)
        corpo.addWidget(pilha, 1)

        self.sincronizar_preferencias(preferencias)

    def _atualizar_icones_secao(self, row: int) -> None:
        for i, cod in enumerate(_ICONES_SECAO):
            self._categorias.item(i).setIcon(icone(cod, 16, "ativo" if i == row else "repouso"))

    def _pagina_mouse(self) -> QWidget:
        mouse = QWidget()
        lay = QVBoxLayout(mouse)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)
        titulo = QLabel(SECAO_MOUSE)
        titulo.setObjectName("titulo_secao")
        lay.addWidget(titulo)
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
        self._velocidade.setMaximumWidth(140)
        self._velocidade.valueChanged.connect(self.velocidade_voo_escolhida)
        lay.addWidget(self._velocidade)
        self._tampa_corte = QCheckBox(self.tr("Preencher seção de corte (tampa)"))
        self._tampa_corte.toggled.connect(self.tampa_corte_alterada)
        lay.addWidget(self._tampa_corte)
        lay.addStretch(1)
        return mouse

    def _pagina_atalhos(self):
        pagina = QWidget()
        lay = QVBoxLayout(pagina)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)
        titulo = QLabel(self.tr("Atalhos"))
        titulo.setObjectName("titulo_secao")
        lay.addWidget(titulo)
        dica = QLabel(self.tr("Atalhos de duas letras (digite o código e tecle Enter)"))
        dica.setObjectName("dica_atalhos")
        lay.addWidget(dica)
        self._atalhos, self._conflito, self._gravadores = dict(ATALHOS_FABRICA), None, {}
        form = QFormLayout()
        form.setContentsMargins(12, 10, 12, 10)
        form.setVerticalSpacing(8)
        form.setHorizontalSpacing(16)
        for comando in ATALHOS_FABRICA:
            ed = QLineEdit()
            ed.setObjectName(f"gravador_{comando}")
            ed.setFixedWidth(56)
            ed.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ed.returnPressed.connect(self._confirmar_gravador)
            self._gravadores[comando] = ed
            form.addRow(comando.replace("_", " ").capitalize(), ed)
        miolo = QWidget()
        miolo.setObjectName("miolo_atalhos")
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
        linha.setSpacing(8)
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
        lay = QVBoxLayout(pagina)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)
        titulo = QLabel(SECAO_UNIDADES)
        titulo.setObjectName("titulo_secao")
        lay.addWidget(titulo)
        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(16)
        self._un_prefs = {"unidade_comprimento": None, "unidade_area": None, "unidade_volume": None}  # area e volume seguem a de comprimento por ora
        self._un_comp = QComboBox()
        self._un_comp.setObjectName("unidade_comprimento")
        self._un_comp.setMaximumWidth(120)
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
            sp.setMaximumWidth(120)
            sp.valueChanged.connect(self._emitir_unidades)
            form.addRow(rotulo, sp)
        lay.addLayout(form)
        lay.addStretch(1)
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
