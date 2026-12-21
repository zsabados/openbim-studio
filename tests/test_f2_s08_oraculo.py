# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S08: D1 (snaps/guias/barra), D2 (entrada +/- unificada), D3 (cotas temporarias clicaveis)."""
import math
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QStatusBar, QWidget

from openbim_app import edicao as ED, eixos as EX, esquadrias as ES, estrutura as ET, paredes as PA, pisos as PI, unidades
from openbim_app.barra_estado import BarraEstadoStudio
from openbim_app.main_window import MainWindow
from openbim_app.planta2d import (
    cotas_temp,
    esquadria_ferramenta as EF,
    esquadria_opcoes as EO,
    estrutura_ferramenta as ETF,
    estrutura_opcoes as ETO,
    ferramentas,
    leve,
    piso_ferramenta as PF,
    piso_opcoes as PO,
    snaps2d,
    vista,
)
from openbim_app.viewport import parede_controle as PC
from openbim_app.viewport.parede_desenho import DesenhoParede
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_ui1_oraculo import _WidgetFalso, _caixa_malha
from test_f2_s07_m1_oraculo import _n0, _parede
from test_f2_v2d_c3_oraculo import _seg


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _lig_fake(cam, simbolo="m"):
    w = _WidgetFalso()
    w.snaps_ativos = lambda: set(snaps2d.LETRAS.values())
    w.notificar_snap = lambda *_a: None
    return SimpleNamespace(camada=cam, widget=w, definir_ferramenta=lambda _f: None, _params=None)


# --- D1: Snaps, guias e barra de estado ---


def test_d1_paralelo_ativos_e_guias_alinhamento():
    assert snaps2d.LETRAS["L"] == "paralelo"
    # Parede horizontal (0,0)-(4,0); inicio em (1,2), cursor perto de (3, 2.02) -> paralelo a (0,0)-(4,0)
    pecas = _seg((0.0, 0.0, 4.0, 0.0))
    sn = snaps2d.SnapsPlanta(pecas)
    r = sn.resolver((3.0, 2.02), 0.01, inicio=(1.0, 2.0))
    assert r.snap is not None and r.snap.tipo == "paralelo"
    assert r.ponto == pytest.approx((3.0, 2.0), abs=1e-6)

    # Filtro `ativos` desliga final mas letra forcada E sobrepoe para 1 captura
    sn_filtro = snaps2d.SnapsPlanta(pecas, ativos={"meio"})
    assert sn_filtro.resolver((0.02, 0.02), 0.01).snap is None
    assert sn_filtro.definir_letra("E")
    r_forc = sn_filtro.resolver((0.02, 0.02), 0.01)
    assert r_forc.snap is not None and r_forc.snap.tipo == "final"
    assert sn_filtro.clique(r_forc) == pytest.approx((0.0, 0.0), abs=1e-6)
    assert sn_filtro.ativos == {"meio"}

    # SnapsMedir2D propaga `ativos`
    sm = ferramentas.SnapsMedir2D(pecas, ativos={"paralelo"})
    rm = sm.resolver((3.0, 2.02), 0.01, inicio=(1.0, 2.0))
    assert rm.snap is not None and rm.snap.tipo == "paralelo"

    # Guias: paralelo + alinhamento H/V
    guias = snaps2d.guias_alinhamento(pecas, (3.0, 2.02), 0.01, inicio=(1.0, 2.0), snap=r.snap)
    assert any(tipo == "paralelo" for tipo, _seg_g in guias)
    guias_v = snaps2d.guias_alinhamento(pecas, (0.03, 1.5), 0.01)
    assert any(tipo == "alinhamento" and math.isclose(s[0], 0.0, abs_tol=1e-6) for tipo, s in guias_v)


