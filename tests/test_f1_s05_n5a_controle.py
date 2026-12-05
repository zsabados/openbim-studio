# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N5a (parte 2): controlador que liga Visibilidade, arvore, menu, popover Camadas e viewport (oraculo do lider).

Contrato (`openbim_app.visibilidade_controle.ControladorVisibilidade(painel_modelo, viewport)`):
- `definir_modelo(elementos: guid -> (nome, classe), com_desenho: iterable)` cria a `Visibilidade` e zera o viewport;
- `vis` (propriedade) devolve a Visibilidade atual ou None;
- `menu(guids)` -> QMenu (o de `menu_contexto`) cujas acoes, ao disparar, mudam a regra e chamam `aplicar()`;
- `popover(parent=None)` -> PopoverCamadas ligado a mesma Visibilidade; `mudou` do popover chama `aplicar()`;
- `aplicar()`: `viewport.definir_ocultos(sorted(vis.ocultos()))`, `viewport.definir_transparencias(vis.transparentes())`,
  `modelo_arvore().atualizar_visibilidade()`;
- `limpar()`: esquece a Visibilidade, zera viewport e arvore (`definir_visibilidade(None)`);
- clique direito na arvore (`menu_contexto_pedido`) chama `_exibir(menu, pos)` (metodo trocavel nos testes).
Mutantes: menu que nao aplica ao viewport; aplicar sem transparencia; sem atualizar arvore; limpar que mantem regra;
popover desligado do controlador; sinal da arvore nao ligado; `aplicar` sem modelo quebra.
"""
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import PainelModelo
from openbim_app.visibilidade_controle import ControladorVisibilidade

ELEM = {"a": ("Parede 1", "IfcWall"), "b": ("Parede 2", "IfcWall"), "c": ("Porta 1", "IfcDoor")}


class VpFalso:
    def __init__(self):
        self.ocultos, self.transp, self.chamadas = [], {}, 0

    def definir_ocultos(self, guids):
        self.ocultos, self.chamadas = list(guids), self.chamadas + 1

    def definir_transparencias(self, itens):
        self.transp = dict(itens)


def _raiz():
    def cat(classe, guids):
        return No("categoria", classe, None, classe, len(guids), tuple(No("elemento", ELEM[g][0], g, classe, 1) for g in guids))
    return No("projeto", "Casa", None, None, 3, (No("pavimento", "T", None, None, 3, (cat("IfcWall", "ab"), cat("IfcDoor", "c"))),))


@pytest.fixture
def ctx(qapp):
    p = PainelModelo()
    p.definir_arvore(_raiz())
    vp = VpFalso()
    c = ControladorVisibilidade(p, vp)
    c.definir_modelo(ELEM, com_desenho=ELEM)
    yield c, p, vp
    p.close()


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _acao(menu, texto):
    for a in menu.actions():
        if a.text() == texto:
            return a
        if a.menu():
            for b in a.menu().actions():
                if b.text() == texto:
                    return b
    raise AssertionError(f"sem acao {texto!r}: {[a.text() for a in menu.actions()]}")


def _texto(p, g):
    from PySide6.QtCore import Qt
    m = p.modelo_arvore()
    return m.data(m.indices_para_guids([g])[0], Qt.ItemDataRole.DisplayRole)


def test_definir_modelo_cria_vis_sem_regras(ctx):
    c, p, vp = ctx
    assert c.vis is not None and not c.vis.alterada() and vp.ocultos == []


def test_menu_ocultar_vai_ao_viewport_e_a_arvore(ctx):
    c, p, vp = ctx
    _acao(c.menu(["a"]), "Ocultar elemento").trigger()
    assert vp.ocultos == ["a"] and _texto(p, "a").endswith(" (oculto)")
    _acao(c.menu(["a"]), "Mostrar elemento").trigger()
    assert vp.ocultos == [] and "(oculto)" not in _texto(p, "a")


def test_menu_categoria_isolar_e_mostrar_tudo(ctx):
    c, p, vp = ctx
    nomes = [a.text() for a in c.menu(["a", "b"]).actions()]
    ocultar_cat = next(t for t in nomes if t.startswith("Ocultar categoria"))
    _acao(c.menu(["a", "b"]), ocultar_cat).trigger()
    assert set(vp.ocultos) == {"a", "b"}
    _acao(c.menu(["c"]), "Mostrar tudo").trigger()
    assert vp.ocultos == []
    _acao(c.menu(["c"]), "Isolar elemento").trigger()
    assert set(vp.ocultos) == {"a", "b"} and "(oculto)" not in _texto(p, "c")


def test_transparencia_vai_ao_viewport(ctx):
    c, p, vp = ctx
    _acao(c.menu(["a"]), "50%").trigger()
    assert vp.transp == {"a": 0.5}
    _acao(c.menu(["a"]), "100% (opaco)").trigger()
    assert vp.transp == {}


def test_popover_compartilha_a_visibilidade(ctx):
    c, p, vp = ctx
    pop = c.popover()
    item = next(pop.lista.item(i) for i in range(pop.lista.count()) if pop.lista.item(i).data(0x0100) == "IfcDoor")
    from PySide6.QtCore import Qt
    item.setCheckState(Qt.CheckState.Unchecked)
    assert vp.ocultos == ["c"] and _texto(p, "c").endswith(" (oculto)")
    pop.close()


def test_limpar_zera_tudo(ctx):
    c, p, vp = ctx
    _acao(c.menu(["a"]), "Ocultar elemento").trigger()
    c.limpar()
    assert c.vis is None and vp.ocultos == [] and "(oculto)" not in _texto(p, "a")
    c.aplicar()  # sem modelo: nao quebra


def test_clique_direito_na_arvore_abre_o_menu_do_controlador(ctx, qapp):
    c, p, vp = ctx
    vistos = []
    c._exibir = lambda menu, pos: vistos.append(menu)
    p.menu_contexto_pedido.emit(("a",), None)
    assert len(vistos) == 1 and "Ocultar elemento" in [a.text() for a in vistos[0].actions()]
