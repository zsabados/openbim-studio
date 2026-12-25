# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S09-UI: botoes Modificar (MM/CC/RR/MI/AL/TR), mini-barra contextual, BarraOpcoesMover/Espelhar e ferramentas 2D."""
import math
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QToolBar

from openbim_app import edicao as ED, esquadrias as ES, estrutura as ET, icones, paredes as PA, pisos as PI
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.main_window import MainWindow
from openbim_app.planta2d import edicao_ferramentas as EF, leve, piso_ferramenta as PF, piso_opcoes as PO, snaps2d
from openbim_app.transacao import Resumo
from openbim_app.preferencias import ATALHOS_FABRICA
from openbim_app.viewport.parede_controle import DesenhoMover
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse da janela7)
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import LAJE
from test_f2_s05_ui1_oraculo import _WidgetFalso, _caixa_malha
from test_f2_s07_m1_oraculo import _n0, _parede
from test_f2_v2d_c7_oraculo import _pastas_isoladas, com_cena, janela7  # noqa: F401  (planta com peca real)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _lig_fake(cam, avisos=None):
    w = _WidgetFalso()
    w.snaps_ativos = lambda: set(snaps2d.LETRAS.values())
    w.notificar_snap = lambda *_a: None
    v = SimpleNamespace(
        aviso_estado=SimpleNamespace(emit=lambda msg, ms=0: avisos.append((msg, ms)) if avisos is not None else None),
        ferramenta_mudou=SimpleNamespace(emit=lambda _n: None),
    )
    lig = SimpleNamespace(camada=cam, widget=w, _v=v, _params=None, ferramenta=None)
    lig.definir_ferramenta = lambda f: setattr(lig, "ferramenta", f)
    return lig


def _cam_paredes(x, n0):
    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))
    for w in x.f.by_type("IfcWall"):
        mot, geo = PA._analisar(x.f, w.GlobalId, permitir_abertura=True)
        if mot is None:
            x0, x1 = sorted((geo.p1[0], geo.p2[0]))
            y0, y1 = sorted((geo.p1[1], geo.p2[1]))
            e = geo.espessura / 2.0
            cam.adicionar({w.GlobalId: _caixa_malha(x0 - e, y0 - e, 0.0, x1 + e, y1 + e, geo.altura, n0)})
    return cam


def test_coluna_modificar_icones_e_atalhos(app):
    esperados = [
        ("mover", "MM", "mm"),
        ("copiar", "CC", "cc"),
        ("girar", "RR", "rr"),
        ("espelhar", "MI", "mi"),
        ("alinhar", "AL", "al"),
        ("aparar_estender", "TR", "tr"),
    ]
    col = ColunaFerramentas()
    chaves = list(col._acoes)
    assert len(col._divisorias) == 3
    idx_medir = chaves.index("medir")
    assert chaves[idx_medir + 1:idx_medir + 7] == [e[0] for e in esperados]
    assert chaves[idx_medir + 7] == "parede"

    for nome, atalho, cod in esperados:
        assert ATALHOS_FABRICA[nome] == atalho
        ac = col._acoes[nome]
        assert atalho in ac.toolTip()
        ic = ac.icon()
        assert isinstance(ic, QIcon) and not ic.isNull()
        assert ic.pixmap(16, 16).toImage() == icones.pixmap(cod, 16, "repouso").toImage()

    for w in (44, 76, 148):
        col.definir_largura(w)
        col.resize(w, col.sizeHint().height())
        col.show()
        app.processEvents()
        assert col.width() == w
        assert all(col.widgetForAction(col._acoes[n]).isVisible() for n, _, _ in esperados)
    col.close()