def test_d1_barra_estado_botoes_snap_e_vista_planta(app):
    sb = QStatusBar()
    barra = BarraEstadoStudio(sb)
    assert set(barra._snaps) == {"final", "meio", "intersecao", "perpendicular"}
    eventos = []
    barra.snap_alternado.connect(lambda t, on: eventos.append((t, on)))

    btn_f = barra._snaps["final"]
    assert btn_f.isCheckable() and btn_f.isChecked() and btn_f.width() == 20 and btn_f.height() == 20
    btn_f.click()
    assert eventos == [("final", False)] and "final" not in barra.snaps_habilitados()

    # Captura momentanea nao altera estado habilitado pelo usuario
    barra.definir_snap_ativo("final", True)
    assert not btn_f.isChecked()
    barra.definir_snap_ativo(None)
    assert not btn_f.isChecked()

    cam = leve.CamadaLeve("N0", 1.2, (0.0, 3.0))
    cam.adicionar({"w": _caixa_malha(0.0, 0.0, 0.0, 4.0, 0.2, 2.8, "N0")})
    vw = vista.VistaPlanta(cam)
    vw.resize(400, 300)
    barra.snap_alternado.connect(vw.definir_snap_habilitado)
    vw.snap_capturado.connect(barra.definir_snap_ativo)
    vw.definir_snap_habilitado("final", False)
    # Com final desligado, _snap nao captura vertice (0,0)
    assert vw._snap(0.02, -0.02) == pytest.approx((0.02, -0.02), abs=1e-6)
    btn_f.click()
    assert "final" in vw.snaps_ativos()
    assert vw._snap(0.02, -0.02) == pytest.approx((0.0, 0.0), abs=1e-6)

    # Desenho do icone paralelo/centro sem excecao
    img = QImage(64, 64, QImage.Format_ARGB32_Premultiplied)
    pt = QPainter(img)
    vw._pintar_snap(pt, "paralelo", 20.0, 20.0)
    vw._pintar_snap(pt, "centro", 40.0, 40.0)
    pt.end()


# --- D2: Entrada numerica com +/- ---


def test_d2_ler_comprimento_expressoes():
    assert unidades.ler_comprimento("3,20+0,15", "m") == pytest.approx(3.35)
    assert unidades.ler_comprimento("5-0.20", "m") == pytest.approx(4.80)
    assert unidades.ler_comprimento("10 + 2,5 - 1", "m") == pytest.approx(11.5)
    assert unidades.ler_comprimento("-0,5+1,5", "m") == pytest.approx(1.0)
    assert unidades.ler_comprimento("300+50 cm", "cm") == pytest.approx(350.0)
    for invalido in ("", "   ", "3+", "3-", "3++1", "3+-1", "abc", "inf", "nan", "3*2"):
        with pytest.raises(ValueError):
            unidades.ler_comprimento(invalido, "m")


