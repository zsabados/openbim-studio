# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-S10-F: campos de altura e textos no painel Propriedades."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import ifcopenshell
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import esquadrias as ES, paredes as PA
from openbim_app.propriedades_ligacao import ControladorPropriedades
from openbim_app.propriedades_painel import PainelPropriedades
from openbim_app.sessao_modelo import ModeloOcupado
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (fixture)
from test_f2_s04c_oraculo import A, B, _abrir, _w
from test_f2_s10_props_oraculo import esquadria, geo


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _cena(app, novo):  # noqa: F811
    x = _abrir(novo)
    x.a, x.b = _w(x, A), _w(x, B, alt=3.0)
    x.pp = PainelPropriedades()
    x.c = ControladorPropriedades(x.pp)
    x.c.definir_sessao(x.s)
    x.c.fonte_edicao = lambda: (x.s, x.h)
    x.p, x.passos = x.pp.painel_campos, []
    x.p.editou.connect(x.passos.append)
    return x


def _digitar(x, nome, texto, enter=True):
    ed = x.p.campos[nome]
    ed.selectAll()
    QTest.keyClicks(ed, texto) if texto else QTest.keyClick(ed, Qt.Key.Key_Delete)
    if enter:
        QTest.keyClick(ed, Qt.Key.Key_Return)


def test_textos_em_lote_um_passo_e_vario_vazio_nao_apaga(app, novo):  # noqa: F811
    x = _cena(app, novo)
    x.c.selecao_mudou([x.a, x.b])
    _digitar(x, "descricao", "externa")
    assert [x.f.by_guid(g).Description for g in (x.a, x.b)] == ["externa"] * 2 and len(x.passos) == 1
    _digitar(x, "observacoes", "")  # campo vazio sem mexer de verdade
    assert len(x.passos) == 1
    x.c.selecao_mudou([x.a])  # peça chamada "vários" não vira texto de fundo
    x.p.campos["nome"].setText("vários")  # QTest não digita acento
    QTest.keyClick(x.p.campos["nome"], Qt.Key.Key_Return)
    assert x.p.campos["nome"].text() == "vários" and x.p.campos["nome"].placeholderText() == ""


def test_parede_com_porta_edita_altura_e_campo_antigo_fica_escondido(app, novo):  # noqa: F811
    x = _cena(app, novo)
    esquadria(x, x.a, 2.0, ES.FABRICA_PORTAS[1])
    x.c.selecao_mudou([x.a])
    assert x.pp.painel_parede.edt_altura.isHidden() and "porta ou janela" in x.pp.painel_parede.lbl_motivo.text()
    _digitar(x, "altura", "0")
    assert x.p.lbl_erro.text() == "A altura precisa ser maior que zero e no máximo 100,00 m."
    _digitar(x, "altura", "3,10")
    assert geo(x, x.a).altura == 3.1
    PA.mudar(x.s, x.h, x.b, topo_preso=True)  # topo preso não edita e diz o motivo
    x.c.selecao_mudou([x.b])
    assert x.p.campos["altura"].isReadOnly() and "Topo preso" in x.p.campos["altura"].toolTip()


def test_trocar_selecao_grava_na_de_antes_e_trocar_projeto_descarta(app, novo):  # noqa: F811
    x = _cena(app, novo)
    x.c.selecao_mudou([x.a])
    _digitar(x, "altura", "2,40", enter=False)
    x.c.selecao_mudou([x.b])
    assert geo(x, x.a).altura == 2.4 and geo(x, x.b).altura == 3.0 and x.p.campos["altura"].text() == "3,00"
    rev = x.h.revisao
    _digitar(x, "altura", "2,20", enter=False)
    x.c.definir_sessao(None)
    assert x.h.revisao == rev and x.p.isHidden()


