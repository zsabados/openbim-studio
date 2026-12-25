# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07-UI: atalhos PO/JA, botoes Modelar, BarraOpcoesEsquadria, FerramentaEsquadria2D, simbolos D5, Painel/Dialogo e D6."""
import math
from types import SimpleNamespace

import ifcopenshell.guid
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from openbim_app import esquadrias as ES, paredes as PA, vistas_ifc as V
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.dialogo_tipo_esquadria import DialogoTipoEsquadria
from openbim_app.main_window import MainWindow
from openbim_app.painel_esquadria import PainelEsquadria
from openbim_app.planta2d import completo, esquadria_ferramenta as EF, esquadria_opcoes as EO, leve, ligacao, vista
from openbim_app.preferencias import ATALHOS_FABRICA
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_ui1_oraculo import _WidgetFalso
from test_f2_s07_m1_oraculo import _n0, _parede


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_atalhos_po_ja_e_botoes_separados_em_modelar(app):
    assert ATALHOS_FABRICA["porta"] == "PO" and ATALHOS_FABRICA["janela"] == "JA"
    col = ColunaFerramentas()
    acoes = list(col._acoes)
    assert len(col._divisorias) == 3
    assert acoes.index("porta") == acoes.index("parede") + 1
    assert acoes.index("janela") == acoes.index("parede") + 2
    escolhidas = []
    col.ferramenta_escolhida.connect(escolhidas.append)
    col.escolher_ferramenta("porta")
    col.escolher_ferramenta("janela")
    assert escolhidas == ["porta", "janela"]
    for w in (44, 76, 148):
        col.definir_largura(w)
        col.resize(w, col.sizeHint().height())
        col.show()
        app.processEvents()
        assert col.width() == w
        assert col.widgetForAction(col._acoes["porta"]).isVisible()
        assert col.widgetForAction(col._acoes["janela"]).isVisible()


