# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela de Configurações (não modal): tudo vale na hora, sem OK nem Aplicar."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from openbim_app.atalhos import atribuir_atalho
from openbim_app.icones import icone
from openbim_app.preferencias import ATALHOS_FABRICA
from openbim_app.tema import CabecalhoAscii, FONTE_MONO, TOKENS

SECAO_MOUSE = "Mouse e 3D"
SECAO_ATALHOS = "Atalhos"
SECAO_UNIDADES = "Unidades"
_ICONES_SECAO = ("cube", "cmd", "ct")


def _estilo_v4(t: dict[str, str] = TOKENS) -> str:
    return (
        f"JanelaConfiguracoes {{ background: {t['bg-canvas']}; color: {t['text-primary']}; border: 1px solid {t['border-control']}; }}\n"
        f"#pilula_titulo {{ background: rgba(255,255,255,0.95); border: 1px solid {t['border-divider']}; border-radius: 6px; }}\n"
        f"#titulo_janela {{ font-size: 12.5px; font-weight: 600; color: {t['text-primary']}; background: transparent; }}\n"
        f"#selo {{ background: rgba(255,255,255,0.95); color: {t['text-secondary']}; border: 1px solid {t['border-control']};"
        f" border-radius: 5px; padding: 1px 7px; font-size: 11px; font-weight: 500; }}\n"
        f"#btn_esc {{ background: rgba(255,255,255,0.95); color: {t['text-secondary']}; border: 1px solid {t['border-control']};"
        f" border-radius: 4px; padding: 2px 7px; font-family: '{FONTE_MONO}'; font-size: 10.5px; font-weight: 600; }}\n"
        f"#btn_esc:hover {{ background: {t['bg-hover']}; }}\n"
        f"#lateral {{ background: {t['bg-subtle']}; border-right: 1px solid {t['border-frame']}; }}\n"
        f"#buscar_ajuste {{ background: {t['bg-canvas']}; color: {t['text-primary']}; border: 1px solid {t['border-control']};"
        f" border-radius: 5px; padding: 4px 6px; }}\n"
        f"#buscar_ajuste:focus {{ border: 1px solid {t['accent-solid']}; }}\n"
        f"QListWidget {{ background: transparent; border: none; outline: 0; color: {t['text-primary']}; }}\n"
        f"QListWidget::item {{ padding: 7px 10px; border-radius: 5px; margin-bottom: 2px; color: {t['text-primary']}; }}\n"
        f"QListWidget::item:hover {{ background: {t['bg-hover']}; }}\n"
        f"QListWidget::item:selected {{ background: {t['accent-solid']}; color: {t['text-on-accent']}; font-weight: 500; }}\n"
        f"#titulo_secao {{ font-size: 16px; font-weight: 600; color: {t['text-primary']};"
        f" padding-bottom: 10px; border-bottom: 1px solid {t['border-divider']}; }}\n"
        f"#titulo_atalhos {{ font-size: 16px; font-weight: 600; color: {t['text-primary']}; }}\n"
        f"#cab_atalhos {{ border-bottom: 1px solid {t['border-divider']}; padding-bottom: 10px; }}\n"
        f"#pref_row, #linha_atalho {{ border-bottom: 1px solid {t['border-divider']}; }}\n"
        f"#pref_titulo {{ font-size: 13px; font-weight: 600; color: {t['text-primary']}; }}\n"
        f"#pref_desc, #dica_atalhos {{ font-size: 12px; color: {t['text-secondary']}; }}\n"
        f"#seg_group {{ background: {t['bg-field']}; border-radius: 6px; }}\n"
        f"#seg_group QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px;"
        f" padding: 4px 10px; color: {t['text-secondary']}; font-weight: 500; }}\n"
        f"#seg_group QPushButton:checked {{ background: {t['bg-canvas']}; border: 1px solid {t['border-control']};"
        f" color: {t['text-primary']}; font-weight: 600; }}\n"
        f"#cab_tabela {{ background: {t['bg-subtle']}; border-radius: 4px; }}\n"
        f"#cab_tabela QLabel {{ font-size: 11px; font-weight: 600; color: {t['text-secondary']}; }}\n"
        f"QScrollArea {{ background: {t['bg-canvas']}; border: none; }}\n"
        f"#miolo_atalhos {{ background: {t['bg-canvas']}; }}\n"
        f"#cmd_nome {{ font-weight: 500; color: {t['text-primary']}; }}\n"
        f"#miolo_atalhos QLineEdit {{ background: {t['bg-canvas']}; color: {t['text-primary']};"
        f" border: 1px solid {t['border-control']}; border-radius: 5px; padding: 3px 6px;"
        f" font-family: '{FONTE_MONO}'; font-weight: 600; }}\n"
        f"#miolo_atalhos QLineEdit:focus {{ background: {t['accent-tint']}; border: 1px solid {t['accent-solid']}; color: {t['accent-pressed']}; }}\n"
        f"#faixa_conflito {{ background: {t['bg-subtle']}; border: 1px dashed {t['text-muted']}; border-radius: 5px; }}\n"
        f"#aviso_conflito {{ color: {t['text-primary']}; background: transparent; }}\n"
        f"#btn_secundario {{ background: {t['bg-canvas']}; color: {t['text-primary']}; border: 1px solid {t['border-control']};"
        f" border-radius: 5px; padding: 4px 10px; }}\n"
        f"#btn_secundario:hover {{ background: {t['bg-hover']}; border-color: {t['border-hover']}; }}\n"
        f"#btn_primario {{ background: {t['accent-solid']}; color: {t['text-on-accent']}; border: none;"
        f" border-radius: 5px; padding: 4px 10px; font-weight: 500; }}\n"
        f"#btn_primario:hover {{ background: {t['accent-hover']}; }}\n"
        f"#btn_primario:disabled {{ background: {t['bg-field']}; color: {t['text-disabled']}; }}\n"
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
        self.resize(780, 500)
        self._linhas_busca: list[tuple[QWidget, str, int]] = []

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)
        raiz.addWidget(self._montar_cabecalho())

        corpo = QHBoxLayout()
        corpo.setContentsMargins(0, 0, 0, 0)
        corpo.setSpacing(0)
        raiz.addLayout(corpo, 1)
        corpo.addWidget(self._montar_lateral())

        self._pilha = QStackedWidget(self)
        self._pilha.addWidget(self._pagina_mouse())
        self._pilha.addWidget(self._pagina_atalhos())
        self._pilha.addWidget(self._pagina_unidades())
        self._categorias.currentRowChanged.connect(self._pilha.setCurrentIndex)
        self._categorias.currentRowChanged.connect(self._atualizar_icones_secao)
        self._categorias.setCurrentRow(0)
        self._pilha.setCurrentIndex(0)
        corpo.addWidget(self._pilha, 1)

        self.sincronizar_preferencias(preferencias)

    def _montar_cabecalho(self) -> CabecalhoAscii:
        cab = CabecalhoAscii(self, altura=36)
        topo = QHBoxLayout(cab)
        topo.setContentsMargins(14, 0, 14, 0)
        pilula = QFrame(cab)
        pilula.setObjectName("pilula_titulo")
        lay_p = QHBoxLayout(pilula)
        lay_p.setContentsMargins(8, 2, 8, 2)
        lay_p.setSpacing(6)
        ico_gear = QLabel(pilula)
        ico_gear.setPixmap(icone("gear", 14, "repouso").pixmap(14, 14))
        titulo = QLabel(self.tr("Configurações do OpenBIM Studio"), pilula)
        titulo.setObjectName("titulo_janela")
        lay_p.addWidget(ico_gear)
        lay_p.addWidget(titulo)
        selo = QLabel(self.tr("Vale na hora"), cab)
        selo.setObjectName("selo")
        esc = QPushButton(self.tr("Esc"), cab)
        esc.setObjectName("btn_esc")
        esc.setAutoDefault(False)
        esc.clicked.connect(self.reject)
        topo.addWidget(pilula, 0, Qt.AlignmentFlag.AlignVCenter)
        topo.addStretch(1)
        topo.addWidget(selo, 0, Qt.AlignmentFlag.AlignVCenter)
        topo.addSpacing(6)
        topo.addWidget(esc, 0, Qt.AlignmentFlag.AlignVCenter)
        return cab

    def _montar_lateral(self) -> QFrame:
        lateral = QFrame(self)
        lateral.setObjectName("lateral")
        lateral.setFixedWidth(228)
        lay = QVBoxLayout(lateral)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        self._busca = QLineEdit(lateral)
        self._busca.setObjectName("buscar_ajuste")
        self._busca.setPlaceholderText(self.tr("Buscar ajuste…"))
        self._busca.addAction(icone("search", 13), QLineEdit.ActionPosition.LeadingPosition)
        self._busca.setClearButtonEnabled(True)
        self._busca.textChanged.connect(self._filtrar_ajustes)
        lay.addWidget(self._busca)
        self._categorias = QListWidget(lateral)
        self._categorias.setIconSize(QSize(16, 16))
        for rotulo, cod in zip((SECAO_MOUSE, SECAO_ATALHOS, SECAO_UNIDADES), _ICONES_SECAO):
            self._categorias.addItem(QListWidgetItem(icone(cod, 16, "repouso"), rotulo))
        lay.addWidget(self._categorias)
        return lateral

    def _atualizar_icones_secao(self, row: int) -> None:
        for i, cod in enumerate(_ICONES_SECAO):
            self._categorias.item(i).setIcon(icone(cod, 16, "ativo" if i == row else "repouso"))

    def _filtrar_ajustes(self, texto: str) -> None:
        q = texto.strip().casefold()
        hits_por_pagina: set[int] = set()
        for w, txt, idx in self._linhas_busca:
            vis = not q or q in txt
            w.setVisible(vis)
            if vis:
                hits_por_pagina.add(idx)
        atual = self._pilha.currentIndex()
        if q and atual not in hits_por_pagina and hits_por_pagina:
            self._categorias.setCurrentRow(min(hits_por_pagina))

    def _linha_ajuste(self, pagina_idx: int, titulo: str, descricao: str, controle: QWidget) -> QFrame:
        row = QFrame()
        row.setObjectName("pref_row")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 12, 0, 12)
        lay.setSpacing(16)
        txt = QVBoxLayout()
        txt.setContentsMargins(0, 0, 0, 0)
        txt.setSpacing(3)
        lbl_t = QLabel(titulo, row)
        lbl_t.setObjectName("pref_titulo")
        lbl_d = QLabel(descricao, row)
        lbl_d.setObjectName("pref_desc")
        lbl_d.setWordWrap(True)
        txt.addWidget(lbl_t)
        txt.addWidget(lbl_d)
        lay.addLayout(txt, 1)
        lay.addWidget(controle, 0, Qt.AlignmentFlag.AlignVCenter)
        self._linhas_busca.append((row, f"{titulo} {descricao}".casefold(), pagina_idx))
        return row

    def _pagina_mouse(self) -> QWidget:
        mouse = QWidget()
        lay = QVBoxLayout(mouse)
        lay.setContentsMargins(24, 18, 24, 24)
        lay.setSpacing(0)
        titulo = QLabel(SECAO_MOUSE)
        titulo.setObjectName("titulo_secao")
        lay.addWidget(titulo)

        seg = QFrame()
        seg.setObjectName("seg_group")
        lay_s = QHBoxLayout(seg)
        lay_s.setContentsMargins(2, 2, 2, 2)
        lay_s.setSpacing(2)
        self._a, self._b = QPushButton(self.tr("Modo A")), QPushButton(self.tr("Modo B"))
        grupo = QButtonGroup(self)
        for b in (self._a, self._b):
            b.setCheckable(True)
            b.setAutoDefault(False)
            grupo.addButton(b)
            lay_s.addWidget(b)
            b.toggled.connect(self._modo_alterado)
        lay.addWidget(self._linha_ajuste(
            0, self.tr("Modo de navegação 3D"),
            self.tr("Modo A: botão do meio desloca, Shift + meio orbita. Modo B: inverso."), seg,
        ))

        self._velocidade = QDoubleSpinBox()
        self._velocidade.setDecimals(1)
        self._velocidade.setRange(0.1, 50.0)
        self._velocidade.setSingleStep(0.5)
        self._velocidade.setFixedWidth(96)
        self._velocidade.valueChanged.connect(self.velocidade_voo_escolhida)
        lay.addWidget(self._linha_ajuste(
            0, self.tr("Velocidade de voo"),
            self.tr("Velocidade de deslocamento ao navegar no modo Voar (VO)."), self._velocidade,
        ))

        self._tampa_corte = QCheckBox(self.tr("Preencher seção de corte (tampa)"))
        self._tampa_corte.toggled.connect(self.tampa_corte_alterada)
        lay.addWidget(self._linha_ajuste(
            0, self.tr("Preencher seção de corte (tampa)"),
            self.tr("Mostra preenchimento sólido nas faces cortadas pela caixa ou plano de corte."), self._tampa_corte,
        ))
        lay.addStretch(1)
        return mouse

    def _pagina_atalhos(self):
        pagina = QWidget()
        lay = QVBoxLayout(pagina)
        lay.setContentsMargins(24, 18, 24, 24)
        lay.setSpacing(8)
        cab = QFrame(pagina)
        cab.setObjectName("cab_atalhos")
        lay_cab = QHBoxLayout(cab)
        lay_cab.setContentsMargins(0, 0, 0, 10)
        titulo = QLabel(SECAO_ATALHOS, cab)
        titulo.setObjectName("titulo_atalhos")
        restaurar = QPushButton(self.tr("Restaurar padrão"), cab)
        restaurar.setObjectName("btn_secundario")
        restaurar.setAutoDefault(False)
        restaurar.clicked.connect(self._restaurar_padrao)
        lay_cab.addWidget(titulo)
        lay_cab.addStretch(1)
        lay_cab.addWidget(restaurar)
        lay.addWidget(cab)

        dica = QLabel(self.tr("Atalhos de duas letras (digite o código e tecle Enter)"))
        dica.setObjectName("dica_atalhos")
        lay.addWidget(dica)

        cab_tab = QFrame(pagina)
        cab_tab.setObjectName("cab_tabela")
        lay_tab = QHBoxLayout(cab_tab)
        lay_tab.setContentsMargins(8, 5, 8, 5)
        lay_tab.addWidget(QLabel(self.tr("Comando")))
        lay_tab.addStretch(1)
        lay_tab.addWidget(QLabel(self.tr("Atalho principal")))
        lay.addWidget(cab_tab)

        self._atalhos, self._conflito, self._gravadores = dict(ATALHOS_FABRICA), None, {}
        miolo = QWidget()
        miolo.setObjectName("miolo_atalhos")
        lay_m = QVBoxLayout(miolo)
        lay_m.setContentsMargins(0, 0, 0, 0)
        lay_m.setSpacing(0)
        for comando in ATALHOS_FABRICA:
            linha = QFrame(miolo)
            linha.setObjectName("linha_atalho")
            lay_l = QHBoxLayout(linha)
            lay_l.setContentsMargins(6, 5, 6, 5)
            nome = comando.replace("_", " ").capitalize()
            lbl = QLabel(nome, linha)
            lbl.setObjectName("cmd_nome")
            ed = QLineEdit(linha)
            ed.setObjectName(f"gravador_{comando}")
            ed.setFixedWidth(58)
            ed.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ed.returnPressed.connect(self._confirmar_gravador)
            self._gravadores[comando] = ed
            lay_l.addWidget(lbl)
            lay_l.addStretch(1)
            lay_l.addWidget(ed)
            lay_m.addWidget(linha)
            self._linhas_busca.append((linha, nome.casefold(), 1))
        lay_m.addStretch(1)

        rolagem = QScrollArea()
        rolagem.setWidgetResizable(True)
        rolagem.setWidget(miolo)
        lay.addWidget(rolagem, 1)

        self._faixa_conflito = QFrame(pagina)
        self._faixa_conflito.setObjectName("faixa_conflito")
        self._faixa_conflito.setVisible(False)
        lay_c = QHBoxLayout(self._faixa_conflito)
        lay_c.setContentsMargins(10, 8, 10, 8)
        lay_c.setSpacing(10)
        self._aviso = QLabel(self._faixa_conflito)
        self._aviso.setObjectName("aviso_conflito")
        self._aviso.setWordWrap(True)
        self._aviso.setVisible(False)
        self._trocar = QPushButton(self.tr("Trocar os dois"), self._faixa_conflito)
        self._trocar.setObjectName("btn_primario")
        self._trocar.setAutoDefault(False)
        self._trocar.clicked.connect(self._trocar_os_dois)
        lay_c.addWidget(self._aviso, 1)
        lay_c.addWidget(self._trocar)
        lay.addWidget(self._faixa_conflito)
        return pagina

    def _pagina_unidades(self):
        pagina = QWidget()
        lay = QVBoxLayout(pagina)
        lay.setContentsMargins(24, 18, 24, 24)
        lay.setSpacing(0)
        titulo = QLabel(SECAO_UNIDADES)
        titulo.setObjectName("titulo_secao")
        lay.addWidget(titulo)

        self._un_prefs = {"unidade_comprimento": None, "unidade_area": None, "unidade_volume": None}
        self._un_comp = QComboBox()
        self._un_comp.setObjectName("unidade_comprimento")
        self._un_comp.setFixedWidth(96)
        self._un_comp.addItems(["mm", "cm", "m"])
        self._un_comp.currentTextChanged.connect(self._emitir_unidades)
        self._un_comp.textActivated.connect(self._emitir_unidades)
        lay.addWidget(self._linha_ajuste(
            2, self.tr("Unidade de comprimento"),
            self.tr("Exibida nas cotas, barra de estado e campos de medida."), self._un_comp,
        ))

        self._un_casas, self._un_tocadas = {}, set()
        campos = (
            ("comprimento", self.tr("Casas de comprimento"), self.tr("Casas decimais para comprimentos e espessuras.")),
            ("area", self.tr("Casas de área"), self.tr("Casas decimais para áreas de pisos, paredes e ambientes.")),
            ("volume", self.tr("Casas de volume"), self.tr("Casas decimais para volumes de elementos e escavações.")),
        )
        for g, rotulo, desc in campos:
            sp = self._un_casas[g] = QSpinBox()
            sp.setObjectName(f"casas_{g}")
            sp.setRange(0, 6)
            sp.setFixedWidth(84)
            sp.valueChanged.connect(self._emitir_unidades)
            lay.addWidget(self._linha_ajuste(2, rotulo, desc, sp))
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
        self._faixa_conflito.setVisible(bool(texto))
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
