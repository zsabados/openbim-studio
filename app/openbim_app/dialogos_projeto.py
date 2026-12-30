# SPDX-License-Identifier: AGPL-3.0-or-later
"""Diálogos de abertura, recuperação, divergência e confirmação de projeto."""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)


class AberturaCancelada(Exception):
    """Sinaliza que o usuário cancelou a abertura do projeto."""


@dataclass
class _PedidoDialogo:
    evento: threading.Event = field(default_factory=threading.Event)
    valor: object = None
    cancelado: bool = False


def _formatar_tamanho_bytes(tam: int) -> str:
    return f"{tam / 1024.0:.1f}".replace(".", ",") + " KB" if tam >= 1024 else f"{tam} bytes"


def confirmar_alteracoes_nao_salvas(
    parent: QWidget, nome_arquivo: str, *, pergunta: str | None = None
) -> str:
    """Pergunta se deseja salvar, descartar ou cancelar antes de fechar o projeto atual."""
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Alterações não salvas"),
        parent.tr("O projeto %1 tem alterações não salvas.").replace("%1", nome_arquivo),
        parent=parent,
    )
    box.setInformativeText(pergunta or parent.tr("Deseja salvar antes de abrir outro projeto?"))
    btn_salvar = box.addButton(parent.tr("Salvar"), QMessageBox.ButtonRole.AcceptRole)
    btn_descartar = box.addButton(parent.tr("Descartar"), QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_salvar)
    box.exec()
    clicado = box.clickedButton()
    if clicado is btn_salvar:
        return "salvar"
    return "descartar" if clicado is btn_descartar else "cancelar"


def confirmar_substituir_obim_antigo(parent: QWidget, obim_nome: str) -> str:
    """Confirma substituicao do .obim antigo apos abrir sem ele, oferecendo Salvar como."""
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Substituir documentação antiga"),
        parent.tr("O arquivo %1 já existe com a documentação da versão anterior do modelo.").replace("%1", obim_nome),
        parent=parent,
    )
    box.setInformativeText(
        parent.tr("Ao substituir, o arquivo atual será guardado em %1.").replace("%1", f"{obim_nome}.bak")
    )
    btn_sub = box.addButton(parent.tr("Substituir"), QMessageBox.ButtonRole.AcceptRole)
    btn_como = box.addButton(parent.tr("Salvar como..."), QMessageBox.ButtonRole.ActionRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_sub)
    box.exec()
    clicado = box.clickedButton()
    if clicado is btn_sub:
        return "substituir"
    return "salvar_como" if clicado is btn_como else "cancelar"


def dialogo_erro_salvar(parent: QWidget, mensagem: str) -> bool:
    """Exibe erro claro ao salvar e oferece Salvar como."""
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Erro ao salvar projeto"),
        mensagem,
        parent=parent,
    )
    btn_como = box.addButton(parent.tr("Salvar como..."), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_como)
    box.exec()
    return box.clickedButton() is btn_como


def dialogo_ifc_alterado_na_sessao(
    parent: QWidget, ifc_nome: str, tamanho: int, mtime_ns: int, *, sujo: bool = False
) -> str:
    """Informa que o IFC mudou durante a sessao e oferece Salvar no IFC novo, Salvar como ou Cancelar."""
    data_txt = datetime.fromtimestamp(mtime_ns / 1e9).strftime("%d/%m/%Y %H:%M")
    tam_txt = _formatar_tamanho_bytes(tamanho)
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Modelo alterado fora do programa"),
        parent.tr("O arquivo %1 (%2, modificado em %3) foi alterado fora do programa durante esta sessão.")
        .replace("%1", ifc_nome)
        .replace("%2", tam_txt)
        .replace("%3", data_txt),
        parent=parent,
    )
    box.setInformativeText(
        parent.tr(
            "Salvar no IFC novo grava o modelo deste programa por cima. A versão de fora fica guardada em %1."
        ).replace("%1", f"{ifc_nome}.bak")
        if sujo
        else parent.tr("Escolha como deseja salvar suas alterações.")
    )
    btn_novo = box.addButton(parent.tr("Salvar no IFC novo"), QMessageBox.ButtonRole.AcceptRole)
    btn_como = box.addButton(parent.tr("Salvar como..."), QMessageBox.ButtonRole.ActionRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_novo)
    box.exec()
    clicado = box.clickedButton()
    if clicado is btn_novo:
        return "salvar_ifc_novo"
    return "salvar_como" if clicado is btn_como else "cancelar"