def test_barra_opcoes_esquadria_fabrica_e_peitoril_d3_d4(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    b = EO.BarraOpcoesEsquadria()
    assert b.objectName() == "BarraOpcoesEsquadria"
    b.recarregar("porta", EO.ler_tipos(x.s, "porta"), "m")
    assert b._cb_t.count() == 3
    assert [b._cb_t.itemText(i) for i in range(3)] == [f[0] for f in ES.FABRICA_PORTAS]
    assert b.peitoril() == pytest.approx(0.0)
    assert b.fabrica() == ("Porta 70x210", "Madeira")
    b.definir_tipo("Porta 80x210")
    assert b.dimensoes() == pytest.approx((0.80, 2.10))
    assert b.fabrica() == ("Porta 80x210", "Madeira")

    b.recarregar("janela", EO.ler_tipos(x.s, "janela"), "m")
    assert b._cb_t.count() == 3
    assert [b._cb_t.itemText(i) for i in range(3)] == [f[0] for f in ES.FABRICA_JANELAS]
    assert b.peitoril() == pytest.approx(1.0)
    b.definir_tipo("Janela 120x120")
    assert b.dimensoes() == pytest.approx((1.20, 1.20))

    b.digitar_peitoril("-1")
    assert b.peitoril_valido() is False
    b.recarregar("porta", EO.ler_tipos(x.s, "porta"), "m")
    assert b.peitoril() == pytest.approx(0.0) and b.peitoril_valido() is True


@pytest.mark.parametrize("du,dn,ab_esp,dob_esp", [
    (-0.4, 0.5, True, True),
    (0.4, 0.5, True, False),
    (-0.4, -0.5, False, True),
    (0.4, -0.5, False, False),
])
def test_ferramenta_porta_2_cliques_4_quadrantes_d1(app, novo, du, dn, ab_esp, dob_esp):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    _parede(x, (0.0, 0.0), (5.0, 0.0))
    n0 = _n0(x.f)
    b = EO.BarraOpcoesEsquadria()
    b.recarregar("porta", EO.ler_tipos(x.s, "porta"), "m")
    b.definir_tipo("Porta 80x210")
    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))
    lig = SimpleNamespace(camada=cam, widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    ferr = EF.FerramentaEsquadria2D(lig, x.s, x.h, b, on_criado=lambda g, _w: criados.append(g))

    ferr.mouse_mover(2.0, 0.02)
    assert ferr.comandos() and ferr.rotulos()
    ferr.mouse_clicar(2.0, 0.02)  # 1o clique fixa posicao
    assert criados == [] and ferr._fixo is not None
    ferr.mouse_mover(2.0 + du, dn)
    ferr.mouse_clicar(2.0 + du, dn)  # 2o clique escolhe quadrante
    assert len(criados) == 1
    info = ES.ler(x.f, criados[0])
    assert info.pos_m == pytest.approx(2.0, abs=1e-5)
    assert info.abrir_esquerda is ab_esp and info.dobradica_inicio is dob_esp
    assert b.tipo() is not None  # tipo criado no IFC passa a ser reusado
    valido(x.f)


def test_ferramenta_boneca_digitada_enter_janela_1_clique_e_esc(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    _parede(x, (0.0, 0.0), (6.0, 0.0))
    n0 = _n0(x.f)
    b = EO.BarraOpcoesEsquadria()
    b.recarregar("porta", EO.ler_tipos(x.s, "porta"), "m")
    b.definir_tipo("Porta 80x210")
    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))
    lig = SimpleNamespace(camada=cam, widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    ferr = EF.FerramentaEsquadria2D(lig, x.s, x.h, b, on_criado=lambda g, _w: criados.append(g))

    # Porta: boneca 0,25 + Enter fixa pos_m=0,25+0,40=0,65 no passo 2; Esc volta ao passo 1
    ferr.mouse_mover(1.0, 0.0)
    for ch in "0,25":
        assert ferr.tecla(ord(ch), ch)
    assert ferr.tecla(Qt.Key_Return) and ferr._fixo is not None
    assert ferr.tecla(Qt.Key_Escape) and ferr._fixo is None and ferr.ativa() is True
    # Digita boneca novamente, Enter + clique no quadrante cria porta com boneca 0,25
    for ch in "0,25":
        ferr.tecla(ord(ch), ch)
    ferr.tecla(Qt.Key_Return)
    ferr.mouse_clicar(0.8, 0.5)
    assert len(criados) == 1
    assert ES.boneca(x.f, criados[0]) == pytest.approx(0.25, abs=1e-5)

    # Janela: 1 clique + boneca digitada + Enter cria direto; Esc no passo 1 sai
    b.recarregar("janela", EO.ler_tipos(x.s, "janela"), "m")
    b.definir_tipo("Janela 120x120")
    ferr.mouse_mover(5.0, 0.0)
    ferr.mouse_clicar(5.0, 0.0)
    assert len(criados) == 2
    assert ES.ler(x.f, criados[1]).peitoril == pytest.approx(1.0)
    ferr.mouse_mover(3.0, 0.0)
    for ch in "1,80":
        ferr.tecla(ord(ch), ch)
    ferr.tecla(Qt.Key_Return)
    assert len(criados) == 3
    assert ES.ler(x.f, criados[2]).pos_m == pytest.approx(2.40, abs=1e-5)
    assert ferr.tecla(Qt.Key_Escape) and ferr.ativa() is False
    valido(x.f)


def test_simbolos_2d_d5_porta_arco_janela_2_linhas_alta_oculta_e_importada(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, _ = _parede(x, (0.0, 0.0), (8.0, 0.0), alt=3.0)
    n0 = _n0(x.f)
    gp = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.0, 0.80, 2.10, 0.0, True, True, None),
                  fabrica=("Porta 80x210", "Madeira"))
    gj_vis = ES.criar(x.s, x.h, ES.GeoEsquadria("janela", w, 3.0, 1.20, 1.20, 1.0, True, True, None),
                      fabrica=("Janela 120x120", "Alumínio"))
    gj_alta = ES.criar(x.s, x.h, ES.GeoEsquadria("janela", w, 5.0, 1.20, 0.60, 1.8, True, True, None),
                       fabrica=("Janela Alta", "Alumínio"))
    # Porta importada sem OBIM_Esquadria (abrir_esquerda=None, dobradica_inicio=None)
    gp_imp = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 7.0, 0.80, 2.10, 0.0, True, True, None),
                      fabrica=("Porta 80x210", "Madeira"))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="limpar_pset"):
        el_imp = esc.arquivo.by_guid(gp_imp)
        for rel in list(el_imp.IsDefinedBy or ()):
            if rel.RelatingPropertyDefinition.Name == "OBIM_Esquadria":
                esc.arquivo.remove(rel)

    with x.s.ler() as a:
        infos = {g: ligacao.esquadria_da_entidade(a, a.by_guid(g)) for g in (gp, gj_vis, gj_alta, gp_imp)}
    calc = ligacao.LigacaoPlanta._calcular(
        SimpleNamespace(), {}, (), (n0, 1.2, (0.0, 3.0), (0.0, 0.0, 0.0)), 0, 0, esq_info=infos,
    )
    assert gp in calc.preparado and gj_vis in calc.preparado and gp_imp in calc.preparado
    assert gj_alta not in calc.preparado and gj_alta in calc.remover  # janela alta peitoril=1.8 > z_c=1.2 oculta

    cam = leve.CamadaLeve(n0, 1.2, (0.0, 3.0))
    cam.aplicar(calc.preparado)
    vp = vista.VistaPlanta(cam)
    vp.resize(400, 300)
    cmds = vp.comandos_desenho()

    cmds_p = [c for c in cmds if c.guid == gp]
    assert len([c for c in cmds_p if c.tipo == "corte"]) == 1  # folha 90
    cmds_arco = [c for c in cmds_p if c.tipo == "vista"]
    assert len(cmds_arco) == 16 and all(not c.tracejado for c in cmds_arco)

    cmds_j = [c for c in cmds if c.guid == gj_vis]
    assert len([c for c in cmds_j if c.tipo == "vista" and not c.tracejado]) == 2
    assert [c for c in cmds_j if c.tipo == "corte"] == []

    cmds_imp = [c for c in cmds if c.guid == gp_imp]
    assert len([c for c in cmds_imp if c.tipo == "corte"]) == 1
    assert [c for c in cmds_imp if c.tipo == "vista"] == []  # sem arco inventado

    assert [c for c in cmds if c.guid == gj_alta] == []

    # _trocar ignora IfcDoor/IfcWindow do completo para nao sobrescrever D5
    fake_lig = SimpleNamespace(
        _completo=(1, {
            gp: completo.Grupo(gp, "IfcDoor", (np.array([[0, 0], [1, 0]]),), (), (), None),
            w: completo.Grupo(w, "IfcWall", (np.array([[0, 0], [8, 0]]),), (), (), None),
        }),
        _rev_leve={},
        widget=vp,
    )
    ligacao.LigacaoPlanta._trocar(fake_lig)
    assert gp not in vp._completo and w in vp._completo


