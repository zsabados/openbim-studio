# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S06-N6: oraculo do arrasto e realce das alcas da caixa de corte em PainelViewport3D.

Escopo estrito de N6 (NAO cobre plano solto por dois cliques N7).

Contrato exigido em ``openbim_app.viewport.painel_3d.PainelViewport3D``:
1. No ``eventFilter``, o tratamento das alcas ocorre ANTES de ``navegacao.processar_evento``
   (quando o corte em modo ``"caixa"`` esta ativo).
2. ``Cena.raio(x, y)`` levantando ``ValueError`` (antes do 1o quadro ou fora da janela)
   equivale a nenhuma alca: nao agarra, nao altera planos e nao quebra.
3. Hover (``MouseMove`` sem botao pressionado) sobre uma alca:
   - atualiza ``Cena.definir_linhas`` com a cor da alca ativa (``contorno_e_alcas(..., alca_ativa=face)``);
   - altera o cursor da superficie (diferente de ``ArrowCursor``) e restaura ao sair da alca.
4. Botao esquerdo pressionado sobre uma alca (via ``Cena.raio`` + ``corte_3d.alca_em``):
   - agarra a face e consome ``MouseButtonPress``, ``MouseMove`` e ``MouseButtonRelease``;
   - ``MouseMove`` move SO a face agarrada no seu eixo, respeitando os limites da caixa inicial
     e o vao minimo com a face oposta, atualizando ``definir_corte`` e ``definir_linhas``;
   - nao orbita a camera nem dispara selecao;
   - ``MouseButtonRelease`` encerra o arrasto e emite ``corte_mudou``.
5. Fora das alcas (ou com corte desligado), clique seleciona e navegacao segue igual.

Mutantes mortos:
- tratar alca depois de ``navegacao.processar_evento`` -> ``test_eventfilter_trata_alca_antes_de_navegacao``,
  ``test_hover_sobre_alca_muda_cor_e_cursor_e_reverte_ao_sair``