def confirmar_salvar_como_ifc_atual(parent: QWidget, ifc_nome: str) -> bool:
    """Avisa que Salvar como copiará o arquivo IFC atual do disco e pede confirmação."""
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Copiar modelo atual do disco"),
        parent.tr(
            "O arquivo %1 foi alterado fora do programa. "
            "Ao continuar, o Salvar como copiará o modelo como está agora no disco."
        ).replace("%1", ifc_nome),
        parent=parent,
    )
    box.setInformativeText(parent.tr("Deseja continuar com a cópia?"))
    btn_cont = box.addButton(parent.tr("Continuar"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_cont)
    box.exec()
    return box.clickedButton() is btn_cont


def dialogo_d6_orfao(parent: QWidget, ifc_nome: str, obim_nome: str) -> bool:
    """Informa que o arquivo IFC do .obim não foi encontrado e oferece localizá-lo."""
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Arquivo de modelo não encontrado"),
        parent.tr("O arquivo %1 não foi encontrado ao lado de %2.")
        .replace("%1", ifc_nome)
        .replace("%2", obim_nome),
        parent=parent,
    )
    btn_loc = box.addButton(parent.tr("Localizar o arquivo IFC..."), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_loc)
    box.exec()
    return box.clickedButton() is btn_loc


def dialogo_projeto_travado(parent: QWidget, ifc_nome: str) -> bool:
    """Informa que o projeto está travado e oferece abrir somente leitura."""
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Projeto em uso"),
        parent.tr("O projeto %1 já está aberto em outra janela.").replace("%1", ifc_nome),
        parent=parent,
    )
    box.setInformativeText(
        parent.tr("Deseja abrir somente para leitura? Alterações não poderão ser gravadas.")
    )
    btn_leitura = box.addButton(parent.tr("Abrir somente leitura"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_leitura)
    box.exec()
    return box.clickedButton() is btn_leitura


def dialogo_recente_ausente(parent: QWidget, caminho: str) -> bool:
    """Informa que o arquivo recente não existe mais e oferece removê-lo da lista."""
    nome = Path(caminho).name or str(caminho)
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Arquivo não encontrado"),
        parent.tr("O arquivo %1 não foi encontrado.").replace("%1", nome),
        parent=parent,
    )
    box.setInformativeText(
        parent.tr("O caminho %1 não existe mais. Deseja removê-lo da lista de recentes?").replace("%1", str(caminho))
    )
    btn_remover = box.addButton(parent.tr("Remover da lista"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(parent.tr("Manter"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_remover)
    box.exec()
    return box.clickedButton() is btn_remover


class PonteDialogosAbertura(QObject):
    """Ponte segura entre a thread de abertura e os diálogos na thread da UI."""

    _pedir_recuperacao = Signal(str, object)
    _pedir_divergencia = Signal(object, object)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._parent = parent
        self._lock = threading.Lock()
        self._pendentes: list[_PedidoDialogo] = []
        self._caixas: list[QMessageBox] = []
        self._pedir_recuperacao.connect(self._mostrar_recuperacao)
        self._pedir_divergencia.connect(self._mostrar_divergencia)

    def _solicitar(self, sinal, argumento: object) -> object:
        pedido = _PedidoDialogo()
        with self._lock:
            self._pendentes.append(pedido)
        sinal.emit(argumento, pedido)
        pedido.evento.wait()
        if pedido.cancelado:
            raise AberturaCancelada("Abertura cancelada pelo usuário.")
        return pedido.valor

    def perguntar_recuperacao(self, mensagem: str) -> bool:
        """Solicita confirmação de recuperação na UI a partir da thread de trabalho."""
        return bool(self._solicitar(self._pedir_recuperacao, mensagem))

    def escolher_divergencia(self, classificacao: object) -> str:
        """Solicita escolha de divergência D2 na UI a partir da thread de trabalho."""
        return str(self._solicitar(self._pedir_divergencia, classificacao))

    def cancelar_pendentes(self) -> None:
        """Desbloqueia diálogos pendentes em caso de fechamento da janela."""
        for box in list(self._caixas):
            box.close()
        with self._lock:
            for pedido in self._pendentes:
                pedido.cancelado = True
                pedido.evento.set()
            self._pendentes.clear()

    def _abrir_caixa(self, box: QMessageBox, pedido: _PedidoDialogo, mapeamento: dict) -> None:
        def _ao_terminar(_res: int) -> None:
            clicado = box.clickedButton()
            if clicado in mapeamento:
                pedido.valor = mapeamento[clicado]
            else:
                pedido.cancelado = True
            if box in self._caixas:
                self._caixas.remove(box)
            with self._lock:
                if pedido in self._pendentes:
                    self._pendentes.remove(pedido)
            pedido.evento.set()

        box.finished.connect(_ao_terminar)
        self._caixas.append(box)
        box.open()

    def _mostrar_recuperacao(self, mensagem: str, pedido: _PedidoDialogo) -> None:
        if pedido.evento.is_set():
            return
        box = QMessageBox(
            QMessageBox.Icon.Question, self._parent.tr("Recuperar trabalho"), mensagem, parent=self._parent
        )
        btn_sim = box.addButton(self._parent.tr("Sim"), QMessageBox.ButtonRole.YesRole)
        btn_nao = box.addButton(self._parent.tr("Não"), QMessageBox.ButtonRole.NoRole)
        box.addButton(self._parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_sim)
        self._abrir_caixa(box, pedido, {btn_sim: True, btn_nao: False})

    def _mostrar_divergencia(self, classificacao: object, pedido: _PedidoDialogo) -> None:
        if pedido.evento.is_set():
            return
        ifc_raw = getattr(classificacao, "ifc", None)
        ifc_path = Path(ifc_raw) if ifc_raw is not None else None
        ifc_nome = ifc_path.name if ifc_path is not None else self._parent.tr("modelo")
        tam_txt = _formatar_tamanho_bytes(os.stat(ifc_path).st_size) if ifc_path is not None and ifc_path.exists() else ""
        texto = (
            self._parent.tr("O arquivo %1, %2, foi alterado fora do programa.")
            .replace("%1", ifc_nome)
            .replace("%2", tam_txt)
            if tam_txt
            else self._parent.tr("O arquivo %1 foi alterado fora do programa.").replace("%1", ifc_nome)
        )
        box = QMessageBox(QMessageBox.Icon.Warning, self._parent.tr("Modelo alterado"), texto, parent=self._parent)
        box.setInformativeText(self._parent.tr("Escolha se deseja usar o arquivo .obim antigo ou abrir sem ele."))
        btn_usar = box.addButton(self._parent.tr("Usar .obim"), QMessageBox.ButtonRole.AcceptRole)
        btn_sem = box.addButton(self._parent.tr("Abrir sem .obim"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(self._parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_usar)
        self._abrir_caixa(box, pedido, {btn_usar: "usar_obim", btn_sem: "abrir_sem_obim"})


class _DelegateModeloProjeto(QStyledItemDelegate):
    """Pinta cada modelo com pílula selecionada (#E8F5FF / #9AD3FF), check e tag mono."""

    def __init__(self, parent: QWidget, obter_tag) -> None:
        super().__init__(parent)
        self._obter_tag = obter_tag

    def sizeHint(self, option, _index) -> QSize:
        return QSize(option.rect.width(), 36)

    def paint(self, painter: QPainter, option, index) -> None:
        from openbim_app.icones import pixmap as icone_pixmap
        from openbim_app.tema import FONTE_MONO

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(option.rect).adjusted(0.5, 1.0, -0.5, -1.0)
        selecionado = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selecionado:
            painter.setBrush(QColor("#E8F5FF"))
            painter.setPen(QPen(QColor("#9AD3FF"), 1))
            painter.drawRoundedRect(r, 6.0, 6.0)
            pm = icone_pixmap("check", 14, "destaque")
            painter.drawPixmap(int(r.left() + 10), int(r.center().y() - pm.height() / 2), pm)
        elif hover:
            painter.setBrush(QColor("#F7F7F7"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(r, 6.0, 6.0)

        modelo = index.data(Qt.ItemDataRole.UserRole)
        tag = self._obter_tag(modelo) if modelo is not None else ""
        f_tag = QFont(FONTE_MONO)
        f_tag.setPixelSize(11)
        larg_tag = QFontMetrics(f_tag).horizontalAdvance(tag) + 12 if tag else 0

        x_txt = int(r.left() + 34)
        w_txt = max(20, int(r.right() - 12 - larg_tag - x_txt))
        f_nome = QFont(option.font)
        f_nome.setPixelSize(12)
        f_nome.setWeight(QFont.Weight.DemiBold if selecionado else QFont.Weight.Normal)
        painter.setFont(f_nome)
        painter.setPen(QColor("#111111" if selecionado else "#222222"))
        nome = QFontMetrics(f_nome).elidedText(
            index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideRight, w_txt
        )
        painter.drawText(
            QRect(x_txt, int(r.top()), w_txt, int(r.height())),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            nome,
        )
        if tag:
            painter.setFont(f_tag)
            painter.setPen(QColor("#0D99FF" if selecionado else "#666666"))
            painter.drawText(
                QRect(int(r.right() - 12 - larg_tag), int(r.top()), larg_tag, int(r.height())),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                tag,
            )
        painter.restore()


class DialogoNovoProjeto(QDialog):
    """Escolha do modelo do projeto novo; vem marcado o do pais do sistema, senao o sem pais."""

    def __init__(self, modelos, regiao: str | None, idioma: str, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        from openbim_app import novo_projeto
        from openbim_app.icones import pixmap as icone_pixmap
        from openbim_app.tema import FONTE_MONO, cabecalho_dialogo

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setObjectName("dialogo_novo_projeto")
        self.setWindowTitle(self.tr("Novo projeto"))
        self.setFixedWidth(580)
        self._modelos = list(modelos)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)

        self.cabecalho = cabecalho_dialogo(self, self.tr("Novo projeto"), "plus", self.reject, raio=10)
        raiz.addWidget(self.cabecalho)

        corpo = QWidget(self)
        corpo.setStyleSheet("background: transparent;")
        cl = QVBoxLayout(corpo)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(0)

        cartao_lista = QFrame(corpo)
        cartao_lista.setObjectName("cartao_modelos")
        cartao_lista.setStyleSheet("QFrame#cartao_modelos { background: #FFFFFF; border: 1px solid #DCDCDC; border-radius: 8px; }")
        ll = QVBoxLayout(cartao_lista)
        ll.setContentsMargins(4, 4, 4, 4)
        ll.setSpacing(0)

        self.lista = QListWidget(cartao_lista)
        self.lista.setFrameShape(QFrame.Shape.NoFrame)
        self.lista.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lista.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.lista.setMouseTracking(True)
        self.lista.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lista.setStyleSheet("QListWidget { background: transparent; border: none; outline: 0; }")
        self.lista.setItemDelegate(_DelegateModeloProjeto(self.lista, self._tag_modelo))
        for m in self._modelos:
            item = QListWidgetItem(novo_projeto.texto(m.name, idioma))
            item.setData(Qt.ItemDataRole.UserRole, m)
            self.lista.addItem(item)
        regioes = [m.region for m in self._modelos]
        self.lista.setCurrentRow(
            regioes.index(regiao) if regiao in regioes and regiao else max(regioes.index(None), 0) if None in regioes else 0
        )
        self.lista.setFixedHeight(min(max(len(self._modelos), 1), 4) * 36)
        self.lista.itemDoubleClicked.connect(lambda _i: self.accept())
        self.lista.currentRowChanged.connect(lambda _r: self._atualizar_resumo_modelo())
        ll.addWidget(self.lista)
        cl.addLayout(self._linha(corpo, self.tr("Modelo"), cartao_lista, topo=True))

        cl.addSpacing(14)
        div = QFrame(corpo)
        div.setFixedHeight(1)
        div.setStyleSheet("background: #EFEFEF; border: none;")
        cl.addWidget(div)
        cl.addSpacing(14)

        cartao_un = QFrame(corpo)
        cartao_un.setObjectName("cartao_unidade_escala")
        cartao_un.setFixedHeight(36)
        cartao_un.setStyleSheet("QFrame#cartao_unidade_escala { background: #FFFFFF; border: 1px solid #DCDCDC; border-radius: 6px; }")
        ul = QHBoxLayout(cartao_un)
        ul.setContentsMargins(12, 0, 12, 0)
        ul.setSpacing(8)
        self._lbl_unidade_texto = QLabel(cartao_un)
        self._lbl_unidade_texto.setStyleSheet("font-size: 12px; color: #1E1E1E; background: transparent; border: none;")
        self._lbl_unidade_mono = QLabel(cartao_un)
        self._lbl_unidade_mono.setStyleSheet(f"font-family: '{FONTE_MONO}'; font-size: 11px; color: #666666; background: transparent; border: none;")
        ul.addWidget(self._lbl_unidade_texto)
        ul.addStretch(1)
        ul.addWidget(self._lbl_unidade_mono)
        cl.addLayout(self._linha(corpo, self.tr("Unidade e escala"), cartao_un))

        cl.addSpacing(12)

        cartao_arq = QFrame(corpo)
        cartao_arq.setObjectName("cartao_arquivo_inicial")
        cartao_arq.setStyleSheet("QFrame#cartao_arquivo_inicial { background: #FFFFFF; border: 1px solid #DCDCDC; border-radius: 6px; }")
        al = QVBoxLayout(cartao_arq)
        al.setContentsMargins(12, 9, 12, 9)
        al.setSpacing(3)
        arq_topo = QHBoxLayout()
        arq_topo.setContentsMargins(0, 0, 0, 0)
        arq_topo.setSpacing(7)
        ic_arq = QLabel(cartao_arq)
        ic_arq.setPixmap(icone_pixmap("sheet", 14, "destaque"))
        ic_arq.setStyleSheet("background: transparent; border: none;")
        lbl_par = QLabel(self.tr("%1.ifc + %1.obim").replace("%1", self.tr("Sem nome")), cartao_arq)
        lbl_par.setStyleSheet(f"font-family: '{FONTE_MONO}'; font-size: 11.5px; font-weight: 600; color: #1A1A1A; background: transparent; border: none;")
        arq_topo.addWidget(ic_arq, 0, Qt.AlignmentFlag.AlignVCenter)
        arq_topo.addWidget(lbl_par, 0, Qt.AlignmentFlag.AlignVCenter)
        arq_topo.addStretch(1)
        al.addLayout(arq_topo)
        lbl_sub = QLabel(self.tr("Abre pronto para modelar; escolha nome e pasta ao salvar (Ctrl+S)."), cartao_arq)
        lbl_sub.setStyleSheet("font-size: 11px; color: #666666; background: transparent; border: none;")
        al.addWidget(lbl_sub)
        cl.addLayout(self._linha(corpo, self.tr("Arquivo inicial"), cartao_arq, topo=True))
        raiz.addWidget(corpo)

        self._rodape = QWidget(self)
        self._rodape.setStyleSheet("background: transparent;")
        rl = QHBoxLayout(self._rodape)
        rl.setContentsMargins(20, 12, 20, 12)
        rl.setSpacing(8)
        self.botao_cancelar = QPushButton(self.tr("Cancelar"), self._rodape)
        self.botao_cancelar.setObjectName("btn_cancelar")
        self.botao_cancelar.setFixedHeight(32)
        self.botao_cancelar.setAutoDefault(False)
        self.botao_cancelar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.botao_cancelar.setStyleSheet(
            "QPushButton { background: #FFFFFF; color: #1A1A1A; border: 1px solid #DCDCDC; border-radius: 6px; padding: 0 18px; font-size: 12px; font-weight: 500; }"
            "QPushButton:hover { background: #F5F5F5; }"
        )
        self.botao_criar = QPushButton(self.tr("Criar"), self._rodape)
        self.botao_criar.setObjectName("btn_criar")
        self.botao_criar.setFixedHeight(32)
        self.botao_criar.setDefault(True)
        self.botao_criar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.botao_criar.setStyleSheet(
            "QPushButton { background: #0D99FF; color: #FFFFFF; border: none; border-radius: 6px; padding: 0 20px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background: #0B87E3; } QPushButton:pressed { background: #0975C7; }"
        )
        self.botao_criar.clicked.connect(self.accept)
        self.botao_cancelar.clicked.connect(self.reject)
        rl.addWidget(self.botao_cancelar)
        rl.addStretch(1)
        rl.addWidget(self.botao_criar)
        raiz.addWidget(self._rodape)

        self._atualizar_resumo_modelo()
        self.setFixedSize(580, raiz.sizeHint().height())

    def _linha(self, pai: QWidget, rotulo: str, controle: QWidget, *, topo: bool = False) -> QHBoxLayout:
        hl = QHBoxLayout()
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        lbl = QLabel(rotulo, pai)
        lbl.setFixedWidth(128)
        lbl.setStyleSheet("font-size: 12.5px; color: #555555; background: transparent; border: none;")
        if topo:
            lbl.setContentsMargins(0, 10, 0, 0)
        alinh = Qt.AlignmentFlag.AlignLeft | (Qt.AlignmentFlag.AlignTop if topo else Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(lbl, 0, alinh)
        hl.addWidget(controle, 1)
        return hl

    def _tag_modelo(self, modelo) -> str:
        return f"{modelo.region} · {modelo.schema}" if modelo.region else self.tr("Sem região · %1").replace("%1", modelo.schema)

    def _atualizar_resumo_modelo(self) -> None:
        if not self._modelos or self.lista.currentRow() < 0:
            return
        m = self.modelo_escolhido()
        nomes = {
            "m": self.tr("Metros"),
            "cm": self.tr("Centímetros"),
            "mm": self.tr("Milímetros"),
            "dm": self.tr("Decímetros"),
            "km": self.tr("Quilômetros"),
        }
        un_ifc = {"MILLIMETRE": "mm", "METRE": "m"}.get(m.length_unit, m.length_unit.lower())
        escala = m.plan_views.get("scale", "1:50")
        self._lbl_unidade_texto.setText(
            self.tr("%1 (exibição) · Escala %2").replace("%1", nomes.get(m.display_unit, m.display_unit)).replace("%2", escala)
        )
        self._lbl_unidade_mono.setText(f"{m.display_unit} · {escala} · {un_ifc}")

    def paintEvent(self, _ev) -> None:
        from openbim_app.tema import TOKENS

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        caminho = QPainterPath()
        caminho.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10.0, 10.0)
        p.save()
        p.setClipPath(caminho)
        p.fillRect(self.rect(), QColor(TOKENS["bg-canvas"]))
        y_rod = self._rodape.y()
        p.fillRect(QRectF(0, y_rod, w, h - y_rod), QColor("#F7F7F7"))
        p.setPen(QPen(QColor("#EAEAEA"), 1))
        p.drawLine(1, y_rod, w - 2, y_rod)
        p.restore()
        p.setPen(QPen(QColor(TOKENS["border-control"]), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(caminho)
        p.end()

    def modelo_escolhido(self):
        return self._modelos[self.lista.currentRow()]
