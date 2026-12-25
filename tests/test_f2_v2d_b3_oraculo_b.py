# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-V2D-B3, parte b (Opus; só o autor do oráculo edita): traço falso na moldura (item 1 da revisão do B2, em corte2d),
corridas, aba escondida, limpeza e fechar. Contrato: reports/F2-V2D/spec-b3.md; medidas e peças de prova na parte a."""
import threading

import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_v2d_b2_oraculo import cx, iguais, malha, quadro, ret, rodar
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    A2_, A_, B_, B_ATRAS_DE_A, B_ATRAS_DE_A2, B_LIVRE, K_, K_CORTE, _aguardar, _pastas_isoladas, base, carregar, completa,
    corte, cortada, erros, esperar, gravar, janela7, malhas, nova_ligacao, peca, trocar, vista)
from test_f2_v2d_c7_oraculo_b import vigiar

COTAS = [round(.07 * i, 2) for i in range(1, 100)]
EM_VISTA, NO_PLANO = (1, 2), (-1, 1)
# lado: (janela com o limite em c, peça que encosta nele por fora)
LADOS = {
    "esquerda": lambda c, y: ((c, 9., -5., 8.), cx(c - 1, c, *y, 0, 1)),
    "direita": lambda c, y: ((-9., c, -5., 8.), cx(c, c + 1, *y, 0, 1)),
    "baixo": lambda c, y: ((-9., 9., c, 20.), cx(0, 1, *y, c - 1, c)),
    "cima": lambda c, y: ((-9., 9., -5., c), cx(0, 1, *y, c, c + 1)),
}


# --- moldura (motor puro) ---
@pytest.mark.parametrize("y", [EM_VISTA, NO_PLANO], ids=["vista", "cortada"])
@pytest.mark.parametrize("lado", LADOS)
def test_01_encostada_por_fora_nao_deixa_traco_na_moldura(lado, y):
    sobra = []
    for c in COTAS:  # 0,7 e outras 47: a cota em float32 cai um fio para dentro
        jan, (v, t) = LADOS[lado](c, y)
        if rodar({"X": malha((v.astype(np.float32), t))}, quadro(janela=jan))["X"] is not None:
            sobra.append(c)
    assert sobra == [], f"{len(sobra)} de {len(COTAS)} cotas"


@pytest.mark.parametrize("y", [EM_VISTA, NO_PLANO], ids=["vista", "cortada"])
@pytest.mark.parametrize("lado", LADOS)
def test_02_encostada_em_cota_exata(lado, y):
    jan, m = LADOS[lado](8., y)
    assert rodar({"X": m}, quadro(janela=jan))["X"] is None


def test_03_quem_esta_dentro_nao_perde_nada():
    r = rodar({"encosta por dentro": cx(8, 10, 1, 2, 0, 1), "cortada por dentro": cx(8, 10, -1, 1, 2, 3),
               "entra 2 mm": cx(9.998, 11, 1, 2, 4, 5), "cortada 2 mm": cx(9.998, 11, -1, 1, 6, 7),
               "chapa fina": cx(1, 1.0005, 1, 2, 0, 1), "chapa fina cortada": cx(3, 3.0005, -1, 1, 0, 1)})
    iguais(r["encosta por dentro"]["ar"], ret(8, 0, 10, 1))  # a face em u = 10 é de verdade
    iguais(r["cortada por dentro"]["segs"], ret(8, 2, 10, 3))
    assert r["entra 2 mm"] is not None and len(r["cortada 2 mm"]["aneis"]) == 1
    assert r["chapa fina"] is not None and len(r["chapa fina cortada"]["aneis"]) == 1
    # folha sem espessura no meio da vista (malha aberta) continua sendo linha
    v = np.array([(2, -1, 0), (2, 1, 0), (2, 1, 2), (2, -1, 2)], float)
    iguais(rodar({"F": (v, np.array([(0, 1, 2), (0, 2, 3)]))})["F"]["segs"], [(2, 0, 2, 2)])


def test_04_planta_continua_com_a_hachura_clara_do_piso(janela7):
    """Guarda: passa hoje e tem de continuar. Desligar a hachura da silhueta vale só para o corte."""
    from openbim_app.planta2d.leve import CamadaLeve
    from openbim_app.planta2d.vista import VistaPlanta
    c = CamadaLeve("N", 1.2, (0., 3.))
    c.adicionar({"piso": malha(cx(0, 4, 0, 3, -.1, 0), eh_piso=True), "movel": malha(cx(1, 2, 1, 2, 0, .8))})
    w = VistaPlanta(c)
    w.resize(400, 300)
    assert {x.guid for x in w.comandos_desenho() if x.tipo == "hachura"} == {"piso"}
    w.deleteLater()


# --- corridas ---
def prender_fase_2(t, *chamadas):
    t.s.prender = lambda g: len(g) > 1
    for f in chamadas:
        f()
    assert _aguardar(t.s.presa.is_set, 15.0), "a fase 2 não começou"


def test_05_resultado_velho_nunca_pinta_por_cima_do_novo(corte, erros):
    t, lig = corte, corte.lig
    prender_fase_2(t, lambda: trocar(t, {t.A: A2_}))
    reg = vigiar(lig)
    final = cx(4, 5, 1, 1.2, 0, 2.8)
    trocar(t, {t.A: final})
    trocar(t, {}, [t.B])
    esperar(0.5)
    t.s.soltar.set()
    completa(lig)
    esperar(0.5)
    vista(lig, t.A, ret(6, 5, 7, 7.8))
    assert set(lig.camada.guids()) == {t.A, t.K}
    de_a = [np.allclose(cx_, (6, 5, 7, 7.8), atol=1e-4) for n, g, _, cx_ in reg if g == t.A and n == "_por"]
    assert True in de_a and all(de_a[de_a.index(True):]), "A voltou para o lugar velho"
    de_b = [n for n, g, *_ in reg if g == t.B]
    assert "_tirar" in de_b and "_por" not in de_b[de_b.index("_tirar"):], "B apagada voltou"
    assert all(tela for _, _, tela, _ in reg), "a camada só muda na tela"
    assert erros == []


def test_05b_passo_novo_nao_espera_a_fase_2_em_voo(corte, erros):
    """Sonda B0: a fase 2 de um projeto real leva de 5 a 10 s. A peça mexida tem de aparecer nesse meio-tempo."""
    t, lig = corte, corte.lig
    prender_fase_2(t, lambda: trocar(t, {t.A: A2_}))
    trocar(t, {t.A: cx(4, 6, 1, 1.2, 0, 2.8)})
    trocar(t, {}, [t.K])
    assert _aguardar(lambda: t.K not in lig.camada.guids() and np.allclose(lig.camada.peca(t.A).caixa, (6, 5, 8, 7.8), atol=1e-4), 5.0)
    assert t.s.presa.is_set() and not t.s.soltar.is_set() and lig.simplificada()
    t.s.soltar.set()
    vista(completa(lig), t.A, ret(6, 5, 8, 7.8))
    assert t.K not in lig.camada.guids() and erros == []


def test_06_pedido_velho_na_fila_nem_e_calculado(corte):
    t, lig, s = corte, corte.lig, corte.s
    prender_fase_2(t, lambda: trocar(t, {t.A: A2_}))
    for m in (cx(3, 7, 1, 1.2, 0, 2.8), cx(4, 6, 1, 1.2, 0, 2.8)):
        trocar(t, {t.A: m})
        esperar(0.5)  # passa dos 300 ms: cada um chega a pedir a sua fase 2
    s.soltar.set()
    completa(lig)
    assert sum(len(g) > 1 for g in s.chamadas) == 2, "a presa e a última"
    vista(lig, t.A, ret(6, 5, 8, 7.8))
    vista(lig, t.B, [(3, 5, 6, 5), (3, 5, 3, 7.8), (3, 7.8, 6, 7.8)])


def test_07_aba_escondida_nao_calcula_e_refaz_ao_voltar(corte, erros):
    t, lig, w = corte, corte.lig, corte.w
    w.abas.barra.setCurrentIndex(0)
    assert not lig.widget.isVisible()
    trocar(t, {t.A: A2_})
    trocar(t, {}, [t.K])
    esperar(0.8)
    assert t.s.chamadas == [] and lig.simplificada()
    w.abas.barra.setCurrentIndex(w.abas.indice_da_vista(t.gid))
    completa(lig)
    vista(lig, t.A, ret(4, 5, 8, 7.8))
    vista(lig, t.B, B_ATRAS_DE_A2)
    assert t.K not in lig.camada.guids()
    assert t.s.chamadas[-1] == {t.A, t.B}
    n = len(t.s.chamadas)
    w.abas.barra.setCurrentIndex(0)
    w.abas.barra.setCurrentIndex(w.abas.indice_da_vista(t.gid))
    esperar(0.6)
    assert len(t.s.chamadas) == n, "nada mudou: voltar não recalcula"
    t.v.definir_ocultos((t.A,))
    w.abas.barra.setCurrentIndex(0)  # escondida com a fase 2 armada
    esperar(0.8)
    assert not any(len(g) > 0 for g in t.s.chamadas[n:]) and lig.simplificada()
    w.abas.barra.setCurrentIndex(w.abas.indice_da_vista(t.gid))
    vista(completa(lig), t.B, B_LIVRE)
    assert erros == []


def test_08_troca_e_volta_antes_dos_300_ms(corte):
    t, lig = corte, corte.lig
    trocar(t, {t.A: A2_})
    t.w.abas.barra.setCurrentIndex(0)
    t.w.abas.barra.setCurrentIndex(t.w.abas.indice_da_vista(t.gid))
    vista(completa(lig), t.B, B_ATRAS_DE_A2)
    vista(lig, t.A, ret(4, 5, 8, 7.8))


def test_09_limpeza_descarta_calculo_em_voo_e_fase_2_armada(corte, erros):
    t, lig, s = corte, corte.lig, corte.s
    prender_fase_2(t, lambda: trocar(t, {t.A: A2_}))
    t.v.definir_ocultos((t.B,))  # arma outra fase 2
    t.v.limpar()
    QApplication.processEvents()
    assert lig.camada.guids() == []
    s.chamadas.clear()
    s.soltar.set()
    esperar(0.8)
    assert lig.camada.guids() == [] and not any(s.chamadas), "nada do modelo velho volta nem é calculado"
    novo = (-3., 4., 1.)  # a recarga pode mudar o deslocamento: o quadro é relido
    t.v._adaptador.deslocamento = np.array(novo)
    t.v.adicionar_lote(malhas({t.A: A_, t.B: B_, t.K: K_}, novo))
    completa(lig)
    assert tuple(lig.quadro().origem) == pytest.approx((1, -4, -6), abs=1e-6)
    vista(lig, t.A, ret(2, 5, 6, 7.8))
    vista(lig, t.B, B_ATRAS_DE_A)
    cortada(lig, t.K, K_CORTE)
    assert erros == []


def test_10_fechar_com_calculo_em_voo(base, erros):
    t, w = base, base.w
    a, b = peca(t), peca(t)
    carregar(t, {a: A_, b: B_})
    antes = set(threading.enumerate())
    lig = nova_ligacao(t, t.gid)
    completa(lig)
    fios = [x for x in threading.enumerate() if x not in antes]
    widget = lig.widget
    prender_fase_2(t, lambda: trocar(t, {a: A2_}))
    reg = vigiar(lig)
    assert w.fechar_aba(w.abas.indice_da_vista(t.gid))
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    assert not shiboken6.isValid(widget) and not lig.aberta() and w.ligacao_planta(t.gid) is None
    t.s.soltar.set()
    trocar(t, {a: A_})  # o 3D segue sem ela
    esperar(0.8)
    assert reg == [] and erros == []
    assert _aguardar(lambda: not any(x.is_alive() for x in fios), 5.0), "fechar mata a thread de fundo"


def test_11_vista_que_nao_e_corte_nao_quebra(base, erros):
    t = base
    a = peca(t)
    carregar(t, {a: A_})
    lig = nova_ligacao(t, t.vistas["Planta Térreo"]["gid"])  # ler_quadro recusa
    esperar(0.8)
    assert lig.aberta() and not lig.pronta() and lig.quadro() is None and lig.camada.guids() == []
    trocar(t, {a: A2_})
    esperar(0.5)
    lig.fechar()
    assert erros == []


def test_12_peca_que_sai_e_que_entra_no_bloco(corte):
    t, lig = corte, corte.lig
    trocar(t, {t.A: cx(0, 4, 6, 6.2, 0, 2.8)})  # além da profundidade
    vista(completa(lig), t.B, B_LIVRE)
    assert t.A not in lig.camada.guids()
    trocar(t, {t.A: A_})
    vista(completa(lig), t.B, B_ATRAS_DE_A)
    vista(lig, t.A, ret(2, 5, 6, 7.8))
