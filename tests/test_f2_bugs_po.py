# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bugs do PO na F2: deslocamento de cena na planta, vao que nao segue a porta, combo de tipos."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import edicao, esquadrias as ES, estrutura as E, pisos, tema
from openbim_app.main_window import MainWindow
from openbim_app.painel_esquadria import PainelEsquadria
from openbim_app.viewport import atualizacao_3d as A3
from openbim_app.planta2d import estrutura_ferramenta as ESF, estrutura_opcoes as EO, leve, piso_ferramenta as PF, piso_opcoes
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_ui1_oraculo import _WidgetFalso
from test_f2_s07_m1_oraculo import _n0, _parede

DX, DY = 10.0, 20.0


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    tema.aplicar_tema(a)
    return a


def _lig(n0):
    return SimpleNamespace(camada=leve.CamadaLeve(n0, 1.2, (0.0, 3.0)), widget=_WidgetFalso(),
                           definir_ferramenta=lambda _f: None, _params=(n0, 1.2, (0.0, 3.0), (DX, DY, 0.0), None))


def test_pilar_e_viga_somam_deslocamento(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0, criados = _n0(x.f), []
    bp = EO.BarraOpcoesPilar()
    bp.recarregar(EO.ler_niveis_validos(x.s), EO.ler_tipos_pilar(x.s), "m")
    fp = ESF.FerramentaPilar2D(_lig(n0), x.s, x.h, bp, on_criado=criados.append)
    fp.inserir_em(1.0, 1.0)
    l, p = bp.secao()[1:3]
    ax, ay = EO.deslocamento_insercao(l, p, bp.rotacao(), bp.ancora())
    assert E.ler_pilar(x.f, criados[-1]).ponto == pytest.approx((1.0 + ax + DX, 1.0 + ay + DY))

    bv = EO.BarraOpcoesViga()
    bv.recarregar(EO.ler_niveis_validos(x.s), EO.ler_tipos_viga(x.s), "m")
    fv = ESF.FerramentaViga2D(_lig(n0), x.s, x.h, bv, on_criado=criados.append)
    fv._criar_viga((0.0, 0.0), (3.0, 0.0))
    v = E.ler_viga(x.f, criados[-1])
    assert v.p1 == pytest.approx((DX, DY)) and v.p2 == pytest.approx((3.0 + DX, DY))


def test_xy_digitado_do_pilar_continua_sendo_coordenada_do_modelo(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    pedidos = []
    lig = _lig(_n0(x.f))
    lig.ferramenta = SimpleNamespace(inserir_em=lambda a, b: pedidos.append((a, b)))
    MainWindow._inserir_pilar_xy(SimpleNamespace(ligacao_ativa=lambda: lig), 11.0, 22.0)
    assert pedidos == [pytest.approx((11.0 - DX, 22.0 - DY))]


def test_piso_furo_dividir_e_comodo(app, novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    n0, criados = _n0(x.f), []
    b = piso_opcoes.BarraOpcoesPiso()
    b.recarregar(piso_opcoes.ler_niveis_validos(x.s), [], "m")
    b.travar_nivel(n0)
    f = PF.FerramentaPiso2D(_lig(n0), x.s, x.h, b, on_criado=criados.append)

    def xs(gid):
        r = pisos.ler(x.f, gid).regioes[0]
        return r, sorted(r.contorno)

    gid = f._criar_piso(((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)), None)
    assert xs(gid)[1][0] == pytest.approx((DX, DY))
    f._adicionar_furo(gid, ((1.0, 1.0), (2.0, 1.0), (2.0, 2.0), (1.0, 2.0)))
    assert sorted(xs(gid)[0].furos[0])[0] == pytest.approx((1.0 + DX, 1.0 + DY))
    partes = f._executar_dividir(gid, (3.0, -1.0), (3.0, 4.0))
    assert partes and len(partes) == 2

    for a, c in (((DX, DY), (DX + 4, DY)), ((DX + 4, DY), (DX + 4, DY + 3)),
                 ((DX + 4, DY + 3), (DX, DY + 3)), ((DX, DY + 3), (DX, DY))):
        _parede(x, a, c) if not x.f.by_type("IfcWallType") else _parede(x, a, c, tp=x.f.by_type("IfcWallType")[0].GlobalId)
    pegadas = f._pegadas_cacheadas(n0)
    assert max(px for cantos, _ in pegadas.values() for px, _y in cantos) < 5.0

    antes = len(criados)
    b.definir_forma("comodo")
    assert b.forma() == "comodo"
    f.mouse_clicar(2.0, 1.5)  # ponto local, dentro do comodo
    assert len(criados) == antes + 1
    assert xs(criados[-1])[1][0] == pytest.approx((DX + 0.075, DY + 0.075))


def _casa_com_porta(novo):
    x = novo(casa("IFC4", "MILLIMETRE"), 1000.0)
    w, _ = _parede(x, (0.0, 0.0), (6.0, 0.0))
    g = ES.criar(x.s, x.h, ES.GeoEsquadria("porta", w, 1.5, 0.80, 2.10, 0.0, True, True, None),
                 fabrica=("Porta 80x210", "Madeira"))
    return x, w, g


def _malha_parede(x, w):
    lote = A3.lote_parcial(x.f, [w], (0.0, 0.0, 0.0))
    return sorted(map(tuple, lote.vertices["pos"].round(4).tolist()))


@pytest.mark.parametrize("op", ["deslizar", "mover"])
def test_vao_anda_na_malha_da_parede(novo, op):
    x, w, g = _casa_com_porta(novo)
    antes = _malha_parede(x, w)
    r = ES.deslizar(x.s, x.h, g, 3.0) if op == "deslizar" else edicao.mover(x.s, x.h, [g], (1.0, 0.0, 0.0))
    assert w in A3.afetados(x.f, r).refazer
    assert _malha_parede(x, w) != antes


@pytest.mark.parametrize("op", ["deslizar", "mover", "mudar", "copiar", "apagar"])
def test_resumo_inclui_parede_hospedeira(novo, op):
    x, w, g = _casa_com_porta(novo)
    r = {
        "deslizar": lambda: ES.deslizar(x.s, x.h, g, 3.0),
        "mover": lambda: edicao.mover(x.s, x.h, [g], (1.0, 0.0, 0.0)),
        "mudar": lambda: ES.mudar(x.s, x.h, g, pos_m=3.0),
        "copiar": lambda: edicao.copiar(x.s, x.h, [g], (2.0, 0.0, 0.0)).resumo,
        "apagar": lambda: edicao.apagar(x.s, x.h, [g]).resumo,
    }[op]()
    assert w in r.alterados
    with x.s.escrever() as esc:
        x.h.desfazer(esc)
    assert w in x.h.ultimo_resumo.alterados


def test_painel_lista_tipos_de_fabrica_e_popup_legivel(app, novo):
    x, _w, g = _casa_com_porta(novo)
    p = PainelEsquadria()
    p.resize(300, 200)
    assert p.mostrar(g, x.s, x.h, ("m", 1.0, 2))
    nomes = [p.cmb_tipo.itemText(i) for i in range(p.cmb_tipo.count())]
    assert sorted(nomes) == [f[0] for f in ES.FABRICA_PORTAS]
    assert p.cmb_tipo.currentText() == "Porta 80x210"

    p.show()
    p.cmb_tipo.showPopup()
    app.processEvents()
    v = p.cmb_tipo.view()
    img = v.viewport().grab(v.visualRect(v.model().index(p.cmb_tipo.currentIndex(), 0))).toImage()
    cores = [img.pixelColor(i, img.height() // 2).lightness() for i in range(img.width())]
    p.cmb_tipo.hidePopup()
    assert min(cores) < 200, "item selecionado branco sobre branco"

    emitidos = []
    p.alterado.connect(emitidos.append)
    i = nomes.index("Porta 90x210")
    p.cmb_tipo.setCurrentIndex(i)
    p.cmb_tipo.activated.emit(i)
    assert ES.ler(x.f, g).largura == pytest.approx(0.90) and len(emitidos) == 1
    assert p.cmb_tipo.currentText() == "Porta 90x210"
    with x.s.escrever() as esc:
        x.h.desfazer(esc)  # 1 passo so: tipo novo e troca saem juntos
    assert ES.ler(x.f, g).largura == pytest.approx(0.80)
    assert "Porta 90x210" not in [t.nome for t in ES.listar_tipos(x.f, "porta")]
