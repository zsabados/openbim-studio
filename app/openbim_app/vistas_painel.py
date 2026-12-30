# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seção VISTAS do Navegador do projeto (F2-S13-V01 e V03): Plantas, Forros, Cortes e 3D, acima do MODELO (e V11)."""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QSizePolicy, QSplitter, QStyle, QStyledItemDelegate, QToolTip, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from openbim_app import desenho2d, registro, vistas_ifc
from openbim_app.icones import icone
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import TOKENS, MenuV4, faixa_secao

_DADO = Qt.ItemDataRole.UserRole  # ("vista", gid, tipo) ou ("sem", gid do pavimento, nome)


def _normalizar(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()


def ler(arquivo, editavel: bool) -> tuple:
    """(vistas, pavimentos sem planta) do IFC, como os menus de Vista; quem chama segura o `ler()` da sessão."""
    vistas = vistas_ifc.listar_vistas(arquivo)
    sem = [(p.GlobalId, p.Name or p.GlobalId)
           for p in vistas_ifc.pavimentos_sem_planta(arquivo)] if editavel else []
    return tuple(vistas), tuple(sem)


def usos(arquivo, lateral, gid) -> tuple:
    """(pranchas que mostram a vista, no IFC ou no `.obim`; desenhos 2D dela)."""
    pranchas = {p["numero"] for p in vistas_ifc.listar_pranchas(arquivo) if gid in p["vistas"]}
    pranchas |= {o["sheet"] for o in (lateral.obter("viewports", i) for i in lateral.ids("viewports")) if o.get("view_guid") == gid}
    return len(pranchas), len(desenho2d.desenhos_da_vista(arquivo.by_guid(gid)))


def _nome(vista: dict) -> str:
    nome = vista.get("nome")
    return nome if isinstance(nome, str) and nome.strip() else vista["gid"]


class _Delegate(QStyledItemDelegate):
    """A linha da vista aberta é pintada pela árvore: aqui ela não leva fundo de seleção nem de mouse por cima."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        dado = index.data(_DADO)
        if self.parent().aberta(index):
            option.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
            option.palette.setColor(QPalette.ColorRole.Text, QColor("#FFFFFF"))
            option.palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        elif dado and dado[0] == "sem":
            option.font.setItalic(True)
            if not (option.state & QStyle.StateFlag.State_Selected):
                option.palette.setColor(QPalette.ColorRole.Text, QColor("#8C8C8C"))

    def setModelData(self, editor, model, index) -> None:  # a linha só muda quando o IFC mudar
        self.parent().renomeado.emit(index.data(_DADO)[1], editor.text())


class _Arvore(QTreeWidget):
    abrir = Signal(QTreeWidgetItem)
    renomeado = Signal(str, str)  # gid, texto do campo
    comando = Signal(int, str)  # Qt.Key (F2, D de Ctrl+D, Delete), gid
    editor_fechado = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ativa = None  # gid da vista na aba da frente
        self._altura = 0
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # como a busca: não rouba as teclas do desenho
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setItemDelegate(_Delegate(self))
        self.setStyleSheet("QTreeView { show-decoration-selected: 0; }")
        self.itemDoubleClicked.connect(lambda i, _c: self.abrir.emit(i))
        for sinal in (self.itemExpanded, self.itemCollapsed):
            sinal.connect(lambda _i: self.ajustar())  # a altura segue o que está aberto

    def aberta(self, index) -> bool:
        dado = index.data(_DADO)
        return bool(dado) and dado[0] == "vista" and dado[1] == self.ativa

    def drawRow(self, pintor, opcao, index) -> None:
        if self.aberta(index):
            pintor.save()
            pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
            caminho = QPainterPath()
            caminho.addRoundedRect(QRectF(opcao.rect).adjusted(3, 1, -3, -1), 5, 5)
            pintor.fillPath(caminho, QColor(TOKENS["accent-solid"]))
            pintor.restore()
        super().drawRow(pintor, opcao, index)

    @staticmethod
    def _atalho(ev) -> bool:
        mods = ev.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if ev.key() == Qt.Key.Key_D:
            return mods == Qt.KeyboardModifier.ControlModifier
        return ev.key() in (Qt.Key.Key_F2, Qt.Key.Key_Delete) and mods == Qt.KeyboardModifier.NoModifier

    def event(self, ev) -> bool:
        # aceito mesmo sem vista escolhida: um segundo Del não pode cair na peça selecionada no desenho
        if ev.type() == QEvent.Type.ShortcutOverride and self._atalho(ev):
            ev.accept()
            return True
        return super().event(ev)

    def closeEditor(self, editor, hint) -> None:
        super().closeEditor(editor, hint)
        self.editor_fechado.emit()

    def keyPressEvent(self, ev) -> None:
        if self.state() == QAbstractItemView.State.EditingState:
            return super().keyPressEvent(ev)  # Enter e Ctrl+D sobem do campo de nome: não abrem nem duplicam
        if self._atalho(ev):
            item = self.currentItem()
            a_vista = item is not None and not item.isHidden() and item.parent() is not None and item.parent().isExpanded()
            dado = item.data(0, _DADO) if a_vista else None  # nunca mexe em linha que não se vê
            if dado and dado[0] == "vista":
                self.comando.emit(ev.key(), dado[1])
            return
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentItem() is not None:
            return self.abrir.emit(self.currentItem())
        super().keyPressEvent(ev)

    def ajustar(self) -> None:
        """Pede a altura das linhas à mostra e encolhe até 3; o resto rola e o divisor pode dar mais."""
        linhas, item = 0, self.topLevelItem(0)
        while item is not None:
            linhas, item = linhas + (not item.isHidden()), self.itemBelow(item)
        alto = max(self.sizeHintForRow(0), 24)
        self._altura = linhas * alto + 4
        self.setMinimumHeight(min(linhas, 3) * alto + 4)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        return QSize(200, self._altura)


class PainelVistas(QWidget):
    abrir_pedido = Signal(object)  # o dicionário da vista, já lido: abrir não espera a sessão
    criar_pedido = Signal(str, str)  # gid e nome do pavimento sem planta
    renomear_pedido = Signal(str, str)  # gid e nome novo, já conferido
    duplicar_pedido = Signal(str)
    apagar_pedido = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.editavel = lambda: False  # a janela diz se a edição está ligada
        self._pendente = None  # lista que chegou com o campo de nome aberto
        self._dados = None
        self._termo = ""
        self.revelar = None  # gid recém-criado: a lista rola até ele uma vez
        self._altura_usuario = None  # escolhida arrastando a divisória
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.arvore = _Arvore(self)
        self.arvore.abrir.connect(self._abrir)
        self.arvore.renomeado.connect(self._renomear)
        self.arvore.comando.connect(self._comando)
        for sinal in (self.arvore.itemExpanded, self.arvore.itemCollapsed):
            sinal.connect(lambda _i: QTimer.singleShot(0, self, self._repartir))
        self.arvore.editor_fechado.connect(lambda: QTimer.singleShot(0, self, self._aplicar_pendente))
        self.arvore.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.arvore.customContextMenuRequested.connect(self._abrir_menu)
        layout.addWidget(faixa_secao(self.tr("Vistas"), self))
        layout.addWidget(self.arvore)
        layout.addWidget(faixa_secao(self.tr("Modelo"), self))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.hide()

    def limpar(self) -> None:
        self._dados, self._termo, self._pendente = None, "", None
        self.arvore.clear()
        self.hide()

    def gravar_pendente(self):
        """Entrega o campo de nome aberto: Ctrl+S e fechar não tiram o foco dele. Nome recusado: campo fica, devolve a frase."""
        a = self.arvore
        if a.state() == QAbstractItemView.State.EditingState and (campo := a.indexWidget(a.currentIndex())):
            if aviso := self._aviso_nome(a.currentItem().data(0, _DADO)[1], campo.text().strip()):
                return aviso
            a.commitData(campo)
            a.closeEditor(campo, QStyledItemDelegate.EndEditHint.NoHint)

    def vista_marcada(self):
        """gid da vista que o usuário marcou por último (o foco ainda está na lista); None = não é vista."""
        a = self.arvore
        item = a.currentItem()
        if a.window().focusWidget() is not a or item is None or item.isHidden() or not item.parent() \
                or not item.parent().isExpanded():
            return None
        dado = item.data(0, _DADO)
        return dado[1] if dado and dado[0] == "vista" else None

    def _aplicar_pendente(self) -> None:
        if self._pendente is not None:
            dados, self._pendente = self._pendente, None
            self.definir(*dados)

    def definir(self, vistas: tuple, sem_planta: tuple) -> None:
        if self.arvore.state() == QAbstractItemView.State.EditingState:  # remontar fecharia o campo
            self._pendente = (vistas, sem_planta)
            return
        if (vistas, sem_planta) == self._dados:
            return
        self._dados = (vistas, sem_planta)
        a = self.arvore
        rolagem = a.verticalScrollBar().value()
        atual = a.currentItem().data(0, _DADO) if a.currentItem() is not None else None
        fechados = {a.topLevelItem(i).text(0) for i in range(a.topLevelItemCount()) if not a.topLevelItem(i).isExpanded()}
        a.clear()
        for tipo, titulo in (("PLANTA", self.tr("Plantas")), ("FORRO", self.tr("Forros")), ("CORTE", self.tr("Cortes")),
                             ("3D", self.tr("3D"))):
            folhas = [(_nome(v), ("vista", v["gid"], tipo)) for v in vistas if v.get("tipo") == tipo]
            if tipo == "PLANTA":
                folhas += [(nome, ("sem", gid, nome)) for gid, nome in sem_planta]
            elif not folhas:
                continue
            grupo = QTreeWidgetItem(a, [titulo])
            grupo.setFlags(Qt.ItemFlag.ItemIsEnabled)
            grupo.setIcon(0, icone({"PLANTA": "plan", "FORRO": "fo", "CORTE": "cut", "3D": "cube"}[tipo], 15, "repouso"))
            f_grupo = grupo.font(0)
            f_grupo.setWeight(QFont.Weight.Medium)
            grupo.setFont(0, f_grupo)
            grupo.setExpanded(titulo not in fechados)
            for nome, dado in folhas:
                item = QTreeWidgetItem(grupo, [nome])
                item.setData(0, _DADO, dado)
                if dado[0] == "vista":
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)  # só editItem abre (NoEditTriggers)
                else:
                    f_sem = item.font(0)
                    f_sem.setItalic(True)
                    item.setFont(0, f_sem)
                item.setToolTip(0, self.tr("Duplo clique para criar a planta") if dado[0] == "sem" else nome)
                if atual is not None and dado == tuple(atual):
                    a.setCurrentItem(item)
        self.marcar(a.ativa)
        self.filtrar(self._termo)
        a.verticalScrollBar().setValue(rolagem)
        self.show()

    def _itens(self):
        for i in range(self.arvore.topLevelItemCount()):
            grupo = self.arvore.topLevelItem(i)
            yield grupo, [grupo.child(j) for j in range(grupo.childCount())]

    def marcar(self, gid) -> None:
        """Linha azul cheia na vista da aba da frente (None = 3D)."""
        self.arvore.ativa = gid
        for _grupo, folhas in self._itens():
            for item in folhas:
                especie, alvo, tipo = item.data(0, _DADO)
                aberta = especie == "vista" and alvo == gid
                cor = "#FFFFFF" if aberta else "#8C8C8C" if especie == "sem" else None
                item.setData(0, Qt.ItemDataRole.ForegroundRole, QBrush(QColor(cor)) if cor else None)
                estado = "ativo" if aberta else "desativado" if especie == "sem" else "repouso"
                item.setIcon(0, icone({"CORTE": "cut", "3D": "cube", "FORRO": "fo"}.get(tipo, "plan"), 16, estado))
        self.arvore.viewport().update()

    def filtrar(self, termo: str) -> None:
        self._termo = termo
        termo = _normalizar(termo.strip())
        for grupo, folhas in self._itens():
            for item in folhas:
                item.setHidden(termo not in _normalizar(item.text(0)))
            grupo.setHidden(bool(termo) and all(i.isHidden() for i in folhas))
            if termo:
                grupo.setExpanded(True)
        self.arvore.ajustar()
        QTimer.singleShot(0, self, self._repartir)  # depois do leiaute, com a altura real

    def divisoria_movida(self, _pos: int, indice: int) -> None:
        if indice == 1:  # a de baixo da lista; só o arrasto do usuário chega aqui
            self._altura_usuario = self.parentWidget().sizes()[0]

    def _repartir(self) -> None:
        """O divisor não segue o sizeHint sozinho: dá à lista o que o usuário escolheu ou o que ela pede, até metade."""
        divisor = self.parentWidget()
        if not isinstance(divisor, QSplitter) or not self.isVisible():
            return
        partes = divisor.sizes()
        minimo = self.minimumSizeHint().height()
        alvo = min(self.sizeHint().height(), max(minimo, divisor.height() // 2))
        if self._altura_usuario is not None:
            piso = divisor.widget(1).minimumSizeHint().height() if partes[1] else 0  # não esconde o MODELO sozinho
            alvo = max(minimo, min(self._altura_usuario, partes[0] + partes[1] - piso))
            partes[0], partes[1] = alvo, max(0, partes[1] + partes[0] - alvo)
        elif len(partes) > 2 and partes[2] > 0:
            resto = max(0, sum(partes) - alvo)
            pastas = min(partes[2], max(88, resto * 36 // 100))
            partes = [alvo, max(0, resto - pastas), pastas]
        else:
            partes[0], partes[1] = alvo, max(0, partes[1] + partes[0] - alvo)
        divisor.setSizes(partes)
        gid, self.revelar = self.revelar, None
        if (item := self._item(gid)) is not None:
            self.arvore.scrollToItem(item)

    def _item(self, gid):
        return next((i for _g, folhas in self._itens() for i in folhas if i.data(0, _DADO)[:2] == ("vista", gid)), None)

    def _comando(self, tecla: int, gid: str) -> None:
        if not self.editavel():
            return
        if tecla == Qt.Key.Key_F2:
            self.arvore.editItem(self._item(gid), 0)
        else:
            (self.apagar_pedido if tecla == Qt.Key.Key_Delete else self.duplicar_pedido).emit(gid)

    def _renomear(self, gid: str, texto: str) -> None:
        nome = texto.strip()
        if nome == next((_nome(v) for v in self._dados[0] if v["gid"] == gid), None):
            return
        aviso = self._aviso_nome(gid, nome)
        if aviso is None:
            return self.renomear_pedido.emit(gid, nome)
        linha = self.arvore.visualItemRect(self._item(gid))
        onde = self.arvore.viewport().mapToGlobal(linha.bottomLeft())
        QTimer.singleShot(0, self, lambda: QToolTip.showText(onde, aviso, self.arvore))  # o fim da edição esconderia o balão

    def _aviso_nome(self, gid: str, nome: str):
        """Por que o nome não serve; None = serve."""
        if not nome:
            return self.tr("Dê um nome à vista.")
        if any(v["gid"] != gid and _nome(v).strip().casefold() == nome.casefold() for v in self._dados[0]):
            return self.tr("Já existe uma vista com este nome.")
        return None

    def menu(self, item):
        """Menu do botão direito da linha; None em grupo ou pavimento sem planta."""
        dado = item.data(0, _DADO) if item is not None else None
        if not dado or dado[0] != "vista":
            return None
        menu, gid, edita = MenuV4(self), dado[1], self.editavel()
        menu.addAction(self.tr("Abrir"), lambda: self._abrir(self._item(gid)))
        for texto, atalho, tecla in ((self.tr("Renomear"), "F2", Qt.Key.Key_F2), (self.tr("Duplicar"), "Ctrl+D", Qt.Key.Key_D),
                                     (self.tr("Apagar"), "Del", Qt.Key.Key_Delete)):
            acao = menu.addAction(f"{texto}\t{atalho}", lambda t=tecla: self._comando(t, gid))
            acao.setEnabled(edita)
            if tecla == Qt.Key.Key_Delete:
                acao.setProperty("perigo", True)
        return menu

    def _abrir_menu(self, pos) -> None:
        item = self.arvore.itemAt(pos)
        menu = self.menu(item)
        if menu is not None:
            self.arvore.setCurrentItem(item)
            menu.exec(self.arvore.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def _abrir(self, item) -> None:
        dado = item.data(0, _DADO)
        if not dado:
            return
        if dado[0] == "sem":
            self.criar_pedido.emit(dado[1], dado[2])
        else:
            self.abrir_pedido.emit(next(v for v in self._dados[0] if v["gid"] == dado[1]))


class Vistas3D(QObject):
    """A vista 3D salva na janela (V11): abrir leva a câmera da aba 3D; salvar e atualizar gravam o ângulo atual."""

    def __init__(self, janela):
        super().__init__(janela)
        self.j = janela
        self.gid = self.pendente = None  # a salva que a aba 3D mostra; a que espera o 1º lote

    def esquecer(self) -> None:
        self.gid = self.pendente = None

    def usar(self, gid) -> None:
        """None = 3D solto. Linha azul e painel seguem."""
        if gid is None:
            self.pendente = None
        self.gid = gid
        if self.j.abas.aba_3d_ativa():
            self.j.painel_modelo.painel_vistas.marcar(gid)
            self.j._ctrl_propriedades.aba_mudou(gid)

    def _situada(self) -> bool:
        """O deslocamento da cena vem no 1º lote; antes dele (carga ou recarga) o ângulo não se converte."""
        return self.j._vp_pronto or self.j._primeiro_lote_3d

    def abrir(self, gid) -> None:
        j, v = self.j, self.j.viewport_3d
        if j.projeto is None:
            return
        try:
            with j.projeto.sessao.ler(espera=0.5) as a:
                cam = vistas_ifc.ler_camera(a, gid, v._adaptador.deslocamento)
        except ModeloOcupado:
            if self.pendente == gid:
                return QTimer.singleShot(150, self, self.aplicar_pendente)
            return j._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        except (KeyError, ValueError) as exc:  # apagada, ou sem posição (IFC de fora)
            self.pendente = None
            registro.log.warning("Vista 3D não abre: %s", exc)
            return j._avisar_edicao(self.tr("Não dá para abrir esta vista 3D: ela não existe mais ou não tem posição."))
        j.abas.barra.setCurrentIndex(0)
        if self._situada():
            self.pendente = None
            v.aplicar_camera(cam)
            v.marcar_navegacao()
        else:
            self.pendente = gid
        self.usar(gid)

    def aplicar_pendente(self) -> None:
        if self.pendente and self.j.abas.aba_3d_ativa():
            self.abrir(self.pendente)
        elif self.pendente:  # saiu do 3D antes do 1º desenho: a vista não está mais aberta
            self.pendente = self.gid = None

    def _gravar(self, rotulo, mudar) -> None:
        """Um passo com o ângulo atual: `mudar(ifc, câmera, deslocamento)`."""
        if not self._situada():
            return self.j._avisar_edicao(self.tr("O 3D ainda está carregando, tente de novo."))
        cam, desl = self.j.viewport_3d.estado_camera(), self.j.viewport_3d._adaptador.deslocamento

        def passo(pr):
            with pr.sessao.escrever(espera=0.2) as esc, pr.historico.transacao(esc, rotulo=rotulo) as t:
                mudar(t.ifc, cam, desl)
        self.j._editar_vista(passo)

    def salvar(self) -> None:
        def mudar(f, cam, desl):
            usados = {(x["nome"] or "").casefold() for x in vistas_ifc.listar_vistas(f)}
            base = nome = self.tr("Vista 3D")
            n = 2
            while nome.casefold() in usados:
                nome, n = f"{base} ({n})", n + 1
            self.gid = vistas_ifc.criar_vista_3d(f, nome, cam, desl)
        self._gravar("Salvar vista 3D", mudar)
        self.j.painel_modelo.painel_vistas.revelar = self.gid  # a lista se remonta depois
        self.usar(self.gid)

    def atualizar(self, gid) -> None:
        self._gravar("Atualizar vista 3D", lambda f, cam, desl: vistas_ifc.atualizar_camera(f, gid, cam, desl))