- agarrar sem consumir evento (deixar orbitar ou selecionar) -> ``test_arrastar_alca_consome_evento_sem_orbita_nem_selecao``
- mover todas as faces em vez de so a agarrada -> ``test_pressionar_e_arrastar_alca_muda_so_face_agarrada_dentro_dos_limites``
- ignorar limites da caixa inicial ou face oposta -> ``test_pressionar_e_arrastar_alca_muda_so_face_agarrada_dentro_dos_limites``
- ``Cena.raio`` com ``ValueError`` quebrar ou travar -> ``test_raio_valueerror_nao_agarra_nem_quebra``
- soltar nao encerrar arrasto nem emitir ``corte_mudou`` -> ``test_soltar_encerra_arrasto_e_emite_corte_mudou``
- quebrar selecao/orbita fora das alcas -> ``test_clique_fora_da_alca_seleciona_e_navegacao_segue_igual``
"""
from __future__ import annotations

import math

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from openbim_app.viewport import corte_3d


def _normalizar(v):
    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    return (v[0] / n, v[1] / n, v[2] / n)


def _raio_para(origem, alvo):
    dx = alvo[0] - origem[0]
    dy = alvo[1] - origem[1]
    dz = alvo[2] - origem[2]
    return (tuple(float(c) for c in origem), _normalizar((dx, dy, dz)))


class _CenaDubleN6:
    """Duble de Cena com raio, selecionar, definir_camera, definir_corte e definir_linhas."""

    def __init__(self):
        self.planos = []
        self.planos_historico = []
        self.segmentos = None
        self.cores = None
        self.linhas_historico = []
        self.selecionar_chamadas = []
        self.cameras = []
        self.raios_chamadas = []
        self._mapa_raios = {}
        self._raio_padrao = ((100.0, 100.0, 100.0), (0.0, 1.0, 0.0))
        self._erro_raio = False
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
        if self._erro_raio:
            raise ValueError("antes do primeiro quadro")
        chave = (round(float(x)), round(float(y)))
        return self._mapa_raios.get(chave, self._raio_padrao)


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


def _evento_mouse(tipo, x, y, botao=Qt.NoButton, botoes=Qt.NoButton, mods=Qt.NoModifier):
    pos = QPointF(float(x), float(y))
    return QMouseEvent(tipo, pos, pos, botao, botoes, mods)


def _enviar_mouse(painel, tipo, x, y, botao=Qt.NoButton, botoes=Qt.NoButton, mods=Qt.NoModifier):
    alvo = painel._superficies[0]
    ev = _evento_mouse(tipo, x, y, botao=botao, botoes=botoes, mods=mods)
    return QApplication.sendEvent(alvo, ev)


def _planos_equivalentes(a, b, tol=1e-6):
    if len(a) != len(b):
        return False
    for pa, pb in zip(a, b):
        va = np.asarray(pa, dtype=float) / np.linalg.norm(pa[:3])
        vb = np.asarray(pb, dtype=float) / np.linalg.norm(pb[:3])
        if not np.allclose(va, vb, atol=tol):
            return False
    return True


def _configurar_raios_xmax(cena):
    """Mapeia posicoes de tela para raios atingindo e arrastando a face xmax (indice 1)."""
    mn, mx = corte_3d.caixa_inicial((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    origem = (10.0, 10.0, 1.0)
    # Centro da face xmax: acerta a alca 1 sem acertar ymax
    cena._mapa_raios[(100, 100)] = _raio_para(origem, (mx[0], 1.0, 1.0))
    # Arrasto valido para xmax = 1.0 (entre mn[0] + vao_min e mx[0])
    cena._mapa_raios[(140, 100)] = _raio_para(origem, (1.0, 1.0, 1.0))
    # Arrasto alem da face oposta (xmin) -> deve travar em mn[0] + vao_min
    cena._mapa_raios[(200, 100)] = _raio_para(origem, (-5.0, 1.0, 1.0))
    # Arrasto alem do limite inicial (xmax) -> deve travar em mx[0]
    cena._mapa_raios[(50, 100)] = _raio_para(origem, (20.0, 1.0, 1.0))
    return mn, mx


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def painel_n6(qapp, tmp_path, monkeypatch):
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod

    app = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n6"))
    monkeypatch.setattr(mod, "_nome_plataforma", lambda: "offscreen")
    p = mod.PainelViewport3D()
    p.mostrar_dialogos = False
    p._cena = _CenaDubleN6()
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


def test_raio_valueerror_nao_agarra_nem_quebra(painel_n6):
    cena = painel_n6._cena
    painel_n6.ligar_corte("caixa")
    planos_iniciais = list(cena.planos)
    cena._erro_raio = True

    mudancas = []
    painel_n6.corte_mudou.connect(lambda *_: mudancas.append(1))

    _enviar_mouse(painel_n6, QEvent.MouseMove, 100, 100)
    _enviar_mouse(painel_n6, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n6, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    _enviar_mouse(painel_n6, QEvent.MouseButtonRelease, 140, 100, Qt.LeftButton, Qt.NoButton)

    assert _planos_equivalentes(cena.planos, planos_iniciais)
    assert mudancas == []
    assert len(cena.raios_chamadas) >= 1


def test_pressionar_e_arrastar_alca_muda_so_face_agarrada_dentro_dos_limites(painel_n6):
    cena = painel_n6._cena
    mn_ini, mx_ini = _configurar_raios_xmax(cena)
    painel_n6.ligar_corte("caixa")
    planos_ini = corte_3d.planos_da_caixa(mn_ini, mx_ini)

    assert _enviar_mouse(painel_n6, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton) is True
    assert _enviar_mouse(painel_n6, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton) is True

    # So a face 1 (xmax) deve mudar para 1.0; as outras 5 faces ficam identicas
    planos_atuais = cena.planos
    assert len(planos_atuais) == 6
    assert _planos_equivalentes([planos_atuais[1]], [(-1.0, 0.0, 0.0, 1.0)])
    for idx in (0, 2, 3, 4, 5):
        assert _planos_equivalentes([planos_atuais[idx]], [planos_ini[idx]]), f"face {idx} nao deveria mudar"

    # Arrasto alem da face oposta respeita vao minimo
    _enviar_mouse(painel_n6, QEvent.MouseMove, 200, 100, Qt.NoButton, Qt.LeftButton)
    vao_min = max(0.01 * (mx_ini[0] - mn_ini[0]), 0.01)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, mn_ini[0] + vao_min)])
    for idx in (0, 2, 3, 4, 5):
        assert _planos_equivalentes([cena.planos[idx]], [planos_ini[idx]])

    # Arrasto alem do limite inicial respeita mx_ini[0]
    _enviar_mouse(painel_n6, QEvent.MouseMove, 50, 100, Qt.NoButton, Qt.LeftButton)
    assert _planos_equivalentes([cena.planos[1]], [(-1.0, 0.0, 0.0, mx_ini[0])])
    assert len(cena.linhas_historico) >= 3

    _enviar_mouse(painel_n6, QEvent.MouseButtonRelease, 50, 100, Qt.LeftButton, Qt.NoButton)


def test_arrastar_alca_consome_evento_sem_orbita_nem_selecao(painel_n6):
    cena = painel_n6._cena
    _configurar_raios_xmax(cena)
    painel_n6.ligar_corte("caixa")
    painel_n6.navegacao.definir_modo("B")

    cam_antes = painel_n6.estado_camera()
    sels = []
    painel_n6.selecao_mudou.connect(sels.append)

    # Mesmo com Shift (orbita no modo B) e sem modificadores (selecao ao soltar), tudo e consumido
    assert _enviar_mouse(
        painel_n6, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton, Qt.ShiftModifier
    ) is True
    assert _enviar_mouse(
        painel_n6, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton, Qt.ShiftModifier
    ) is True
    assert _enviar_mouse(
        painel_n6, QEvent.MouseButtonRelease, 140, 100, Qt.LeftButton, Qt.NoButton, Qt.ShiftModifier
    ) is True

    assert painel_n6.estado_camera() == cam_antes
    assert cena.cameras == []
    assert cena.selecionar_chamadas == []
    assert sels == []
    assert painel_n6.guids_selecionados() == ()


def test_soltar_encerra_arrasto_e_emite_corte_mudou(painel_n6):
    cena = painel_n6._cena
    _configurar_raios_xmax(cena)
    painel_n6.ligar_corte("caixa")

    emissoes = []
    painel_n6.corte_mudou.connect(lambda *_: emissoes.append(1))

    _enviar_mouse(painel_n6, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n6, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    emissoes_antes_soltar = len(emissoes)

    assert _enviar_mouse(painel_n6, QEvent.MouseButtonRelease, 140, 100, Qt.LeftButton, Qt.NoButton) is True
    assert len(emissoes) > emissoes_antes_soltar

    planos_pos_soltar = list(cena.planos)
    # Movimento posterior nao deve continuar arrastando a face
    _enviar_mouse(painel_n6, QEvent.MouseMove, 200, 100)
    assert _planos_equivalentes(cena.planos, planos_pos_soltar)


def test_clique_fora_da_alca_seleciona_e_navegacao_segue_igual(painel_n6):
    cena = painel_n6._cena
    _configurar_raios_xmax(cena)
    painel_n6.ligar_corte("caixa")
    planos_iniciais = list(cena.planos)

    sels = []
    painel_n6.selecao_mudou.connect(sels.append)

    _enviar_mouse(painel_n6, QEvent.MouseButtonPress, 300, 300, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n6, QEvent.MouseButtonRelease, 300, 300, Qt.LeftButton, Qt.NoButton)

    assert cena.selecionar_chamadas == [(300.0, 300.0)]
    assert sels == [("A" * 22,)]
    assert _planos_equivalentes(cena.planos, planos_iniciais)

    # Orbita fora das alcas segue funcionando normalmente
    painel_n6.navegacao.definir_modo("B")
    cam_antes = painel_n6.estado_camera()
    _enviar_mouse(painel_n6, QEvent.MouseButtonPress, 300, 300, Qt.LeftButton, Qt.LeftButton, Qt.ShiftModifier)
    _enviar_mouse(painel_n6, QEvent.MouseMove, 360, 320, Qt.NoButton, Qt.LeftButton, Qt.ShiftModifier)
    _enviar_mouse(painel_n6, QEvent.MouseButtonRelease, 360, 320, Qt.LeftButton, Qt.NoButton, Qt.ShiftModifier)

    assert painel_n6.estado_camera() != cam_antes
    assert len(cena.cameras) >= 1
    assert _planos_equivalentes(cena.planos, planos_iniciais)


def test_hover_sobre_alca_muda_cor_e_cursor_e_reverte_ao_sair(painel_n6):
    cena = painel_n6._cena
    mn_ini, mx_ini = _configurar_raios_xmax(cena)
    painel_n6.ligar_corte("caixa")
    superficie = painel_n6._superficies[0]

    _, cores_inativas = corte_3d.contorno_e_alcas(mn_ini, mx_ini, alca_ativa=None)
    _, cores_ativas = corte_3d.contorno_e_alcas(mn_ini, mx_ini, alca_ativa=1)

    _enviar_mouse(painel_n6, QEvent.MouseMove, 100, 100)
    assert np.allclose(cena.cores, np.asarray(cores_ativas, dtype=float))
    assert superficie.cursor().shape() != Qt.CursorShape.ArrowCursor

    _enviar_mouse(painel_n6, QEvent.MouseMove, 300, 300)
    assert np.allclose(cena.cores, np.asarray(cores_inativas, dtype=float))
    assert superficie.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_eventfilter_trata_alca_antes_de_navegacao(painel_n6, monkeypatch):
    cena = painel_n6._cena
    _configurar_raios_xmax(cena)
    painel_n6.ligar_corte("caixa")

    chamadas_nav = []
    orig = painel_n6.navegacao.processar_evento

    def _espiao(ev, w, h):
        chamadas_nav.append(ev.type())
        return orig(ev, w, h)

    monkeypatch.setattr(painel_n6.navegacao, "processar_evento", _espiao)

    _enviar_mouse(painel_n6, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n6, QEvent.MouseMove, 140, 100, Qt.NoButton, Qt.LeftButton)
    _enviar_mouse(painel_n6, QEvent.MouseButtonRelease, 140, 100, Qt.LeftButton, Qt.NoButton)

    assert chamadas_nav == []

    # Com corte desligado, eventos no mesmo ponto vao para navegacao normalmente
    painel_n6.desligar_corte()
    _enviar_mouse(painel_n6, QEvent.MouseButtonPress, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n6, QEvent.MouseButtonRelease, 100, 100, Qt.LeftButton, Qt.NoButton)
    assert QEvent.MouseButtonPress in chamadas_nav
    assert QEvent.MouseButtonRelease in chamadas_nav
