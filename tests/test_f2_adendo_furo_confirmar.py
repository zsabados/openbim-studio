# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adendo do PO (S05-25): furo de piso/forro se desenha e se confirma com os mesmos botões do contorno."""
import pytest
from s05_conteudo_aux import _limpa  # noqa: F401  (fixture autouse)

from openbim_app import forros, novo_projeto as NP, pisos, vistas_ifc as V
from test_f1_s08_c6a2_oraculo_a import _aguardar, _janela_isolada
from test_f1_s08_c6b1_oraculo import _abrir_e_esperar
from test_f2_s05_m2a_oraculo import _niveis
from test_f2_s03_c2_oraculo import casa, novo  # noqa: F401  (fixture)
from test_f2_s07b_forro_oraculo_ui import _barra, _ferramenta, app  # noqa: F401

FURO = ((1.0, 1.0), (2.0, 1.0), (2.0, 2.0))


def _cena_furo(novo):  # noqa: F811
    x = novo(casa())
    n0 = _niveis(x.f)[0].GlobalId
    b = _barra(x, n0)
    ferr, _ = _ferramenta(x, n0, b)
    ret = ((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0))
    g = forros.criar(x.s, x.h, forros.GeoForro(n0, (pisos.Regiao(ret, ()),), 2.6, None), fabrica=forros.TIPOS_FABRICA[0])
    return x, g, ferr, b


def test_furo_confirma_e_cancela_pelos_botoes(app, novo):  # noqa: F811
    x, g, ferr, b = _cena_furo(novo)
    visivel = lambda: b._btn_confirmar.isVisibleTo(b) and b._btn_cancelar.isVisibleTo(b)
    ferr.iniciar_furo(g)
    assert b.forma() == "comodo" and visivel() and not b._btn_confirmar.isEnabled()
    for p in FURO:
        ferr._adicionar_ponto(p)
    assert b._btn_confirmar.isEnabled()
    ferr.confirmar_contorno()
    assert len(forros.ler(x.f, g).regioes[0].furos) == 1 and not visivel()
    ferr.iniciar_furo(g)
    ferr._adicionar_ponto(FURO[0])
    ferr.cancelar_contorno()
    assert not visivel() and ferr._modo() == "comodo" and len(forros.ler(x.f, g).regioes[0].furos) == 1


def test_na_janela_mexer_na_barra_nao_apaga_o_furo_de_piso_nem_de_forro(tmp_path, monkeypatch):
    for v, p in (("OBIM_PASTA_LOCAL", "local"), ("OBIM_PASTA_CONFIG", "cfg"), ("OBIM_PASTA_RECUPERACAO", "rec")):
        monkeypatch.setenv(v, str(tmp_path / p))
    obra = tmp_path / "obra"
    obra.mkdir()
    arq = NP.criar_par(NP.ler_modelo(NP.PASTA_MODELOS / "brasil.json"), obra / "Casa.ifc", "pt_BR")
    ret = (pisos.Regiao(((0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)), ()),)
    with _janela_isolada(tmp_path, monkeypatch) as (w, _):
        w.show_error_dialogs = False
        _abrir_e_esperar(w, arq)
        assert _aguardar(lambda: w.controle_visibilidade.vis is not None, 10.0)
        with w.projeto.sessao.ler() as f:
            vp = next(v for v in V.listar_vistas(f) if v["tipo"] == "PLANTA" and v["nome"].endswith("Térreo"))
            n0 = min(f.by_type("IfcBuildingStorey"), key=lambda n: n.Elevation).GlobalId
        w.abrir_planta(vp)
        assert _aguardar(lambda: w.ligacao_ativa() is not None and w.ligacao_ativa().camada.nivel is not None, 10.0)
        s, h = w.projeto.sessao, w.projeto.historico
        piso = pisos.criar(s, h, pisos.GeoPiso(n0, ret, 0.0, pisos.criar_tipo(s, h, "Laje", [("Concreto", 0.1, "estrutura")]), False))
        forro = forros.criar(s, h, forros.GeoForro(n0, ret, 2.6, None), fabrica=forros.TIPOS_FABRICA[0])
        casos = ((lambda: w._iniciar_furo_piso(piso), w.barra_piso, piso, pisos.ler),
                 (lambda: w._pedir_no_forro("iniciar_furo", forro), w.barra_forro, forro, forros.ler))
        for iniciar, barra, g, ler in casos:
            iniciar()
            assert _aguardar(lambda: getattr(w.ligacao_ativa().ferramenta, "_furo_guid", None) == g, 10.0)
            for p in FURO:
                w.ligacao_ativa().ferramenta._adicionar_ponto(p)
            barra.mudou.emit()  # trocar tipo, sair do campo de topo...
            assert barra._btn_confirmar.isEnabled()
            barra._btn_confirmar.click()
            with s.ler() as f:
                assert len(ler(f, g).regioes[0].furos) == 1