def test_painel_e_dialogo_esquadria_travadas_e_d6_mover(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, tp_w = _parede(x, (0.0, 0.0), (6.0, 0.0))
    w2, _ = _parede(x, (0.0, 4.0), (6.0, 4.0), tp=tp_w)
    tp_p = ES.criar_tipo(x.s, x.h, "porta", *ES.FABRICA_PORTAS[1])
    gp = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.0, 0.80, 2.10, 0.0, True, True, tp_p))
    gj = ES.criar(x.s, x.h, ES.GeoEsquadria("janela", w, 4.0, 1.20, 1.20, 1.0, True, True, None),
                  fabrica=("Janela 120x120", "Alumínio"))

    p = PainelEsquadria()
    assert p.mostrar(gp, x.s, x.h, ("m", 1.0, 2))
    assert p.btn_inverter_lado.isVisibleTo(p) and p.btn_inverter_dobradica.isVisibleTo(p)
    p.edt_peitoril.setText("0,05")
    p._peitoril_enter()
    p.edt_boneca.setText("0,30")
    p._boneca_enter()
    p.btn_inverter_lado.click()
    p.btn_inverter_dobradica.click()
    lp = ES.ler(x.f, gp)
    assert lp.peitoril == pytest.approx(0.05) and ES.boneca(x.f, gp) == pytest.approx(0.30)
    assert lp.abrir_esquerda is False and lp.dobradica_inicio is False

    # Janela esconde giro
    assert p.mostrar(gj, x.s, x.h, ("m", 1.0, 2))
    assert not p.btn_inverter_lado.isVisibleTo(p) and not p.btn_inverter_dobradica.isVisibleTo(p)

    # DialogoTipoEsquadria: material opcional + TipoComTravadas (usa exc.lista)
    dp = DialogoTipoEsquadria(x.s, x.h, "porta", ("m", 1.0, 2), avisar=lambda t: (_ for _ in ()).throw(AssertionError(t)))
    dp.edt_nome.setText("Porta Sem Mat")
    dp.edt_larg.setText("0,90")
    dp.edt_alt.setText("2,10")
    assert dp.ok() and dp.guid_tipo is not None

    # Trava gp_tr (vao com perfil circular em w2) e edita tp_p -> TipoComTravadas(lista)
    gp_tr = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w2, 2.5, 0.80, 2.10, 0.0, True, True, tp_p))
    with x.s.escrever() as esc, x.h.transacao(esc, rotulo="travar"):
        op = esc.arquivo.by_guid(gp_tr).FillsVoids[0].RelatingOpeningElement
        sol = op.Representation.Representations[0].Items[0]
        velho_prof = sol.SweptArea
        pos2d = esc.arquivo.createIfcAxis2Placement2D(esc.arquivo.createIfcCartesianPoint((0.0, 0.0)))
        sol.SweptArea = esc.arquivo.createIfcCircleProfileDef("AREA", None, pos2d, 400.0)
        ES._limpar_velhos(esc.arquivo, [velho_prof])
    confirmados = []
    de_canc = DialogoTipoEsquadria(x.s, x.h, "porta", ("m", 1.0, 2), tipo=tp_p,
                                   avisar=lambda t: (_ for _ in ()).throw(AssertionError(t)),
                                   confirmar=lambda lst: (confirmados.append(lst), False)[1])
    de_canc.edt_larg.setText("0,85")
    assert de_canc.ok() is False and confirmados
    de_ok = DialogoTipoEsquadria(x.s, x.h, "porta", ("m", 1.0, 2), tipo=tp_p,
                                 avisar=lambda t: (_ for _ in ()).throw(AssertionError(t)),
                                 confirmar=lambda _lst: True)
    de_ok.edt_larg.setText("0,85")
    assert de_ok.ok() is True

    # PainelEsquadria travada mostra "travada: motivo"
    assert p.mostrar(gp_tr, x.s, x.h, ("m", 1.0, 2))
    assert not p.edt_peitoril.isEnabled() and "travada:" in p.lbl_motivo.text().lower()

    # D6: _paredes_de inclui IfcDoor/IfcWindow e _mover_paredes desliza ao longo da parede
    fake_mw = SimpleNamespace(
        projeto=SimpleNamespace(sessao=x.s, historico=x.h),
        _confirmar_destravar_pisos=lambda _gs: True,
        _avisar_edicao=lambda msg: (_ for _ in ()).throw(AssertionError(msg)),
        _aplicar_resumo=lambda _r: None,
        tr=lambda s: s,
    )
    assert set(MainWindow._paredes_de(fake_mw, [gp, gj])) == {gp, gj}
    pos_antes = ES.ler(x.f, gp).pos_m
    MainWindow._mover_paredes(fake_mw, [gp], (0.5, 9.0, 0.0))  # componente Y normal ignorada
    assert ES.ler(x.f, gp).pos_m == pytest.approx(pos_antes + 0.5, abs=1e-5)
    valido(x.f)
