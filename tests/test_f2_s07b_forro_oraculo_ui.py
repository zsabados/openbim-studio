# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07b C2 (tela do forro): Planta de forro, filtro da planta, barra, ferramenta FO, painel, coluna e menu."""
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from openbim_app import niveis, novo_projeto as NP, pisos, vistas_ifc as V
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.planta2d import leve, ligacao, piso_opcoes, selecao2d
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_s03_c1_oraculo import valido
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_m2a_oraculo import _caixa, _casa_2_comodos, _niveis
from test_f2_s05_ui1_oraculo import _caixa_malha, _WidgetFalso

RET = ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    for v, p in (("OBIM_PASTA_LOCAL", "local"), ("OBIM_PASTA_CONFIG", "cfg"), ("OBIM_PASTA_RECUPERACAO", "rec")):
        monkeypatch.setenv(v, str(tmp_path / p))


def _barra(x, n0):
    from openbim_app.planta2d.forro_opcoes import BarraOpcoesForro
    b = BarraOpcoesForro()
    b.recarregar(piso_opcoes.ler_niveis_validos(x.s), [], "m")
    b.travar_nivel(n0)
    return b


def _ferramenta(x, n0, b):
    from openbim_app.planta2d.forro_ferramenta import FerramentaForro2D
    lig = SimpleNamespace(camada=leve.CamadaLeve(n0, 1.2, (0.0, 3.0)), widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    return FerramentaForro2D(lig, x.s, x.h, b, on_criado=criados.append), criados


# --- vista ---

@pytest.mark.parametrize("esq", ["IFC4", "IFC2X3"])
def test_vista_forro_no_ifc(esq):
    f = casa(esq)
    pav = _niveis(f)[0]
    n_plantas = sum(v["tipo"] == "PLANTA" for v in V.listar_vistas(f))
    gid = V.criar_planta_do_pavimento(f, pav, f"Planta de forro {pav.Name}", tipo="FORRO")
    v = V.ler_vista(f, gid)
    assert v["tipo"] == "FORRO" and v["nome"] == f"Planta de forro {pav.Name}"
    ps = next(r.RelatingPropertyDefinition for r in f.by_type("IfcRelDefinesByProperties")
              if f.by_guid(gid) in r.RelatedObjects and r.RelatingPropertyDefinition.Name == "EPset_Drawing")
    assert {p.Name: p.NominalValue.wrappedValue for p in ps.HasProperties}["TargetView"] == "REFLECTED_PLAN_VIEW"
    assert sum(x["tipo"] == "PLANTA" for x in V.listar_vistas(f)) == n_plantas
    assert pav not in V.pavimentos_sem_planta(f, tipo="FORRO")
    planta = next(x["gid"] for x in V.listar_vistas(f) if x["tipo"] == "PLANTA"
                  and f.by_guid(x["gid"]).ContainedInStructure[0].RelatingStructure == pav)
    assert leve.z_corte(f, gid, 0.0) == pytest.approx(leve.z_corte(f, planta, 0.0))
    niveis.seguir_nome(f, pav, pav.Name, "Piso 1")  # renomear o nivel leva as duas vistas
    assert V.ler_vista(f, gid)["nome"] == "Planta de forro Piso 1"
    valido(f)


def test_vista_forro_nao_conta_como_planta():
    f = casa()
    for v in V.listar_vistas(f):
        V.apagar_vista(f, v["gid"])
    pav = _niveis(f)[0]
    V.criar_planta_do_pavimento(f, pav, "Planta de forro X", tipo="FORRO")
    assert pav in V.pavimentos_sem_planta(f)


def _malhas():
    piso = _caixa_malha(0, 0, -0.1, 4, 3, 0.0, "n0", eh_piso=True)
    movel = _caixa_malha(1, 1, 0.0, 2, 2, 0.8, "n0")
    parede = _caixa_malha(0, 0, 0.0, 4, 0.15, 2.8, "n0")
    forro = _caixa_malha(0, 0, 2.6, 4, 3, 2.6125, "n0")._replace(eh_forro=True)
    de_baixo = _caixa_malha(0, 0, -0.4, 4, 3, -0.38, "nb")._replace(eh_forro=True)
    return {"piso": piso, "movel": movel, "parede": parede, "forro": forro, "de_baixo": de_baixo}


def _visiveis(tipo, ligado=True):
    params = ("n0", 1.2, (0.0, 3.0), (0.0, 0.0, 0.0), ("nb", (-3.0, 0.0)))
    fake = SimpleNamespace(_ligado=ligado, **({} if tipo is None else {"_tipo": tipo}))
    calc = ligacao.LigacaoPlanta._calcular(fake, _malhas(), (), params, 0, 0)
    vis = {g for g, d in calc.preparado.items() if d is not None}
    assert vis.isdisjoint(calc.remover)
    return vis, calc


def test_planta_comum_esconde_forro():
    for tipo in ("PLANTA", None):
        assert _visiveis(tipo)[0] == {"piso", "movel", "parede"}


def test_planta_de_forro_olha_para_cima_e_seleciona_pela_area():
    vis, calc = _visiveis("FORRO")
    assert vis == {"parede", "forro"}  # nada abaixo do corte, nem o nivel de baixo
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    cam.aplicar(calc.preparado)
    assert [c.guid for c in selecao2d.candidatos(cam, 3.0, 2.0, 0.01)] == ["forro"]
    xs = np.asarray(cam.peca("forro").arestas)[:, [0, 2]]
    assert (xs.min(), xs.max()) == pytest.approx((0.0, 4.0))  # sem espelhar


# --- barra e ferramenta ---

def test_barra_tipos_e_altura(app, novo):
    from openbim_app import forros
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    b = _barra(x, n0)
    assert b.nivel() == n0 and b.altura() == pytest.approx(2.6) and b.altura_valida()
    assert b.forma() == "comodo" and b.borda() == "face_interna" and b.vincular() is True
    assert b.nomes_tipos() == ["Forro de gesso", "Forro de PVC", "Forro de madeira"]
    assert b.tipo() is None and b.fabrica()[0] == "Forro de gesso"
    b.escolher_tipo("Forro de PVC")
    assert b.tipo() is None and b.fabrica()[0] == "Forro de PVC"
    g = forros.criar(x.s, x.h, forros.GeoForro(n0, (pisos.Regiao(RET, ()),), 2.6, None), fabrica=b.fabrica())
    from openbim_app.planta2d.forro_opcoes import ler_tipos
    b.recarregar(piso_opcoes.ler_niveis_validos(x.s), ler_tipos(x.s), "m")
    assert sorted(b.nomes_tipos()) == ["Forro de PVC", "Forro de gesso", "Forro de madeira"]  # sem repetir
    b.escolher_tipo("Forro de PVC")
    assert b.tipo() == forros.ler(f, g).tipo and b.fabrica() is None
    b.digitar_altura("2,40")
    assert b.altura() == pytest.approx(2.4)
    for ruim in ("0", "-1", "abc"):
        b.digitar_altura(ruim)
        assert not b.altura_valida()


def test_ferramenta_contorno_furo_e_novo_contorno(app, novo):
    from openbim_app import forros
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    b = _barra(x, n0)
    b.definir_forma("contorno")
    b.digitar_altura("2,40")
    ferr, criados = _ferramenta(x, n0, b)

    def desenhar(pts):
        for p in pts:
            ferr.mouse_mover(*p)
            ferr.mouse_clicar(*p)
        assert ferr.comandos()
        assert ferr.tecla(Qt.Key_Return)
    desenhar(RET)
    [g] = criados
    geo = forros.ler(f, g)
    assert geo.altura == pytest.approx(2.4) and forros.ler_vinculo(x.h, g) is None
    assert not f.by_type("IfcSlab")
    ferr.iniciar_furo(g)
    desenhar(((1.0, 1.0), (1.6, 1.0), (1.6, 1.6), (1.0, 1.6)))
    assert len(forros.ler(f, g).regioes[0].furos) == 1
    ferr.iniciar_contorno(g)  # redesenha o contorno do mesmo forro; furo que cabe fica
    desenhar(((0.0, 0.0), (5.0, 0.0), (5.0, 3.0), (0.0, 3.0)))
    geo = forros.ler(f, g)
    assert _caixa(geo.regioes[0].contorno) == pytest.approx((0, 0, 5, 3), abs=1e-6)
    assert len(geo.regioes[0].furos) == 1 and len(f.by_type("IfcCovering")) == 1
    valido(f)


def test_ferramenta_comodo_vincula(app, novo):
    from openbim_app import forros
    x, n0, _tp, _ws = _casa_2_comodos(novo)
    ferr, criados = _ferramenta(x, n0, _barra(x, n0))
    ferr.mouse_mover(1.5, 1.5)
    assert ferr.comandos()
    ferr.mouse_clicar(1.5, 1.5)
    assert _caixa(forros.ler(x.f, criados[0]).regioes[0].contorno) == pytest.approx((0.075, 0.075, 2.925, 2.925), abs=1e-6)
    assert forros.ler_vinculo(x.h, criados[0]) is not None
    ferr.mouse_clicar(20.0, 20.0)  # fora de comodo: nada nasce
    assert len(criados) == 1


# --- painel, coluna e janela ---

def test_painel_forro(app, novo):
    from openbim_app import forros
    from openbim_app.painel_forro import PainelForro
    f = casa()
    x = novo(f)
    n0 = _niveis(f)[0].GlobalId
    furo = ((1.0, 1.0), (1.6, 1.0), (1.6, 1.6), (1.0, 1.6))
    g = forros.criar(x.s, x.h, forros.GeoForro(n0, (pisos.Regiao(RET, (furo,)),), 2.6, None), fabrica=forros.TIPOS_FABRICA[0])
    p = PainelForro()
    assert p.mostrar(g, x.s, x.h, ("m", 1.0, 2))
    assert p.edt_altura.text() == "2,60" and p.btn_tirar_furos.isEnabled()
    pedidos = []
    p.furo_pedido.connect(lambda a: pedidos.append(("furo", a)))
    p.contorno_pedido.connect(lambda a: pedidos.append(("contorno", a)))
    p.btn_add_furo.click()
    p.btn_contorno.click()
    assert pedidos == [("furo", g), ("contorno", g)]
    p.edt_altura.setText("2,45")
    p.edt_altura.returnPressed.emit()
    p.btn_tirar_furos.click()
    geo = forros.ler(f, g)
    assert geo.altura == pytest.approx(2.45) and geo.regioes[0].furos == ()
    p.edt_altura.setText("0")
    p.edt_altura.returnPressed.emit()
    assert forros.ler(f, g).altura == pytest.approx(2.45) and p.lbl_aviso.text()
    assert not p.mostrar(_niveis(f)[0].GlobalId, x.s, x.h)  # nao e forro: some


def test_coluna_tem_forro_depois_do_piso(app):
    chaves = list(ColunaFerramentas()._acoes)
    assert chaves[chaves.index("piso") + 1] == "forro"


def test_fo_no_3d_avisa(app):
    from openbim_app.main_window import MainWindow
    avisos = []
    fake = SimpleNamespace(
        ligacao_ativa=lambda: None, _avisar_edicao=avisos.append, _barra_forro_visivel=lambda _v: None,
        _barra_piso_visivel=lambda _v: None, _barra_parede_visivel=lambda _v: None,
        coluna_ferramentas=ColunaFerramentas(), tr=lambda s: s)
    assert MainWindow._iniciar_forro(fake) is False
    assert avisos == ["Abra uma planta para desenhar forro."]
    assert fake.coluna_ferramentas.ferramenta() == "selecionar"


def test_janela_menu_planta_de_forro_e_fo(tmp_path, monkeypatch):
    obra = tmp_path / "obra"
    obra.mkdir()
    arq_casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, arq_casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)

        def itens():
            w.menu_plantas_forro.aboutToShow.emit()
            return [a for a in w.menu_plantas_forro.actions() if not a.isSeparator()]

        assert [a.text() for a in itens()] == ["Térreo", "Cobertura"]
        w.menu_plantas.aboutToShow.emit()
        plantas = [a.text() for a in w.menu_plantas.actions() if not a.isSeparator()]
        itens()[0].trigger()  # nasce no primeiro clique
        QApplication.processEvents()
        assert w.abas.titulo_aba(w.abas.indice_ativo()) == "Planta de forro Térreo"
        with w.projeto.sessao.ler() as arq:
            [vf] = [v for v in V.listar_vistas(arq) if v["tipo"] == "FORRO"]
            vp = next(v for v in V.listar_vistas(arq) if v["tipo"] == "PLANTA" and v["nome"].endswith("Térreo"))
        assert vf["nome"] == "Planta de forro Térreo"
        w.menu_plantas.aboutToShow.emit()
        assert [a.text() for a in w.menu_plantas.actions() if not a.isSeparator()] == plantas

        # FO numa planta comum leva a planta de forro do mesmo nivel (sem criar outra) e arma a ferramenta
        from openbim_app.planta2d.forro_ferramenta import FerramentaForro2D
        w.abrir_planta(vp)
        assert _aguardar(lambda: w.ligacao_ativa() is not None and w.ligacao_ativa().camada.nivel is not None, 10.0)
        w._acionar_comando("forro")
        assert _aguardar(lambda: w.ligacao_ativa() is not None and isinstance(w.ligacao_ativa().ferramenta, FerramentaForro2D), 10.0)
        assert w.ligacao_ativa().gid == vf["gid"]
        with w.projeto.sessao.ler() as arq:
            assert sum(v["tipo"] == "FORRO" for v in V.listar_vistas(arq)) == 1
