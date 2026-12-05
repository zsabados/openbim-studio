# SPDX-License-Identifier: AGPL-3.0-or-later
"""F1-S05-N5d: pecas-filhas herdam a visibilidade do pai (oraculo do lider; falha achada pelo PO em 05/12).

No IFC da casa, a escada (IfcStair) e a trelica do telhado (IfcElementAssembly) NAO tem geometria: o desenho esta nas
partes (IfcStairFlight, IfcSlab, IfcMember) agregadas a elas. A arvore nao lista as partes, entao a Visibilidade nao as
conhece e o 3D continuava mostrando a escada com a categoria "Escadas" desmarcada.
Contrato:
- `mapa_partes(modelo, guids) -> {guid_parte: guid_raiz}` em `openbim_app.visibilidade_controle`: para cada guid dado,
  percorre IfcRelAggregates (IfcRelDecomposes) recursivamente; cada descendente aponta para o guid RAIZ dado; ignora
  descendentes de guids que nao estao no conjunto; ignora o proprio guid;
- `ControladorVisibilidade.definir_modelo(elementos, com_desenho, partes=None)`: `partes` e {parte: raiz}. O pai com
  qualquer parte desenhada conta como "com desenho" (motivos nao dizem `sem_geometria`);
- `aplicar()` manda ao viewport os ocultos e as transparencias do pai TAMBEM para as partes (parte = estado do pai);
  isolar outro elemento oculta as partes; isolar o pai mantem as partes visiveis;
- menu e `pedir_menu` com guid de parte agem sobre o pai (sem KeyError; dedup: duas partes do mesmo pai = um alvo);
- sem `partes` (None): comportamento de antes.
Mutantes: partes ignoradas em ocultos; so no ocultar elemento e nao na categoria; transparencia sem partes; isolar esconde
as partes do isolado; KeyError no menu com guid de parte; filho de filho nao herda; mapa sem recursao.
"""
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app.arvore_modelo import No
from openbim_app.arvore_painel import PainelModelo
from openbim_app.visibilidade_controle import ControladorVisibilidade, mapa_partes

ELEM = {"s": ("Escada", "IfcStair"), "w": ("Parede", "IfcWall"), "m": ("Trelica", "IfcElementAssembly")}
PARTES = {"f1": "s", "f2": "s", "l1": "s", "b1": "m", "b2": "m"}
DESENHO = {"f1", "f2", "l1", "b1", "b2", "w"}  # s e m nao tem geometria propria


class VpFalso:
    def __init__(self):
        self.ocultos, self.transp = [], {}

    def definir_ocultos(self, guids): self.ocultos = list(guids)  # noqa: E704
    def definir_transparencias(self, itens): self.transp = dict(itens)  # noqa: E704


def _raiz():
    def cat(classe, guids):
        return No("categoria", classe, None, classe, len(guids), tuple(No("elemento", ELEM[g][0], g, classe, 1) for g in guids))
    return No("projeto", "Casa", None, None, 3, (No("pavimento", "T", None, None, 3,
              (cat("IfcStair", "s"), cat("IfcWall", "w"), cat("IfcElementAssembly", "m"))),))


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp):
    p = PainelModelo()
    p.definir_arvore(_raiz())
    vp = VpFalso()
    c = ControladorVisibilidade(p, vp)
    c.definir_modelo(ELEM, DESENHO, partes=PARTES)
    yield c, p, vp
    p.close()


def _acao(menu, texto):
    for a in menu.actions():
        if a.text() == texto:
            return a
        if a.menu():
            for b in a.menu().actions():
                if b.text() == texto:
                    return b
    raise AssertionError(f"sem acao {texto!r}: {[a.text() for a in menu.actions()]}")


def test_pai_com_parte_desenhada_nao_e_sem_geometria(ctx):
    c, p, vp = ctx
    assert c.vis.motivos("s")[0].codigo == "nenhum" and c.vis.motivos("m")[0].codigo == "nenhum"


