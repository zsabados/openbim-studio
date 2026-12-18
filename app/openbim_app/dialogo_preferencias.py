# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de Configurações (não modal): tudo vale na hora, sem OK nem Aplicar."""

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from openbim_app.atalhos import atribuir_atalho
from openbim_app.preferencias import ATALHOS_FABRICA
from openbim_app.tema import FONTE_MONO, TOKENS as T

SECAO_MOUSE = "Mouse e 3D"
SECAO_ATALHOS = "Atalhos"
SECAO_UNIDADES = "Unidades"
_ESTILO = f"""
JanelaConfiguracoes, #direita {{ background: {T['bg-canvas']}; color: {T['text-primary']}; }}
#lateral {{ background: {T['bg-subtle']}; border-right: 1px solid {T['border-frame']}; }}
QLineEdit {{ background: {T['bg-canvas']}; border: 1px solid {T['border-control']}; border-radius: 6px; padding: 5px 8px;
  color: {T['text-primary']}; }}
QListWidget {{ background: transparent; border: none; color: {T['text-primary']}; outline: none; }}
QListWidget::item {{ padding: 0 10px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {T['accent-solid']}; color: {T['text-on-accent']}; }}
#cabeca_titulo {{ background: {T['bg-canvas']}; font-weight: 600; padding: 4px 10px; border-radius: 4px; }}
#selo {{ background: {T['bg-canvas']}; color: {T['text-secondary']}; border: 1px solid {T['border-control']};
  border-radius: 4px; padding: 3px 8px; font-family: "{FONTE_MONO}", monospace; }}
#titulo_secao {{ font-size: 18px; font-weight: 600; }}
#linha {{ border: none; border-bottom: 1px solid {T['border-divider']}; }}
#desc {{ color: {T['text-secondary']}; }}
#segmentado {{ background: {T['bg-field']}; border-radius: 6px; }}
#segmentado QPushButton {{ background: transparent; border: none; border-radius: 4px; padding: 5px 14px;
  color: {T['text-secondary']}; }}
#segmentado QPushButton:checked {{ background: {T['bg-canvas']}; color: {T['text-primary']}; font-weight: 700; }}
QLabel, QCheckBox {{ color: {T['text-primary']}; }}
"""
_ASCII = Path(__file__).parent / "recursos" / "ascii-art-01.svg"


def _icone(tipo):
    """Icone simples de 16 px desenhado a mao: cinza normal, branco quando selecionado."""
    icone = QIcon()
    for cor, modo in ((T["text-secondary"], QIcon.Mode.Normal), (T["text-on-accent"], QIcon.Mode.Selected)):
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(cor), 1.4))
        if tipo == SECAO_MOUSE:
            p.drawRoundedRect(QRectF(4, 1.5, 8, 13), 4, 4)
            p.drawLine(QPointF(8, 1.5), QPointF(8, 7))
        elif tipo == SECAO_ATALHOS:
            p.drawRoundedRect(QRectF(2, 2, 12, 12), 2, 2)
            p.drawLine(QPointF(5, 5), QPointF(11, 11))
            p.drawLine(QPointF(11, 5), QPointF(5, 11))
        else:
            p.drawLine(QPointF(1.5, 8), QPointF(14.5, 8))
            for x in (1.5, 5.5, 9.5, 14.5):
                p.drawLine(QPointF(x, 4), QPointF(x, 12))
        p.end()
        icone.addPixmap(pm, modo)
    return icone


ALTURA_CABECALHO = 36  # px; reusar nas próximas janelas


