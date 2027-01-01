# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela principal: menus, barra de status, viewport 3D central e arrastar-e-soltar de .ifc."""

import logging
import math
import dataclasses
import itertools
import os
import re
import tempfile
import threading
import time
from collections import OrderedDict
from datetime import datetime
from functools import partial
import sys
from contextlib import contextmanager, nullcontext
from pathlib import Path

import numpy as np
import shiboken6
from PySide6.QtCore import QEvent, QLocale, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QTabWidget, QToolBar, QWidget,
)

from openbim_app import __version__, autosave, caminhos, unidades, vistas_ifc, estado_projeto as ep, gravacao_par, menu_linux, novo_projeto, obim_zip, registro
from openbim_app.abertura_thread import PonteAberturaProjeto
from openbim_app.exportar_ifc2x3 import exportar as exportar_ifc2x3
from openbim_app.arvore_painel import PainelModelo, mapa_elementos, montar_arvore_sessao
from openbim_app.atalhos import DespachanteAtalhos
from openbim_app.barra_superior import BarraMenuV4, BarraSuperior
from openbim_app.barra_estado import BarraEstadoStudio, texto_etapa
from openbim_app.caminhos import ErroCaminho
from openbim_app.camera_3d import EstadoCamera
from openbim_app.coluna_ferramentas import (
    ColunaFerramentas, DICA_ALINHAR, DICA_APARAR, DICA_COPIAR, DICA_ESPELHAR, DICA_GIRAR, DICA_MOVER,
)
from openbim_app.icones import icone
from openbim_app.cubo_vistas import FACES_PT, orientacao_preset
from openbim_app.dialogo_niveis import DialogoNiveis
from openbim_app import dialogo_tipos
from openbim_app.dialogo_eixos import DialogoEixos
from openbim_app.dialogo_preferencias import JanelaConfiguracoes
from openbim_app.dialogos_projeto import (
    AberturaCancelada,
    DialogoNovoProjeto,
    PonteDialogosAbertura,
    confirmar_alteracoes_nao_salvas,
    confirmar_salvar_como_ifc_atual,
    confirmar_substituir_obim_antigo,
    dialogo_d6_orfao,
    dialogo_erro_salvar,
    dialogo_ifc_alterado_na_sessao,
    dialogo_projeto_travado,
    dialogo_recente_ausente,
)
from openbim_app import edicao, eixos, niveis as nv, paredes
import ifcopenshell.util.unit as UU
from openbim_app.divergencia import IfcInvalido, LateralIncompativel
from openbim_app.gravacao_atomica import FalhaGravacao
from openbim_app.ifc_summary import IfcSummaryError, count_by_class, format_summary
from openbim_app.nomes_classes import NOMES_CLASSES_PT
from openbim_app.pecas_sem_desenho import listar_pecas_sem_desenho
from openbim_app.pecas_sem_desenho_ui import DialogoPecasSemDesenho
from openbim_app.preferencias import (
    MAX_RECENTES,
    DialogoEscolhaMouseInicial,
    carregar_preferencias,
    limpar_recentes,
    registrar_recente,
    salvar_preferencias,
)
from openbim_app.propriedades_ligacao import ControladorPropriedades
from openbim_app.propriedades_painel import PainelPropriedades
from openbim_app.sessao_modelo import ModeloOcupado
from openbim_app.tema import configurar_abas_dock_v4
from openbim_app.trava import ProjetoJaAberto
from openbim_app.viewport.painel_3d import PainelViewport3D
from openbim_app.vistas_abas import AbasVistas
from openbim_app import vistas_edicao, vistas_painel
from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_controle import ControladorVisibilidade, mapa_partes


def _eh_forro(el) -> bool:
    from openbim_app import pisos
    return pisos._eh(el, pisos.FORRO)


def precisa_confirmar_destravar_piso(historico, lajes, muros) -> list[str]:
    """D3: pisos com vinculo ativo movidos sem todas as paredes ligadas exigem confirmacao."""
    from openbim_app import pisos
    m_set = set(muros or ())
    afetados = []
    for g in lajes or ():
        v = pisos.ler_vinculo(historico, g)
        if v is not None and not v.solto and not (set(v.paredes) <= m_set):
            afetados.append(g)
    return afetados


