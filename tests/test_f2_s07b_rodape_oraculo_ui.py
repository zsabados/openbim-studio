# SPDX-License-Identifier: AGPL-3.0-or-later
"""Oraculo F2-S07b rodape C3 (tela): barra, ferramenta RD, painel, janela de tipo, coluna, ima e planta."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, paredes as PA, vistas_ifc as V
from openbim_app.coluna_ferramentas import ColunaFerramentas
from openbim_app.planta2d import leve, ligacao, snaps2d
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401
from test_f2_s05_ui1_oraculo import _caixa_malha, _WidgetFalso
from test_f2_s07b_rodape_oraculo import RETO, _casa_2_comodos, _comodo, _ro, _z

UN = ("m", 1.0, 2)
FABRICA = ["Rodapé reto", "Rodapé boleado", "Rodapé chanfrado", "Rodapé com friso"]


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    for v, p in (("OBIM_PASTA_LOCAL", "local"), ("OBIM_PASTA_CONFIG", "cfg"), ("OBIM_PASTA_RECUPERACAO", "rec")):
        monkeypatch.setenv(v, str(tmp_path / p))


def _barra(x):
    from openbim_app.planta2d.rodape_opcoes import BarraOpcoesRodape, ler_tipos
    b = BarraOpcoesRodape()
    b.recarregar(ler_tipos(x.s), "m")
    return b


def _ferramenta(x, n0, b):
    from openbim_app.planta2d.rodape_ferramenta import FerramentaRodape2D
    lig = SimpleNamespace(camada=leve.CamadaLeve(n0, 1.2, (0.0, 3.0)), widget=_WidgetFalso(), definir_ferramenta=lambda _f: None)
    criados = []
    return FerramentaRodape2D(lig, x.s, x.h, b, on_criado=criados.append), criados


# --- barra e ferramenta ---

def test_barra_forma_e_tipos(novo):
    RO = _ro()
    x, n0, _tp, ws = _casa_2_comodos(novo)
    b = _barra(x)
    assert b.forma() == "comodo" and b.nomes_tipos() == FABRICA
    assert b.tipo() is None and b.fabrica() == RO.TIPOS_FABRICA[0]
    b.escolher_tipo("Rodapé com friso")
    assert b.fabrica()[0] == "Rodapé com friso"
    [g] = RO.criar(x.s, x.h, (RO.face_da_parede(x.f, ws[0], (1.0, 1.0)),), fabrica=b.fabrica())
    from openbim_app.planta2d.rodape_opcoes import ler_tipos
    b.recarregar(ler_tipos(x.s), "m")
    assert sorted(b.nomes_tipos()) == sorted(FABRICA)  # sem repetir
    assert b.tipo() == RO.ler(x.f, g).tipo and b.fabrica() is None  # a escolha fica
    b.definir_forma("parede")
    assert b.forma() == "parede"


def test_ferramenta_comodo(novo):
    x, n0, _tp, ws = _casa_2_comodos(novo)
    ferr, criados = _ferramenta(x, n0, _barra(x))
    ferr.mouse_mover(1.5, 1.5)
    assert ferr.comandos()  # previa antes do clique
    assert not x.f.by_type("IfcCovering")
    ferr.mouse_clicar(1.5, 1.5)
    [gs] = criados
    assert len(gs) == len(x.f.by_type("IfcCovering")) == 4
    ferr.mouse_clicar(1.5, 1.5)  # ja tem
    ferr.mouse_clicar(20.0, 20.0)  # fora de comodo
    assert len(criados) == 1 and len(x.f.by_type("IfcCovering")) == 4


def test_ferramenta_parede_e_dividir(novo):
    RO = _ro()
    x, n0, _tp, ws = _casa_2_comodos(novo)
    b = _barra(x)
    b.definir_forma("parede")
    ferr, criados = _ferramenta(x, n0, b)
    ferr.mouse_mover(1.0, 0.1)  # perto da face de dentro da parede sul
    assert ferr.comandos()
    ferr.mouse_clicar(1.0, 0.1)
    [[g]] = criados
    geo = RO.ler(x.f, g)
    assert (geo.parede, geo.lado) == (ws[0], "esquerda")
    ferr.mouse_mover(1.5, 1.5)
    assert not ferr.comandos()  # longe de qualquer parede: sem previa
    ferr.mouse_clicar(1.5, 1.5)
    assert len(x.f.by_type("IfcCovering")) == 1
    ferr.iniciar_dividir(g)
    ferr.mouse_clicar(2.0, 0.1)
    assert len(x.f.by_type("IfcCovering")) == 2
    assert RO.ler(x.f, g).trechos[0][1] == pytest.approx((2.0, 0.075), abs=1e-6)


# --- painel e janela de tipo ---

def test_painel_troca_tipo_de_varias_e_pede_dividir(novo):
    from openbim_app.painel_rodape import PainelRodape
    RO, x, n0, ws, p = _comodo(novo)
    gs = tuple(p.values())
    t2 = RO.criar_tipo(x.s, x.h, "Alto", "reto", 0.15, 0.02, 0.0, "MDF")
    w = PainelRodape()
    assert w.mostrar(gs, x.s, x.h, UN)
    assert w.cmb_tipo.currentText() == "Rodapé reto" and not w.btn_dividir.isEnabled()  # dividir: uma por vez
    w.cmb_tipo.setCurrentIndex(w.cmb_tipo.findData(t2))
    w.cmb_tipo.activated.emit(w.cmb_tipo.currentIndex())
    assert all(_z(x.f, g)[1] == pytest.approx(0.15, abs=1e-6) for g in gs)
    assert w.mostrar(gs[:1], x.s, x.h, UN)
    pedidos = []
    w.dividir_pedido.connect(pedidos.append)
    w.btn_dividir.click()
    assert pedidos == [gs[0]]
    assert not w.mostrar((ws[0],), x.s, x.h, UN)  # parede: some


def test_janela_de_tipo(novo):
    from openbim_app.dialogo_tipo_rodape import DialogoTipoRodape
    RO, x, n0, ws, p = _comodo(novo)
    d = DialogoTipoRodape(x.s, x.h, UN)
    assert [d.cmb_perfil.itemData(i) for i in range(d.cmb_perfil.count())] == ["reto", "boleado", "chanfrado", "friso"]
    assert (d.edt_altura.text(), d.edt_espessura.text()) == ("0,070", "0,015")  # uma casa a mais: 1,5 cm nao vira 0,02
    assert not d.edt_raio.isEnabled()  # reto nao tem raio
    d.edt_nome.setText("Alto")
    d.cmb_perfil.setCurrentIndex(1)
    assert d.edt_raio.isEnabled()
    d.edt_altura.setText("0,10")
    d.edt_raio.setText("0,5")  # maior que a espessura
    assert not d.ok() and d.lbl_erro.text()
    d.edt_raio.setText("0,010")
    assert d.ok()
    [t] = [t for t in RO.listar_tipos(x.f) if t.nome == "Alto"]
    assert (t.perfil, t.guid) == ("boleado", d.guid_tipo) and (t.altura, t.raio) == pytest.approx((0.10, 0.01))
    t0 = RO.ler(x.f, p[ws[0]]).tipo
    rev = x.h.revisao
    assert DialogoTipoRodape(x.s, x.h, UN, tipo=t0).ok() and x.h.revisao == rev  # abrir e dar OK nao muda nada


# --- planta ---

def test_ima_ignora_o_rodape_e_a_planta_mostra():
    cam = leve.CamadaLeve("n0", 1.2, (0.0, 3.0))
    par = _caixa_malha(0, 0, 0.0, 4, 0.15, 2.8, "n0")
    rod = _caixa_malha(0, 0.15, 0.0, 4, 0.165, 0.07, "n0")._replace(eh_rodape=True)
    cam.adicionar({"parede": par, "rodape": rod})
    pecas = {g: cam.peca(g) for g in ("parede", "rodape")}
    assert len(pecas["rodape"].arestas)  # aparece na planta
    ys = snaps2d._segmentos_das_pecas(pecas, ())[:, [1, 3]]
    assert ys.max() == pytest.approx(0.15, abs=1e-6)  # o canto que puxa e o da parede

    def visiveis(tipo):
        fake = SimpleNamespace(_ligado=False, _tipo=tipo)
        calc = ligacao.LigacaoPlanta._calcular(fake, {"parede": par, "rodape": rod}, (), ("n0", 1.2, (0.0, 3.0), (0.0, 0.0, 0.0)), 0, 0)
        return {g for g, d in calc.preparado.items() if d is not None}
    assert visiveis("PLANTA") == {"parede", "rodape"} and visiveis("FORRO") == {"parede"}


# --- coluna e janela ---

def test_coluna_tem_rodape_depois_do_forro():
    chaves = list(ColunaFerramentas()._acoes)
    assert chaves[chaves.index("forro") + 1] == "rodape"


@pytest.mark.parametrize("lig,aviso", [(None, "Abra uma planta para desenhar rodapé."),
                                       (SimpleNamespace(_tipo="FORRO"), "Abra uma planta comum para desenhar rodapé.")])
def test_rd_fora_da_planta_comum_avisa(lig, aviso):
    from openbim_app.main_window import MainWindow
    avisos, nada = [], lambda _v: None
    fake = SimpleNamespace(
        ligacao_ativa=lambda: lig, _avisar_edicao=avisos.append, _edicao_ligada=lambda: True, _barra_rodape_visivel=nada,
        _barra_forro_visivel=nada, _barra_piso_visivel=nada, _barra_parede_visivel=nada, coluna_ferramentas=ColunaFerramentas(), tr=lambda s: s)
    assert MainWindow._iniciar_rodape(fake) is False
    assert avisos == [aviso] and fake.coluna_ferramentas.ferramenta() == "selecionar"


def test_janela_rd_cria_seleciona_e_move_com_a_parede(tmp_path, monkeypatch):
    RO = _ro()
    obra = tmp_path / "obra"
    obra.mkdir()
    arq_casa = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, arq_casa)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        s, h = w.projeto.sessao, w.projeto.historico
        with s.ler() as f:
            vp = next(v for v in V.listar_vistas(f) if v["tipo"] == "PLANTA" and v["nome"].endswith("Térreo"))
            n0 = next(n.GlobalId for n in f.by_type("IfcBuildingStorey") if n.Name == "Térreo")
        tp = PA.criar_tipo(s, h, "Alv 15", 0.15, "Alvenaria")
        q = ((0.0, 0.0), (3.0, 0.0), (3.0, 3.0), (0.0, 3.0))
        ws = [PA.criar(s, h, PA.Geo(n0, a, b, 0.0, 2.8, 0.15, "eixo", tp)) for a, b in zip(q, q[1:] + q[:1])]
        w.abrir_planta(vp)
        assert _aguardar(lambda: w.ligacao_ativa() is not None and w.ligacao_ativa().camada.nivel is not None, 10.0)
        w._acionar_comando("rodape")
        from openbim_app.planta2d.rodape_ferramenta import FerramentaRodape2D
        ferr = w.ligacao_ativa().ferramenta
        assert isinstance(ferr, FerramentaRodape2D) and w.coluna_ferramentas.ferramenta() == "rodape"
        from openbim_app.planta2d.ferramentas import desl_xy
        dx, dy = desl_xy(w.ligacao_ativa())
        ferr.mouse_clicar(1.5 - dx, 1.5 - dy)
        with s.ler() as f:
            gs = [c.GlobalId for c in f.by_type("IfcCovering")]
        assert len(gs) == 4
        w._mover_paredes((*ws, *gs), (1.0, 0.0, 0.0))  # selecao por janela pega parede e rodape
        with s.ler() as f:
            sul = next(RO.ler(f, g) for g in gs if RO.ler(f, g).parede == ws[0])
        assert sul.trechos[0][0] == pytest.approx((1.075, 0.075), abs=1e-6)
        w.desfazer_global()
        w.desfazer_global()
        with s.ler() as f:
            assert not f.by_type("IfcCovering")  # criar o comodo inteiro e um passo so