def test_d2_ferramentas_com_mais_menos_e_cartao_polar(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0 = _n0(x.f)
    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))

    # 1) DesenhoParede + FerramentaPontos2D
    d = DesenhoParede(0.0, "m")
    lig = _lig_fake(cam)
    fp = ferramentas.FerramentaPontos2D(lig, d, lambda: None)
    fp.mouse_clicar(0.0, 0.0)
    fp.mouse_mover(2.0, 0.0)
    assert fp.tecla(Qt.Key_Plus, "+") or True  # primeiro digita numero
    for ch in "3,20+0,15":
        assert fp.tecla(Qt.Key_0, ch)
    assert "3,20+0,15" in fp.cartao_info()[0] and not fp.cartao_info()[1]
    assert fp.tecla(Qt.Key_Return)
    assert d.paredes_pedidas[-1][1][:2] == pytest.approx((3.35, 0.0), abs=1e-6)

    # 2) ControladorParede aceita +/- na distancia e apenas - no angulo
    assert PC._TEXTO == frozenset("0123456789,.")
    d_pc = DesenhoParede(0.0, "m")
    d_pc.clicar((0.0, 0.0, 0.0))
    d_pc.mover((1.0, 0.0, 0.0))
    ctrl = PC.ControladorParede(QWidget())
    ctrl._d = d_pc
    ctrl._atualizar = lambda: None
    assert ctrl._tecla(SimpleNamespace(key=lambda: Qt.Key_Plus, text=lambda: "+", modifiers=lambda: Qt.KeyboardModifier.NoModifier))
    d_pc.tab()
    assert not ctrl._tecla(SimpleNamespace(key=lambda: Qt.Key_Plus, text=lambda: "+", modifiers=lambda: Qt.KeyboardModifier.NoModifier))
    assert ctrl._tecla(SimpleNamespace(key=lambda: Qt.Key_Minus, text=lambda: "-", modifiers=lambda: Qt.KeyboardModifier.NoModifier))

    # 3) Piso contorno: distancia + Tab + angulo + +/-
    bp = PO.BarraOpcoesPiso()
    bp.recarregar(PO.ler_niveis_validos(x.s), [], "m")
    bp.travar_nivel(n0)
    bp.definir_forma("contorno")
    fpiso = PF.FerramentaPiso2D(lig, x.s, x.h, bp)
    fpiso.mouse_mover(0.0, 0.0)
    fpiso.mouse_clicar(0.0, 0.0)
    fpiso.mouse_mover(1.0, 0.0)
    for ch in "2+1":
        assert fpiso.tecla(Qt.Key_0, ch)
    assert fpiso.tecla(Qt.Key_Tab)
    for ch in "90":
        assert fpiso.tecla(Qt.Key_0, ch)
    assert "90" in fpiso.cartao_info()[0]
    assert fpiso.tecla(Qt.Key_Return)
    assert fpiso._pontos[-1] == pytest.approx((0.0, 3.0), abs=1e-6)

    # 4) Viga: distancia + Tab + angulo + +/-
    bv = ETO.BarraOpcoesViga()
    bv.recarregar(ETO.ler_niveis_validos(x.s), ETO.ler_tipos_viga(x.s), "m")
    bv.travar_nivel(n0)
    criadas_v = []
    fviga = ETF.FerramentaViga2D(lig, x.s, x.h, bv, on_criado=criadas_v.append)
    fviga.mouse_mover(0.0, 0.0)
    fviga.mouse_clicar(0.0, 0.0)
    fviga.mouse_mover(1.0, 0.0)
    for ch in "4-0,5":
        assert fviga.tecla(Qt.Key_0, ch)
    assert fviga.tecla(Qt.Key_Tab)
    for ch in "0":
        assert fviga.tecla(Qt.Key_0, ch)
    assert fviga.tecla(Qt.Key_Return)
    assert len(criadas_v) == 1
    gv = ET.ler_viga(x.f, criadas_v[0])
    assert gv.p2 == pytest.approx((3.5, 0.0), abs=1e-5)

    # 5) Medir: distancia + Tab + angulo + +/-
    fmed = ferramentas.FerramentaMedir2D(lig, "m", 1.0, 2)
    fmed.mouse_mover(0.0, 0.0)
    fmed.mouse_clicar(0.0, 0.0)
    fmed.mouse_mover(1.0, 0.0)
    for ch in "1,5+0,5":
        assert fmed.tecla(Qt.Key_0, ch)
    assert fmed.tecla(Qt.Key_Tab)
    for ch in "90":
        assert fmed.tecla(Qt.Key_0, ch)
    assert fmed.tecla(Qt.Key_Return)
    assert fmed.desenho.med.pontos[1][:2] == pytest.approx((0.0, 2.0), abs=1e-6)

    # 6) Esquadria: boneca com +/-
    _parede(x, (0.0, 0.0), (5.0, 0.0))
    be = EO.BarraOpcoesEsquadria()
    be.recarregar("janela", EO.ler_tipos(x.s, "janela"), "m")
    be.definir_tipo("Janela 120x120")
    criadas_j = []
    fesq = EF.FerramentaEsquadria2D(lig, x.s, x.h, be, on_criado=lambda g, _w: criadas_j.append(g))
    fesq.mouse_mover(1.5, 0.0)
    for ch in "0,5+0,2":
        assert fesq.tecla(Qt.Key_0, ch)
    assert fesq.tecla(Qt.Key_Return)
    assert len(criadas_j) == 1
    assert ES.ler(x.f, criadas_j[0]).pos_m == pytest.approx(0.70 + 0.60, abs=1e-5)


# --- D3: Cotas temporarias clicaveis ---


