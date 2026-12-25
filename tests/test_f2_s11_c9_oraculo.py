# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S11-C9 (só o autor do oráculo edita): Linha e Área 2D na aba de corte. [P] = escolha do oráculo.
Contas à mão. Corte com p1 = (0, 0), linha a θ graus, olhando para (-sen θ, cos θ), altura z de -5 a 8:
u = (cos θ, sen θ, 0), v = +z, origem (0, 0, -5). Ponto (u, v) da aba = mundo (u cos θ, u sen θ, v - 5).
O corte "Corte A" do `base` (test_f2_v2d_b3_oraculo): y = 0, x = -2 a 8, u = x + 2, v = z + 5.
A peça K cortada aparece em u 1..1,15 e v 5..7,8 (K_CORTE). A cena tem deslocamento (10, -20, 3): não pode entrar em (u, v).
Os cliques caem em pixel inteiro, daí a folga de 1,5 px = 0,03 m; gravado = relido vale a 1e-6."""
import math

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s11_c1_oraculo import mundo
from test_f2_s11_c5_oraculo import TERREO, escala, faz, mostra
from test_f2_v2d_b3_oraculo import (  # noqa: F401  (fixtures)
    A_, K_, _aguardar, _pastas_isoladas, base, carregar, clicar, completa, erros, esperar, janela7, novo_corte, peca)
from test_f2_v2d_c10b_oraculo import apertar, arrastar, passos, soltar

from openbim_app import desenho2d

MPP = 0.02
FOLGA = 1.5 * MPP
ANTIGA = "No corte dá para selecionar, mover e apagar. Para desenhar, abra uma planta."
RECUSADAS = ("medir", "copiar", "girar", "espelhar", "alinhar", "aparar_estender", "parede", "porta", "janela",
             "piso", "forro", "rodape", "pilar", "viga")
LINHA = ((2., 6.), (3., 6.), (3., 7.))
AREA = ((5., 6.), (6.5, 6.), (6.5, 7.), (5., 7.))  # 1,5 de largura, 1,0 de altura


def abrir(t, gid, nome="Corte A"):
    t.w.abrir_planta({"gid": gid, "nome": nome, "tipo": "CORTE", "escala": None})
    lig = t.w.ligacao_ativa()
    assert lig.gid == gid and _aguardar(lig.pronta, 15.0)
    completa(lig)
    lig.widget.definir_snaps_ativos(set())
    lig.widget.definir_vista((4.0, 8.0), MPP)
    return lig


def preparar(t):
    """Peças na cena (dão o deslocamento) e aba do Corte A."""
    t.A, t.K = peca(t), peca(t)
    carregar(t, {t.A: A_, t.K: K_})
    t.avisos = []
    t.v.aviso_estado.connect(lambda m, _ms: t.avisos.append(m))
    t.lig = abrir(t, t.gid)
    return t


@pytest.fixture
def aba(base):  # noqa: F811
    return preparar(base)


def lidos(t, gid=None):
    return desenho2d.ler_desenhos(t.w.projeto.sessao._arquivo, gid or t.lig.gid)


def armar(t, nome):
    t.w.coluna_ferramentas.escolher_ferramenta(nome)
    QApplication.processEvents()
    assert t.lig.ferramenta is not None and t.w.coluna_ferramentas.ferramenta() == nome, f"{nome} não armou no corte"


def desenhar(t, nome, pts, preenchimento=None):
    """Pela tela: ferramenta, cliques e Enter (linha) ou clique no 1º ponto (área). Devolve o GlobalId; solta a ferramenta."""
    armar(t, nome)
    if preenchimento:
        t.w.barra_desenho2d.escolher("preenchimento", preenchimento)
    antes = [d.guid for d in lidos(t)]
    for p in (pts if nome == "linha" else (*pts, pts[0])):
        clicar(t.lig, *p)
    if nome == "linha":
        QTest.keyClick(t.lig.widget, Qt.Key_Return)
    novos = [d.guid for d in lidos(t) if d.guid not in antes]
    assert len(novos) == 1, f"nada gravado; avisos: {t.avisos[-3:]}"
    t.w.coluna_ferramentas.escolher_ferramenta("selecionar")
    mostra(t.lig, *antes, *novos)
    return novos[0]


def uv(t, g):
    return np.array(next(d for d in lidos(t) if d.guid == g).pontos, float)


def relido(t, g):
    """A tela mostra o mesmo que está gravado, em (u, v), sem deslocamento de cena."""
    def bate():
        d = next((d for d in t.lig.widget._desenhos if d.guid == g), None)
        return d is not None and np.shape(d.pontos) == uv(t, g).shape and np.allclose(d.pontos, uv(t, g), atol=1e-6)
    assert _aguardar(bate, 10.0), f"na tela: {[d.pontos for d in t.lig.widget._desenhos]}; gravado: {uv(t, g)}"


def no_mundo(t, g, theta):
    """IFC cru: cada ponto gravado, no mundo, é (u cos θ, u sen θ, v - 5)."""
    f, k = t.w.projeto.sessao._arquivo, escala(t)
    c, s = math.cos(math.radians(theta)), math.sin(math.radians(theta))
    for i, (u, v) in enumerate(uv(t, g)):
        assert mundo(f, g, i, k) == pytest.approx((u * c, u * s, v - 5.0), abs=1e-6)


def arrasto(t, de, para):
    for gesto, onde in ((apertar, de), (arrastar, para), (soltar, para)):
        gesto(t.lig, *onde)


@pytest.mark.parametrize("theta", [0, 90, 180, 30])
def test_01_ponto_clicado_gravado_relido_e_arrasto_diagonal(base, erros, theta):  # noqa: F811
    t = preparar(base)
    c, s = math.cos(math.radians(theta)), math.sin(math.radians(theta))
    if theta:
        t.lig = abrir(t, novo_corte(t, p1=(0., 0.), p2=(8 * c, 8 * s), lado=(-s, c)), f"Corte {theta}")
    else:
        t.lig = abrir(t, novo_corte(t, p1=(0., 0.), p2=(8., 0.), lado=(0., 1.)), "Corte 0")
    linha, area = desenhar(t, "linha", LINHA), desenhar(t, "area", AREA, "solido")
    for g, pts in ((linha, LINHA), (area, AREA)):
        assert np.allclose(uv(t, g), pts, atol=FOLGA), "gravado diferente do clicado"
        relido(t, g)
        no_mundo(t, g, theta)
    assert np.ptp(uv(t, area), axis=0) == pytest.approx((1.5, 1.0), abs=2 * FOLGA)  # largura e altura

    # arrastar o desenho inteiro pelo meio de um trecho: (+1,0; +0,5) na tela
    clicar(t.lig, 2.5, 6.0)
    assert t.lig.widget.desenhos_selecionados() == (linha,)
    antes, n = uv(t, linha), passos(t)
    arrasto(t, (2.5, 6.0), (3.5, 6.5))
    assert passos(t) == n + 1 and np.allclose(uv(t, linha) - antes, (1.0, 0.5), atol=FOLGA)
    relido(t, linha)
    no_mundo(t, linha, theta)
    assert np.allclose(uv(t, area), AREA, atol=FOLGA), "o outro desenho não anda"

    # puxar um vértice em diagonal: só ele muda
    antes, n = uv(t, linha), passos(t)
    de = tuple(antes[0].tolist())
    arrasto(t, de, (de[0] - 0.5, de[1] + 1.0))
    assert passos(t) == n + 1
    assert np.allclose(uv(t, linha)[0] - antes[0], (-0.5, 1.0), atol=FOLGA) and np.allclose(uv(t, linha)[1:], antes[1:])
    relido(t, linha)
    no_mundo(t, linha, theta)
    assert erros == []


def test_02_desenho_so_no_corte_dono(aba, erros):  # noqa: F811
    t = aba
    g = desenhar(t, "linha", LINHA)
    outro = novo_corte(t)  # mesmo plano, outra vista
    planta = t.vistas[TERREO]["gid"]
    assert lidos(t, outro) == [] or lidos(t, outro) == ()
    assert [d.guid for d in lidos(t, planta)] == []
    lig_b = abrir(t, outro, "Corte B")
    assert lig_b.aguardar(15.0)
    QApplication.processEvents()
    assert list(lig_b.widget._desenhos) == []
    t.w.abrir_planta(t.vistas[TERREO])
    lig_p = t.w.ligacao_ativa()
    assert lig_p.aguardar(15.0) and lig_p.pronta()
    na_planta = faz(t, "criar_linha", planta, ((0., 0.), (1., 0.)), "fina")  # controle: a planta lê desenhos
    mostra(lig_p, na_planta)  # só o dela
    assert t.lig.aguardar(15.0)
    mostra(t.lig, g)
    assert erros == []


def test_03_mudar_profundidade_nao_move_desenhos(aba, erros):  # noqa: F811
    t = aba
    g = desenhar(t, "linha", LINHA)
    antes = uv(t, g)
    f, k = t.w.projeto.sessao._arquivo, escala(t)
    antes_mundo = [mundo(f, g, i, k) for i in range(len(antes))]
    assert t.w._gravar_profundidade(t.gid, 2.0)
    assert _aguardar(lambda: t.lig.quadro().profundidade == pytest.approx(2.0), 10.0)
    completa(t.lig)
    assert np.array_equal(uv(t, g), antes)
    assert [mundo(f, g, i, k) for i in range(len(antes))] == antes_mundo
    relido(t, g)
    assert erros == []


@pytest.mark.parametrize("gesto", ["arrastar", "mm"])
def test_04_mover_na_altura_nao_chama_o_motor_das_pecas(aba, erros, gesto):  # noqa: F811
    t = aba
    g = desenhar(t, "linha", LINHA)
    completa(t.lig)
    esperar(0.5)
    clicar(t.lig, 2.5, 6.0)
    antes, n = uv(t, g), passos(t)
    t.s.chamadas.clear()
    if gesto == "arrastar":
        arrasto(t, (2.5, 6.0), (2.5, 7.0))
    else:
        t.w._acionar_comando("mover")
        assert t.lig.ferramenta is not None, f"mover não armou: {t.avisos[-2:]}"
        clicar(t.lig, 4.0, 9.0)
        clicar(t.lig, 4.0, 10.0)
    assert passos(t) == n + 1 and np.allclose(uv(t, g) - antes, (0.0, 1.0), atol=FOLGA)
    relido(t, g)
    esperar(0.8)  # passa do ATRASO_VISTA_MS (300) da fase 2
    assert t.lig.aguardar(15.0) and not t.lig.simplificada() and t.s.chamadas == []
    assert erros == []


def escuro(t, u, v):
    """Menor claridade (0 a 255) numa janela de 5 x 5 px em volta de (u, v)."""
    QApplication.processEvents()
    im = t.lig.widget.grab().toImage()
    x, y = (round(c * im.devicePixelRatio()) for c in t.lig.widget.mundo_para_tela(u, v))
    return min(QColor(im.pixel(x + i, y + j)).lightness() for i in range(-2, 3) for j in range(-2, 3))


def test_05_mascara_cobre_o_corte(aba, erros):  # noqa: F811
    t = aba
    dentro, fora = (1.0, 6.0), (1.0, 7.3)  # borda esquerda da peça cortada (u = 1)
    assert escuro(t, *dentro) < 150 and escuro(t, *fora) < 150, "controle: a linha do corte está na tela"
    desenhar(t, "area", ((0.5, 5.5), (1.7, 5.5), (1.7, 6.5), (0.5, 6.5)), "mascara")
    assert escuro(t, *dentro) > 240, "a máscara não cobriu o corte"
    assert escuro(t, *fora) < 150 and erros == []


@pytest.mark.parametrize("nome", ["linha", "area"])
def test_06_linha_e_area_liberadas_pelo_botao_e_atalho(aba, nome):  # noqa: F811
    t = aba
    rev = t.w.projeto.historico.revisao
    for escolher in (t.w.coluna_ferramentas.escolher_ferramenta, t.w._acionar_comando):
        t.w.coluna_ferramentas.escolher_ferramenta("selecionar")
        t.avisos.clear()
        escolher(nome)
        QApplication.processEvents()
        assert t.lig.ferramenta is not None and t.w.coluna_ferramentas.ferramenta() == nome
        assert t.w.barra_desenho2d_visivel() and not any(a.startswith("No corte") for a in t.avisos)
    assert t.w.projeto.historico.revisao == rev


@pytest.mark.parametrize("nome", RECUSADAS)
def test_07_as_outras_seguem_recusadas_com_o_texto_novo(aba, nome):  # noqa: F811
    t = aba
    t.w.coluna_ferramentas.definir_medir_disponivel(True)  # o 3D falso não mede
    armar(t, "linha")  # a recusa também desarma a Linha
    rev = t.w.projeto.historico.revisao
    t.avisos.clear()
    t.w.coluna_ferramentas.escolher_ferramenta(nome)
    QApplication.processEvents()
    assert t.w.projeto.historico.revisao == rev and t.lig.ferramenta is None and not t.v.parede_ativa()
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar" and not t.w.barra_desenho2d_visivel()
    recusas = [a for a in t.avisos if a.startswith("No corte")]
    assert recusas and ANTIGA not in recusas
    texto = recusas[-1].lower()  # [P] diz que linha e área dão no corte e não manda abrir planta para desenhar
    assert "linha" in texto and "área" in texto and "para desenhar, abra uma planta" not in texto