def test_ocultar_categoria_do_pai_esconde_as_partes(ctx):
    c, p, vp = ctx
    c.vis.ocultar_categoria("IfcStair")
    c.aplicar()
    assert {"f1", "f2", "l1"} <= set(vp.ocultos) and "w" not in vp.ocultos and "b1" not in vp.ocultos


def test_ocultar_elemento_pai_esconde_as_partes(ctx):
    c, p, vp = ctx
    c.vis.ocultar_elementos(["m"])
    c.aplicar()
    assert {"b1", "b2"} <= set(vp.ocultos) and "f1" not in vp.ocultos
    c.vis.mostrar_elementos(["m"])
    c.aplicar()
    assert not ({"b1", "b2"} & set(vp.ocultos))


def test_transparencia_do_pai_vale_para_as_partes(ctx):
    c, p, vp = ctx
    c.vis.definir_transparencia(["s"], 0.5)
    c.aplicar()
    assert all(vp.transp.get(g) == 0.5 for g in ("f1", "f2", "l1")) and "b1" not in vp.transp
    c.vis.definir_transparencia(["s"], 1.0)
    c.aplicar()
    assert not ({"f1", "f2", "l1"} & set(vp.transp))


def test_isolar_outro_elemento_esconde_partes_e_isolar_o_pai_mantem(ctx):
    c, p, vp = ctx
    c.vis.isolar(["w"])
    c.aplicar()
    assert {"f1", "f2", "l1", "b1", "b2"} <= set(vp.ocultos) and "w" not in vp.ocultos
    c.vis.mostrar_tudo()
    c.vis.isolar(["s"])
    c.aplicar()
    assert not ({"f1", "f2", "l1"} & set(vp.ocultos)) and {"w", "b1", "b2"} <= set(vp.ocultos)


def test_menu_com_guid_de_parte_age_sobre_o_pai(ctx):
    c, p, vp = ctx
    _acao(c.menu(["f1", "f2"]), "Ocultar elemento").trigger()
    assert "s" in c.vis.ocultos() and {"f1", "f2", "l1"} <= set(vp.ocultos)


def test_pedir_menu_com_partes_do_mesmo_pai_abre_um_menu(ctx):
    c, p, vp = ctx
    vistos = []
    c._exibir = lambda menu, pos: vistos.append([a.text() for a in menu.actions()])
    c.pedir_menu(("f1", "f2", "l1"), None)
    assert len(vistos) == 1 and "Ocultar elemento" in vistos[0]


def test_sem_partes_comportamento_de_antes(qapp):
    p = PainelModelo()
    p.definir_arvore(_raiz())
    vp = VpFalso()
    c = ControladorVisibilidade(p, vp)
    c.definir_modelo(ELEM, {"s", "w", "m"})
    c.vis.ocultar_elementos(["s"])
    c.aplicar()
    assert vp.ocultos == ["s"]
    p.close()


# ---------- mapa_partes com IFC sintetico ----------
def test_mapa_partes_recursivo_e_so_dos_guids_dados():
    import ifcopenshell.api as api
    f = api.run("project.create_file", version="IFC4")
    api.run("root.create_entity", f, ifc_class="IfcProject", name="P")
    escada = api.run("root.create_entity", f, ifc_class="IfcStair", name="E")
    voo = api.run("root.create_entity", f, ifc_class="IfcStairFlight", name="V")
    neto = api.run("root.create_entity", f, ifc_class="IfcMember", name="N")
    outra = api.run("root.create_entity", f, ifc_class="IfcElementAssembly", name="A")
    filha_outra = api.run("root.create_entity", f, ifc_class="IfcMember", name="M")
    api.run("aggregate.assign_object", f, products=[voo], relating_object=escada)
    api.run("aggregate.assign_object", f, products=[neto], relating_object=voo)
    api.run("aggregate.assign_object", f, products=[filha_outra], relating_object=outra)
    mapa = mapa_partes(f, {escada.GlobalId})
    assert mapa == {voo.GlobalId: escada.GlobalId, neto.GlobalId: escada.GlobalId}
    assert mapa_partes(f, {escada.GlobalId, outra.GlobalId})[filha_outra.GlobalId] == outra.GlobalId
    assert mapa_partes(f, set()) == {}
