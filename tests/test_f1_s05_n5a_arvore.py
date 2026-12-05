# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N5a (parte 1): arvore do modelo mostra o estado de visibilidade e pede o menu de contexto (oraculo do lider).

Decisao do PO (05/12): sem janela "Por que nao vejo isto?". A explicacao do oculto mora na propria arvore:
- elemento oculto (manual, por categoria ou por isolamento): texto termina em " [Oculto]", fica cinza, dica (tooltip)
  traz o texto das regras (`Visibilidade.motivos`);
- elemento sem geometria: sem sufixo, dica explica;
- visivel: igual a hoje (sem sufixo, sem cor propria).
Clique direito na arvore emite `menu_contexto_pedido(guids: tuple, pos_global)`; a selecao vira a do item clicado se ele
nao estava selecionado; categoria/pavimento = todos os elementos abaixo.
Mutantes: sem sufixo; sufixo em visivel; cor em visivel; dica sem motivo; vis=None nao volta ao normal; sem atualizacao ao
mudar a regra; menu que ignora a selecao multipla; menu sem trocar a selecao ao clicar fora dela; clique no vazio emite.
"""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import ModeloArvore, PainelModelo
from openbim_app.visibilidade import Visibilidade

G = {"a": "Parede 1", "b": "Parede 2", "c": "Porta 1", "d": "Sofa"}
CL = {"a": "IfcWall", "b": "IfcWall", "c": "IfcDoor", "d": "IfcFurniture"}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _raiz():
    def cat(classe, guids):
        return No("categoria", classe, None, classe, len(guids), tuple(No("elemento", G[g], g, classe, 1) for g in guids))
    pav = No("pavimento", "Terreo", None, None, 4, (cat("IfcWall", "ab"), cat("IfcDoor", "c"), cat("IfcFurniture", "d")))
    return No("projeto", "Casa", None, None, 4, (pav,))


def _vis(com_desenho="abc"):  # d sem geometria
    return Visibilidade(CL, com_desenho=com_desenho)


@pytest.fixture
def modelo(qapp):
    m = ModeloArvore()
    m.definir_raiz(_raiz())
    return m


def _idx(m, g):
    return m.indices_para_guids([g])[0]


def _texto(m, g):
    return m.data(_idx(m, g), Qt.ItemDataRole.DisplayRole)


def _dica(m, g):
    return m.data(_idx(m, g), Qt.ItemDataRole.ToolTipRole) or ""


def _cor(m, g):
    return m.data(_idx(m, g), Qt.ItemDataRole.ForegroundRole)


def test_visivel_fica_igual_a_hoje(modelo):
    antes = {g: _texto(modelo, g) for g in G}
    modelo.definir_visibilidade(_vis())
    for g in "abc":
        assert _texto(modelo, g) == antes[g] and "[Oculto]" not in _texto(modelo, g)
        assert _cor(modelo, g) is None


def test_oculto_manual_tem_sufixo_cor_e_dica(modelo):
    v = _vis()
    v.ocultar_elementos(["a"])
    modelo.definir_visibilidade(v)
    assert _texto(modelo, "a").endswith(" [Oculto]") and _texto(modelo, "a").startswith("Parede 1")
    assert _cor(modelo, "a") is not None
    assert v.motivos("a")[0].texto in _dica(modelo, "a")
    assert "[Oculto]" not in _texto(modelo, "b") and _cor(modelo, "b") is None


def test_oculto_por_categoria_e_por_isolamento(modelo):
    v = _vis()
    v.ocultar_categoria("IfcWall")
    modelo.definir_visibilidade(v)
    assert all(_texto(modelo, g).endswith(" [Oculto]") for g in "ab")
    assert v.motivos("a")[0].texto in _dica(modelo, "a")
    v.mostrar_tudo()
    v.isolar(["c"])
    modelo.atualizar_visibilidade()
    assert _texto(modelo, "a").endswith(" [Oculto]") and "[Oculto]" not in _texto(modelo, "c")
    assert v.motivos("a")[0].texto in _dica(modelo, "a")


def test_sem_geometria_sem_sufixo_mas_com_dica(modelo):
    v = _vis()
    modelo.definir_visibilidade(v)
    assert "[Oculto]" not in _texto(modelo, "d")
    assert v.motivos("d")[0].texto in _dica(modelo, "d")


def test_atualizar_emite_e_reflete_a_mudanca(modelo):
    v = _vis()
    modelo.definir_visibilidade(v)
    avisos = []
    modelo.dataChanged.connect(lambda *a: avisos.append(1))
    modelo.layoutChanged.connect(lambda *a: avisos.append(1))
    modelo.modelReset.connect(lambda *a: avisos.append(1))
    v.ocultar_elementos(["b"])
    modelo.atualizar_visibilidade()
    assert avisos and _texto(modelo, "b").endswith(" [Oculto]")
    v.mostrar_elementos(["b"])
    modelo.atualizar_visibilidade()
    assert "[Oculto]" not in _texto(modelo, "b")


def test_visibilidade_none_volta_ao_normal(modelo):
    v = _vis()
    v.ocultar_elementos(["a"])
    modelo.definir_visibilidade(v)
    modelo.definir_visibilidade(None)
    assert "[Oculto]" not in _texto(modelo, "a") and _cor(modelo, "a") is None
    modelo.atualizar_visibilidade()  # sem vis: nao quebra


def test_visibilidade_sobrevive_a_novo_definir_raiz(modelo):
    v = _vis()
    v.ocultar_elementos(["a"])
    modelo.definir_visibilidade(v)
    modelo.definir_raiz(_raiz())
    assert _texto(modelo, "a").endswith(" [Oculto]")


# ---------- clique direito ----------
@pytest.fixture
def painel(qapp):
    p = PainelModelo()
    p.resize(400, 500)
    p.definir_arvore(_raiz())
    p.arvore_view.expandAll()
    p.show()
    qapp.processEvents()
    yield p
    p.close()


def _ponto(p, g):
    return p.arvore_view.visualRect(p.modelo_arvore().indices_para_guids([g])[0]).center()


def _clicar_direito(p, ponto):
    emitidos = []
    p.menu_contexto_pedido.connect(lambda guids, pos: emitidos.append((guids, pos)))
    p.arvore_view.customContextMenuRequested.emit(ponto)
    return emitidos


def test_politica_de_menu_e_personalizada(painel):
    assert painel.arvore_view.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu


def test_clique_direito_em_item_nao_selecionado_seleciona_so_ele(painel):
    em = _clicar_direito(painel, _ponto(painel, "c"))
    assert len(em) == 1 and em[0][0] == ("c",)
    assert [i.internalPointer().guid for i in painel.arvore_view.selectionModel().selectedRows()] == ["c"]


def test_clique_direito_em_item_da_selecao_multipla_usa_toda_a_selecao(painel):
    painel.arvore_view.selectionModel().clearSelection()
    for g in "ab":
        painel.arvore_view.selectionModel().select(
            painel.modelo_arvore().indices_para_guids([g])[0],
            painel.arvore_view.selectionModel().SelectionFlag.Select | painel.arvore_view.selectionModel().SelectionFlag.Rows)
    em = _clicar_direito(painel, _ponto(painel, "a"))
    assert len(em) == 1 and set(em[0][0]) == {"a", "b"}


def test_clique_direito_em_categoria_leva_os_elementos_dela(painel):
    m = painel.modelo_arvore()
    cat = next(i for i in (m.index(r, 0, m.index(0, 0, m.index(0, 0))) for r in range(3))
               if i.internalPointer().classe == "IfcWall")
    ponto = painel.arvore_view.visualRect(cat).center()
    em = _clicar_direito(painel, ponto)
    assert len(em) == 1 and set(em[0][0]) == {"a", "b"}


def test_clique_direito_no_vazio_nao_emite(painel):
    assert _clicar_direito(painel, QPoint(2, painel.arvore_view.viewport().height() - 2)) == []
