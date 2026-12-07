# SPDX-License-Identifier: AGPL-3.0-or-later
"""Janela principal: menus, barra de status, viewport 3D central e arrastar-e-soltar de .ifc."""

import shiboken6
from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QFileDialog, QLineEdit, QMainWindow, QMessageBox, QWidget

from openbim_app import registro
from openbim_app.arvore_painel import PainelModelo, mapa_elementos
from openbim_app.atalhos import DespachanteAtalhos
from openbim_app.barra_estado import BarraEstadoStudio
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.cubo_vistas import FACES_PT, orientacao_preset
from openbim_app.gravacao_atomica import FalhaGravacao
from openbim_app.caminhos import ErroCaminho
from openbim_app.dialogo_preferencias import JanelaConfiguracoes
from openbim_app.ifc_summary import IfcSummaryError, count_by_class, format_summary
from openbim_app.preferencias import DialogoEscolhaMouseInicial, carregar_preferencias, salvar_preferencias
from openbim_app.propriedades_ligacao import ControladorPropriedades
from openbim_app.propriedades_painel import PainelPropriedades
from openbim_app.viewport.painel_3d import PainelViewport3D
from openbim_app.visibilidade_controle import ControladorVisibilidade, mapa_partes


def _ifc_paths(mime):
    """Caminhos locais de arquivos .ifc presentes nos dados arrastados."""
    if not mime.hasUrls():
        return []
    paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
    return [p for p in paths if p.lower().endswith(".ifc")]


class MainWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("OpenBIM Studio"))
        self.resize(1024, 700)
        self.setAcceptDrops(True)
        self.show_error_dialogs = True  # testes desligam para não abrir diálogo
        self.last_error = None
        self._error_box = None
        self._resumo = ""
        self._caminho_ifc = None

        self.viewport_3d = PainelViewport3D(self)
        self.setCentralWidget(self.viewport_3d)
        # Fora do widget central: a janela nativa do 3D nao a cobre.
        self.coluna_ferramentas = ColunaFerramentas(self)
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, self.coluna_ferramentas)
        self.coluna_ferramentas.definir_medir_disponivel(self.viewport_3d.motor_ativo() == "obimcore")
        self.coluna_ferramentas.ferramenta_escolhida.connect(self._ferramenta_escolhida)
        if hasattr(self.viewport_3d, "ferramenta_mudou"):
            self.viewport_3d.ferramenta_mudou.connect(self.coluna_ferramentas.definir_ferramenta)
        self.painel_propriedades = PainelPropriedades(self)
        self.painel_modelo = PainelModelo(self)
        self.painel_propriedades.setMinimumWidth(240)
        self.painel_modelo.setMinimumWidth(240)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.painel_propriedades)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.painel_modelo)
        self.splitDockWidget(self.painel_propriedades, self.painel_modelo, Qt.Orientation.Vertical)
        self.resizeDocks([self.painel_propriedades, self.painel_modelo], [264, 264], Qt.Orientation.Horizontal)
        self.resizeDocks([self.painel_propriedades, self.painel_modelo], [460, 300], Qt.Orientation.Vertical)
        self._ctrl_propriedades = ControladorPropriedades(self.painel_propriedades, self)
        self.controle_visibilidade = ControladorVisibilidade(self.painel_modelo, self.viewport_3d)
        self._vp_pronto = False
        self._arvore_pronta = False
        self._modelo_ifc = None
        self.viewport_3d.carga_terminou.connect(self._carga_terminou)
        self.viewport_3d.carga_erro.connect(self._carga_erro)
        self.barra_estado = BarraEstadoStudio(self.statusBar(), parent=self)
        v = self.viewport_3d
        v.aviso_estado.connect(self.barra_estado.mostrar_aviso)
        v.dica_mudou.connect(self.barra_estado.definir_dica)
        if hasattr(v, "medida_mudou"):
            v.medida_mudou.connect(self.barra_estado.definir_medida)
        v.voo_mudou.connect(self._voo_mudou)
        v.velocidade_voo_mudou.connect(self._velocidade_voo_mudou)
        v.selecao_mudou.connect(self.painel_modelo.marcar_guids)
        v.selecao_mudou.connect(self._ctrl_propriedades.selecao_mudou)
        v.menu_contexto_pedido.connect(self.controle_visibilidade.pedir_menu)
        v.camadas_pedido.connect(lambda: self.controle_visibilidade.abrir_camadas(v.botao_camadas))
        self.painel_modelo.modelo_ifc_pronto.connect(self._ctrl_propriedades.definir_modelo)
        self.painel_modelo.modelo_ifc_pronto.connect(self._ao_receber_modelo_ifc)
        self.painel_modelo.arvore_pronta.connect(self._ao_ficar_arvore_pronta)
        self.painel_modelo.selecao_pedida.connect(v.definir_selecao)
        self.painel_modelo.foco_pedido.connect(self._enquadrar_selecao)
        self._timer_fps = QTimer(self)
        self._timer_fps.setInterval(500)
        self._timer_fps.timeout.connect(self._atualizar_fps)
        self._timer_fps.start()

        self._build_menus()
        self.statusBar().showMessage(self.tr("Pronto"))

        # Restaurar NAO grava: os sinais de salvar so sao ligados depois.
        self.preferencias = carregar_preferencias()
        self._prefs_sujas = False
        self._dialogo_mouse = None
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
        # Filtro no QApplication: as teclas da superficie do viewport nao passam pela janela.
        if ev.type() != QEvent.KeyPress or ev.isAutoRepeat():
            return False
        if not (obj in self.viewport_3d._superficies or (isinstance(obj, QWidget) and obj.window() is self)):
            return False
        foco = QApplication.focusWidget()
        return self.despachante_atalhos.alimentar_tecla(
            ev.key(), ev.text(), ev.modifiers(),
            foco_editavel=isinstance(foco, (QLineEdit, QAbstractSpinBox)),
            bloqueado=self.viewport_3d.navegacao.em_voo()
            or self.viewport_3d.navegacao.botao_direito_pressionado())

    def createPopupMenu(self):
        menu = super().createPopupMenu()
        if menu is not None:
            menu.removeAction(self.coluna_ferramentas.toggleViewAction())
        return menu

    def _ferramenta_escolhida(self, nome):
        if nome == "medir" and hasattr(self.viewport_3d, "definir_modo_medicao"):
            modo = "soma" if self.coluna_ferramentas.modo_medir() == "somar" else "dois_pontos"
            self.viewport_3d.definir_modo_medicao(modo)
        if hasattr(self.viewport_3d, "definir_ferramenta"):  # nasce na N6a
            self.viewport_3d.definir_ferramenta(nome)

    def _acionar_comando(self, comando):
        if comando == "medir":
            self.coluna_ferramentas.escolher_ferramenta("medir")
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

    def showEvent(self, event):
        super().showEvent(event)
        if self._dialogo_mouse is None and self.preferencias.modo_mouse is None and self.show_error_dialogs:
            d = self._dialogo_mouse = DialogoEscolhaMouseInicial(self)
            d.modo_escolhido.connect(self._modo_escolhido)
            d.open()

    def _modo_escolhido(self, modo):
        self.viewport_3d.navegacao.definir_modo(modo)
        self.preferencias.modo_mouse = modo
        self._salvar()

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
            d.destroyed.connect(lambda _=None, alvo=d: self._cfg_destruida(alvo))
        d.sincronizar_preferencias(self.preferencias)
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

    def _build_menus(self):
        file_menu = self.menuBar().addMenu(self.tr("&Arquivo"))
        self.action_open = QAction(self.tr("Abrir IFC…"), self)
        self.action_open.setShortcut(QKeySequence.StandardKey.Open)
        self.action_open.triggered.connect(self._choose_and_open)
        self.action_quit = QAction(self.tr("Sair"), self)
        self.action_quit.setShortcut(QKeySequence.StandardKey.Quit)
        self.action_quit.triggered.connect(self.close)
        self.action_preferences = QAction(self.tr("Preferências…"), self)
        self.action_preferences.setShortcut(QKeySequence("Ctrl+,"))
        self.action_preferences.triggered.connect(self._abrir_configuracoes)
        file_menu.addAction(self.action_open)
        file_menu.addAction(self.action_preferences)
        file_menu.addSeparator()
        file_menu.addAction(self.action_quit)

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

        help_menu = self.menuBar().addMenu(self.tr("A&juda"))
        self.action_about = QAction(self.tr("Sobre"), self)
        self.action_about.triggered.connect(self._show_about)
        help_menu.addAction(self.action_about)
        self.action_logs = QAction(self.tr("Abrir pasta de registros"), self)
        self.action_logs.triggered.connect(self.open_log_folder)
        help_menu.addAction(self.action_logs)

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
            self, self.tr("Abrir IFC"), "", self.tr("Arquivos IFC (*.ifc)")
        )
        if path:
            self.open_ifc(path)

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
            self._arvore_pronta = False
            self._modelo_ifc = None
            self.controle_visibilidade.limpar()
            self._caminho_ifc = str(path)
            self.viewport_3d.abrir_ifc(path, resumo=self._resumo)
        return error

    def _carga_terminou(self, resumo):
        if getattr(resumo, "estado", None) == "concluido":
            self._vp_pronto = True
            if self._caminho_ifc:
                self.painel_modelo.carregar_arquivo(self._caminho_ifc)
            self._tentar_iniciar_visibilidade()

    def _ao_ficar_arvore_pronta(self):
        self._arvore_pronta = True
        self._tentar_iniciar_visibilidade()

    def _ao_receber_modelo_ifc(self, modelo):
        self._modelo_ifc = modelo
        if modelo is not None:
            self._aplicar_unidade(modelo)
            self._tentar_iniciar_visibilidade()

    def _aplicar_unidade(self, modelo):
        """Le a unidade de comprimento do projeto e repassa ao 3D e a barra de estado; sem unidade, nao mexe."""
        try:
            import ifcopenshell.util.unit as u
            unidade = u.get_project_unit(modelo, "LENGTHUNIT")
            simbolo, escala = u.get_unit_symbol(unidade), u.calculate_unit_scale(modelo)  # None: AttributeError, cai no except
        except Exception as e:  # modelo sem unidade ou de outra forma: a barra mantem o padrao
            registro.log.warning("Unidade de comprimento ilegivel: %s", e)
            return
        if hasattr(self.viewport_3d, "definir_unidade_comprimento"):  # nasce na N6a
            self.viewport_3d.definir_unidade_comprimento(simbolo, escala)
        self.barra_estado.definir_unidade(simbolo)

    def _tentar_iniciar_visibilidade(self):
        if not (self._vp_pronto and self._arvore_pronta and self._modelo_ifc is not None):
            return
        raiz = self.painel_modelo._raiz_original
        if raiz is None:
            return
        elementos = mapa_elementos(raiz)
        com_desenho = set(getattr(self.viewport_3d, "_caixas", ()))
        partes = mapa_partes(self._modelo_ifc, set(elementos))
        self.controle_visibilidade.definir_modelo(elementos, com_desenho, partes=partes)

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
        self.last_error = texto
        self.statusBar().showMessage(texto)
        if self.show_error_dialogs:
            box = QMessageBox(QMessageBox.Icon.Warning, self.tr("Erro ao abrir IFC"), texto, parent=self)
            box.open()
            self._error_box = box

    def closeEvent(self, event):
        if self._filtro_atalhos is not None:
            self._filtro_atalhos.removeEventFilter(self)
            self._filtro_atalhos = None
        if self._dialogo_mouse is not None and shiboken6.isValid(self._dialogo_mouse):
            self._dialogo_mouse.close()
        if self._janela_cfg is not None and shiboken6.isValid(self._janela_cfg):
            self._janela_cfg.close()
        self._timer_fps.stop()
        self._vp_pronto = False
        self._arvore_pronta = False
        self._modelo_ifc = None
        self.controle_visibilidade.limpar()
        self.painel_modelo.limpar()
        self.viewport_3d.fechar()
        super().closeEvent(event)

    def _show_about(self):
        QMessageBox.about(
            self,
            self.tr("Sobre"),
            self.tr("OpenBIM Studio: programa BIM aberto (AGPL v3)."),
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
        self.open_ifc(paths[0])