def test_d3_calcular_cotas_e_edicao_integrada(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0 = _n0(x.f)
    tp_w = PA.criar_tipo(x.s, x.h, "Alv15", 0.15, "Alvenaria")
    w1 = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 0.0), (4.0, 0.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    w2 = PA.criar(x.s, x.h, PA.Geo(n0, (0.0, 3.0), (4.0, 3.0), 0.0, 2.8, 0.15, "eixo", tp_w))
    tp_p = ES.criar_tipo(x.s, x.h, "porta", "P80", 0.80, 2.10)
    esq = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w1, 1.40, 0.80, 2.10, 0.0, True, True, tp_p))
    tp_c = ET.criar_tipo_pilar(x.s, x.h, "P20", "retangular", "Concreto", largura=0.20, profundidade=0.20)
    pil = ET.criar_pilar(x.s, x.h, ET.GeoPilar(n0, (2.0, 1.0), 0.0, 2.8, "retangular", 0.20, 0.20, None, 0.0, True, tp_c))
    EX.aplicar_grade(x.s, x.h, [("A", 0.0)], [("1", 0.0)])

    cw = {c.chave: c for c in cotas_temp.calcular_cotas(x.f, w1)}
    assert cw["parede_comprimento"].valor_m == pytest.approx(4.0, abs=1e-5)
    assert cw["parede_paralela"].valor_m == pytest.approx(3.0, abs=1e-5)

    ce = {c.chave: c for c in cotas_temp.calcular_cotas(x.f, esq)}
    assert ce["esquadria_ini"].valor_m == pytest.approx(1.0, abs=1e-5)
    assert ce["esquadria_fim"].valor_m == pytest.approx(2.2, abs=1e-5)

    cp = {c.chave: c for c in cotas_temp.calcular_cotas(x.f, pil)}
    assert cp["pilar_dist"].valor_m == pytest.approx(1.0, abs=1e-5)
    assert cotas_temp.calcular_cotas(x.f, "inexistente") == []

    # VistaPlanta: simbolo em cm nao duplica divisao, clique abre QLineEdit, Esc cancela, Enter com +/- emite sinal
    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))
    vw = vista.VistaPlanta(cam)
    vw.resize(600, 400)
    vw.show()
    app.processEvents()
    vw._prover_cotas = lambda g: cotas_temp.calcular_cotas(x.f, g)
    vw.definir_simbolo_cota("cm")
    vw.definir_selecao([w1])
    img = QImage(600, 400, QImage.Format_ARGB32_Premultiplied)
    pt = QPainter(img)
    vw._pintar_cotas_temporarias(pt)
    pt.end()
    rect_comp, cota_comp = vw._rects_cotas[0]
    assert vw._rect_cota(cota_comp, vw.fontMetrics())[1] == "400,0 cm"

    editadas = []
    vw.cota_editada.connect(lambda g, ch, v, ex: editadas.append((g, ch, v, ex)))
    vw._abrir_editor_cota(rect_comp, cota_comp)
    assert vw._ed_cota.isVisible()
    QApplication.sendEvent(vw._ed_cota, __import__("PySide6.QtGui", fromlist=["QKeyEvent"]).QKeyEvent(
        __import__("PySide6.QtCore", fromlist=["QEvent"]).QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier
    ))
    assert not vw._ed_cota.isVisible() and editadas == []

    vw.definir_simbolo_cota("m")
    vw._abrir_editor_cota(rect_comp, cota_comp)
    vw._ed_cota.setText("4,00+0,50")
    vw._confirmar_editor_cota()
    assert editadas and editadas[-1][2] == pytest.approx(4.50, abs=1e-6)
    vw.close()

    # Integracao MainWindow._editar_cota_planta com IFC valido
    avisos = []
    resumos = []
    mw_fake = SimpleNamespace(
        _edicao_ligada=lambda: True,
        _avisar_edicao=avisos.append,
        _aplicar_resumo=resumos.append,
        _confirmar_destravar_pisos=lambda _g: True,
        _separar_muros_lajes=lambda gs: (list(gs), []),
        projeto=SimpleNamespace(sessao=x.s, historico=x.h),
        tr=lambda s: s,
    )
    mw_fake._mover_paredes = lambda gs, vec: MainWindow._mover_paredes(mw_fake, gs, vec)

    # 1) Redimensionar parede para 4,50 m preservando a porta
    MainWindow._editar_cota_planta(mw_fake, w1, "parede_comprimento", 4.50, cota_comp.extra)
    assert PA._analisar(x.f, w1, permitir_abertura=True)[1].p2 == pytest.approx((4.50, 0.0), abs=1e-5)
    assert ES.ler(x.f, esq).pos_m == pytest.approx(1.40, abs=1e-5)

    # 2) Mover parede paralela para distancia 4,00 m de w2
    c_par = next(c for c in cotas_temp.calcular_cotas(x.f, w1) if c.chave == "parede_paralela")
    MainWindow._editar_cota_planta(mw_fake, w1, "parede_paralela", 4.00, c_par.extra)
    assert PA._analisar(x.f, w1, permitir_abertura=True)[1].p1 == pytest.approx((0.0, -1.0), abs=1e-5)

    # 3) Deslizar porta pela boneca inicial para 0,50 m
    c_esq = next(c for c in cotas_temp.calcular_cotas(x.f, esq) if c.chave == "esquadria_ini")
    MainWindow._editar_cota_planta(mw_fake, esq, "esquadria_ini", 0.50, c_esq.extra)
    assert ES.ler(x.f, esq).pos_m == pytest.approx(0.90, abs=1e-5)

    # 4) Mover pilar para distancia 1,50 m
    c_pil = next(c for c in cotas_temp.calcular_cotas(x.f, pil) if c.chave == "pilar_dist")
    MainWindow._editar_cota_planta(mw_fake, pil, "pilar_dist", 1.50, c_pil.extra)
    assert ET.ler_pilar(x.f, pil).ponto[1] == pytest.approx(1.50, abs=1e-5)
    assert avisos == []
    valido(x.f)
