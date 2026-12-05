# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel lateral 'Visibilidade' (QDockWidget) para controle de exibicao e transparencia."""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDockWidget, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QSlider, QVBoxLayout, QWidget,
)

from openbim_app.nomes_classes import nome_classe_pt
from openbim_app.visibilidade import Visibilidade

_LIMITE_OCULTOS = 500


class PainelVisibilidade(QDockWidget):
    """Painel para ocultar, isolar, ajustar transparencia e inspecionar ocultos."""

    mudou = Signal()

    def __init__(
        self,
        visibilidade: Visibilidade,
        elementos: Mapping[str, tuple[str, str]],
        parent=None,
    ) -> None:
        super().__init__(self.tr("Visibilidade"), parent)
        self.setObjectName("PainelVisibilidade")
        self._visibilidade = visibilidade
        self._elementos = elementos
        self._selecao: tuple[str, ...] = ()

        conteudo = QWidget(self)
        layout = QVBoxLayout(conteudo)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        linha_acoes = QHBoxLayout()
        linha_acoes.setSpacing(4)
        self.btn_ocultar = QPushButton(self.tr("Ocultar seleção"), conteudo)
        self.btn_isolar = QPushButton(self.tr("Isolar seleção"), conteudo)
        self.btn_redefinir = QPushButton(self.tr("Redefinir"), conteudo)
        linha_acoes.addWidget(self.btn_ocultar)
        linha_acoes.addWidget(self.btn_isolar)
        linha_acoes.addWidget(self.btn_redefinir)
        layout.addLayout(linha_acoes)

        self._lbl_transp = QLabel(conteudo)
        layout.addWidget(self._lbl_transp)

        self.slider_transp = QSlider(Qt.Orientation.Horizontal, conteudo)
        self.slider_transp.setMinimum(10)
        self.slider_transp.setMaximum(100)
        self.slider_transp.setValue(100)
        layout.addWidget(self.slider_transp)

        layout.addWidget(QLabel(self.tr("Ocultos"), conteudo))

        self.lista_ocultos = QListWidget(conteudo)
        layout.addWidget(self.lista_ocultos, 1)

        self.lbl_motivo = QLabel(conteudo)
        self.lbl_motivo.setWordWrap(True)
        layout.addWidget(self.lbl_motivo)

        self.btn_mostrar = QPushButton(self.tr("Mostrar este"), conteudo)
        layout.addWidget(self.btn_mostrar)

        self.setWidget(conteudo)

        self.btn_ocultar.clicked.connect(self._ao_ocultar)
        self.btn_isolar.clicked.connect(self._ao_isolar)
        self.btn_redefinir.clicked.connect(self._ao_redefinir)
        self.btn_mostrar.clicked.connect(self._ao_mostrar_este)
        self.slider_transp.valueChanged.connect(self._ao_mudar_transparencia)
        self.lista_ocultos.currentItemChanged.connect(self._ao_mudar_item_atual)

        self.definir_selecao(())
        self.atualizar()

    def _atualizar_rotulo_transp(self, valor: int) -> None:
        self._lbl_transp.setText(f"{self.tr('Transparência')}: {valor}%")

    def _sincronizar_slider(self) -> None:
        if self._selecao:
            transp = self._visibilidade.transparentes()
            valores = {round(transp.get(g, 1.0) * 100) for g in self._selecao}
            valor = next(iter(valores)) if len(valores) == 1 else 100
            valor = max(10, min(100, valor))
        else:
            valor = 100

        self.slider_transp.blockSignals(True)
        try:
            self.slider_transp.setValue(valor)
        finally:
            self.slider_transp.blockSignals(False)
        self._atualizar_rotulo_transp(valor)

    def definir_selecao(self, guids: Iterable[str]) -> None:
        """Atualiza a selecao atual e habilita os controles correspondentes."""
        self._selecao = tuple(guids)
        tem_selecao = bool(self._selecao)
        self.btn_ocultar.setEnabled(tem_selecao)
        self.btn_isolar.setEnabled(tem_selecao)
        self.slider_transp.setEnabled(tem_selecao)
        self._sincronizar_slider()

    def atualizar(self) -> None:
        """Sincroniza a lista de ocultos e os botoes com o estado da visibilidade."""
        self.btn_redefinir.setEnabled(self._visibilidade.alterada())

        itens = []
        for guid in self._visibilidade.ocultos():
            nome, classe = self._elementos.get(guid, (guid, ""))
            itens.append((nome, classe, guid))
        itens.sort(key=lambda item: (item[0].casefold(), item[0], item[2]))

        self.lista_ocultos.clear()
        for nome, classe, guid in itens[:_LIMITE_OCULTOS]:
            item = QListWidgetItem(f"{nome} · {nome_classe_pt(classe)}")
            item.setData(Qt.ItemDataRole.UserRole, guid)
            self.lista_ocultos.addItem(item)

        restante = len(itens) - _LIMITE_OCULTOS
        if restante > 0:
            aviso = QListWidgetItem(f"… e mais {restante} ocultos")
            aviso.setFlags(aviso.flags() & ~Qt.ItemFlag.ItemIsSelectable & ~Qt.ItemFlag.ItemIsEnabled)
            self.lista_ocultos.addItem(aviso)

        self._ao_mudar_item_atual(self.lista_ocultos.currentItem())
        self._sincronizar_slider()

    def _ao_mudar_item_atual(
        self,
        atual: QListWidgetItem | None,
        _anterior: QListWidgetItem | None = None,
    ) -> None:
        guid = atual.data(Qt.ItemDataRole.UserRole) if atual is not None else None
        if not guid:
            self.lbl_motivo.setText("")
            self.btn_mostrar.setEnabled(False)
            return
        motivos = self._visibilidade.motivos(guid)
        self.lbl_motivo.setText("\n".join(m.texto for m in motivos))
        self.btn_mostrar.setEnabled(True)

    def _ao_ocultar(self) -> None:
        if not self._selecao:
            return
        self._visibilidade.ocultar_elementos(self._selecao)
        self.atualizar()
        self.mudou.emit()

    def _ao_isolar(self) -> None:
        if not self._selecao:
            return
        self._visibilidade.isolar(self._selecao)
        self.atualizar()
        self.mudou.emit()

    def _ao_redefinir(self) -> None:
        self._visibilidade.redefinir()
        self.atualizar()
        self.mudou.emit()

    def _ao_mudar_transparencia(self, valor: int) -> None:
        self._atualizar_rotulo_transp(valor)
        if not self._selecao:
            return
        self._visibilidade.definir_transparencia(self._selecao, valor / 100.0)
        self.atualizar()
        self.mudou.emit()

    def _ao_mostrar_este(self) -> None:
        item = self.lista_ocultos.currentItem()
        guid = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not guid:
            return
        classe = self._elementos[guid][1]
        for motivo in self._visibilidade.motivos(guid):
            if motivo.codigo == "categoria_oculta":
                self._visibilidade.mostrar_categoria(classe)
            elif motivo.codigo == "elemento_oculto":
                self._visibilidade.mostrar_elementos([guid])
            elif motivo.codigo == "isolamento":
                self._visibilidade.limpar_isolamento()
        self.atualizar()
        self.mudou.emit()
