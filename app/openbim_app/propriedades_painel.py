# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel lateral direito 'Propriedades' (QDockWidget) para exibir uma `Ficha`."""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QEvent, QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QPainter, QPen, QShortcut, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDockWidget, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
    QStackedWidget, QStyle, QStyledItemDelegate, QTreeView, QVBoxLayout, QWidget,
)

from openbim_app.icones import icone
from openbim_app.tema import FONTE_MONO, FONTE_TEXTO, TOKENS, faixa_secao, qss_painel, titulo_painel
from openbim_app.painel_campos import PainelCampos
from openbim_app.painel_esquadria import PainelEsquadria
from openbim_app.painel_estrutura import PainelEstrutura
from openbim_app.painel_parede import PainelParede
from openbim_app.painel_forro import PainelForro
from openbim_app.painel_piso import PainelPiso
from openbim_app.painel_rodape import PainelRodape
from openbim_app.painel_nivel import PainelNivel
from openbim_app.painel_vista import QSS_BTN_SEC, PainelVista
from openbim_app.propriedades_modelo import Ficha, Linha, grupo_prioritario

_PAPEL_NOME_GRUPO = Qt.ItemDataRole.UserRole + 1
_MIN_LARGURA_NOME = 64
_MIN_LARGURA_VALOR = 80
_ICONES_CLASSE = {
    "IfcBuildingStorey": "level", "IfcWall": "wa", "IfcWallStandardCase": "wa",
    "IfcDoor": "po", "IfcWindow": "ja", "IfcSlab": "pi", "IfcCovering": "fo",
    "IfcColumn": "pl", "IfcBeam": "vg", "IfcRoof": "te", "IfcStair": "es",
    "IfcStairFlight": "es", "IfcProject": "casa", "IfcSite": "terreno", "IfcBuilding": "edificio",
}


def _icone_vista(subtitulo: str) -> str:
    s = subtitulo.casefold()
    for chave, cod in (("planta", "plan"), ("forro", "fo"), ("corte", "cut")):
        if chave in s:
            return cod
    return "cube"


def _eh_mono(txt: str) -> bool:
    if not txt:
        return False
    return txt[0].isdigit() or (txt[0] in "+-" and len(txt) > 1 and txt[1].isdigit()) or txt.startswith("Ifc") or (len(txt) == 22 and txt.isalnum())


def _txt(p: QPainter, area: QRect, alinha, texto: str, cor: str, px: int = 12,
         mono: bool = False, peso: QFont.Weight = QFont.Weight.Normal, ital: bool = False) -> None:
    f = QFont(FONTE_MONO if mono else FONTE_TEXTO)
    f.setPixelSize(px)
    f.setWeight(peso)
    f.setItalic(ital)
    p.setFont(f)
    p.setPen(QColor(cor))
    p.drawText(area, alinha | Qt.AlignmentFlag.AlignVCenter,
               p.fontMetrics().elidedText(texto, Qt.TextElideMode.ElideRight, max(10, area.width())))


