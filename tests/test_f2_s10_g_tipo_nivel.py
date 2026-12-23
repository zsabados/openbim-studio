# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S10: listas de tipo e de nível no painel Propriedades."""
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from openbim_app import esquadrias as ES, niveis as N, paredes as PA
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import _w
from test_f2_s10_f_painel import _cena, _janela, app  # noqa: F401  (fixture)
from test_f2_s10_props_oraculo import esquadria, geo


def _escolher(x, nome, texto):
    c = x.p.combos[nome]
    i = c.findText(texto)
    assert i >= 0 and c.isEnabled()
    c.setCurrentIndex(i)
    c.activated.emit(i)


def test_varias_mostram_varios_e_tipo_e_nivel_valem_para_todas_num_passo(app, novo):  # noqa: F811
    x = _cena(app, novo)
    c = _w(x, ((0, 5), (4, 5)), esp=0.2)
    x.c.selecao_mudou([x.a, c])
    tipo, nivel = x.p.combos["tipo"], x.p.combos["nivel"]
    assert tipo.currentIndex() == -1 and tipo.placeholderText() == "vários" and x.pp.painel_parede.cmb_tipo.isHidden()
    assert nivel.currentText() == "Térreo"
    _escolher(x, "tipo", "Parede 20 cm")
    assert {geo(x, g).espessura for g in (x.a, c)} == {0.2} and len(x.passos) == 1 and tipo.currentText() == "Parede 20 cm"
    _escolher(x, "nivel", "Cobertura")
    assert {geo(x, g).nivel for g in (x.a, c)} == {nivel.currentData()} and len(x.passos) == 2


def test_interferencia_pergunta_cancelar_volta_e_continuar_aplica(app, novo):  # noqa: F811
    x = _cena(app, novo)
    cob = N.ler_niveis(x.f)[-1]  # de cima da Cobertura até "Baixo" há só 1,5 m
    N.aplicar(x.s, x.h, [N.Inserir(cob.guid, True, "Baixo", cob.cota + 1500.0)])
    d = _w(x, ((0, 8), (4, 8)))
    PA.mudar(x.s, x.h, d, topo_preso=True)
    esquadria(x, d, 2.0, ES.FABRICA_PORTAS[1])
    x.c.selecao_mudou([d])
    rev, resposta, vistas = x.h.revisao, [False], []
    x.p.confirmar = lambda problemas: vistas.append(problemas) or resposta[0]
    _escolher(x, "nivel", "Cobertura")
    assert vistas and x.h.revisao == rev and x.p.combos["nivel"].currentText() == "Térreo" and not x.passos
    resposta[0] = True
    _escolher(x, "nivel", "Cobertura")
    assert len(x.passos) == 1 and x.p.combos["nivel"].currentText() == "Cobertura"


def test_porta_nivel_so_leitura_fabrica_e_classes_misturadas(app, novo):  # noqa: F811
    x = _cena(app, novo)
    p = esquadria(x, x.a, 2.0, ES.FABRICA_PORTAS[1])
    porta = p.guid if hasattr(p, "guid") else x.f.by_type("IfcDoor")[0].GlobalId
    x.c.selecao_mudou([porta])
    assert not x.p.combos["nivel"].isEnabled() and x.p.combos["nivel"].toolTip() == "O nível é o da parede."
    _escolher(x, "tipo", ES.FABRICA_PORTAS[0][0])  # ainda fora do projeto
    assert x.p.combos["tipo"].currentText() == ES.FABRICA_PORTAS[0][0] and len(x.passos) == 1
    x.c.selecao_mudou([porta, x.a])
    assert x.p.topo.isHidden()
    x.c.selecao_mudou([])
    assert x.p.topo.isHidden() and x.p.isHidden()


def test_na_janela_editar_tipo_segue_o_tipo_escolhido_na_lista(app, tmp_path, monkeypatch):  # noqa: F811
    x = _janela(tmp_path, monkeypatch, "2,80")  # texto igual: nada a gravar
    pr = x.w.projeto
    with pr.sessao.ler() as f:
        n0 = f.by_type("IfcBuildingStorey")[0].GlobalId
    PA.criar(pr.sessao, pr.historico, PA.Geo(n0, (0, 5), (4, 5), 0.0, 2.8, 0.2, "eixo", None),
             fabrica=("Parede 20 cm", "Alvenaria"))
    x.w._ctrl_propriedades.refrescar()
    _escolher(x, "tipo", "Parede 20 cm")
    assert not x.w._produtos_3d and x.w.painel_modelo._raiz_original is None  # sem 3D a janela não recarrega sozinha
    x.w._ctrl_propriedades.refrescar()  # o que `_aplicar_resumo` faz com o projeto aberto
    pp = x.w.painel_propriedades.painel_parede
    assert pp.cmb_tipo.currentData() == x.p.combos["tipo"].currentData() and pp.btn_editar_tipo.isEnabled()
    x.w.close()


def test_roda_do_mouse_nao_troca_tipo_nem_nivel(app, novo):  # noqa: F811
    x = _cena(app, novo)
    c = _w(x, ((0, 5), (4, 5)), esp=0.2)
    x.c.selecao_mudou([x.a, c])
    for cmb in x.p.combos.values():
        antes = cmb.currentIndex()
        for delta in (-120, 120):
            p = QPointF(5, 5)
            QApplication.sendEvent(cmb, QWheelEvent(p, p, QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
                                                    Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
        assert cmb.currentIndex() == antes
    assert not x.passos
