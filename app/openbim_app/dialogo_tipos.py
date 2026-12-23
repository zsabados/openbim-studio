# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela "Tipos do projeto": lista por classe, editar, duplicar e renomear na linha (spec F2-S10 §7)."""
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from openbim_app import forros, registro, tipos_projeto as TP
from openbim_app.dialogo_tipo_esquadria import DialogoTipoEsquadria
from openbim_app.dialogo_tipo_estrutura import DialogoTipoEstrutura
from openbim_app.dialogo_tipo_parede import DialogoTipoParede
from openbim_app.dialogo_tipo_piso import DialogoTipoPiso
from openbim_app.dialogo_tipo_rodape import DialogoTipoRodape
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS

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
        self.resize(440, 480)
        self._s, self._h, self._aplicar = sessao, historico, aplicar or (lambda resumo: None)
        self.editar = None
        self.arvore = QTreeWidget(self)
        self.arvore.setColumnCount(2)
        self.arvore.setHeaderLabels([self.tr("Tipo"), self.tr("Peças")])
        cab = self.arvore.header()
        cab.setStretchLastSection(False)
        cab.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        cab.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.arvore.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.arvore.itemChanged.connect(self._renomear)
        self.arvore.currentItemChanged.connect(lambda *_: self._botoes())
        dica = QLabel(self.tr("Duplo clique no nome para renomear."), self)
        dica.setStyleSheet(f"color: {TOKENS['text-muted']}")
        self.lbl_erro = QLabel(self)
        self.lbl_erro.setWordWrap(True)
        self.lbl_erro.setStyleSheet(f"color: {TOKENS['danger']}")
        self.btn_editar = QPushButton(self.tr("Editar tipo…"), self)
        self.btn_duplicar = QPushButton(self.tr("Duplicar"), self)
        fechar = QPushButton(self.tr("Fechar"), self)
        for b in (self.btn_editar, self.btn_duplicar, fechar):
            b.setAutoDefault(False)  # Enter no nome em edição não aciona botão
        self.btn_editar.clicked.connect(self._pedir_edicao)
        self.btn_duplicar.clicked.connect(self._duplicar)
        fechar.clicked.connect(self.reject)
        linha = QHBoxLayout()
        linha.addWidget(self.btn_editar)
        linha.addWidget(self.btn_duplicar)
        linha.addStretch(1)
        linha.addWidget(fechar)
        lay = QVBoxLayout(self)
        for w in (self.arvore, dica, self.lbl_erro):
            lay.addWidget(w)
        lay.addLayout(linha)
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
        for t in tipos:
            if t.classe not in grupos:
                g = grupos[t.classe] = QTreeWidgetItem(a, [nomes[t.classe]])
                g.setFlags(Qt.ItemFlag.ItemIsEnabled)
                g.setFirstColumnSpanned(True)
                g.setExpanded(True)
            item = QTreeWidgetItem(grupos[t.classe], [t.nome, str(t.usos)])
            item.setData(0, _GUID, (t.classe, t.guid, t.nome))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if t.guid == selecionado:
                atual = item
        a.blockSignals(False)
        if atual is not None:
            a.setCurrentItem(atual)
            a.scrollToItem(atual)
        self._botoes()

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
        self.lbl_erro.setText("")
        try:
            novo = TP.duplicar(self._s, self._h, dado[1])
        except (TP.TipoInvalido, ModeloOcupado) as e:
            self.lbl_erro.setText(self._frase(e))
            return
        self._aplicar(None)
        self._recarregar(novo)

    def _renomear(self, item, coluna) -> None:
        dado = item.data(0, _GUID)
        if not dado:
            return
        classe, guid, antigo = dado
        texto = item.text(0).strip()
        self.lbl_erro.setText("")
        resumo = None
        try:
            if coluna == 0 and texto != antigo:
                resumo = TP.renomear(self._s, self._h, guid, texto)
                antigo = texto
        except (TP.TipoInvalido, ModeloOcupado) as e:
            self.lbl_erro.setText(self._frase(e))
        with self._s.ler() as f:
            usos = next((t.usos for t in TP.listar(f) if t.guid == guid), 0)
        self.arvore.blockSignals(True)  # sem refazer a lista: o editor da célula ainda está fechando
        item.setText(0, antigo)
        item.setText(1, str(usos))
        item.setData(0, _GUID, (classe, guid, antigo))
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
