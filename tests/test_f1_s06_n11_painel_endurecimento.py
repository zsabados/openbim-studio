# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S06-N11: oraculo T2 de endurecimento do corte 3D (alcas, plano solto, voo e visibilidade).

Comportamentos exigidos em ``PainelViewport3D``, ``corte_3d`` e ``Visibilidade``:
1. Duplo clique (``MouseButtonDblClick``) esquerdo sobre alca agarra e e consumido:
   sem selecao e sem enquadrar.
2. ``FocusOut`` no meio do arrasto emite ``corte_mudou`` (mantendo a caixa onde esta)
   e encerra o arrasto.
3. ``Esc`` com corte em modo ``"plano"`` SEM primeiro ponto NAO e consumido
   (passa para a navegacao, permitindo sair do voo); COM primeiro ponto cancela e consome.
4. ``corte_3d.ponto_do_clique`` sem acerto no modelo e intersecao com ``t <= 0``
   (clique no ceu ou origem sobre ``z_ref``) devolve ``None``.
5. Em voo (``navegacao.em_voo() == True``), as alcas sao ignoradas: hover nao consome
   movimento (olhar funciona) e clique esquerdo nao agarra (sai do voo).
6. Raio quase paralelo ao eixo no meio do arrasto: a face fica onde estava
   (nao volta para ``caixa_inicio``).
7. Botao direito pressionado durante o arrasto e consumido (nao abre menu de contexto).
8. ``MouseMove`` sem ``LeftButton`` em ``buttons()`` durante o arrasto encerra o arrasto
   e emite ``corte_mudou``.
9. Cursor volta ao normal ao soltar fora da alca e ``Leave`` restaura o cursor e limpa
   o realce da alca.
10. Cobertura adicional (morte de mutantes):
    - somente o botao esquerdo agarra alcas (meio e direito nao agarram);
    - ``desligar_corte()`` no meio do arrasto limpa o arrasto;
    - dois arrastos seguidos (encolher e expandir de volta) respeitam os limites da
      caixa INICIAL e partem de ``caixa_inicio``;
    - faces minimas (``xmin`` e ``zmin``) respeitam o vao minimo e o piso inicial;
    - ``_limpar_interacao_corte()``, ``desligar_corte()``, ``redefinir_corte()`` e troca de
      modo zeram o primeiro ponto do plano;
    - ``limpar()`` zera o plano e volta o modo de corte para ``"caixa"``;
    - ``try/except`` de ``Cena.ponto_em`` levantando ``ValueError`` usa o fallback do raio;
    - ``Visibilidade.definir_fora_do_corte`` valida GUIDs (levanta ``KeyError`` com GUID desconhecido);
    - avisos da barra (``"Clique o primeiro/segundo ponto..."``) sao limpos (``""``) ao
      criar o plano, desligar, trocar para caixa e limpar.