class _FaixaAscii(QWidget):
    """Cabeçalho: recorte da arte ASCII do v4 (ALTURA_CABECALHO px) com o título e a pílula sobre ele."""

    def __init__(self, titulo, selo, parent=None):
        super().__init__(parent)
        self.setFixedHeight(ALTURA_CABECALHO)
        self._svg = QSvgRenderer(str(_ASCII))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        t = QLabel(titulo)
        t.setObjectName("cabeca_titulo")
        s = QLabel(selo)
        s.setObjectName("selo")
        lay.addWidget(t, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addStretch(1)
        lay.addWidget(s, 0, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, _e):
        if not self._svg.isValid():
            return
        p = QPainter(self)
        t = self._svg.defaultSize()
        esc = self.width() / t.width()
        p.setClipRect(self.rect())
        self._svg.render(p, QRectF(0, 0, self.width(), t.height() * esc))


def _segmentado(rotulos, parent):
    """Botões segmentados exclusivos (cinza claro, selecionado branco em negrito)."""
    caixa = QFrame()
    caixa.setObjectName("segmentado")
    lay = QHBoxLayout(caixa)
    lay.setContentsMargins(3, 3, 3, 3)
    lay.setSpacing(2)
    grupo, botoes = QButtonGroup(parent), []
    for r in rotulos:
        b = QPushButton(r)
        b.setCheckable(True)
        b.setAutoDefault(False)
        grupo.addButton(b)
        lay.addWidget(b)
        botoes.append(b)
    return caixa, botoes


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
        self.resize(820, 520)
        self._linhas = []  # (linha, texto minusculo, indice da pagina) para a busca

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)
        raiz.addWidget(_FaixaAscii(self.tr("Configurações"), self.tr("Vale na hora · Esc")))

        corpo = QHBoxLayout()
        corpo.setSpacing(0)
        raiz.addLayout(corpo, 1)
        self._busca = QLineEdit()
        self._busca.setPlaceholderText(self.tr("Buscar ajuste..."))
        self._busca.textChanged.connect(self._filtrar)
        self._categorias = QListWidget()
        for nome in (SECAO_MOUSE, SECAO_ATALHOS, SECAO_UNIDADES):
            self._categorias.addItem(nome)
            it = self._categorias.item(self._categorias.count() - 1)
            it.setIcon(_icone(nome))
            it.setSizeHint(QSize(0, 34))
        self._categorias.setCurrentRow(0)
        lateral = QWidget()
        lateral.setObjectName("lateral")
        lateral.setFixedWidth(228)
        lat = QVBoxLayout(lateral)
        lat.setContentsMargins(12, 12, 12, 12)
        lat.addWidget(self._busca)
        lat.addWidget(self._categorias, 1)
        corpo.addWidget(lateral)

        direita = QWidget()
        direita.setObjectName("direita")
        dir_ = QVBoxLayout(direita)
        dir_.setContentsMargins(24, 16, 24, 16)
        self._titulo_secao = QLabel(SECAO_MOUSE)
        self._titulo_secao.setObjectName("titulo_secao")
        dir_.addWidget(self._titulo_secao)
        corpo.addWidget(direita, 1)

        mouse = QWidget()
        lay = QVBoxLayout(mouse)
        lay.setContentsMargins(0, 0, 0, 0)
        caixa, (self._a, self._b) = _segmentado((self.tr("Modo A"), self.tr("Modo B")), self)
        for b in (self._a, self._b):
            b.toggled.connect(self._modo_alterado)
        lay.addWidget(self._linha(0, self.tr("Modo do mouse"), self.tr("Como o mouse controla a vista 3D."), caixa))
        self._velocidade = QDoubleSpinBox()
        self._velocidade.setDecimals(1)
        self._velocidade.setRange(0.1, 50.0)
        self._velocidade.setSingleStep(0.5)
        self._velocidade.valueChanged.connect(self.velocidade_voo_escolhida)
        lay.addWidget(self._linha(0, self.tr("Velocidade de voo"), self.tr("Velocidade da câmera no voo."), self._velocidade))
        self._tampa_corte = QCheckBox(self.tr("Preencher seção de corte (tampa)"))
        self._tampa_corte.toggled.connect(self.tampa_corte_alterada)
        lay.addWidget(self._linha(0, self.tr("Seção de corte"), self.tr("Tampa nos cortes da vista 3D."), self._tampa_corte))
        lay.addStretch(1)
        pilha = QStackedWidget()
        pilha.addWidget(mouse)
        pilha.addWidget(self._pagina_atalhos())
        pilha.addWidget(self._pagina_unidades())
        self._pilha = pilha
        self._categorias.currentRowChanged.connect(self._trocar_secao)
        self._trocar_secao(self._categorias.currentRow())
        dir_.addWidget(pilha, 1)

        self.sincronizar_preferencias(preferencias)

    def _linha(self, pagina, titulo, desc, controle):
        """Linha do v4: título e descrição à esquerda, controle à direita, divisor fino embaixo."""
        f = QFrame()
        f.setObjectName("linha")
        lay = QHBoxLayout(f)
        lay.setContentsMargins(0, 12, 0, 12)
        col = QVBoxLayout()
        t = QLabel(titulo)
        t.setStyleSheet("font-weight: 600;")
        col.addWidget(t)
        if desc:
            d = QLabel(desc)
            d.setObjectName("desc")
            col.addWidget(d)
        lay.addLayout(col, 1)
        lay.addWidget(controle)
        self._linhas.append((f, f"{titulo} {desc}".lower(), pagina))
        return f

    def _trocar_secao(self, i):
        self._pilha.setCurrentIndex(i)
        if i >= 0:
            self._titulo_secao.setText(self._categorias.item(i).text())

    def _filtrar(self, texto):
        q = texto.strip().lower()
        com_achado = set()
        for f, t, pag in self._linhas:
            ok = q in t
            f.setVisible(ok)
            if ok:
                com_achado.add(pag)
        for i in range(self._categorias.count()):
            self._categorias.item(i).setHidden(bool(q) and i not in com_achado)
        atual = self._categorias.currentRow()
        if self._categorias.item(atual).isHidden():
            livres = [i for i in range(self._categorias.count()) if not self._categorias.item(i).isHidden()]
            if livres:
                self._categorias.setCurrentRow(livres[0])

    def _pagina_atalhos(self):
        pagina = QWidget()
        lay = QVBoxLayout(pagina)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(self.tr("Atalhos de duas letras (digite o código e tecle Enter)")))
        self._atalhos, self._conflito, self._gravadores = dict(ATALHOS_FABRICA), None, {}
        miolo = QWidget()
        col = QVBoxLayout(miolo)
        col.setContentsMargins(0, 0, 0, 0)
        for comando in ATALHOS_FABRICA:
            ed = QLineEdit()
            ed.setObjectName(f"gravador_{comando}")
            ed.setFixedWidth(120)
            ed.returnPressed.connect(self._confirmar_gravador)
            self._gravadores[comando] = ed
            col.addWidget(self._linha(1, comando.replace("_", " ").capitalize(), "", ed))
        col.addStretch(1)
        rolagem = QScrollArea()
        rolagem.setWidgetResizable(True)
        rolagem.setFrameShape(QFrame.Shape.NoFrame)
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
        lay = QVBoxLayout(pagina)
        lay.setContentsMargins(0, 0, 0, 0)
        self._un_prefs = {"unidade_comprimento": None, "unidade_area": None, "unidade_volume": None}  # area e volume seguem a de comprimento por ora
        self._un_comp = QComboBox()
        self._un_comp.setObjectName("unidade_comprimento")
        self._un_comp.addItems(["mm", "cm", "m"])  # dm e km entram so quando em uso (oraculo c8b2 fixa estes tres)
        self._un_comp.currentTextChanged.connect(self._emitir_unidades)
        self._un_comp.textActivated.connect(self._emitir_unidades)  # clique no mesmo texto (IFC mm, pref vazia)
        lay.addWidget(self._linha(2, self.tr("Unidade de comprimento"), self.tr("Unidade mostrada nas medidas."), self._un_comp))
        self._un_casas, self._un_tocadas = {}, set()
        for g, rotulo in (("comprimento", self.tr("Casas de comprimento")), ("area", self.tr("Casas de área")),
                          ("volume", self.tr("Casas de volume"))):
            sp = self._un_casas[g] = QSpinBox()
            sp.setObjectName(f"casas_{g}")
            sp.setRange(0, 6)
            sp.valueChanged.connect(self._emitir_unidades)
            lay.addWidget(self._linha(2, rotulo, "", sp))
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
