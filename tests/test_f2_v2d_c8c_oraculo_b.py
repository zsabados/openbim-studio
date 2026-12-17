# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-V2D-A-C8c, parte b (so o autor do oraculo edita): pedido 800 ms depois do ultimo passo, falha, SVG invalido,
incompleto, completo.ler fora da tela, duas abas, limpeza, fechar a aba cancela, gerente real por padrao.
Contrato: docs/state/reports/F2-V2D/C8c-api-oraculo.md; helpers na parte a.
Hoje: falha no monkeypatch de w.gerente_planta (AttributeError) ou em lig.simplificada / ATRASO_COMPLETO_MS."""
import math
import threading
import time

import numpy as np
import pytest
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_v2d_c8c_oraculo import (DESL, TOL, _pastas_isoladas, caixa_mundo, abrir, aviso_visivel, com_cena,  # noqa: F401
                                     completo_de, erros, janela8, leve_de, ligar_cena, mover, parede, svg_de)


def _quieto(ger, gid, n, s=1.2):
    """Espera s segundos processando eventos e confere que a vista tem n pedidos."""
    QTest.qWait(int(s * 1000))
    return len(ger.da_vista(gid)) == n


@pytest.mark.parametrize("modo", ["sem cena", "com cena"])
def test_01_tres_passos_em_meio_segundo_dao_um_pedido_800_ms_depois_do_ultimo(janela8, monkeypatch, modo, erros):
    from openbim_app.planta2d import ligacao
    assert ligacao.ATRASO_COMPLETO_MS == 800
    t, ger, h = janela8, janela8.ger, janela8.w.projeto.historico
    if modo == "com cena":
        ligar_cena(t, monkeypatch)
    lig = abrir(t)
    assert len(ger.da_vista(lig.gid)) == 1, "1 pedido ao abrir"
    t.A = parede(t, (0.0, 0.0), (4.0, 0.0))
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0) and _quieto(ger, lig.gid, 2), "criar parede = 1 passo = 1 pedido"
    marcas = []  # inicio de cada passo
    for i in range(3):
        if i:
            QTest.qWait(120)
        marcas.append(time.monotonic())
        mover(t, [t.A], 0.1)
    assert time.monotonic() - marcas[0] <= 0.5, f"pre-condicao: 3 passos em 500 ms ({time.monotonic() - marcas[0]:.3f} s)"
    QTest.qWait(400)
    assert len(ger.da_vista(lig.gid)) == 2, "400 ms depois do ultimo passo: ainda nenhum pedido (espera 800 ms)"
    assert _aguardar(lambda: len(ger.da_vista(lig.gid)) == 3, 5.0), "pedido depois da espera"
    assert _quieto(ger, lig.gid, 3), "3 passos seguidos = 1 pedido so"
    p = ger.da_vista(lig.gid)[2]
    assert p.t - marcas[-1] >= 0.75, f"pedido {p.t - marcas[-1]:.3f} s depois do inicio do ultimo passo (espera conta do ultimo)"
    assert p.revisao == h.revisao, "o pedido leva a revisao de depois dos 3 passos"
    assert p.leitura == t.w.projeto.sessao.ler and p.caminho_ifc is None
    assert erros == []


def test_02_falha_do_gerente_fica_o_leve_com_aviso(com_cena, erros):
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    (p0,) = ger.da_vista(lig.gid)
    ger.falhar(p0)
    assert lig.aguardar(15.0)
    assert completo_de(lig) == [] and leve_de(lig, t.A) and leve_de(lig, t.B)
    assert lig.simplificada() and aviso_visivel(w)
    w.abas.barra.setCurrentIndex(w.abas.indice_3d())
    QApplication.processEvents()
    assert not aviso_visivel(w), "aba 3D na frente: o aviso e so da planta"
    w.abas.barra.setCurrentIndex(w.abas.indice_da_vista(lig.gid))
    QApplication.processEvents()
    assert aviso_visivel(w)
    mover(t, [t.B], 0.2)  # passo -> novo pedido
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert _aguardar(lambda: len(ger.da_vista(lig.gid)) == 2, 5.0)
    p1 = ger.da_vista(lig.gid)[1]
    ger.responder(p1, svg_de(lig))
    assert lig.aguardar(15.0) and completo_de(lig, t.A) and not lig.simplificada() and not aviso_visivel(w)
    assert completo_de(lig, t.B) and leve_de(lig, t.B) == [], "B mudou antes do pedido p1: o completo p1 vale para ela"
    mover(t, [t.B], 0.2)
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert _aguardar(lambda: len(ger.da_vista(lig.gid)) == 3, 5.0)
    ger.falhar(ger.da_vista(lig.gid)[2])
    assert lig.aguardar(15.0)
    assert completo_de(lig) == [] and leve_de(lig, t.A) and leve_de(lig, t.B), "falha depois de um completo: fica o leve"
    assert lig.simplificada() and aviso_visivel(w)
    assert erros == []


def test_03_svg_invalido_vira_falha_sem_excecao(com_cena, erros):
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    (p0,) = ger.da_vista(lig.gid)
    ruim = '<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>' + svg_de(lig).replace("</svg>", "<text>&x;</text></svg>")
    ger.responder(p0, ruim)
    assert lig.aguardar(15.0)
    assert completo_de(lig) == [] and leve_de(lig, t.A) and leve_de(lig, t.B)
    assert lig.simplificada() and aviso_visivel(w)
    assert erros == []


@pytest.mark.parametrize("marca", ["dados", "svg"])
def test_04_incompleto_usa_os_grupos_presentes_e_mantem_o_leve_nos_que_faltam(com_cena, marca, erros):
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    (p0,) = ger.da_vista(lig.gid)
    if marca == "dados":
        ger.responder(p0, svg_de(lig, [t.A]), incompleta=True)
    else:
        ger.responder(p0, svg_de(lig, [t.A], raiz=' data-obim-incompleta="1"'))
    assert lig.aguardar(15.0)
    assert completo_de(lig, t.A) and leve_de(lig, t.A) == [], "grupo presente: completo"
    assert completo_de(lig, t.B) == [] and leve_de(lig, t.B), "faltante: fica o leve"
    assert lig.simplificada() and aviso_visivel(w)
    assert erros == []


def test_05_completo_ler_fora_da_tela_com_o_svg_bruto_e_desl_2(com_cena, monkeypatch, erros):
    from openbim_app.planta2d import completo
    t, lig, ger = com_cena, com_cena.lig, com_cena.ger
    original, chamadas = completo.ler, []

    def espiao(svg, deslocamento=(0.0, 0.0)):
        chamadas.append((threading.current_thread() is threading.main_thread(), svg, tuple(deslocamento)))
        return original(svg, deslocamento)
    monkeypatch.setattr(completo, "ler", espiao)
    (p0,) = ger.da_vista(lig.gid)
    svg = svg_de(lig)
    ger.responder(p0, svg)
    assert lig.aguardar(15.0) and completo_de(lig, t.A)
    assert len(chamadas) == 1, "1 leitura por chegada (chamar completo.ler pelo modulo)"
    na_tela, lido, desl = chamadas[0]
    assert not na_tela, "completo.ler nunca na thread da tela (SVG grande leva segundos)"
    assert lido is svg, "le so o SVG bruto do gerente (nada de arquivo, estilo ou normalizado)"
    assert len(desl) == 2 and desl == pytest.approx(DESL[:2]), "deslocamento = desl[:2] da camada"
    assert erros == []


def test_06_cada_aba_so_aceita_o_seu_pedido_e_a_limpeza_tira_o_completo(com_cena, erros):
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    (p_ter,) = ger.da_vista(lig.gid)
    lig_cob = abrir(t, "Planta Cobertura")
    (p_cob,) = ger.da_vista(lig_cob.gid)
    ger.responder(p_cob, svg_de(lig))  # SVG com as pecas do Terreo, mas chave da Cobertura
    assert lig.aguardar(15.0) and lig_cob.aguardar(15.0)
    assert completo_de(lig) == [] and lig.simplificada(), "o Terreo nao pega o pronto da Cobertura"
    ger.responder(p_ter, svg_de(lig))
    assert lig.aguardar(15.0) and completo_de(lig, t.A) and not lig.simplificada()
    t.v.limpar()
    assert lig.aguardar(15.0)
    assert completo_de(lig) == [] and lig.simplificada(), "recarga inteira (cena_limpa): o completo sai junto do leve"
    assert erros == []


def _apagar_adiados():
    for _ in range(3):
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QTest.qWait(20)


@pytest.mark.parametrize("jeito", ["X da aba", "fechar_aba", "fechar tudo"])
def test_07_fechar_a_aba_cancela_o_pedido_e_a_espera(com_cena, jeito, erros):
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    gid = lig.gid
    (p0,) = ger.da_vista(gid)
    mover(t, [t.A], 0.3)  # espera de 800 ms correndo
    assert w.aguardar_3d(15.0)
    {"X da aba": lambda: w.abas.barra.tabCloseRequested.emit(w.abas.indice_da_vista(gid)),
     "fechar_aba": lambda: w.fechar_aba(w.abas.indice_da_vista(gid)),
     "fechar tudo": lambda: (w._fechar_ligacoes(), w.abas.fechar_plantas())}[jeito]()
    _apagar_adiados()
    assert w.ligacao_planta(gid) is None
    assert p0.chave in ger.cancelados, "fechar a aba cancela o pedido em voo"
    assert _quieto(ger, gid, 1), "fechar a aba para a espera: nenhum pedido depois"
    ger.responder(p0, "<svg/>")  # chegada atrasada: ninguem escuta, nada quebra
    QTest.qWait(50)
    assert not aviso_visivel(w)
    assert erros == []


def test_08_gerente_real_por_padrao(janela8):
    from openbim_app.desenho.gerente import GerenteDesenho
    from openbim_app.main_window import MainWindow
    w = janela8.w
    real = MainWindow.gerente_planta(w)  # o da classe (a fixture trocou o da instancia)
    assert isinstance(real, GerenteDesenho) and MainWindow.gerente_planta(w) is real, "um GerenteDesenho por janela"


def test_09_recarga_inteira_com_a_planta_aberta_nao_deixa_ligacao_velha(com_cena, erros):
    """LOTE_OPUS_V2D2 e C8a-api 7: depois da recarga inteira do 3D a janela tem so a ligacao viva da aba, e o completo
    pedido depois do passo seguinte ainda e aplicado nela."""
    import shiboken6
    t, lig, ger, w = com_cena, com_cena.lig, com_cena.ger, com_cena.w
    (p0,) = ger.da_vista(lig.gid)
    ger.responder(p0, svg_de(lig))
    assert lig.aguardar(15.0) and completo_de(lig, t.A)
    w._recarga_inteira(w.projeto)
    assert _aguardar(lambda: w._grav_cancel is None and not w.viewport_3d.carga_em_curso(), 15.0)
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert list(w._ligacoes.items()) == [(lig.gid, lig)] and shiboken6.isValid(lig) and lig.aberta()
    assert w.ligacao_planta(lig.gid) is lig
    mover(t, [t.A], 0.2)
    assert w.aguardar_3d(15.0) and lig.aguardar(15.0)
    assert _aguardar(lambda: len(ger.da_vista(lig.gid)) == 2, 5.0)
    p1 = ger.da_vista(lig.gid)[1]
    assert p1.revisao == w.projeto.historico.revisao
    ger.responder(p1, svg_de(lig))
    assert lig.aguardar(15.0) and completo_de(lig, t.A) and completo_de(lig, t.B) and not lig.simplificada()
    assert erros == []


def _octogono(guid, cx, cy, r=0.5):
    pts = [(cx + r * math.cos(k * math.pi / 4) + DESL[0], -(cy + r * math.sin(k * math.pi / 4) + DESL[1])) for k in range(8)]
    return f'<g class="IfcFurniture" ifc:guid="{guid}"><path d="M' + " L".join(f"{x!r},{y!r}" for x, y in pts) + ' Z"/></g>'


def test_10_chegada_do_completo_nao_segura_a_tela_mais_de_100_ms(com_cena, erros):
    """Spec 6.5 e LOTE_OPUS_V2D2: maior intervalo da thread da tela durante a chegada e a troca <= 100 ms. SVG com 600
    octogonos so do completo (4800 segmentos, varias vezes os caminhos de uma casa de 200 m2) + as pecas da camada."""
    t, lig, ger = com_cena, com_cena.lig, com_cena.ger
    (p0,) = ger.da_vista(lig.gid)
    svg = svg_de(lig, extra="".join(_octogono(f"Z{i:021d}", 20.0 + (i % 30) * 1.5, (i // 30) * 1.5) for i in range(600)))
    marcas, bat = [], QTimer()
    bat.setTimerType(Qt.TimerType.PreciseTimer)
    bat.timeout.connect(lambda: marcas.append(time.perf_counter()))
    bat.start(5)
    QTest.qWait(30)
    ger.responder(p0, svg)
    assert lig.aguardar(15.0)
    QTest.qWait(100)  # pintura depois da troca
    bat.stop()
    assert len(completo_de(lig)) >= 600 * 8
    maior = max(b - a for a, b in zip(marcas, marcas[1:]))
    assert maior <= 0.100, f"a tela ficou parada {maior * 1000:.0f} ms na chegada do completo"
    assert erros == []


def test_11_lote_perdido_o_completo_seguinte_repara(com_cena, monkeypatch, erros):
    """LOTE_OPUS_V2D2: o lote do passo se perde (leitura falha no fundo); o completo pedido 800 ms depois mostra A certa."""
    from openbim_app.planta2d import ligacao
    t, lig, ger = com_cena, com_cena.lig, com_cena.ger
    original, falhas = ligacao.niveis_das_pecas, []

    def falha_uma_vez(*a, **k):
        if not falhas:
            falhas.append(1)
            raise RuntimeError("leitura ocupada (simulada)")
        return original(*a, **k)
    caixa_A0 = lig.camada.peca(t.A).caixa
    svg_novo = svg_de(lig, mover={t.A: (0.5, 0.0)})  # estado do modelo depois do passo
    monkeypatch.setattr(ligacao, "niveis_das_pecas", falha_uma_vez)
    mover(t, [t.A], 0.5)
    assert t.w.aguardar_3d(15.0) and lig.aguardar(15.0) and falhas
    assert np.allclose(lig.camada.peca(t.A).caixa, caixa_A0), "pre-condicao: o lote se perdeu, A leve ficou velha"
    assert _aguardar(lambda: len(ger.da_vista(lig.gid)) == 2, 5.0), "pedido 800 ms depois do passo"
    p1 = ger.da_vista(lig.gid)[1]
    ger.responder(p1, svg_novo)
    assert lig.aguardar(15.0)
    a = completo_de(lig, t.A)
    assert a and np.allclose(caixa_mundo(lig, a), np.add(caixa_A0, (0.5, 0.0, 0.5, 0.0)), atol=TOL), "o completo repara"
    assert leve_de(lig, t.A) == [] and completo_de(lig, t.B)
    assert [e for e in erros if "simulada" not in str(e)] == []
