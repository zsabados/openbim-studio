# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oráculo F2-S11-C7 (Opus; só o autor do oráculo edita): selecionar, mover, copiar e apagar desenhos 2D na planta. [P] = escolha do oráculo.
Observação: desenho marcado ou sob o cursor aparece em `lig.widget.comandos_desenho()` como "selecao" / "preselecao" com o GlobalId dele; no arrasto, "fantasma".
Seleção de desenho é da aba e nunca se mistura com a de peças: `widget.selecionados()` e `viewport_3d.guids_selecionados()` seguem só de peças.
Ordem do clique: borda do desenho (5 px), peças, dentro da área. Vetor: tela -> mundo -> eixos (u, v) da vista, que pode estar girada.
Cena (com_cena): paredes A e B, na tela em x de -10 a -6 e y = 20 e y = 23. O test_00 prova os gestos com a parede A e já passa hoje."""
import threading

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar
from test_f2_s03_c2_oraculo import novo  # noqa: F401  (fixture)
from test_f2_s11_c1_oraculo import forma, girar, mundo
from test_f2_s11_c5_oraculo import TERREO, escala, faz, mostra
from test_f2_v2d_c10b_oraculo import apertar, arrastar, passos, soltar
from test_f2_v2d_c8c_oraculo import (  # noqa: F401  (fixtures)
    _pastas_isoladas, abrir, com_cena, erros, janela8)

from openbim_app.planta2d import desenho2d_camada

NADA, CTRL, SHIFT = (getattr(Qt.KeyboardModifier, m + "Modifier") for m in ("No", "Control", "Shift"))
MPP, VETOR = 0.02, (1.0, 0.5)
LINHA, OUTRA = ((-9., 21.), (-7., 21.)), ((-9., 22.), (-7., 22.))  # entre as paredes
QUADRO = ((-5., 20.5), (-4., 20.5), (-4., 21.5), (-5., 21.5))  # longe das paredes


@pytest.fixture
def t(com_cena):  # noqa: F811
    com_cena.avisos = []
    com_cena.v.aviso_estado.connect(lambda s, _ms: com_cena.avisos.append(s))
    com_cena.lig.widget.definir_snaps_ativos(set())
    com_cena.lig.widget.definir_vista((-7.0, 21.5), MPP)
    return com_cena


def criar(t, pts, tipo=None):
    """Linha (ou área, com `tipo` = preenchimento) nos pontos da tela; devolve o GlobalId já pintado."""
    dx, dy = t.lig._desl_3d()[:2]
    with t.w.projeto.sessao.ler() as a:
        uv = desenho2d_camada.para_vista(a, t.lig.gid, [(x + dx, y + dy) for x, y in pts])
    antes = [d.guid for d in t.lig.widget._desenhos]
    g = faz(t, "criar_area", t.lig.gid, uv, tipo, "fina") if tipo else faz(t, "criar_linha", t.lig.gid, uv, "fina")
    mostra(t.lig, *antes, g)
    return g


def clicar(t, x, y, mods=NADA):
    px, py = t.lig.widget.mundo_para_tela(x, y)
    QTest.mouseClick(t.lig.widget, Qt.MouseButton.LeftButton, mods, QPoint(round(px), round(py)))
    QApplication.processEvents()


def caixa(t, p, q, mods=NADA):  # aperta em p e solta em q: caixa no vazio, arrasto no que está marcado
    for gesto, onde in ((apertar, p), (arrastar, q), (soltar, q)):
        gesto(t.lig, *onde, mods)


def marcados(t, tipo="selecao"):
    return {c.guid for c in t.lig.widget.comandos_desenho() if c.tipo == tipo}


def so_desenhos(t, *guids, em=None):  # em: clica ali antes
    if em:
        clicar(t, *em)
    assert marcados(t) == set(guids) and t.v.guids_selecionados() == () and t.lig.widget.selecionados() == ()


def so_pecas(t, *guids, em=None):
    if em:
        clicar(t, *em)
    assert marcados(t) == set(guids) and set(t.v.guids_selecionados()) == set(guids)


def no_mundo(t, g):  # pontos lidos crus do IFC, em metros
    f, k = t.w.projeto.sessao._arquivo, escala(t)
    return np.array([mundo(f, g, i, k)[:2] for i in range(len(forma(f, g)[1].Points))])


def existe(t, *guids):
    return {d.guid for d in desenho2d_camada.desenho2d.ler_desenhos(t.w.projeto.sessao._arquivo, t.lig.gid)} == set(guids)


def test_00_controle_os_gestos_valem_para_a_parede(t, erros):  # noqa: F811
    so_pecas(t, t.A, em=(-8, 20))
    n = passos(t)
    caixa(t, (-8, 20), (-7, 20.5))
    caixa(t, (-11, 22), (-5, 24))
    so_pecas(t, t.B)
    t.w._acionar_comando("mover")
    clicar(t, -8, 21)
    clicar(t, -7, 21)
    assert passos(t) == n + 2 and erros == []


def test_01_borda_ganha_da_peca_e_dentro_da_area_so_depois_dela(t, erros):  # noqa: F811
    corta = criar(t, ((-9., 19.), (-9., 21.)))  # cruza a parede A
    so_desenhos(t, corta, em=(-9, 20))
    cobre = criar(t, ((-8.5, 19.), (-6.5, 19.), (-6.5, 21.), (-8.5, 21.)), "mascara")
    so_pecas(t, t.A, em=(-7.5, 20))  # dentro da área, em cima da parede
    QTest.keyClick(t.lig.widget, Qt.Key_Tab)
    assert marcados(t, "preselecao") == {cobre}
    so_desenhos(t, cobre, em=(-7.5, 20))
    so_desenhos(t, em=(-3, 24))
    so_desenhos(t, cobre, em=(-7.5, 20.6))  # dentro, sem peça embaixo
    assert "Sem desenho no 3D" not in t.avisos and erros == []


def test_02_linha_nao_tem_dentro_nem_lado_de_fechar_e_o_mais_novo_ganha(t):
    aberta = criar(t, ((-5., 20.), (-5., 21.), (-4., 21.), (-4., 20.)))
    fechada = criar(t, ((-5., 22.), (-4., 22.), (-4., 23.), (-5., 23.), (-5., 22.)))
    for borda, vazio, g in (((-5, 20.5), (-4.5, 20), aberta), ((-4, 22.5), (-4.5, 22.5), fechada)):
        so_desenhos(t, g, em=borda)
        so_desenhos(t, em=vazio)
    criar(t, ((-3., 20.), (-2., 20.), (-2., 21.), (-3., 21.)), "solido")
    nova = criar(t, ((-2.8, 20.2), (-1.8, 20.2), (-1.8, 21.2), (-2.8, 21.2)), "solido")
    so_desenhos(t, nova, em=(-2.4, 20.6))  # dentro das duas: a que se vê por cima


def test_03_ctrl_soma_e_pecas_e_desenhos_nunca_juntos(t):
    a, b = criar(t, LINHA), criar(t, OUTRA)
    clicar(t, -8, 21)
    so_desenhos(t, a, b, em=(-8, 22, CTRL))
    so_desenhos(t, b, em=(-8, 21, CTRL))
    so_pecas(t, t.A, em=(-8, 20))
    so_desenhos(t, b, em=(-8, 22))
    so_pecas(t, t.A, em=(-8, 20, CTRL))  # Ctrl na outra espécie troca, não mistura [P]
    so_desenhos(t, a, em=(-8, 21, CTRL))
    t.v.definir_selecao((t.B,))  # árvore ou 3D
    so_pecas(t, t.B)


def test_04_caixa_pega_pecas_e_so_sem_nenhuma_pega_desenhos(t):
    a, b = criar(t, LINHA), criar(t, OUTRA)
    caixa(t, (-10.5, 20.7), (-5.5, 22.3))  # janela: as duas inteiras
    so_desenhos(t, a, b)
    caixa(t, (-10.5, 20.7), (-8, 21.3))  # janela: a linha não cabe inteira
    so_desenhos(t)
    caixa(t, (-8, 21.3), (-10.5, 20.7))  # cruzando: basta tocar
    so_desenhos(t, a)
    caixa(t, (-10.5, 21.7), (-5.5, 22.3), CTRL)
    so_desenhos(t, a, b)
    caixa(t, (-10.5, 19.5), (-5.5, 22.3))  # parede A e as linhas
    so_pecas(t, t.A)
    caixa(t, (-10.5, 21.7), (-5.5, 22.3), CTRL)  # a caixa não tem peça, embora haja peça marcada
    so_desenhos(t, b)


def test_05_delete_apaga_so_o_desenho_em_1_passo_e_desfaz(t):
    a, b, c = criar(t, LINHA), criar(t, OUTRA), criar(t, QUADRO, "solido")
    assert not t.w.action_apagar.isEnabled()
    clicar(t, -8, 21)  # sem peça antes: o 3D não emite selecao_mudou
    assert t.w.action_apagar.isEnabled()
    so_pecas(t, t.A, em=(-8, 20))
    clicar(t, -8, 21)
    so_desenhos(t, a, c, em=(-4.5, 21, CTRL))
    n = passos(t)
    t.w.action_apagar.trigger()
    assert marcados(t) == set() and not t.w.action_apagar.isEnabled()  # já, sem esperar a releitura
    t.w.apagar_selecao()
    assert passos(t) == n + 1 and existe(t, b) and t.w.projeto.sessao._arquivo.by_guid(t.A)
    t.w.desfazer_global()
    mostra(t.lig, a, b, c)


@pytest.mark.parametrize("giro", [False, True], ids=["reta", "girada"])
@pytest.mark.parametrize("gesto", ["arrastar", "mover", "copiar"])
def test_06_arrastar_mm_e_cc_gravam_1_passo_com_o_vetor_certo(t, erros, gesto, giro):  # noqa: F811
    pr = t.w.projeto
    if giro:  # eixos da vista girados 90 graus e outra origem
        with pr.sessao.escrever() as e, pr.historico.transacao(e):
            girar(e.arquivo, e.arquivo.by_guid(t.lig.gid), 1000, (3000., -2000., 0.), (0., 0., 1.), (0., 1., 0.))
    a, c, fica = criar(t, LINHA), criar(t, QUADRO, "solido"), criar(t, OUTRA)
    clicar(t, -8, 21)
    so_desenhos(t, a, c, em=(-4.5, 21, CTRL))
    antes, n = {g: no_mundo(t, g) for g in (a, c, fica)}, passos(t)
    if gesto == "arrastar":
        caixa(t, (-8, 21), (-7, 21.5))
    else:
        t.w._acionar_comando(gesto)
        assert t.lig.ferramenta is not None and not t.v.parede_ativa()
        clicar(t, -5, 23)
        clicar(t, -5 + VETOR[0], 23 + VETOR[1])
        assert t.lig.ferramenta is None
    assert passos(t) == n + 1
    if gesto == "copiar":
        assert _aguardar(lambda: len(t.lig.widget._desenhos) == 5, 10.0)
        novos = [d.guid for d in t.lig.widget._desenhos[3:]]
        assert all(np.allclose(no_mundo(t, g), antes[g]) for g in antes)
    else:
        novos = [a, c]
        mostra(t.lig, a, c, fica)
        assert np.allclose(no_mundo(t, fica), antes[fica]) and marcados(t) == {a, c}  # continua marcado para o próximo ajuste
    for velho, g in zip((a, c), novos):
        assert np.allclose(no_mundo(t, g) - antes[velho], VETOR, atol=1.5 * MPP), "vetor da tela, nos eixos do mundo"
    t.w.desfazer_global()
    mostra(t.lig, a, c, fica)
    assert all(np.allclose(no_mundo(t, g), antes[g]) for g in antes) and erros == []


@pytest.mark.parametrize("comando", ["mover", "copiar"])
def test_07_mm_e_cc_sem_selecao_aceitam_desenho_e_enter(t, comando):
    a = criar(t, LINHA)
    n = passos(t)
    t.w._acionar_comando(comando)
    so_desenhos(t, a, em=(-8, 21))
    QTest.keyClick(t.lig.widget, Qt.Key_Return)
    clicar(t, -5, 23)
    clicar(t, -4, 23)
    assert passos(t) == n + 1
    assert _aguardar(lambda: len(t.lig.widget._desenhos) == (2 if comando == "copiar" else 1), 10.0)


def test_08_arrasto_com_shift_esc_ima_edicao_desligada_e_modelo_ocupado(t, monkeypatch, erros):  # noqa: F811
    a, alvo = criar(t, LINHA), criar(t, ((-5., 21.5), (-5., 23.)))
    so_desenhos(t, a, em=(-8, 21))
    antes, n, presa, solta = no_mundo(t, a), passos(t), threading.Event(), threading.Event()
    apertar(t.lig, -8, 21)
    arrastar(t.lig, -7, 21.5)
    assert marcados(t, "fantasma") == {a}
    QTest.keyClick(t.lig.widget, Qt.Key_Escape)
    soltar(t.lig, -7, 21.5)
    assert marcados(t, "fantasma") == set() and passos(t) == n
    with monkeypatch.context() as m:
        m.setattr(t.w, "_edicao_ligada", lambda: False)
        caixa(t, (-8, 21), (-7, 21.5))
        t.w.apagar_selecao()
        assert passos(t) == n and "edição" in t.avisos[-1]

    def ocupar():
        with t.w.projeto.sessao.escrever():
            presa.set()
            solta.wait(3.0)
    fio = threading.Thread(target=ocupar)
    fio.start(), presa.wait(5.0)
    caixa(t, (-8, 21), (-7, 21.5))
    solta.set()
    fio.join()
    assert "ocupado" in t.avisos[-1] and passos(t) == n and np.allclose(no_mundo(t, a), antes)
    caixa(t, (-8, 21), (-7, 21.3), SHIFT)
    assert passos(t) == n + 1 and np.allclose(no_mundo(t, a) - antes, (1.0, 0.0), atol=1.5 * MPP)
    assert _aguardar(lambda: np.allclose(t.lig.widget._desenhos[0].pontos[1], (-6, 21), atol=1.5 * MPP), 10.0)
    t.lig.widget.definir_snaps_ativos({"final"})  # ponta da linha gruda na ponta do outro desenho [P]
    caixa(t, (-6, 21), (-4.96, 21.54))
    assert np.allclose(no_mundo(t, a)[1], no_mundo(t, alvo)[0], atol=1e-6) and erros == []


@pytest.mark.parametrize("comando", ["girar", "espelhar", "alinhar", "aparar_estender"])
def test_09_as_outras_ferramentas_avisam_e_nao_armam(t, comando):
    a = criar(t, LINHA)
    clicar(t, -8, 21)
    t.w._acionar_comando(comando)
    assert marcados(t) == {a} and "desenho 2D" in t.avisos[-1] and t.lig.ferramenta is None
    assert t.w.coluna_ferramentas.ferramenta() == "selecionar"


def test_10_desfazer_solta_o_que_sumiu_e_so_a_aba_da_frente_vale(t):
    a, b = criar(t, LINHA), criar(t, OUTRA)
    caixa(t, (-10.5, 20.7), (-5.5, 22.3))
    so_desenhos(t, a, b)
    t.w.desfazer_global()  # desfaz a criação de b
    mostra(t.lig, a)
    so_desenhos(t, a)
    n = passos(t)
    for ir in (lambda: abrir(t, "Planta Cobertura"), lambda: t.w.abas.barra.setCurrentIndex(0)):  # outra planta; 3D
        ir()
        assert not t.w.action_apagar.isEnabled()
        t.w.apagar_selecao()
    assert passos(t) == n and existe(t, a)
    t.w.abrir_planta(t.vistas[TERREO])
    assert marcados(t) == {a} and t.w.action_apagar.isEnabled()
    t.w.desfazer_global()  # some o último marcado: nada fica preso na seleção
    mostra(t.lig)
    assert not t.w.action_apagar.isEnabled()


def test_11_mini_barra_propriedades_e_botao_direito(t, erros):  # noqa: F811
    a = criar(t, LINHA)
    t.w._ao_pedir_pavimento(t.niveis["Térreo"])
    so_desenhos(t, a, em=(-8, 21))
    assert t.w._pavimento_ativo is None and t.w._ctrl_propriedades._guids == ()  # F2 e painel não ficam no pavimento
    p = QPoint(*map(round, t.lig.widget.mundo_para_tela(-8, 21)))
    assert _aguardar(t.w.barra_selecao_visivel, 5.0) and not t.w._tb_selecao.geometry().contains(p)
    menus, relogio = [], QTimer(interval=20)

    def no_menu():
        if isinstance(m := QApplication.activePopupWidget(), QMenu):
            menus.append([x.text() for x in m.actions()])
            next((x for x in m.actions() if x.text() == "Apagar"), m.actions()[0]).trigger()
            m.close()
    relogio.timeout.connect(no_menu)
    relogio.start()
    QApplication.sendEvent(t.lig.widget, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, p, t.lig.widget.mapToGlobal(p)))
    relogio.stop()
    assert menus == [["Mover", "Copiar", "Apagar"]] and existe(t) and erros == []
    assert _aguardar(lambda: not t.w.barra_selecao_visivel(), 5.0)
