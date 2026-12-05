# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S06-N7: oraculo do plano de corte solto por dois cliques em PainelViewport3D.

Escopo estrito de N7 (nao edita N5/N6):
1. No modo ``"plano"`` aguardando pontos:
   - ``ligar_corte("plano")`` emite ``aviso_estado`` com ``"Clique o primeiro ponto da linha de corte"``;
   - clique simples vira ponto (``Cena.raio`` + ``Cena.ponto_em`` + ``corte_3d.ponto_do_clique``),
     NAO chama ``Cena.selecionar`` e NAO altera a selecao;
   - apos o 1o ponto valido, ``aviso_estado`` emite ``"Clique o segundo ponto"``;
   - arrastar o mouse continua orbitando normalmente (sem registrar ponto);
   - entre o 1o e o 2o clique, ``MouseMove`` atualiza ``Cena.definir_linhas`` com linha de previa do
     1o ponto ate o ponto sob o mouse;
   - duplo clique (esquerdo ou meio) nao enquadra nesse modo;
   - ``Esc`` cancela a operacao sem gerar plano e limpa a previa;
   - ponto recusado (raio horizontal sem acerto ou reta em planta < 0,01) emite mensagem curta
     em ``aviso_estado`` e nao altera o estado atual.
2. Ao concluir o 2o clique valido:
   - ``Cena.definir_corte`` recebe 1 plano vertical equivalente a
     ``corte_3d.plano_de_dois_pontos(p1, p2, camera)``, com a camera no lado removido;
   - ``Cena.definir_linhas`` recebe o traco do plano (retangulo vertical do tamanho da caixa do modelo);
   - ``corte_mudou`` e emitido;
   - cliques simples posteriores voltam a selecionar normalmente.
3. ``redefinir_corte()`` no modo ``"plano"`` apaga o plano, limpa as linhas e volta a esperar dois cliques.
4. O modo ``"caixa"`` continua funcionando igual (6 planos, contorno/alcas, selecao e enquadramento).