Mutantes mortos:
- ignorar ``MouseButtonDblClick`` em ``_processar_evento_alca`` -> ``test_duplo_clique_esquerdo_sobre_alca_agarra_e_nao_seleciona_nem_enquadra``
- ``FocusOut`` nao emitir ``corte_mudou`` -> ``test_focus_out_no_meio_do_arrasto_emite_corte_mudou_e_encerra_arrasto``
- consumir ``Esc`` sem 1o ponto no modo plano -> ``test_esc_em_modo_plano_sem_primeiro_ponto_nao_e_consumido_e_sai_do_voo``
- nao cancelar 1o ponto ou nao consumir ``Esc`` com 1o ponto -> ``test_esc_em_modo_plano_com_primeiro_ponto_cancela_e_consome``
- aceitar ``t <= 0`` em ``corte_3d.ponto_do_clique`` -> ``test_ponto_do_clique_t_nao_positivo_devolve_none``
- processar alcas com ``navegacao.em_voo() == True`` -> ``test_em_voo_alcas_sao_ignoradas_hover_e_clique``
- passar ``caixa_inicio`` e voltar face no raio paralelo -> ``test_raio_quase_paralelo_no_meio_do_arrasto_mantem_face_atual``
- deixar botao direito vazar durante arrasto -> ``test_botao_direito_durante_arrasto_e_consumido_sem_abrir_menu``
- continuar arrasto em ``MouseMove`` sem ``LeftButton`` -> ``test_mousemove_sem_leftbutton_durante_arrasto_encerra_e_emite_corte_mudou``
- nao tratar ``Leave`` ou nao restaurar cursor/realce -> ``test_cursor_volta_ao_normal_ao_soltar_e_leave_limpa_realce_e_cursor``
- aceitar botao meio/direito para agarrar -> ``test_so_botao_esquerdo_agarra_alca``
- nao limpar arrasto em ``desligar_corte`` -> ``test_desligar_corte_no_meio_do_arrasto_limpa_arrasto``
- limites ou ``caixa_inicio`` errados em dois arrastos -> ``test_dois_arrastos_seguidos_respeitam_limites_caixa_inicial_e_caixa_inicio``
- vao minimo errado em ``xmin``/``zmin`` -> ``test_faces_minimas_xmin_e_zmin_respeitam_vao_minimo_e_piso``
- nao zerar 1o ponto ao limpar/desligar/redefinir/trocar modo -> ``test_limpar_interacao_desligar_redefinir_trocar_modo_zeram_primeiro_ponto``
- ``limpar()`` manter modo ``"plano"`` -> ``test_limpar_zera_plano_e_volta_modo_para_caixa``
- ``ponto_em`` com ``ValueError`` quebrar -> ``test_ponto_em_valueerror_usa_fallback_do_raio``
- ``definir_fora_do_corte`` sem ``_validar_guids`` -> ``test_definir_fora_do_corte_valida_guid_desconhecido``
- avisos da barra nao limpos apos plano/desligar/trocar/limpar -> ``test_avisos_da_barra_limpos_ao_criar_plano_desligar_trocar_e_limpar``
"""
from __future__ import annotations

import math

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from openbim_app.viewport import corte_3d
from openbim_app.visibilidade import Visibilidade


def _normalizar(v):
    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    return (v[0] / n, v[1] / n, v[2] / n)


def _raio_para(origem, alvo):
    dx = alvo[0] - origem[0]
    dy = alvo[1] - origem[1]
    dz = alvo[2] - origem[2]
    return (tuple(float(c) for c in origem), _normalizar((dx, dy, dz)))


class _CenaDubleN11:
    """Duble de Cena com raio, ponto_em, selecionar, definir_camera, definir_corte e definir_linhas."""

    def __init__(self):
        self.planos = []
        self.planos_historico = []
        self.segmentos = None
        self.cores = None
        self.linhas_historico = []
        self.selecionar_chamadas = []
        self.cameras = []
        self.raios_chamadas = []
        self.pontos_chamadas = []
        self._mapa_raios = {}
        self._mapa_pontos = {}
        self._raio_padrao = ((100.0, 100.0, 100.0), _normalizar((0.0, 1.0, 0.0)))
        self._erro_ponto_em = False
        self._resultado_selecao = "A" * 22

    def adicionar_lote(self, lote):
        pass

    def limpar(self):
        self.planos = []

    def definir_selecao(self, guids):
        pass

    def definir_camera(self, alvo, distancia, azimute, elevacao):
        self.cameras.append((tuple(alvo), float(distancia), float(azimute), float(elevacao)))

    def definir_corte(self, planos):
        copia = [tuple(float(v) for v in p) for p in planos]
        self.planos = copia
        self.planos_historico.append(copia)

    def definir_linhas(self, segmentos, cores):
        seg = np.asarray(segmentos, dtype=float)
        cor = np.asarray(cores, dtype=float)
        self.segmentos = seg
        self.cores = cor
        self.linhas_historico.append((seg.copy(), cor.copy()))

    def selecionar(self, x, y):
        self.selecionar_chamadas.append((float(x), float(y)))
        return self._resultado_selecao

    def raio(self, x, y):
        self.raios_chamadas.append((float(x), float(y)))
        chave = (round(float(x)), round(float(y)))
        return self._mapa_raios.get(chave, self._raio_padrao)

    def ponto_em(self, x, y):
        self.pontos_chamadas.append((float(x), float(y)))
        if self._erro_ponto_em:
            raise ValueError("ponto_em indisponivel")
        chave = (round(float(x)), round(float(y)))
        return self._mapa_pontos.get(chave, None)


class _LoteFalso:
    def __init__(self, *itens):
        self.objetos = [
            {
                "guid": guid.encode().ljust(22, b"\0"),
                "caixa_min": tuple(float(v) for v in mn),
                "caixa_max": tuple(float(v) for v in mx),
            }
            for guid, mn, mx in itens
        ]


def _lote_padrao():
    return _LoteFalso(("A" * 22, (0.0, 0.0, 0.0), (2.0, 2.0, 2.0)))


def _enviar_mouse(painel, tipo, x, y, botao=Qt.NoButton, botoes=Qt.NoButton, mods=Qt.NoModifier):
    alvo = painel._superficies[0]
    pos = QPointF(float(x), float(y))
    ev = QMouseEvent(tipo, pos, pos, botao, botoes, mods)
    return QApplication.sendEvent(alvo, ev)


def _clicar_simples(painel, x, y, botao=Qt.LeftButton, mods=Qt.NoModifier):
    _enviar_mouse(painel, QEvent.MouseButtonPress, x, y, botao, botao, mods)
    _enviar_mouse(painel, QEvent.MouseButtonRelease, x, y, botao, Qt.NoButton, mods)


def _enviar_tecla(painel, tecla, tipo=QEvent.KeyPress):
    alvo = painel._superficies[0]
    ev = QKeyEvent(tipo, tecla, Qt.NoModifier)
    return QApplication.sendEvent(alvo, ev)


def _planos_equivalentes(a, b, tol=1e-6):
    if len(a) != len(b):
        return False
    for pa, pb in zip(a, b):
        na = np.linalg.norm(pa[:3])
        nb = np.linalg.norm(pb[:3])
        if na < 1e-9 or nb < 1e-9:
            return False
        va = np.asarray(pa, dtype=float) / na
        vb = np.asarray(pb, dtype=float) / nb
        if not np.allclose(va, vb, atol=tol):
            return False
    return True


def _configurar_raios_xmax(cena):
    """Mapeia posicoes de tela para raios atingindo e arrastando a face xmax (indice 1)."""
    mn, mx = corte_3d.caixa_inicial((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    origem = (10.0, 10.0, 1.0)
    cena._mapa_raios[(100, 100)] = _raio_para(origem, (mx[0], 1.0, 1.0))
    cena._mapa_raios[(140, 100)] = _raio_para(origem, (1.0, 1.0, 1.0))
    cena._mapa_raios[(200, 100)] = _raio_para(origem, (-5.0, 1.0, 1.0))
    cena._mapa_raios[(50, 100)] = _raio_para(origem, (20.0, 1.0, 1.0))
    return mn, mx


def _configurar_pontos_plano(cena):
    """Mapeia dois pontos validos em z=0.5 para o modo plano."""
    origem = (10.0, 10.0, 10.0)
    p1 = (0.0, 1.0, 0.5)
    p2 = (2.0, 1.0, 0.5)
    cena._mapa_raios[(100, 100)] = _raio_para(origem, p1)
    cena._mapa_pontos[(100, 100)] = p1
    cena._mapa_raios[(200, 100)] = _raio_para(origem, p2)
    cena._mapa_pontos[(200, 100)] = p2
    return p1, p2


def _alcas_com_cor_ativa(cores):
    """Retorna os indices de face (0..5) cuja cor difere das demais alcas."""
    if cores is None or len(cores) < 36:
        return set()
    cores_faces = [tuple(float(v) for v in cores[12 + 4 * f]) for f in range(6)]
    if len(set(cores_faces)) <= 1:
        return set()
    contagem = {c: cores_faces.count(c) for c in cores_faces}
    cor_inativa = max(contagem, key=contagem.get)
    return {f for f, c in enumerate(cores_faces) if c != cor_inativa}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def painel_n11(qapp, tmp_path, monkeypatch):
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod

    app = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n11"))
    monkeypatch.setattr(mod, "_nome_plataforma", lambda: "offscreen")
    p = mod.PainelViewport3D()
    p.mostrar_dialogos = False
    p._cena = _CenaDubleN11()
    p.adicionar_lote(_lote_padrao())
    p.resize(600, 400)
    p.show()
    app.processEvents()
    yield p
    p._cena = None
    p.fechar()
    p.close()
    shiboken6.delete(p)
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


# ---------------------------------------------------------------------------
# 1. Duplo clique esquerdo sobre alca
# ---------------------------------------------------------------------------


def test_duplo_clique_esquerdo_sobre_alca_agarra_e_nao_seleciona_nem_enquadra(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")
    cena.cameras.clear()

    sels = []
    painel_n11.selecao_mudou.connect(sels.append)

    consumido = _enviar_mouse(
        painel_n11, QEvent.MouseButtonDblClick, 100, 100, Qt.LeftButton, Qt.LeftButton
    )
    assert consumido is True
    assert cena.selecionar_chamadas == []
    assert sels == []
    assert painel_n11.guids_selecionados() == ()
    assert cena.cameras == []

    # Deve ter agarrado a alca: mover para (140, 100) desloca xmax para 1.0
    assert _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton) is True
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])
    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 140, 100, Qt.LeftButton, Qt.NoButton)


# ---------------------------------------------------------------------------
# 2. FocusOut no meio do arrasto
# ---------------------------------------------------------------------------


def test_focus_out_no_meio_do_arrasto_emite_corte_mudou_e_encerra_arrasto(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")

    _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])

    mudancas = []
    painel_n11.corte_mudou.connect(lambda *_: mudancas.append(1))

    QApplication.sendEvent(painel_n11._superficies[0], QFocusEvent(QEvent.FocusOut))

    assert len(mudancas) == 1
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])

    # Arrasto foi encerrado: mover com LeftButton nao move mais a face
    _enviar_mouse(painel_n11, QEvent.MouseMove, 200, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])


# ---------------------------------------------------------------------------
# 3. Esc em modo plano sem/com primeiro ponto
# ---------------------------------------------------------------------------


def test_esc_em_modo_plano_sem_primeiro_ponto_nao_e_consumido_e_sai_do_voo(
    painel_n11, monkeypatch
):
    _configurar_pontos_plano(painel_n11._cena)
    painel_n11.ligar_corte("plano")

    recebidos = []
    orig_processar = painel_n11.navegacao.processar_evento

    def espiao_processar(ev, largura, altura):
        recebidos.append(ev)
        return orig_processar(ev, largura, altura)

    monkeypatch.setattr(painel_n11.navegacao, "processar_evento", espiao_processar)

    # Sem voo e sem 1o ponto: eventFilter nao consome Esc e repassa para a navegacao
    ev_sem_voo = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
    assert painel_n11.eventFilter(painel_n11._superficies[0], ev_sem_voo) is False
    assert recebidos == [ev_sem_voo]

    # Em voo e sem 1o ponto: Esc passa para a navegacao e sai do voo
    painel_n11.navegacao.iniciar_voo_teclado()
    assert painel_n11.navegacao.em_voo() is True

    ev_em_voo = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
    painel_n11.eventFilter(painel_n11._superficies[0], ev_em_voo)
    assert recebidos == [ev_sem_voo, ev_em_voo]
    assert painel_n11.navegacao.em_voo() is False


def test_esc_em_modo_plano_com_primeiro_ponto_cancela_e_consome(painel_n11, monkeypatch):
    cena = painel_n11._cena
    _configurar_pontos_plano(cena)
    painel_n11.ligar_corte("plano")

    _clicar_simples(painel_n11, 100, 100)
    painel_n11.navegacao.iniciar_voo_teclado()
    assert painel_n11.navegacao.em_voo() is True

    recebidos = []
    orig_processar = painel_n11.navegacao.processar_evento

    def espiao_processar(ev, largura, altura):
        recebidos.append(ev)
        return orig_processar(ev, largura, altura)

    monkeypatch.setattr(painel_n11.navegacao, "processar_evento", espiao_processar)

    ev = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
    assert painel_n11.eventFilter(painel_n11._superficies[0], ev) is True
    assert recebidos == []
    assert painel_n11.navegacao.em_voo() is True

    # 1o ponto foi cancelado: proximo clique em (200, 100) nao cria plano
    _clicar_simples(painel_n11, 200, 100)
    assert cena.planos == []


# ---------------------------------------------------------------------------
# 4. corte_3d.ponto_do_clique com t <= 0
# ---------------------------------------------------------------------------


def test_ponto_do_clique_t_nao_positivo_devolve_none():
    # Camera acima de z_ref=0.0 olhando para cima (clique no ceu -> t < 0)
    assert corte_3d.ponto_do_clique(((0.0, 0.0, 10.0), (0.0, 0.0, 1.0)), None, 0.0) is None
    # Origem exatamente sobre z_ref (t == 0)
    assert corte_3d.ponto_do_clique(((0.0, 0.0, 0.0), (0.0, 0.0, -1.0)), None, 0.0) is None
    # Raio valido para baixo (t > 0) continua funcionando
    pt = corte_3d.ponto_do_clique(((1.0, 2.0, 10.0), (0.0, 0.0, -1.0)), None, 0.0)
    assert pt == pytest.approx((1.0, 2.0, 0.0), abs=1e-9)


# ---------------------------------------------------------------------------
# 5. Em voo as alcas sao ignoradas
# ---------------------------------------------------------------------------


def test_em_voo_alcas_sao_ignoradas_hover_e_clique(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")
    painel_n11.navegacao.iniciar_voo_teclado()
    assert painel_n11.navegacao.em_voo() is True

    # Primeiro move estabelece posicao anterior no voo; segundo passa sobre a alca
    _enviar_mouse(painel_n11, QEvent.MouseMove, 90, 90, Qt.NoButton, Qt.NoButton)
    cam_antes = painel_n11.estado_camera()
    _enviar_mouse(painel_n11, QEvent.MouseMove, 100, 100, Qt.NoButton, Qt.NoButton)

    assert painel_n11.estado_camera() != cam_antes
    assert _alcas_com_cor_ativa(cena.cores) == set()
    assert painel_n11._superficies[0].cursor().shape() != Qt.CursorShape.OpenHandCursor

    # Clique esquerdo sobre a alca durante o voo sai do voo e NAO agarra a alca
    _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    assert painel_n11.navegacao.em_voo() is False

    planos_antes = list(cena.planos)
    _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes(cena.planos, planos_antes)


# ---------------------------------------------------------------------------
# 6. Raio quase paralelo no meio do arrasto mantem a face onde estava
# ---------------------------------------------------------------------------


def test_raio_quase_paralelo_no_meio_do_arrasto_mantem_face_atual(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    # Raio paralelo ao eixo X (|dx| = 1.0 > 0.98)
    cena._mapa_raios[(160, 100)] = ((10.0, 1.0, 1.0), (-1.0, 0.0, 0.0))
    painel_n11.ligar_corte("caixa")

    _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])

    # Passa por raio paralelo: a face deve permanecer em 1.0, sem voltar ao inicio
    _enviar_mouse(painel_n11, QEvent.MouseMove, 160, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])

    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 160, 100, Qt.LeftButton, Qt.NoButton)


# ---------------------------------------------------------------------------
# 7. Botao direito durante o arrasto e consumido sem abrir menu
# ---------------------------------------------------------------------------


def test_botao_direito_durante_arrasto_e_consumido_sem_abrir_menu(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")

    menus = []
    painel_n11.menu_contexto_pedido.connect(lambda *args: menus.append(args))

    _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)

    assert _enviar_mouse(
        painel_n11, QEvent.MouseButtonPress, 140, 100, Qt.RightButton, Qt.LeftButton | Qt.RightButton
    ) is True
    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 140, 100, Qt.RightButton, Qt.LeftButton)
    assert menus == []

    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 140, 100, Qt.LeftButton, Qt.NoButton)


# ---------------------------------------------------------------------------
# 8. MouseMove sem LeftButton durante o arrasto encerra e emite corte_mudou
# ---------------------------------------------------------------------------


def test_mousemove_sem_leftbutton_durante_arrasto_encerra_e_emite_corte_mudou(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")

    _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])

    mudancas = []
    painel_n11.corte_mudou.connect(lambda *_: mudancas.append(1))

    # Evento de soltar perdido: chega MouseMove sem LeftButton em buttons()
    _enviar_mouse(painel_n11, QEvent.MouseMove, 200, 100, Qt.NoButton, Qt.NoButton)
    assert len(mudancas) == 1
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])


# ---------------------------------------------------------------------------
# 9. Cursor ao soltar e Leave limpando realce e cursor
# ---------------------------------------------------------------------------


def test_cursor_volta_ao_normal_ao_soltar_e_leave_limpa_realce_e_cursor(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")
    sup = painel_n11._superficies[0]

    # Hover sobre alca: acende realce e muda cursor
    assert _enviar_mouse(painel_n11, QEvent.MouseMove, 100, 100, Qt.NoButton, Qt.NoButton) is True
    assert sup.cursor().shape() == Qt.CursorShape.OpenHandCursor
    assert _alcas_com_cor_ativa(cena.cores) == {1}

    # Leave: limpa realce da alca e restaura cursor padrao
    QApplication.sendEvent(sup, QEvent(QEvent.Leave))
    assert sup.cursor().shape() == Qt.CursorShape.ArrowCursor
    assert _alcas_com_cor_ativa(cena.cores) == set()

    # Arrasto e soltura fora das alcas: cursor volta ao normal
    _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    assert sup.cursor().shape() == Qt.CursorShape.ClosedHandCursor
    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 300, 300, Qt.LeftButton, Qt.NoButton)
    assert sup.cursor().shape() == Qt.CursorShape.ArrowCursor


# ---------------------------------------------------------------------------
# 10. Cobertura adicional (morte de mutantes)
# ---------------------------------------------------------------------------


def test_so_botao_esquerdo_agarra_alca(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")
    planos_ini = list(cena.planos)

    for botao in (Qt.MiddleButton, Qt.RightButton):
        _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, botao, botao)
        _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, botao)
        _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 140, 100, botao, Qt.NoButton)
        assert _planos_equivalentes(cena.planos, planos_ini)


def test_desligar_corte_no_meio_do_arrasto_limpa_arrasto(painel_n11):
    cena = painel_n11._cena
    _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")

    _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])

    painel_n11.desligar_corte()
    painel_n11.ligar_corte("caixa")

    # Arrasto anterior foi limpo: mover sem novo press nao altera a caixa
    _enviar_mouse(painel_n11, QEvent.MouseMove, 200, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])


def test_dois_arrastos_seguidos_respeitam_limites_caixa_inicial_e_caixa_inicio(painel_n11):
    cena = painel_n11._cena
    _mn_ini, mx_ini = _configurar_raios_xmax(cena)
    painel_n11.ligar_corte("caixa")

    # Arrasto 1: encolhe xmax para 1.0 e solta
    _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n11, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 140, 100, Qt.LeftButton, Qt.NoButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, 1.0)])

    # Arrasto 2: agarra na nova posicao (140, 100 -> xmax=1.0) e expande alem de mx_ini[0]
    assert _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 140, 100, Qt.LeftButton, Qt.LeftButton) is True
    _enviar_mouse(painel_n11, QEvent.MouseMove, 50, 100, Qt.NoButton, Qt.LeftButton)
    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 50, 100, Qt.LeftButton, Qt.NoButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, mx_ini[0])])


def test_faces_minimas_xmin_e_zmin_respeitam_vao_minimo_e_piso(painel_n11):
    cena = painel_n11._cena
    mn_ini, mx_ini = corte_3d.caixa_inicial((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    origem_x = (-10.0, 1.0, 1.0)
    cena._mapa_raios[(110, 110)] = _raio_para(origem_x, (mn_ini[0], 1.0, 1.0))
    cena._mapa_raios[(111, 110)] = _raio_para((1.0, 10.0, 1.0), (10.0, 1.0, 1.0))
    cena._mapa_raios[(112, 110)] = _raio_para((1.0, 10.0, 1.0), (-10.0, 1.0, 1.0))

    origem_z = (1.0, 10.0, -10.0)
    cena._mapa_raios[(120, 120)] = _raio_para(origem_z, (1.0, 1.0, mn_ini[2]))
    cena._mapa_raios[(121, 120)] = _raio_para((1.0, 10.0, 1.0), (1.0, 1.0, 10.0))
    cena._mapa_raios[(122, 120)] = _raio_para((1.0, 10.0, 1.0), (1.0, 1.0, -10.0))

    painel_n11.ligar_corte("caixa")

    # Face 0 (xmin)
    vao_x = max(0.01 * (mx_ini[0] - mn_ini[0]), 0.01)
    assert _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 110, 110, Qt.LeftButton, Qt.LeftButton) is True
    _enviar_mouse(painel_n11, QEvent.MouseMove, 111, 110, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[0]], [(1.0, 0.0, 0.0, -(mx_ini[0] - vao_x))])
    _enviar_mouse(painel_n11, QEvent.MouseMove, 112, 110, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[0]], [(1.0, 0.0, 0.0, -mn_ini[0])])
    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 112, 110, Qt.LeftButton, Qt.NoButton)

    # Face 4 (zmin)
    vao_z = max(0.01 * (mx_ini[2] - mn_ini[2]), 0.01)
    assert _enviar_mouse(painel_n11, QEvent.MouseButtonPress, 120, 120, Qt.LeftButton, Qt.LeftButton) is True
    _enviar_mouse(painel_n11, QEvent.MouseMove, 121, 120, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[4]], [(0.0, 0.0, 1.0, -(mx_ini[2] - vao_z))])
    _enviar_mouse(painel_n11, QEvent.MouseMove, 122, 120, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[4]], [(0.0, 0.0, 1.0, -mn_ini[2])])
    _enviar_mouse(painel_n11, QEvent.MouseButtonRelease, 122, 120, Qt.LeftButton, Qt.NoButton)


def test_limpar_interacao_desligar_redefinir_trocar_modo_zeram_primeiro_ponto(painel_n11):
    cena = painel_n11._cena
    _configurar_pontos_plano(cena)

    acoes = [
        lambda: painel_n11._limpar_interacao_corte(),
        lambda: (painel_n11.desligar_corte(), painel_n11.ligar_corte("plano")),
        lambda: painel_n11.redefinir_corte(),
        lambda: (painel_n11.ligar_corte("caixa"), painel_n11.ligar_corte("plano")),
    ]
    for acao in acoes:
        painel_n11.ligar_corte("plano")
        _clicar_simples(painel_n11, 100, 100)
        acao()
        _clicar_simples(painel_n11, 200, 100)
        assert cena.planos == []
        painel_n11.redefinir_corte()


def test_limpar_zera_plano_e_volta_modo_para_caixa(painel_n11):
    cena = painel_n11._cena
    _configurar_pontos_plano(cena)
    painel_n11.ligar_corte("plano")
    _clicar_simples(painel_n11, 100, 100)
    _clicar_simples(painel_n11, 200, 100)
    assert len(cena.planos) == 1

    painel_n11.limpar()
    assert painel_n11.estado_corte() == {"ativo": False, "modo": "caixa", "planos": []}


def test_ponto_em_valueerror_usa_fallback_do_raio(painel_n11):
    cena = painel_n11._cena
    _configurar_pontos_plano(cena)
    cena._erro_ponto_em = True
    painel_n11.ligar_corte("plano")

    _clicar_simples(painel_n11, 100, 100)
    _clicar_simples(painel_n11, 200, 100)

    assert len(cena.pontos_chamadas) == 2
    assert len(cena.planos) == 1


def test_definir_fora_do_corte_valida_guid_desconhecido():
    vis = Visibilidade({"a": "IfcWall"}, com_desenho=("a",))
    with pytest.raises(KeyError):
        vis.definir_fora_do_corte(["DESCONHECIDO"])


def test_avisos_da_barra_limpos_ao_criar_plano_desligar_trocar_e_limpar(painel_n11):
    _configurar_pontos_plano(painel_n11._cena)
    avisos = []
    painel_n11.aviso_estado.connect(lambda msg, _dur: avisos.append(msg))

    # 1. Ao criar o plano
    painel_n11.ligar_corte("plano")
    assert avisos[-1] == "Clique o primeiro ponto da linha de corte"
    _clicar_simples(painel_n11, 100, 100)
    assert avisos[-1] == "Clique o segundo ponto"
    _clicar_simples(painel_n11, 200, 100)
    assert avisos[-1] == ""

    # 2. Ao desligar
    painel_n11.redefinir_corte()
    assert avisos[-1] == "Clique o primeiro ponto da linha de corte"
    painel_n11.desligar_corte()
    assert avisos[-1] == ""

    # 3. Ao trocar para caixa
    painel_n11.ligar_corte("plano")
    assert avisos[-1] == "Clique o primeiro ponto da linha de corte"
    painel_n11.ligar_corte("caixa")
    assert avisos[-1] == ""

    # 4. Ao limpar
    painel_n11.ligar_corte("plano")
    assert avisos[-1] == "Clique o primeiro ponto da linha de corte"
    painel_n11.limpar()
    assert avisos[-1] == ""