def _janela(tmp_path, monkeypatch, altura):
    from openbim_app import main_window as MW
    ifc, salvo = tmp_path / "Casa.ifc", tmp_path / "Minha.ifc"
    monkeypatch.setattr(MW.QFileDialog, "getSaveFileName", lambda *a, **k: (str(salvo), ""))  # IFC de fora pede destino
    perguntas = []
    monkeypatch.setattr(MW, "confirmar_alteracoes_nao_salvas", lambda *a, **k: perguntas.append(1) or "salvar")
    casa("IFC4", "MILLIMETRE").write(str(ifc))
    w = MW.MainWindow()
    w.show_error_dialogs = False
    w.abrir_projeto_ui(str(ifc), ja_confirmado=True)
    for _ in range(500):
        if w.projeto is not None:
            break
        QTest.qWait(20)
    assert w.projeto
    pr = w.projeto
    with pr.sessao.ler() as f:
        n0 = f.by_type("IfcBuildingStorey")[0].GlobalId
    g = PA.criar(pr.sessao, pr.historico, PA.Geo(n0, (0, 0), (4, 0), 0.0, 2.8, 0.15, "eixo", None),
                 fabrica=("Parede 15 cm", "Alvenaria"))
    assert w.salvar_projeto()
    w._ctrl_propriedades._unidade, w.abertura_em_curso = None, lambda: False  # metros; o 3D não carrega sem tela
    p = w.painel_propriedades.painel_campos
    w._ctrl_propriedades.definir_sessao(w.projeto.sessao)
    w._ctrl_propriedades.selecao_mudou([g])
    _digitar(SimpleNamespace(p=p), "altura", altura, enter=False)

    def lida():
        with w.projeto.sessao.ler() as f:
            return PA.ler(f, g).altura
    return SimpleNamespace(w=w, p=p, perguntas=perguntas, lida=lida, disco=lambda: PA.ler(ifcopenshell.open(str(salvo)), g).altura)


@pytest.mark.parametrize("como", ["salvar", "fechar"])
def test_texto_sem_enter_entra_antes_de_salvar_e_fechar(app, tmp_path, monkeypatch, como):
    x = _janela(tmp_path, monkeypatch, "2,40")
    if como == "salvar":
        x.w.action_save.setEnabled(True)  # desligado só porque a abertura do 3D não termina
        x.w.action_save.trigger()
        assert x.lida() == pytest.approx(2.4) and not x.w._projeto_modificado(x.w.projeto)
    else:
        x.w.close()
        assert x.perguntas  # sem gravar antes, fecharia sem perguntar e perderia o texto
    assert x.disco() == pytest.approx(2.4)
    x.w.close()


def test_desfazer_leva_o_pendente_e_refazer_o_descarta(app, tmp_path, monkeypatch):
    x = _janela(tmp_path, monkeypatch, "2,40")
    atualizar = x.w._ctrl_propriedades.refrescar  # sem 3D a janela não chama sozinha
    x.w.desfazer_global()
    atualizar()
    assert x.lida() == pytest.approx(2.8)
    _digitar(x, "altura", "2,20", enter=False)
    x.w.desfazer_global(refazer=True)
    atualizar()
    assert x.lida() == pytest.approx(2.4)
    x.w.close()


@pytest.mark.parametrize("ocupado", [False, True])
def test_recusa_aborta_salvar_e_fechar(app, tmp_path, monkeypatch, ocupado):
    x = _janela(tmp_path, monkeypatch, "2,40" if ocupado else "0")
    if ocupado:
        monkeypatch.setattr("openbim_app.propriedades_edicao.mudar", MagicMock(side_effect=ModeloOcupado("x")))
    assert not x.w.salvar_projeto() and not x.w.close()
    assert x.p.lbl_erro.text() and x.disco() == pytest.approx(2.8)
    x.p.reverter()
    assert x.w.close()


def test_arvore_nao_cria_item_no_python(app):
    """Item criado no Python, num endereço com invólucro velho do shiboken, derruba o programa em removeRows (Windows)."""
    import shiboken6
    from PySide6.QtGui import QStandardItem
    from openbim_app.propriedades_modelo import Ficha, Grupo, Linha

    def itens():
        return {id(o) for o in shiboken6.getAllValidWrappers() if isinstance(o, QStandardItem)}
    antes, p = itens(), PainelPropriedades()
    for n in (3, 1, 2):
        p.definir_ficha(Ficha("g", "P", "IfcWall", "Paredes", (Grupo("Pset", (Linha("a", "b"),) * n, "pset"),)))
    m = p.arvore_view.model()
    assert m.rowCount(m.index(0, 0)) == 2 and itens() <= antes
    p.limpar()
    assert (m.rowCount(), m.columnCount()) == (0, 3) and itens() <= antes