def test_minibarra_contextual_e_popup_menu(app, com_cena):
    # Design v4 06: mini-barra flutuante filha do canvas da planta, perto da selecao; nao aparece no 3D.
    t, w, lig = com_cena, com_cena.w, com_cena.lig
    assert [a.objectName() for a in w._tb_selecao.actions()] == [
        "MiniBarra_mover", "MiniBarra_copiar", "MiniBarra_girar",
        "MiniBarra_espelhar", "MiniBarra_alinhar", "MiniBarra_aparar_estender",
    ]
    popup = w.createPopupMenu()
    if popup is not None:
        ocultas = {w._tb_mover.toggleViewAction(), w._tb_espelhar.toggleViewAction()}
        if isinstance(w._tb_selecao, QToolBar):
            ocultas.add(w._tb_selecao.toggleViewAction())
        assert not (set(popup.actions()) & ocultas)

    w._atualizar_barra_selecao()
    assert not w.barra_selecao_visivel()

    t.v.definir_selecao((t.A,))
    app.processEvents()
    assert t.v.guids_selecionados() == (t.A,)
    assert w.barra_selecao_visivel()
    assert w._tb_selecao.parentWidget() is lig.widget

    w.coluna_ferramentas.definir_ferramenta("parede")
    w._atualizar_barra_selecao()
    assert not w.barra_selecao_visivel()

    w.coluna_ferramentas.definir_ferramenta("selecionar")
    w._atualizar_barra_selecao()
    assert w.barra_selecao_visivel()

    # aba 3D com a peca ainda selecionada: a barra nao aparece
    w.abas.barra.setCurrentIndex(w.abas.indice_3d())
    app.processEvents()
    assert w.abas.aba_3d_ativa() and t.v.guids_selecionados() == (t.A,)
    assert not w.barra_selecao_visivel()
    w._atualizar_barra_selecao()
    assert not w.barra_selecao_visivel()

    w.abrir_planta(t.vistas["Planta Térreo"])
    app.processEvents()
    assert w.barra_selecao_visivel() and w._tb_selecao.parentWidget() is lig.widget

    t.v.limpar_selecao()
    app.processEvents()
    assert not w.barra_selecao_visivel()


def test_atalhos_mm_cc_rr_mi_al_tr_e_barras_opcoes(app):
    w = MainWindow()
    try:
        chamados = []
        w._iniciar_mover = lambda gs: (chamados.append(("mover", tuple(gs))), True)[1]
        w._iniciar_edicao_selecao = lambda nome, gs=None: (chamados.append((nome, None)), True)[1]
        w._iniciar_edicao_planta = lambda nome: (chamados.append((nome, None)), True)[1]
        for nome in ("mover", "copiar", "girar", "espelhar", "alinhar", "aparar_estender"):
            w.coluna_ferramentas.definir_ferramenta("selecionar")
            w._acionar_comando(nome)
        assert [c[0] for c in chamados] == ["mover", "copiar", "girar", "espelhar", "alinhar", "aparar_estender"]
        assert not w.barra_mover_visivel() and not w.barra_espelhar_visivel()
    finally:
        w.close()


