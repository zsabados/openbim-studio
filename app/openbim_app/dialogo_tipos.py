# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela "Tipos do projeto" (spec F2-S10 §7, v4 Prancha 15 B): lista por classe, editar, duplicar e renomear."""
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHeaderView, QLabel, QMessageBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from openbim_app import forros, registro, tipos_projeto as TP
from openbim_app.dialogo_tipo_esquadria import DialogoTipoEsquadria
from openbim_app.dialogo_tipo_estrutura import DialogoTipoEstrutura
from openbim_app.dialogo_tipo_parede import DialogoTipoParede
from openbim_app.dialogo_tipo_piso import DialogoTipoPiso
from openbim_app.dialogo_tipo_rodape import DialogoTipoRodape
from openbim_app.previa_tipo import criar_linha_erro, erro_v4, fonte_mono, montar_base_tipo
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import FONTE_TEXTO, TOKENS

_GUID = Qt.ItemDataRole.UserRole


def editor(sessao, historico, unidade, classe, guid, parent):
    """A janela "Editar tipo" que já existe para a classe."""
    comum = (sessao, historico)
    kw = {"tipo": guid, "parent": parent}
    if classe in ("porta", "janela"):
        return DialogoTipoEsquadria(*comum, classe, unidade, **kw)
    if classe in ("pilar", "viga"):
        return DialogoTipoEstrutura(*comum, classe, unidade, **kw)
    if classe == "forro":
        kw["modulo"] = forros
    cls = {"parede": DialogoTipoParede, "piso": DialogoTipoPiso, "forro": DialogoTipoPiso, "rodape": DialogoTipoRodape}[classe]
    return cls(*comum, unidade, **kw)


