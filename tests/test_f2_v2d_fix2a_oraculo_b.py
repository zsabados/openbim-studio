# SPDX-License-Identifier: AGPL-3.0-or-later
"""F2-V2D-A-FIX2A oraculo B: casos que o teste do PR 211 nao pega (revisao Opus V2D8, item 5).

Os casos de Ctrl+Z depois de criar (e, e titulo com "*") falham ate main_window chamar `_aplicar_resumo`."""
import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.util.unit
import pytest
from PySide6.QtWidgets import QApplication

from openbim_app import novo_projeto as NP, vistas_ifc as V
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar


@pytest.fixture(autouse=True)
def _pastas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setenv("OBIM_PASTA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setenv("OBIM_PASTA_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.setenv("OBIM_PASTA_RECUPERACAO", str(tmp_path / "rec"))


def _por_metro(f):
    return 1 / float(ifcopenshell.util.unit.calculate_unit_scale(f))


def _cria(f, nome, tipo, pav):  # vista do tipo dado, contida no pavimento
    gid = V.criar_vista(f, nome, tipo)
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(),
                    RelatedElements=[f.by_guid(gid)], RelatingStructure=pav, **V._kw(f))
    return gid


def _pav(f, nome):
    return next(p for p in f.by_type("IfcBuildingStorey") if p.Name == nome)


def _casa(tmp_path, monkeypatch, mutar=lambda f: None):
    """Projeto Brasil (Terreo 0, Cobertura 3 m) sem vistas, como IFC de fora; `mutar(f)` ajusta o IFC."""
    obra = tmp_path / "obra"
    obra.mkdir(exist_ok=True)
    construir = NP.construir

    def sem_vistas(*a, **k):
        f = construir(*a, **k)
        for v in V.listar_vistas(f):
            V.apagar_vista(f, v["gid"])
        mutar(f)
        return f
    monkeypatch.setattr(NP, "construir", sem_vistas)
    return NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")


def _abrir(w, casa):
    w.show_error_dialogs = False
    _abrir_e_esperar(w, casa)
    assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)


def _itens(w):
    w.menu_plantas.aboutToShow.emit()
    return [x for x in w.menu_plantas.actions() if not x.isSeparator()]


def _clicar(w, nome):
    acao = next(x for x in _itens(w) if x.text() == nome)
    acao.trigger()
    QApplication.processEvents()


def _vistas(w):
    with w.projeto.sessao.ler() as arq:
        return V.listar_vistas(arq)


def test_a_cobertura_origem_z_e_tamanho_na_unidade_do_arquivo(tmp_path, monkeypatch):
    casa = _casa(tmp_path, monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        _clicar(w, "Cobertura")
        with w.projeto.sessao.ler() as arq:
            pm = _por_metro(arq)
            v, = V.listar_vistas(arq)
            assert v["origem"][2] == pytest.approx(_pav(arq, "Cobertura").Elevation) == pytest.approx(3.0 * pm)
            assert v["tamanho"] == pytest.approx((10 * pm, 10 * pm, 3 * pm))


def test_h_escala_padrao_e_caixa_por_metro_na_funcao(tmp_path, monkeypatch):
    f = NP.construir(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), "X", "pt_BR")
    for v in V.listar_vistas(f):
        V.apagar_vista(f, v["gid"])
    pm = _por_metro(f)
    assert pm == pytest.approx(1000.0)  # modelo em milimetros: erro de unidade aparece como fator 1000
    gid = V.criar_planta_do_pavimento(f, _pav(f, "Cobertura"), "Planta Cobertura")
    v = V.ler_vista(f, gid)
    assert v["escala"] == "1:50" and v["tipo"] == "PLANTA"
    assert v["origem"] == pytest.approx((0.0, 0.0, 3000.0))
    assert v["tamanho"] == pytest.approx((10000.0, 10000.0, 3000.0))
    gid2 = V.criar_planta_do_pavimento(f, _pav(f, "Terreo" if False else "Térreo"), "P", escala="1:100")
    assert V.ler_vista(f, gid2)["escala"] == "1:100"


