# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V4-C4b: painel direito (Ajustes e Navegador do projeto) no padrão do design v4."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLabel

from openbim_app.arvore_painel import PainelModelo
from openbim_app.painel_parede import PainelParede
from openbim_app.propriedades_painel import PainelPropriedades
from openbim_app.tema import TOKENS


def _qapp():
    return QApplication.instance() or QApplication([])


def test_titulos_visiveis_dos_paineis():
    _qapp()
    p, m = PainelPropriedades(), PainelModelo()
    assert p.titleBarWidget().text() == "Ajustes" and p.titleBarWidget().height() == 36
    assert m.titleBarWidget().text() == "Navegador do projeto"
    assert p.objectName() == "PainelPropriedades" and m.objectName() == "PainelModelo"


def test_rotulo_em_coluna_fixa_de_88_px_e_cor():
    _qapp()
    pp = PainelParede()
    rotulos = [w for w in pp.findChildren(QLabel) if w.text() in ("Tipo", "Linha")]
    assert rotulos and all(w.width() == 88 or w.minimumWidth() == 88 == w.maximumWidth() for w in rotulos)
    assert TOKENS["text-secondary"] in pp.styleSheet() and TOKENS["text-secondary"] == "#595959"


def test_erro_em_vermelho_e_esc_restaura():
    _qapp()
    pp = PainelParede()
    pp._txt = "2,80 m"
    pp.edt_altura.setText("-2,00")
    pp._invalido()
    ss = pp.edt_altura.styleSheet()
    assert TOKENS["danger"] == "#C92A2A" and ss.count("#C92A2A") == 2 and "fdd" not in ss
    pp.eventFilter(pp.edt_altura, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert pp.edt_altura.text() == "2,80 m" and pp.edt_altura.styleSheet() == ""


def test_selecao_da_arvore_azul_cheio_texto_branco():
    _qapp()
    m = PainelModelo()
    qss_cont = m.widget().styleSheet()
    qss_arv = m.arvore_view.styleSheet()
    assert "QTreeView::item:selected" in qss_arv and "#E8F5FF" in qss_arv and "#1A1A1A" in qss_arv
    assert "show-decoration-selected: 1" in qss_arv and "min-height: 24px" in qss_arv
    assert "#F5F5F5" in qss_cont


def test_ajustes_inverter_so_icone_combos_estilo_e_links():
    _qapp()
    pp = PainelParede()
    assert pp.btn_inverter.text() == "" and not pp.btn_inverter.icon().isNull() and pp.btn_inverter.toolTip() == "Inverter lado"
    g = pp.layout()
    assert g.getItemPosition(g.indexOf(pp.btn_inverter))[0] == g.getItemPosition(g.indexOf(pp.cmb_linha))[0]
    assert pp.cmb_tipo.parent() is pp.cont_tipo is pp.btn_editar_tipo.parent() and g.getItemPosition(g.indexOf(pp.cont_tipo))[3] == 3
    assert not [w for w in pp.findChildren(QLabel) if w.text() == "Tipo"]
    assert g.getItemPosition(g.indexOf(pp.rad_nivel))[3] == 3  # tipo em largura inteira; radio com texto visivel
    ss = pp.styleSheet()
    assert f"QComboBox {{ background: {TOKENS['bg-subtle']}" in ss and TOKENS["border-control"] in ss and TOKENS["bg-subtle"] == "#FAFAFA"
    assert TOKENS["accent-pressed"] == "#0975C7" and TOKENS["accent-pressed"] in ss
    assert pp.btn_editar_tipo.isFlat() and pp.btn_novo_tipo.isFlat()


def test_seta_ao_lado_de_editar_tipo_abre_menu_com_novo_tipo():
    _qapp()
    pp = PainelParede()
    vistos = []
    pp.novo_tipo_pedido.connect(lambda: vistos.append(1))
    assert pp.btn_novo_tipo.isHidden() and pp.btn_mais_tipo.parent() is pp.btn_editar_tipo.parent() is pp.cont_tipo
    assert [a.text() for a in pp.menu_tipo.actions()] == ["Novo tipo…"]
    pp.act_novo_tipo.trigger()
    assert vistos == [1]


def test_abas_dock_topo_somente_icone():
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QMainWindow, QTabBar, QTabWidget
    from openbim_app.tema import configurar_abas_dock_v4
    app = _qapp()
    w = QMainWindow()
    w.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
    p, m = PainelPropriedades(w), PainelModelo(w)
    configurar_abas_dock_v4(w, {m: "tree", p: "adj"})
    w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, p)
    w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, m)
    w.tabifyDockWidget(p, m)
    w.show()
    m.raise_()
    app.processEvents()
    barra = next(b for b in w.findChildren(QTabBar) if b.parent() is w)
    img = barra.grab().toImage()
    assert w.tabPosition(Qt.DockWidgetArea.RightDockWidgetArea) == QTabWidget.TabPosition.North
    assert barra.height() == 34 and barra.tabRect(1).width() <= 32
    assert [barra.tabToolTip(i) for i in range(barra.count())] == ["Propriedades", "Modelo"]
    assert img.pixelColor(40, 6) == QColor("#0D99FF") and img.pixelColor(10, 6) == QColor("#FFFFFF")
    assert p.windowTitle() == "Propriedades" and m.windowTitle() == "Modelo"
    w.close()


def test_ajustes_alinhamento_coluna_unica_sem_linhas_por_campo(tmp_path, monkeypatch):
    from openbim_app import novo_projeto as NP, paredes as PA
    from openbim_app.painel_vista import QSS_AJUSTE_LINHAS
    from openbim_app.tema import montar_qss
    from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
    from test_f1_s08_c6b1_oraculo import _abrir_e_esperar

    assert "QMainWindow::separator" in montar_qss() and "#E6E6E6" in montar_qss()
    assert "border-bottom" not in QSS_AJUSTE_LINHAS

    obra = tmp_path / "obra"
    obra.mkdir()
    casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.resize(1160, 720)
        w.show()
        _abrir_e_esperar(w, casa)
        assert _aguardar(lambda: w.projeto is not None and not w.abertura_em_curso(), 10.0)
        with w.projeto.sessao.ler() as f:
            n0 = f.by_type("IfcBuildingStorey")[0].GlobalId
        g = PA.criar(w.projeto.sessao, w.projeto.historico, PA.Geo(n0, (0, 0), (4, 0), 0.0, 3.0, 0.20, "eixo", None), fabrica=("Parede 20 cm", "Alvenaria"))
        with w.projeto.sessao.escrever() as esc, w.projeto.historico.transacao(esc) as t:
            t.ifc.by_guid(g).Name = "Basic Wall:Genérico - 200 mm:2225063"
        w._aplicar_resumo()
        w._ctrl_propriedades.selecao_mudou([g])
        QApplication.processEvents()
        QApplication.processEvents()

        pp = w.painel_propriedades
        pc = pp.painel_campos
        xs = [
            ctrl.mapTo(pp, ctrl.rect().topLeft()).x()
            for ctrl in (pp.painel_parede.cmb_linha, pc.combos["nivel"], pc.cmb_modo,
                         pc.campos["nome"], pc.campos["descricao"], pc.campos["observacoes"])
        ]
        assert len(set(xs)) == 1, xs
        assert pc.campos["nome"].cursorPosition() == 0
        assert bool(pc.campos["nome"].alignment() & Qt.AlignmentFlag.AlignLeft)
        assert pc._linhas["altura"][0].height() >= 50