class _LabelVazio(QLabel):
    def __init__(self, texto: str, parent=None) -> None:
        super().__init__(texto, parent)
        self._com_icone = False

    def paintEvent(self, ev) -> None:
        if not self._com_icone:
            return super().paintEvent(ev)
        p = QPainter(self)
        r = self.rect().adjusted(24, 0, -24, 0)
        tr = p.fontMetrics().boundingRect(r, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.text())
        top = max(8, (self.height() - (32 + tr.height())) // 2)
        p.drawPixmap((self.width() - 24) // 2, top, icone("sel", 24, "desativado").pixmap(24, 24))
        p.setPen(QColor("#8C8C8C"))
        p.drawText(QRect(r.left(), top + 32, r.width(), tr.height() + 4),
                   Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, self.text())
        p.end()


class _DelegateProps(QStyledItemDelegate):
    """Renderiza grupos e linhas de propriedades no padrao visual quieto v4."""

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        if not index.parent().isValid():
            return QSize(option.rect.width(), 24)
        return QSize(54 if index.data() else 0, 27) if index.column() == 2 else QSize(option.rect.width(), 27)

    def paint(self, p: QPainter, option, index: QModelIndex) -> None:
        r, L, R = option.rect, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not index.parent().isValid():
            p.fillRect(r, QColor("#F7F7F7"))
            p.setPen(QPen(QColor("#EFEFEF"), 1))
            if index.row() > 0:
                p.drawLine(r.topLeft(), r.topRight())
            p.drawLine(r.bottomLeft(), r.bottomRight())
            aberta = bool(option.widget and option.widget.isExpanded(index))
            p.drawPixmap(r.left() + 12, r.top() + (r.height() - 9) // 2, icone("down" if aberta else "chev", 9, "repouso").pixmap(9, 9))
            _txt(p, r.adjusted(26, 0, -34, 0), L, str(index.data(_PAPEL_NOME_GRUPO) or index.data() or ""), "#595959", 11, peso=QFont.Weight.DemiBold)
            _txt(p, r.adjusted(0, 0, -12, 0), R, str(index.model().rowCount(index)), "#8C8C8C", 11, mono=True)
            p.restore()
            return
        busca = index.data(Qt.ItemDataRole.BackgroundRole) is not None
        sel, hov = bool(option.state & QStyle.StateFlag.State_Selected), bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.fillRect(r, QColor("#E8F5FF") if (busca or sel) else QColor("#FAFAFA" if hov else "#FFFFFF"))
        p.setPen(QPen(QColor("#EFEFEF"), 1))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        txt, col = str(index.data() or ""), index.column()
        if col == 0:
            _txt(p, r.adjusted(12, 0, -6, 0), L, txt, "#0B7FD4" if busca else "#595959")
        elif col == 1:
            area = r.adjusted(4, 0, -(4 if index.siblingAtColumn(2).data() else 12), 0)
            fr = index.data(Qt.ItemDataRole.FontRole)
            ital = bool(fr and fr.italic())
            if txt == "-" or ital:
                _txt(p, area, R, "—" if txt == "-" else txt, "#8C8C8C", ital=ital)
            else:
                uni = ""
                if _eh_mono(txt):
                    for u in (" m²", " m³", " mm", " cm", " m"):
                        if txt.endswith(u):
                            txt, uni = txt[: -len(u)], u.strip()
                            break
                if uni:
                    _txt(p, area, R, uni, "#8C8C8C", 11, mono=True)
                    area = area.adjusted(0, 0, -(p.fontMetrics().horizontalAdvance(uni) + 3), 0)
                _txt(p, area, R, txt, "#0B7FD4" if busca else "#1A1A1A", mono=_eh_mono(txt))
        elif col == 2 and txt == "do tipo":
            fs = QFont(FONTE_TEXTO)
            fs.setPixelSize(10)
            p.setFont(fs)
            bw = p.fontMetrics().horizontalAdvance(txt) + 10
            box = QRectF(r.right() - bw - 10, r.top() + 4.5, bw, 18)
            p.setBrush(QColor("#F5F5F5"))
            p.setPen(QPen(QColor("#DCDCDC"), 1))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(QColor("#595959"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, txt)
        p.restore()


def _normalizar(texto: str) -> str:
    """Remove acentos e normaliza caixa para comparacao insensivel."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()


def _formatar_linha(linha: Linha) -> tuple[str, str]:
    """Retorna os textos (nome, valor) formatados para exibicao na arvore."""
    valor = f"{linha.valor} {linha.unidade}" if linha.unidade else linha.valor
    return linha.nome, valor


class PainelPropriedades(QDockWidget):
    """Painel lateral direito 'Propriedades' com cabecalho, busca e arvore de grupos."""

    def __init__(self, parent=None):
        super().__init__(self.tr("Propriedades"), parent)
        self.setObjectName("PainelPropriedades")
        self._ficha: Ficha | None = None
        self._grupos_fechados: set[str] = set()
        self._grupos_vistos: set[str] = set()
        self._reconstruindo = False
        self._ajustando_colunas = False
        self._viewport_pronto = False
        self._largura_nome = 112
        self._outras_aberta = True

        self.setStyleSheet(f"QDockWidget#PainelPropriedades {{ background: {TOKENS['bg-canvas']}; }}")
        conteudo = QWidget(self)
        conteudo.setObjectName("conteudo_ajustes")
        conteudo.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(conteudo)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.setTitleBarWidget(titulo_painel(self.tr("Ajustes"), self))  # windowTitle segue "Propriedades"
        conteudo.setStyleSheet(
            qss_painel() + QSS_BTN_SEC
            + f"QWidget#conteudo_ajustes, QWidget#sem_ficha, QWidget#espaco_vazio, QStackedWidget {{ background: {TOKENS['bg-canvas']}; border: none; }}\n"
            + f"QFrame#cab_ajuste, QFrame#wrap_busca {{ background: {TOKENS['bg-canvas']}; border: none; border-bottom: 1px solid {TOKENS['border-divider']}; }}\n"
            + "QLabel#lbl_titulo { font-size: 13px; font-weight: 600; color: #1A1A1A; background: transparent; border: none; }\n"
            + "QLabel#lbl_subtitulo, QLabel#lbl_tipo { font-size: 11.5px; color: #8C8C8C; background: transparent; border: none; }\n"
            + "QLabel#lbl_vazio { background: #FFFFFF; color: #8C8C8C; font-size: 11.5px; padding: 16px 24px; }\n"
            + f"QLineEdit#campo_busca_props {{ background: {TOKENS['bg-field']}; border: 1px solid transparent; border-radius: 6px; padding: 2px 6px; min-height: 22px; }}\n"
            + f"QLineEdit#campo_busca_props:hover {{ border: 1px solid {TOKENS['border-control']}; }}\n"
            + f"QLineEdit#campo_busca_props:focus {{ background: {TOKENS['bg-canvas']}; border: 1px solid {TOKENS['accent-solid']}; }}\n"
        )
        self._cab_ajuste = QFrame(conteudo)
        self._cab_ajuste.setObjectName("cab_ajuste")
        cab_v, cab_h, col_tit = QVBoxLayout(self._cab_ajuste), QHBoxLayout(), QVBoxLayout()
        cab_v.setContentsMargins(12, 10, 12, 10); cab_v.setSpacing(8)
        cab_h.setContentsMargins(0, 0, 0, 0); cab_h.setSpacing(8)
        col_tit.setContentsMargins(0, 0, 0, 0); col_tit.setSpacing(2)
        self._lbl_icone = QLabel(self._cab_ajuste)
        self._lbl_icone.setFixedSize(16, 16)
        cab_h.addWidget(self._lbl_icone, 0, Qt.AlignmentFlag.AlignTop)
        self.lbl_titulo, self.lbl_subtitulo, self.lbl_tipo = QLabel(self._cab_ajuste), QLabel(self._cab_ajuste), QLabel(self._cab_ajuste)
        for lbl, nome_obj in ((self.lbl_titulo, "lbl_titulo"), (self.lbl_subtitulo, "lbl_subtitulo"), (self.lbl_tipo, "lbl_tipo")):
            lbl.setObjectName(nome_obj); lbl.setWordWrap(True); col_tit.addWidget(lbl)
        self.lbl_tipo.hide()
        cab_h.addLayout(col_tit, 1); cab_v.addLayout(cab_h)
        self.btn_salvar_3d = QPushButton(self.tr("Salvar vista 3D"), self._cab_ajuste)
        self.btn_salvar_3d.setObjectName("btn_sec_v4")
        self.btn_salvar_3d.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_salvar_3d.hide()
        cab_v.addWidget(self.btn_salvar_3d)
        self.painel_campos = PainelCampos(conteudo)
        self.painel_campos.topo_mudou.connect(self._sincronizar_cabecalho_tipo)
        self.painel_campos.novo_tipo_pedido.connect(
            lambda: (p := self._painel_da_classe()) is not None and p.btn_novo_tipo.click())
        self.painel_campos.menu_tipo.aboutToShow.connect(
            lambda: self.painel_campos.act_novo_tipo.setEnabled(self._painel_da_classe() is not None))
        cab_v.addWidget(self.painel_campos.topo)
        self._cab_ajuste.hide(); layout.addWidget(self._cab_ajuste)

        self.painel_parede = PainelParede(conteudo)
        layout.addWidget(self.painel_parede)
        self.painel_piso = PainelPiso(conteudo)
        layout.addWidget(self.painel_piso)
        self.painel_forro = PainelForro(conteudo)
        layout.addWidget(self.painel_forro)
        self.painel_rodape = PainelRodape(conteudo)
        layout.addWidget(self.painel_rodape)
        self.painel_estrutura = PainelEstrutura(conteudo)
        layout.addWidget(self.painel_estrutura)
        self.painel_esquadria = PainelEsquadria(conteudo)
        layout.addWidget(self.painel_esquadria)
        layout.addWidget(self.painel_campos)
        self.painel_nivel = PainelNivel(conteudo)
        layout.addWidget(self.painel_nivel)
        self.painel_vista = PainelVista(conteudo)
        layout.addWidget(self.painel_vista)
        # tipo e altura são dos campos comuns; os widgets antigos seguem existindo, só escondidos
        for p in (self.painel_parede, self.painel_piso, self.painel_forro, self.painel_rodape,
                  self.painel_estrutura, self.painel_esquadria):
            p.cmb_tipo.hide()
            p.btn_mais_tipo.hide()
            self.painel_campos.novo_botao_tipo(p.btn_editar_tipo)
            p.cont_tipo.hide()
        for w in (self.painel_parede.edt_altura, self.painel_parede.rad_fixa, self.painel_parede.rad_nivel):
            w.hide()
        self.painel_estrutura.sem_altura = True

        self._lbl_outras_qtd = QLabel("0", conteudo)
        self._lbl_outras_qtd.setStyleSheet(f"font-family: '{FONTE_MONO}'; font-size: 11px; font-weight: 400; color: #8C8C8C;")
        self._sec_outras = faixa_secao(self.tr("Outras propriedades"), conteudo, self._lbl_outras_qtd)
        self._sec_outras.setFixedHeight(26)
        self._sec_outras.setCursor(Qt.CursorShape.PointingHandCursor)
        so = self._sec_outras.layout()
        so.setContentsMargins(12, 0, 12, 0)
        self._ic_outras = QLabel(self._sec_outras)
        self._ic_outras.setFixedSize(10, 10)
        so.insertWidget(0, self._ic_outras)
        self._sec_outras.hide()
        layout.addWidget(self._sec_outras)

        self._wrap_busca = QFrame(conteudo)
        self._wrap_busca.setObjectName("wrap_busca")
        wb = QVBoxLayout(self._wrap_busca)
        wb.setContentsMargins(12, 7, 12, 7)
        self.campo_busca = QLineEdit(self._wrap_busca)
        self.campo_busca.setObjectName("campo_busca_props")
        self.campo_busca.setPlaceholderText(self.tr("Buscar propriedade…"))
        self.campo_busca.addAction(icone("search", 13, "repouso"), QLineEdit.ActionPosition.LeadingPosition)
        self.campo_busca.setClearButtonEnabled(True)
        self.campo_busca.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.campo_busca.textChanged.connect(self._reconstruir_modelo)
        self.campo_busca.installEventFilter(self)
        wb.addWidget(self.campo_busca)
        self._wrap_busca.hide()
        layout.addWidget(self._wrap_busca)

        self._pilha = QStackedWidget(conteudo)
        self.lbl_vazio = _LabelVazio(self.tr("Nenhum elemento selecionado."), self._pilha)
        self.lbl_vazio.setObjectName("lbl_vazio")
        self.lbl_vazio.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_vazio.setWordWrap(True)

        self.arvore_view = QTreeView(self._pilha)
        self._modelo = QStandardItemModel(self.arvore_view)
        self._modelo.setColumnCount(3)
        self.arvore_view.setModel(self._modelo)
        self.arvore_view.setItemDelegate(_DelegateProps(self.arvore_view))
        self.arvore_view.setHeaderHidden(True)
        self.arvore_view.setIndentation(0)
        self.arvore_view.setUniformRowHeights(False)
        self.arvore_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.arvore_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._configurar_colunas()
        self.arvore_view.header().sectionResized.connect(self._ao_redimensionar_coluna)
        self.arvore_view.viewport().installEventFilter(self)
        self.arvore_view.clicked.connect(self._ao_clicar_arvore)
        self.arvore_view.collapsed.connect(self._ao_colapsar)
        self.arvore_view.expanded.connect(self._ao_expandir)

        self._sem_ficha = QWidget(self._pilha)  # com a vista no painel a pilha segue ocupando o resto da altura
        self._sem_ficha.setObjectName("sem_ficha")
        self._pilha.addWidget(self.lbl_vazio)
        self._pilha.addWidget(self.arvore_view)
        self._pilha.addWidget(self._sem_ficha)
        self._pilha.setCurrentWidget(self.lbl_vazio)
        layout.addWidget(self._pilha, 1)
        self._espaco_vazio = QWidget(conteudo)
        self._espaco_vazio.setObjectName("espaco_vazio")
        self._espaco_vazio.hide()
        layout.addWidget(self._espaco_vazio, 1)

        self.setWidget(conteudo)
        self._sec_outras.installEventFilter(self)

        self._atalho_busca = QShortcut(QKeySequence.StandardKey.Find, self)
        self._atalho_busca.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._atalho_busca.activated.connect(self.focar_busca)

        self._atalho_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.campo_busca)
        self._atalho_esc.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._atalho_esc.activated.connect(self.campo_busca.clear)

        self._atalho_copiar = QShortcut(QKeySequence.StandardKey.Copy, self.arvore_view)
        self._atalho_copiar.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._atalho_copiar.activated.connect(self._copiar_selecao)

    def eventFilter(self, obj, event) -> bool:
        """Limpa o campo de busca ao pressionar Esc, alterna Outras e reaplica limite de coluna."""
        if obj is self._sec_outras and event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self._alternar_outras()
            return True
        if obj is self.campo_busca and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.campo_busca.clear()
            return True
        if obj is self.arvore_view.viewport() and event.type() == QEvent.Type.Resize:
            self._viewport_pronto = True
            self._aplicar_largura_nome()
        return super().eventFilter(obj, event)

    def _alternar_outras(self) -> None:
        self._outras_aberta = not self._outras_aberta
        self._atualizar_outras_vis()

    def _atualizar_outras_vis(self) -> None:
        aberta = self._outras_aberta and self._ficha is not None
        self._ic_outras.setPixmap(icone("down" if aberta else "chev", 10, "repouso").pixmap(10, 10))
        self._wrap_busca.setVisible(aberta)
        self.campo_busca.setVisible(aberta)
        self._pilha.setVisible(aberta or self._ficha is None)
        self._espaco_vazio.setVisible(self._ficha is not None and not aberta)

    def _ao_clicar_arvore(self, index: QModelIndex) -> None:
        if index.isValid() and not index.parent().isValid():
            self.arvore_view.setExpanded(index, not self.arvore_view.isExpanded(index))

    def focar_busca(self) -> None:
        """Move o foco para o campo de busca e seleciona o texto atual."""
        if self._ficha is not None and not self._outras_aberta:
            self._alternar_outras()
        self.campo_busca.setFocus()
        self.campo_busca.selectAll()

    def _largura_nome_efetiva(self) -> int:
        """Calcula a largura efetiva da coluna do nome preservando o minimo da coluna de valor."""
        if not self._viewport_pronto:
            return self._largura_nome
        largura_vp = self.arvore_view.viewport().width()
        if largura_vp <= 0:
            return self._largura_nome
        largura_col2 = self.arvore_view.header().sectionSize(2)
        limite = max(_MIN_LARGURA_NOME, largura_vp - _MIN_LARGURA_VALOR - largura_col2)
        return min(self._largura_nome, limite)

    def _aplicar_largura_nome(self) -> None:
        """Aplica a largura efetiva na coluna 0 sem sobrescrever `_largura_nome`."""
        efetiva = self._largura_nome_efetiva()
        if self.arvore_view.header().sectionSize(0) == efetiva:
            return
        self._ajustando_colunas = True
        try:
            self.arvore_view.setColumnWidth(0, efetiva)
        finally:
            self._ajustando_colunas = False

    def _ao_redimensionar_coluna(self, indice: int, _antigo: int, novo: int) -> None:
        if self._ajustando_colunas or self._reconstruindo:
            return
        if indice == 0:
            self._largura_nome = max(_MIN_LARGURA_NOME, novo)
            self._aplicar_largura_nome()
        elif indice == 2:
            self._aplicar_largura_nome()

    def _configurar_colunas(self) -> None:
        self._ajustando_colunas = True
        try:
            self._modelo.setHorizontalHeaderLabels(["Propriedade", "Valor", ""])
            header = self.arvore_view.header()
            header.setStretchLastSection(False)
            header.setMinimumSectionSize(0)
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            self.arvore_view.setColumnWidth(0, self._largura_nome_efetiva())
        finally:
            self._ajustando_colunas = False

    def definir_vista(self, nome: str, subtitulo: str) -> None:
        """Cabeçalho do painel com a vista (os campos já estão em `painel_vista`)."""
        self._lbl_icone.setPixmap(icone(_icone_vista(subtitulo), 16, "repouso").pixmap(16, 16))
        self._cab_ajuste.show()
        self.lbl_titulo.setText(nome)
        self.lbl_subtitulo.setText(subtitulo)
        self._sec_outras.hide()
        self._wrap_busca.hide()
        self.campo_busca.hide()
        self._espaco_vazio.hide()
        self._pilha.show()
        self._pilha.setCurrentWidget(self._sem_ficha)

    def oferecer_vista_3d(self, editavel: bool) -> None:
        """Aba 3D sem vista salva: título e o botão de salvar o ângulo."""
        self._lbl_icone.setPixmap(icone("cube", 16, "repouso").pixmap(16, 16))
        self._cab_ajuste.show()
        self.lbl_titulo.setText("3D")
        self.lbl_subtitulo.setText(self.tr("Vista temporária"))
        self.btn_salvar_3d.setEnabled(editavel)
        self.btn_salvar_3d.show()
        self._sec_outras.hide()
        self._wrap_busca.hide()
        self.campo_busca.hide()
        self._espaco_vazio.hide()
        self.lbl_vazio._com_icone = True
        self.lbl_vazio.setText(self.tr("Selecione uma peça no desenho para ver seus ajustes."))
        self._pilha.show()
        self._pilha.setCurrentWidget(self.lbl_vazio)

    def _fechar_vista(self) -> None:
        self.btn_salvar_3d.hide()
        self.painel_vista.limpar()

    def limpar(self, manter_vista: bool = False) -> None:
        """Limpa a ficha atual e exibe o estado vazio; `manter_vista` não mexe nos campos da vista (nem no foco)."""
        if not manter_vista:
            self._fechar_vista()
            self._cab_ajuste.hide()
        self.btn_salvar_3d.hide()
        self.painel_parede.limpar()
        self.painel_piso.limpar()
        self.painel_forro.limpar()
        self.painel_rodape.limpar()
        self.painel_estrutura.limpar()
        self.painel_esquadria.limpar()
        self.painel_campos.limpar()
        self.painel_nivel.limpar()
        self._ficha = None
        self.lbl_titulo.setText("")
        self.lbl_subtitulo.setText("")
        self.lbl_tipo.setText("")
        self.lbl_tipo.hide()
        self._modelo.removeRows(0, self._modelo.rowCount())  # clear() do PySide vaza os itens
        self._sec_outras.hide()
        self._wrap_busca.hide()
        self._espaco_vazio.hide()
        self.lbl_vazio._com_icone = False
        self.lbl_vazio.setText(self.tr("Nenhum elemento selecionado."))
        self._pilha.show()
        self._pilha.setCurrentWidget(self.lbl_vazio)

    def _painel_da_classe(self):
        """Painel de classe em uso (um so), ou None: Nível, várias peças ou peça travada."""
        return next((p for p in (self.painel_parede, self.painel_piso, self.painel_forro, self.painel_rodape,
                                 self.painel_estrutura, self.painel_esquadria)
                     if not p.isHidden() and p.btn_mais_tipo.isEnabled()), None)

    def _sincronizar_cabecalho_tipo(self, visivel: bool) -> None:
        if self._ficha is None:
            return
        sub = self.tr("Pavimento") if self._ficha.classe == "IfcBuildingStorey" and self._ficha.classe_pt == "IfcBuildingStorey" else self._ficha.classe_pt
        if visivel:
            self.lbl_tipo.hide()
            self.lbl_subtitulo.setText(
                self.tr("{0} · {1} no projeto").format(sub, self._ficha.tipo_contagem) if self._ficha.tipo_contagem else sub
            )
            return
        self.lbl_subtitulo.setText(sub)
        if self._ficha.tipo_nome:
            self.lbl_tipo.setText(f"{self._ficha.tipo_nome} · {self._ficha.tipo_contagem} no projeto")
            self.lbl_tipo.show()
        else:
            self.lbl_tipo.setText("")
            self.lbl_tipo.hide()

    def definir_ficha(self, ficha: Ficha | None) -> None:
        """Exibe a ficha informada ou limpa o painel quando `ficha` for None."""
        if ficha is None:
            self.limpar()
            return
        self._fechar_vista()
        self._ficha = ficha
        self._lbl_icone.setPixmap(icone(_ICONES_CLASSE.get(ficha.classe, "cube"), 16, "repouso").pixmap(16, 16))
        self._cab_ajuste.show()
        self.lbl_titulo.setText(ficha.nome)
        self._sincronizar_cabecalho_tipo(not self.painel_campos.topo.isHidden())
        self._reconstruir_modelo()
        self._sec_outras.show()
        self._atualizar_outras_vis()
        self._pilha.setCurrentWidget(self.arvore_view)

    def _ao_colapsar(self, index: QModelIndex) -> None:
        if not self._reconstruindo:
            nome = index.data(_PAPEL_NOME_GRUPO)
            if nome:
                self._grupos_fechados.add(nome)

    def _ao_expandir(self, index: QModelIndex) -> None:
        if not self._reconstruindo and not self.campo_busca.text().strip():
            nome = index.data(_PAPEL_NOME_GRUPO)
            if nome:
                self._grupos_fechados.discard(nome)

    def _copiar_selecao(self) -> None:
        idx = self.arvore_view.currentIndex()
        if not idx.isValid():
            return
        pai = idx.parent()
        nome = self._modelo.index(idx.row(), 0, pai).data() or ""
        valor = self._modelo.index(idx.row(), 1, pai).data() or ""
        texto = f"{nome}: {valor}" if valor else str(nome)
        QApplication.clipboard().setText(texto)

    def _reconstruir_modelo(self) -> None:
        if self._ficha is None:
            return
        termo = _normalizar(self.campo_busca.text().strip())
        busca_ativa = bool(termo)

        fonte_negrito = QFont(self.arvore_view.font())
        fonte_negrito.setBold(True)
        fonte_italico = QFont(self.arvore_view.font())
        fonte_italico.setItalic(True)
        pincel_selo = QBrush(QColor(TOKENS["text-secondary"]))
        pincel_busca = QBrush(QColor("#E8F5FF"))
        pincel_selo_fundo = QBrush(QColor(TOKENS["bg-field"]))
        self._lbl_outras_qtd.setText(str(sum(len(g.linhas) for g in self._ficha.grupos)))

        self._reconstruindo = True
        try:
            if self._modelo.columnCount() != 3:
                self._modelo.setColumnCount(3)
                self._configurar_colunas()

            grupos_visiveis: list[tuple] = []
            for grupo in self._ficha.grupos:
                linhas = [
                    ln for ln in grupo.linhas
                    if not busca_ativa or termo in _normalizar(ln.nome) or termo in _normalizar(ln.valor)
                ]
                if linhas:
                    grupos_visiveis.append((grupo, linhas))

            # Só índices, nunca QStandardItem no Python: o shiboken guarda objetos por endereço e, com um velho no endereço de um
            # item novo, removeRows usa memória já liberada (queda no Windows).
            m, P = self._modelo, Qt.ItemDataRole
            para_expandir: list[tuple[QModelIndex, bool]] = []

            for idx_grp, (grupo, linhas) in enumerate(grupos_visiveis):
                if idx_grp >= m.rowCount():
                    m.insertRow(idx_grp)
                pai = m.index(idx_grp, 0)
                m.setItemData(pai, {P.DisplayRole: f"{grupo.nome} ({len(linhas)})", P.FontRole: fonte_negrito,
                                    _PAPEL_NOME_GRUPO: grupo.nome})
                m.removeRows(0, m.rowCount(pai), pai)
                if m.columnCount(pai) < 3:
                    m.insertColumns(0, 3, pai)
                m.insertRows(0, len(linhas), pai)

                for r, ln in enumerate(linhas):
                    nome_txt, valor_txt = _formatar_linha(ln)
                    nome = {P.DisplayRole: nome_txt, P.ToolTipRole: nome_txt}
                    valor = {P.DisplayRole: valor_txt, P.ToolTipRole: valor_txt}
                    selo = {P.DisplayRole: "do tipo" if ln.origem == "tipo" else ""}
                    if ln.valor == "Vários valores":
                        valor[P.FontRole] = fonte_italico
                    if busca_ativa:
                        nome[P.BackgroundRole] = valor[P.BackgroundRole] = pincel_busca
                    if ln.origem == "tipo":
                        selo |= {P.ForegroundRole: pincel_selo, P.BackgroundRole: pincel_selo_fundo}
                    for c, dados in enumerate((nome, valor, selo)):
                        m.setItemData(m.index(r, c, pai), dados)

                if grupo.nome not in self._grupos_vistos:
                    self._grupos_vistos.add(grupo.nome)
                    if not grupo_prioritario(grupo):
                        self._grupos_fechados.add(grupo.nome)

                para_expandir.append((pai, busca_ativa or grupo.nome not in self._grupos_fechados))

            excesso = self._modelo.rowCount() - len(grupos_visiveis)
            if excesso > 0:
                self._modelo.removeRows(len(grupos_visiveis), excesso)

            for r in range(self._modelo.rowCount()):  # nome do grupo ocupa a linha toda
                self.arvore_view.setFirstColumnSpanned(r, QModelIndex(), True)
            for idx, aberto in para_expandir:  # linhas reaproveitadas: abrir e fechar explicitamente
                self.arvore_view.expand(idx) if aberto else self.arvore_view.collapse(idx)
            self.arvore_view.resizeColumnToContents(2)
        finally:
            self._reconstruindo = False
