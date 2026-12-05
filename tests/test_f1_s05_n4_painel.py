# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N4: oraculo do painel Visibilidade (escrito pelo lider).

Decisoes do PO (05/12): ocultar/isolar temporarios; Redefinir volta tudo; painel "Ocultos" lista o que esta escondido;
clicar em um item mostra a regra que o esconde, com botao para desfazer.
"""
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.visibilidade import Visibilidade
from openbim_app.visibilidade_painel import PainelVisibilidade

# guid -> (nome, classe)
ELEM = {"a": ("Parede 1", "IfcWall"), "b": ("Parede 2", "IfcWall"), "c": ("Porta 1", "IfcDoor"), "d": ("Laje 1", "IfcSlab")}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _p(qapp):
    vis = Visibilidade({g: c for g, (_, c) in ELEM.items()}, com_desenho=ELEM)
    p = PainelVisibilidade(vis, ELEM)
    p.resize(280, 500)
    p.show()
    avisos = []
    p.mudou.connect(lambda: avisos.append(1))
    return p, vis, avisos


def _textos(p):
    return [p.lista_ocultos.item(i).text() for i in range(p.lista_ocultos.count())]


def test_comeca_vazio_e_botoes_de_selecao_desligados(qapp):
    p, vis, _ = _p(qapp)
    assert p.lista_ocultos.count() == 0
    assert not p.btn_ocultar.isEnabled() and not p.btn_isolar.isEnabled()
    assert not p.btn_redefinir.isEnabled()
    assert not p.btn_mostrar.isEnabled()
    assert not p.slider_transp.isEnabled()


def test_ocultar_a_selecao_lista_e_avisa(qapp):
    p, vis, avisos = _p(qapp)
    p.definir_selecao(("a", "c"))
    assert p.btn_ocultar.isEnabled() and p.btn_isolar.isEnabled()
    p.btn_ocultar.click()
    assert vis.ocultos() == {"a", "c"}
    assert len(avisos) == 1
    textos = _textos(p)
    assert len(textos) == 2 and any("Parede 1" in t for t in textos) and any("Porta 1" in t for t in textos)
    assert p.btn_redefinir.isEnabled()


def test_isolar_esconde_o_resto_e_lista(qapp):
    p, vis, avisos = _p(qapp)
    p.definir_selecao(("b",))
    p.btn_isolar.click()
    assert vis.ocultos() == {"a", "c", "d"}
    assert p.lista_ocultos.count() == 3 and len(avisos) == 1


def test_clicar_num_item_mostra_a_regra_e_o_botao_mostrar(qapp):
    p, vis, _ = _p(qapp)
    vis.ocultar_categoria("IfcWall")
    p.atualizar()
    assert p.lista_ocultos.count() == 2
    p.lista_ocultos.setCurrentRow(0)
    assert "oculta" in p.lbl_motivo.text().lower()
    assert p.btn_mostrar.isEnabled()


def test_mostrar_este_desfaz_a_regra_por_elemento(qapp):
    p, vis, avisos = _p(qapp)
    p.definir_selecao(("a", "c"))
    p.btn_ocultar.click()
    avisos.clear()
    p.lista_ocultos.setCurrentRow(0)
    nome = p.lista_ocultos.currentItem().text()
    p.btn_mostrar.click()
    assert len(vis.ocultos()) == 1 and len(avisos) == 1
    assert p.lista_ocultos.count() == 1 and p.lista_ocultos.item(0).text() != nome
    assert p.lbl_motivo.text() == "" and not p.btn_mostrar.isEnabled()


def test_mostrar_este_desfaz_regra_de_categoria_e_de_isolamento(qapp):
    p, vis, _ = _p(qapp)
    vis.ocultar_categoria("IfcWall")
    vis.isolar(["a", "c"])  # a: categoria oculta + isolado; b: categoria + isolamento; d: isolamento
    p.atualizar()
    # item de d: so isolamento; "mostrar" limpa o isolamento
    for i in range(p.lista_ocultos.count()):
        if "Laje 1" in p.lista_ocultos.item(i).text():
            p.lista_ocultos.setCurrentRow(i)
    p.btn_mostrar.click()
    assert "d" not in vis.ocultos()
    # item de a (categoria oculta): "mostrar" liga a categoria de volta
    for i in range(p.lista_ocultos.count()):
        if "Parede 1" in p.lista_ocultos.item(i).text():
            p.lista_ocultos.setCurrentRow(i)
    p.btn_mostrar.click()
    assert "a" not in vis.ocultos() and "b" not in vis.ocultos()


def test_redefinir_limpa_tudo_e_avisa(qapp):
    p, vis, avisos = _p(qapp)
    p.definir_selecao(("a",))
    p.btn_ocultar.click()
    avisos.clear()
    p.btn_redefinir.click()
    assert not vis.alterada() and p.lista_ocultos.count() == 0 and len(avisos) == 1
    assert not p.btn_redefinir.isEnabled()


def test_transparencia_do_slider_vai_para_a_selecao(qapp):
    p, vis, avisos = _p(qapp)
    p.definir_selecao(("a", "b"))
    assert p.slider_transp.isEnabled()
    assert p.slider_transp.minimum() == 10 and p.slider_transp.maximum() == 100 and p.slider_transp.value() == 100
    p.slider_transp.setValue(40)
    assert vis.transparentes() == {"a": 0.4, "b": 0.4}
    assert len(avisos) >= 1
    p.slider_transp.setValue(100)
    assert vis.transparentes() == {}


def test_slider_mostra_o_valor_da_selecao_ao_trocar(qapp):
    p, vis, _ = _p(qapp)
    vis.definir_transparencia(["a"], 0.3)
    p.definir_selecao(("a",))
    assert p.slider_transp.value() == 30
    p.definir_selecao(("c",))
    assert p.slider_transp.value() == 100
    p.definir_selecao(())
    assert not p.slider_transp.isEnabled()


def test_lista_grande_e_cortada_com_aviso(qapp):
    elem = {f"g{i}": (f"E{i}", "IfcWall") for i in range(1200)}
    vis = Visibilidade({g: c for g, (_, c) in elem.items()}, com_desenho=elem)
    p = PainelVisibilidade(vis, elem)
    vis.ocultar_categoria("IfcWall")
    p.atualizar()
    assert p.lista_ocultos.count() <= 501
    assert "700" in p.lista_ocultos.item(p.lista_ocultos.count() - 1).text()


def test_limpar_isolamento_no_motor(qapp):
    vis = Visibilidade({"a": "IfcWall", "b": "IfcDoor"}, com_desenho=("a", "b"))
    vis.isolar(["a"])
    v0 = vis.versao
    vis.limpar_isolamento()
    assert vis.ocultos() == frozenset() and vis.versao == v0 + 1
    vis.limpar_isolamento()  # sem isolamento: nada muda
    assert vis.versao == v0 + 1
