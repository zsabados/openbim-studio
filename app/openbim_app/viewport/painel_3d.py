# SPDX-License-Identifier: AGPL-3.0-or-later
"""Painel da viewport 3D: motor `obimcore.Cena` com tela gráfica, ou reserva `CuboViewport` (Qt RHI)."""
from __future__ import annotations

import collections
import dataclasses
import importlib
import math
import sys
import threading
import time
import weakref

import numpy as np
import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QActionGroup, QColor, QCursor, QGuiApplication, QIcon,
                           QMouseEvent, QPainter, QPen, QPixmap, QPolygonF, QWheelEvent, QWindow)
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QToolButton, QVBoxLayout, QWidget

from openbim_app import estado_projeto as ep, registro
from openbim_app.camera_3d import (EstadoCamera, analisar_elementos_distantes, enquadrar_caixa,
                                   interpolar_camera, orbitar_em_pivo)
from openbim_app.cubo_vistas import CuboDeVistas
from openbim_app.icones import PASTA as _PASTA_ICONES
from openbim_app.navegacao_3d import ControladorNavegacao3D
from openbim_app.sessao_modelo import ModeloOcupado

from . import corte_3d
from .medicao_controle import ControladorMedicao, _criar_flutuante
from .parede_controle import ControladorParede
from .viewport_qrhi.adaptador import AdaptadorCarga
from .viewport_qrhi.cubo_rhi import CuboViewport
from .viewport_qrhi import destaque


def _carregar_obimcore():
    """Módulo nativo, ou None se não estiver instalado."""
    try:
        return importlib.import_module("obimcore")
    except ImportError:
        return None


def _nome_plataforma() -> str:
    return QGuiApplication.platformName()


def _icone_camadas() -> QIcon:
    """Icone simples de tres camadas empilhadas em #1E1E1E."""
    pix = QPixmap(16, 16)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#1E1E1E"), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolygon(QPolygonF([QPointF(8.0, 2.5), QPointF(14.0, 5.5), QPointF(8.0, 8.5), QPointF(2.0, 5.5)]))
    p.drawPolyline(QPolygonF([QPointF(2.0, 8.2), QPointF(8.0, 11.2), QPointF(14.0, 8.2)]))
    p.drawPolyline(QPolygonF([QPointF(2.0, 10.9), QPointF(8.0, 13.9), QPointF(14.0, 10.9)]))
    p.end()
    return QIcon(pix)


def _icone_corte() -> QIcon:
    """Icone simples de cubo com plano de corte em #1E1E1E."""
    pix = QPixmap(16, 16)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#1E1E1E"), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawRect(3, 3, 10, 10)
    p.drawLine(1, 10, 15, 6)
    p.end()
    return QIcon(pix)


COR_SETA_SELECAO = (1.0, 0.55, 0.1)
LIMITE_LOCAL_CAIXA_M = 4000.0


class _Alvo(QObject):
    """Alvo do AdaptadorCarga: repassa ao painel (que sabe qual motor usar) e repete `contexto_perdido`."""

    contexto_perdido = Signal()

    def __init__(self, painel):
        super().__init__(painel)
        self._p = painel

    def limpar(self): self._p.limpar()  # noqa: E704
    def adicionar_lote(self, lote): self._p.adicionar_lote(lote)  # noqa: E704
    def enquadrar(self): self._p.enquadrar()  # noqa: E704