def test_barra_mover_restringir_e_desconectar_edicao(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0 = _n0(x.f)
    w1, tp = _parede(x, (0.0, 0.0), (4.0, 0.0))
    w2, _ = _parede(x, (4.0, 0.0), (4.0, 4.0), tp=tp)
    w3, _ = _parede(x, (4.0, 4.0), (0.0, 4.0), tp=tp)
    w4, _ = _parede(x, (0.0, 4.0), (0.0, 0.0), tp=tp)
    tp_p = PI.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    rg, lig_w = PI.regiao_por_paredes(x.f, n0, (2.0, 2.0), "face_interna")
    piso_g = PI.criar(x.s, x.h, PI.GeoPiso(n0, (rg,), 0.0, tp_p, False), vinculo=PI.Vinculo("face_interna", lig_w, ()))

    bm = EF.BarraOpcoesMover()
    assert bm.objectName() == "BarraOpcoesMover"
    assert not bm.restringir() and not bm.desconectar()
    bm.definir_restringir(True)
    bm.definir_desconectar(True)
    assert bm.restringir() and bm.desconectar()

    cam = _cam_paredes(x, n0)
    lig = _lig_fake(cam)
    pedidos = []
    ferr = EF.FerramentaMover2D(lig, DesenhoMover(0.0, "m"), lambda: pedidos.extend(ferr.desenho.vetores_pedidos), barra=bm)
    ferr.mouse_clicar(0.0, -2.0)
    ferr.mouse_mover(3.0, -1.2)  # Restringir ligado trava no eixo X (3.0, 0.0)
    ferr.mouse_clicar(3.0, -1.2)
    assert pedidos == [(3.0, 0.0, 0.0)]

    # Desconectar=True repassado a edicao.mover solta o piso vinculado sem erro
    ED.mover(x.s, x.h, [piso_g], (1.0, 0.0, 0.0), desconectar=bm.desconectar())
    assert len(x.f.by_guid(piso_g).GlobalId) == 22
    valido(x.f)


def test_ferramenta_copiar_2_cliques_e_distancia_tab_angulo(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0 = _n0(x.f)
    w1, _ = _parede(x, (0.0, 0.0), (4.0, 0.0))
    tp_p = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    porta = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w1, 2.0, 0.80, 2.10, None, True, False, tp_p))

    avisos, resumos = [], []
    lig = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr = EF.FerramentaCopiar2D(lig, x.s, x.h, [w1], "m", on_aplicado=resumos.append)
    ferr.mouse_clicar(0.0, 0.0)
    ferr.mouse_clicar(0.0, 3.0)
    assert len(x.f.by_type("IfcWall")) == 2
    assert len(x.f.by_type("IfcDoor")) == 2
    assert len(resumos) == 1 and not ferr.ativa()

    # Entrada distancia + Tab + angulo + Enter
    lig2 = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr2 = EF.FerramentaCopiar2D(lig2, x.s, x.h, [w1], "m", on_aplicado=resumos.append)
    ferr2.mouse_clicar(0.0, 0.0)
    ferr2.mouse_mover(1.0, 0.0)
    for ch in "5":
        ferr2.tecla(Qt.Key(ord(ch)), ch)
    ferr2.tecla(Qt.Key_Tab, "")
    for ch in "90":
        ferr2.tecla(Qt.Key(ord(ch)), ch)
    ferr2.tecla(Qt.Key_Return, "")
    assert len(x.f.by_type("IfcWall")) == 3
    assert any(math.isclose(PA._analisar(x.f, w.GlobalId, permitir_abertura=True)[1].p1[1], 5.0, abs_tol=1e-4)
               for w in x.f.by_type("IfcWall"))

    # Erro tratado sem crashar: copiar porta sozinha perpendicular a parede
    lig3 = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr3 = EF.FerramentaCopiar2D(lig3, x.s, x.h, [porta], "m", on_aplicado=resumos.append)
    ferr3.mouse_clicar(2.0, 0.0)
    ferr3.mouse_clicar(2.0, 2.0)
    assert avisos and len(x.f.by_type("IfcDoor")) == 3
    valido(x.f)


def test_ferramenta_girar_cliques_angulo_e_erro(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0 = _n0(x.f)
    w1, _ = _parede(x, (0.0, 0.0), (4.0, 0.0))
    tp_p = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    porta = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w1, 2.0, 0.80, 2.10, None, True, False, tp_p))

    avisos, resumos = [], []
    lig = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr = EF.FerramentaGirar2D(lig, x.s, x.h, [w1], on_aplicado=resumos.append)
    ferr.mouse_clicar(0.0, -3.0)
    ferr.mouse_clicar(2.0, -3.0)
    ferr.mouse_mover(0.0, -1.0)
    assert ferr.comandos() and "90" in ferr.cartao_info()[0]
    ferr.mouse_clicar(0.0, -1.0)
    _, geo = PA._analisar(x.f, w1, permitir_abertura=True)
    assert geo.p2 == pytest.approx((-3.0, 1.0), abs=1e-4)
    assert len(resumos) == 1 and not ferr.ativa()

    # Girar por angulo digitado + Enter
    lig2 = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr2 = EF.FerramentaGirar2D(lig2, x.s, x.h, [w1], on_aplicado=resumos.append)
    ferr2.mouse_clicar(0.0, -3.0)
    for ch in "-90":
        ferr2.tecla(Qt.Key(ord(ch)) if ch.isalnum() else Qt.Key_Minus, ch)
    ferr2.tecla(Qt.Key_Return, "")
    _, geo2 = PA._analisar(x.f, w1, permitir_abertura=True)
    assert geo2.p2 == pytest.approx((4.0, 0.0), abs=1e-4)

    # Erro: girar porta sozinha sem parede -> aviso sem crash
    lig3 = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr3 = EF.FerramentaGirar2D(lig3, x.s, x.h, [porta], on_aplicado=resumos.append)
    ferr3.mouse_clicar(0.0, 0.0)
    ferr3.tecla(Qt.Key_4, "4")
    ferr3.tecla(Qt.Key_5, "5")
    ferr3.tecla(Qt.Key_Return, "")
    assert avisos
    valido(x.f)