def _ifc_paths(mime):
    """Caminhos locais de arquivos .ifc ou .obim presentes nos dados arrastados."""
    if not mime.hasUrls():
        return []
    paths = [os.path.normpath(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
    return [p for p in paths if p.lower().endswith((".ifc", ".obim"))]


def caminho_icone(plataforma: str | None = None, base: Path | None = None) -> Path | None:
    """Localiza o icone do OpenBIM Studio no repositorio ou nos pacotes (AppImage/Windows)."""
    import sys

    plat = sys.platform if plataforma is None else plataforma
    aqui = Path(__file__).resolve().parent if base is None else Path(base)
    app_dir = aqui.parent
    raiz = app_dir.parent
    candidatos = (
        [
            app_dir / "openbim-studio.ico",
            raiz / "packaging" / "windows" / "openbim-studio.ico",
            app_dir / "openbim-studio.png",
            raiz / "openbim-studio.png",
            raiz / "packaging" / "linux" / "openbim-studio.png",
        ]
        if plat == "win32"
        else [
            raiz / "openbim-studio.png",
            raiz / "packaging" / "linux" / "openbim-studio.png",
            app_dir / "openbim-studio.png",
        ]
    )
    return next((p for p in candidatos if p.is_file()), None)


def icone_aplicacao() -> QIcon:
    """Carrega o icone do OpenBIM Studio se disponivel."""
    caminho = caminho_icone()
    return QIcon(str(caminho)) if caminho is not None else QIcon()


FOLGA_CORTE_M = 5.0  # o corte novo passa do prédio em cima e embaixo


def _letras(n: int) -> str:
    """1 = A, 26 = Z, 27 = AA."""
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


class MainWindow(QMainWindow):
    _pavimento_ativo = None  # GlobalId do pavimento clicado na árvore; a seleção do 3D o desfaz
    _grav_fim = Signal(object)  # resultado da gravação da cópia (thread de trabalho -> interface)
    niveis_mudaram = Signal()  # lista de níveis (GlobalId, nome, cota) mudou: painel, Ctrl+Z, Ctrl+Y; nunca em peça

    def __init__(self, parent=None, *, mostrar_inicio: bool = False):
        super().__init__(parent)
        self._mostrar_inicio = bool(mostrar_inicio)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle(self.tr("OpenBIM Studio"))
        ic_app = icone_aplicacao()
        if not ic_app.isNull():
            self.setWindowIcon(ic_app)
        self.resize(1024, 700)
        self._profundidade_corte = None  # F2-V2D-B5: a última usada, em metros
        self.setAcceptDrops(True)
        self.show_error_dialogs = True  # testes desligam para não abrir diálogo
        self.last_error = None
        self._error_box = None
        self._resumo = ""
        self._caminho_ifc = None
        self.projeto = None
        self._lote_avulso_3d = False
        self._projeto_anterior = None
        self._camera_anterior = None
        self._geracao_abertura = 0
        self._abertura_em_curso = None
        self._abertura_s10 = None
        self._abertura_adiada = None
        self._contexto_abertura = None
        self._estado_inicial_pendente = None
        self._titulo_modificado = False
        self._sincronizando_pastas = False
        self._pecas_sem_desenho = []
        self._dialogo_sem_desenho = None
        self._dialogos_abertura = PonteDialogosAbertura(self)
        self._ponte_abertura = PonteAberturaProjeto(self)
        self._ponte_abertura.concluida.connect(self._ao_concluir_abertura)
        self._ponte_abertura.falhou.connect(self._ao_falhar_abertura)

        self.viewport_3d = PainelViewport3D(self)
        self.abas = AbasVistas(self.viewport_3d, self)
        self.setCentralWidget(self.abas)
        # Fora do widget central: a janela nativa do 3D nao a cobre.
        self.coluna_ferramentas = ColunaFerramentas(self)
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, self.coluna_ferramentas)
        self.coluna_ferramentas.definir_medir_disponivel(self.viewport_3d.motor_ativo() == "obimcore")
        self.coluna_ferramentas.ferramenta_escolhida.connect(self._ferramenta_escolhida)
        self.abas.barra.currentChanged.connect(self._ao_mudar_aba_vistas)  # C9: depois do AbasVistas trocar a pagina
        self.abas.aba_fechada.connect(self._ao_aba_fechada)
        if hasattr(self.viewport_3d, "ferramenta_mudou"):
            self.viewport_3d.ferramenta_mudou.connect(self._ao_mudar_ferramenta_3d)
        from openbim_app.viewport.parede_opcoes import BarraOpcoesParede
        self.barra_parede = BarraOpcoesParede()
        self._tb_parede = QToolBar(self)
        self._acao_barra_parede = self._tb_parede.addWidget(self.barra_parede)
        self._acao_barra_parede.setVisible(False)
        self._tb_parede.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_parede)
        self._tb_parede.setVisible(False)
        self.barra_parede.mudou.connect(self._barra_parede_mudou)
        from openbim_app.planta2d.piso_opcoes import BarraOpcoesPiso
        self.barra_piso = BarraOpcoesPiso()
        self._tb_piso = QToolBar(self)
        self._acao_barra_piso = self._tb_piso.addWidget(self.barra_piso)
        self._acao_barra_piso.setVisible(False)
        self._tb_piso.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_piso)
        self._tb_piso.setVisible(False)
        self.barra_piso.mudou.connect(self._barra_piso_mudou)
        self.barra_piso.confirmar.connect(self._confirmar_piso_contorno)
        self.barra_piso.cancelar.connect(self._cancelar_piso_contorno)
        from openbim_app.planta2d.forro_opcoes import BarraOpcoesForro
        self.barra_forro = BarraOpcoesForro()
        self._tb_forro = QToolBar(self)
        self._acao_barra_forro = self._tb_forro.addWidget(self.barra_forro)
        self._acao_barra_forro.setVisible(False)
        self._tb_forro.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_forro)
        self._tb_forro.setVisible(False)
        self.barra_forro.mudou.connect(lambda: self._barra_piso_mudou(self.barra_forro))
        self.barra_forro.confirmar.connect(self._confirmar_piso_contorno)  # valem para a ferramenta ativa
        self.barra_forro.cancelar.connect(self._cancelar_piso_contorno)
        self._forro_pendente = None  # furo/contorno pedido no painel antes de a planta de forro armar
        from openbim_app.planta2d.desenho2d_opcoes import BarraOpcoesDesenho2D
        self.barra_desenho2d = BarraOpcoesDesenho2D()
        self._tb_desenho2d = QToolBar(self)
        self._acao_barra_desenho2d = self._tb_desenho2d.addWidget(self.barra_desenho2d)
        self._acao_barra_desenho2d.setVisible(False)
        self._tb_desenho2d.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_desenho2d)
        self._tb_desenho2d.setVisible(False)
        # segunda instância: trocar o tipo do marcado não muda a escolha guardada da ferramenta
        self.barra_desenho2d_sel = BarraOpcoesDesenho2D()
        self._acao_barra_desenho2d_sel = self._tb_desenho2d.addWidget(self.barra_desenho2d_sel)
        self._acao_barra_desenho2d_sel.setVisible(False)
        self.barra_desenho2d_sel.mudou.connect(self._trocar_tipo_marcado)
        self.barra_desenho2d.mudou.connect(self._barra_desenho2d_mudou)
        from openbim_app.planta2d.rodape_opcoes import BarraOpcoesRodape
        self.barra_rodape = BarraOpcoesRodape()
        self._tb_rodape = QToolBar(self)
        self._acao_barra_rodape = self._tb_rodape.addWidget(self.barra_rodape)
        self._acao_barra_rodape.setVisible(False)
        self._tb_rodape.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_rodape)
        self._tb_rodape.setVisible(False)
        self.barra_rodape.mudou.connect(lambda: self._barra_piso_mudou(self.barra_rodape))
        from openbim_app.planta2d.estrutura_opcoes import BarraOpcoesPilar, BarraOpcoesViga
        self.barra_pilar = BarraOpcoesPilar()
        self._tb_pilar = QToolBar(self)
        self._acao_barra_pilar = self._tb_pilar.addWidget(self.barra_pilar)
        self._acao_barra_pilar.setVisible(False)
        self._tb_pilar.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_pilar)
        self._tb_pilar.setVisible(False)
        self.barra_pilar.inserir_xy_pedido.connect(self._inserir_pilar_xy)
        self.barra_viga = BarraOpcoesViga()
        self._tb_viga = QToolBar(self)
        self._acao_barra_viga = self._tb_viga.addWidget(self.barra_viga)
        self._acao_barra_viga.setVisible(False)
        self._tb_viga.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_viga)
        self._tb_viga.setVisible(False)
        from openbim_app.planta2d.esquadria_opcoes import BarraOpcoesEsquadria
        self.barra_esquadria = BarraOpcoesEsquadria()
        self._tb_esquadria = QToolBar(self)
        self._acao_barra_esquadria = self._tb_esquadria.addWidget(self.barra_esquadria)
        self._acao_barra_esquadria.setVisible(False)
        self._tb_esquadria.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_esquadria)
        self._tb_esquadria.setVisible(False)
        self.barra_esquadria.mudou.connect(self._barra_esquadria_mudou)
        from openbim_app.planta2d.edicao_ferramentas import BarraOpcoesEspelhar, BarraOpcoesMover
        self.barra_mover = BarraOpcoesMover()
        self._tb_mover = QToolBar(self)
        self._acao_barra_mover = self._tb_mover.addWidget(self.barra_mover)
        self._acao_barra_mover.setVisible(False)
        self._tb_mover.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_mover)
        self._tb_mover.setVisible(False)
        self.barra_espelhar = BarraOpcoesEspelhar()
        self._tb_espelhar = QToolBar(self)
        self._acao_barra_espelhar = self._tb_espelhar.addWidget(self.barra_espelhar)
        self._acao_barra_espelhar.setVisible(False)
        self._tb_espelhar.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tb_espelhar)
        self._tb_espelhar.setVisible(False)
        from openbim_app.opcoes_v4 import configurar_toolbar_opcoes
        for _tb in (
            self._tb_parede, self._tb_piso, self._tb_forro, self._tb_desenho2d,
            self._tb_rodape, self._tb_pilar, self._tb_viga, self._tb_esquadria,
            self._tb_mover, self._tb_espelhar,
        ):
            configurar_toolbar_opcoes(_tb)
        self._tb_selecao = self._criar_barra_contextual_selecao()
        self.painel_propriedades = PainelPropriedades(self)
        self.painel_modelo = PainelModelo(self)
        self._timer_vistas = QTimer(self)  # navegador: remonta fora do clique que causou a mudança
        self._timer_vistas.setSingleShot(True)
        self._timer_vistas.timeout.connect(self._atualizar_vistas)
        self.painel_modelo.painel_vistas.abrir_pedido.connect(self.abrir_planta)  # como os menus
        self.painel_modelo.painel_vistas.criar_pedido.connect(self._criar_planta_do_pavimento)
        self.painel_modelo.painel_vistas.editavel = self._edicao_ligada
        self.painel_modelo.painel_vistas.renomear_pedido.connect(self._renomear_vista)
        self.painel_modelo.painel_vistas.duplicar_pedido.connect(self._duplicar_vista)
        self.painel_modelo.painel_vistas.apagar_pedido.connect(self._apagar_vista)
        self.painel_propriedades.setMinimumWidth(240)
        self.painel_modelo.setMinimumWidth(240)
        self.painel_propriedades.setWindowIcon(icone("adj", 15, "repouso"))
        self.painel_modelo.setWindowIcon(icone("tree", 15, "repouso"))
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        self.setStyleSheet(
            "QMainWindow::separator { background: #E6E6E6; width: 2px; height: 2px; border: none; }\n"
            "QMainWindow::separator:hover { background: #B8C4D0; }\n"
        )
        self._abas_dock_v4 = configurar_abas_dock_v4(self, {
            self.painel_modelo: "tree",
            self.painel_propriedades: "adj",
        })
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.painel_propriedades)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.painel_modelo)
        self.splitDockWidget(self.painel_propriedades, self.painel_modelo, Qt.Orientation.Vertical)
        self.resizeDocks([self.painel_propriedades, self.painel_modelo], [264, 264], Qt.Orientation.Horizontal)
        self.resizeDocks([self.painel_propriedades, self.painel_modelo], [460, 300], Qt.Orientation.Vertical)
        self._ctrl_propriedades = ControladorPropriedades(self.painel_propriedades, self)
        self.controle_visibilidade = ControladorVisibilidade(self.painel_modelo, self.viewport_3d)
        self._vp_pronto = False
        self._primeiro_lote_3d = False
        self._arvore_iniciada = False
        self._produtos_3d = {}
        self._eixos_ult = None
        self._niveis = self._recarga = self._da_copia = None  # base dos níveis (projeto, lista); estado e cópia da recarga do 3D
        self._fora_copia = frozenset()  # peças da sessão que a cópia da recarga não tem
        self._grav_pendente = None
        self._grav_cancel = None  # Event da gravação da cópia em curso (thread de trabalho)
        self._ligacoes = {}  # gid da vista -> LigacaoPlanta (F2-V2D-A-C7)
        self._cache_completo = OrderedDict()  # cache LRU em memoria da planta detalhada (F2-DESEMP-F1)
        self._gerente_planta = None  # GerenteDesenho da janela, criado na 1a planta (C8c)
        self._aviso_planta = QLabel(self.tr("Planta simplificada"), self)
        self._aviso_planta.setObjectName("aviso_planta_simplificada")
        self._aviso_planta.hide()
        self.statusBar().addPermanentWidget(self._aviso_planta)
        self.abas.barra.currentChanged.connect(self._atualizar_aviso_planta)
        self._parcial_pend, self._parcial_gen = [], 0  # Resumos esperando o lote parcial do 3D (F2-S04-C6b)
        self._grav_fim.connect(self._ao_fim_gravacao)
        self._exportando_2x3, self._caixa_2x3 = False, None
        self._aviso_2x3 = QLabel(self.tr("Exportando cópia em IFC 2x3..."))
        self._aviso_2x3.hide()
        self.statusBar().addPermanentWidget(self._aviso_2x3)
        self._fora_arvore = frozenset()  # peças fora da árvore atual e fora da sessão (apagadas); se voltam, a árvore remonta
        self._sem_desenho_3d = False
        self._arvore_pronta = False
        self._modelo_ifc = None
        self.viewport_3d.carga_progresso.connect(self._ao_progredir_carga)
        self.viewport_3d.carga_etapa.connect(self._ao_mudar_etapa_carga)
        if hasattr(self.viewport_3d, "carga_primeiro_lote"):
            self.viewport_3d.carga_primeiro_lote.connect(self._ao_primeiro_lote)
        self.viewport_3d.carga_terminou.connect(self._carga_terminou)
        if hasattr(self.viewport_3d, "carga_produtos"):
            self.viewport_3d.carga_produtos.connect(self._ao_receber_produtos)
        self.viewport_3d.carga_erro.connect(self._carga_erro)
        alvo = getattr(self.viewport_3d, "_alvo", None)
        if alvo is not None:  # depois da recarga o .ifc do disco está velho e a cópia foi apagada: reabre o da sessão
            alvo.contexto_perdido.connect(lambda: QTimer.singleShot(0, self._reabrir_da_sessao))
        self.barra_estado = BarraEstadoStudio(self.statusBar(), parent=self)
        self.barra_estado.cancelar_pedido.connect(self.cancelar_abertura)
        self.barra_estado.sem_desenho_pedido.connect(self._abrir_pecas_sem_desenho)
        self.barra_estado.unidade_pedida.connect(lambda: self.abrir_configuracoes("Unidades"))
        self.barra_estado.snap_alternado.connect(self._ao_alternar_snap_barra)
        v = self.viewport_3d
        v.aviso_estado.connect(self.barra_estado.mostrar_aviso)
        v.parede_criada.connect(self._parede_criada)
        v.dica_mudou.connect(self._ao_receber_dica_3d)
        if hasattr(v, "pecas_mudaram"):
            v.pecas_mudaram.connect(self._ao_mudar_pecas_3d)
        if hasattr(v, "medida_mudou"):
            v.medida_mudou.connect(self.barra_estado.definir_medida)
        v.voo_mudou.connect(self._voo_mudou)
        v.velocidade_voo_mudou.connect(self._velocidade_voo_mudou)
        v.selecao_mudou.connect(self.painel_modelo.marcar_guids)
        v.selecao_mudou.connect(self._ctrl_propriedades.selecao_mudou)
        v.selecao_mudou.connect(lambda _g: setattr(self, "_pavimento_ativo", None))
        v.selecao_mudou.connect(lambda _g: (self._atualizar_barra_selecao(), self._tb_selecao.agendar()))
        v.escondidos_mudaram.connect(lambda: self._tb_selecao.agendar())
        v.selecao_mudou.connect(lambda g: self._soltar_corte_marcado() if g else None)  # peça que a planta não mostra
        self.painel_modelo.pavimento_pedido.connect(self._ao_pedir_pavimento)
        self._ctrl_propriedades.fonte_edicao = lambda: (self.projeto.sessao, self.projeto.historico) if self._edicao_ligada() else None
        pp = self.painel_propriedades.painel_parede
        pp.editou.connect(lambda r: self._aplicar_resumo(r))
        self.painel_propriedades.painel_campos.editou.connect(lambda r: self._aplicar_resumo(r))
        self.painel_propriedades.painel_campos.tipos_pedido.connect(self.abrir_tipos)
        self.painel_propriedades.painel_campos.editar_tipo_pedido.connect(self.abrir_editor_tipo)
        self._ctrl_propriedades.fonte_vista = lambda: None if self.projeto is None else (
            self.projeto.sessao, self.projeto.historico, self._edicao_ligada())
        self.painel_propriedades.painel_vista.editou.connect(lambda r: self._aplicar_resumo(r))
        self.vistas_3d = vistas_painel.Vistas3D(self)
        self.painel_propriedades.painel_vista.atualizar_3d.connect(self.vistas_3d.atualizar)
        self.painel_propriedades.btn_salvar_3d.clicked.connect(lambda: self.vistas_3d.salvar())
        self._ctrl_propriedades.na_3d = lambda: self.abas.aba_3d_ativa()
        self.abas.barra.tabBarClicked.connect(lambda i: i == 0 and self.vistas_3d.usar(None))
        self.painel_propriedades.painel_nivel.editou.connect(lambda: self._aplicar_resumo())
        self.painel_modelo.painel_vistas.arvore.itemClicked.connect(self._ao_clicar_vista)
        pp.seta_mudou.connect(lambda par: self.viewport_3d.definir_seta_parede(par))
        ppi = self.painel_propriedades.painel_piso
        ppi.alterado.connect(lambda r: self._aplicar_resumo(r))
        ppi.furo_pedido.connect(self._iniciar_furo_piso)
        ppi.dividir_pedido.connect(self._iniciar_dividir_piso)
        pfo = self.painel_propriedades.painel_forro
        pfo.alterado.connect(lambda r: self._aplicar_resumo(r))
        pfo.furo_pedido.connect(lambda g: self._pedir_no_forro("iniciar_furo", g))
        pfo.contorno_pedido.connect(lambda g: self._pedir_no_forro("iniciar_contorno", g))
        pro = self.painel_propriedades.painel_rodape
        pro.alterado.connect(lambda r: self._aplicar_resumo(r))
        pro.dividir_pedido.connect(self._iniciar_dividir_rodape)
        pe = self.painel_propriedades.painel_estrutura
        pe.alterado.connect(lambda r: self._aplicar_resumo(r))
        pesq = self.painel_propriedades.painel_esquadria
        pesq.alterado.connect(lambda r: self._aplicar_resumo(r))
        v.menu_contexto_pedido.connect(self._pedir_menu_contexto)
        v.camadas_pedido.connect(self._abrir_camadas)
        self.controle_visibilidade.linha_extra = self._linha_subjacencia
        self.abas.camadas_pedido.connect(self._abrir_camadas)
        if v.botao_corte is not None:
            v.botao_corte.clicked.disconnect(v._alternar_corte)
            v.botao_corte.clicked.connect(self._ao_clicar_corte)
            menu_corte = v.botao_corte.menu()
            if menu_corte is not None:
                menu_corte.aboutToShow.connect(self._ao_abrir_menu_corte)
        self.painel_modelo.menu_contexto_pedido.disconnect(self.controle_visibilidade._ao_pedir_menu)
        self.painel_modelo.menu_contexto_pedido.connect(self._pedir_menu_arvore)
        self.painel_modelo.modelo_ifc_pronto.connect(self._ao_receber_modelo_ifc)
        self.painel_modelo.arvore_pronta.connect(self._ao_ficar_arvore_pronta)
        self.painel_modelo._carga_concluida.connect(self._ao_concluir_arvore_bruta)
        self.painel_modelo.selecao_pedida.connect(v.definir_selecao)
        self.painel_modelo.foco_pedido.connect(self._enquadrar_selecao)
        self.painel_modelo.sessao_pastas.ouvintes.append(self._ao_atualizar_sessao_pastas)
        v.corte_mudou.connect(self._atualizar_titulo)
        self._timer_fps = QTimer(self)
        self._timer_fps.setInterval(500)
        self._timer_fps.timeout.connect(self._atualizar_fps)
        self._timer_fps.start()

        self.setMenuBar(BarraMenuV4(self))
        self._build_menus()
        self.barra_superior = BarraSuperior(self)
        self.statusBar().showMessage(
            self.tr("Escolha um projeto recente ou crie um novo arquivo .ifc.")
            if self._mostrar_inicio
            else self.tr("Pronto")
        )

        # Restaurar NAO grava: os sinais de salvar so sao ligados depois.
        self.preferencias = carregar_preferencias()
        self._atualizar_menu_recentes()
        from openbim_app.tela_inicial import TelaInicialV4
        self.tela_inicial = TelaInicialV4(self)
        self._sincronizar_tela_inicial()
        self._prefs_sujas = False
        self._dialogo_mouse = None
        self._dialogo_menu_linux = None
        self._menu_linux_verificado = False
        p = self.preferencias
        v.navegacao.definir_modo(p.modo_mouse or "A")
        v.navegacao.definir_velocidade_voo(p.velocidade_voo)
        v.cubo_vistas.definir_vista_inicial(*p.vista_inicial)
        v.definir_tampa_corte(p.tampa_corte)
        self.coluna_ferramentas.definir_largura(p.largura_coluna)
        self.coluna_ferramentas.largura_mudou.connect(self._salvar_largura)
        v.velocidade_voo_mudou.connect(self._salvar_velocidade)
        v.velocidade_voo_mudou.connect(self._sincronizar_janela_cfg)
        self._janela_cfg = None
        v.cubo_vistas.vista_inicial_mudou.connect(self._salvar_vista)
        self.despachante_atalhos = DespachanteAtalhos(p.atalhos, self)
        self.despachante_atalhos.eco_mudou.connect(self.barra_estado.definir_eco)
        self.despachante_atalhos.comando_acionado.connect(self._acionar_comando)
        self._filtro_atalhos = QApplication.instance()
        if self._filtro_atalhos is not None:
            self._filtro_atalhos.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if not shiboken6.isValid(self) or not shiboken6.isValid(obj):
            return False
        if hasattr(self, "barra_superior") and self.barra_superior.filtrar_evento(obj, ev):
            return True
        # Filtro no QApplication: as teclas da superficie do viewport nao passam pela janela.
        if (ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton
                and self._clique_no_vazio(obj, ev)):
            self._desmarcar_vista()  # antes do widget: se o clique marcar um corte, o painel vai para ele
        if ev.type() != QEvent.KeyPress or ev.isAutoRepeat():
            return False
        if not (obj in self.viewport_3d._superficies or (isinstance(obj, QWidget) and obj.window() is self)):
            return False
        if ev.key() == Qt.Key.Key_Escape and not isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox)):
            self._desmarcar_vista()  # sem consumir: a ferramenta armada também recebe o Esc
        mods = ev.modifiers()
        ctrl = Qt.KeyboardModifier.ControlModifier
        shift = Qt.KeyboardModifier.ShiftModifier
        if ev.key() == Qt.Key.Key_Tab and mods == ctrl:
            self.abas.proxima_aba()
            return True
        if (ev.key() == Qt.Key.Key_Backtab and bool(mods & ctrl)) or (
            ev.key() == Qt.Key.Key_Tab and mods == (ctrl | shift)
        ):
            self.abas.aba_anterior()
            return True
        foco = QApplication.focusWidget()
        lig = self.ligacao_ativa()  # planta na frente: E/M/I/P vao a ferramenta 2D que espera ponto
        if lig is not None and not isinstance(foco, (QLineEdit, QAbstractSpinBox)) and lig.tecla_para_ferramenta(ev.key(), mods):
            self.despachante_atalhos.limpar()
            return True
        if (lig is None and obj in self.viewport_3d._superficies and ev.text().isalpha()
                and not mods & (ctrl | Qt.KeyboardModifier.AltModifier) and self.viewport_3d.parede_digitando()):
            self.despachante_atalhos.limpar()
            return False  # parede do 3D em curso: a letra e texto do comprimento, nao atalho
        return self.despachante_atalhos.alimentar_tecla(
            ev.key(), ev.text(), ev.modifiers(),
            foco_editavel=isinstance(foco, (QLineEdit, QAbstractSpinBox)),
            bloqueado=self.viewport_3d.navegacao.em_voo()
            or self.viewport_3d.navegacao.botao_direito_pressionado())

    def createPopupMenu(self):
        menu = super().createPopupMenu()
        if menu is not None:
            menu.removeAction(self.coluna_ferramentas.toggleViewAction())
            menu.removeAction(self._tb_parede.toggleViewAction())
            menu.removeAction(self._tb_piso.toggleViewAction())
            menu.removeAction(self._tb_forro.toggleViewAction())
            menu.removeAction(self._tb_rodape.toggleViewAction())
            menu.removeAction(self._tb_pilar.toggleViewAction())
            menu.removeAction(self._tb_viga.toggleViewAction())
            menu.removeAction(self._tb_esquadria.toggleViewAction())
            menu.removeAction(self._tb_mover.toggleViewAction())
            menu.removeAction(self._tb_espelhar.toggleViewAction())
            menu.removeAction(self._tb_desenho2d.toggleViewAction())
        return menu

    def _criar_barra_contextual_selecao(self):
        from openbim_app.planta2d.minibarra import MiniBarra
        barra = MiniBarra(self)
        for cmd, rot, dica, cod in (
            ("mover", "Mover", DICA_MOVER, "mm"),
            ("copiar", "Copiar", DICA_COPIAR, "cc"),
            ("girar", "Girar", DICA_GIRAR, "rr"),
            ("espelhar", "Espelhar", DICA_ESPELHAR, "mi"),
            ("alinhar", "Alinhar", DICA_ALINHAR, "al"),
            ("aparar_estender", "Aparar/Estender", DICA_APARAR, "tr"),
        ):
            a = QAction(icone(cod), self.tr(rot), barra)
            a.setObjectName(f"MiniBarra_{cmd}")
            a.setToolTip(dica)
            a.triggered.connect(lambda _=False, c=cmd: self._acionar_comando(c))
            if cmd == "aparar_estender":
                a.setIconText(self.tr("Aparar"))  # rotulo curto do design; a dica tem o nome inteiro
            barra.adicionar(a)
        return barra

    def _ferramenta_ativa(self) -> bool:
        return (
            self.coluna_ferramentas.ferramenta() != "selecionar"
            or self.viewport_3d.parede_ativa()
            or any(lig.ferramenta is not None for lig in self._ligacoes.values())
        )

    def _atualizar_barra_selecao(self) -> None:
        self._atualizar_barra_desenho_sel()
        if hasattr(self, "_tb_selecao"):
            self._tb_selecao.atualizar(self.ligacao_ativa(), self.viewport_3d.guids_selecionados(), not self._ferramenta_ativa())

    def barra_selecao_visivel(self) -> bool:
        return hasattr(self, "_tb_selecao") and self._tb_selecao.isVisible()

    def barra_parede_visivel(self) -> bool:
        return self._acao_barra_parede.isVisible()

    def _barra_parede_visivel(self, ligado):
        self._acao_barra_parede.setVisible(ligado)
        self._tb_parede.setVisible(ligado)

    def barra_piso_visivel(self) -> bool:
        return self._acao_barra_piso.isVisible()

    def _barra_piso_visivel(self, ligado):
        self._acao_barra_piso.setVisible(ligado)
        self._tb_piso.setVisible(ligado)

    def _barra_forro_visivel(self, ligado):
        self._acao_barra_forro.setVisible(ligado)
        self._tb_forro.setVisible(ligado)

    def _barra_rodape_visivel(self, ligado):
        self._acao_barra_rodape.setVisible(ligado)
        self._tb_rodape.setVisible(ligado)

    def _barra_pilar_visivel(self, ligado):
        self._acao_barra_pilar.setVisible(ligado)
        self._tb_pilar.setVisible(ligado)

    def _barra_viga_visivel(self, ligado):
        self._acao_barra_viga.setVisible(ligado)
        self._tb_viga.setVisible(ligado)

    def barra_desenho2d_visivel(self) -> bool:
        return self._acao_barra_desenho2d.isVisible()

    def _barra_desenho2d_visivel(self, ligado):
        self._acao_barra_desenho2d.setVisible(ligado)
        if ligado:
            self._acao_barra_desenho2d_sel.setVisible(False)
        self._tb_desenho2d.setVisible(ligado or self._acao_barra_desenho2d_sel.isVisible())

    def barra_esquadria_visivel(self) -> bool:
        return self._acao_barra_esquadria.isVisible()

    def _barra_esquadria_visivel(self, ligado):
        self._acao_barra_esquadria.setVisible(ligado)
        self._tb_esquadria.setVisible(ligado)

    def barra_mover_visivel(self) -> bool:
        return self._acao_barra_mover.isVisible()

    def _barra_mover_visivel(self, ligado):
        self._acao_barra_mover.setVisible(ligado)
        self._tb_mover.setVisible(ligado)

    def barra_espelhar_visivel(self) -> bool:
        return self._acao_barra_espelhar.isVisible()

    def _barra_espelhar_visivel(self, ligado):
        self._acao_barra_espelhar.setVisible(ligado)
        self._tb_espelhar.setVisible(ligado)

    def _ocultar_barras_opcoes(self, exceto: str | None = None) -> None:
        for nome, fn in (
            ("parede", self._barra_parede_visivel),
            ("piso", self._barra_piso_visivel),
            ("forro", self._barra_forro_visivel),
            ("rodape", self._barra_rodape_visivel),
            ("pilar", self._barra_pilar_visivel),
            ("viga", self._barra_viga_visivel),
            ("esquadria", self._barra_esquadria_visivel),
            ("mover", self._barra_mover_visivel),
            ("espelhar", self._barra_espelhar_visivel),
            ("desenho2d", self._barra_desenho2d_visivel),
        ):
            if nome != exceto:
                fn(False)

    def _ao_mudar_ferramenta_3d(self, nome: str) -> None:
        self.coluna_ferramentas.definir_ferramenta(nome)
        self._ocultar_barras_opcoes(exceto={"porta": "esquadria", "janela": "esquadria", "linha": "desenho2d", "area": "desenho2d"}.get(nome, nome))
        self._atualizar_barra_selecao()

    def _desligar_parede(self):
        if self.coluna_ferramentas.ferramenta() != "parede" and not self.viewport_3d.parede_ativa() and not any(lig.ferramenta for lig in self._ligacoes.values()):
            return  # Parede inativa: nao mexer na ferramenta atual (ex.: Medir)
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._ocultar_barras_opcoes()
        self.coluna_ferramentas.definir_ferramenta("selecionar")
        self._atualizar_barra_selecao()

    def _corte_ativo(self) -> bool:
        return getattr(self.ligacao_ativa(), "_tipo", None) == "CORTE"

    def _desarmar_no_corte(self) -> None:
        """Desarma ao chegar no corte ou recusar: ferramenta feita para a planta gravaria (u, v) como (x, y)."""
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._ocultar_barras_opcoes()
        if hasattr(self.viewport_3d, "definir_ferramenta"):
            self.viewport_3d.definir_ferramenta("selecionar")
        self.coluna_ferramentas.definir_ferramenta("selecionar")
        self._atualizar_barra_selecao()

    def _recusar_no_corte(self, msg: str | None = None) -> bool:
        if not self._corte_ativo():
            return False
        self._desarmar_no_corte()  # antes do aviso: parar() limpa a barra de estado
        self._avisar_edicao(msg or self.tr(
            "No corte dá para selecionar, mover, apagar e desenhar linha e área. Para o resto, abra uma planta."))
        return True

    def _ferramenta_escolhida(self, nome):
        self._forro_pendente = None  # trocou de ferramenta: o furo/contorno pedido no painel morre
        livres = ("selecionar", "mover", "linha", "area")
        if nome != "selecionar":
            self._soltar_corte_marcado()  # Del não pode agir no corte com ferramenta armada
        if nome == "copiar" and self._desenhos_marcados()[1] and not self.viewport_3d.guids_selecionados():
            livres += ("copiar",)  # copiar desenho 2D vale no corte (spec §1); copiar peça não
        if nome not in livres and self._recusar_no_corte():
            return False
        self._parar_desenho2d()  # quem recusa a seguir não pode deixar Linha/Área armada
        if nome in ("linha", "area"):
            self._parar_ferramentas_planta()  # antes dos avisos: parar() limpa a barra de estado
            self._ocultar_barras_opcoes()
            ok = self._iniciar_desenho2d(nome)
            self._atualizar_barra_selecao()
            return ok
        if nome == "parede":
            self._ocultar_barras_opcoes(exceto="parede")
            ok = self._iniciar_parede()
            self._atualizar_barra_selecao()
            return ok
        if nome == "piso":
            self._ocultar_barras_opcoes(exceto="piso")
            ok = self._iniciar_piso()
            self._atualizar_barra_selecao()
            return ok
        if nome == "forro":
            self._ocultar_barras_opcoes(exceto="forro")
            ok = self._iniciar_forro()
            self._atualizar_barra_selecao()
            return ok
        if nome == "rodape":
            self._ocultar_barras_opcoes(exceto="rodape")
            self._parar_ferramentas_planta()  # sem isto a anterior fica armada quando o rodapé recusa (planta de forro)
            ok = self._iniciar_rodape()
            self._atualizar_barra_selecao()
            return ok
        if nome == "pilar":
            self._ocultar_barras_opcoes(exceto="pilar")
            ok = self._iniciar_pilar()
            self._atualizar_barra_selecao()
            return ok
        if nome == "viga":
            self._ocultar_barras_opcoes(exceto="viga")
            ok = self._iniciar_viga()
            self._atualizar_barra_selecao()
            return ok
        if nome in ("porta", "janela"):
            self._ocultar_barras_opcoes(exceto="esquadria")
            ok = self._iniciar_esquadria(nome)
            self._atualizar_barra_selecao()
            return ok
        if nome == "mover":
            return self._iniciar_mover(self.viewport_3d.guids_selecionados())
        if nome in ("copiar", "girar", "espelhar"):
            return self._iniciar_edicao_selecao(nome)
        if nome in ("alinhar", "aparar_estender"):
            return self._iniciar_edicao_planta(nome)
        lig = self.ligacao_ativa()  # aba da planta na frente: medir na planta, o medidor do 3D nao entra (C11)
        self._parar_ferramentas_planta()  # Selecionar/Medir desarmam a ferramenta da planta (C9): barra some, clique nao cria
        self._ocultar_barras_opcoes()
        if lig is not None:
            self.viewport_3d.definir_ferramenta("selecionar")
            if nome == "medir":  # Medir na coluna SEMPRE arma a medicao da planta, com ou sem ferramenta em curso (REV-C11 §1)
                ok = self._iniciar_medicao_planta(lig)
                self._atualizar_barra_selecao()
                return ok
            self.coluna_ferramentas.definir_ferramenta(nome)
            self._atualizar_barra_selecao()
            return
        if nome == "medir" and hasattr(self.viewport_3d, "definir_modo_medicao"):
            modo = "soma" if self.coluna_ferramentas.modo_medir() == "somar" else "dois_pontos"
            self.viewport_3d.definir_modo_medicao(modo)
        if hasattr(self.viewport_3d, "definir_ferramenta"):  # nasce na N6a
            self.viewport_3d.definir_ferramenta(nome)
        self.coluna_ferramentas.definir_ferramenta(nome)  # parar() emitiu "selecionar": a coluna segue a escolha do usuario
        self._atualizar_barra_selecao()

    def _iniciar_medicao_planta(self, lig) -> bool:
        """Medir na planta (C11, spec §7.5): ferramenta de pontos com os snaps 2D e o rodape do 3D."""
        from openbim_app.planta2d.ferramentas import FerramentaMedir2D
        self._parar_ferramentas_planta()  # uma ferramenta da planta por vez, inclusive a medicao anterior da aba
        simbolo, mpu, casas = unidades.escolhas(self._prefs_unidades(), self.projeto.arquivo)["comprimento"]
        modo = "soma" if self.coluna_ferramentas.modo_medir() == "somar" else "dois_pontos"
        f = FerramentaMedir2D(lig, simbolo, mpu, casas, modo=modo)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.viewport_3d.definir_ferramenta("selecionar")
        self.coluna_ferramentas.definir_ferramenta("medir")
        self.viewport_3d.aviso_estado.emit(self.tr("Clique o primeiro ponto"), 0)
        lig.widget.update()
        return True

    def _iniciar_parede(self) -> bool:
        from openbim_app.viewport import parede_opcoes as PO  # tardio: regra 9
        sair = lambda msg: (self._avisar_edicao(msg), self._barra_parede_visivel(False), self.coluna_ferramentas.definir_ferramenta("selecionar"),
                              self.viewport_3d.definir_ferramenta("selecionar"), False)[-1]  # noqa: E731
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para desenhar paredes."))
        pr = self.projeto
        try:
            niveis, tipos = PO.ler_niveis_validos(pr.sessao), PO.ler_tipos(pr.sessao)
        except ModeloOcupado:
            return sair(self.tr("Modelo ocupado, tente novamente"))
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        if not niveis:
            return sair(self.tr("O modelo não tem nível válido para desenhar paredes."))
        self.barra_parede.recarregar(niveis, tipos, simbolo)
        lig = self.ligacao_ativa()  # aba da planta na frente: desenhar na planta, nivel travado (C9)
        self._parar_ferramentas_planta()
        self.barra_parede.travar_nivel(None if lig is None else lig.camada.nivel)  # sem planta: destrava o Nivel
        molde = self.barra_parede.molde()
        if molde is None:  # repoe a altura valida: senao a barra fica presa no texto invalido
            self.barra_parede.digitar_altura(unidades.numero(PO.ALTURA_PADRAO / unidades.metros_por(simbolo), simbolo))
            return sair(self.tr("Altura inválida."))
        b = self.barra_parede
        if lig is not None:
            return self._iniciar_parede_planta(lig, b, simbolo)
        if not self.viewport_3d.iniciar_parede(pr.sessao, pr.historico, molde, cota=b.cota(), simbolo=simbolo, encadear=b.encadear(),
                                                topo_preso=b.topo_preso(), fabrica=b.fabrica(),
                                                criar=partial(paredes.criar, **b.opcoes_criar())):
            return sair(self.tr("Desenhar parede precisa do 3D pronto."))
        self._simbolo_parede = simbolo
        self._barra_parede_visivel(True)
        self.coluna_ferramentas.definir_ferramenta("parede")
        return True

    def _iniciar_parede_planta(self, lig, b, simbolo) -> bool:
        """Ferramenta de pontos da planta (C9): mesma barra, nivel da vista travado, grava por paredes.criar."""
        from openbim_app.planta2d.ferramentas import FerramentaPontos2D
        from openbim_app.viewport import parede_desenho as PD
        d = PD.DesenhoParede(b.cota(), simbolo, b.encadear())
        f = FerramentaPontos2D(lig, d, lambda: self._parede_da_planta(lig, b), molde=b.molde)
        f.camadas = partial(paredes.camadas_previa, self.projeto.sessao)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.viewport_3d.parar_parede()  # uma parede por vez: o 3D nao fica armado atras da planta
        self._simbolo_parede = simbolo
        self._barra_parede_visivel(True)
        self.coluna_ferramentas.definir_ferramenta("parede")
        f.dica()
        return True

    def _parar_ferramentas_planta(self, exceto=None, alvo=None) -> None:
        ligs = [alvo] if alvo is not None else self._ligacoes.values()
        for lig in list(ligs):
            f = lig.ferramenta
            if lig is not exceto and f is not None and hasattr(f, "parar"):
                f.parar()

    def _ao_mudar_aba_vistas(self, _indice=None) -> None:
        """Troca de aba (C9/C11): rearma a ferramenta da coluna na aba da frente (a coluna nunca fica marcada sem ferramenta)."""
        lig = self.ligacao_ativa()
        gid = self.vistas_3d.gid if self.abas.aba_3d_ativa() else getattr(self.abas.pilha.currentWidget(), "_gid_vista", None)
        self.painel_modelo.painel_vistas.marcar(gid)
        self._ctrl_propriedades.aba_mudou(gid)
        if hasattr(self, "action_apagar"):
            self._atualizar_menu_editar()
        self._atualizar_barra_selecao()  # sai do canvas antigo antes de ele ser destruido
        if lig is None:
            self.barra_estado.definir_snap_ativo(None)
        if lig is None and not self.abas.aba_3d_ativa():
            return  # aba de planta recem-aberta, pagina ainda vazia: abrir_planta chama de novo com a ligacao
        armada = self.viewport_3d.parede_ativa() if lig is None else lig.ferramenta is not None
        coluna = self.coluna_ferramentas.ferramenta()
        if getattr(lig, "_tipo", None) == "CORTE":
            self._desarmar_no_corte()
        elif not armada and coluna == "medir":  # Medir marcado: a medicao arma na aba que chega (REV-C11 §3)
            if lig is not None:
                self._iniciar_medicao_planta(lig)
            else:
                self._ferramenta_escolhida("medir")
        elif not armada and coluna == "parede":
            self._iniciar_parede()  # sem isto o proprio botao Parede nao responde (ja marcado) e o clique nao desenha
        elif coluna == "piso":
            if lig is None:
                self._parar_ferramentas_planta()
                self._barra_piso_visivel(False)
                self.coluna_ferramentas.definir_ferramenta("selecionar")
            elif not armada:
                self._iniciar_piso()
        elif coluna == "forro":
            if getattr(lig, "_tipo", None) != "FORRO":  # nunca redireciona na troca de aba: dava para nao sair
                self._parar_ferramentas_planta()
                self._barra_forro_visivel(False)
                self._forro_pendente = None
                self.coluna_ferramentas.definir_ferramenta("selecionar")
            elif not armada:
                self._iniciar_forro()
        elif coluna == "rodape":
            if lig is None or getattr(lig, "_tipo", None) == "FORRO":
                self._parar_ferramentas_planta()
                self._barra_rodape_visivel(False)
                self.coluna_ferramentas.definir_ferramenta("selecionar")
            elif not armada:
                self._iniciar_rodape()
        elif coluna in ("linha", "area"):
            if lig is None:
                self._parar_ferramentas_planta()
                self._barra_desenho2d_visivel(False)
                self.coluna_ferramentas.definir_ferramenta("selecionar")
                self._avisar_edicao(self.tr("Abra uma planta ou um corte para desenhar linha ou área."))
            elif not armada:
                self._iniciar_desenho2d(coluna)
        elif coluna in ("porta", "janela"):
            if lig is None:
                self._parar_ferramentas_planta()
                self._barra_esquadria_visivel(False)
                self.coluna_ferramentas.definir_ferramenta("selecionar")
            elif not armada:
                self._iniciar_esquadria(coluna)
        elif coluna in ("copiar", "girar", "espelhar"):
            if lig is None:
                self._parar_ferramentas_planta()
                self._ocultar_barras_opcoes()
                self.coluna_ferramentas.definir_ferramenta("selecionar")
            elif not armada:
                self._iniciar_edicao_selecao(coluna)
        elif coluna in ("alinhar", "aparar_estender"):
            if lig is None:
                self._parar_ferramentas_planta()
                self._ocultar_barras_opcoes()
                self.coluna_ferramentas.definir_ferramenta("selecionar")
            elif not armada:
                self._iniciar_edicao_planta(coluna)
        elif not armada:
            self._parar_ferramentas_planta()  # selecionar (ou nada) nao arma ferramenta nenhuma na aba nova
            self._ocultar_barras_opcoes()
            self.coluna_ferramentas.definir_ferramenta("selecionar")
        self.barra_parede.travar_nivel(None if lig is None else lig.camada.nivel)
        self.barra_piso.travar_nivel(None if lig is None else lig.camada.nivel)
        self.barra_forro.travar_nivel(None if lig is None else lig.camada.nivel)
        self._atualizar_barra_selecao()

    def _parede_da_planta(self, lig, b) -> None:
        f = lig.ferramenta
        if f is None:
            return
        if (molde := b.molde()) is None:  # altura invalida nao engole o clique: avisa e guarda o trecho
            return self.viewport_3d.aviso_estado.emit(self.tr("Altura inválida."), 4000)
        if not (pedidos := list(f.desenho.paredes_pedidas)):
            return f.dica()  # 1o clique: pede o fim
        f.desenho.paredes_pedidas[:] = []
        from openbim_app.planta2d import leve  # tardio: puxa obim_geometria (regra 9)
        pr = self.projeto
        dx, dy = (float(v) for v in self.viewport_3d._eixos_desl[:2])  # planta em coordenadas locais da cena
        for a, c in pedidos:
            geo = molde._replace(p1=(a[0] + dx, a[1] + dy), p2=(c[0] + dx, c[1] + dy))
            try:
                guid = paredes.criar(pr.sessao, pr.historico, geo, b.topo_preso(), fabrica=b.fabrica(), **b.opcoes_criar())
            except paredes.ParedeInvalida as e:
                self.viewport_3d.aviso_estado.emit(str(e), 4000)
                continue
            except ModeloOcupado:
                self.viewport_3d.aviso_estado.emit(self.tr("Modelo ocupado, tente de novo."), 4000)
                continue
            try:  # forma provisoria na hora; o lote parcial do 3D troca pela malha real
                lig.camada.trocar_provisoria(guid, leve.retangulo_parede(a[:2], c[:2], geo.espessura, geo.linha,
                                                                        paredes.camadas_previa(pr.sessao, geo)))
                lig.camada.eixos(guid, (a[:2], c[:2]))  # o ima pega o eixo antes de o 3D devolver a malha
            except ValueError:
                pass
            self.viewport_3d.parede_criada.emit(guid)
        lig.widget.update()
        f.dica()

    def _barra_parede_mudou(self):
        b = self.barra_parede
        molde = b.molde()
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None and molde is not None:
            lig.ferramenta.desenho.encadear(b.encadear())
            lig.widget.update()
            return
        if self.viewport_3d.parede_ativa() and molde is not None:
            pr = self.projeto
            self.viewport_3d.iniciar_parede(pr.sessao, pr.historico, molde, cota=b.cota(), simbolo=self._simbolo_parede, encadear=b.encadear(),
                                            topo_preso=b.topo_preso(), fabrica=b.fabrica(),
                                            criar=partial(paredes.criar, **b.opcoes_criar()))

    def _iniciar_piso(self) -> bool:
        from openbim_app.planta2d import piso_opcoes as PO  # tardio: regra 9
        from openbim_app.planta2d.piso_ferramenta import FerramentaPiso2D
        sair = lambda msg: (self._avisar_edicao(msg), self._barra_piso_visivel(False), self._barra_parede_visivel(False),
                              self.coluna_ferramentas.definir_ferramenta("selecionar"), False)[-1]  # noqa: E731
        lig = self.ligacao_ativa()
        if getattr(lig, "_tipo", None) == "CORTE":
            self._recusar_no_corte()
            return False
        if lig is None:
            return sair(self.tr("Abra uma planta para desenhar piso."))
        if getattr(lig, "_tipo", None) == "FORRO":  # o piso nasceria invisivel
            self._parar_ferramentas_planta()  # antes do aviso: parar() limpa a barra de estado
            return sair(self.tr("Abra uma planta comum para desenhar piso."))
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para desenhar pisos."))
        pr = self.projeto
        try:
            niveis, tipos = PO.ler_niveis_validos(pr.sessao), PO.ler_tipos(pr.sessao)
        except ModeloOcupado:
            return sair(self.tr("Modelo ocupado, tente novamente"))
        if not niveis:
            return sair(self.tr("O modelo não tem nível válido para desenhar pisos."))
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._barra_parede_visivel(False)
        self._barra_forro_visivel(False)
        self.barra_piso.recarregar(niveis, tipos, simbolo)
        self.barra_piso.travar_nivel(lig.camada.nivel)
        self.barra_piso.definir_pode_confirmar(False)
        f = FerramentaPiso2D(lig, pr.sessao, pr.historico, self.barra_piso, on_criado=self._ao_criar_piso)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self._barra_piso_visivel(True)
        self.coluna_ferramentas.definir_ferramenta("piso")
        f.dica()
        return True

    def _iniciar_rodape(self) -> bool:
        def sair(msg):
            self._avisar_edicao(msg)
            self._barra_rodape_visivel(False)
            self.coluna_ferramentas.definir_ferramenta("selecionar")
            return False
        lig = self.ligacao_ativa()
        if lig is None:
            return sair(self.tr("Abra uma planta para desenhar rodapé."))
        if getattr(lig, "_tipo", None) == "FORRO":
            return sair(self.tr("Abra uma planta comum para desenhar rodapé."))
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para desenhar rodapés."))
        self.coluna_ferramentas.definir_ferramenta("rodape")
        if lig.camada.nivel is None:  # a vista ainda nao sabe o nivel: arma no primeiro desenho
            def armar():
                lig.planta_atualizada.disconnect(armar)
                if self.ligacao_ativa() is lig and self.coluna_ferramentas.ferramenta() == "rodape" and lig.ferramenta is None:
                    self._iniciar_rodape()
            lig.planta_atualizada.connect(armar)
            return True
        from openbim_app.planta2d import rodape_opcoes as RO  # tardio: regra 9
        from openbim_app.planta2d.rodape_ferramenta import FerramentaRodape2D
        pr = self.projeto
        try:
            tipos = RO.ler_tipos(pr.sessao)
        except ModeloOcupado:
            return sair(self.tr("Modelo ocupado, tente novamente"))
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self.barra_rodape.recarregar(tipos, simbolo)
        f = FerramentaRodape2D(lig, pr.sessao, pr.historico, self.barra_rodape, on_criado=self._ao_criar_piso)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self._barra_rodape_visivel(True)
        self.coluna_ferramentas.definir_ferramenta("rodape")  # parar a anterior pode ter marcado Selecionar
        f.dica()
        return True

    def _iniciar_desenho2d(self, classe: str) -> bool:
        from openbim_app.planta2d.desenho2d_ferramenta import FerramentaDesenho2D
        lig = self.ligacao_ativa()  # planta comum ou de forro
        msg = None
        if lig is None:
            msg = self.tr("Abra uma planta ou um corte para desenhar linha ou área.")
        elif not self._edicao_ligada():
            msg = self.tr("Ligue a edição para desenhar linhas e áreas.")
        if msg:
            self._avisar_edicao(msg)
            self._barra_desenho2d_visivel(False)
            self.coluna_ferramentas.definir_ferramenta("selecionar")
            return False
        pr = self.projeto
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self.barra_desenho2d.definir_classe(classe)
        self.barra_desenho2d._simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        f = FerramentaDesenho2D(lig, pr.sessao, pr.historico, self.barra_desenho2d, classe, on_criado=self._ao_criar_piso)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self._barra_desenho2d_visivel(True)
        self.coluna_ferramentas.definir_ferramenta(classe)  # parar a anterior pode ter marcado Selecionar
        f.dica()
        return True

    def _parar_desenho2d(self) -> None:
        for lig in list(self._ligacoes.values()):
            if getattr(lig.ferramenta, "desenho2d", False):
                lig.ferramenta.parar()

    def _barra_desenho2d_mudou(self) -> None:
        lig = self.ligacao_ativa()
        if lig is not None and getattr(lig.ferramenta, "desenho2d", False):
            lig.widget.setFocus()  # Enter, Esc e digitos voltam para a ferramenta, nao ficam no combo

    def _ao_criar_piso(self, guid) -> None:
        from openbim_app.transacao import Resumo
        resumo = getattr(self.projeto.historico, "ultimo_resumo", None) if self.projeto is not None else None
        if resumo is None and guid:
            resumo = Resumo(guid if isinstance(guid, tuple) else (guid,), (), (), (), (), ())  # rodapé manda vários
        self._aplicar_resumo(resumo)

    def _iniciar_forro(self) -> bool:
        def sair(msg):
            self._avisar_edicao(msg)
            self._barra_forro_visivel(False)
            self._barra_piso_visivel(False)
            self._barra_parede_visivel(False)
            self._forro_pendente = None
            self.coluna_ferramentas.definir_ferramenta("selecionar")
            return False
        lig = self.ligacao_ativa()
        if getattr(lig, "_tipo", None) == "CORTE":
            self._recusar_no_corte()
            return False
        if lig is None:
            return sair(self.tr("Abra uma planta para desenhar forro."))
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para desenhar forros."))
        self.coluna_ferramentas.definir_ferramenta("forro")
        if lig._tipo != "FORRO":
            return self._ir_para_planta_de_forro(lig) or sair(self.tr("Não foi possível abrir a planta de forro."))
        if lig.camada.nivel is None:  # a vista ainda nao sabe o nivel: arma no primeiro desenho
            def armar():
                lig.planta_atualizada.disconnect(armar)
                if self.ligacao_ativa() is lig and self.coluna_ferramentas.ferramenta() == "forro" and lig.ferramenta is None:
                    self._iniciar_forro()
            lig.planta_atualizada.connect(armar)
            return True
        from openbim_app.planta2d import forro_opcoes as FO  # tardio: regra 9
        from openbim_app.planta2d import piso_opcoes as PO
        from openbim_app.planta2d.forro_ferramenta import FerramentaForro2D
        pr = self.projeto
        try:
            niveis, tipos = PO.ler_niveis_validos(pr.sessao), FO.ler_tipos(pr.sessao)
        except ModeloOcupado:
            return sair(self.tr("Modelo ocupado, tente novamente"))
        if not niveis:
            return sair(self.tr("O modelo não tem nível válido para desenhar forros."))
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._barra_parede_visivel(False)
        self._barra_piso_visivel(False)
        self.barra_forro.recarregar(niveis, tipos, simbolo)
        self.barra_forro.travar_nivel(lig.camada.nivel)
        self.barra_forro.definir_pode_confirmar(False)
        f = FerramentaForro2D(lig, pr.sessao, pr.historico, self.barra_forro, on_criado=self._ao_criar_piso)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self._barra_forro_visivel(True)
        self.coluna_ferramentas.definir_ferramenta("forro")  # parar a anterior pode ter marcado Selecionar
        f.dica()
        if self._forro_pendente is not None:
            acao, guid = self._forro_pendente
            self._forro_pendente = None
            getattr(f, acao)(guid)
        return True

    def _ir_para_planta_de_forro(self, lig) -> bool:
        """Abre (ou cria) a planta de forro do nivel da planta da frente; a troca de aba arma a ferramenta."""
        from openbim_app.desenho.selecao import _resolver_pavimento
        try:
            with self.projeto.sessao.ler(espera=1.0) as a:
                pav = _resolver_pavimento(a, a.by_guid(lig.gid), None)
                if pav is None:
                    return False
                gid_pav, nome = pav.GlobalId, pav.Name or pav.GlobalId
                vista = next((v for v in vistas_ifc.listar_vistas(a) if v.get("tipo") == "FORRO"
                              and _resolver_pavimento(a, a.by_guid(v["gid"]), None) == pav), None)
        except ModeloOcupado:
            return False
        if vista is None:
            self._criar_planta_do_pavimento(gid_pav, nome, "FORRO")
        else:
            self.abrir_planta(vista)
        atual = self.ligacao_ativa()
        return atual is not None and atual._tipo == "FORRO"

    def _pedir_no_forro(self, acao: str, guid: str) -> None:
        lig = self.ligacao_ativa()
        if lig is not None and lig._tipo == "FORRO" and lig.ferramenta is not None and hasattr(lig.ferramenta, acao):
            getattr(lig.ferramenta, acao)(guid)
            return
        self._forro_pendente = (acao, guid)
        self._ocultar_barras_opcoes(exceto="forro")
        self._iniciar_forro()

    def _barra_piso_mudou(self, barra=None):
        barra = barra or self.barra_piso
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None:
            if barra.forma() == "comodo" and hasattr(lig.ferramenta, "limpar_rascunho") \
                    and getattr(lig.ferramenta, "_furo_guid", None) is None:  # furo em desenho: mexer na barra não apaga
                lig.ferramenta.limpar_rascunho()
            if hasattr(lig.ferramenta, "dica"):
                lig.ferramenta.dica()
            lig.widget.update()

    def _confirmar_piso_contorno(self) -> None:
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None and hasattr(lig.ferramenta, "confirmar_contorno"):
            lig.ferramenta.confirmar_contorno()

    def _cancelar_piso_contorno(self) -> None:
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None and hasattr(lig.ferramenta, "cancelar_contorno"):
            lig.ferramenta.cancelar_contorno()

    def _iniciar_estrutura(self, modo: str) -> bool:
        from openbim_app.planta2d import estrutura_opcoes as EO
        from openbim_app.planta2d.estrutura_ferramenta import FerramentaPilar2D, FerramentaViga2D
        sair = lambda msg: (self._avisar_edicao(msg), self._barra_pilar_visivel(False), self._barra_viga_visivel(False),
                              self._barra_piso_visivel(False), self._barra_parede_visivel(False),
                              self.coluna_ferramentas.definir_ferramenta("selecionar"), False)[-1]  # noqa: E731
        lig = self.ligacao_ativa()
        if lig is None:
            return sair(self.tr("Abra uma planta para desenhar pilar.") if modo == "pilar" else self.tr("Abra uma planta para desenhar viga."))
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para desenhar estrutura."))
        pr = self.projeto
        try:
            niveis = EO.ler_niveis_validos(pr.sessao)
            tipos = EO.ler_tipos_pilar(pr.sessao) if modo == "pilar" else EO.ler_tipos_viga(pr.sessao)
        except ModeloOcupado:
            return sair(self.tr("Modelo ocupado, tente novamente"))
        if not niveis:
            return sair(self.tr("O modelo não tem nível válido."))
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._barra_parede_visivel(False)
        self._barra_piso_visivel(False)
        self._barra_pilar_visivel(modo == "pilar")
        self._barra_viga_visivel(modo == "viga")
        barra = self.barra_pilar if modo == "pilar" else self.barra_viga
        barra.recarregar(niveis, tipos, simbolo)
        barra.travar_nivel(lig.camada.nivel)
        cls = FerramentaPilar2D if modo == "pilar" else FerramentaViga2D
        f = cls(lig, pr.sessao, pr.historico, barra, on_criado=self._ao_criar_piso)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.coluna_ferramentas.definir_ferramenta(modo)
        f.dica()
        return True

    def _iniciar_pilar(self) -> bool:
        return self._iniciar_estrutura("pilar")

    def _iniciar_viga(self) -> bool:
        return self._iniciar_estrutura("viga")

    def _inserir_pilar_xy(self, x: float, y: float) -> None:
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None and hasattr(lig.ferramenta, "inserir_em"):
            from openbim_app.planta2d.ferramentas import desl_xy
            dx, dy = desl_xy(lig)  # X/Y digitado e coordenada do modelo; a ferramenta espera local
            lig.ferramenta.inserir_em(x - dx, y - dy)

    def _iniciar_esquadria(self, categoria: str) -> bool:
        from openbim_app.planta2d import esquadria_opcoes as EO
        from openbim_app.planta2d.esquadria_ferramenta import FerramentaEsquadria2D
        sair = lambda msg: (self._avisar_edicao(msg), self._barra_esquadria_visivel(False),
                              self._barra_pilar_visivel(False), self._barra_viga_visivel(False),
                              self._barra_piso_visivel(False), self._barra_parede_visivel(False),
                              self.coluna_ferramentas.definir_ferramenta("selecionar"), False)[-1]  # noqa: E731
        lig = self.ligacao_ativa()
        if lig is None:
            return sair(self.tr("Abra uma planta para inserir porta.") if categoria == "porta" else self.tr("Abra uma planta para inserir janela."))
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para inserir portas e janelas."))
        pr = self.projeto
        try:
            tipos = EO.ler_tipos(pr.sessao, categoria)
        except ModeloOcupado:
            return sair(self.tr("Modelo ocupado, tente novamente"))
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._barra_parede_visivel(False)
        self._barra_piso_visivel(False)
        self._barra_pilar_visivel(False)
        self._barra_viga_visivel(False)
        self.barra_esquadria.recarregar(categoria, tipos, simbolo)
        self._barra_esquadria_visivel(True)
        f = FerramentaEsquadria2D(lig, pr.sessao, pr.historico, self.barra_esquadria, on_criado=self._ao_criar_esquadria)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.coluna_ferramentas.definir_ferramenta(categoria)
        f.dica()
        return True

    def _ao_criar_esquadria(self, guid: str, parede_guid: str) -> None:
        from openbim_app.transacao import Resumo
        resumo = getattr(self.projeto.historico, "ultimo_resumo", None) if self.projeto is not None else None
        self._aplicar_resumo(resumo or Resumo((guid,), (parede_guid,), (), (), (), ()))

    def _barra_esquadria_mudou(self):
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None and hasattr(lig.ferramenta, "dica"):
            lig.ferramenta.dica()
            lig.widget.update()

    def _paredes_de(self, guids):
        from openbim_app import rodapes
        try:
            with self.projeto.sessao.ler(espera=0) as a:
                out = []
                for g in guids:
                    try:
                        if a.by_guid(g).is_a() in (
                            "IfcWall", "IfcWallStandardCase", "IfcSlab", "IfcSlabStandardCase",
                            "IfcColumn", "IfcColumnStandardCase", "IfcBeam", "IfcBeamStandardCase",
                            "IfcDoor", "IfcDoorStandardCase", "IfcWindow", "IfcWindowStandardCase",
                        ) or _eh_forro(a.by_guid(g)) or rodapes._eh(a.by_guid(g)):
                            out.append(g)
                    except RuntimeError:
                        pass
                return out
        except ModeloOcupado:
            return None

    def _xy_da_planta(self, lig, x: float, y: float) -> None:
        """Rodape em coordenada do modelo (a planta usa local), a mesma dos campos X/Y."""
        from openbim_app.planta2d.ferramentas import desl_xy
        if getattr(lig, "_tipo", None) == "CORTE":  # (x, y) da aba e (u, v) do quadro, ja sem o deslocamento
            if (q := lig.quadro()) is not None:
                d = lig._desl_3d()
                self.barra_estado.definir_xy(*(q.origem[i] + x * q.u[i] + y * q.v[i] + d[i] for i in range(3)))
            return
        dx, dy = desl_xy(lig)
        self.barra_estado.definir_xy(x + dx, y + dy)

    def _separar_muros_lajes(self, guids):
        with self.projeto.sessao.ler(espera=0.5) as a:
            muros, lajes = [], []
            for g in guids:
                try:
                    el = a.by_guid(g)
                except RuntimeError:
                    continue
                if el.is_a("IfcWall"):
                    muros.append(g)
                elif el.is_a() in ("IfcSlab", "IfcSlabStandardCase"):
                    lajes.append(g)
            return muros, lajes

    def _confirmar_destravar_pisos(self, guids) -> bool:
        from openbim_app import pisos
        try:
            muros, _lajes = self._separar_muros_lajes(guids)
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
            return False
        afetados = precisa_confirmar_destravar_piso(self.projeto.historico, guids, muros)  # só quem tem vínculo (piso, forro) conta
        if not afetados:
            return True
        try:
            with self.projeto.sessao.ler(espera=0.5) as a:
                forro = [_eh_forro(a.by_guid(g)) for g in afetados]
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
            return False
        if all(forro):
            titulo = self.tr("Mover forro")
            texto = self.tr("Este forro está vinculado às paredes. Movê-lo sozinho vai destravar o vínculo.")
        elif any(forro):
            titulo = self.tr("Mover piso e forro")
            texto = self.tr("O piso e o forro estão vinculados às paredes. Movê-los sem elas vai destravar o vínculo.")
        else:
            titulo = self.tr("Mover piso")
            texto = self.tr("Este piso está vinculado às paredes. Movê-lo sozinho vai destravar o vínculo.")
        from PySide6.QtWidgets import QMessageBox
        cx = QMessageBox(
            QMessageBox.Icon.Question,
            titulo,
            texto,
            parent=self,
        )
        btn_ok = cx.addButton(self.tr("Destravar vínculo e mover"), QMessageBox.ButtonRole.AcceptRole)
        cx.addButton(self.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        cx.exec()
        return cx.clickedButton() is btn_ok

    def _mover_no_corte(self, guids, vetor, *, desconectar: bool = False) -> None:
        """F2-V2D-B6b: (du, dv) da aba vira lados e altura no modelo; avisa o que nao anda."""
        lig = self.ligacao_ativa()
        ws = self._paredes_de(guids)
        if ws is None:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        if not ws:
            return self._avisar_edicao(self.tr("Móvel, escada e telhado não se movem."))
        v = lig.mundo(float(vetor[0]), float(vetor[1]))
        if v is None:
            return self._avisar_edicao(self.tr("Este corte não permite mover."))
        avisos = []
        if len(ws) < len(guids):
            avisos.append(self.tr("Móvel, escada e telhado não se movem."))
        if (v[0] or v[1]) and any(fator < 1e-6 for fator, _presa in lig.ajuste(ws).values()):
            avisos.append(self.tr("Porta ou janela em parede atravessada ao corte: ali não anda para os lados, só sobe e desce."))
        if any(v) and self._mover_paredes(ws, v, desconectar=desconectar, no_corte=True) is not False and avisos:
            self._avisar_edicao(" ".join(avisos))

    def _mover_paredes(self, guids, vetor, *, desconectar: bool = False, no_corte: bool = False):
        """False se cancelou ou recusou (o aviso ja saiu)."""
        from openbim_app import edicao, esquadrias, estrutura, pisos, propriedades_edicao as PE, rodapes
        altura = no_corte and bool(vetor[2])  # so o corte muda altura: na planta o motor recusa z
        lados = not no_corte or bool(vetor[0] or vetor[1])
        if lados and not desconectar and not self._confirmar_destravar_pisos(guids):  # so altura nao destrava
            return False
        pr = self.projeto
        try:
            so_paredes = aberto = False
            if lados and not desconectar:
                with pr.sessao.ler(espera=0.5) as a:
                    muros = [g for g in guids if a.by_guid(g).is_a("IfcWall")]
                    so_paredes = len(muros) == len(guids)
                    aberto = edicao.canto_aberto_ao_mover(a, pr.historico, muros, vetor if not no_corte else (vetor[0], vetor[1], 0.0))
            if altura:
                args = (pr.sessao, pr.historico, guids, vetor)
                try:
                    r = PE.mover(*args, desconectar=bool(desconectar))
                except PE.PrecisaContinuar as e:
                    if not self.painel_propriedades.painel_campos.confirmar(e.problemas):
                        return False
                    r = PE.mover(*args, desconectar=bool(desconectar), continuar=True)
            elif so_paredes:
                r = paredes.mover(pr.sessao, pr.historico, guids, vetor)
            else:
                r = edicao.mover(pr.sessao, pr.historico, guids, vetor, desconectar=bool(desconectar))
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
            return False
        except (paredes.ParedeInvalida, edicao.MoverInvalido, pisos.PisoInvalido, estrutura.EstruturaInvalida, esquadrias.EsquadriaInvalida,
                PE.PropriedadeInvalida, rodapes.RodapeInvalido) as e:
            self._avisar_edicao(str(e))
            return False
        if r is not None:
            self._aplicar_resumo(r)
            if aberto:
                self._avisar_edicao(self.tr("A parede vizinha está travada e não acompanhou: o canto ficou aberto"))

    def _iniciar_furo_piso(self, guid: str) -> None:
        if not self._iniciar_piso():
            return
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None and hasattr(lig.ferramenta, "iniciar_furo"):
            lig.ferramenta.iniciar_furo(guid)

    def _iniciar_dividir_piso(self, guid: str) -> None:
        if not self._iniciar_piso():
            return
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None and hasattr(lig.ferramenta, "iniciar_dividir"):
            lig.ferramenta.iniciar_dividir(guid)

    def _iniciar_dividir_rodape(self, guid: str) -> None:
        if not self._ferramenta_escolhida("rodape"):
            return
        lig = self.ligacao_ativa()
        if lig is not None and lig.ferramenta is not None and hasattr(lig.ferramenta, "iniciar_dividir"):
            lig.ferramenta.iniciar_dividir(guid)

    def _juntar_pisos(self, guids) -> None:
        from openbim_app import pisos
        from openbim_app.transacao import Resumo
        pr = self.projeto
        try:
            surv = pisos.juntar(pr.sessao, pr.historico, list(guids))
        except (ModeloOcupado, pisos.PisoInvalido) as e:
            return self._avisar_edicao(str(e))
        resumo = getattr(pr.historico, "ultimo_resumo", None)
        if resumo is None:
            outros = tuple(g for g in dict.fromkeys(guids) if g != surv)
            resumo = Resumo((), (surv,), outros, (), (), ())
        self._aplicar_resumo(resumo)

    def _menu_contexto_planta(self, pos_global, guids) -> None:
        if self._desenhos_marcados()[1]:
            if not self._edicao_ligada():
                return
            from PySide6.QtWidgets import QMenu
            menu = QMenu(self)
            menu.addAction(self.tr("Mover"), lambda: self._acionar_comando("mover"))
            menu.addAction(self.tr("Copiar"), lambda: self._acionar_comando("copiar"))
            menu.addAction(self.tr("Apagar"), self.apagar_selecao)
            menu.exec(pos_global)
            return
        if not self._edicao_ligada() or not guids:
            return
        try:
            muros, lajes = self._separar_muros_lajes(guids)
            with self.projeto.sessao.ler(espera=0.5) as a:
                forro = any(_eh_forro(a.by_guid(g)) for g in guids)
        except (ModeloOcupado, RuntimeError):
            return
        if not muros and not lajes and not forro and not self._corte_ativo():
            return
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        if self._corte_ativo():
            menu.addAction(self.tr("Mover"), lambda: self._iniciar_mover(tuple(guids)))
            menu.addAction(self.tr("Apagar"), lambda: self.apagar_guids(tuple(guids)))
            return menu.exec(pos_global)
        if len(lajes) >= 2:
            menu.addAction(self.tr("Juntar pisos"), lambda: self._juntar_pisos(lajes))
        if len(lajes) == 1:
            g = lajes[0]
            menu.addAction(self.tr("Dividir piso"), lambda: self._iniciar_dividir_piso(g))
        menu.addAction(self.tr("Mover"), lambda: self._iniciar_mover(tuple(guids)))
        if (ponta := self._ponta_no_clique(pos_global, muros)) is not None:
            guid, qual, bloqueada = ponta
            menu.addAction(self.tr("Permitir juntar") if bloqueada else self.tr("Não juntar nesta ponta"),
                           lambda: self._nao_juntar(guid, qual, not bloqueada))
        menu.exec(pos_global)

    def _ponta_no_clique(self, pos_global, muros):
        """(guid, "inicio" | "fim", bloqueada) da ponta de parede selecionada a até 12 px do clique, ou None."""
        from openbim_app import juncoes
        lig = self.ligacao_ativa()
        if lig is None:
            return None
        pos = lig.widget.mapFromGlobal(pos_global)
        dx, dy = (float(v) for v in self.viewport_3d._eixos_desl[:2])
        achados = []
        try:
            with self.projeto.sessao.ler(espera=0.2) as a:
                for guid in muros:
                    motivo, g = paredes._analisar(a, guid, permitir_abertura=True)
                    if motivo:
                        continue
                    for qual, p in (("inicio", g.p1), ("fim", g.p2)):
                        x, y = lig.widget.mundo_para_tela(p[0] - dx, p[1] - dy)
                        achados.append((math.hypot(x - pos.x(), y - pos.y()), guid, qual))
        except ModeloOcupado:
            return None
        achados = [x for x in achados if x[0] <= 12]
        if not achados:
            return None
        _, guid, qual = min(achados)
        return guid, qual, juncoes.bloqueios(self.projeto.historico._lat, guid)[qual]

    def _nao_juntar(self, guid, ponta, bloquear) -> None:
        from openbim_app import juncoes
        pr = self.projeto
        try:
            resumo = juncoes.nao_juntar(pr.sessao, pr.historico, guid, ponta, bloquear)
        except paredes.ParedeInvalida as e:
            return self._avisar_edicao(str(e))
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        if resumo is not None:
            self._aplicar_resumo(resumo)

    def acao_mover_arvore(self, guids):
        if not self._edicao_ligada() or not self._paredes_de(guids):
            return None
        ac = QAction(self.tr("Mover"), self)
        ac.triggered.connect(lambda _c=False: self._iniciar_mover(tuple(guids)))
        return ac

    def _iniciar_mover(self, guids) -> bool:
        sair = lambda msg: (self._avisar_edicao(msg), self._ocultar_barras_opcoes(),
                              self.coluna_ferramentas.definir_ferramenta("selecionar"),
                              self._atualizar_barra_selecao(), False)[-1]  # noqa: E731
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para mover paredes."))
        lig, des = self._desenhos_marcados()
        if des and not guids:
            return self._iniciar_pontos_desenho(lig, "mover", des)
        ws = self._paredes_de(guids)
        if ws is None:
            return sair(self.tr("Modelo ocupado, tente novamente"))
        if not guids and (lig := self.ligacao_ativa()) is not None:
            return self._iniciar_selecionar_planta(lig, "mover", self._iniciar_mover)
        if not ws:
            # peca de classe que ainda nao move (porta, janela, movel, laje): §7.4, so apaga por enquanto
            return sair(self.tr("Mover esta peça vem depois.") if guids else self.tr("Selecione um ou mais elementos para mover."))
        self._desligar_parede()
        pr = self.projeto
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        lig = self.ligacao_ativa()  # aba da planta na frente: mover na planta, o 3D nao fica armado atras
        if lig is not None:
            # no corte vai a selecao inteira: e ao gravar que se avisa o que nao anda
            ok = self._iniciar_mover_planta(lig, list(guids) if self._corte_ativo() else ws, simbolo)
        else:
            ok = self.viewport_3d._parede_ctrl.iniciar_mover(
                ws, lambda v: self._mover_paredes(ws, v, desconectar=self.barra_mover.desconectar()), simbolo,
            )
        if ok:
            self._ocultar_barras_opcoes(exceto="mover")
            self._barra_mover_visivel(True)
            self.coluna_ferramentas.definir_ferramenta("mover")
        else:
            self._ocultar_barras_opcoes()
            self.coluna_ferramentas.definir_ferramenta("selecionar")
        self._atualizar_barra_selecao()
        return ok

    def _iniciar_mover_planta(self, lig, guids, simbolo) -> bool:
        """Ferramenta de pontos da planta (C10b): ponto base, destino por clique ou distancia + Tab + Enter."""
        from openbim_app.planta2d.edicao_ferramentas import FerramentaMover2D
        from openbim_app.viewport.parede_controle import DesenhoMover
        f = FerramentaMover2D(
            lig, DesenhoMover(0.0, simbolo), lambda: self._mover_selecao_planta(lig, guids), barra=self.barra_mover,
            guids=guids, sessao=self.projeto.sessao,
        )
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.viewport_3d.parar_parede()
        self.viewport_3d.aviso_estado.emit(self.tr("Clique o ponto base do movimento"), 0)
        lig.widget.update()
        return True

    def _iniciar_selecionar_planta(self, lig, nome: str, continuar) -> bool:
        """MM/CC sem nada selecionado: modo "selecione e Enter", depois segue a ferramenta."""
        from openbim_app.planta2d.edicao_ferramentas import FerramentaSelecionar2D
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._ocultar_barras_opcoes()
        f = FerramentaSelecionar2D(lig, continuar)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.coluna_ferramentas.definir_ferramenta(nome)
        self._atualizar_barra_selecao()
        f.dica()
        return True

    def _mover_selecao_planta(self, lig, guids) -> None:
        """`despachar` da ferramenta de mover da planta: um vetor por vez, soma o deslocamento e grava."""
        f = lig.ferramenta
        if f is None:
            return
        pend = list(f.desenho.vetores_pedidos)
        f.desenho.paredes_pedidas.clear()
        if not pend:
            self.viewport_3d.aviso_estado.emit(self.tr("Clique o destino (Shift ortogonal, digite a distância)") if f.desenho._inicio is not None
                                               else self.tr("Clique o ponto base do movimento"), 0)
            return
        desconectar = self.barra_mover.desconectar()
        f.parar()
        mover = self._mover_no_corte if self._corte_ativo() else self._mover_paredes
        mover(guids, pend[0], desconectar=desconectar)
        lig.widget.update()

    def _iniciar_edicao_selecao(self, nome: str, guids=None) -> bool:
        from openbim_app.planta2d.edicao_ferramentas import FerramentaCopiar2D, FerramentaEspelhar2D, FerramentaGirar2D
        sair = lambda msg: (self._avisar_edicao(msg), self._ocultar_barras_opcoes(),
                              self.coluna_ferramentas.definir_ferramenta("selecionar"),
                              self._atualizar_barra_selecao(), False)[-1]  # noqa: E731
        lig = self.ligacao_ativa()
        if lig is None:
            return sair(self.tr("Abra uma planta para usar esta ferramenta."))
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para editar o modelo."))
        guids = self.viewport_3d.guids_selecionados() if guids is None else guids
        if (des := self._desenhos_marcados()[1]) and not guids:
            if nome == "copiar":
                return self._iniciar_pontos_desenho(lig, nome, des)
            return sair(self.tr("Esta ferramenta ainda não vale para desenho 2D."))
        ws = self._paredes_de(guids)
        if ws is None:
            return sair(self.tr("Modelo ocupado, tente novamente"))
        if not guids and nome == "copiar":
            return self._iniciar_selecionar_planta(lig, nome, lambda gs: self._iniciar_edicao_selecao(nome, gs))
        if not ws:
            return sair(self.tr("Selecione um ou mais elementos primeiro."))
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        pr = self.projeto
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        if nome == "copiar":
            f = FerramentaCopiar2D(lig, pr.sessao, pr.historico, ws, simbolo=simbolo, on_aplicado=self._aplicar_resumo)
        elif nome == "girar":
            f = FerramentaGirar2D(lig, pr.sessao, pr.historico, ws, on_aplicado=self._aplicar_resumo)
        else:
            f = FerramentaEspelhar2D(lig, pr.sessao, pr.historico, ws, self.barra_espelhar, on_aplicado=self._aplicar_resumo)
        self._ocultar_barras_opcoes(exceto="espelhar" if nome == "espelhar" else None)
        if nome == "espelhar":
            self._barra_espelhar_visivel(True)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.coluna_ferramentas.definir_ferramenta(nome)
        self._atualizar_barra_selecao()
        f.dica()
        lig.widget.update()
        return True

    def _iniciar_edicao_planta(self, nome: str) -> bool:
        from openbim_app.planta2d.edicao_ferramentas import FerramentaAlinhar2D, FerramentaAparar2D
        sair = lambda msg: (self._avisar_edicao(msg), self._ocultar_barras_opcoes(),
                              self.coluna_ferramentas.definir_ferramenta("selecionar"),
                              self._atualizar_barra_selecao(), False)[-1]  # noqa: E731
        lig = self.ligacao_ativa()
        if lig is None:
            return sair(self.tr("Abra uma planta para usar esta ferramenta."))
        if not self._edicao_ligada():
            return sair(self.tr("Ligue a edição para editar o modelo."))
        if self._desenhos_marcados()[1]:
            return sair(self.tr("Esta ferramenta ainda não vale para desenho 2D."))
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._ocultar_barras_opcoes()
        pr = self.projeto
        cls = FerramentaAlinhar2D if nome == "alinhar" else FerramentaAparar2D
        f = cls(lig, pr.sessao, pr.historico, on_aplicado=self._aplicar_resumo)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.coluna_ferramentas.definir_ferramenta(nome)
        self._atualizar_barra_selecao()
        f.dica()
        lig.widget.update()
        return True

    def _ao_alternar_snap_barra(self, tipo: str, ligado: bool) -> None:
        for lig in self._ligacoes.values():
            lig.widget.definir_snap_habilitado(tipo, ligado)

    def _editar_cota_planta(self, guid: str, chave: str, val_m: float, extra) -> None:
        if not self._edicao_ligada():
            return self._avisar_edicao(self.tr("Ligue a edição para editar."))
        from openbim_app import edicao, esquadrias, estrutura, pisos
        pr = self.projeto
        try:
            if chave == "parede_comprimento":
                r = edicao.redimensionar_parede(pr.sessao, pr.historico, guid, val_m)
                if r is not None:
                    self._aplicar_resumo(r)
            elif chave in ("parede_paralela", "pilar_dist"):
                d_atual, dx, dy = extra
                delta = val_m - d_atual
                if abs(delta) > 1e-9:
                    self._mover_paredes([guid], (delta * dx, delta * dy, 0.0))
            elif chave in ("esquadria_ini", "esquadria_fim"):
                comp, larg = extra
                pos_m = (val_m + larg / 2.0) if chave == "esquadria_ini" else (comp - val_m - larg / 2.0)
                r = esquadrias.deslizar(pr.sessao, pr.historico, guid, pos_m)
                if r is not None:
                    self._aplicar_resumo(r)
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        except (paredes.ParedeInvalida, edicao.MoverInvalido, pisos.PisoInvalido, estrutura.EstruturaInvalida, esquadrias.EsquadriaInvalida) as e:
            self._avisar_edicao(str(e))

    def _iniciar_alca(self, guid: str, ponta: int, x: float, y: float) -> None:
        lig = self.ligacao_ativa()
        if lig is None:
            return
        if not self._edicao_ligada():
            return self._avisar_edicao(self.tr("Ligue a edição para editar."))
        if guid in lig.widget.desenhos_selecionados():
            return self._iniciar_vertice_desenho(lig, guid, ponta, (x, y))
        from openbim_app import edicao, esquadrias
        from openbim_app.planta2d.edicao_ferramentas import FerramentaAlca2D
        pr = self.projeto
        try:
            with pr.sessao.ler(espera=0.2) as a:
                geo, viz = edicao.ler_alca(a, guid)
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        except (paredes.ParedeInvalida, esquadrias.EsquadriaInvalida) as e:
            return self._avisar_edicao(str(e))
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        simbolo = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"][0]
        f = FerramentaAlca2D(lig, pr.sessao, pr.historico, guid, ponta, geo, viz, (x, y), simbolo=simbolo,
                             on_aplicado=self._aplicar_resumo)
        lig.definir_ferramenta(f)
        f.dica()

    def _mover_arrastado(self, guids, vetor) -> None:
        """Arrasto na planta (C10b): as paredes da selecao andam pelo vetor do fantasma, em 1 passo."""
        lig, des = self._desenhos_marcados()
        if des:
            return self._editar_desenhos(lig, "mover", des, vetor)
        if not self._edicao_ligada():
            return self._avisar_edicao(self.tr("Ligue a edição para mover paredes."))
        if self._corte_ativo():
            return self._mover_no_corte(guids, vetor)
        ws = self._paredes_de(guids)
        if ws is None:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        if not ws:
            return self._avisar_edicao(self.tr("Mover esta peça vem depois."))
        self._mover_paredes(ws, (float(vetor[0]), float(vetor[1]), 0.0))

    def _acionar_comando(self, comando):
        if comando == "mover":
            if self.coluna_ferramentas.ferramenta() == "mover":
                self._iniciar_mover(self.viewport_3d.guids_selecionados())
            else:
                self.coluna_ferramentas.escolher_ferramenta("mover")
            return
        if comando in ("selecionar", "parede", "piso", "forro", "rodape", "pilar", "viga", "porta", "janela", "medir", "linha", "area",
                       "copiar", "girar", "espelhar", "alinhar", "aparar_estender"):
            if self.coluna_ferramentas.ferramenta() == comando:
                self._ferramenta_escolhida(comando)
            else:
                self.coluna_ferramentas.escolher_ferramenta(comando)
            return
        if comando == "enquadrar_tudo":
            self.viewport_3d.enquadrar_tudo()
        elif comando == "enquadrar_selecao":
            self.viewport_3d.enquadrar_selecao()
        elif comando == "voar":
            self.viewport_3d.navegacao.iniciar_voo_teclado()

    def _cfg_destruida(self, obj=None):
        if obj is None or obj is self._janela_cfg or not shiboken6.isValid(self._janela_cfg):
            self._janela_cfg = None

    def _atalhos_alterados(self, mapa):
        self.preferencias.atalhos = dict(mapa)
        self.despachante_atalhos.definir_mapa(mapa)
        self._salvar()

    def _tampa_corte_alterada(self, ativa):
        self.viewport_3d.definir_tampa_corte(ativa)
        self.preferencias.tampa_corte = bool(ativa)
        self._salvar()

    def _posicionar_tela_inicial(self) -> None:
        if not hasattr(self, "tela_inicial"):
            return
        topo = self.menuBar().height() if self.menuBar().isVisible() else 0
        rodape = self.statusBar().height() if self.statusBar().isVisible() else 0
        self.tela_inicial.setGeometry(0, topo, self.width(), max(0, self.height() - topo - rodape))
        if self.tela_inicial.isVisible():
            self.tela_inicial.raise_()

    def _tela_inicial_visivel(self) -> bool:
        return self._mostrar_inicio and self.projeto is None and not self.abertura_em_curso() and not self._lote_avulso_3d

    def _ao_receber_dica_3d(self, texto: str) -> None:
        if texto == "Pronto" and self._tela_inicial_visivel() and self.statusBar().currentMessage():
            return
        self.barra_estado.definir_dica(texto)

    def _ao_mudar_pecas_3d(self, lote, _remover) -> None:
        if lote is not None and self.projeto is None and not self.abertura_em_curso() and not self._lote_avulso_3d:
            self._lote_avulso_3d = True
            self._sincronizar_tela_inicial()

    def _sincronizar_tela_inicial(self) -> None:
        if not hasattr(self, "tela_inicial"):
            return
        mostrar = self._tela_inicial_visivel()
        self.viewport_3d.definir_oculto_por_sobreposicao(mostrar)
        if mostrar:
            self.tela_inicial.atualizar()
            self.tela_inicial.show()
            self._posicionar_tela_inicial()
            if not self.statusBar().currentMessage() and not self.last_error:
                self.statusBar().showMessage(self.tr("Escolha um projeto recente ou crie um novo arquivo .ifc."))
        else:
            self.tela_inicial.hide()
            self.viewport_3d._posicionar_cubo()
        if hasattr(self, "barra_superior"):
            self.barra_superior.atualizar()
        if not mostrar or self.isVisible():
            self.coluna_ferramentas.definir_projeto_aberto(not mostrar)
            self.barra_estado.definir_projeto_aberto(not mostrar)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._posicionar_tela_inicial()

    def showEvent(self, event):
        super().showEvent(event)
        self._sincronizar_tela_inicial()
        self._posicionar_tela_inicial()
        if self._dialogo_mouse is None and self.preferencias.modo_mouse is None and self.show_error_dialogs:
            d = self._dialogo_mouse = DialogoEscolhaMouseInicial(self)
            d.modo_escolhido.connect(self._modo_escolhido)
            d.open()
        self._iniciar_integracao_menu_linux()

    def _atualizar_acao_menu_linux(self):
        if self.action_menu_linux is None:
            return
        texto = (
            self.tr("Remover do menu de aplicativos")
            if menu_linux.esta_no_menu()
            else self.tr("Colocar no menu de aplicativos")
        )
        self.action_menu_linux.setText(texto)

    def _avisar_falha_menu_linux(self, exc: OSError, interativo: bool = False):
        registro.log.warning("Nao foi possivel atualizar o menu de aplicativos: %s", exc)
        msg = self.tr("Não foi possível atualizar o menu de aplicativos: %1").replace("%1", str(exc))
        self._aviso_barra(msg)
        if interativo and self.show_error_dialogs:
            QMessageBox.warning(self, self.tr("Menu de aplicativos"), msg)

    def _instalar_no_menu_linux(self, appimage: str, interativo: bool = True) -> bool:
        try:
            menu_linux.instalar_menu_linux(appimage, icone_origem=caminho_icone())
        except OSError as exc:
            self._avisar_falha_menu_linux(exc, interativo=interativo)
            return False
        self._atualizar_acao_menu_linux()
        return True

    def _alternar_menu_linux(self):
        appimage = menu_linux.caminho_appimage()
        if not appimage:
            return
        if menu_linux.esta_no_menu():
            try:
                menu_linux.remover_menu_linux()
            except OSError as exc:
                self._avisar_falha_menu_linux(exc, interativo=True)
                return
            self.preferencias.integracao_menu_linux = False
            self._salvar()
            self._atualizar_acao_menu_linux()
            self._aviso_barra(self.tr("OpenBIM Studio removido do menu de aplicativos."))
            return
        if self._instalar_no_menu_linux(appimage, interativo=True):
            self.preferencias.integracao_menu_linux = True
            self._salvar()
            self._aviso_barra(self.tr("OpenBIM Studio adicionado ao menu de aplicativos."))

    def _iniciar_integracao_menu_linux(self):
        if self._menu_linux_verificado:
            return
        self._menu_linux_verificado = True
        if not menu_linux.rodando_como_appimage() or "--selftest" in sys.argv:
            return
        appimage = menu_linux.caminho_appimage()
        if not appimage:
            return
        if self.preferencias.integracao_menu_linux is True:
            try:
                menu_linux.atualizar_exec_se_mudou(appimage, icone_origem=caminho_icone())
            except OSError as exc:
                self._avisar_falha_menu_linux(exc, interativo=False)
            return
        if self.preferencias.integracao_menu_linux is False or not self.show_error_dialogs:
            return
        if self._dialogo_mouse is not None and self._dialogo_mouse.isVisible():
            self._dialogo_mouse.finished.connect(lambda _r=0: self._perguntar_menu_linux())
        else:
            self._perguntar_menu_linux()

    def _perguntar_menu_linux(self):
        if (
            self._dialogo_menu_linux is not None
            or self.preferencias.integracao_menu_linux is not None
            or not menu_linux.rodando_como_appimage()
            or "--selftest" in sys.argv
            or not self.show_error_dialogs
        ):
            return
        appimage = menu_linux.caminho_appimage()
        if not appimage:
            return
        box = self._dialogo_menu_linux = QMessageBox(
            QMessageBox.Icon.Question,
            self.tr("Menu de aplicativos"),
            self.tr("Colocar o OpenBIM Studio no menu de aplicativos?"),
            parent=self,
        )
        btn_sim = box.addButton(self.tr("Sim"), QMessageBox.ButtonRole.YesRole)
        box.addButton(self.tr("Não"), QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(btn_sim)

        def _ao_responder(_res=0):
            aceitou = box.clickedButton() is btn_sim
            if aceitou:
                ok = self._instalar_no_menu_linux(appimage, interativo=True)
                self.preferencias.integracao_menu_linux = bool(ok)
            else:
                self.preferencias.integracao_menu_linux = False
            self._salvar()
            self._atualizar_acao_menu_linux()

        box.finished.connect(_ao_responder)
        box.open()

    def _modo_escolhido(self, modo):
        self.viewport_3d.navegacao.definir_modo(modo)
        self.preferencias.modo_mouse = modo
        self._salvar()

    def _prefs_unidades(self):
        """Bloco de unidades da lateral; invalido conta como sem preferencia."""
        if self.projeto is None:
            return None
        try:
            return ep.ler_unidades(self.projeto.lateral)
        except ep.EstadoProjetoInvalido as e:
            registro.log.warning("Unidades invalidas, ignorando: %s", e)
            return None

    def _sincronizar_dialogo_unidades(self, d):
        pr = self.projeto
        prefs = self._prefs_unidades()
        try:
            esc = unidades.escolhas(prefs, pr.arquivo) if pr is not None else None
        except Exception as e:  # IFC ilegivel: o dialogo cai no padrao
            registro.log.warning("Unidades ilegiveis: %s", e)
            esc = None
        d.sincronizar_unidades(prefs, editavel=pr is not None and not pr.somente_leitura, escolhas=esc)

    def abrir_configuracoes(self, secao="Mouse e 3D"):
        """Abre (ou reaproveita) a janela de Configurações, sem bloquear. Relê o disco antes."""
        if not self._prefs_sujas:
            self.preferencias.__dict__.update(vars(carregar_preferencias()))
        d = self._janela_cfg
        if d is None or not shiboken6.isValid(d):
            d = self._janela_cfg = JanelaConfiguracoes(self.preferencias, self)
            d.modo_mouse_escolhido.connect(self._modo_escolhido)
            d.velocidade_voo_escolhida.connect(self.viewport_3d.navegacao.definir_velocidade_voo)
            d.atalhos_alterados.connect(self._atalhos_alterados)
            d.tampa_corte_alterada.connect(self._tampa_corte_alterada)
            d.unidades_alteradas.connect(self._unidades_alteradas)
            d.destroyed.connect(lambda _=None, alvo=d: self._cfg_destruida(alvo))
        d.sincronizar_preferencias(self.preferencias)
        self._sincronizar_dialogo_unidades(d)
        d.selecionar_secao(secao)
        d.show()
        d.raise_()
        return d

    def _sincronizar_janela_cfg(self, v=None):
        if self._janela_cfg is not None and shiboken6.isValid(self._janela_cfg):
            self._janela_cfg.sincronizar_velocidade(
                self.preferencias.velocidade_voo if v is None else v
            )

    def _salvar_velocidade(self, v):
        self.preferencias.velocidade_voo = float(v)
        self._salvar()

    def _salvar_largura(self, largura):
        self.preferencias.largura_coluna = int(largura)
        self._salvar()

    def _salvar_vista(self, az, el):
        self.preferencias.vista_inicial = (float(az), float(el))
        self._salvar()

    def _salvar(self):
        try:
            salvar_preferencias(self.preferencias)
            self._prefs_sujas = False
        except (FalhaGravacao, ErroCaminho) as e:
            self._prefs_sujas = True
            registro.log.warning("Nao foi possivel salvar as preferencias: %s", e)
            self.viewport_3d.aviso_estado.emit(self.tr("Não foi possível salvar as preferências; valem só nesta sessão."), 4000)

    def _abrir_configuracoes(self):  # sem argumentos: o bool de triggered não pode virar secao
        self.abrir_configuracoes()

    def _voo_mudou(self, ativo):
        if ativo and hasattr(self, "despachante_atalhos"):
            self.despachante_atalhos.limpar()
        nav = self.viewport_3d.navegacao
        self.barra_estado.definir_voo(ativo, nav.velocidade_voo() if ativo else None)

    def _velocidade_voo_mudou(self, v):
        if self.viewport_3d.navegacao.em_voo():
            self.barra_estado.definir_voo(True, v)

    def _atualizar_fps(self):  # so le o relogio: nunca pede quadro novo (update)
        self.barra_estado.atualizar_fps(*self.viewport_3d.amostras_relogio_ms())
        self._atualizar_menu_editar()
        if self.projeto is not None:
            mod = self._projeto_modificado(self.projeto)
            if mod != self._titulo_modificado:
                self._atualizar_titulo()

    def _build_menus(self):
        file_menu = self.menuBar().addMenu(self.tr("&Arquivo"))
        self.action_new = QAction(self.tr("Novo projeto…"), self)
        self.action_new.setShortcut(QKeySequence.StandardKey.New)
        self.action_new.triggered.connect(lambda _checked=False: self._novo_projeto())
        self.action_open = QAction(self.tr("Abrir projeto…"), self)
        self.action_open.setShortcut(QKeySequence.StandardKey.Open)
        self.action_open.triggered.connect(self._choose_and_open)
        self.action_save = QAction(self.tr("Salvar"), self)
        self.action_save.setShortcut(QKeySequence.StandardKey.Save)
        self.action_save.triggered.connect(lambda _checked=False: self.salvar_projeto())
        self.addAction(self.action_save)
        self.action_save_as = QAction(self.tr("Salvar como…"), self)
        self.action_save_as.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.action_save_as.triggered.connect(lambda _checked=False: self.salvar_projeto_como())
        self.addAction(self.action_save_as)
        self.action_export_2x3 = QAction(self.tr("Exportar cópia em IFC 2x3…"), self)
        self.action_export_2x3.triggered.connect(lambda _checked=False: self.exportar_copia_2x3())
        self.action_quit = QAction(self.tr("Sair"), self)
        self.action_quit.setShortcut(QKeySequence.StandardKey.Quit)
        self.action_quit.triggered.connect(self.close)
        self.action_preferences = QAction(self.tr("Configurações…"), self)
        self.action_preferences.setShortcut(QKeySequence("Ctrl+,"))
        self.action_preferences.triggered.connect(self._abrir_configuracoes)
        file_menu.addAction(self.action_new)
        file_menu.addAction(self.action_open)
        self.menu_recentes = file_menu.addMenu(self.tr("Abrir recentes"))
        self.menu_recentes.aboutToShow.connect(self._atualizar_menu_recentes)
        file_menu.addAction(self.action_save)
        file_menu.addAction(self.action_save_as)
        file_menu.addAction(self.action_export_2x3)
        file_menu.addAction(self.action_preferences)
        file_menu.addSeparator()
        file_menu.addAction(self.action_quit)

        self.menu_editar = self.menuBar().addMenu(self.tr("&Editar"))
        self.menu_editar.aboutToShow.connect(self._atualizar_menu_editar)
        self.action_desfazer, self.action_refazer, self.action_apagar, self.action_renomear = (
            self._acao_editar(self.tr(t), teclas, fn) for t, teclas, fn in (
                ("Desfazer", ("Ctrl+Z",), self.desfazer_global),
                ("Refazer", ("Ctrl+Y", "Ctrl+Shift+Z"), lambda: self.desfazer_global(refazer=True)),
                ("Apagar", ("Delete",), self.apagar_selecao),
                ("Renomear", ("F2",), self.renomear_selecao),
            )
        )
        self.menu_editar.insertSeparator(self.action_apagar)
        self.menu_modelo = self.menuBar().addMenu(self.tr("&Modelo"))
        self.acao_niveis = self.menu_modelo.addAction(self.tr("Níveis…"))
        self.acao_niveis.triggered.connect(lambda _c=False: self.abrir_niveis())
        self.acao_eixos = self.menu_modelo.addAction(self.tr("Eixos…"))
        self.acao_eixos.triggered.connect(lambda _c=False: self.abrir_eixos())
        self.acao_tipos = self.menu_modelo.addAction(self.tr("Tipos do projeto…"))
        self.acao_tipos.triggered.connect(lambda _c=False: self.abrir_tipos())
        self.controle_visibilidade.ao_niveis = lambda g: self.acao_nivel_arvore(g) or self.acao_mover_arvore(g)
        self.controle_visibilidade.ao_apagar = self.apagar_guids
        self.controle_visibilidade.ao_renomear = self.renomear_guid
        self.controle_visibilidade.edicao_ligada = self._edicao_ligada
        self.barra_estado.botao_desfazer.clicked.connect(self.desfazer_global)
        self.viewport_3d.selecao_mudou.connect(lambda _g: self._atualizar_menu_editar())

        view_menu = self.menuBar().addMenu(self.tr("&Vista"))
        for nome in FACES_PT:
            self._add_view_action(view_menu, nome, nome)
        self._add_view_action(view_menu, "Isométrica", "iso")
        self._add_view_action(view_menu, "Vista inicial", "inicial")
        view_menu.addSeparator()
        tudo = QAction("Enquadrar tudo", self)
        tudo.triggered.connect(self._enquadrar_tudo)
        view_menu.addAction(tudo)
        sel = QAction("Enquadrar seleção", self)
        sel.triggered.connect(self._enquadrar_selecao)
        view_menu.addAction(sel)
        view_menu.addSeparator()
        self.acao_grade_eixos = QAction(self.tr("Grade de eixos"), self)
        self.acao_grade_eixos.setCheckable(True)
        self.acao_grade_eixos.setChecked(True)
        self.acao_grade_eixos.toggled.connect(lambda v: self.viewport_3d.definir_eixos_visiveis(v))
        view_menu.addAction(self.acao_grade_eixos)
        view_menu.addSeparator()
        view_menu.addAction(self.painel_propriedades.toggleViewAction())
        view_menu.addAction(self.painel_modelo.toggleViewAction())
        self.menu_plantas = view_menu.addMenu(self.tr("Plantas"))
        self.menu_plantas.aboutToShow.connect(lambda: self._atualizar_menu_plantas("PLANTA"))
        self.menu_plantas_forro = view_menu.addMenu(self.tr("Plantas de forro"))
        self.menu_plantas_forro.aboutToShow.connect(lambda: self._atualizar_menu_plantas("FORRO"))
        self.menu_cortes = view_menu.addMenu(self.tr("Cortes"))
        self.menu_cortes.aboutToShow.connect(lambda: self._atualizar_menu_plantas("CORTE"))
        view_menu.aboutToShow.connect(lambda: self._atualizar_menu_plantas())  # submenu cinza nunca se atualizaria sozinho

        help_menu = self.menuBar().addMenu(self.tr("A&juda"))
        self.action_about = QAction(self.tr("Sobre"), self)
        self.action_about.triggered.connect(self._show_about)
        help_menu.addAction(self.action_about)
        self.action_logs = QAction(self.tr("Abrir pasta de registros"), self)
        self.action_logs.triggered.connect(self.open_log_folder)
        help_menu.addAction(self.action_logs)
        self.action_menu_linux = None
        if menu_linux.rodando_como_appimage():
            self.action_menu_linux = QAction(self)
            self.action_menu_linux.triggered.connect(self._alternar_menu_linux)
            help_menu.addAction(self.action_menu_linux)
            self._atualizar_acao_menu_linux()

    def _atualizar_menu_plantas(self, tipo=None):
        if tipo is None:
            self._agendar_vistas()
            for t in ("PLANTA", "FORRO", "CORTE"):
                self._atualizar_menu_plantas(t)
            return
        menu = {"FORRO": self.menu_plantas_forro, "CORTE": self.menu_cortes}.get(tipo, self.menu_plantas)
        try:
            pr = self.projeto
            if pr is None:
                menu.clear()
                menu.setEnabled(False)
                return
            try:
                with pr.sessao.ler(espera=0.05) as arq:
                    vistas = [v for v in vistas_ifc.listar_vistas(arq) if v.get("tipo") == tipo]
                    sem = [] if tipo == "CORTE" or not self._edicao_ligada() else [(p.GlobalId, p.Name or p.GlobalId)
                                                         for p in vistas_ifc.pavimentos_sem_planta(arq, tipo)]
            except ModeloOcupado as exc:
                registro.log.warning("Menu de plantas adiado, sessão ocupada: %s", exc)
                return
            menu.clear()
            for vista in vistas:
                nome = vista.get("nome")
                if not isinstance(nome, str) or not nome.strip():
                    nome = vista["gid"]
                acao = menu.addAction(nome)
                acao.triggered.connect(lambda _c=False, v=vista: self.abrir_planta(v))
            for gid, nome in sem:  # IFC de fora: a planta nasce no primeiro clique
                acao = menu.addAction(nome)
                acao.triggered.connect(lambda _c=False, g=gid, n=nome, t=tipo: self._criar_planta_do_pavimento(g, n, t))
            if tipo == "CORTE":  # depois da lista: os cortes prontos ficam em cima
                if vistas:
                    menu.addSeparator()
                menu.addAction(self.tr("Novo corte"), self.novo_corte)
            menu.setEnabled(bool(vistas or sem) or tipo == "CORTE")
        except Exception as exc:
            registro.log.warning("Falha ao montar o menu de plantas: %s", exc)

    def _agendar_vistas(self, ms=0) -> None:
        self._timer_vistas.start(ms)

    def _atualizar_vistas(self) -> None:
        painel, pr = self.painel_modelo.painel_vistas, self.projeto
        if pr is None:
            return painel.limpar()
        try:
            with pr.sessao.ler(espera=0) as arq:
                dados = vistas_painel.ler(arq, self._edicao_ligada())
        except ModeloOcupado:  # a lista antiga fica até a sessão soltar
            return self._agendar_vistas(150)
        except Exception as exc:
            registro.log.warning("Falha ao listar as vistas: %s", exc)
            return
        painel.definir(*dados)
        self.abas.atualizar_titulos(dados[0])
        self._ctrl_propriedades.refrescar_vista()

    def _ao_clicar_vista(self, item, _coluna=0) -> None:
        dado = item.data(0, Qt.ItemDataRole.UserRole)
        if dado and dado[0] == "vista":
            self._pavimento_ativo = None
            self._soltar_corte_marcado()
            self._ctrl_propriedades.vista_clicada(dado[1])
            self._atualizar_menu_editar()

    def _desmarcar_vista(self) -> None:
        """Clique no vazio ou Esc: nada marcado na lista e o painel volta para a vista da aba."""
        arvore, ctrl = self.painel_modelo.painel_vistas.arvore, self._ctrl_propriedades
        if arvore.currentItem() is None:
            return
        arvore.setCurrentItem(None)  # só limpar a seleção deixaria Del agir na vista
        arvore.clearSelection()
        if ctrl._clicada is not None:
            self.painel_propriedades.painel_vista.gravar_pendente()
            ctrl.aba_mudou(ctrl._aba)
        self._atualizar_menu_editar()

    def _clique_no_vazio(self, obj, ev) -> bool:
        """Área sem linha da lista de vistas, árvore do modelo, 3D ou planta/corte da aba."""
        arvore, lig = self.painel_modelo.painel_vistas.arvore, self.ligacao_ativa()
        if obj is arvore.viewport():
            return arvore.itemAt(ev.position().toPoint()) is None
        return (obj is self.painel_modelo.arvore_view.viewport() or obj in self.viewport_3d._superficies
                or lig is not None and obj is lig.widget)

    def _editar_vista(self, passo) -> None:
        """Um passo do navegador (renomear, duplicar, apagar) e o Resumo dele pela janela."""
        if not self._edicao_ligada():
            return
        h = self.projeto.historico
        antes = h.ultimo_resumo
        try:
            passo(self.projeto)
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        except Exception as exc:
            registro.log.warning("Falha ao editar a vista: %s", exc)
            self._avisar_edicao(self.tr("Não foi possível alterar esta vista."))
        if h.ultimo_resumo is not antes:
            self._aplicar_resumo(h.ultimo_resumo)

    def _renomear_vista(self, gid, nome) -> None:
        def passo(pr):
            with pr.sessao.escrever(espera=0.2) as esc, pr.historico.transacao(esc, rotulo="Renomear vista") as t:
                vistas_ifc.renomear_vista(t.ifc, gid, nome)
        self._editar_vista(passo)

    def _duplicar_vista(self, gid) -> None:
        self._editar_vista(lambda pr: vistas_edicao.duplicar_vista(pr.sessao, pr.historico, gid))

    def _apagar_vista(self, gid) -> None:
        def passo(pr):
            with pr.sessao.ler(espera=0.2) as arq:
                nome = vistas_ifc.ler_vista(arq, gid)["nome"] or gid
                pranchas, desenhos = vistas_painel.usos(arq, pr.lateral, gid)
            if self._confirmar_apagar_vista(nome, pranchas, desenhos):
                vistas_edicao.apagar_completo(pr.sessao, pr.historico, gid)
        self._editar_vista(passo)

    def _confirmar_apagar_vista(self, nome, pranchas, desenhos) -> bool:
        from openbim_app.tema import _DialogoConfirmarV4
        texto = self.tr("Apagar a vista \"%s\"?\nEla está em %d prancha(s) e tem %d desenho(s) 2D. Ctrl+Z traz de volta.")
        texto = texto % (nome, pranchas, desenhos) if pranchas or desenhos else self.tr("Apagar %s?\nCtrl+Z traz de volta.") % nome
        box = _DialogoConfirmarV4(self.tr("Apagar vista"), texto, self.tr("Apagar vista"), parent=self)
        box.exec()
        return box.clickedButton() is box.sim

    def _criar_planta_do_pavimento(self, gid_pav, nome_pav, tipo="PLANTA"):
        if not self._edicao_ligada():
            return
        pr = self.projeto
        try:
            with pr.sessao.escrever(espera=1.0) as esc:
                with pr.historico.transacao(esc, rotulo="Criar planta") as t:  # IFC so grava em passo desfazivel
                    prefixo = self.tr("Planta de forro") if tipo == "FORRO" else self.tr("Planta")
                    gid = vistas_ifc.criar_planta_do_pavimento(
                        esc.arquivo, esc.arquivo.by_guid(gid_pav), prefixo + " " + nome_pav, tipo=tipo)
            with pr.sessao.ler(espera=1.0) as arq:
                vista = vistas_ifc.ler_vista(arq, gid)
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        except Exception as exc:
            registro.log.warning("Falha ao criar a planta do pavimento: %s", exc)
            return self._avisar_edicao(self.tr("Não foi possível criar a planta deste pavimento."))
        self._aplicar_resumo(t.resumo)
        self.abrir_planta(vista)

    def novo_corte(self) -> bool:
        """Vista > Cortes > Novo corte (F2-V2D-B5): só na planta, com a edição ligada."""
        lig = self.ligacao_ativa()
        msg = None
        if lig is None or getattr(lig, "_tipo", None) in ("FORRO", "CORTE"):
            msg = self.tr("Abra uma planta para criar um corte.")
        elif not self._edicao_ligada():
            msg = self.tr("Ligue a edição para criar cortes.")
        self._desarmar_no_corte()  # antes do aviso: parar() limpa a barra de estado
        if msg:
            self._avisar_edicao(msg)
            return False
        from openbim_app.planta2d.corte_ferramenta import FerramentaCorte  # tardio: regra 9
        simbolo = unidades.escolhas(self._prefs_unidades(), self.projeto.arquivo)["comprimento"][0]
        f = FerramentaCorte(lig, partial(self._gravar_corte, lig), simbolo, self._profundidade_corte,
                            self.viewport_3d._caixa_total())
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        f.dica()
        return True

    def _gravar_corte(self, lig, p1, p2, lado, profundidade) -> bool:
        from openbim_app.planta2d.ferramentas import desl_xy  # tardio: regra 9
        pr, desl, caixa = self.projeto, lig._desl_3d(), self.viewport_3d._caixa_total()
        dx, dy = desl_xy(lig)
        mundo = [(p[0] + dx, p[1] + dy) for p in (p1, p2, lado)]
        z0, z1 = (0.0, 0.0) if caixa is None else (float(caixa[0][2]) + desl[2], float(caixa[1][2]) + desl[2])
        try:
            with pr.sessao.escrever(espera=1.0) as esc:
                with pr.historico.transacao(esc, rotulo="Criar corte") as t:
                    usados = {v["nome"] for v in vistas_ifc.listar_vistas(esc.arquivo)}
                    nome = next(n for i in itertools.count(1) if (n := self.tr("Corte %s") % _letras(i)) not in usados)
                    gid = vistas_ifc.criar_corte(esc.arquivo, nome, *mundo, profundidade,
                                                 (z0 - FOLGA_CORTE_M, z1 + FOLGA_CORTE_M))
                    vista = vistas_ifc.ler_vista(esc.arquivo, gid)  # sem 2ª leitura: falhar aqui não deixa corte gravado
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
            return False
        except Exception as exc:
            registro.log.warning("Falha ao criar o corte: %s", exc)
            self._avisar_edicao(self.tr("Não foi possível criar o corte."))
            return False
        self._profundidade_corte = profundidade
        self._aplicar_resumo(t.resumo)
        self._parar_ferramentas_planta(alvo=lig)  # antes de trocar de aba
        self.abrir_planta(vista)
        return True

    def _abrir_corte(self, gid) -> None:
        try:
            with self.projeto.sessao.ler(espera=0.5) as a:
                vista = vistas_ifc.ler_vista(a, gid)
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        except KeyError:  # sumiu entre o desenho e o clique
            return
        self.abrir_planta(vista)

    def _menu_linha_corte(self, gid, pos_global, x, y) -> None:
        if not self._edicao_ligada():
            return
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        marcado = self._corte_marcado()
        if marcado == gid:
            menu.addAction(self.tr("Abrir"), lambda: self._abrir_corte(gid))
            menu.addAction(self.tr("Renomear"), lambda: self._renomear_corte(gid))
            if self.ligacao_ativa().widget.edicao_corte.corte().vertical:
                menu.addAction(self.tr("Inverter lado"), lambda: self._inverter_corte(gid))
        menu.addAction(self.tr("Alterar profundidade"), lambda: self._alterar_profundidade(gid, x, y))
        if marcado == gid:
            menu.addAction(self.tr("Apagar"), lambda: self._apagar_vista(gid))
        menu.exec(pos_global)

    # --- corte marcado na planta (F2-S13-V08) ---
    def _corte_marcado(self):
        lig = self.ligacao_ativa()
        return None if lig is None else lig.widget.corte_marcado()

    def _soltar_corte_marcado(self) -> None:
        if self._corte_marcado():
            self.ligacao_ativa().widget.edicao_corte.marcar(None)

    def _ao_marcar_corte(self, gid) -> None:
        ctrl = self._ctrl_propriedades
        if gid:
            if self.viewport_3d.guids_selecionados():  # peça que a planta não mostra
                self.viewport_3d.definir_selecao(())
            self._pavimento_ativo = None
            ctrl.vista_clicada(gid)
        elif ctrl._clicada is not None:
            ctrl.aba_mudou(ctrl._aba)
        self._atualizar_menu_editar()

    def _editar_corte(self, gid, rotulo, mudar) -> None:
        """Um gesto, um passo de desfazer."""
        def passo(pr):
            with pr.sessao.escrever(espera=0.2) as esc, pr.historico.transacao(esc, rotulo=rotulo) as t:
                mudar(t.ifc, gid)
        self._editar_vista(passo)

    def _mover_corte(self, gid, dx, dy) -> None:
        self._editar_corte(gid, "Mover corte", lambda f, g: vistas_ifc.mover_corte(f, g, (dx, dy)))

    def _esticar_corte(self, gid, ponta, s) -> None:
        def mudar(f, g):
            umin, umax = vistas_ifc.ler_quadro(f, g).janela[:2]
            vistas_ifc.esticar_corte(f, g, umin + s if ponta == "p1" else umin, umax + s if ponta == "p2" else umax)
        self._editar_corte(gid, "Esticar corte", mudar)

    def _inverter_corte(self, gid) -> None:
        self._editar_corte(gid, "Inverter corte", vistas_ifc.inverter_corte)

    def _renomear_corte(self, gid) -> None:
        if not self._edicao_ligada():
            return
        try:
            with self.projeto.sessao.ler(espera=0.5) as a:
                nomes = {v["gid"]: (v["nome"] or "").strip() for v in vistas_ifc.listar_vistas(a)}
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        novo, ok = QInputDialog.getText(self, self.tr("Renomear"), self.tr("Nome do corte:"), text=nomes.get(gid, ""))
        novo = novo.strip()
        if not ok or not novo or novo == nomes.get(gid):
            return
        if any(g != gid and n.casefold() == novo.casefold() for g, n in nomes.items()):
            return self._avisar_edicao(self.tr("Já existe uma vista com este nome."))
        self._renomear_vista(gid, novo)

    def _alterar_profundidade(self, gid, x, y) -> None:
        """Mesmo campo do Novo corte (B7), com a profundidade atual; (x, y) = clique local na planta."""
        lig = self.ligacao_ativa()
        linha = next((c for c in lig.widget.cortes() if c.gid == gid), None) if lig is not None else None
        if linha is None:
            return
        try:
            with self.projeto.sessao.ler(espera=0.5) as a:
                q = vistas_ifc.ler_quadro(a, gid)
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        except (KeyError, ValueError):
            return
        self._desarmar_no_corte()  # antes do aviso: parar() limpa a barra de estado
        if not q.vertical:
            return self._avisar_edicao(self.tr("Corte de outro programa: só dá para ver."))
        from openbim_app.planta2d.corte_ferramenta import FerramentaCorte  # tardio: regra 9
        simbolo = unidades.escolhas(self._prefs_unidades(), self.projeto.arquivo)["comprimento"][0]
        f = FerramentaCorte(lig, lambda *a: self._gravar_profundidade(gid, a[-1]), simbolo,
                            q.profundidade, self.viewport_3d._caixa_total())
        lig.definir_ferramenta(f)
        k = 40 * lig.widget.metros_por_px()  # o campo fica junto do clique, do lado para onde o corte olha
        f.editar((linha.p1, linha.p2), (x + linha.olhar[0] * k, y + linha.olhar[1] * k))

    def _gravar_profundidade(self, gid, profundidade) -> bool:
        """False mantém o campo aberto (modelo ocupado ou erro); True fecha."""
        pr = self.projeto
        try:
            with pr.sessao.escrever(espera=1.0) as esc:
                with pr.historico.transacao(esc, rotulo="Mudar profundidade do corte") as t:
                    vistas_ifc.mudar_profundidade(esc.arquivo, gid, profundidade)
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
            return False
        except ValueError as exc:  # volume girado ou sumido: tentar de novo não adianta
            registro.log.warning("Profundidade recusada: %s", exc)
            self._parar_ferramentas_planta()
            self._avisar_edicao(self.tr("Este corte veio de outro programa: só dá para ver."))
            return False
        except Exception as exc:
            registro.log.warning("Falha ao mudar a profundidade: %s", exc)
            self._avisar_edicao(self.tr("Não foi possível mudar a profundidade."))
            return False
        self._aplicar_resumo(t.resumo)
        return True

    def abrir_planta(self, vista):
        if vista.get("tipo") == "3D":  # não tem aba própria: leva a câmera da aba 3D
            return self.vistas_3d.abrir(vista["gid"])
        i = self.abas.abrir_planta(vista)
        if self.projeto is not None and self.ligacao_planta(vista["gid"]) is None:
            from openbim_app.planta2d.corte_ligacao import LigacaoCorte  # tardio: puxa obim_geometria (regra 9)
            from openbim_app.planta2d.ligacao import LigacaoPlanta
            lig = (LigacaoCorte if vista.get("tipo") == "CORTE" else LigacaoPlanta)(self, vista, parent=self)
            lig.simplificada_mudou.connect(self._atualizar_aviso_planta)
            for sinal in (lig.ferramenta_trocada, lig.planta_atualizada, lig.widget.vista_mudou):
                sinal.connect(self._tb_selecao.agendar)
            self._ligacoes[vista["gid"]] = lig
            gid = vista["gid"]  # X da aba nao passa pela janela: o destroyed do widget limpa o dicionario
            lig.widget.destroyed.connect(lambda *_, g=gid, l=lig: self._ligacoes.get(g) is l and self._ligacoes.pop(g, None))
            lig.widget.cursor_movido.connect(lambda x, y, l=lig: self._xy_da_planta(l, x, y))  # X/Y seguem o mouse
            lig.widget.mover_pedido.connect(self._mover_arrastado)  # arrastar peca selecionada (C10b)
            lig.widget.desenhos_mudaram.connect(self._ao_mudar_desenhos)
            lig.widget.desenhos_mudaram.connect(self._tb_selecao.agendar)
            lig.widget.vista_mudou.connect(self._atualizar_barra_desenho_sel)  # desfazer troca o tipo sem mudar a seleção
            lig.widget.menu_contexto_pedido.connect(self._menu_contexto_planta)
            lig.widget.corte_pedido.connect(self._abrir_corte)
            lig.widget.menu_corte_pedido.connect(self._menu_linha_corte)
            lig.widget.edicao_corte.editavel = lambda: self._edicao_ligada()
            lig.widget.corte_marcado_mudou.connect(self._ao_marcar_corte)
            lig.widget.corte_movido.connect(self._mover_corte)
            lig.widget.corte_esticado.connect(self._esticar_corte)
            lig.widget.corte_invertido.connect(self._inverter_corte)
            hab = self.barra_estado.snaps_habilitados()
            for tipo in ("final", "meio", "intersecao", "perpendicular"):
                lig.widget.definir_snap_habilitado(tipo, tipo in hab)
            lig.widget.snap_capturado.connect(self.barra_estado.definir_snap_ativo)
            lig.widget.cota_editada.connect(self._editar_cota_planta)
            lig.widget.alca_pedida.connect(self._iniciar_alca)
            if self._modelo_ifc is not None:
                simb = unidades.escolhas(self._prefs_unidades(), self._modelo_ifc)["comprimento"][0]
                lig.widget.definir_simbolo_cota(simb)
            self.abas.trocar_pagina(i, lig.widget)
            self._ao_mudar_aba_vistas()  # a ligacao so nasce aqui: a troca de aba ja passou sem ela para armar a parede
            self._atualizar_aviso_planta()
        return i

    def gerente_planta(self):
        if self._gerente_planta is None:
            from openbim_app.desenho.gerente import GerenteDesenho  # tardio (ADR-004)
            self._gerente_planta = GerenteDesenho(teto_memoria_mb=3800.0, parent=self)
        return self._gerente_planta

    def _atualizar_aviso_planta(self, *_) -> None:
        """Aviso na barra so com uma planta simplificada na frente (nao usa showMessage: ele apagaria o aviso)."""
        try:
            lig = self.ligacao_ativa()
            self._aviso_planta.setVisible(lig is not None and lig.simplificada())
        except RuntimeError:  # janela em destruicao
            pass

    def ligacao_planta(self, gid):
        lig = self._ligacoes.get(gid)
        return lig if lig is not None and lig.aberta() else None

    def ligacao_ativa(self):
        if self.abas.aba_3d_ativa():
            return None
        return self.ligacao_planta(getattr(self.abas.pilha.currentWidget(), "_gid_vista", None))

    def _ao_aba_fechada(self, gid) -> None:
        """Fechar aba de planta (X, fechar_aba ou fechar_plantas): desarma so a ferramenta da ligacao fechada."""
        lig = self._ligacoes.pop(gid, None)
        if lig is not None:
            self._parar_ferramentas_planta(alvo=lig)
            lig.fechar()
        self._ao_mudar_aba_vistas()

    def _fechar_ligacoes(self) -> None:
        for lig in self._ligacoes.values():
            self._parar_ferramentas_planta(alvo=lig)  # troca de projeto: nada armado sobre ligacao morta
            lig.fechar()
        self._ligacoes.clear()
        self._cache_completo.clear()
        self._profundidade_corte = None  # troca de projeto

    def fechar_aba(self, indice):
        return self.abas.fechar_aba(indice)  # o sinal aba_fechada cuida do desarme e da ligacao

    def _acao_editar(self, texto, teclas, fn):
        ac = QAction(texto, self)
        ac.setShortcuts([QKeySequence(t) for t in teclas])
        ac.triggered.connect(lambda _checked=False: fn())
        self.menu_editar.addAction(ac)
        self.addAction(ac)  # o atalho vale com o menu fechado
        return ac

    def _edicao_ligada(self) -> bool:
        pr = self.projeto
        return pr is not None and not self.abertura_em_curso() and not pr.somente_leitura and pr.autosave is not None

    def _atualizar_menu_editar(self) -> None:
        pr = self.projeto
        h = pr.historico if pr is not None and not self.abertura_em_curso() else None
        for ac, base, rotulo, pode in (
            (self.action_desfazer, "Desfazer", h and h.rotulo_desfazer, h and h.pode_desfazer),
            (self.action_refazer, "Refazer", h and h.rotulo_refazer, h and h.pode_refazer),
        ):
            ac.setText(self.tr(base) + (f": {rotulo}" if rotulo else ""))
            ac.setEnabled(bool(pode))
        sel = len(self.viewport_3d.guids_selecionados()) if self._edicao_ligada() else 0
        corte = bool(self._edicao_ligada() and self._corte_marcado())
        vista = bool(self._edicao_ligada() and self.painel_modelo.painel_vistas.vista_marcada())
        self.action_apagar.setEnabled(sel > 0 or corte or vista or bool(self._edicao_ligada() and self._desenhos_marcados()[1]))
        self.action_renomear.setEnabled(sel == 1 or corte or (self._edicao_ligada() and self._pavimento_ativo is not None))
        self.acao_niveis.setEnabled(self._edicao_ligada())
        self.acao_eixos.setEnabled(self._edicao_ligada())
        self.acao_tipos.setEnabled(self._edicao_ligada())
        if hasattr(self, "barra_superior"):
            self.barra_superior.atualizar()

    def desfazer_global(self, refazer: bool = False) -> None:
        """Ctrl+Z e Ctrl+Y do projeto inteiro (modelo e pastas); a sessão das pastas guarda o mesmo histórico e avisa os ouvintes."""
        if self.projeto is not None and not self.abertura_em_curso():
            if not refazer and self.viewport_3d.parede_ativa():
                self.viewport_3d.encerrar_cadeia_parede()
            lig = None if refazer else self.ligacao_ativa()  # Ctrl+Z na cadeia da planta termina a cadeia (S04 §4.2)
            if lig is not None and hasattr(lig.ferramenta, "encerrar_cadeia"):  # piso, forro e estrutura nao tem
                lig.ferramenta.encerrar_cadeia()
            if refazer:  # gravar o pendente agora apagaria o que há para refazer
                self.painel_propriedades.painel_campos.reverter()
                self.painel_propriedades.painel_vista.reverter()
                self.painel_propriedades.painel_nivel.reverter()
            elif not self._gravar_campo_pendente():
                return
            sp = self.painel_modelo.sessao_pastas
            self._aplicar_resumo((sp.refazer if refazer else sp.desfazer)())
        self._atualizar_menu_editar()

    def _aplicar_resumo(self, resumo=None, *, cancelar: bool = False, _tentativa: int = 0) -> None:
        """Reflete a sessão no 3D sem rereler o arquivo: peças do 3D que não existem mais somem."""
        pr = self.projeto
        raiz = self.painel_modelo._raiz_original
        if pr is not None and (self._produtos_3d or raiz is not None):
            alvos = None if resumo is None else {*resumo.criados, *resumo.alterados, *resumo.apagados}
            try:
                if alvos is not None and not alvos:
                    apagados = set(self.viewport_3d.guids_apagados()) | set(self.painel_modelo._apagados)
                    nomes = dict(self.painel_modelo._nomes_novos)
                else:
                    arvore = mapa_elementos(raiz) if raiz is not None else {}
                    with pr.sessao.ler(espera=0) as a:
                        if alvos is None:
                            apagados, nomes = set(), {}
                            for g in self._produtos_3d:
                                try:
                                    a.by_guid(g)
                                except RuntimeError:
                                    apagados.add(g)
                            if raiz is not None and raiz.guid:  # nome do projeto (no raiz)
                                novo = a.by_guid(raiz.guid).Name or "Sem nome"
                                if novo != raiz.nome:
                                    nomes[raiz.guid] = novo
                            for g, (nome, classe) in arvore.items():  # arvore, pastas, ficha e camadas
                                try:
                                    novo = a.by_guid(g).Name or classe
                                except RuntimeError:
                                    apagados.add(g)
                                else:
                                    if novo != nome:
                                        nomes[g] = novo
                        else:
                            apagados = set(self.viewport_3d.guids_apagados()) | set(self.painel_modelo._apagados)
                            nomes = dict(self.painel_modelo._nomes_novos)
                            for g in alvos:
                                try:
                                    ent = a.by_guid(g)
                                except RuntimeError:
                                    if g in self._produtos_3d or g in arvore:
                                        apagados.add(g)
                                    nomes.pop(g, None)
                                    continue
                                apagados.discard(g)
                                if raiz is not None and g == raiz.guid:
                                    novo = ent.Name or "Sem nome"
                                    if novo != raiz.nome:
                                        nomes[g] = novo
                                    else:
                                        nomes.pop(g, None)
                                elif g in arvore:
                                    nome, classe = arvore[g]
                                    novo = ent.Name or classe
                                    if novo != nome:
                                        nomes[g] = novo
                                    else:
                                        nomes.pop(g, None)
            except ModeloOcupado:  # autosave ou gravação segurando a trava: tenta de novo logo
                apagados = None
                if _tentativa < 10:
                    QTimer.singleShot(150, lambda: self._aplicar_resumo(_tentativa=_tentativa + 1))
            if apagados is not None:
                self.viewport_3d.definir_apagados(apagados)
                self.controle_visibilidade.apagados = frozenset(apagados)
                self.painel_modelo.aplicar_edicao(apagados, nomes)
                self._ctrl_propriedades.refrescar()
        self._fechar_abas_orfas()
        self._agendar_vistas()
        if cancelar:
            self.viewport_3d.limpar_selecao()
            self.viewport_3d._medicao_ctrl.limpar()
        self._atualizar_titulo()
        self._atualizar_menu_editar()
        if not self._seguir_niveis() and resumo is not None and pr is not None and self.viewport_3d._cena is not None:
            self._pedir_parcial(pr, resumo)
        if resumo is not None:
            for lig in list(self._ligacoes.values()):
                lig.passo(resumo)

    def _fechar_abas_orfas(self) -> None:
        """Desfazer/refazer: fecha abas de vista cujo gid sumiu do IFC (o sinal aba_fechada solta a ligacao)."""
        gids = [g for g in (getattr(self.abas.pilha.widget(i), "_gid_vista", None) for i in range(1, self.abas.barra.count())) if g]
        if not gids or self.projeto is None:
            return
        try:
            with self.projeto.sessao.ler(espera=0) as a:
                vivos = set()
                for g in gids:
                    try:
                        a.by_guid(g)
                        vivos.add(g)
                    except RuntimeError:
                        pass
        except ModeloOcupado:
            return
        for g in gids:
            if g not in vivos and (i := self.abas.indice_da_vista(g)) is not None:
                self.abas.fechar_aba(i)

    def _parede_criada(self, guid: str) -> None:
        from openbim_app.transacao import Resumo
        pr, vizinhas = self.projeto, ()
        ultimo = pr.historico.ultimo_resumo if pr is not None else None
        if ultimo is not None and guid in ultimo.criados:  # as vizinhas que a junção mudou se redesenham junto
            vizinhas = ultimo.alterados
            try:
                with pr.sessao.ler(espera=0) as a:
                    vizinhas = tuple(g for g in vizinhas if a.by_guid(g).is_a("IfcWall"))
            except ModeloOcupado:
                pass  # a tela não espera: vão todas as alteradas (refaz a mais, nunca a menos)
        self._aplicar_resumo(Resumo((guid,), vizinhas, (), (), (), ()))

    def _pedir_parcial(self, pr, resumo) -> None:
        """Lote parcial das peças afetadas pelo passo: geometria numa thread sob ler(); passo novo descarta o resultado velho."""
        if self.viewport_3d.carga_em_curso():
            self._invalidar_parcial()
            return self._recarga_inteira(pr)
        self._parcial_pend.append(resumo)
        self._parcial_gen += 1
        gen, pend, desl = self._parcial_gen, list(self._parcial_pend), self.viewport_3d._adaptador.deslocamento.copy()

        from openbim_app.viewport import atualizacao_3d as A3  # tardio: puxa obim_geometria (regra 9; o --selftest sem geometria nao pode importar)

        def trabalho():
            try:
                with pr.sessao.ler(espera=5.0) as a:
                    if gen != self._parcial_gen:
                        return  # obsoleta: outro pedido ou recarga inteira chegou enquanto esperava o ler()
                    afs = [A3.afetados(a, r) for r in pend]
                    af = A3.Afetados(frozenset().union(*(x.refazer for x in afs)), frozenset().union(*(x.remover for x in afs)))
                    if A3.passa_do_teto(af):
                        res = None  # shortcut: teto fixo, recarga inteira (spec F2-S04 §6)
                    elif not af.refazer and not af.remover:
                        res = ((), None, {})
                    else:
                        pecas = {g: (e.is_a(), e.Name) for g in af.refazer for e in (a.by_guid(g),)}
                        res = (sorted(af.remover), A3.lote_parcial(a, sorted(af.refazer), desl), pecas)
            except Exception as exc:  # a crua do iterador inclusive: cai na recarga inteira
                registro.log.warning("Parcial do 3D falhou: %s", exc)
                res = None
            try:
                self._grav_fim.emit(lambda: self._parcial_pronto(pr, gen, res))
            except RuntimeError:  # janela já destruída
                pass

        threading.Thread(target=trabalho, daemon=True).start()

    def _parcial_pronto(self, pr, gen, res) -> None:
        if gen != self._parcial_gen or self.projeto is not pr:
            return  # chegou passo novo (refeito com todos os pendentes) ou o projeto fechou
        self._parcial_pend = []
        if res is not None:
            for g in set(res[0]) - set(res[2]):  # só o que sai de vez; peça só alterada segue conhecida
                self._produtos_3d.pop(g, None)  # se voltar (undo), conta como nova e remonta árvore/visibilidade
        if res is None or self.viewport_3d.carga_em_curso():
            return self._recarga_inteira(pr)
        remover, lote, pecas = res
        if not remover and lote is None:
            return
        if lote is not None and not np.allclose(lote.deslocamento, self.viewport_3d._adaptador.deslocamento):
            return self._recarga_inteira(pr)  # recarga inteira mudou o deslocamento: lote velho não vai à cena
        novas = any(g not in self._produtos_3d for g in pecas)
        try:
            self.viewport_3d.atualizar_pecas(lote, remover)
        except Exception as exc:
            registro.log.warning("Aplicar parcial no 3D falhou: %s", exc)
            return self._recarga_inteira(pr)
        self._produtos_3d.update(pecas)
        if novas:  # árvore e mapas da visibilidade remontam com a peça (e categoria) nova
            self.painel_modelo.carregar_sessao(pr.sessao)

    def _invalidar_parcial(self) -> None:
        """Recarga inteira ou projeto trocado: o parcial em curso fica obsoleto e nada fica pendente."""
        self._parcial_pend, self._parcial_gen = [], self._parcial_gen + 1

    def _recarga_inteira(self, pr, _tentativa: int = 0) -> None:
        if self.projeto is not pr:
            return
        try:
            with pr.sessao.ler(espera=0) as a:
                self._recarregar_3d(a)
        except ModeloOcupado:
            if _tentativa < 10:
                QTimer.singleShot(150, lambda: self._recarga_inteira(pr, _tentativa + 1))
        except Exception as exc:
            registro.log.warning("Recarga do 3D falhou: %s", exc)

    def aguardar_3d(self, limite_s: float) -> bool:
        """Processa eventos até nenhum parcial pendente; True se terminou no limite."""
        fim = time.monotonic() + limite_s
        while self._parcial_pend and time.monotonic() < fim:
            QApplication.processEvents()
            time.sleep(0.005)
        return not self._parcial_pend

    def _seguir_niveis(self, _tentativa: int = 0) -> bool:
        """Lista de níveis mudou: árvore remonta e avisa; cota mudou com peças no 3D (ou peça voltou): 3D recarrega.
        Devolve True se recarregou o 3D inteiro."""
        recarregou = False
        pr = self.projeto
        if pr is None:
            return False
        try:
            with pr.sessao.ler(espera=0) as a:
                lista, base = nv.ler_niveis(a), self._niveis
                self._niveis = (pr, lista)
                self._enviar_eixos(a, lista)
                if base is None or base[0] is not pr or self.abertura_em_curso():
                    return False
                voltou = any(self._existe(a, g) for g in self._fora_copia)
                volta_arvore = any(self._existe(a, g) for g in self._fora_arvore)
                antigas = {n.guid: n.cota for n in base[1]}
                cota = bool(self._produtos_3d) and any(n.guid in antigas and antigas[n.guid] != n.cota for n in lista)
                if lista == base[1] and not voltou and not volta_arvore:
                    return False
                raiz = self.painel_modelo._raiz_original
                fora_arvore = frozenset(
                    g for g in (set(mapa_elementos(raiz) if raiz else ()) | self._fora_arvore) if not self._existe(a, g)
                )
                if cota or voltou:
                    try:
                        self._recarregar_3d(a)
                        recarregou = True
                    except Exception as exc:
                        registro.log.warning("Recarga do 3D falhou: %s", exc)
        except ModeloOcupado:
            if _tentativa < 10:
                QTimer.singleShot(150, lambda: self._seguir_niveis(_tentativa + 1))
            return False
        except nv.NivelInvalido:
            self._eixos_sem_niveis(pr)
            return False
        self._fora_arvore = fora_arvore
        self.painel_modelo.carregar_sessao(pr.sessao)
        if lista != base[1]:
            self.niveis_mudaram.emit()  # fora do ler(): quem ouve lê a sessão
        return recarregou

    def _enviar_eixos(self, a, lista) -> None:
        """Grade e cotas (metros) para o 3D; só quando mudam."""
        esc = UU.calculate_unit_scale(a)
        novo = (eixos.segmentos(a), sorted(round(n.cota * esc, 6) for n in lista))
        if novo != self._eixos_ult:
            self._eixos_ult = novo
            self.viewport_3d.definir_eixos(*novo)

    def _eixos_ao_abrir(self, _tentativa: int = 0) -> None:
        pr = self.projeto
        if pr is None:
            return
        self._eixos_ult = None
        try:
            with pr.sessao.ler(espera=0) as a:
                self._enviar_eixos(a, nv.ler_niveis(a))
        except ModeloOcupado:
            if _tentativa < 10:
                QTimer.singleShot(150, lambda: self._eixos_ao_abrir(_tentativa + 1))
        except nv.NivelInvalido:
            self._eixos_sem_niveis(pr)
        except Exception as exc:
            registro.log.warning("Eixos ignorados: %s", exc)
            self._eixos_ult = None
            self.viewport_3d.definir_eixos([], [])

    def _eixos_sem_niveis(self, pr) -> None:
        """Níveis inválidos: mostra só a grade do próprio arquivo (sem cotas), nunca a do projeto anterior."""
        try:
            with pr.sessao.ler(espera=0) as a:
                segs = eixos.segmentos(a)
        except Exception as exc:
            registro.log.warning("Eixos ignorados: %s", exc)
            segs = []
        if (segs, []) != self._eixos_ult:
            self._eixos_ult = (segs, [])
            self.viewport_3d.definir_eixos(segs, [])

    @staticmethod
    def _existe(a, guid) -> bool:
        try:
            a.by_guid(guid)
        except RuntimeError:
            return False
        return True

    def _recarregar_3d(self, a) -> None:
        """Copia a sessão (a, sob ler()) fora da pasta do projeto e abre no 3D, mantendo câmera, corte e seleção.
        shortcut: recarga inteira; trocar por Cena.atualizar (só as peças movidas) na F2-S04."""
        self._invalidar_parcial()
        self._fora_copia = frozenset(g for g in set(self._produtos_3d) | self._fora_copia if not self._existe(a, g))
        self._gravar_copia(self.projeto, self._abrir_copia_3d)

    def _gravar_copia(self, pr, depois, falha=None) -> None:
        """Grava a cópia da sessão numa thread (ela segura ler()); na interface: depois(copia) ou falha(). Cancelada: a thread apaga a cópia."""
        if self._grav_cancel is not None:  # uma gravação em curso: esta roda depois dela
            self._grav_pendente = (pr, depois, falha)
            return
        fd, copia = tempfile.mkstemp(prefix="obim_", suffix=".ifc")
        os.close(fd)
        cancel = self._grav_cancel = threading.Event()
        self.statusBar().showMessage(self.tr("Atualizando o desenho 3D..."))

        def fim(ok):
            if cancel.is_set():
                self._apagar(copia)
                return
            self._grav_cancel = None
            self.statusBar().showMessage(self.tr("Pronto") if ok else self.tr("Não foi possível atualizar o desenho 3D."))
            if ok:
                depois(copia)
            elif falha is not None:
                falha()
            p, self._grav_pendente = self._grav_pendente, None
            if p is not None:
                self._gravar_copia(*p)

        def trabalho():
            try:
                with pr.sessao.ler(espera=1.0) as a:
                    a.write(copia)
                ok = True
            except Exception as exc:
                registro.log.warning("Cópia da sessão para o 3D falhou: %s", exc)
                ok = False
            if not ok:
                self._apagar(copia)
            try:
                if not cancel.is_set():
                    self._grav_fim.emit(lambda: fim(ok))
                    return
            except RuntimeError:  # janela já destruída
                pass
            self._apagar(copia)  # sem emit: sempre apaga (o cancelar pode chegar entre as conferências)

        th = threading.Thread(target=trabalho, daemon=True)
        self._grav_threads = [x for x in getattr(self, "_grav_threads", []) if x.is_alive()] + [th]
        th.start()

    def aguardar_gravacoes(self, limite_s: float) -> bool:
        """Junta as threads de cópia (inclusive as canceladas); True se todas terminaram no limite."""
        fim = time.monotonic() + limite_s
        for th in getattr(self, "_grav_threads", []):
            th.join(max(0.0, fim - time.monotonic()))
        return not any(th.is_alive() for th in getattr(self, "_grav_threads", []))

    def _ao_fim_gravacao(self, fim) -> None:
        fim()

    def _cancelar_gravacao(self) -> None:
        self._grav_pendente = None
        if self._grav_cancel is not None:
            self._grav_cancel.set()
            self._grav_cancel = None
            if self.statusBar().currentMessage() == self.tr("Atualizando o desenho 3D..."):
                self.statusBar().clearMessage()

    def _abrir_copia_3d(self, copia) -> None:
        v, ad = self.viewport_3d, self.viewport_3d._adaptador
        r = self._recarga or {}
        if "cam" not in r:  # recarga ainda sem 1º lote guarda a vista de antes da primeira
            r.update(cam=v.estado_camera(), desl=ad.deslocamento.copy(), corte=v.estado_corte_completo())
        r.setdefault("sel", v.guids_selecionados())
        self._recarga = r
        self._vp_pronto = self._primeiro_lote_3d = False
        antiga, self._da_copia = self._da_copia, copia
        v.copia_sem_cache = copia
        v.abrir_ifc(copia, resumo=self._resumo)  # cancela e espera a carga velha: só então a cópia velha pode sair
        self._apagar(antiga)
        v.definir_camera_salva_aplicada(True)
        ad._ultimo = None  # a cópia some: perda de contexto reabre pela sessão

    def _reabrir_da_sessao(self) -> None:
        pr = self.projeto
        if pr is None or self.abertura_em_curso() or not self._produtos_3d:
            return
        if self.viewport_3d._adaptador._ultimo is not None:
            return
        try:
            with pr.sessao.ler(espera=0) as a:
                self._recarregar_3d(a)
        except ModeloOcupado:
            QTimer.singleShot(150, self._reabrir_da_sessao)
        except Exception as exc:
            registro.log.warning("Reabrir o 3D pela sessão falhou: %s", exc)

    def _restaurar_recarga(self, r) -> None:
        """Câmera e corte ficam no mundo; o deslocamento da cena pode ter mudado com a cota."""
        v = self.viewport_3d
        d = r["desl"] - v._adaptador.deslocamento
        cam, c = r["cam"], r["corte"]
        v.aplicar_camera(dataclasses.replace(cam, alvo=tuple((np.array(cam.alvo) + d).tolist())))
        if c["caixa"]:
            c = {**c, "caixa": {k: (np.array(c["caixa"][k]) + d).tolist() for k in ("min", "max")}}
        if c["plano"]:
            c = {**c, "plano": [*c["plano"][:3], c["plano"][3] - float(np.dot(c["plano"][:3], d))]}
        v.restaurar_corte(c)
        v._persistir_corte()

    def _apagar(self, caminho) -> None:
        try:
            if caminho:
                Path(caminho).unlink(missing_ok=True)
        except OSError as exc:
            registro.log.warning("Cópia temporária não apagada: %s", exc)

    def _soltar_recarga(self) -> None:
        """Projeto trocado ou fechado: esquece a recarga, apaga a cópia (o carregador sai antes, não fica arquivo preso)."""
        self._invalidar_parcial()
        self._cancelar_gravacao()
        if self._da_copia is not None:
            self.viewport_3d._adaptador.cancelar()
        self._apagar(self._da_copia)
        self._niveis = self._recarga = self._da_copia = None
        self._fora_copia = self._fora_arvore = frozenset()

    def _foco_em_texto(self) -> bool:
        return isinstance(QApplication.focusWidget(), QLineEdit)

    def apagar_selecao(self) -> None:
        if self._foco_em_texto():
            return
        if self._edicao_ligada() and (vista := self.painel_modelo.painel_vistas.vista_marcada()):
            return self._apagar_vista(vista)
        lig, des = self._desenhos_marcados()
        if (corte := self._corte_marcado()) and not des and not self.viewport_3d.guids_selecionados():
            return self._apagar_vista(corte)
        if des:
            self._editar_desenhos(lig, "apagar", des)
        else:
            self.apagar_guids(self.viewport_3d.guids_selecionados())

    # --- desenho 2D na planta (S11-C7) ---
    def _desenhos_marcados(self) -> tuple:
        """(ligacao, guids) dos desenhos 2D marcados na aba da frente."""
        lig = self.ligacao_ativa()
        return lig, () if lig is None else lig.widget.desenhos_selecionados()

    def _ao_mudar_desenhos(self) -> None:
        self._atualizar_barra_desenho_sel()
        if self._desenhos_marcados()[1]:  # vazio nao limpa: o painel pode ja ser o da peca recem-marcada
            self._pavimento_ativo = None
            self._ctrl_propriedades.selecao_mudou(())
        self._atualizar_menu_editar()

    def _iniciar_vertice_desenho(self, lig, guid: str, indice: int, cursor) -> None:
        from openbim_app.planta2d.desenho2d_ferramenta import FerramentaVerticeDesenho2D
        from openbim_app.planta2d.ferramentas import desl_xy
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        dx, dy = (0.0, 0.0) if lig._tipo == "CORTE" else desl_xy(lig)  # no corte a aba já é (u, v)
        f = FerramentaVerticeDesenho2D(
            lig, guid, indice, cursor,
            lambda p: self._editar_desenhos(lig, "vertice", (guid,), (indice, (p[0] + dx, p[1] + dy))))
        lig.definir_ferramenta(f)
        self._atualizar_barra_selecao()
        f.dica()

    def _marcados_de_uma_classe(self) -> tuple:
        """Desenhos marcados (lidos da tela) se todos são linha ou todos área e não há ferramenta (a do vértice
        conta: esconder a barra no aperto da alça deslocaria a planta sob o mouse); senão ()."""
        lig, guids = self._desenhos_marcados()
        if not guids or (lig.ferramenta is not None and not getattr(lig.ferramenta, "vertice2d", False)):
            return ()
        marcados = set(guids)
        des = [d for d in lig.widget._desenhos if d.guid in marcados]
        return tuple(des) if len({d.classe for d in des}) == 1 else ()

    def _atualizar_barra_desenho_sel(self) -> None:
        if not hasattr(self, "_acao_barra_desenho2d_sel"):
            return
        if des := self._marcados_de_uma_classe():
            self.barra_desenho2d_sel.mostrar(des[0].classe, des)
            self.barra_desenho2d_sel.setEnabled(self.ligacao_ativa().ferramenta is None)
        self._acao_barra_desenho2d_sel.setVisible(bool(des))
        self._tb_desenho2d.setVisible(bool(des) or self._acao_barra_desenho2d.isVisible())

    def _trocar_tipo_marcado(self, campo: str) -> None:
        if not (des := self._marcados_de_uma_classe()):
            return
        lig = self.ligacao_ativa()
        valor = self.barra_desenho2d_sel.valor(campo)
        self._editar_desenhos(lig, "trocar", tuple(d.guid for d in des), (des[0].classe, campo, valor))
        self._atualizar_barra_desenho_sel()  # recusa (edição desligada, ocupado): o combo volta
        lig.widget.setFocus()

    def _editar_desenhos(self, lig, acao: str, guids, vetor=None) -> None:
        """Apagar, mover, copiar, puxar vértice ou trocar tipo em 1 passo; vetor em metros nos eixos do mundo
        (vértice: (índice, ponto); trocar: (classe, campo, valor))."""
        if not self._edicao_ligada():
            return self._avisar_edicao(self.tr("Ligue a edição para editar o desenho 2D."))
        from openbim_app import desenho2d
        from openbim_app.planta2d import desenho2d_camada
        pr = self.projeto
        corte = lig._tipo == "CORTE"  # ponto e vetor já vêm em (u, v)
        try:
            if acao == "apagar":
                r = desenho2d.apagar_desenhos(pr.sessao, pr.historico, guids)
                lig.widget.definir_desenhos_selecionados(())  # ja, sem esperar a releitura
            elif acao == "trocar":
                classe, campo, valor = vetor
                if classe == "linha":
                    r = desenho2d.trocar_linha(pr.sessao, pr.historico, guids, valor)
                else:
                    r = desenho2d.trocar_area(pr.sessao, pr.historico, guids, **{campo: valor})
            elif acao == "vertice":
                indice, ponto = vetor
                if corte:
                    uv = ponto
                else:
                    with pr.sessao.ler(espera=0.2) as a:
                        [uv] = desenho2d_camada.para_vista(a, lig.gid, [ponto])
                r = desenho2d.mover_vertice(pr.sessao, pr.historico, guids[0], indice, uv)
            else:
                if corte:
                    uv = (float(vetor[0]), float(vetor[1]))
                else:
                    with pr.sessao.ler(espera=0.2) as a:
                        uv = desenho2d_camada.vetor_para_vista(a, lig.gid, vetor)
                if acao == "copiar":
                    if novos := desenho2d.copiar_desenhos(pr.sessao, pr.historico, guids, uv):
                        self._ao_criar_piso(novos)
                    return
                r = desenho2d.mover_desenhos(pr.sessao, pr.historico, guids, uv)
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        except desenho2d.DesenhoInvalido as e:
            return self._avisar_edicao(str(e))
        if r is not None:
            self._aplicar_resumo(r)

    def _iniciar_pontos_desenho(self, lig, nome: str, guids) -> bool:
        """MM ou CC com desenho marcado."""
        from openbim_app.planta2d.edicao_ferramentas import FerramentaPontosDesenho2D
        self._parar_ferramentas_planta()
        self.viewport_3d.parar_parede()
        self._ocultar_barras_opcoes()
        simbolo = unidades.escolhas(self._prefs_unidades(), self.projeto.arquivo)["comprimento"][0]
        f = FerramentaPontosDesenho2D(lig, nome == "copiar", lambda v: self._editar_desenhos(lig, nome, guids, v), simbolo)
        lig.definir_ferramenta(f)
        lig.widget.setFocus()
        self.coluna_ferramentas.definir_ferramenta(nome)
        self._atualizar_barra_selecao()
        f.dica()
        lig.widget.update()
        return True

    def _ao_pedir_pavimento(self, guid: str) -> None:
        self._soltar_corte_marcado()
        self._ctrl_propriedades.selecao_mudou((guid,))
        self._pavimento_ativo = guid
        self._atualizar_menu_editar()

    def renomear_selecao(self) -> None:
        sel = self.viewport_3d.guids_selecionados()
        if (corte := self._corte_marcado()) and not sel and not self._foco_em_texto():
            return self._renomear_corte(corte)
        if self._pavimento_ativo and not self._foco_em_texto():
            self.renomear_guid(self._pavimento_ativo)
        elif len(sel) == 1 and not self._foco_em_texto():
            self.renomear_guid(sel[0])

    def _avisar_edicao(self, msg: str) -> None:
        self.viewport_3d.aviso_estado.emit(msg, 4000)

    def _texto_apagado(self, contagem: dict) -> str:
        partes, ordem = [], list(NOMES_CLASSES_PT)  # ordem da tabela: parede antes de porta
        for classe, n in sorted(contagem.items(), key=lambda kv: ordem.index(kv[0]) if kv[0] in ordem else len(ordem)):
            nome = NOMES_CLASSES_PT.get(classe, classe)
            if n == 1 and classe in NOMES_CLASSES_PT:  # plural da tabela vira singular
                nome = {"Pilares": "Pilar", "Anotações": "Anotação"}.get(nome, nome.removesuffix("s"))
            partes.append(f"{n} {nome.lower() if classe in NOMES_CLASSES_PT else nome}")
        return self.tr("Apagado: %1.").replace("%1", partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + self.tr(" e ") + partes[-1])

    def _confirmar_apagar_pavimento(self, texto: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, self.tr("Apagar o conteúdo do pavimento"), texto, parent=self)
        sim = box.addButton(self.tr("Apagar"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(self.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is sim

    def apagar_guids(self, guids) -> None:
        if not guids or not self._edicao_ligada():
            return
        pr = self.projeto
        try:
            contagem, tem_pavimento = edicao.previa_apagar(pr.sessao, guids)
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        if tem_pavimento and contagem:  # o pavimento não some, o conteúdo some: confirma com a contagem
            quais = self._texto_apagado(contagem).removeprefix(self.tr("Apagado: ")).rstrip(".")
            if not self._confirmar_apagar_pavimento(self.tr("O pavimento fica, mas vão sumir %1. Dá para desfazer. Apagar?").replace("%1", quais)):
                return
        try:
            r = edicao.apagar(pr.sessao, pr.historico, guids)
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        if r.resumo is None:
            return self._avisar_edicao(self.tr("Este item não pode ser apagado."))
        self.barra_estado.mostrar_apagado(self._texto_apagado(r.contagem_por_classe))
        self._aplicar_resumo(r.resumo, cancelar=True)

    def renomear_guid(self, guid: str) -> None:
        if not self._edicao_ligada():
            return
        pr = self.projeto
        try:
            with pr.sessao.ler() as a:
                atual = a.by_guid(guid).Name or ""
        except RuntimeError:
            return
        nome, ok = QInputDialog.getText(self, self.tr("Renomear"), self.tr("Novo nome:"), QLineEdit.EchoMode.Normal, atual)
        if not ok:
            return
        r = None
        try:
            r = edicao.renomear(pr.sessao, pr.historico, guid, nome)
        except edicao.NomeInvalido as exc:
            QMessageBox.warning(self, self.tr("Nome inválido"), str(exc).capitalize() + ".")
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        self._aplicar_resumo(r)

    def abrir_niveis(self, guid=None) -> None:
        if not self._edicao_ligada():
            return
        pr = self.projeto
        try:
            simbolo, mpu, _ = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"]
        except Exception as e:  # IFC ilegivel: metro
            registro.log.warning("Unidades ilegiveis: %s", e)
            simbolo, mpu = "m", 1.0
        try:
            ok = DialogoNiveis(pr.sessao, pr.historico, simbolo, mpu, selecionado=guid, parent=self).exec()
        except (ModeloOcupado, nv.NivelInvalido) as e:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente") if isinstance(e, ModeloOcupado) else self.tr(str(e)))
        if ok:
            self._aplicar_resumo()

    def abrir_tipos(self, guid=None) -> None:
        if not self._edicao_ligada():
            return
        pr = self.projeto
        try:
            unidade = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"]
        except Exception as e:  # IFC ilegivel: metro
            registro.log.warning("Unidades ilegiveis: %s", e)
            unidade = ("m", 1.0, 2)
        try:
            dialogo_tipos.abrir(pr.sessao, pr.historico, unidade, selecionado=guid, parent=self, aplicar=self._aplicar_resumo)
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))

    def abrir_editor_tipo(self, guid: str) -> None:
        if not guid or not self._edicao_ligada():
            return
        pr = self.projeto
        try:
            unidade = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"]
        except Exception as e:
            registro.log.warning("Unidades ilegiveis: %s", e)
            unidade = ("m", 1.0, 2)
        try:
            with pr.sessao.ler(espera=0.5) as f:
                classe = next((t.classe for t in dialogo_tipos.TP.listar(f) if t.guid == guid), None)
            if classe is None:
                return self.abrir_tipos(guid)
            dlg = dialogo_tipos.editor(pr.sessao, pr.historico, unidade, classe, guid, self)
            if getattr(dlg, "valido", True) and dlg.exec() and getattr(dlg, "resumo", None) is not None:
                self._aplicar_resumo(dlg.resumo)
        except ModeloOcupado:
            self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))

    def abrir_eixos(self) -> None:
        if not self._edicao_ligada():
            return
        pr = self.projeto
        try:
            simbolo, mpu, _ = unidades.escolhas(self._prefs_unidades(), pr.arquivo)["comprimento"]
        except Exception as e:  # IFC ilegivel: metro
            registro.log.warning("Unidades ilegiveis: %s", e)
            simbolo, mpu = "m", 1.0
        try:
            ok = DialogoEixos(pr.sessao, pr.historico, simbolo, mpu, parent=self).exec()
        except ModeloOcupado:
            return self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
        if ok:
            self._aplicar_resumo()

    def acao_nivel_arvore(self, guids):
        """Item "Níveis…" do botão direito da árvore: só para um IfcBuildingStorey e com a edição ligada."""
        if len(guids) != 1 or not self._edicao_ligada():
            return None
        try:
            with self.projeto.sessao.ler(espera=0) as a:
                if not a.by_guid(guids[0]).is_a("IfcBuildingStorey"):
                    return None
        except (ModeloOcupado, RuntimeError):
            return None
        ac = QAction(self.tr("Níveis…"), self)
        ac.triggered.connect(lambda _c=False: self.abrir_niveis(guids[0]))
        return ac

    def _add_view_action(self, menu, texto, chave):
        acao = QAction(texto, self)
        acao.setData(chave)
        acao.triggered.connect(self._ir_para_vista)
        menu.addAction(acao)

    def _ir_para_vista(self):
        chave = self.sender().data()
        if chave == "inicial":
            az, el = self.viewport_3d.cubo_vistas.vista_inicial()
        else:
            az, el = orientacao_preset("Frente+Direita+Topo" if chave == "iso" else chave)
        self.viewport_3d.ir_para_orientacao(az, el)

    def _enquadrar_tudo(self):  # sem argumentos: o bool de triggered não pode virar decidir_distantes
        self.viewport_3d.enquadrar_tudo()

    def _enquadrar_selecao(self):
        self.viewport_3d.enquadrar_selecao()

    def open_log_folder(self):
        """Abre a pasta dos registros de erro no gerenciador de arquivos. Devolve a pasta."""
        pasta = registro.pasta_registros()
        pasta.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(pasta)))
        return pasta

    def _choose_and_open(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Abrir projeto"),
            "",
            self.tr("Projetos OpenBIM (*.ifc *.obim);;Arquivos IFC (*.ifc);;Projetos OBIM (*.obim)"),
        )
        if path:
            self.abrir_projeto_ui(path)

    @staticmethod
    def _e_sem_nome(caminho) -> bool:
        try:
            return novo_projeto.e_sem_nome(caminho)
        except ErroCaminho:  # sem pasta de dados nao ha projeto sem nome
            return False

    def _regiao_sistema(self) -> str | None:
        return QLocale.system().name().partition("_")[2] or None

    def _modelos_novo_projeto(self):
        return novo_projeto.listar_modelos()

    def _novo_projeto(self):
        """Ctrl+N: pergunta da saida, escolha do modelo e abertura de um projeto sem nome."""
        if not self._gravar_campo_pendente():
            return
        if self.projeto is not None and self._projeto_modificado(self.projeto) and not self.projeto.somente_leitura:
            acao = confirmar_alteracoes_nao_salvas(self, Path(self.projeto.caminho).name)
            if acao == "cancelar" or (acao == "salvar" and not self.salvar_projeto()):
                return
        modelos = self._modelos_novo_projeto()
        if not modelos:
            return self._registrar_erro_abertura(self.tr("Nenhum modelo de projeto disponível."))
        if len(modelos) > 1:
            dialogo = DialogoNovoProjeto(modelos, self._regiao_sistema(), "pt_BR", self)
            if not dialogo.exec():
                return
            modelo = dialogo.modelo_escolhido()
        else:
            modelo = modelos[0]
        try:
            caminho = novo_projeto.criar_sem_nome(modelo, "pt_BR", self.tr("Sem nome"))
        except Exception as exc:
            return self._registrar_erro_abertura(
                self.tr("Não foi possível criar o projeto: %1").replace("%1", str(exc)),
                titulo=self.tr("Erro ao criar projeto"),
            )
        self.abrir_projeto_ui(caminho, ja_confirmado=True)

    @staticmethod
    def _chave_recente(caminho) -> str:
        return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(caminho))))

    def _atualizar_menu_recentes(self):
        if not hasattr(self, "menu_recentes"):
            return
        lista = list(carregar_preferencias().recentes)[:MAX_RECENTES]
        if hasattr(self, "preferencias"):
            self.preferencias.recentes = list(lista)
        self.menu_recentes.clear()
        if lista:
            for caminho in lista:
                acao = QAction(caminho, self)
                acao.setData(caminho)
                acao.triggered.connect(lambda _checked=False, c=caminho: self._abrir_recente(c))
                self.menu_recentes.addAction(acao)
        else:
            vazio = QAction(self.tr("Nenhum projeto recente"), self)
            vazio.setEnabled(False)
            self.menu_recentes.addAction(vazio)
        self.menu_recentes.addSeparator()
        self.action_limpar_recentes = QAction(self.tr("Limpar recentes"), self)
        self.action_limpar_recentes.setEnabled(bool(lista))
        self.action_limpar_recentes.triggered.connect(self._limpar_recentes_ui)
        self.menu_recentes.addAction(self.action_limpar_recentes)
        if hasattr(self, "tela_inicial") and self.projeto is None:
            self.tela_inicial.atualizar()

    def _registrar_recente(self, caminho) -> None:
        if self._e_sem_nome(caminho):
            return
        try:
            atualizada = registrar_recente(caminho)
            if hasattr(self, "preferencias"):
                self.preferencias.recentes = list(atualizada)
            self._atualizar_menu_recentes()
        except Exception as exc:
            registro.log.warning("Nao foi possivel salvar projeto recente: %s", exc)

    def _remover_recente(self, caminho) -> None:
        chave = self._chave_recente(caminho)
        try:
            pref = carregar_preferencias()
            pref.recentes = [item for item in pref.recentes if self._chave_recente(item) != chave]
            salvar_preferencias(pref)
        except (FalhaGravacao, ErroCaminho) as exc:
            registro.log.warning("Nao foi possivel remover projeto recente: %s", exc)
            return
        if hasattr(self, "preferencias"):
            self.preferencias.recentes = list(pref.recentes)
        self._atualizar_menu_recentes()

    def _limpar_recentes_ui(self) -> None:
        try:
            limpar_recentes()
        except (FalhaGravacao, ErroCaminho) as exc:
            registro.log.warning("Nao foi possivel limpar recentes: %s", exc)
            self._aviso_barra(self.tr("Não foi possível limpar a lista de recentes."))
            return
        if hasattr(self, "preferencias"):
            self.preferencias.recentes = []
        self._atualizar_menu_recentes()

    def _abrir_recente(self, caminho: str):
        if not Path(caminho).exists():
            self._aviso_barra(self.tr("Arquivo não encontrado: %1").replace("%1", Path(caminho).name or str(caminho)))
            if self.show_error_dialogs and dialogo_recente_ausente(self, caminho):
                self._remover_recente(caminho)
            return None
        return self.abrir_projeto_ui(caminho)

    def _aviso_barra(self, texto: str, tempo_ms: int = 4000) -> None:
        self.statusBar().showMessage(texto, tempo_ms)
        self.viewport_3d.aviso_estado.emit(texto, tempo_ms)

    def _projeto_modificado(self, pr=None) -> bool:
        pr = self.projeto if pr is None else pr
        if pr is None:
            return False
        if pr.autosave is not None:
            return bool(pr.autosave.modificado)
        return bool(getattr(pr, "modificado_local", False))

    def _obim_confere_com_disco(self, pr, canonico_atual: bytes) -> bool:
        if pr.recuperado or (pr.autosave is not None and pr.autosave.ifc_sujo):
            return False
        if getattr(getattr(pr, "divergencia", None), "caso", None) == "D2":
            return False
        obim_path = Path(pr.caminho).with_suffix(".obim")
        if not obim_path.exists():
            return False
        try:
            lido = obim_zip.ler(obim_path)
        except Exception:
            return False
        if lido.somente_leitura:
            return False
        meta = pr.autosave._obter_ifc_meta() if pr.autosave is not None else (getattr(pr, "ifc_meta", None) or {})
        extras_esperados = getattr(pr, "extras", None)
        extras_ok = True if extras_esperados is None else (lido.extras == extras_esperados)
        return (
            lido.manifesto.get("ifc_sha256") == meta.get("ifc_sha256")
            and lido.lateral.canonico() == canonico_atual
            and extras_ok
        )

    def _tratar_erro_escrita_salvar(self, exc: Exception) -> bool:
        msg = self._mensagem_erro_usuario(exc)
        self.last_error = msg
        self._aviso_barra(msg)
        if self.show_error_dialogs and dialogo_erro_salvar(self, msg):
            return self.salvar_projeto_como()
        return False

    def _gravar_campo_pendente(self) -> bool:
        """O texto digitado no painel entra antes de salvar, fechar etc. (menu não tira o foco); False = desistir."""
        if aviso := self.painel_modelo.painel_vistas.gravar_pendente():
            self._aviso_barra(aviso)
            return False
        pp = self.painel_propriedades
        for campos in (pp.painel_campos, pp.painel_vista, pp.painel_nivel):
            if not campos.gravar_pendente(reverter=False):
                self._aviso_barra(campos.lbl_erro.text())
                return False
        return True

    def salvar_projeto(self) -> bool:
        """Salva o estado do projeto no .obim de forma sincrona."""
        if not self._gravar_campo_pendente():
            return False
        pr = self.projeto
        if pr is None:
            return False
        if pr.somente_leitura:
            self._aviso_barra(self.tr("Este projeto está em modo somente leitura e não pode ser salvo."))
            return False
        if self._e_sem_nome(pr.caminho):  # antes do "Nenhuma alteração": o 1º Salvar pede o nome
            return self.salvar_projeto_como()

        cam_ref = self._camera_anterior if self._camera_anterior is not None else (
            None if self._sem_desenho_3d else self.viewport_3d.estado_camera()
        )
        cam_dados = ep.capturar_camera(cam_ref) if cam_ref is not None else None
        with pr.sessao.escrever():
            if cam_dados is not None:
                cam_atual = pr.lateral.obter("camera", "atual")
                if cam_atual is None:
                    pr.lateral._criar("camera", "atual", cam_dados)
                    if pr.autosave is None:
                        pr.modificado_local = True
                elif cam_atual != cam_dados:
                    pr.lateral._alterar("camera", "atual", cam_dados)
                    if pr.autosave is None:
                        pr.modificado_local = True
            canonico_atual = pr.lateral.canonico()

        if self._obim_confere_com_disco(pr, canonico_atual):
            if pr.autosave is not None:
                try:
                    pr.autosave.confirmar_confere_disco()
                except (OSError, autosave.IfcSujo) as exc:
                    return self._tratar_erro_escrita_salvar(exc)
            else:
                pr.modificado_local = False
            self._atualizar_titulo()
            self._aviso_barra(self.tr("Nenhuma alteração para salvar."))
            return True

        obim_path = Path(pr.caminho).with_suffix(".obim")
        if getattr(pr, "abriu_sem_obim", False) and obim_path.exists():
            escolha_d2 = confirmar_substituir_obim_antigo(self, obim_path.name)
            if escolha_d2 == "salvar_como":
                return self.salvar_projeto_como()
            if escolha_d2 != "substituir":
                return False

        if pr.autosave is not None and pr.autosave.ifc_sujo:
            with pr.sessao.ler():
                de_fora = pr.ifc_de_fora
            # de fora: o usuário escolhe o destino antes de reescrevermos um IFC que não é nosso
            return self.salvar_projeto_como() if de_fora else self._gravar_ifc_por_cima(pr)

        def _gravar_obim_atual():
            if pr.autosave is not None:
                pr.autosave.gravar_normal_somente_obim()
                return
            with pr.sessao.ler():
                gravacao_par.gravar_somente_obim(
                    pr.caminho,
                    pr.lateral,
                    pr.lado_id,
                    ifc_meta=getattr(pr, "ifc_meta", None),
                    revisao=autosave._revisao_pset(pr.arquivo),
                    autosave=False,
                    extras=getattr(pr, "extras", None),
                )
            pr.modificado_local = False

        return self._gravar_e_concluir(pr, _gravar_obim_atual)

    @contextmanager
    def _salvando(self):
        self._aviso_barra(self.tr("Salvando..."))
        self.statusBar().repaint()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            yield
        finally:
            QApplication.restoreOverrideCursor()

    def _gravar_ifc_por_cima(self, pr) -> bool:
        def _gravar_par_atual():
            with self._salvando():
                pr.autosave.gravar_normal()

        return self._gravar_e_concluir(pr, _gravar_par_atual)

    def _gravar_e_concluir(self, pr, gravar) -> bool:
        try:
            gravar()
        except autosave.IfcAlteradoNaSessao as exc:
            if not self.show_error_dialogs:
                return self._tratar_erro_escrita_salvar(exc)
            escolha_ifc = dialogo_ifc_alterado_na_sessao(
                self, exc.caminho.name, exc.tamanho, exc.mtime_ns,
                sujo=pr.autosave is not None and pr.autosave.ifc_sujo,
            )
            if escolha_ifc == "salvar_como":
                return self.salvar_projeto_como()
            if escolha_ifc != "salvar_ifc_novo":
                return False
            try:
                pr.autosave.aceitar_ifc_atual()
                gravar()
            except (FalhaGravacao, ErroCaminho, OSError) as exc2:
                return self._tratar_erro_escrita_salvar(exc2)
            except Exception as exc2:
                self._registrar_erro_abertura(
                    self._mensagem_erro_usuario(exc2),
                    titulo=self.tr("Erro ao salvar projeto"),
                )
                return False
        except (FalhaGravacao, ErroCaminho, OSError) as exc:
            return self._tratar_erro_escrita_salvar(exc)
        except Exception as exc:
            self._registrar_erro_abertura(
                self._mensagem_erro_usuario(exc),
                titulo=self.tr("Erro ao salvar projeto"),
            )
            return False

        pr.recuperado = False
        pr.divergencia = None
        pr.abriu_sem_obim = False
        self._atualizar_titulo()
        self._aviso_barra(self.tr("Projeto salvo."))
        return True

    def salvar_projeto_como(self) -> bool:
        """Salva uma cópia do projeto (.ifc e .obim) em novo destino de forma síncrona."""
        if not self._gravar_campo_pendente():
            return False
        pr = self.projeto
        if pr is None or pr.autosave is None:
            return False

        sem_nome = self._e_sem_nome(pr.caminho)
        if sem_nome:
            inicial = str(caminhos.pasta_projetos() / self.tr("Projeto novo"))
            extra = {"options": QFileDialog.Option.DontConfirmOverwrite}  # o nome ocupado e avisado por nós
        else:
            inicial, extra = str(pr.caminho), {}
        caminho, _ = QFileDialog.getSaveFileName(
            self, self.tr("Salvar projeto como"), inicial, self.tr("Arquivos IFC (*.ifc)"), **extra
        )
        if not caminho:
            return False

        destino_ifc = Path(caminho)
        if destino_ifc.suffix.lower() != ".ifc":
            destino_ifc = destino_ifc.with_suffix(".ifc")

        if sem_nome and destino_ifc.resolve().is_relative_to(caminhos.pasta_sem_nome().resolve()):
            self._registrar_erro_abertura(  # inclui o proprio provisorio: nunca grava por cima
                self.tr("Já existe um projeto com este nome nesta pasta. Escolha outro nome."),
                titulo=self.tr("Erro ao salvar projeto"),
            )
            return self.salvar_projeto_como()  # abre o dialogo de novo; cancelar desiste
        mesmo = destino_ifc.resolve() == Path(pr.caminho).resolve()
        sujo = pr.autosave.ifc_sujo
        if mesmo and not sujo:
            return self.salvar_projeto()

        def _preparar_camera():
            cam_ref = self._camera_anterior if self._camera_anterior is not None else (
                None if self._sem_desenho_3d else self.viewport_3d.estado_camera()
            )
            if cam_ref is None:
                return
            cam_dados = ep.capturar_camera(cam_ref)
            with pr.sessao.escrever():
                cam_atual = pr.lateral.obter("camera", "atual")
                if cam_atual is None:
                    pr.lateral._criar("camera", "atual", cam_dados)
                elif cam_atual != cam_dados:
                    pr.lateral._alterar("camera", "atual", cam_dados)

        if mesmo:  # nunca de volta por salvar_projeto(): daria laço com o IFC de fora
            _preparar_camera()
            return self._gravar_ifc_por_cima(pr)

        trava_antiga = pr.trava
        try:
            # com IFC sujo grava a memória: o disco não é copiado, não há o que perguntar
            ifc_alterado = not sujo and not sem_nome and pr.autosave.ifc_alterado_no_disco()
            if ifc_alterado:
                if not confirmar_salvar_como_ifc_atual(self, Path(pr.caminho).name):
                    return False

            with self._salvando():
                trava_nova, diario_novo, novo_side_id, extras_orig = pr.autosave.salvar_como(
                    destino_ifc,
                    preparar_lateral=_preparar_camera,
                    usar_ifc_atual=ifc_alterado,
                    primeiro_salvar=sem_nome,
                )
        except novo_projeto.ProjetoJaExiste:
            self._registrar_erro_abertura(
                self.tr("Já existe um projeto com este nome nesta pasta. Escolha outro nome."),
                titulo=self.tr("Erro ao salvar projeto"),
            )
            return self.salvar_projeto_como()  # abre o dialogo de novo; cancelar desiste
        except ProjetoJaAberto:
            self._registrar_erro_abertura(
                self.tr("O projeto de destino já está aberto em outra janela. Escolha outro nome ou pasta."),
                titulo=self.tr("Erro ao salvar projeto"),
            )
            return False
        except Exception as exc:
            self._registrar_erro_abertura(
                self._mensagem_erro_usuario(exc),
                titulo=self.tr("Erro ao salvar projeto"),
            )
            return False

        if trava_antiga is not None:
            try:
                trava_antiga.soltar()
            except Exception as exc:
                registro.log.warning("Erro ao soltar trava antiga: %s", exc)

        antigo = Path(pr.caminho)
        pr.caminho = destino_ifc
        pr.lado_id = novo_side_id
        pr.diario = diario_novo
        pr.trava = trava_nova
        pr.recuperado = False
        pr.divergencia = None
        pr.abriu_sem_obim = False
        pr.lateral_alheio = None
        pr.extras = extras_orig
        self._caminho_ifc = str(destino_ifc)
        self._atualizar_titulo()
        self._registrar_recente(destino_ifc)
        if sem_nome:
            self._descartar_sem_nome(antigo)
        self._aviso_barra(self.tr("Projeto salvo como %1.").replace("%1", destino_ifc.name))
        return True

    def exportar_copia_2x3(self) -> None:
        """Cópia do modelo em IFC 2x3, numa thread; só lê o projeto (vale em somente leitura)."""
        if self._bloquear_se_abrindo() or self._exportando_2x3 or not self._gravar_campo_pendente():
            return
        pr = self.projeto
        if pr is None:
            return
        aberto = Path(pr.caminho)
        pasta = caminhos.pasta_projetos() if self._e_sem_nome(aberto) else aberto.parent
        caminho, _ = QFileDialog.getSaveFileName(
            self, self.tr("Exportar cópia em IFC 2x3"), str(pasta / f"{aberto.stem}-2x3.ifc"), self.tr("Arquivos IFC (*.ifc)")
        )
        if not caminho:
            return
        destino = Path(caminho)
        if destino.suffix.lower() != ".ifc":
            destino = destino.with_name(destino.name + ".ifc")
            if destino.exists() and QMessageBox.question(  # o diálogo confirmou outro nome
                self, self.tr("Exportar cópia em IFC 2x3"), self.tr("%1 já existe. Substituir?").replace("%1", destino.name)
            ) != QMessageBox.StandardButton.Yes:
                return
        self._exportando_2x3 = True
        self.action_export_2x3.setEnabled(False)
        self._aviso_2x3.show()

        def trabalho():
            try:
                res, erro = exportar_ifc2x3(pr.sessao, destino, aberto=aberto), None
            except Exception as exc:
                registro.log.warning("Exportação em IFC 2x3 falhou: %s", exc)
                res, erro = None, str(exc)
            try:
                self._grav_fim.emit(lambda: self._fim_exportacao_2x3(res, erro))
            except RuntimeError:  # janela já destruída
                pass

        th = threading.Thread(target=trabalho, daemon=True)
        self._grav_threads = [x for x in getattr(self, "_grav_threads", []) if x.is_alive()] + [th]  # sair espera
        th.start()

    def _fim_exportacao_2x3(self, res, erro) -> None:
        self._exportando_2x3 = False
        self.action_export_2x3.setEnabled(not self.abertura_em_curso())
        self._aviso_2x3.hide()
        if erro is not None:
            self._registrar_erro_abertura(erro, titulo=self.tr("Erro ao exportar cópia"))
            return
        texto = self.tr("Cópia salva em %1.").replace("%1", res.caminho.name)
        self._aviso_barra(texto)
        if not res.avisos:
            return
        # PredefinedType de porta, janela e vão vira uma linha só; os demais avisos ficam como vieram
        ruido = re.compile(r"PredefinedType de Ifc(?:Door|Window|OpeningElement|OpeningStandardCase|DoorStandardCase|"
                           r"WindowStandardCase) retirado(?: \((\d+)\))?")
        linhas, total = [], 0
        for aviso in res.avisos:
            if m := ruido.fullmatch(aviso):
                total += int(m[1] or 1)
            else:
                linhas.append(aviso)
        if total:
            linhas.append(self.tr("PredefinedType de portas, janelas e vãos retirado (%1)").replace("%1", str(total)))
        self._caixa_2x3 = QMessageBox(
            QMessageBox.Icon.Information, self.tr("Exportar cópia em IFC 2x3"),
            texto + "\n\n" + self.tr("Avisos:") + "\n" + "\n".join(f"• {t}" for t in linhas), parent=self,
        )
        self._caixa_2x3.setTextFormat(Qt.TextFormat.PlainText)
        if self.show_error_dialogs:
            self._caixa_2x3.open()

    def _descartar_sem_nome(self, caminho) -> None:
        """Apaga a pasta provisoria e a recuperacao de um projeto sem nome que saiu normalmente."""
        if not self._e_sem_nome(caminho):
            return
        try:
            novo_projeto.descartar_sem_nome(caminho)
        except novo_projeto.DescarteFalhou as exc:  # antes do OSError: e subclasse dele
            # sem caixa filha: pode estar no closeEvent (janela fechando); a pasta fica (seguro)
            texto = self.tr("Não foi possível descartar o projeto sem nome. A pasta foi mantida.")
            registro.log.warning("%s (%s)", texto, exc)
            self.last_error = texto
            self.statusBar().showMessage(texto)
        except (OSError, ValueError) as exc:  # trava presa (ProjetoJaAberto) ou pasta fora do padrao: nada apagado
            registro.log.warning("Projeto sem nome mantido: %s", exc)

    def oferecer_recuperacao_sem_nome(self) -> None:
        """Ao iniciar sem arquivo: 1 aviso por projeto sem nome que sobrou de queda (Abrir/Apagar/Depois)."""
        for ifc in novo_projeto.sem_nome_pendentes():
            quando = QLocale().toString(datetime.fromtimestamp(ifc.stat().st_mtime), QLocale.FormatType.ShortFormat)
            box = QMessageBox(QMessageBox.Icon.Question, self.tr("Projeto sem nome"), self.tr(
                "Um projeto sem nome não foi salvo (criado em %1). O que fazer?").replace("%1", quando), parent=self)
            b_abrir = box.addButton(self.tr("Abrir"), QMessageBox.ButtonRole.AcceptRole)
            b_apagar = box.addButton(self.tr("Apagar"), QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(self.tr("Depois"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b_abrir:
                self.abrir_projeto_ui(ifc)
                return
            if box.clickedButton() is b_apagar:
                conf = QMessageBox(QMessageBox.Icon.Warning, self.tr("Apagar projeto sem nome"), self.tr(
                    "Apagar de vez este projeto sem nome? Não dá para desfazer."), parent=self)
                b_ok = conf.addButton(self.tr("Apagar"), QMessageBox.ButtonRole.DestructiveRole)
                conf.addButton(self.tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
                conf.exec()
                if conf.clickedButton() is b_ok:
                    self._descartar_sem_nome(ifc)

    def _atualizar_titulo(self):
        base = self.tr("OpenBIM Studio")
        if self._caminho_ifc:
            sem_nome = self._e_sem_nome(self._caminho_ifc)
            nome = Path(self._caminho_ifc).stem if sem_nome else Path(self._caminho_ifc).name
            mod = self._projeto_modificado(self.projeto)
            self._titulo_modificado = mod
            prefixo = "*" if mod else ""
            sufixo = (
                f" ({self.tr('somente leitura')})"
                if self.projeto is not None and self.projeto.somente_leitura
                else ""
            )
            self.setWindowTitle(f"{prefixo}{nome}{sufixo} — {base}")
        else:
            self._titulo_modificado = False
            self.setWindowTitle(base)
        if hasattr(self, "barra_superior"):
            self.barra_superior.atualizar()

    def _registrar_erro_abertura(self, texto, *, titulo=None):
        self.last_error = texto
        self.statusBar().showMessage(texto)
        self.viewport_3d.aviso_estado.emit(texto, 4000)
        if self.show_error_dialogs:
            if self._error_box is not None and shiboken6.isValid(self._error_box):
                self._error_box.close()
            box = QMessageBox(
                QMessageBox.Icon.Warning,
                titulo or self.tr("Erro ao abrir projeto"),
                texto,
                parent=self,
            )
            box.open()
            self._error_box = box

    def _encerrar_projeto(self, pr):
        if pr is None:
            return
        if pr.autosave is not None:
            try:
                pr.autosave.parar()
            except Exception as exc:
                registro.log.warning("Erro ao parar autosave: %s", exc)
        if pr.diario is not None:
            try:
                pr.diario.fechar()
            except Exception as exc:
                registro.log.warning("Erro ao fechar diario: %s", exc)
        try:
            pr.historico.encerrar()
        except Exception as exc:
            registro.log.warning("Erro ao encerrar historico: %s", exc)
        if pr.trava is not None:
            try:
                pr.trava.soltar()
            except Exception as exc:
                registro.log.warning("Erro ao soltar trava: %s", exc)

    def _resetar_camera_inicial(self):
        az, el = self.viewport_3d.cubo_vistas.vista_inicial()
        self.viewport_3d.aplicar_camera(
            EstadoCamera(alvo=(0.0, 0.0, 0.0), distancia=3.2, azimute=az, elevacao=el)
        )

    def _limpar_interface_projeto(self):
        self._desligar_parede()
        self._eixos_ult = None
        self.viewport_3d.definir_eixos([], [])
        self.vistas_3d.esquecer()
        self._vp_pronto = False
        self._primeiro_lote_3d = False
        self._arvore_iniciada = False
        self._produtos_3d = {}
        self._sem_desenho_3d = True
        self._arvore_pronta = False
        self._modelo_ifc = None
        self._estado_inicial_pendente = None
        self._caminho_ifc = None
        self._definir_pecas_sem_desenho([])
        self._sincronizando_pastas = True
        try:
            self.painel_modelo.sessao_pastas.reiniciar()
        finally:
            self._sincronizando_pastas = False
        self.viewport_3d.vincular_corte(None, None, None)
        self.controle_visibilidade.limpar()
        self.painel_modelo.limpar()
        self.viewport_3d.cancelar_carga()
        self._soltar_recarga()
        self._resetar_camera_inicial()
        self._lote_avulso_3d = False
        self._atualizar_titulo()
        self._sincronizar_tela_inicial()

    def _desvincular_paineis_projeto(self, *, limpar_visibilidade=False):
        self._sincronizando_pastas = True
        try:
            self.painel_modelo.sessao_pastas.reiniciar()
        finally:
            self._sincronizando_pastas = False
        self.viewport_3d.vincular_corte(None, None, None)
        if limpar_visibilidade:
            self.controle_visibilidade.limpar()
        else:
            self.controle_visibilidade.vincular(None, None, None)

    def _religar_paineis_projeto_atual(self):
        pr = self.projeto
        if pr is None:
            return
        estado = ep.ler_estado_do_lateral(pr.lateral)
        avisar = lambda msg: self.viewport_3d.aviso_estado.emit(msg, 4000)
        self._sincronizando_pastas = True
        try:
            self.painel_modelo.sessao_pastas.vincular(pr.sessao, pr.historico, pr.lateral, avisar=avisar)
        finally:
            self._sincronizando_pastas = False
        self.viewport_3d.restaurar_corte(estado.corte)
        self.viewport_3d.vincular_corte(pr.sessao, pr.historico, pr.lateral, avisar=avisar)
        self.controle_visibilidade.vincular(pr.sessao, pr.historico, pr.lateral, avisar=avisar)
        self.barra_estado.definir_sem_desenho(len(self._pecas_sem_desenho))
        self.statusBar().clearMessage()

    def _fechar_projeto_atual(self):
        self._desligar_parede()
        self._fechar_ligacoes()
        self.abas.fechar_plantas()
        self._soltar_recarga()
        self._eixos_ult = None
        self.viewport_3d.definir_eixos([], [])
        pr = self.projeto
        self.projeto = None
        self._lote_avulso_3d = False
        self._atualizar_menu_plantas()
        self._parcial_pend, self._parcial_gen = [], self._parcial_gen + 1  # resultado do parcial em curso é descartado
        self._estado_inicial_pendente = None
        if pr is not None:
            self._encerrar_projeto(pr)
        self.vistas_3d.esquecer()
        self._ctrl_propriedades.definir_sessao(None)
        self._desvincular_paineis_projeto(limpar_visibilidade=True)
        self._atualizar_titulo()
        if pr is not None and self._mostrar_inicio and not self.last_error:
            self.statusBar().clearMessage()
        self._sincronizar_tela_inicial()

    def _abortar_projeto_por_erro(self, pr, exc):
        if self.projeto is pr:
            self.projeto = None
        self._atualizar_menu_plantas()
        self._encerrar_projeto(pr)
        self._limpar_interface_projeto()
        self._soltar_estado_abertura()
        self._registrar_erro_abertura(self._mensagem_erro_usuario(exc), titulo=self.tr("Erro ao abrir projeto"))

    def _mensagem_erro_usuario(self, exc):
        if isinstance(exc, IfcInvalido):
            return self.tr("Não foi possível abrir o arquivo: o modelo IFC está inválido ou incompleto.")
        if isinstance(exc, LateralIncompativel):
            return self.tr("O arquivo de documentação é de uma versão incompatível.")
        if isinstance(exc, autosave.IfcAlteradoNaSessao):
            return self.tr(
                "O arquivo IFC foi alterado fora do programa. Não foi possível salvar as alterações para evitar perda de dados."
            )
        if isinstance(exc, autosave.LateralAlheio):
            return self.tr("O arquivo de documentação pertence a outro projeto e não pode ser sobrescrito.")
        if isinstance(exc, ep.EstadoProjetoInvalido):
            return self.tr("Versão incompatível do arquivo.")
        return str(exc)

    def _preparar_carga_3d(self, ifc_path, *, limpar_viewport=False, iniciar_viewport=True):
        self._soltar_recarga()
        self.vistas_3d.esquecer()
        self._vp_pronto = False
        self._primeiro_lote_3d = False
        self._arvore_iniciada = False
        self._produtos_3d = {}
        self._arvore_pronta = False
        self._modelo_ifc = None
        self._lote_avulso_3d = False
        self._estado_inicial_pendente = None
        self._resumo = ""
        self._definir_pecas_sem_desenho([])
        self.painel_modelo.limpar()
        if self._abertura_s10 is not None:
            self.painel_modelo.mostrar_carregando()
        if limpar_viewport:
            self._sem_desenho_3d = True
            self.viewport_3d.limpar()
        self._caminho_ifc = str(ifc_path)
        self._atualizar_titulo()
        self._resetar_camera_inicial()
        if iniciar_viewport:
            self.viewport_3d.abrir_ifc(str(ifc_path), resumo=self._resumo)
        self._soltar_recarga()

    def abertura_em_curso(self) -> bool:
        """True enquanto há abertura de projeto em andamento antes do fechamento."""
        return self._abertura_s10 is not None

    def cancelar_abertura(self) -> bool:
        """Cancela a abertura em curso e devolve True se havia abertura cancelavel."""
        if self._abertura_s10 is None or self._abertura_s10.get("recarregando_anterior"):
            return False
        self._desfazer_abertura(aviso=self.tr("Abertura cancelada."))
        return True

    def _bloquear_se_abrindo(self) -> bool:
        if not self.abertura_em_curso():
            return False
        msg = self.tr("Aguarde terminar de abrir.")
        self.statusBar().showMessage(msg, 4000)
        self.viewport_3d.aviso_estado.emit(msg, 4000)
        return True

    def _ao_clicar_corte(self):
        if self._bloquear_se_abrindo():
            bc = self.viewport_3d.botao_corte
            if bc is not None:
                bc.setChecked(bool(self.viewport_3d.estado_corte()["ativo"]))
            return
        self.viewport_3d._alternar_corte()

    def _ao_abrir_menu_corte(self) -> None:
        bc = self.viewport_3d.botao_corte
        menu = bc.menu() if bc is not None else None
        bloqueado = self._bloquear_se_abrindo()
        if menu is not None:
            for ac in menu.actions():
                ac.setEnabled(not bloqueado)

    def _pedir_menu_contexto(self, guids, pos):
        if self._bloquear_se_abrindo():
            return
        self.controle_visibilidade.pedir_menu(guids, pos)

    def _abrir_camadas(self):
        if self._bloquear_se_abrindo():
            return
        self.controle_visibilidade.abrir_camadas(self.abas.botao_camadas)

    def _linha_subjacencia(self):
        """Camadas com uma planta na frente: Subjacência: Nenhum | ate o nivel de baixo escolhido."""
        lig = self.ligacao_ativa()
        niveis = [] if lig is None else lig.niveis_abaixo()
        if not niveis:
            return None
        linha = QWidget()
        caixa, combo = QHBoxLayout(linha), QComboBox()
        caixa.setContentsMargins(0, 0, 0, 0)
        rotulo = QLabel(self.tr("Subjacência:"))
        rotulo.setBuddy(combo)
        combo.setObjectName("combo_subjacencia")
        combo.addItem(self.tr("Nenhum"), None)
        for gid, nome in niveis:
            combo.addItem(nome, gid)
        combo.setCurrentIndex(max(0, combo.findData(lig.subjacencia())))

        def escolher(i):
            lig.definir_subjacencia(combo.itemData(i))
            if lig.subjacencia() != combo.itemData(i):  # nao gravou: a lista volta ao que a planta mostra
                combo.setCurrentIndex(max(0, combo.findData(lig.subjacencia())))
                self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))

        combo.activated.connect(escolher)
        caixa.addWidget(rotulo)
        caixa.addWidget(combo, 1)
        return linha

    def _pedir_menu_arvore(self, guids, pos):
        if self._bloquear_se_abrindo():
            return
        self.controle_visibilidade._ao_pedir_menu(guids, pos)

    def _definir_controles_edicao(self, habilitado: bool) -> None:
        self.action_save.setEnabled(habilitado)
        self.action_save_as.setEnabled(habilitado)
        self.action_export_2x3.setEnabled(habilitado and not self._exportando_2x3)
        self.painel_modelo.painel_pastas.setEnabled(habilitado)
        if hasattr(self.viewport_3d, "definir_edicao_corte_bloqueada"):
            self.viewport_3d.definir_edicao_corte_bloqueada(not habilitado)

    def _atualizar_etapa_barra(self) -> None:
        ab = self._abertura_s10
        if ab is None:
            return
        if ab["desenho_pronto"]:  # montando a árvore: não há contagem, barra indeterminada
            self.barra_estado.atualizar_progresso(0, 0)
        self.barra_estado.definir_etapa(
            texto_etapa(
                ab["fase"],
                ab["feitos"],
                ab["total"],
                projeto_pronto=ab["projeto_pronto"],
                desenho_pronto=ab["desenho_pronto"],
            )
        )

    def _ao_progredir_carga(self, feitos: int, total: int) -> None:
        if self._abertura_s10 is None:
            return
        self._abertura_s10["feitos"] = feitos
        self._abertura_s10["total"] = total
        self.barra_estado.atualizar_progresso(feitos, total)
        self._atualizar_etapa_barra()

    def _ao_mudar_etapa_carga(self, fase: str) -> None:
        if self._abertura_s10 is None:
            return
        self._abertura_s10["fase"] = fase
        self._atualizar_etapa_barra()

    def _soltar_estado_abertura(self) -> None:
        anterior = self._projeto_anterior
        self._projeto_anterior = None
        self._camera_anterior = None
        self._abertura_s10 = None
        self._agendar_vistas()  # só agora a edição está ligada: entram os pavimentos sem planta
        if anterior is not None:
            self._encerrar_projeto(anterior)
        self.barra_estado.encerrar_progresso()
        self._definir_controles_edicao(True)
        pr = self.projeto
        if pr is not None and pr.autosave is not None and not pr.somente_leitura:
            pr.autosave.iniciar()

    def _tentar_fechar_abertura(self) -> None:
        ab = self._abertura_s10
        if ab is None:
            return
        if not (ab["projeto_pronto"] and ab["desenho_pronto"] and ab["arvore_pronta"] and ab["modelo_pronto"]):
            return
        anterior = self._projeto_anterior
        self._soltar_estado_abertura()
        if anterior is not None and not anterior.somente_leitura and anterior is not self.projeto:
            self._descartar_sem_nome(anterior.caminho)  # o outro abriu: o provisorio sai

    def _iniciar_recarga_anterior(self, pr, cam_ant) -> None:
        self._abertura_s10 = {
            "geracao": self._geracao_abertura,
            "caminho": Path(pr.caminho).resolve(),
            "trocando": False,
            "recarregando_anterior": True,
            "redesenhar_anterior": False,
            "projeto_pronto": True,
            "desenho_pronto": False,
            "arvore_pronta": False,
            "modelo_pronto": False,
            "fase": None,
            "feitos": 0,
            "total": 0,
        }
        self.barra_estado.iniciar_progresso(cancelavel=False)
        self._definir_controles_edicao(False)
        self._atualizar_etapa_barra()
        self.controle_visibilidade.limpar()  # motor do projeto que falhou nao vale para o anterior
        sujo = pr.autosave is not None and pr.autosave.ifc_sujo
        self._preparar_carga_3d(pr.caminho, limpar_viewport=True, iniciar_viewport=not sujo)
        try:  # depois do preparar e antes da gravação (ela segura ler()); o lateral é lido sem a sessão, como em _religar_paineis_projeto_atual
            self._estado_inicial_pendente = ep.ler_estado_do_lateral(pr.lateral)
        except Exception as exc:
            registro.log.warning("Erro ao ler estado do lateral na recarga do anterior: %s", exc)
            self._estado_inicial_pendente = None
        if sujo:  # disco defasado: o 3D abre da sessao, como na recarga normal

            def da_copia(copia):
                self._da_copia = copia
                self.viewport_3d.copia_sem_cache = copia
                self.viewport_3d.abrir_ifc(copia, resumo=self._resumo)
                self.viewport_3d._adaptador._ultimo = None

            self._gravar_copia(pr, da_copia, lambda: self.viewport_3d.abrir_ifc(str(pr.caminho), resumo=self._resumo))
        self._camera_anterior = cam_ant
        self._religar_paineis_projeto_atual()
        if self._grav_cancel is not None:
            self.statusBar().showMessage(self.tr("Atualizando o desenho 3D..."))
        self._atualizar_titulo()

    def _retornar_ao_anterior_apos_falha(self) -> None:
        if self._abertura_s10 is not None and self._abertura_s10.get("redesenhar_anterior"):
            cam_ant = self._camera_anterior
            self._camera_anterior = None
            self._iniciar_recarga_anterior(self.projeto, cam_ant)
            return
        self._soltar_estado_abertura()
        self._religar_paineis_projeto_atual()

    def _desfazer_abertura(
        self,
        *,
        aviso: str | None = None,
        erro: str | None = None,
        projeto_falho=None,
    ) -> None:
        self._geracao_abertura += 1
        self._abertura_em_curso = None
        self._contexto_abertura = None
        self._abertura_adiada = None
        self._dialogos_abertura.cancelar_pendentes()
        anterior = self._projeto_anterior
        cam_ant = self._camera_anterior
        self._projeto_anterior = None
        self._camera_anterior = None
        redesenhar_ant = bool(self._abertura_s10 is not None and self._abertura_s10.get("redesenhar_anterior"))
        trocando_antes_ligar = (
            anterior is None
            and self.projeto is not None
            and self._abertura_s10 is not None
            and self._abertura_s10.get("trocando")
        )
        if trocando_antes_ligar:
            if projeto_falho is not None and projeto_falho is not self.projeto:
                self._encerrar_projeto(projeto_falho)
            if redesenhar_ant:
                self._iniciar_recarga_anterior(self.projeto, cam_ant)
            else:
                self._abertura_s10 = None
                self.barra_estado.encerrar_progresso()
                self._definir_controles_edicao(True)
                self._religar_paineis_projeto_atual()
                if self.projeto.autosave is not None and not self.projeto.somente_leitura:
                    self.projeto.autosave.iniciar()
                self._atualizar_titulo()
        elif anterior is not None:
            novo = self.projeto
            self.projeto = None
            self.viewport_3d.cancelar_carga()
            self.painel_modelo.limpar()
            if novo is not None and novo is not anterior:
                self._encerrar_projeto(novo)
            if projeto_falho is not None and projeto_falho is not novo and projeto_falho is not anterior:
                self._encerrar_projeto(projeto_falho)
            self.projeto = anterior
            self._iniciar_recarga_anterior(anterior, cam_ant)
        else:
            self._abertura_s10 = None
            pr = self.projeto
            self.projeto = None
            self._encerrar_projeto(pr)
            if projeto_falho is not None and projeto_falho is not pr:
                self._encerrar_projeto(projeto_falho)
            self._limpar_interface_projeto()
            self.barra_estado.encerrar_progresso()
            self._definir_controles_edicao(True)
            if not aviso and not erro and not self.last_error:
                self.statusBar().showMessage(
                    self.tr("Escolha um projeto recente ou crie um novo arquivo .ifc.")
                    if self._mostrar_inicio
                    else self.tr("Pronto")
                )
        if aviso:
            # gravando a recarga do anterior: a barra segue avisando do desenho
            if self._grav_cancel is not None:
                aviso = f"{aviso} {self.tr('Atualizando o desenho 3D...')}"
            self.statusBar().showMessage(aviso, 4000)
            self.viewport_3d.aviso_estado.emit(aviso, 4000)
        if erro:
            self._registrar_erro_abertura(erro, titulo=self.tr("Erro ao abrir projeto"))

    def _abrir_com_arvore(self, *args, **kwargs):
        """Thread da abertura: se o 3D ja chegou ao 1o lote (a arvore ja teria comecado), monta a arvore aqui."""
        pr = autosave.abrir_projeto(*args, **kwargs)
        ab = self._abertura_s10
        if getattr(pr, "sessao", None) is not None and ab is not None and not ab["trocando"] and (
            self._vp_pronto or self._primeiro_lote_3d
        ):
            pr.raiz_arvore = montar_arvore_sessao(pr.sessao)
        return pr

    def _disparar_ponte_abertura(self, geracao: int, ifc_path: Path, obim_path: Path | None, somente_leitura: bool) -> None:
        self._ponte_abertura.iniciar(
            geracao,
            ifc_path,
            fn_abrir=self._abrir_com_arvore,
            obim_caminho=obim_path,
            perguntar=self._dialogos_abertura.perguntar_recuperacao,
            escolher_divergencia=self._dialogos_abertura.escolher_divergencia,
            somente_leitura=somente_leitura,
            divergencia=True,
        )

    def _despachar_adiada(self, chave_liberada: Path | None) -> None:
        if self._abertura_adiada is None or chave_liberada is None:
            return
        ger, ifc_p, obim_p, sl = self._abertura_adiada
        if ger != self._geracao_abertura or ifc_p.resolve() != chave_liberada:
            self._abertura_adiada = None
            return
        if not self._ponte_abertura.tem_pendente(ifc_p):
            self._abertura_adiada = None
            self._disparar_ponte_abertura(ger, ifc_p, obim_p, sl)

    def _iniciar_abertura(self, ifc_path, obim_path, *, somente_leitura=False, reiniciar_3d=True):
        if not ifc_path.is_file():
            error = self.tr("Arquivo não encontrado: %1").replace("%1", str(ifc_path))
            self._registrar_erro_abertura(error, titulo=self.tr("Erro ao abrir projeto"))
            return error

        self._geracao_abertura += 1
        geracao = self._geracao_abertura
        caminho_resolvido = ifc_path.resolve()
        self._abertura_em_curso = (geracao, caminho_resolvido)
        self._contexto_abertura = (geracao, ifc_path, obim_path, somente_leitura)
        if self._abertura_s10 is None or self._abertura_s10["caminho"] != caminho_resolvido:
            redesenhar_ant = bool(
                self._abertura_s10 is not None
                and (
                    self._abertura_s10.get("recarregando_anterior")
                    or self._abertura_s10.get("redesenhar_anterior")
                )
            )
            if self._abertura_s10 is not None and self._abertura_s10.get("recarregando_anterior"):
                self.viewport_3d.cancelar_carga()
                self._estado_inicial_pendente = None
                if not self._arvore_pronta:  # arvore atrasada do anterior nao pode contar para a nova abertura
                    self.painel_modelo.limpar()
                    self.painel_modelo.mostrar_carregando()
            if self.projeto is not None and (self._da_copia is not None or self._grav_cancel is not None):
                self._soltar_recarga()
                redesenhar_ant = True
            trocando = self.projeto is not None or (
                self._abertura_s10 is not None and self._abertura_s10["trocando"]
            )
            self._abertura_s10 = {
                "geracao": geracao,
                "caminho": caminho_resolvido,
                "trocando": trocando,
                "recarregando_anterior": False,
                "redesenhar_anterior": redesenhar_ant,
                "projeto_pronto": False,
                "desenho_pronto": False,
                "arvore_pronta": False,
                "modelo_pronto": False,
                "fase": None,
                "feitos": 0,
                "total": 0,
            }
            self.barra_estado.iniciar_progresso(cancelavel=True)
            self._definir_controles_edicao(False)
            self._atualizar_etapa_barra()
            self._sincronizar_tela_inicial()
        else:
            self._abertura_s10["geracao"] = geracao

        if reiniciar_3d:
            self._preparar_carga_3d(ifc_path)
        elif self.projeto is not None:
            self.barra_estado.definir_sem_desenho(0)  # o aviso é do anterior; volta em _religar
            if self._dialogo_sem_desenho is not None:
                self._dialogo_sem_desenho.hide()
            if self.projeto.autosave is not None:
                try:
                    self.projeto.autosave.parar()
                except Exception as exc:
                    registro.log.warning("Erro ao parar autosave: %s", exc)
            self._desvincular_paineis_projeto(limpar_visibilidade=False)
            self.statusBar().showMessage(self.tr("Alterações pausadas enquanto outro projeto abre..."))

        if self._ponte_abertura.tem_pendente(ifc_path):
            self._abertura_adiada = (geracao, ifc_path, obim_path, somente_leitura)
        else:
            self._abertura_adiada = None
            self._disparar_ponte_abertura(geracao, ifc_path, obim_path, somente_leitura)
        return None

    def abrir_argumento(self, caminho):
        """Abre um projeto (.ifc ou .obim) passado por argumento de linha de comando."""
        p = Path(caminho)
        if p.suffix.lower() not in (".ifc", ".obim"):
            self._registrar_erro_abertura(
                self.tr("Formato não suportado: %1. Use arquivos .ifc ou .obim.").replace(
                    "%1", p.name or str(caminho)
                ),
            )
            return None
        if not p.is_file():
            self._registrar_erro_abertura(
                self.tr("Arquivo não encontrado: %1").replace("%1", p.name or str(caminho)),
            )
            return None
        return self.abrir_projeto_ui(p)

    def abrir_projeto_ui(self, caminho, ja_confirmado=False):
        """Abre um projeto (.ifc ou .obim) em thread fora da UI com carga 3D independente."""
        p = Path(caminho)
        if p.suffix.lower() == ".obim":
            obim_path = p
            ifc_path = p.with_suffix(".ifc")
        else:
            obim_path = None
            ifc_path = p
        if self._abertura_s10 is not None and self._abertura_s10["caminho"] == ifc_path.resolve():
            return None
        if self._abertura_em_curso is not None and self._abertura_em_curso[1] == ifc_path.resolve():
            return None
        if self._abertura_s10 is not None and not self._abertura_s10.get("recarregando_anterior"):
            self.cancelar_abertura()

        if not self._gravar_campo_pendente():
            return None
        if (
            not ja_confirmado
            and self.projeto is not None
            and self._projeto_modificado(self.projeto)
            and not self.projeto.somente_leitura
        ):
            acao = confirmar_alteracoes_nao_salvas(self, Path(self.projeto.caminho).name)
            if acao == "cancelar":
                return None
            if acao == "salvar":
                if not self.salvar_projeto():
                    return None

        if obim_path is not None and obim_path.exists() and not ifc_path.exists():
            if not dialogo_d6_orfao(self, ifc_path.name, obim_path.name):
                return None
            escolhido, _ = QFileDialog.getOpenFileName(
                self,
                self.tr("Localizar arquivo IFC"),
                str(obim_path.parent),
                self.tr("Arquivos IFC (*.ifc)"),
            )
            if not escolhido:
                return None
            ifc_path = Path(escolhido)
            if self._abertura_s10 is not None and self._abertura_s10["caminho"] == ifc_path.resolve():
                return None
            if self._abertura_em_curso is not None and self._abertura_em_curso[1] == ifc_path.resolve():
                return None
            if self._abertura_s10 is not None and not self._abertura_s10["trocando"]:
                self.cancelar_abertura()

        self._dialogos_abertura.cancelar_pendentes()
        if (
            self.projeto is not None
            and Path(self.projeto.caminho).resolve() == ifc_path.resolve()
        ):
            self._fechar_projeto_atual()
        return self._iniciar_abertura(
            ifc_path,
            obim_path,
            somente_leitura=False,
            reiniciar_3d=self.projeto is None,
        )

    def _ao_concluir_abertura(self, geracao, pr):
        if geracao != self._geracao_abertura:
            self._encerrar_projeto(pr)
            chave = self._ponte_abertura.marcar_encerrada(geracao)
            self._despachar_adiada(chave)
            return
        self._abertura_em_curso = None
        self._ligar_projeto(pr)
        chave = self._ponte_abertura.marcar_encerrada(geracao)
        self._despachar_adiada(chave)

    def _ao_falhar_abertura(self, geracao, exc):
        if geracao != self._geracao_abertura:
            chave = self._ponte_abertura.marcar_encerrada(geracao)
            self._despachar_adiada(chave)
            return
        ctx = self._contexto_abertura
        self._abertura_em_curso = None
        ifc_path = ctx[1] if ctx and ctx[0] == geracao else None
        obim_path = ctx[2] if ctx and ctx[0] == geracao else None
        ja_somente_leitura = bool(ctx[3]) if ctx and ctx[0] == geracao else False

        if isinstance(exc, AberturaCancelada):
            if self.projeto is None:
                self._desfazer_abertura()
            else:
                self._retornar_ao_anterior_apos_falha()
            chave = self._ponte_abertura.marcar_encerrada(geracao)
            self._despachar_adiada(chave)
            return
        if isinstance(exc, ProjetoJaAberto) and ifc_path is not None:
            abrir_leitura = dialogo_projeto_travado(self, ifc_path.name)
            if geracao != self._geracao_abertura:
                chave = self._ponte_abertura.marcar_encerrada(geracao)
                self._despachar_adiada(chave)
                return
            chave = self._ponte_abertura.marcar_encerrada(geracao)
            if abrir_leitura:
                self._iniciar_abertura(ifc_path, obim_path, somente_leitura=True, reiniciar_3d=False)
            elif self.projeto is None:
                self._desfazer_abertura()
            else:
                self._retornar_ao_anterior_apos_falha()
            self._despachar_adiada(chave)
            return
        if isinstance(exc, LateralIncompativel) and not ja_somente_leitura and ifc_path is not None:
            chave = self._ponte_abertura.marcar_encerrada(geracao)
            self._iniciar_abertura(ifc_path, obim_path, somente_leitura=True, reiniciar_3d=False)
            self._despachar_adiada(chave)
            return

        msg = self._mensagem_erro_usuario(exc)
        if self.projeto is None:
            self._desfazer_abertura(erro=msg)
        else:
            self._retornar_ao_anterior_apos_falha()
            self._registrar_erro_abertura(msg, titulo=self.tr("Erro ao abrir projeto"))
        chave = self._ponte_abertura.marcar_encerrada(geracao)
        self._despachar_adiada(chave)

    def _ligar_projeto(self, pr):
        self._fechar_ligacoes()
        self.abas.fechar_plantas()
        trocando = self.projeto is not None
        if trocando:
            if self._abertura_s10 is not None:
                self._abertura_s10["trocando"] = True
            self._projeto_anterior = self.projeto
            if self._camera_anterior is None:
                self._camera_anterior = self.viewport_3d.estado_camera()
            if self.projeto.autosave is not None:
                try:
                    self.projeto.autosave.parar()
                except Exception as exc:
                    registro.log.warning("Erro ao parar autosave do anterior: %s", exc)
            self._desvincular_paineis_projeto(limpar_visibilidade=True)
            self._preparar_carga_3d(pr.caminho, limpar_viewport=True, iniciar_viewport=False)
        try:
            with pr.sessao.escrever(espera=1.0):
                estado = ep.ler_estado_do_lateral(pr.lateral)
            if getattr(getattr(pr, "divergencia", None), "caso", None) == "D1":
                pr.divergencia = None
            self.projeto = pr
            self._estado_inicial_pendente = estado
            self._aplicar_visibilidade_cedo()
            avisar = lambda msg: self.viewport_3d.aviso_estado.emit(msg, 4000)
            self._sincronizando_pastas = True
            try:
                self.painel_modelo.sessao_pastas.vincular(pr.sessao, pr.historico, pr.lateral, avisar=avisar)
            finally:
                self._sincronizando_pastas = False
            self.viewport_3d.vincular_corte(pr.sessao, pr.historico, pr.lateral, avisar=avisar)
            self.controle_visibilidade.vincular(pr.sessao, pr.historico, pr.lateral, avisar=avisar)
            if self._vp_pronto or self._primeiro_lote_3d:
                self._aplicar_estado_3d_pendente()
            self._atualizar_titulo()
            self._sincronizar_tela_inicial()
            self.statusBar().clearMessage()
            avisos = [str(a).strip() for a in (getattr(pr, "avisos", ()) or ()) if str(a).strip()]
            if avisos:
                texto_aviso = " | ".join(avisos)
                self.statusBar().showMessage(texto_aviso, 6000)
                self.viewport_3d.aviso_estado.emit(texto_aviso, 6000)
            if trocando:
                self.viewport_3d.abrir_ifc(str(pr.caminho), resumo=self._resumo)
            self._registrar_recente(pr.caminho)
            self._eixos_ao_abrir()
            if self._abertura_s10 is not None:
                self._abertura_s10["projeto_pronto"] = True
                if self._vp_pronto or self._primeiro_lote_3d:
                    self._iniciar_arvore()
                self._atualizar_etapa_barra()
                self._tentar_fechar_abertura()
            elif pr.autosave is not None and not pr.somente_leitura:
                pr.autosave.iniciar()
        except Exception as exc:
            if self._abertura_s10 is not None:
                self._desfazer_abertura(erro=self._mensagem_erro_usuario(exc), projeto_falho=pr)
            else:
                self._abortar_projeto_por_erro(pr, exc)
        else:
            self._atualizar_menu_plantas()

    def _ao_primeiro_lote(self):
        self._primeiro_lote_3d = True
        r = self._recarga
        if r is not None and "cam" in r:
            try:
                self._restaurar_recarga(r)
            except Exception as exc:
                registro.log.warning("Vista da recarga não restaurada: %s", exc)
            for k in ("cam", "desl", "corte"):
                r.pop(k)
        try:
            self._aplicar_estado_3d_pendente()
        except Exception as exc:
            if self._abertura_s10 is not None:
                self._tratar_erro_3d_ou_arvore(self._mensagem_erro_usuario(exc))
            elif self.projeto is not None:
                self._abortar_projeto_por_erro(self.projeto, exc)
            return
        self._iniciar_arvore()
        self.vistas_3d.aplicar_pendente()

    def _iniciar_arvore(self) -> None:
        """Uma vez por abertura: no primeiro lote ou, sem lote, no concluido."""
        ab = self._abertura_s10
        if ab is not None and not ab.get("projeto_pronto"):
            return  # a arvore le a sessao do projeto novo: espera _ligar_projeto
        if not self._arvore_iniciada and self._caminho_ifc:
            self._arvore_iniciada = True
            self.painel_modelo.sessao_modelo = self.projeto.sessao if self.projeto is not None else None
            self.painel_modelo.raiz_pronta = getattr(self.projeto, "raiz_arvore", None)
            if self.projeto is not None:
                self.projeto.raiz_arvore = None  # so vale na 1a vez: depois a sessao pode ter mudado
            self.painel_modelo.carregar_arquivo(self._caminho_ifc)

    def _ao_receber_produtos(self, produtos) -> None:
        self._produtos_3d = dict(produtos)
        try:
            self._aplicar_resumo()
        except Exception as exc:
            registro.log.warning("Apagados no 3D indisponiveis: %s", exc)
        try:
            self._aplicar_visibilidade_cedo()
        except Exception as exc:  # o estado final ainda vem de definir_modelo
            registro.log.warning("Visibilidade antecipada indisponivel: %s", exc)

    def _aplicar_visibilidade_cedo(self) -> None:
        """Ocultos e transparencias salvos antes do 1o lote; a arvore pronta assume depois."""
        if self.projeto is None or not self._produtos_3d or self.controle_visibilidade.vis is not None:
            return
        vis = Visibilidade({g: classe for g, (classe, _) in self._produtos_3d.items()}, self._produtos_3d)
        ep.aplicar_visibilidade(vis, ep.ler_estado_do_lateral(self.projeto.lateral).visibilidade)
        self.viewport_3d.definir_ocultos(sorted(vis.ocultos()))
        self.viewport_3d.definir_transparencias(vis.transparentes())

    def _aplicar_estado_3d_pendente(self):
        estado = self._estado_inicial_pendente
        if estado is None or not (self._vp_pronto or self._primeiro_lote_3d):
            return
        self._estado_inicial_pendente = None
        self.viewport_3d.restaurar_corte(estado.corte)
        navegou = hasattr(self.viewport_3d, "navegou_na_carga") and self.viewport_3d.navegou_na_carga()
        if self._projeto_anterior is None and self._camera_anterior is not None:
            cam_ant = self._camera_anterior
            self._camera_anterior = None
            if not navegou:
                self.viewport_3d.aplicar_camera(cam_ant)
                if hasattr(self.viewport_3d, "definir_camera_salva_aplicada"):
                    self.viewport_3d.definir_camera_salva_aplicada(True)
        elif estado.camera is not None and not navegou:
            self.viewport_3d.aplicar_camera(ep.restaurar_camera(estado.camera))
            if hasattr(self.viewport_3d, "definir_camera_salva_aplicada"):
                self.viewport_3d.definir_camera_salva_aplicada(True)

    def _ao_atualizar_sessao_pastas(self):
        if self._sincronizando_pastas or self._abertura_em_curso is not None or self.projeto is None:
            return
        pr = self.projeto
        self._atualizar_titulo()
        try:
            with pr.sessao.escrever(espera=0.2):
                corte_dados = pr.lateral.obter("corte", "atual")
                if self.controle_visibilidade.vis is not None:
                    self.controle_visibilidade.aplicar_estado_salvo()
        except ModeloOcupado:
            self.viewport_3d.aviso_estado.emit(
                self.tr("Não foi possível atualizar a visualização agora; tente novamente."), 4000
            )
            return
        corte_atual = self.viewport_3d.estado_corte_completo()
        neutro = not corte_atual["ativo"] and corte_atual["modo"] == "caixa" and corte_atual["caixa"] is None and corte_atual["plano"] is None
        if corte_dados is None:
            if not neutro:
                self.viewport_3d.restaurar_corte(None)
        elif corte_dados != corte_atual:
            self.viewport_3d.restaurar_corte(corte_dados)

    def open_ifc(self, path):
        """Abre o IFC, mostra o resumo no painel central. Devolve o texto de erro ou None."""
        error = self.ifc_error_text(path)
        if error is not None:
            self.last_error = error
            self.statusBar().showMessage(error)
            if self.show_error_dialogs:
                # Não bloqueante (open), para nunca travar a janela.
                box = QMessageBox(QMessageBox.Icon.Warning, self.tr("Erro ao abrir IFC"), error, parent=self)
                box.open()
                self._error_box = box
        else:
            self._vp_pronto = False
            self._primeiro_lote_3d = False
            self._arvore_iniciada = False
            self._produtos_3d = {}
            self._arvore_pronta = False
            self._modelo_ifc = None
            self.controle_visibilidade.limpar()
            self._definir_pecas_sem_desenho([])
            self._caminho_ifc = str(path)
            self.viewport_3d.abrir_ifc(path, resumo=self._resumo)
        return error

    def _tratar_erro_3d_ou_arvore(self, msg: str) -> None:
        if self._abertura_s10 is not None and self._abertura_s10.get("recarregando_anterior"):
            self._estado_inicial_pendente = None
            self._soltar_estado_abertura()
            self._iniciar_arvore()  # sem 1o lote, o painel ficaria em "Carregando"
            self._registrar_erro_abertura(
                self.tr("Não foi possível redesenhar o projeto; reabra o arquivo."),
                titulo=self.tr("Erro ao abrir projeto"),
            )
            return
        if self._abertura_s10 is not None:
            self._desfazer_abertura(erro=msg)
            return
        self._registrar_erro_abertura(msg, titulo=self.tr("Erro ao abrir projeto"))

    def _carga_terminou(self, resumo):
        estado = getattr(resumo, "estado", None)
        self._apagar(self._da_copia)
        self._da_copia = None
        if estado == "cancelado":
            return
        r, self._recarga = self._recarga, None
        if estado == "erro":
            self._tratar_erro_3d_ou_arvore(self.tr("Não foi possível gerar o desenho 3D deste arquivo."))
            return
        if estado == "concluido":
            self._vp_pronto = True
            self._sem_desenho_3d = False
            if self._abertura_s10 is not None:
                self._abertura_s10["desenho_pronto"] = True
                self._atualizar_etapa_barra()
            try:
                self._aplicar_estado_3d_pendente()
            except Exception as exc:
                if self._abertura_s10 is not None:
                    self._tratar_erro_3d_ou_arvore(self._mensagem_erro_usuario(exc))
                    return
                if self.projeto is not None:
                    self._abortar_projeto_por_erro(self.projeto, exc)
                    return
            self._definir_pecas_sem_desenho(listar_pecas_sem_desenho(resumo, self._produtos_3d))
            if r is not None:
                self.viewport_3d.definir_selecao(r["sel"])
            self._iniciar_arvore()
            self._tentar_iniciar_visibilidade()
            self._tentar_fechar_abertura()
            self.vistas_3d.aplicar_pendente()  # modelo sem peça não tem 1º lote

    def _definir_pecas_sem_desenho(self, pecas) -> None:
        self._pecas_sem_desenho = pecas
        self.barra_estado.definir_sem_desenho(len(pecas))
        if self._dialogo_sem_desenho is not None:  # lista velha nunca fica na tela
            self._dialogo_sem_desenho.hide()

    def _abrir_pecas_sem_desenho(self) -> None:
        if self._dialogo_sem_desenho is None:
            self._dialogo_sem_desenho = DialogoPecasSemDesenho(self)
            self._dialogo_sem_desenho.peca_escolhida.connect(self._selecionar_peca_sem_desenho)
        d = self._dialogo_sem_desenho
        d.definir_pecas(self._pecas_sem_desenho)
        d.show()
        d.raise_()
        d.activateWindow()

    def _selecionar_peca_sem_desenho(self, guid: str, como_caixa: bool) -> None:
        v = self.viewport_3d
        if not como_caixa:
            v.limpar_selecao()
        v.definir_selecao((guid,))  # caixa: marca árvore e propriedades; sem desenho: só avisa
        if not como_caixa:
            self.painel_modelo.marcar_guids((guid,))
            self._ctrl_propriedades.selecao_mudou((guid,))

    def _ao_ficar_arvore_pronta(self):
        self._arvore_pronta = True
        if self._abertura_s10 is not None:
            self._abertura_s10["arvore_pronta"] = True
        self._tentar_iniciar_visibilidade()
        self._aplicar_resumo()  # recuperacao: nomes e apagados da sessao na arvore recem-montada
        self._tentar_fechar_abertura()

    def _ao_receber_modelo_ifc(self, modelo):
        self._modelo_ifc = modelo
        sessao = self.painel_modelo.sessao_modelo
        if sessao is not None and modelo is not None:
            self._ctrl_propriedades.definir_sessao(sessao)
        else:
            self._ctrl_propriedades.definir_modelo(modelo)
        if modelo is not None:
            if self._abertura_s10 is not None:
                self._abertura_s10["modelo_pronto"] = True
            self._aplicar_unidade(modelo, sessao)
            self._tentar_iniciar_visibilidade()
            self._tentar_fechar_abertura()

    def _ao_concluir_arvore_bruta(self, gen: int, raiz, _modelo=None):
        if self._abertura_s10 is None or gen != self.painel_modelo._geracao or raiz is not None:
            return
        self._tratar_erro_3d_ou_arvore(self.tr("Não foi possível carregar a árvore do modelo."))

    def _aplicar_unidade(self, modelo, sessao=None):
        """Aplica as unidades do projeto (preferencia, senao a do IFC, senao m) na barra, no 3D e nas fichas."""
        prefs = self._prefs_unidades()
        try:
            with sessao.ler(espera=1.0) if sessao is not None else nullcontext():
                esc = unidades.escolhas(prefs, modelo)
        except Exception as e:  # modelo ocupado ou ilegivel: mantem o que a tela ja tem
            registro.log.warning("Unidades ilegiveis: %s", e)
            return
        simbolo, mpu, casas = esc["comprimento"]
        self.barra_estado.definir_unidade(simbolo)
        self.viewport_3d.definir_unidade_comprimento(simbolo, mpu, casas)
        self._ctrl_propriedades.definir_unidades(esc)
        for lig in self._ligacoes.values():
            lig.widget.definir_simbolo_cota(simbolo)

    def _reaplicar_unidades(self):
        if self._modelo_ifc is not None:
            self._aplicar_unidade(self._modelo_ifc, self.painel_modelo.sessao_modelo)

    def _unidades_alteradas(self, mapa):
        pr = self.projeto
        if pr is None or pr.somente_leitura:
            return
        try:
            with pr.sessao.escrever(espera=1.0) as esc:
                ep.definir_unidades(pr.historico, esc, pr.lateral, mapa)
        except (ModeloOcupado, ep.EstadoProjetoInvalido) as e:
            registro.log.warning("Unidades nao gravadas: %s", e)
            if isinstance(e, ModeloOcupado):
                self._avisar_edicao(self.tr("Modelo ocupado, tente novamente"))
            if self._janela_cfg is not None and shiboken6.isValid(self._janela_cfg):
                self._sincronizar_dialogo_unidades(self._janela_cfg)  # volta ao valor gravado
            return
        self._reaplicar_unidades()

    def _tentar_iniciar_visibilidade(self):
        if not (self._vp_pronto and self._arvore_pronta and self._modelo_ifc is not None):
            return
        raiz = self.painel_modelo._raiz_original
        if raiz is None:
            return
        elementos = mapa_elementos(raiz)
        com_desenho = set(getattr(self.viewport_3d, "_caixas", ())) - set(self.viewport_3d.guids_apagados())
        sessao = self.painel_modelo.sessao_modelo
        try:
            with sessao.ler(espera=1.0) if sessao is not None else nullcontext():
                partes = mapa_partes(self._modelo_ifc, set(elementos))
            self.controle_visibilidade.definir_modelo(elementos, com_desenho, partes=partes)
        except Exception as exc:
            if self._abertura_s10 is not None:
                self._tratar_erro_3d_ou_arvore(self._mensagem_erro_usuario(exc))
            elif self.projeto is not None:
                self._abortar_projeto_por_erro(self.projeto, exc)
            else:
                self._registrar_erro_abertura(str(exc), titulo=self.tr("Erro ao abrir projeto"))

    def ifc_error_text(self, path):
        """Lê o arquivo (resumo vai ao painel) e devolve a mensagem de erro, ou None se ok."""
        try:
            summary = count_by_class(path)
        except IfcSummaryError as exc:
            return str(exc)
        self.last_error = None
        self._resumo = format_summary(summary)
        self.statusBar().showMessage(
            self.tr("%1: %2 elementos (%3)")
            .replace("%1", summary.file_name)
            .replace("%2", str(summary.total))
            .replace("%3", summary.schema)
        )
        return None

    def _carga_erro(self, texto):
        if self._abertura_s10 is not None:
            self._tratar_erro_3d_ou_arvore(texto)
            return
        self.last_error = texto
        self.statusBar().showMessage(texto)
        if self.show_error_dialogs:
            if self._error_box is not None and shiboken6.isValid(self._error_box):
                self._error_box.close()
            box = QMessageBox(QMessageBox.Icon.Warning, self.tr("Erro ao abrir IFC"), texto, parent=self)
            box.open()
            self._error_box = box

    def closeEvent(self, event):
        if not self._gravar_campo_pendente():
            return event.ignore()
        fechando_troca = False
        if self.abertura_em_curso():
            ab = self._abertura_s10
            if ab.get("recarregando_anterior"):
                pass
            elif (
                self._projeto_anterior is not None
                or ab.get("trocando")
            ):
                fechando_troca = True
                self._geracao_abertura += 1
                self._abertura_em_curso = None
                self._abertura_s10 = None
                self._contexto_abertura = None
                self._abertura_adiada = None
                self._dialogos_abertura.cancelar_pendentes()
                anterior = self._projeto_anterior
                self._projeto_anterior = None
                self._camera_anterior = None
                self._encerrar_projeto(anterior)
            else:
                self.cancelar_abertura()
        pr = self.projeto
        if (
            not fechando_troca
            and pr is not None
            and self._projeto_modificado(pr)
            and not pr.somente_leitura
        ):
            acao = confirmar_alteracoes_nao_salvas(
                self,
                Path(pr.caminho).name,
                pergunta=self.tr("Deseja salvar antes de fechar?"),
            )
            if acao == "cancelar":
                event.ignore()
                return
            if acao == "salvar":
                if pr.autosave is not None:
                    try:
                        pr.autosave.parar()
                    except Exception as exc:
                        registro.log.warning("Erro ao parar autosave: %s", exc)
                try:
                    salvou = self.salvar_projeto()
                except Exception as exc:
                    salvou = False
                    registro.log.exception("Erro ao salvar projeto ao fechar: %s", exc)
                    self._registrar_erro_abertura(
                        self._mensagem_erro_usuario(exc),
                        titulo=self.tr("Erro ao salvar projeto"),
                    )
                if not salvou:
                    if self.projeto is pr and pr.autosave is not None and not pr.somente_leitura:
                        pr.autosave.iniciar()
                    event.ignore()
                    return
        if self._filtro_atalhos is not None:
            self._filtro_atalhos.removeEventFilter(self)
            self._filtro_atalhos = None
        if self._dialogo_mouse is not None and shiboken6.isValid(self._dialogo_mouse):
            self._dialogo_mouse.close()
        if self._janela_cfg is not None and shiboken6.isValid(self._janela_cfg):
            self._janela_cfg.close()
        if self._error_box is not None and shiboken6.isValid(self._error_box):
            self._error_box.close()
            self._error_box = None
        self._timer_fps.stop()
        if self._gerente_planta is not None:
            try:
                self._gerente_planta.fechar()
            except Exception:
                logging.getLogger(__name__).warning("gerente da planta: fechar falhou", exc_info=True)
        self._geracao_abertura += 1
        self._abertura_em_curso = None
        if self._abertura_s10 is not None and self._abertura_s10.get("recarregando_anterior"):
            self.viewport_3d.cancelar_carga()
        self._abertura_s10 = None
        self._contexto_abertura = None
        self._abertura_adiada = None
        self._dialogos_abertura.cancelar_pendentes()
        self._estado_inicial_pendente = None
        self._camera_anterior = None
        self._fechar_projeto_atual()
        if not fechando_troca and pr is not None and not pr.somente_leitura:
            self._descartar_sem_nome(pr.caminho)
        self._vp_pronto = False
        self._arvore_pronta = False
        self._modelo_ifc = None
        self.painel_modelo.limpar()
        self.viewport_3d.fechar()
        self.barra_superior.desanexar()
        self._abas_dock_v4.desanexar()
        super().closeEvent(event)

    def _show_about(self):
        QMessageBox.about(
            self,
            self.tr("Sobre"),
            self.tr("OpenBIM Studio %1: programa BIM aberto (AGPL v3).").replace("%1", __version__),
        )

    def dragEnterEvent(self, event):
        if _ifc_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = _ifc_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self.abrir_projeto_ui(paths[0])