Mutantes mortos:
- clique simples continuar selecionando no modo plano -> ``test_ligar_plano_emite_mensagem_e_clique_simples_nao_seleciona``
- mensagens de barra de estado erradas ou ausentes -> ``test_ligar_plano_emite_mensagem_e_clique_simples_nao_seleciona``
- arrasto virar ponto ou parar de orbitar -> ``test_arrastar_continua_orbitando_no_modo_plano_aguardando_pontos``
- ausencia de linha de previa entre cliques -> ``test_previa_entre_cliques_e_dois_cliques_geram_plano_vertical_com_camera_no_lado_removido``
- plano inclinado, normal invertida ou mais de 1 plano -> ``test_previa_entre_cliques_e_dois_cliques_geram_plano_vertical_com_camera_no_lado_removido``
- traco do plano ausente ou fora da caixa do modelo -> ``test_apos_plano_pronto_traco_vertical_aparece_e_clique_volta_a_selecionar``
- clique nao voltar a selecionar apos plano pronto -> ``test_apos_plano_pronto_traco_vertical_aparece_e_clique_volta_a_selecionar``
- Esc manter 1o ponto ou gerar plano -> ``test_esc_cancela_sem_plano``
- ponto recusado avancar estado ou nao avisar -> ``test_ponto_recusado_raio_horizontal_ou_reta_curta_avisa_e_nao_muda_nada``
- duplo clique enquadrar enquanto aguarda pontos -> ``test_duplo_clique_nao_enquadra_no_modo_plano_aguardando_pontos``
- Redefinir nao limpar plano/linhas ou nao voltar a esperar dois cliques -> ``test_redefinir_apaga_plano_e_volta_a_esperar_dois_cliques``
- regressao no modo caixa -> ``test_modo_caixa_continua_igual``
"""
from __future__ import annotations

import math

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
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


class _CenaDubleN7:
    """Duble de Cena com raio, ponto_em, definir_corte, definir_linhas e selecionar."""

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
        self._raio_padrao = ((10.0, 10.0, 10.0), _normalizar((-1.0, -1.0, -1.0)))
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
        va = np.asarray(pa, dtype=float) / np.linalg.norm(pa[:3])
        vb = np.asarray(pb, dtype=float) / np.linalg.norm(pb[:3])
        if not np.allclose(va, vb, atol=tol):
            return False
    return True


def _configurar_pontos_validos(cena):
    """Mapeia cliques de tela para pontos distintos no plano z=0.5."""
    origem = (10.0, 10.0, 10.0)
    p1 = (0.0, 1.0, 0.5)
    p_hover = (1.0, 1.0, 0.5)
    p2 = (2.0, 1.0, 0.5)
    cena._mapa_raios[(100, 100)] = _raio_para(origem, p1)
    cena._mapa_pontos[(100, 100)] = p1
    cena._mapa_raios[(150, 150)] = _raio_para(origem, p_hover)
    cena._mapa_pontos[(150, 150)] = p_hover
    cena._mapa_raios[(200, 100)] = _raio_para(origem, p2)
    cena._mapa_pontos[(200, 100)] = p2
    return p1, p_hover, p2


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def painel_n7(qapp, tmp_path, monkeypatch):
    from openbim_app.localidade import criar_aplicacao
    from openbim_app.viewport import painel_3d as mod

    app = QApplication.instance() or criar_aplicacao([])
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg-n7"))
    monkeypatch.setattr(mod, "_nome_plataforma", lambda: "offscreen")
    p = mod.PainelViewport3D()
    p.mostrar_dialogos = False
    p._cena = _CenaDubleN7()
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


def test_ligar_plano_emite_mensagem_e_clique_simples_nao_seleciona(painel_n7):
    cena = painel_n7._cena
    _configurar_pontos_validos(cena)

    avisos = []
    sels = []
    painel_n7.aviso_estado.connect(lambda msg, _dur: avisos.append(msg))
    painel_n7.selecao_mudou.connect(sels.append)

    painel_n7.ligar_corte("plano")
    assert avisos[-1] == "Clique o primeiro ponto da linha de corte"

    _clicar_simples(painel_n7, 100, 100)

    assert cena.selecionar_chamadas == []
    assert sels == []
    assert painel_n7.guids_selecionados() == ()
    assert avisos[-1] == "Clique o segundo ponto"
    assert cena.planos == []


def test_arrastar_continua_orbitando_no_modo_plano_aguardando_pontos(painel_n7):
    cena = painel_n7._cena
    _configurar_pontos_validos(cena)
    avisos = []
    painel_n7.aviso_estado.connect(lambda msg, _dur: avisos.append(msg))

    painel_n7.ligar_corte("plano")
    painel_n7.navegacao.definir_modo("B")

    # Arrasto antes do 1o ponto orbita e nao registra ponto
    cam_antes = painel_n7.estado_camera()
    _enviar_mouse(painel_n7, QEvent.MouseButtonPress, 250, 200, Qt.LeftButton, Qt.LeftButton, Qt.ShiftModifier)
    _enviar_mouse(painel_n7, QEvent.MouseMove, 310, 220, Qt.NoButton, Qt.LeftButton, Qt.ShiftModifier)
    _enviar_mouse(painel_n7, QEvent.MouseButtonRelease, 310, 220, Qt.LeftButton, Qt.NoButton, Qt.ShiftModifier)

    assert painel_n7.estado_camera() != cam_antes
    assert len(cena.cameras) >= 1
    assert "Clique o segundo ponto" not in avisos
    assert cena.planos == []

    # Marca o 1o ponto e verifica que arrastar entre cliques tambem orbita sem fechar o plano
    _clicar_simples(painel_n7, 100, 100)
    cam_meio = painel_n7.estado_camera()
    _enviar_mouse(painel_n7, QEvent.MouseButtonPress, 250, 200, Qt.LeftButton, Qt.LeftButton, Qt.ShiftModifier)
    _enviar_mouse(painel_n7, QEvent.MouseMove, 290, 240, Qt.NoButton, Qt.LeftButton, Qt.ShiftModifier)
    _enviar_mouse(painel_n7, QEvent.MouseButtonRelease, 290, 240, Qt.LeftButton, Qt.NoButton, Qt.ShiftModifier)

    assert painel_n7.estado_camera() != cam_meio
    assert cena.planos == []


def test_previa_entre_cliques_e_dois_cliques_geram_plano_vertical_com_camera_no_lado_removido(painel_n7):
    cena = painel_n7._cena
    p1, p_hover, p2 = _configurar_pontos_validos(cena)

    mudancas = []
    painel_n7.corte_mudou.connect(lambda *_: mudancas.append(1))
    painel_n7.ligar_corte("plano")

    _clicar_simples(painel_n7, 100, 100)
    _enviar_mouse(painel_n7, QEvent.MouseMove, 150, 150)

    assert cena.segmentos is not None and len(cena.segmentos) >= 1
    tem_previa = any(
        (np.allclose(seg[0], p1, atol=1e-5) and np.allclose(seg[1], p_hover, atol=1e-5))
        or (np.allclose(seg[0], p_hover, atol=1e-5) and np.allclose(seg[1], p1, atol=1e-5))
        for seg in cena.segmentos
    )
    assert tem_previa, "Deve haver linha de previa do 1o ponto ate o ponto sob o mouse"

    cam_pos = tuple(float(v) for v in painel_n7.estado_camera().posicao())
    esperado = corte_3d.plano_de_dois_pontos(p1, p2, cam_pos)
    assert esperado is not None

    mudancas_antes = len(mudancas)
    _clicar_simples(painel_n7, 200, 100)

    assert len(mudancas) > mudancas_antes
    assert len(cena.planos) == 1
    nx, ny, nz, d = cena.planos[0]
    assert abs(nz) < 1e-6
    assert _planos_equivalentes(cena.planos, [esperado])
    assert nx * cam_pos[0] + ny * cam_pos[1] + nz * cam_pos[2] + d < 0.0

    estado = painel_n7.estado_corte()
    assert estado["ativo"] is True
    assert estado["modo"] == "plano"
    assert _planos_equivalentes(estado["planos"], [esperado])


def test_apos_plano_pronto_traco_vertical_aparece_e_clique_volta_a_selecionar(painel_n7):
    cena = painel_n7._cena
    _configurar_pontos_validos(cena)

    painel_n7.ligar_corte("plano")
    _clicar_simples(painel_n7, 100, 100)
    _clicar_simples(painel_n7, 200, 100)

    assert len(cena.planos) == 1
    nx, ny, nz, d = cena.planos[0]

    # Retangulo vertical (4 segmentos) do tamanho da caixa do modelo (z em [0.0, 2.0]) sobre o plano
    assert cena.segmentos is not None and len(cena.segmentos) == 4
    pontos = cena.segmentos.reshape(-1, 3)
    distancias_plano = np.abs(pontos[:, 0] * nx + pontos[:, 1] * ny + pontos[:, 2] * nz + d)
    assert np.all(distancias_plano < 1e-5)
    assert float(np.min(pontos[:, 2])) == pytest.approx(0.0, abs=1e-5)
    assert float(np.max(pontos[:, 2])) == pytest.approx(2.0, abs=1e-5)

    # Apos o plano pronto, clique simples volta a selecionar e nao altera o plano
    planos_prontos = list(cena.planos)
    sels = []
    painel_n7.selecao_mudou.connect(sels.append)
    _clicar_simples(painel_n7, 300, 300)

    assert cena.selecionar_chamadas == [(300.0, 300.0)]
    assert sels == [("A" * 22,)]
    assert _planos_equivalentes(cena.planos, planos_prontos)


def test_esc_cancela_sem_plano(painel_n7):
    cena = painel_n7._cena
    _configurar_pontos_validos(cena)

    painel_n7.ligar_corte("plano")
    _clicar_simples(painel_n7, 100, 100)
    _enviar_mouse(painel_n7, QEvent.MouseMove, 150, 150)
    assert cena.segmentos is not None and len(cena.segmentos) >= 1

    _enviar_tecla(painel_n7, Qt.Key_Escape)

    assert cena.planos == []
    assert painel_n7.estado_corte()["planos"] == []
    assert cena.segmentos is not None and len(cena.segmentos) == 0

    # Clique seguinte nao pode aproveitar o 1o ponto cancelado para gerar plano
    _clicar_simples(painel_n7, 200, 100)
    assert cena.planos == []


def test_ponto_recusado_raio_horizontal_ou_reta_curta_avisa_e_nao_muda_nada(painel_n7):
    cena = painel_n7._cena
    _configurar_pontos_validos(cena)

    # Raio horizontal sem acerto no modelo -> ponto_do_clique retorna None
    cena._mapa_raios[(50, 50)] = ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    cena._mapa_pontos[(50, 50)] = None

    # Ponto muito proximo do 1o ponto (distancia em planta < 0,01)
    cena._mapa_raios[(102, 100)] = _raio_para((10.0, 10.0, 10.0), (0.005, 1.0, 0.5))
    cena._mapa_pontos[(102, 100)] = (0.005, 1.0, 0.5)

    avisos = []
    painel_n7.aviso_estado.connect(lambda msg, _dur: avisos.append(msg))
    painel_n7.ligar_corte("plano")

    qtd_antes = len(avisos)
    _clicar_simples(painel_n7, 50, 50)
    assert len(avisos) > qtd_antes
    assert avisos[-1] and avisos[-1] != "Clique o segundo ponto"
    assert cena.planos == []

    # 1o ponto valido ainda e aceito normalmente
    _clicar_simples(painel_n7, 100, 100)
    assert avisos[-1] == "Clique o segundo ponto"

    # 2o clique com reta menor que 0,01 e recusado, avisa e preserva o 1o ponto
    qtd_antes = len(avisos)
    _clicar_simples(painel_n7, 102, 100)
    assert len(avisos) > qtd_antes
    assert bool(avisos[-1])
    assert cena.planos == []

    # 2o clique valido completa o plano usando o 1o ponto preservado
    _clicar_simples(painel_n7, 200, 100)
    assert len(cena.planos) == 1


def test_duplo_clique_nao_enquadra_no_modo_plano_aguardando_pontos(painel_n7):
    cena = painel_n7._cena
    _configurar_pontos_validos(cena)
    painel_n7.ligar_corte("plano")

    cam_antes = painel_n7.estado_camera()
    _enviar_mouse(painel_n7, QEvent.MouseButtonDblClick, 100, 100, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n7, QEvent.MouseButtonRelease, 100, 100, Qt.LeftButton, Qt.NoButton)
    _enviar_mouse(painel_n7, QEvent.MouseButtonDblClick, 100, 100, Qt.MiddleButton, Qt.MiddleButton)
    _enviar_mouse(painel_n7, QEvent.MouseButtonRelease, 100, 100, Qt.MiddleButton, Qt.NoButton)

    assert painel_n7.estado_camera() == cam_antes
    assert cena.cameras == []
    assert cena.selecionar_chamadas == []


def test_redefinir_apaga_plano_e_volta_a_esperar_dois_cliques(painel_n7):
    cena = painel_n7._cena
    _configurar_pontos_validos(cena)
    cena._mapa_raios[(220, 100)] = _raio_para((10.0, 10.0, 10.0), (0.0, 2.0, 0.5))
    cena._mapa_pontos[(220, 100)] = (0.0, 2.0, 0.5)

    avisos = []
    painel_n7.aviso_estado.connect(lambda msg, _dur: avisos.append(msg))
    painel_n7.ligar_corte("plano")
    _clicar_simples(painel_n7, 100, 100)
    _clicar_simples(painel_n7, 200, 100)
    assert len(cena.planos) == 1

    painel_n7.redefinir_corte()

    assert cena.planos == []
    assert painel_n7.estado_corte()["planos"] == []
    assert cena.segmentos is not None and len(cena.segmentos) == 0
    assert avisos[-1] == "Clique o primeiro ponto da linha de corte"

    _clicar_simples(painel_n7, 100, 100)
    _clicar_simples(painel_n7, 220, 100)
    assert len(cena.planos) == 1


def test_modo_caixa_continua_igual(painel_n7):
    cena = painel_n7._cena
    painel_n7.ligar_corte("caixa")

    mn_ini, mx_ini = corte_3d.caixa_inicial((0.0, 0.0, 0.0), (2.0, 2.0, 2.0))
    seg_esperados, _ = corte_3d.contorno_e_alcas(mn_ini, mx_ini, alca_ativa=None)
    assert len(cena.planos) == 6
    assert cena.segmentos is not None and len(cena.segmentos) == len(seg_esperados)

    # Clique fora de alca continua selecionando
    sels = []
    painel_n7.selecao_mudou.connect(sels.append)
    _clicar_simples(painel_n7, 300, 300)
    assert cena.selecionar_chamadas == [(300.0, 300.0)]
    assert sels == [("A" * 22,)]

    # Duplo clique sobre peca continua enquadrando no modo caixa
    cena.cameras.clear()
    cam_antes = painel_n7.estado_camera()
    _enviar_mouse(painel_n7, QEvent.MouseButtonDblClick, 300, 300, Qt.LeftButton, Qt.LeftButton)
    _enviar_mouse(painel_n7, QEvent.MouseButtonRelease, 300, 300, Qt.LeftButton, Qt.NoButton)
    assert len(cena.cameras) >= 1
    assert painel_n7._transicao is not None or painel_n7.estado_camera() != cam_antes