class PainelViewport3D(QWidget):
    carga_progresso = Signal(int, int)
    carga_terminou = Signal(object)
    carga_erro = Signal(str)
    carga_etapa = Signal(str)
    carga_produtos = Signal(object)
    carga_primeiro_lote = Signal()
    aviso_estado = Signal(str, int)
    voo_mudou = Signal(bool)
    velocidade_voo_mudou = Signal(float)
    dica_mudou = Signal(str)
    selecao_mudou = Signal(tuple)
    menu_contexto_pedido = Signal(tuple, object)
    camadas_pedido = Signal()
    corte_mudou = Signal()
    ferramenta_mudou = Signal(str)
    medida_mudou = Signal(str)
    parede_criada = Signal(str)
    pecas_mudaram = Signal(object, tuple)  # (lote | None, remover): fim de adicionar_lote e de atualizar_pecas (F2-V2D-A-C7)
    cena_limpa = Signal()
    escondidos_mudaram = Signal()  # ocultos ou apagados mudaram (F2-V2D-A-C7)

    _EVENTOS = frozenset((QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.MouseMove,
                          QEvent.MouseButtonRelease, QEvent.Wheel, QEvent.KeyPress, QEvent.KeyRelease,
                          QEvent.FocusOut, QEvent.Leave))
    _TECLAS_VOO = frozenset((Qt.Key_W, Qt.Key_A, Qt.Key_S, Qt.Key_D, Qt.Key_Q, Qt.Key_E))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mostrar_dialogos = True
        self._caixas = {}  # guid -> (min, max) no espaço local do lote, nunca somado ao deslocamento
        self._caixas_desl = np.zeros(3, dtype=np.float64)
        self._caixas_lock = threading.Lock()
        self._eixos, self._eixos_vis, self._eixos_desl, self._eixos_rot = [], True, np.zeros(3), []  # eixos no mundo
        self._seta_par = None  # seta da parede selecionada: ((x,y,z),(x,y,z)) no mundo
        self._guids_sel = ()
        self._guids_ocultos = ()
        self._guids_apagados = frozenset()
        self._transparencias = {}
        self._corte_ativo = False
        self._corte_modo = "caixa"
        self._corte_caixa = None
        self._corte_plano = None
        self._corte_plano_p1 = None
        self._corte_plano_previa = None
        self._corte_alca_hover = None
        self._corte_arrasto = None
        self._tampa_corte = True
        self._corte_sessao = None
        self._corte_historico = None
        self._corte_lateral = None
        self._corte_avisar = None
        self._ultimo_estado_corte: dict | None = None
        self._corte_bloqueado = False
        self._dialogo = None
        self._transicao = None  # (origem, destino, t0, duração em s) enquanto anima
        self._cam = EstadoCamera(alvo=(0.0, 0.0, 0.0), distancia=3.2, azimute=-45.0, elevacao=30.0)
        self._navegou_na_carga = False
        self._camera_salva_aplicada = False
        self._em_acao_usuario = 0
        self.setMinimumSize(32, 32)  # sem isso o QRhiWidget dá minimumSizeHint 0x0
        self._aberto = True
        self._resumo = ""
        self._cena = None
        self._cubo = None
        self._superficies = []  # recebem o mouse/teclado; o painel filtra os eventos delas
        self._oculto_por_sobreposicao = False
        janela = conteiner = motivo = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # Cena cria QOffscreenSurface no construtor: em offscreen/minimal nem olhar o obimcore.
        if _nome_plataforma() not in ("offscreen", "minimal"):
            try:
                mod = _carregar_obimcore()
                antes = {shiboken6.getCppPointer(w)[0] for w in QGuiApplication.allWindows()}
                cena = mod.Cena(gl=(sys.platform != "win32"))
                conteiner = shiboken6.wrapInstance(cena.viewport_ptr(), QWidget)
                layout.addWidget(conteiner)
                conteiner.setFocusPolicy(Qt.ClickFocus)
                # a Cena não expõe a QWindow interna (findChildren não a acha): é a janela nova com pai
                janela = next((w for w in QGuiApplication.allWindows()
                               if shiboken6.getCppPointer(w)[0] not in antes and w.parent() is not None), None)
                if hasattr(cena, "definir_estilo_destaque"):  # módulo sem destaque (antigo) ou dublê de teste: segue sem
                    cena.definir_estilo_destaque(destaque.COR_DESTAQUE, destaque.COR_CONTORNO, destaque.ESPESSURA_CONTORNO_PX)  # o C++ não guarda cópia das constantes
                if hasattr(cena, "definir_tampa_corte"):
                    cena.definir_tampa_corte(self._tampa_corte)
                cena.iniciar()
                self._cena = cena
                self._superficies = [conteiner] + ([janela] if janela is not None else [])
            except Exception as exc:  # sem módulo ou sem placa: reserva silenciosa, sem diálogo
                self._cena, motivo = None, exc
                if conteiner is not None:
                    layout.removeWidget(conteiner)
                    conteiner.hide()
                    conteiner.deleteLater()
                    registro.log.warning("obimcore indisponível, usando a reserva: %s", exc)
        if self._cena is None:
            if conteiner is None and _nome_plataforma() not in ("offscreen", "minimal"):
                registro.log.warning("obimcore indisponível, usando a reserva: %s", motivo)
            self._cubo = CuboViewport(self, girar=False)
            layout.addWidget(self._cubo)
            self._cubo.setFocusPolicy(Qt.ClickFocus)
            self._superficies = [self._cubo]
        self.navegacao = ControladorNavegacao3D(self, parent=self)
        self.navegacao.voo_mudou.connect(self.voo_mudou)
        self.navegacao.voo_mudou.connect(self._focar_no_voo)
        self.navegacao.velocidade_voo_mudou.connect(self.velocidade_voo_mudou)
        self.navegacao.dica_mudou.connect(self.dica_mudou)
        self.navegacao.cursor_mudou.connect(self._aplicar_cursor)
        self.navegacao.menu_pedido.connect(self._ao_pedir_menu)
        self._timer_voo = QTimer(self)
        self._timer_voo.setInterval(16)
        self._timer_voo.timeout.connect(self._passo_voo)
        self._t_voo = 0.0
        for s in self._superficies:
            s.installEventFilter(self)
        self._timer_cam = QTimer(self)
        self._timer_cam.setInterval(16)
        self._timer_cam.timeout.connect(self._passo_transicao)
        self._alvo = _Alvo(self)
        if self._cubo is not None:
            self._cubo.contexto_perdido.connect(self._contexto_perdido)
            self.selecao_mudou.connect(self._cubo.definir_destaque)
        else:
            self.selecao_mudou.connect(self._destacar_nativo)
        self._adaptador = AdaptadorCarga(self._alvo, parent=self)
        self._adaptador.progresso.connect(self.carga_progresso)
        self._adaptador.terminou.connect(self.carga_terminou)
        self._adaptador.erro.connect(self.carga_erro)
        self._adaptador.etapa.connect(self.carga_etapa)
        self._adaptador.produtos.connect(self.carga_produtos)
        self._adaptador.primeiro_lote.connect(self.carga_primeiro_lote)
        self._criar_cubo_vistas()
        self._criar_botao_camadas()
        self._criar_botao_corte()
        self._medicao_ctrl = ControladorMedicao(self, parent=self)
        self._parede_ctrl = ControladorParede(self, parent=self)
        self._marcas = collections.deque(maxlen=256)  # quadros do qrhi (ms); o obimcore tem relogio proprio
        if self._cubo is not None:
            self._cubo.frameSubmitted.connect(self._marcar_quadro)

    def _marcar_quadro(self) -> None:
        self._marcas.append(time.perf_counter() * 1000.0)

    def amostras_relogio_ms(self):
        """(marcas dos quadros, agora) na mesma epoca: steady_clock do motor no obimcore, perf_counter no qrhi."""
        if self._cena is not None:
            return [t for t, _ in self._cena.relogio()], _carregar_obimcore().agora()
        return list(self._marcas), time.perf_counter() * 1000.0

    # --- cubo de vistas sobreposto ---
    _MARGEM_CUBO = 8
    cubo_vistas = None
    botao_camadas = None
    botao_corte = None
    _topo = None
    _MOUSE_CUBO = frozenset((QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.MouseMove,
                             QEvent.MouseButtonRelease))
    _EVENTOS_TOPO = frozenset((QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide, QEvent.WindowStateChange))

    def _obter_topo(self):
        return None if self._topo is None else self._topo()

    def _criar_cubo_vistas(self) -> None:
        self._topo = None  # janela de topo observada (só no obimcore)
        self._repasse = False  # o clique em curso atravessa o cubo
        cv = CuboDeVistas(self)
        if self._cena is not None:  # a QWindow nativa cobre irmãos: o cubo vive numa subjanela própria
            cv.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
            cv.setAttribute(Qt.WA_ShowWithoutActivating)
        cv.hide()
        cv.installEventFilter(self)
        cv.orientacao_escolhida.connect(self.ir_para_orientacao)
        cv.orbita_arrastada.connect(self._orbitar_pelo_cubo)
        self.cubo_vistas = cv
        cv.sincronizar_camera(self._cam.azimute, self._cam.elevacao)

    def _criar_botao_camadas(self) -> None:
        btn = QToolButton(self)
        btn.setObjectName("BotaoCamadas")
        btn.setFixedSize(28, 28)
        btn.setText(self.tr("Camadas"))
        btn.setToolTip(self.tr("Camadas"))
        btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
        btn.setIcon(_icone_camadas())
        btn.setIconSize(QSize(16, 16))
        btn.setFocusPolicy(Qt.NoFocus)
        btn.setCursor(Qt.ArrowCursor)
        btn.setStyleSheet(
            "QToolButton#BotaoCamadas { background-color: #FFFFFF; border: 1px solid #DCDCDC;"
            " border-radius: 6px; padding: 0px; }"
            "QToolButton#BotaoCamadas:hover { background-color: #F2F2F2; }"
        )
        if self._cena is not None:
            btn.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
            btn.setAttribute(Qt.WA_ShowWithoutActivating)
            btn.setAttribute(Qt.WA_TranslucentBackground)
        btn.hide()
        btn.clicked.connect(self.camadas_pedido)
        self.botao_camadas = btn

    def _criar_botao_corte(self) -> None:
        btn = QToolButton(self)
        btn.setObjectName("BotaoCorte")
        btn.setFixedSize(36, 26)
        btn.setText(self.tr("Corte"))
        btn.setToolTip(self.tr("Corte"))
        btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
        btn.setIcon(_icone_corte())
        btn.setIconSize(QSize(16, 16))
        btn.setFocusPolicy(Qt.NoFocus)
        btn.setCursor(Qt.ArrowCursor)
        btn.setCheckable(True)
        btn.setPopupMode(QToolButton.MenuButtonPopup)
        seta = (_PASTA_ICONES / "down.svg").as_posix()
        btn.setStyleSheet(
            "QToolButton#BotaoCorte { background-color: #FFFFFF; border: 1px solid #DCDCDC;"
            " border-radius: 6px; padding: 0px 14px 0px 4px; }"
            "QToolButton#BotaoCorte:hover { background-color: #F2F2F2; }"
            "QToolButton#BotaoCorte:checked { background-color: #E8F5FF; border-color: #0D99FF; }"
            "QToolButton#BotaoCorte::menu-button { border: none; background: transparent; width: 14px;"
            " subcontrol-position: right center; subcontrol-origin: padding; }"
            f"QToolButton#BotaoCorte::menu-arrow {{ image: url({seta}); width: 9px; height: 9px; }}"
        )
        menu = QMenu(btn)
        grupo = QActionGroup(menu)
        grupo.setExclusive(True)
        ac_caixa = QAction(self.tr("Caixa de corte"), menu)
        ac_caixa.setCheckable(True)
        ac_caixa.setChecked(True)
        grupo.addAction(ac_caixa)
        menu.addAction(ac_caixa)
        ac_plano = QAction(self.tr("Plano de corte (dois cliques)"), menu)
        ac_plano.setCheckable(True)
        grupo.addAction(ac_plano)
        menu.addAction(ac_plano)
        menu.addSeparator()
        ac_redefinir = QAction(self.tr("Redefinir"), menu)
        menu.addAction(ac_redefinir)
        ac_caixa.triggered.connect(lambda: self._selecionar_modo_corte("caixa"))
        ac_plano.triggered.connect(lambda: self._selecionar_modo_corte("plano"))
        ac_redefinir.triggered.connect(self.redefinir_corte)
        btn.setMenu(menu)
        if self._cena is not None:
            btn.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
            btn.setAttribute(Qt.WA_ShowWithoutActivating)
            btn.setAttribute(Qt.WA_TranslucentBackground)
        btn.hide()
        btn.clicked.connect(self._alternar_corte)
        self._ac_corte_caixa = ac_caixa
        self._ac_corte_plano = ac_plano
        self.botao_corte = btn

    def _posicionar_sobreposto(self, w: QWidget, pos: QPoint, visivel: bool, topo: QWidget) -> None:
        if not visivel:
            return w.hide()
        eh_janela = self._cena is not None and w.isWindow()
        fw = QGuiApplication.focusWindow() if eh_janela else None
        era_visivel = w.isVisible()
        w.move(self.mapToGlobal(pos) if eh_janela else pos)
        if eh_janela and not era_visivel and topo.windowHandle() is not None:
            w.winId()
            if w.windowHandle() is not None:
                w.windowHandle().setTransientParent(topo.windowHandle())
        w.show()
        if eh_janela and w.windowHandle() is not None and topo.windowHandle() is not None:
            w.windowHandle().setTransientParent(topo.windowHandle())
        if fw is not None and not era_visivel:
            wh = w.windowHandle()
            QTimer.singleShot(0, lambda: shiboken6.isValid(wh) and shiboken6.isValid(fw) and QGuiApplication.focusWindow() is wh and fw.requestActivate())
        if not eh_janela:
            w.raise_()

    def _aplicar_visibilidade_superficies(self) -> None:
        vis = not self._oculto_por_sobreposicao
        fw = QGuiApplication.focusWindow() if vis else None
        for s in self._superficies:
            if shiboken6.isValid(s) and s.isVisible() != vis:
                s.setVisible(vis)
        if fw is not None and shiboken6.isValid(fw) and QGuiApplication.focusWindow() is not fw:
            fw.requestActivate()

    def definir_oculto_por_sobreposicao(self, oculto: bool) -> None:
        self._oculto_por_sobreposicao = bool(oculto)
        self._aplicar_visibilidade_superficies()
        self._posicionar_cubo()

    def _posicionar_cubo(self) -> None:
        cv = self.cubo_vistas
        if not self._aberto or not shiboken6.isValid(cv):
            return
        topo = self.window()
        if self._cena is not None and self._obter_topo() is not topo and topo is not self:
            anterior = self._obter_topo()
            if anterior is not None and shiboken6.isValid(anterior):
                anterior.removeEventFilter(self)
            topo.installEventFilter(self)
            self._topo = weakref.ref(topo)
        visivel = self.isVisible() and topo.isVisible() and not topo.isMinimized() and not self._oculto_por_sobreposicao
        cabe = self.width() >= cv.width() and self.height() >= cv.height()
        m = self._MARGEM_CUBO
        x_cubo, y_cubo = max(0, self.width() - cv.width() - m), max(0, min(m, self.height() - cv.height()))
        self._posicionar_sobreposto(cv, QPoint(x_cubo, y_cubo), cabe and visivel, topo)
        btn = self.botao_camadas
        x_btn = x_cubo - m - btn.width() if shiboken6.isValid(btn) else x_cubo
        cabe_btn = cabe and x_btn >= 0 and self.height() >= (btn.height() if shiboken6.isValid(btn) else 0)
        if shiboken6.isValid(btn):
            y_btn = max(0, min(m, self.height() - btn.height()))
            self._posicionar_sobreposto(btn, QPoint(x_btn, y_btn), False, topo)  # C4a: Camadas agora fica na faixa de abas; este fica escondido
        bc = self.botao_corte
        if shiboken6.isValid(bc):
            x_bc = x_btn - m - bc.width()
            y_bc = max(0, min(m, self.height() - bc.height()))
            cabe_bc = cabe_btn and x_bc >= 0 and self.height() >= bc.height()
            self._posicionar_sobreposto(bc, QPoint(x_bc, y_bc), cabe_bc and visivel, topo)
        if hasattr(self, "_medicao_ctrl"):
            if self._oculto_por_sobreposicao:
                self._medicao_ctrl.esconder_flutuantes()
            else:
                self._medicao_ctrl.reposicionar_flutuantes()
            self._parede_ctrl.reposicionar()
            self._reposicionar_rotulos_eixos()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._posicionar_cubo()

    def moveEvent(self, ev):
        super().moveEvent(ev)
        self._posicionar_cubo()

    def showEvent(self, ev):
        super().showEvent(ev)
        if self._oculto_por_sobreposicao:
            self._aplicar_visibilidade_superficies()
        self._posicionar_cubo()
        # ao voltar da planta a projeção ainda não vale no showEvent (layout e superfície pendentes): refaz no laço seguinte
        QTimer.singleShot(0, lambda: shiboken6.isValid(self) and self._reposicionar_rotulos_eixos())

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self._posicionar_cubo()
        self._medicao_ctrl.esconder_flutuantes()

    def ir_para_orientacao(self, az: float, el: float) -> None:
        if self._aberto:
            self._navegou_na_carga = True
        self.transicionar_camera(dataclasses.replace(self._cam, azimute=az, elevacao=el))

    def _orbitar_pelo_cubo(self, dx: float, dy: float) -> None:
        if self._aberto:
            self._navegou_na_carga = True
        self.aplicar_camera(orbitar_em_pivo(self._cam, dx, dy, self.pivo_atual()))

    def _repassar_do_cubo(self, ev) -> bool:
        """Clique e roda onde o cubo é transparente vão à superfície 3D; menu de contexto é consumido."""
        tipo = ev.type()
        if tipo == QEvent.ContextMenu:
            p = ev.pos()
            return self.cubo_vistas.regiao_em(p.x(), p.y()) is None
        if tipo == QEvent.Wheel:
            p = ev.position()
            if self.cubo_vistas.regiao_em(p.x(), p.y()) is not None:
                return False
            s = self._superficies[0]
            g = ev.globalPosition()
            local = QPointF(s.mapFromGlobal(g.toPoint()))
            QApplication.sendEvent(
                s,
                QWheelEvent(
                    local, g, ev.pixelDelta(), ev.angleDelta(),
                    ev.buttons(), ev.modifiers(), ev.phase(), ev.inverted(),
                ),
            )
            return True
        if tipo not in self._MOUSE_CUBO:
            return False
        if tipo in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            p = ev.position()
            self._repasse = self.cubo_vistas.regiao_em(p.x(), p.y()) is None
        if not self._repasse:
            return False
        if tipo == QEvent.MouseButtonRelease:
            self._repasse = False
        s = self._superficies[0]
        g = ev.globalPosition()
        local = QPointF(s.mapFromGlobal(g.toPoint()))
        QApplication.sendEvent(s, QMouseEvent(tipo, local, g, ev.button(), ev.buttons(), ev.modifiers()))
        return True

    def eventFilter(self, obj, ev):
        if not shiboken6.isValid(self) or not shiboken6.isValid(obj):
            return False
        tipo = ev.type()
        if self.cubo_vistas is not None and obj is self.cubo_vistas:
            return self._aberto and not self._oculto_por_sobreposicao and self._repassar_do_cubo(ev)
        topo = self._obter_topo()
        if topo is not None and obj is topo:
            if tipo in self._EVENTOS_TOPO:
                self._posicionar_cubo()
            return False
        if not self._aberto or self._oculto_por_sobreposicao or tipo not in self._EVENTOS:
            return False
        if tipo == QEvent.MouseButtonPress:
            self._focar_superficie()
        if self._medicao_ctrl.processar_evento(ev) or self._parede_ctrl.processar_evento(ev):
            return True
        if self._processar_evento_alca(ev) or self._processar_evento_plano(ev):
            return True
        if tipo in (QEvent.KeyPress, QEvent.KeyRelease) and ev.key() in self._TECLAS_VOO and ev.isAutoRepeat():
            return True  # repetição automática não pode soltar a tecla presa
        self._em_acao_usuario += 1
        try:
            r = self.navegacao.processar_evento(ev, self.width(), self.height())
        finally:
            self._em_acao_usuario -= 1
        self._sincronizar_timer_voo()
        return bool(r)

    def _sincronizar_timer_voo(self) -> None:
        if self._aberto and self.navegacao.teclas_voo_ativas():
            if not self._timer_voo.isActive():
                self._t_voo = time.perf_counter()
                self._timer_voo.start()
        else:
            self._timer_voo.stop()

    def _passo_voo(self) -> None:
        if not self._aberto:
            return self._timer_voo.stop()
        agora = time.perf_counter()
        dt, self._t_voo = min(max(agora - self._t_voo, 0.0), 0.1), agora
        self._em_acao_usuario += 1
        try:
            self.navegacao.avancar_voo(dt)
        finally:
            self._em_acao_usuario -= 1
        self._sincronizar_timer_voo()

    def _aplicar_cursor(self, forma) -> None:
        if not self._aberto:
            return
        c = QCursor(Qt.CursorShape.ArrowCursor if forma is None else forma)
        for s in self._superficies:
            if shiboken6.isValid(s):
                s.setCursor(c)

    def _contexto_perdido(self):
        if self._aberto:
            self._alvo.contexto_perdido.emit()

    def motor_ativo(self) -> str:
        return "obimcore" if self._cena is not None else "qrhi"

    copia_sem_cache: str | None = None  # cópia temporária da sessão: a janela marca antes de abrir

    def abrir_ifc(self, caminho, resumo: str = "") -> None:
        if not self._aberto:
            return
        self._navegou_na_carga = False
        self._camera_salva_aplicada = False
        self._resumo = resumo
        opcoes = {"usar_cache": False} if str(caminho) == self.copia_sem_cache else {}
        self._adaptador.abrir(caminho, **opcoes)

    def cancelar_carga(self) -> bool:
        """Cancela a carga em curso e limpa caixas, ocultos e transparencias."""
        ok = self._adaptador.cancelar_carga()
        self._navegou_na_carga = False
        self._camera_salva_aplicada = False
        with self._caixas_lock:
            self._caixas.clear()
            self._caixas_desl = np.zeros(3, dtype=np.float64)
        self._guids_ocultos = ()
        self._guids_apagados = frozenset()
        self._transparencias = {}
        return ok

    def navegou_na_carga(self) -> bool:
        """True se a camera mudou por acao do usuario desde o ultimo abrir_ifc."""
        return bool(self._navegou_na_carga)

    def marcar_navegacao(self) -> None:
        """A câmera foi escolhida de propósito: a carga não a troca pela salva nem enquadra."""
        self._navegou_na_carga = True

    def definir_camera_salva_aplicada(self, aplicada: bool = True) -> None:
        self._camera_salva_aplicada = bool(aplicada)

    def carga_em_curso(self) -> bool:
        """True enquanto ha carregador ativo e o ResumoCarga ainda nao saiu."""
        return self._adaptador.em_curso()

    def resumo_texto(self) -> str:
        return self._resumo

    def _focar_superficie(self) -> None:
        if not self._aberto:
            return
        w = next((s for s in self._superficies if isinstance(s, QWidget) and shiboken6.isValid(s)), None)
        if w is not None:
            w.setFocus()

    def definir_ferramenta(self, nome: str) -> None:
        self._parede_ctrl.parar()
        self._medicao_ctrl.definir_ferramenta(nome)

    def iniciar_parede(self, sessao, historico, molde, *, cota, simbolo="m", encadear=True, topo_preso=False, fabrica=None, criar=None) -> bool:
        return self._parede_ctrl.iniciar(sessao, historico, molde, cota, simbolo, encadear, topo_preso, fabrica, criar)

    def parar_parede(self) -> None:
        self._parede_ctrl.parar()

    def parede_ativa(self) -> bool:
        return self._parede_ctrl.ativo()

    def parede_digitando(self) -> bool:
        return self._parede_ctrl.digitando()

    def encerrar_cadeia_parede(self) -> None:
        self._parede_ctrl.encerrar_cadeia()

    def parede_cartao(self) -> tuple[str, bool]:
        return self._parede_ctrl.cartao_info()

    def definir_modo_medicao(self, modo: str) -> None:
        self._medicao_ctrl.definir_modo(modo)

    def definir_unidade_comprimento(
        self, simbolo: str | None, metros_por_unidade: float | None, casas: int | None = None
    ) -> None:
        self._medicao_ctrl.definir_unidade(simbolo, metros_por_unidade, casas)

    def _sincronizar_mouse_tracking(self) -> None:
        ativo = (
            self.navegacao.em_voo()
            or self._medicao_ctrl.precisa_rastreio_mouse()
            or self._parede_ctrl.ativo()
            or (self._corte_ativo and (self._corte_modo == "caixa" or self._corte_plano is None))
        )
        for s in self._superficies:
            if isinstance(s, QWidget) and shiboken6.isValid(s):
                s.setMouseTracking(bool(ativo))

    def _focar_no_voo(self, ativo):
        # sem foco as teclas do voo vao para a janela e nunca chegam ao painel
        self._sincronizar_mouse_tracking()
        if ativo and self._aberto:
            if self._corte_arrasto is not None or self._corte_alca_hover is not None:
                estava_arrastando = self._corte_arrasto is not None
                self._limpar_interacao_corte()
                self._atualizar_linhas_corte()
                if estava_arrastando and not self._corte_bloqueado:
                    self.corte_mudou.emit()
                    self._persistir_corte()
            for s in self._superficies:
                if isinstance(s, QWidget) and shiboken6.isValid(s):
                    s.setFocus()

    def _motor(self):
        return self._cena if self._cena is not None else self._cubo

    def adicionar_lote(self, lote) -> None:
        self._motor().adicionar_lote(lote)
        self._medicao_ctrl.invalidar_lote(lote)
        if not self._caixas and (d := getattr(lote, "deslocamento", None)) is not None:  # 1º lote da carga
            self._eixos_desl = np.array(d, float)
            self._atualizar_linhas()
        with self._caixas_lock:
            if not self._caixas and (d := getattr(lote, "deslocamento", None)) is not None:
                self._caixas_desl = np.array(d, dtype=np.float64)
            for o in lote.objetos:
                g = bytes(o["guid"]).rstrip(b"\0").decode("ascii")
                mn, mx = np.array(o["caixa_min"], float), np.array(o["caixa_max"], float)
                if g in self._caixas:  # peca em varios lotes: une as caixas
                    mn, mx = np.minimum(mn, self._caixas[g][0]), np.maximum(mx, self._caixas[g][1])
                self._caixas[g] = (mn, mx)
        if self._guids_ocultos or self._guids_apagados:
            self._aplicar_ocultos()
        if self._transparencias:
            self._aplicar_transparencias()
        self.pecas_mudaram.emit(lote, ())

    def geometria_peca(self, guid, max_triangulos):
        """(verts, tris) da peca no espaco local da cena, ou None; so na thread da tela."""
        return None if self._cena is None else self._cena.geometria(guid, max_triangulos)

    def caixas_mundo(self, *, excluir=()) -> dict[str, tuple[float, float, float, float, float, float]]:
        """Snapshot thread-safe das caixas 3D em metros do mundo {guid: (xmin, ymin, zmin, xmax, ymax, zmax)}."""
        with self._caixas_lock:
            d = self._caixas_desl.copy()
            itens = list(self._caixas.items())
        if d.shape != (3,) or not np.all(np.isfinite(d)):
            return {}
        fora = set(excluir)
        saida: dict[str, tuple[float, float, float, float, float, float]] = {}
        for gid, (mn, mx) in itens:
            if gid in fora:
                continue
            mn64 = np.asarray(mn, dtype=np.float64)
            mx64 = np.asarray(mx, dtype=np.float64)
            if mn64.shape != (3,) or mx64.shape != (3,):
                continue
            if not (np.all(np.isfinite(mn64)) and np.all(np.isfinite(mx64))):
                continue
            if np.any(mn64 > mx64):
                continue
            if float(max(np.max(np.abs(mn64)), np.max(np.abs(mx64)))) > LIMITE_LOCAL_CAIXA_M:
                continue
            lo = mn64 + d
            hi = mx64 + d
            if not (np.all(np.isfinite(lo)) and np.all(np.isfinite(hi))) or np.any(lo > hi):
                continue
            saida[gid] = (
                float(lo[0]),
                float(lo[1]),
                float(lo[2]),
                float(hi[0]),
                float(hi[1]),
                float(hi[2]),
            )
        return saida

    def atualizar_pecas(self, lote, remover) -> None:
        """Troca peças na cena (F2-S04-C6b): `remover` sai, `lote` entra; caixas, seleção e ocultos seguem a cena."""
        self._cena.atualizar(lote, list(remover))
        novos = set()
        if lote is not None:
            self._medicao_ctrl.invalidar_lote(lote)
        with self._caixas_lock:
            for g in remover:
                self._caixas.pop(g, None)
            if lote is not None:
                if not self._caixas and (d := getattr(lote, "deslocamento", None)) is not None:
                    self._caixas_desl = np.array(d, dtype=np.float64)
                for o in lote.objetos:
                    g = bytes(o["guid"]).rstrip(b"\0").decode("ascii")
                    mn, mx = np.array(o["caixa_min"], float), np.array(o["caixa_max"], float)
                    if g in novos:
                        mn, mx = np.minimum(mn, self._caixas[g][0]), np.maximum(mx, self._caixas[g][1])
                    novos.add(g)
                    self._caixas[g] = (mn, mx)
        sel = tuple(g for g in self._guids_sel if g in self._caixas)
        if sel != self._guids_sel:
            self._definir_sel(sel)
        self._destacar_nativo(self._guids_sel)  # a cena perde o destaque e o oculto da peça que volta
        self._aplicar_ocultos()
        self._aplicar_transparencias()
        self.pecas_mudaram.emit(lote, tuple(remover))

    def limpar(self) -> None:
        self._motor().limpar()
        self._parede_ctrl.parar()
        self._medicao_ctrl.limpar()
        with self._caixas_lock:
            self._caixas.clear()
            self._caixas_desl = np.zeros(3, dtype=np.float64)
        self._eixos_desl = np.zeros(3)
        self._guids_ocultos = ()
        self._guids_apagados = frozenset()
        self.escondidos_mudaram.emit()
        self._transparencias = {}
        estava_aguardando = self._aguardando_pontos_plano()
        mudou = (
            self._corte_ativo
            or self._corte_modo != "caixa"
            or self._corte_caixa is not None
            or self._corte_plano is not None
        )
        self._corte_ativo = False
        self._corte_modo = "caixa"
        self._corte_caixa = None
        self._corte_plano = None
        self._ultimo_estado_corte = None
        self._limpar_interacao_corte()
        self._aplicar_corte()
        if estava_aguardando:
            self.aviso_estado.emit("", 0)
        if mudou:
            self.corte_mudou.emit()
        self._definir_sel(())
        self.cena_limpa.emit()

    def enquadrar(self) -> None:
        if self._camera_salva_aplicada or self._navegou_na_carga:
            return
        if self._adaptador._timer.isActive():
            self.enquadrar_tudo(lambda: True, duracao_ms=0, _automatico=True)
        else:
            self.enquadrar_tudo(duracao_ms=0, _automatico=True)  # nunca Cena.enquadrar(): ignoraria os elementos distantes

    # --- câmera (espaço local do lote) ---
    def estado_camera(self) -> EstadoCamera:
        return dataclasses.replace(self._cam, proporcao=self.width() / max(self.height(), 1))

    def aplicar_camera(self, cam) -> None:
        if not self._aberto:
            return
        if self._em_acao_usuario > 0:
            self._navegou_na_carga = True
        self._timer_cam.stop()
        self._transicao = None
        self._cam = cam = dataclasses.replace(cam, alvo=tuple(float(v) for v in cam.alvo))
        self._sincronizar_cubo()
        if self._cena is not None:
            self._cena.definir_camera(cam.alvo, cam.distancia, cam.azimute, cam.elevacao)
            self._medicao_ctrl.notificar_camera_mudou()
            self._reposicionar_rotulos_eixos()
        else:
            c = self._cubo.camera
            c.alvo, c.distancia, c.azimute, c.elevacao = np.array(cam.alvo), cam.distancia, cam.azimute, cam.elevacao
            self._cubo.update()

    def _sincronizar_cubo(self) -> None:
        cv = self.cubo_vistas
        if shiboken6.isValid(cv):
            cv.sincronizar_camera(self._cam.azimute, self._cam.elevacao)

    def transicionar_camera(self, destino, duracao_ms: int = 150) -> None:
        if not self._aberto:
            return
        if duracao_ms <= 0:
            return self.aplicar_camera(destino)
        origem = self._cam
        destino = dataclasses.replace(destino, fov=origem.fov, proporcao=origem.proporcao)
        self.aplicar_camera(origem)  # cancela a transição em curso
        self._transicao = (origem, destino, time.perf_counter(), duracao_ms / 1000.0)
        self._timer_cam.start()

    def _passo_transicao(self) -> None:
        if not self._aberto or self._transicao is None:
            return self._timer_cam.stop()
        origem, destino, t0, dur = self._transicao
        t = (time.perf_counter() - t0) / dur
        if t >= 1.0:
            return self.aplicar_camera(destino)  # para o timer
        self._cam = interpolar_camera(origem, destino, t)
        self._sincronizar_cubo()
        if self._cena is not None:
            self._cena.definir_camera(self._cam.alvo, self._cam.distancia, self._cam.azimute, self._cam.elevacao)
            self._medicao_ctrl.notificar_camera_mudou()
            self._reposicionar_rotulos_eixos()
        else:
            c = self._cubo.camera
            c.alvo, c.distancia, c.azimute, c.elevacao = (np.array(self._cam.alvo), self._cam.distancia,
                                                         self._cam.azimute, self._cam.elevacao)
            self._cubo.update()

    # --- seleção e pivô ---
    def _superficie_principal(self) -> QWidget:
        return self._superficies[0] if self._superficies and isinstance(self._superficies[0], QWidget) else self

    def _pick_em(self, x: float, y: float):
        r = self._pick_cena(x, y)
        return None if r in self._guids_apagados else r

    def _pick_cena(self, x: float, y: float):
        s = self._superficie_principal()
        w, h = s.width(), s.height()
        if not (math.isfinite(x) and math.isfinite(y) and w > 0 and h > 0 and 0.0 <= x < w and 0.0 <= y < h):
            return None
        if self._cena is not None:
            try:
                return self._cena.selecionar(x, y)
            except ValueError:  # fora da área ou antes do 1º quadro
                return None
        r = self._cubo.pick_objeto(x, y)  # pick por caixas com deslocamento zerado
        return None if r is None else r[1]

    def _ao_pedir_menu(self, x: float, y: float) -> None:
        if not self._aberto:
            return
        r = self._pick_em(x, y)
        if r is None:
            guids = ()
        elif r in self._guids_sel:
            guids = self._guids_sel
        else:
            guids = (r,)
        pos_global = self._superficie_principal().mapToGlobal(QPoint(int(round(x)), int(round(y))))
        self.menu_contexto_pedido.emit(guids, pos_global)

    def selecionar_em(self, x: float, y: float, *, somar: bool = False):
        if self._aguardando_pontos_plano():
            self._registrar_ponto_plano(x, y)
            return True
        r = self._pick_em(x, y)
        if r in self._guids_apagados:  # defesa: o pick pode ser trocado/atrasado
            r = None
        if r is None:
            if not somar:
                self._definir_sel(())
        elif not somar:
            self._definir_sel((r,))
        elif r in self._guids_sel:
            self._definir_sel(tuple(g for g in self._guids_sel if g != r))
        else:
            self._definir_sel(self._guids_sel + (r,))
        return r

    def _definir_sel(self, novos: tuple) -> None:
        if novos != self._guids_sel:
            self._guids_sel = novos
            self.selecao_mudou.emit(novos)

    def _destacar_nativo(self, guids: tuple) -> None:
        if not hasattr(self._cena, "definir_selecao"):
            return
        try:
            self._cena.definir_selecao(list(guids))
        except ValueError as exc:  # peça que saiu da cena: sem destaque, sem derrubar o clique
            registro.log.warning("destaque nativo recusado: %s", exc)

    def limpar_selecao(self) -> None:
        self._definir_sel(())

    def definir_selecao(self, guids) -> None:
        """Define a selecao vinda da arvore, ignorando GUIDs sem desenho no 3D."""
        if not guids:
            self._definir_sel(())
            return
        validos = tuple(dict.fromkeys(g for g in guids if g in self._caixas and g not in self._guids_apagados))
        if not validos:
            self.aviso_estado.emit(self.tr("Sem desenho no 3D"), 4000)
            return
        self._definir_sel(validos)

    def _aplicar_ocultos(self) -> None:
        if self._cena is None or not hasattr(self._cena, "definir_ocultos"):
            return
        visiveis_ocultar = [g for g in dict.fromkeys((*self._guids_ocultos, *sorted(self._guids_apagados))) if g in self._caixas]
        try:
            self._cena.definir_ocultos(visiveis_ocultar)
        except ValueError as exc:
            registro.log.warning("ocultos recusados: %s", exc)

    def escondidos(self) -> frozenset:
        return frozenset(self._guids_ocultos) | self._guids_apagados

    def guids_apagados(self) -> tuple:
        return tuple(sorted(self._guids_apagados))

    def definir_apagados(self, guids) -> None:
        """Peças apagadas no modelo: somem do 3D sem reler o arquivo; entram na união com os ocultos."""
        novos = frozenset(guids)
        if novos == self._guids_apagados:
            return
        self._guids_apagados = novos
        self._aplicar_ocultos()
        self.escondidos_mudaram.emit()
        if novos & set(self._guids_sel):
            self._definir_sel(tuple(g for g in self._guids_sel if g not in novos))

    def definir_ocultos(self, guids) -> None:
        """Define o conjunto de GUIDs ocultos na cena 3D."""
        self._guids_ocultos = tuple(dict.fromkeys(guids))
        self._aplicar_ocultos()
        self.escondidos_mudaram.emit()

    def _aplicar_transparencias(self) -> None:
        if self._cena is None or not hasattr(self._cena, "definir_transparencias"):
            return
        visiveis = {g: a for g, a in self._transparencias.items() if g in self._caixas}
        try:
            self._cena.definir_transparencias(visiveis)
        except ValueError as exc:
            registro.log.warning("transparencias recusadas: %s", exc)

    def definir_transparencias(self, itens) -> None:
        """Define o mapa de transparencias (guid -> alfa) na cena 3D."""
        self._transparencias = dict(itens)
        self._aplicar_transparencias()

    # --- corte 3D ---
    def _alternar_corte(self) -> None:
        if self._corte_ativo:
            self.desligar_corte()
        else:
            self.ligar_corte()

    def _selecionar_modo_corte(self, modo: str) -> None:
        if self._corte_bloqueado:
            self._avisar_corte_bloqueado()
            return
        if self._corte_ativo:
            self.ligar_corte(modo)
        elif self._corte_modo != modo:
            self._corte_modo = modo
            self._aplicar_corte()
            self.corte_mudou.emit()
            self._persistir_corte()

    def _planos_corte_atuais(self) -> list:
        if not self._corte_ativo:
            return []
        if self._corte_modo == "caixa":
            return [] if self._corte_caixa is None else corte_3d.planos_da_caixa(*self._corte_caixa)
        return [] if self._corte_plano is None else [self._corte_plano]

    def _alca_ativa_corte(self) -> int | None:
        if self._corte_arrasto is not None:
            return self._corte_arrasto[0]
        return self._corte_alca_hover

    def _limpar_interacao_corte(self) -> None:
        tinha = self._corte_arrasto is not None or self._corte_alca_hover is not None
        self._corte_arrasto = None
        self._corte_alca_hover = None
        self._corte_plano_p1 = None
        self._corte_plano_previa = None
        if tinha:
            self._aplicar_cursor(None)

    def _aguardando_pontos_plano(self) -> bool:
        return self._corte_ativo and self._corte_modo == "plano" and self._corte_plano is None

    def _avisar_passo_plano(self) -> None:
        msg = (
            self.tr("Clique o primeiro ponto da linha de corte")
            if self._corte_plano_p1 is None
            else self.tr("Clique o segundo ponto")
        )
        self.aviso_estado.emit(msg, 0)

    def _ponto_em_pos(self, x: float, y: float):
        if self._cena is None or not hasattr(self._cena, "raio"):
            return None
        try:
            raio = self._cena.raio(float(x), float(y))
        except ValueError:
            return None
        ponto_modelo = None
        if hasattr(self._cena, "ponto_em"):
            try:
                ponto_modelo = self._cena.ponto_em(float(x), float(y))
            except ValueError:
                ponto_modelo = None
        caixa = self._caixa_total()
        z_ref = 0.0 if caixa is None else float(caixa[0][2])
        return corte_3d.ponto_do_clique(raio, ponto_modelo, z_ref)

    def _registrar_ponto_plano(self, x: float, y: float) -> None:
        if self._corte_bloqueado:
            self._avisar_corte_bloqueado()
            return
        ponto = self._ponto_em_pos(x, y)
        if ponto is None:
            self.aviso_estado.emit(self.tr("Ponto fora do modelo ou raio horizontal."), 3000)
            return
        if self._corte_plano_p1 is None:
            self._corte_plano_p1 = ponto
            self._corte_plano_previa = None
            self._atualizar_linhas_corte()
            self._avisar_passo_plano()
            return
        cam_pos = tuple(float(v) for v in self.estado_camera().posicao)
        plano = corte_3d.plano_de_dois_pontos(self._corte_plano_p1, ponto, cam_pos)
        if plano is None:
            self.aviso_estado.emit(self.tr("Pontos muito proximos para definir o plano."), 3000)
            return
        self._corte_plano = plano
        self._corte_plano_p1 = None
        self._corte_plano_previa = None
        self._aplicar_corte()
        self.aviso_estado.emit("", 0)
        self.corte_mudou.emit()
        self._persistir_corte()

    def _processar_evento_plano(self, ev) -> bool:
        if not (self._aguardando_pontos_plano() and self._cena is not None):
            return False
        tipo = ev.type()
        if tipo == QEvent.MouseButtonDblClick:
            return True
        if tipo == QEvent.KeyPress and ev.key() == Qt.Key_Escape:
            if self._corte_plano_p1 is None:
                return False
            self._corte_plano_p1 = None
            self._corte_plano_previa = None
            self._atualizar_linhas_corte()
            self._avisar_passo_plano()
            return True
        if tipo == QEvent.MouseMove and ev.buttons() == Qt.NoButton and self._corte_plano_p1 is not None:
            pos = ev.position()
            ponto = self._ponto_em_pos(pos.x(), pos.y())
            if ponto != self._corte_plano_previa:
                self._corte_plano_previa = ponto
                self._atualizar_linhas_corte()
            return False
        if tipo == QEvent.FocusOut and self._corte_plano_previa is not None:
            self._corte_plano_previa = None
            self._atualizar_linhas_corte()
        return False

    def _traco_plano_corte(self):
        nx, ny, _nz, d = self._corte_plano
        caixa = self._caixa_total()
        if caixa is None:
            return np.zeros((0, 2, 3), dtype=float), np.zeros((0, 3), dtype=float)
        mn, mx = caixa
        norma = math.hypot(nx, ny)
        if norma < 1e-9:
            return np.zeros((0, 2, 3), dtype=float), np.zeros((0, 3), dtype=float)
        nx_u, ny_u, d_u = float(nx) / norma, float(ny) / norma, float(d) / norma
        tx, ty = -ny_u, nx_u
        cx = 0.5 * (float(mn[0]) + float(mx[0]))
        cy = 0.5 * (float(mn[1]) + float(mx[1]))
        dist = nx_u * cx + ny_u * cy + d_u
        px, py = cx - dist * nx_u, cy - dist * ny_u
        projs = [
            (x - px) * tx + (y - py) * ty
            for x in (float(mn[0]), float(mx[0]))
            for y in (float(mn[1]), float(mx[1]))
        ]
        s_min, s_max = min(projs), max(projs)
        if s_max - s_min < 0.01:
            s_min -= 0.5
            s_max += 0.5
        z0, z1 = float(mn[2]), float(mx[2])
        c0 = (px + s_min * tx, py + s_min * ty, z0)
        c1 = (px + s_max * tx, py + s_max * ty, z0)
        c2 = (px + s_max * tx, py + s_max * ty, z1)
        c3 = (px + s_min * tx, py + s_min * ty, z1)
        seg = np.array([[c0, c1], [c1, c2], [c2, c3], [c3, c0]], dtype=float)
        cor = np.tile(np.array([0.95, 0.65, 0.15], dtype=float), (4, 1))
        return seg, cor

    def _raio_em(self, ev):
        pos = ev.position()
        try:
            return self._cena.raio(float(pos.x()), float(pos.y()))
        except ValueError:
            return None

    def _alca_no_ponto(self, ev):
        raio = self._raio_em(ev)
        if raio is None or self._corte_caixa is None:
            return None, None
        return corte_3d.alca_em(raio, *self._corte_caixa), raio

    @staticmethod
    def _raio_quase_paralelo(face: int, raio) -> bool:
        eixo = face // 2
        d = raio[1]
        norma = math.sqrt(float(d[0]) ** 2 + float(d[1]) ** 2 + float(d[2]) ** 2)
        return norma < 1e-12 or abs(float(d[eixo])) / norma > 0.98

    def _encerrar_arrasto_alca(self, ev) -> None:
        if self._corte_bloqueado:
            self._corte_arrasto = None
            self._corte_alca_hover = None
            self._aplicar_cursor(None)
            self._atualizar_linhas_corte()
            self._avisar_corte_bloqueado()
            return
        self._corte_arrasto = None
        face, _ = self._alca_no_ponto(ev)
        self._corte_alca_hover = face
        self._aplicar_cursor(Qt.CursorShape.OpenHandCursor if face is not None else None)
        self._atualizar_linhas_corte()
        self.corte_mudou.emit()
        self._persistir_corte()

    def _processar_evento_alca(self, ev) -> bool:
        if not (
            self._corte_ativo
            and self._corte_modo == "caixa"
            and self._corte_caixa is not None
            and self._cena is not None
            and hasattr(self._cena, "raio")
        ):
            return False
        if self.navegacao.em_voo():
            return False
        tipo = ev.type()
        if tipo == QEvent.FocusOut:
            if self._corte_arrasto is not None or self._corte_alca_hover is not None:
                estava_arrastando = self._corte_arrasto is not None
                self._limpar_interacao_corte()
                self._atualizar_linhas_corte()
                if estava_arrastando and not self._corte_bloqueado:
                    self.corte_mudou.emit()
                    self._persistir_corte()
            return False
        if tipo == QEvent.Leave:
            if self._corte_arrasto is None and self._corte_alca_hover is not None:
                self._corte_alca_hover = None
                self._aplicar_cursor(None)
                self._atualizar_linhas_corte()
            return False
        if tipo in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            if self._corte_arrasto is not None:
                return True
            if ev.button() != Qt.LeftButton:
                return False
            face, raio = self._alca_no_ponto(ev)
            if face is None:
                return False
            if self._corte_bloqueado:
                self._avisar_corte_bloqueado()
                return True
            self._corte_arrasto = (face, raio, self._corte_caixa)
            self._corte_alca_hover = face
            self._aplicar_cursor(Qt.CursorShape.ClosedHandCursor)
            self._atualizar_linhas_corte()
            return True
        if tipo == QEvent.MouseMove:
            if self._corte_arrasto is not None:
                if not (ev.buttons() & Qt.LeftButton):
                    self._encerrar_arrasto_alca(ev)
                    return True
                face, raio_inicio, caixa_inicio = self._corte_arrasto
                raio_atual = self._raio_em(ev)
                if raio_atual is not None and not self._raio_quase_paralelo(face, raio_atual):
                    caixa_total = self._caixa_total()
                    limites = corte_3d.caixa_inicial(*caixa_total) if caixa_total is not None else caixa_inicio
                    self._corte_caixa = corte_3d.arrastar(face, *caixa_inicio, raio_inicio, raio_atual, limites)
                    self._aplicar_corte()
                return True
            if ev.buttons() == Qt.NoButton:
                face, _ = self._alca_no_ponto(ev)
                if face != self._corte_alca_hover:
                    self._corte_alca_hover = face
                    self._atualizar_linhas_corte()
                    self._aplicar_cursor(Qt.CursorShape.OpenHandCursor if face is not None else None)
                return face is not None
            return False
        if tipo == QEvent.MouseButtonRelease and self._corte_arrasto is not None:
            if ev.button() == Qt.LeftButton:
                self._encerrar_arrasto_alca(ev)
            return True
        return False

    def _linhas_corte(self) -> tuple[np.ndarray, np.ndarray]:
        if self._corte_ativo and self._corte_modo == "caixa" and self._corte_caixa is not None:
            return corte_3d.contorno_e_alcas(*self._corte_caixa, alca_ativa=self._alca_ativa_corte())
        if self._corte_ativo and self._corte_modo == "plano":
            if self._corte_plano is not None:
                return self._traco_plano_corte()
            if self._corte_plano_p1 is not None and self._corte_plano_previa is not None:
                seg = np.array([[self._corte_plano_p1, self._corte_plano_previa]], dtype=float)
                cor = np.array([[1.0, 0.85, 0.2]], dtype=float)
                return seg, cor
        return np.zeros((0, 2, 3), dtype=float), np.zeros((0, 3), dtype=float)

    def _atualizar_linhas(self) -> None:
        if self._cena is None or not hasattr(self._cena, "definir_linhas"):
            return
        seg, cor = self._linhas_corte()
        if self._medicao_ctrl.ativo():
            seg_m, cor_m = self._medicao_ctrl.linhas()
            if len(seg_m) > 0:
                if len(seg) > 0:
                    seg = np.vstack((seg, seg_m))
                    cor = np.vstack((cor, cor_m))
                else:
                    seg, cor = seg_m, cor_m
        seg_s, cor_s = self._linhas_seta()
        if len(seg_s) > 0:
            seg, cor = np.vstack((seg, seg_s)), np.vstack((cor, cor_s))
        seg_p, cor_p = self._parede_ctrl.linhas()
        if len(seg_p) > 0:
            seg, cor = np.vstack((seg, seg_p)), np.vstack((cor, cor_p))
        seg_e, cor_e = self._linhas_eixos()
        if len(seg_e) > 0:
            seg, cor = np.vstack((seg, seg_e)), np.vstack((cor, cor_e))
        self._cena.definir_linhas(seg, cor)

    _COR_EIXOS = (0.93, 0.31, 0.62)

    def definir_seta_parede(self, par) -> None:
        self._seta_par = par
        self._atualizar_linhas()

    def _linhas_seta(self):
        par = self._seta_par
        vazio = (np.empty((0, 2, 3)), np.empty((0, 3)))
        if par is None:
            return vazio
        a, b = (np.array(q, float) - self._eixos_desl for q in par)
        L = float(np.linalg.norm(b - a))
        if L < 1e-9:
            return vazio
        u = (b - a) / L
        n, c, k = np.array((-u[1], u[0], 0.0)), (a + b) / 2, min(0.3, L / 4)
        seg = np.array([(a, b), (c, c - u * k + n * k / 2), (c, c - u * k - n * k / 2)], float)
        return seg, np.tile(COR_SETA_SELECAO, (3, 1))

    def definir_eixos(self, segmentos, cotas_niveis=None) -> None:
        """Eixos da grade (nome, a, b) em metros no mundo; None ou [] limpa. Rótulo só no nível mais baixo."""
        self._eixos = [(n, tuple(a), tuple(b)) for n, a, b in segmentos or ()]
        zmin = min((a[2] for _, a, _b in self._eixos), default=0.0)
        vistos = {}
        for n, a, _b in self._eixos:
            if abs(a[2] - zmin) < 1e-6:
                vistos.setdefault(n, tuple(float(v) for v in a))
        self._eixos_rot = list(vistos.items())
        self._atualizar_linhas()
        self._reposicionar_rotulos_eixos()

    def definir_eixos_visiveis(self, visivel: bool) -> None:
        self._eixos_vis = bool(visivel)
        self._atualizar_linhas()
        self._reposicionar_rotulos_eixos()

    def rotulos_eixos(self) -> list:
        return list(self._eixos_rot) if self._eixos_vis else []

    def _linhas_eixos(self) -> tuple[np.ndarray, np.ndarray]:
        """Tracejado em cache: só regera quando eixos, deslocamento ou visibilidade mudam."""
        chave = (id(self._eixos), self._eixos_vis, self._eixos_desl.tobytes())
        c = self.__dict__.get("_traco_cache")
        if c is None or c[0] != chave:
            c = self.__dict__["_traco_cache"] = (chave, self._gerar_tracejado_eixos())
        return c[1]

    def _gerar_tracejado_eixos(self) -> tuple[np.ndarray, np.ndarray]:
        """Eixos tracejados (traço 0,50 m, vão 0,25 m), já sem o deslocamento da cena."""
        pedacos = []
        if self._eixos_vis:
            for _n, a, b in self._eixos:
                a, b = np.array(a, float) - self._eixos_desl, np.array(b, float) - self._eixos_desl
                comp = float(np.linalg.norm(b - a))
                if comp < 1e-9:
                    continue
                ini = np.arange(0.0, comp, 0.75)
                fim = np.minimum(ini + 0.5, comp)
                u = (b - a) / comp
                pedacos.append(np.stack((a + ini[:, None] * u, a + fim[:, None] * u), axis=1))
        if not pedacos:
            return np.zeros((0, 2, 3)), np.zeros((0, 3))
        seg = np.concatenate(pedacos)
        return seg, np.tile(self._COR_EIXOS, (len(seg), 1))

    def _reposicionar_rotulos_eixos(self) -> None:
        """Rótulos flutuantes (um QLabel por eixo) na ponta inicial; somem sem tela, cena ou grade visível."""
        pool = self.__dict__.setdefault("_rotulos_w", [])
        rot = self.rotulos_eixos() if self._aberto and not self._oculto_por_sobreposicao and hasattr(self._cena, "projetar") and self._superficies and self.isVisible() else []
        pts = np.array([np.subtract(p, self._eixos_desl) for _, p in rot], float).reshape(-1, 3)
        proj = np.asarray(self._cena.projetar(pts), float) if len(pts) else np.zeros((0, 2))
        while len(pool) < len(rot):
            pool.append(_criar_flutuante(self, self.font(), "1px 4px"))
        ocupados = []  # retângulos já usados: rótulo que sobrepõe outro some (zoom out empilhava tudo num ponto)
        for i, w in enumerate(pool):
            if i < len(rot) and np.isfinite(proj[i, :2]).all():
                if not self._superficies[0].rect().contains(round(float(proj[i, 0])), round(float(proj[i, 1]))):
                    w.hide()
                    continue
                w.setText(rot[i][0])
                w.adjustSize()
                g = self._superficies[0].mapToGlobal(QPoint(round(float(proj[i, 0])), round(float(proj[i, 1]))))
                w.move(g - QPoint(w.width() // 2, w.height() // 2))
                if any(w.geometry().intersects(r) for r in ocupados):
                    w.hide()
                    continue
                ocupados.append(w.geometry())
                w.show()
            else:
                w.hide()

    def _atualizar_linhas_corte(self) -> None:
        self._atualizar_linhas()

    def _aplicar_corte(self) -> None:
        if shiboken6.isValid(self.botao_corte):
            self.botao_corte.setChecked(self._corte_ativo)
            self._ac_corte_caixa.setChecked(self._corte_modo == "caixa")
            self._ac_corte_plano.setChecked(self._corte_modo == "plano")
        self._sincronizar_mouse_tracking()
        if self._cena is None:
            return
        planos = self._planos_corte_atuais()
        if hasattr(self._cena, "definir_corte"):
            self._cena.definir_corte(planos)
        self._atualizar_linhas_corte()

    def ligar_corte(self, modo: str | None = None) -> None:
        """Liga o corte 3D no modo informado (``'caixa'`` ou ``'plano'``) ou no modo atual."""
        estava_aguardando = self._aguardando_pontos_plano()
        if modo is not None:
            if modo not in ("caixa", "plano"):
                raise ValueError(f"Modo de corte invalido: {modo!r}")
            if modo != self._corte_modo:
                self._limpar_interacao_corte()
            self._corte_modo = modo
        self._corte_ativo = True
        if self._corte_modo == "caixa" and self._corte_caixa is None:
            caixa = self._caixa_total()
            if caixa is not None:
                self._corte_caixa = corte_3d.caixa_inicial(*caixa)
        if self._cena is None:
            self.aviso_estado.emit(self.tr("O corte 3D precisa do desenho acelerado."), 4000)
        self._aplicar_corte()
        self.corte_mudou.emit()
        self._persistir_corte()
        if self._cena is not None and self._aguardando_pontos_plano():
            self._avisar_passo_plano()
        elif estava_aguardando and not self._aguardando_pontos_plano():
            self.aviso_estado.emit("", 0)

    def desligar_corte(self) -> None:
        """Desliga o corte 3D mantendo o estado na memoria da sessao."""
        estava_aguardando = self._aguardando_pontos_plano()
        self._corte_ativo = False
        self._limpar_interacao_corte()
        self._aplicar_corte()
        if estava_aguardando:
            self.aviso_estado.emit("", 0)
        self.corte_mudou.emit()
        self._persistir_corte()

    def redefinir_corte(self) -> None:
        """Redefine a caixa para a caixa inicial do modelo ou limpa o plano de corte."""
        if self._corte_bloqueado:
            self._avisar_corte_bloqueado()
            return
        self._limpar_interacao_corte()
        if self._corte_modo == "caixa":
            caixa = self._caixa_total()
            self._corte_caixa = None if caixa is None else corte_3d.caixa_inicial(*caixa)
        else:
            self._corte_plano = None
        self._aplicar_corte()
        self.corte_mudou.emit()
        self._persistir_corte()
        if self._cena is not None and self._aguardando_pontos_plano():
            self._avisar_passo_plano()

    def _avisar_corte_bloqueado(self) -> None:
        self.aviso_estado.emit(self.tr("Aguarde terminar de abrir."), 4000)

    def definir_edicao_corte_bloqueada(self, bloqueado: bool) -> None:
        """Bloqueia ou libera edicoes do corte 3D (menu, alcas e dois cliques)."""
        self._corte_bloqueado = bool(bloqueado)
        if shiboken6.isValid(self.botao_corte):
            menu = self.botao_corte.menu()
            if menu is not None:
                for ac in menu.actions():
                    ac.setEnabled(not self._corte_bloqueado)

    def vincular_corte(self, sessao, historico, lateral, *, avisar=None) -> None:
        """Liga o corte 3D ao projeto real (SessaoModelo, Historico, Lateral)."""
        self._corte_sessao = sessao
        self._corte_historico = historico
        self._corte_lateral = lateral
        self._corte_avisar = avisar
        if sessao is None or historico is None or lateral is None:
            self._ultimo_estado_corte = None
        elif self._ultimo_estado_corte != self.estado_corte_completo():
            self._ultimo_estado_corte = None

    def _persistir_corte(self) -> None:
        if self._corte_sessao is None or self._corte_historico is None or self._corte_lateral is None:
            return
        estado = self.estado_corte_completo()
        incompleto = (
            (estado["modo"] == "caixa" and estado["caixa"] is None)
            or (estado["modo"] == "plano" and estado["plano"] is None)
        )
        try:
            with self._corte_sessao.escrever(espera=0.2) as esc:
                atual = self._corte_lateral.obter("corte", "atual")
                if incompleto:
                    if atual is None or estado["ativo"] or atual.get("ativo") == estado["ativo"]:
                        return
                    estado = {**atual, "ativo": estado["ativo"]}
                if atual == estado:
                    self._ultimo_estado_corte = estado
                    return
                with self._corte_historico.transacao(esc, desfazivel=False) as t:
                    if atual is None:
                        t.lado.criar("corte", "atual", estado)
                    else:
                        t.lado.alterar("corte", "atual", estado)
                self._ultimo_estado_corte = estado
        except ModeloOcupado:
            self.restaurar_corte(self._ultimo_estado_corte)
            self.aviso_estado.emit("Modelo ocupado, tente novamente", 4000)
            if self._corte_avisar is not None:
                self._corte_avisar("Modelo ocupado, tente novamente")

    def estado_corte_completo(self) -> dict:
        """Retorna o estado completo do corte no formato de `corte/atual.json`."""
        caixa = (
            None
            if self._corte_caixa is None
            else {
                "min": [round(float(v), 6) + 0.0 for v in self._corte_caixa[0]],
                "max": [round(float(v), 6) + 0.0 for v in self._corte_caixa[1]],
            }
        )
        plano = (
            None
            if self._corte_plano is None
            else [round(float(v), 6) + 0.0 for v in self._corte_plano]
        )
        return {
            "versao": 1,
            "ativo": bool(self._corte_ativo),
            "modo": self._corte_modo,
            "caixa": caixa,
            "plano": plano,
        }

    def restaurar_corte(self, dados: dict | None) -> None:
        """Restaura o corte a partir de `corte/atual.json` (ou neutro se None) sem gravar no Historico."""
        self._limpar_interacao_corte()
        if dados is None:
            self._corte_ativo = False
            self._corte_modo = "caixa"
            self._corte_caixa = None
            self._corte_plano = None
        else:
            norm = ep.validar_corte(dados)
            self._corte_ativo = bool(norm["ativo"])
            self._corte_modo = norm["modo"]
            caixa = norm["caixa"]
            self._corte_caixa = (
                None
                if caixa is None
                else (
                    tuple(float(v) for v in caixa["min"]),
                    tuple(float(v) for v in caixa["max"]),
                )
            )
            plano = norm["plano"]
            self._corte_plano = None if plano is None else tuple(float(v) for v in plano)
        self._ultimo_estado_corte = None if dados is None else self.estado_corte_completo()
        self._aplicar_corte()
        self.corte_mudou.emit()

    def estado_corte(self) -> dict:
        """Retorna o estado atual do corte: ``{'ativo', 'modo', 'planos'}``."""
        return {
            "ativo": bool(self._corte_ativo),
            "modo": self._corte_modo,
            "planos": [tuple(float(v) for v in p) for p in self._planos_corte_atuais()],
        }

    def guid_fora_do_corte(self, guid: str) -> bool:
        """Retorna True quando toda a caixa conhecida do ``guid`` esta fora do corte ativo."""
        if not self._corte_ativo:
            return False
        caixa = self._caixas.get(guid)
        if caixa is None:
            return False
        planos = self._planos_corte_atuais()
        return bool(planos) and corte_3d.fora_do_corte(caixa, planos)

    def definir_tampa_corte(self, ativa: bool) -> None:
        if type(ativa) is not bool:
            raise TypeError("tampa_corte deve ser bool")
        self._tampa_corte = ativa
        if self._cena is not None and hasattr(self._cena, "definir_tampa_corte"):
            self._cena.definir_tampa_corte(ativa)

    def tampa_corte(self) -> bool:
        return self._tampa_corte

    def guids_selecionados(self) -> tuple:
        return self._guids_sel

    def guid_selecionado(self):
        return self._guids_sel[-1] if self._guids_sel else None

    def _caixa_sel(self):
        v = [self._caixas[g] for g in self._guids_sel if g in self._caixas]
        return (np.min([a for a, _ in v], axis=0), np.max([b for _, b in v], axis=0)) if v else None

    def _caixa_total(self):
        v = [c for g, c in self._caixas.items() if g not in self._guids_apagados]
        if not v:
            return None
        return np.min([a for a, _ in v], axis=0), np.max([b for _, b in v], axis=0)

    def pivo_atual(self) -> np.ndarray:
        c = self._caixa_sel() or self._caixa_total()
        return np.zeros(3) if c is None else (c[0] + c[1]) / 2.0

    # --- enquadrar ---
    def _enquadrar_caixa(self, caixa, duracao_ms: int) -> None:
        if not self._aberto:
            return
        self.transicionar_camera(enquadrar_caixa(self.estado_camera(), *caixa), duracao_ms)

    def _ao_fechar_dialogo(self, box) -> None:
        if self._dialogo is box:
            self._dialogo = None

    def enquadrar_tudo(self, decidir_distantes=None, *, duracao_ms: int = 150, _automatico: bool = False) -> None:
        v = [c for g, c in self._caixas.items() if g not in self._guids_apagados]
        if self._aberto and not v and self._eixos_vis and self._eixos:  # sem peças: enquadra a grade
            p = np.array([q for _, a, b in self._eixos for q in (a, b)], float) - self._eixos_desl
            return self._enquadrar_caixa((p.min(axis=0), p.max(axis=0)), duracao_ms)
        if not self._aberto or not v:
            return
        if not _automatico:
            self._navegou_na_carga = True
        an = analisar_elementos_distantes(np.array([a for a, _ in v]), np.array([b for _, b in v]))
        if not an.tem_distantes:
            return self._enquadrar_caixa(an.caixa_total, duracao_ms)
        if decidir_distantes is not None:
            return self._enquadrar_caixa(an.caixa_nucleo if decidir_distantes() else an.caixa_total, duracao_ms)
        if not (self.mostrar_dialogos and getattr(self.window(), "show_error_dialogs", True)):
            self.aviso_estado.emit(self.tr("Elementos distantes ficaram fora do enquadramento."), 4000)
            return self._enquadrar_caixa(an.caixa_nucleo, duracao_ms)
        if self._dialogo is not None and shiboken6.isValid(self._dialogo) and self._dialogo.isVisible():
            return
        box = QMessageBox(self.window())
        box.setIcon(QMessageBox.Icon.Question)
        box.setText("Há elementos distantes. Enquadrar sem eles?")
        sim = box.addButton("Sim", QMessageBox.ButtonRole.YesRole)
        nao = box.addButton("Não", QMessageBox.ButtonRole.NoRole)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        sim.clicked.connect(lambda: self._enquadrar_caixa(an.caixa_nucleo, duracao_ms))
        nao.clicked.connect(lambda: self._enquadrar_caixa(an.caixa_total, duracao_ms))
        box.finished.connect(lambda _=None, b=box: self._ao_fechar_dialogo(b))
        box.destroyed.connect(lambda _=None, b=box: self._ao_fechar_dialogo(b))
        self._dialogo = box
        box.open()  # nunca exec(): bloquearia o laço de eventos

    def enquadrar_selecao(self, *, duracao_ms: int = 150) -> bool:
        c = self._caixa_sel()
        if c is None:
            self.aviso_estado.emit(self.tr("Nenhum elemento selecionado."), 4000)
            return False
        self._navegou_na_carga = True
        self._enquadrar_caixa(c, duracao_ms)
        return True

    def estatisticas(self) -> dict:
        s = dict(self._motor().estatisticas())
        s["bytes_memoria"] = int(s.get("bytes_copia" if self._cena is not None else "bytes_gpu", 0))
        return s

    def fechar(self) -> None:
        if not self._aberto:
            return
        self._aberto = False
        for w in self.__dict__.get("_rotulos_w", []):
            if shiboken6.isValid(w):
                w.hide()
        self._medicao_ctrl.fechar()
        self._parede_ctrl.fechar()
        self._timer_cam.stop()
        self._timer_voo.stop()
        self.navegacao.sair_voo()
        if self._dialogo is not None and shiboken6.isValid(self._dialogo):
            self._dialogo.close()
        self._dialogo = None
        topo = self._obter_topo()
        if topo is not None and shiboken6.isValid(topo):
            topo.removeEventFilter(self)
        self._topo = None
        if shiboken6.isValid(self.cubo_vistas):
            self.cubo_vistas.removeEventFilter(self)
            self.cubo_vistas.hide()
            self.cubo_vistas.deleteLater()
        if shiboken6.isValid(self.botao_camadas):
            self.botao_camadas.hide()
            self.botao_camadas.deleteLater()
        if shiboken6.isValid(self.botao_corte):
            self.botao_corte.hide()
            self.botao_corte.deleteLater()
        for s in self._superficies:
            if shiboken6.isValid(s):
                s.removeEventFilter(self)
        app = QGuiApplication.instance()
        if app is not None:
            try:
                app.aboutToQuit.disconnect(self._adaptador.cancelar)
            except (RuntimeError, TypeError):
                pass
        self._adaptador._ultimo = None  # anula _reabrir já enfileirado
        self._adaptador.cancelar()
        if self._cena is not None:
            self._cena.parar()