def test_ferramenta_espelhar_copiar_true_false_e_eixo_nulo(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0 = _n0(x.f)
    w1, _ = _parede(x, (0.0, 1.0), (4.0, 1.0))

    barra = EF.BarraOpcoesEspelhar()
    assert barra.objectName() == "BarraOpcoesEspelhar"
    assert not barra.copiar()
    barra.definir_copiar(True)
    assert barra.copiar()

    avisos, resumos = [], []
    lig = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr = EF.FerramentaEspelhar2D(lig, x.s, x.h, [w1], barra, on_aplicado=resumos.append)
    ferr.mouse_clicar(0.0, 0.0)
    ferr.mouse_mover(5.0, 0.0)
    assert ferr.comandos() == [("fantasma", [(0.0, 0.0, 5.0, 0.0)])]
    ferr.mouse_clicar(5.0, 0.0)
    assert len(x.f.by_type("IfcWall")) == 2 and len(resumos) == 1

    # Copiar=False espelha no lugar
    barra.definir_copiar(False)
    lig2 = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr2 = EF.FerramentaEspelhar2D(lig2, x.s, x.h, [w1], barra, on_aplicado=resumos.append)
    ferr2.mouse_clicar(0.0, 0.0)
    ferr2.mouse_clicar(5.0, 0.0)
    assert len(x.f.by_type("IfcWall")) == 2
    _, geo = PA._analisar(x.f, w1)
    assert geo.p1[1] == pytest.approx(-1.0, abs=1e-4)

    # Eixo nulo mostra aviso e nao crasha
    lig3 = _lig_fake(_cam_paredes(x, n0), avisos)
    ferr3 = EF.FerramentaEspelhar2D(lig3, x.s, x.h, [w1], barra, on_aplicado=resumos.append)
    ferr3.mouse_clicar(1.0, 1.0)
    ferr3.mouse_clicar(1.0, 1.0)
    assert avisos
    valido(x.f)


def test_ferramenta_alinhar_e_aparar_2d(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0 = _n0(x.f)
    w1, tp = _parede(x, (0.0, 0.0), (5.0, 0.0))
    w2, _ = _parede(x, (1.0, 2.0), (4.0, 2.0), tp=tp)
    w3, _ = _parede(x, (2.0, -1.0), (2.0, 3.0), tp=tp)

    avisos, resumos = [], []
    cam = _cam_paredes(x, n0)
    lig = _lig_fake(cam, avisos)
    # Alinhar: clique 1 em w1 (y=0), clique 2 em w2 -> w2 alinha com w1 (y=0)
    fal = EF.FerramentaAlinhar2D(lig, x.s, x.h, on_aplicado=resumos.append)
    fal.mouse_clicar(2.5, 0.0)
    assert fal.comandos()
    fal.mouse_clicar(2.5, 2.0)
    _, g_w2 = PA._analisar(x.f, w2)
    assert g_w2.p1[1] == pytest.approx(0.0, abs=0.15)
    assert fal.tecla(Qt.Key_Escape) and not fal.ativa()

    # Aparar/Estender: clique 1 em w1 (lado esquerdo x=1.0), clique 2 em w3 (lado de cima y=1.5)
    x2 = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n02 = _n0(x2.f)
    wa, tp2 = _parede(x2, (0.0, 0.0), (6.0, 0.0))
    wb, _ = _parede(x2, (3.0, -2.0), (3.0, 4.0), tp=tp2)
    wc, _ = _parede(x2, (0.0, 5.0), (6.0, 5.0), tp=tp2)
    cam2 = _cam_paredes(x2, n02)
    lig2 = _lig_fake(cam2, avisos)
    ftr = EF.FerramentaAparar2D(lig2, x2.s, x2.h, on_aplicado=resumos.append)
    ftr.mouse_clicar(1.0, 0.0)
    assert ftr.comandos()
    ftr.mouse_clicar(3.0, 2.0)
    _, ga = PA._analisar(x2.f, wa)
    _, gb = PA._analisar(x2.f, wb)
    assert ga.p2 == pytest.approx((3.0, 0.0), abs=1e-4)
    assert gb.p1 == pytest.approx((3.0, 0.0), abs=1e-4)

    # Erro: paredes paralelas -> aviso sem crash
    ftr.mouse_clicar(1.0, 0.0)
    ftr.mouse_clicar(1.0, 5.0)
    assert avisos
    assert ftr.tecla(Qt.Key_Escape) and not ftr.ativa()
    valido(x.f)
    valido(x2.f)


def test_piso_contorno_confirmacao_esc_pausa_e_cancelar(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    ns = PO.ler_niveis_validos(x.s)
    b = PO.BarraOpcoesPiso()
    b.recarregar(ns, [], "m")
    b.travar_nivel(ns[0].guid)
    assert not b._btn_confirmar.isVisibleTo(b) and not b._btn_cancelar.isVisibleTo(b)

    b.definir_forma("contorno")
    assert b._btn_confirmar.isVisibleTo(b) and b._btn_cancelar.isVisibleTo(b)
    assert not b._btn_confirmar.isEnabled()

    cam = leve.CamadaLeve(ns[0].guid, 1.2, (0.0, 3.0))
    lig = _lig_fake(cam, [])
    criados = []
    ferr = PF.FerramentaPiso2D(lig, x.s, x.h, b, on_criado=criados.append)
    b.confirmar.connect(ferr.confirmar_contorno)
    b.cancelar.connect(ferr.cancelar_contorno)

    for pt in ((0.0, 0.0), (4.0, 0.0)):
        ferr.mouse_mover(*pt)
        ferr.mouse_clicar(*pt)
    assert not b._btn_confirmar.isEnabled()

    ferr.mouse_mover(4.0, 3.0)
    ferr.mouse_clicar(4.0, 3.0)
    assert b._btn_confirmar.isEnabled()

    # 1o Esc pausa: mantem pontos e contorno fechado, sem linha elastica do cursor nem clique acidental
    ferr.mouse_mover(8.0, 8.0)
    assert ferr.tecla(Qt.Key_Escape)
    assert ferr._pausado and len(ferr._pontos) == 3
    assert b._btn_confirmar.isEnabled()
    assert ferr.cartao_info() == ("", False) and ferr.guias() == ()
    segs = ferr.comandos()[0][1]
    assert len(segs) == 3 and all(8.0 not in s for s in segs)
    ferr.mouse_clicar(9.0, 9.0)
    assert len(ferr._pontos) == 3

    # Clique em ✓ Confirmar cria o piso e limpa rascunho/pausa
    b._btn_confirmar.click()
    assert len(criados) == 1
    assert not ferr._pausado and ferr._pontos == [] and not b._btn_confirmar.isEnabled()
    assert ferr.ativa()

    # 1o Esc pausa e 2o Esc cancela contorno; 3o Esc sem pontos para a ferramenta
    for pt in ((0.0, 0.0), (2.0, 0.0), (2.0, 2.0)):
        ferr.mouse_clicar(*pt)
    assert ferr.tecla(Qt.Key_Escape) and ferr._pausado
    assert ferr.tecla(Qt.Key_Escape) and not ferr._pausado and ferr._pontos == []
    assert not b._btn_confirmar.isEnabled() and ferr.ativa()

    # ✕ Cancelar descarta contorno em rascunho
    for pt in ((0.0, 0.0), (2.0, 0.0), (2.0, 2.0)):
        ferr.mouse_clicar(*pt)
    assert b._btn_confirmar.isEnabled()
    b._btn_cancelar.click()
    assert ferr._pontos == [] and not ferr._pausado and not b._btn_confirmar.isEnabled()
    assert ferr.tecla(Qt.Key_Escape) and not ferr.ativa()
    valido(x.f)


def test_main_window_resumo_ao_criar_piso_estrutura_juntar_e_voltar_comodo(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0 = _n0(x.f)
    tp_p = PI.criar_tipo(x.s, x.h, "Laje 10", [LAJE])
    g1 = PI.criar(x.s, x.h, PI.GeoPiso(n0, (PI.Regiao(((0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)), ()),), 0.0, tp_p, False))
    g2 = PI.criar(x.s, x.h, PI.GeoPiso(n0, (PI.Regiao(((2.0, 0.0), (4.0, 0.0), (4.0, 2.0), (2.0, 2.0)), ()),), 0.0, tp_p, False))

    resumos = []
    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))
    lig = _lig_fake(cam, [])
    bp = PO.BarraOpcoesPiso()
    bp.recarregar(PO.ler_niveis_validos(x.s), PO.ler_tipos(x.s), "m")
    bp.definir_forma("contorno")
    fake = SimpleNamespace(
        projeto=SimpleNamespace(sessao=x.s, historico=x.h),
        barra_piso=bp,
        ligacao_ativa=lambda: lig,
        _aplicar_resumo=lambda r=None: resumos.append(r),
        _avisar_edicao=lambda msg: (_ for _ in ()).throw(AssertionError(msg)),
    )

    # _ao_criar_piso depois de criar piso/pilar/viga envia Resumo real nao-nulo
    MainWindow._ao_criar_piso(fake, g1)
    assert isinstance(resumos[-1], Resumo) and g2 in resumos[-1].criados

    pil = ET.criar_pilar(x.s, x.h, ET.GeoPilar(n0, (1.0, 1.0), 0.0, 2.8, "retangular", 0.2, 0.2, None, 0.0, True, None), fabrica=("P20", "Concreto"))
    MainWindow._ao_criar_piso(fake, pil)
    assert isinstance(resumos[-1], Resumo) and pil in resumos[-1].criados

    vig = ET.criar_viga(x.s, x.h, ET.GeoViga(n0, (0.0, 0.0), (2.0, 0.0), 0.0, 0.15, 0.4, None), fabrica=("V15x40", "Concreto"))
    MainWindow._ao_criar_piso(fake, vig)
    assert isinstance(resumos[-1], Resumo) and vig in resumos[-1].criados

    # _juntar_pisos envia Resumo real com sobrevivente alterado e outro apagado
    MainWindow._juntar_pisos(fake, [g1, g2])
    r_j = resumos[-1]
    assert isinstance(r_j, Resumo) and len(r_j.alterados) == 1 and len(r_j.apagados) == 1

    # Voltar para modo comodo descarta rascunho na ferramenta ativa
    ferr = PF.FerramentaPiso2D(lig, x.s, x.h, bp)
    lig.definir_ferramenta(ferr)
    for pt in ((0.0, 0.0), (3.0, 0.0), (3.0, 3.0)):
        ferr.mouse_clicar(*pt)
    assert len(ferr._pontos) == 3 and bp._btn_confirmar.isEnabled()
    bp.definir_forma("comodo")
    MainWindow._barra_piso_mudou(fake)
    assert ferr._pontos == [] and not ferr._pausado and not bp._btn_confirmar.isVisibleTo(bp)
    valido(x.f)
