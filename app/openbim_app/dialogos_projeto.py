# SPDX-License-Identifier: AGPL-3.0-or-later
"""Diálogos de abertura, recuperação, divergência e confirmação de projeto."""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMessageBox, QWidget


class AberturaCancelada(Exception):
    """Sinaliza que o usuário cancelou a abertura do projeto."""


@dataclass
class _PedidoDialogo:
    evento: threading.Event = field(default_factory=threading.Event)
    valor: object = None
    cancelado: bool = False


def confirmar_alteracoes_nao_salvas(parent: QWidget, nome_arquivo: str) -> str:
    """Pergunta se deseja salvar, descartar ou cancelar antes de fechar o projeto atual."""
    box = QMessageBox(
        QMessageBox.Icon.Warning,
        parent.tr("Alterações não salvas"),
        parent.tr("O projeto %1 tem alterações não salvas.").replace("%1", nome_arquivo),
        parent=parent,
    )
    box.setInformativeText(parent.tr("Deseja salvar antes de abrir outro projeto?"))
    btn_salvar = box.addButton(parent.tr("Salvar"), QMessageBox.ButtonRole.AcceptRole)
    btn_descartar = box.addButton(parent.tr("Descartar"), QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_salvar)
    box.exec()
    clicado = box.clickedButton()
    if clicado is btn_salvar:
        return "salvar"
    return "descartar" if clicado is btn_descartar else "cancelar"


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
        parent.tr("O projeto %1 está já aberto em outra janela.").replace("%1", ifc_nome),
        parent=parent,
    )
    box.setInformativeText(
        parent.tr("Deseja abrir uma cópia somente leitura? Alterações não poderão ser gravadas.")
    )
    btn_leitura = box.addButton(parent.tr("Abrir somente leitura"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(parent.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_leitura)
    box.exec()
    return box.clickedButton() is btn_leitura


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
        tam_txt = ""
        if ifc_path is not None and ifc_path.exists():
            tam = os.stat(ifc_path).st_size
            tam_txt = f"{tam / 1024.0:.1f}".replace(".", ",") + " KB" if tam >= 1024 else f"{tam} bytes"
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