def test_b_corte_contido_nao_tira_o_pavimento_da_lista(tmp_path, monkeypatch):
    def mutar(f):
        _cria(f, "Corte AA", "CORTE", _pav(f, "Térreo"))
    casa = _casa(tmp_path, monkeypatch, mutar)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        with w.projeto.sessao.ler() as arq:
            assert [p.Name for p in V.pavimentos_sem_planta(arq)] == ["Térreo", "Cobertura"]
        assert [x.text() for x in _itens(w)] == ["Térreo", "Cobertura"]  # o corte nao entra como planta


def test_c_pavimentos_fora_de_ordem_saem_por_cota(tmp_path, monkeypatch):
    def mutar(f):
        pm = _por_metro(f)
        _pav(f, "Térreo").Elevation = 9.0 * pm
        _pav(f, "Cobertura").Elevation = 3.0 * pm
    casa = _casa(tmp_path, monkeypatch, mutar)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        assert [x.text() for x in _itens(w)] == ["Cobertura", "Térreo"]


def test_d_somente_leitura_nao_oferece_criar(tmp_path, monkeypatch):
    casa = _casa(tmp_path, monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        assert [x.text() for x in _itens(w)] == ["Térreo", "Cobertura"]
        w.projeto.somente_leitura = True
        assert _itens(w) == []
        assert not w.menu_plantas.isEnabled()


def test_e_ctrl_z_depois_de_criar_desfaz_a_vista_e_devolve_o_pavimento(tmp_path, monkeypatch):
    casa = _casa(tmp_path, monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        _clicar(w, "Térreo")
        assert [v["tipo"] for v in _vistas(w)] == ["PLANTA"]
        assert w.action_desfazer.isEnabled(), "Ctrl+Z deve estar ligado depois de criar a planta"
        w.desfazer_global()
        QApplication.processEvents()
        assert _vistas(w) == []
        assert [x.text() for x in _itens(w)] == ["Térreo", "Cobertura"]


def test_e2_titulo_marca_alterado_depois_de_criar(tmp_path, monkeypatch):
    casa = _casa(tmp_path, monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        assert "*" not in w.windowTitle()
        _clicar(w, "Térreo")
        assert "*" in w.windowTitle(), "titulo sem * depois de criar a planta"


def test_f_nome_da_vista_criada_comeca_com_planta(tmp_path, monkeypatch):
    casa = _casa(tmp_path, monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        _clicar(w, "Cobertura")
        v, = _vistas(w)
        assert v["nome"] == "Planta Cobertura" and v["nome"].startswith("Planta ")


def test_g_menu_misto_planta_existente_e_pavimento_sem_planta(tmp_path, monkeypatch):
    def mutar(f):
        _cria(f, "Planta Térreo", "PLANTA", _pav(f, "Térreo"))
    casa = _casa(tmp_path, monkeypatch, mutar)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        assert [x.text() for x in _itens(w)] == ["Planta Térreo", "Cobertura"]
        with w.projeto.sessao.ler() as arq:
            assert [p.Name for p in V.pavimentos_sem_planta(arq)] == ["Cobertura"]
        _clicar(w, "Cobertura")
        assert sorted(v["nome"] for v in _vistas(w)) == ["Planta Cobertura", "Planta Térreo"]
        assert [x.text() for x in _itens(w)] == ["Planta Cobertura", "Planta Térreo"] or \
            sorted(x.text() for x in _itens(w)) == ["Planta Cobertura", "Planta Térreo"]


def test_e3_desfazer_fecha_a_aba_orfa_e_novo_clique_nao_abre_terceira(tmp_path, monkeypatch):
    casa = _casa(tmp_path, monkeypatch)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        _abrir(w, casa)
        base = w.abas.barra.count()
        _clicar(w, "Térreo")
        assert w.abas.barra.count() == base + 1
        w.desfazer_global()
        QApplication.processEvents()
        assert w.abas.barra.count() == base, "aba da vista desfeita ficou orfa"
        _clicar(w, "Térreo")
        assert w.abas.barra.count() == base + 1