class DialogoTipos(QDialog):
    """Fecha com `editar = (classe, guid)` quando pedem Editar: duas janelas nunca ficam empilhadas (design 10)."""

    def __init__(self, sessao, historico, *, selecionado=None, parent=None, aplicar=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Tipos do projeto"))
        self.resize(560, 470)
        self._s, self._h, self._aplicar = sessao, historico, aplicar or (lambda resumo: None)
        self.editar = None
        _, corpo, bl, lbl_res, fechar, self.btn_duplicar, self.btn_editar = montar_base_tipo(
            self, self.tr("Tipos do projeto"), "layers", com_novo=True,
        )
        lbl_res.hide()
        for b, txt in ((fechar, self.tr("Fechar")), (self.btn_duplicar, self.tr("Duplicar")), (self.btn_editar, self.tr("Editar tipo…"))):
            b.setText(txt)
        self.btn_editar.setDefault(False)

        self.arvore = a = QTreeWidget(corpo)
        a.setColumnCount(2)
        a.setHeaderLabels([self.tr("Tipo"), self.tr("Peças")])
        a.setIndentation(16)
        a.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        a.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        a.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        (cab := a.header()).setFixedHeight(32)
        cab.setHighlightSections(False)
        cab.setStretchLastSection(False)
        cab.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        cab.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        a.setColumnWidth(1, 80)
        if hi := a.headerItem():
            hi.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        a.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        a.itemChanged.connect(self._renomear)
        a.currentItemChanged.connect(lambda *_: self._botoes())
        (dica := QLabel(self.tr("Duplo clique no nome para renomear."), corpo)).setObjectName("lbl_dica")
        self._err_row, self.lbl_erro = criar_linha_erro(corpo)
        cl = QVBoxLayout()
        cl.setSpacing(10)
        for w, st in ((a, 1), (dica, 0), (self._err_row, 0)):
            cl.addWidget(w, st)
        bl.addLayout(cl, 1)
        self.btn_editar.clicked.connect(self._pedir_edicao)
        self.btn_duplicar.clicked.connect(self._duplicar)
        fechar.clicked.connect(self.reject)
        self._recarregar(selecionado)

    def _recarregar(self, selecionado=None) -> None:
        nomes = {"parede": self.tr("Paredes"), "porta": self.tr("Portas"), "janela": self.tr("Janelas"),
                 "piso": self.tr("Pisos"), "forro": self.tr("Forros"), "rodape": self.tr("Rodapés"),
                 "pilar": self.tr("Pilares"), "viga": self.tr("Vigas")}
        with self._s.ler() as f:
            tipos = TP.listar(f)
        a = self.arvore
        a.blockSignals(True)
        a.clear()
        grupos, atual = {}, None
        (fonte_grupo := QFont(FONTE_TEXTO, -1, QFont.Weight.DemiBold)).setPixelSize(11)
        mono, sec = fonte_mono(12), QColor(TOKENS["text-secondary"])
        for t in tipos:
            if t.classe not in grupos:
                g = grupos[t.classe] = QTreeWidgetItem(a, [nomes[t.classe]])
                g.setFlags(Qt.ItemFlag.ItemIsEnabled)
                g.setFirstColumnSpanned(True)
                g.setFont(0, fonte_grupo)
                g.setForeground(0, sec)
                g.setBackground(0, QColor(TOKENS["bg-subtle"]))
                g.setExpanded(True)
            item = QTreeWidgetItem(grupos[t.classe], [t.nome, str(t.usos)])
            item.setData(0, _GUID, (t.classe, t.guid, t.nome, t.usos))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setFont(1, mono)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setForeground(1, sec)
            if t.guid == selecionado:
                atual = item
        a.blockSignals(False)
        if atual is not None:
            a.setCurrentItem(atual)
            a.scrollToItem(atual)
        self._botoes()

    _erro = erro_v4

    def _atual(self):
        item = self.arvore.currentItem()
        return item.data(0, _GUID) if item else None

    def _botoes(self) -> None:
        for b in (self.btn_editar, self.btn_duplicar):
            b.setEnabled(self._atual() is not None)

    def _pedir_edicao(self) -> None:
        dado = self._atual()
        if dado:
            self.editar = dado[:2]
            self.accept()

    def _duplicar(self) -> None:
        dado = self._atual()
        if not dado:
            return
        self._erro("")
        try:
            novo = TP.duplicar(self._s, self._h, dado[1])
            self._aplicar(None)
            self._recarregar(novo)
        except (TP.TipoInvalido, ModeloOcupado) as e:
            self._erro(self._frase(e))

    def _renomear(self, item, coluna) -> None:
        dado = item.data(0, _GUID)
        if not dado:
            return
        classe, guid, antigo, usos = dado
        texto = item.text(0).strip()
        self._erro("")
        resumo = None
        try:
            if coluna == 0 and texto != antigo:
                resumo = TP.renomear(self._s, self._h, guid, texto)
                antigo = texto
        except (TP.TipoInvalido, ModeloOcupado) as e:
            self._erro(self._frase(e))
        self.arvore.blockSignals(True)  # sem refazer a lista: o editor da célula ainda está fechando
        item.setText(0, antigo)
        item.setText(1, str(usos))
        item.setData(0, _GUID, (classe, guid, antigo, usos))
        self.arvore.blockSignals(False)
        if resumo is not None:
            self._aplicar(resumo)

    def _frase(self, erro) -> str:
        if isinstance(erro, ModeloOcupado):
            return self.tr("Modelo ocupado, tente novamente.")
        if "repetido" in str(erro):
            return self.tr("Já existe um tipo com esse nome.")
        return self.tr("O nome precisa ter de 1 a 255 caracteres, sem quebra de linha.")


def abrir(sessao, historico, unidade, *, selecionado=None, parent=None, aplicar=None) -> None:
    """Lista; a cada "Editar tipo…" abre a janela da classe e volta à lista."""
    aplicar = aplicar or (lambda resumo: None)
    while True:
        d = DialogoTipos(sessao, historico, selecionado=selecionado, parent=parent, aplicar=aplicar)
        aceito = d.exec()
        d.deleteLater()
        if not aceito or d.editar is None:
            return
        classe, selecionado = d.editar
        try:
            e = editor(sessao, historico, unidade, classe, selecionado, parent)
            if getattr(e, "valido", True) and e.exec():
                aplicar(e.resumo)
        except Exception:  # tipo importado que a janela não lê, ou modelo ocupado: volta à lista
            registro.log.exception("Editar tipo falhou")
            QMessageBox.warning(parent, QCoreApplication.translate("DialogoTipos", "Tipos do projeto"),
                                QCoreApplication.translate("DialogoTipos", "Não foi possível editar este tipo."))
